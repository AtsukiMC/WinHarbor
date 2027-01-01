"""Runtime registration, prefix ownership and serialized maintenance."""

import os
import re
import shutil
import time
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
from pathlib import Path

from .common import Problem, checked_id, identifier, label, locked, private_dir
from .i18n import tr
from .wine import Wine

WINDOWS = {"win10": "Windows 10", "win11": "Windows 11"}


def check_purge_mounts(path):
    """Reject nested filesystems, including bind mounts on the same device."""
    try:
        mounts = Path("/proc/self/mountinfo").read_bytes().splitlines()
        if not mounts:
            raise ValueError("empty mountinfo")
        for entry in mounts:
            encoded = entry.split(b" ")[4]
            decoded = re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m[1], 8)]), encoded)
            mount = Path(os.fsdecode(decoded))
            if mount.is_relative_to(path):
                raise Problem(tr("環境の中にマウントされた場所があります。先に解除してください: {0}", mount))
    except (OSError, IndexError, ValueError) as exc:
        raise Problem(tr("マウント情報を確認できないため、完全削除を中止しました。")) from exc


def check_options(arch, windows):
    if arch not in ("win64", "win32") or windows not in ("win10", "win11"):
        raise Problem(tr("環境は win64 / win32 と win10 / win11 の組み合わせで指定してください。"))


def check_name(db, name, *, exclude=None):
    row = db.execute("SELECT id, archived FROM environments WHERE name=?", (name,)).fetchone()
    if row is None or row["id"] == exclude:
        return
    if row["archived"]:
        raise Problem(tr(
            "削除済みの環境「{0}」が同じ名前を保持しています。"
            "env list --deleted で確認し、env restore で復元するか、別の名前を指定してください。",
            name,
        ))
    raise Problem(tr("環境「{0}」は既に存在します。別の名前を指定してください。", name))


def create_record(db, name, runtime, arch, windows):
    check_options(arch, windows)
    name = label(name)
    check_name(db, name)
    key = identifier()
    db.execute("INSERT INTO environments (id,name,runtime,arch,windows) VALUES (?,?,?,?,?)",
               (key, name, runtime, arch, windows))
    return key


def available_name(db, title):
    name, count = title, 1
    while db.execute("SELECT 1 FROM environments WHERE name=?", (name,)).fetchone():
        count += 1
        name = f"{title} ({count})"
    return name


class Environments:
    def __init__(self, store):
        self.store = store
        self.paths = store.paths

    def runtimes(self, *, probe=False):
        rows = self.store.query("SELECT * FROM runtimes ORDER BY rowid")
        for row in rows:
            if probe:
                try:
                    row.update(asdict(Wine.detect(row)))
                except (Problem, OSError) as exc:
                    row["error"] = str(exc)
        return rows

    def register(self, name, loader, server=""):
        name = label(name)
        try:
            loader = str(Path(loader).expanduser())
        except RuntimeError as exc:
            raise Problem(tr("パスを解決できません: {0}", loader)) from exc
        server = server or str(Path(loader).with_name("wineserver"))
        key = identifier()
        wine = Wine.detect({"id": key, "loader": loader, "server": server})
        with self.store.transaction(write=True) as db:
            if db.execute("SELECT 1 FROM runtimes WHERE name=?", (name,)).fetchone():
                raise Problem(tr("Wine「{0}」は既に登録されています。別の名前を指定してください。", name))
            db.execute("INSERT INTO runtimes VALUES (?,?,?,?)", (key, name, wine.loader, wine.server))
        return self.store.get("runtimes", key)

    def unregister(self, key):
        key = self.store.get("runtimes", key)["id"]
        if key == "system":
            raise Problem(tr("システムの Wine は登録解除できません。"))
        if not self.store.execute(
            "DELETE FROM runtimes WHERE id=? AND NOT EXISTS "
            "(SELECT 1 FROM environments WHERE runtime=?)", key, key
        ):
            raise Problem(tr("削除済みの環境を含め、このランタイムを参照する環境があります。"))

    def list(self, *, archived=False):
        rows = self.store.query(
            "SELECT e.*,r.name AS runtime_name FROM environments e JOIN runtimes r ON r.id=e.runtime "
            "WHERE e.archived=? ORDER BY e.rowid", int(archived))
        for row in rows:
            row["prefix"] = str(self.paths.prefix(row["id"]))
        return rows

    def _runtime_for_arch(self, key, arch):
        from . import components
        runtime = self.store.get("runtimes", key)
        wow64 = self.paths.data / "components" / components.WOW64.directory / components.WOW64.entry
        if arch == "win32" and runtime["loader"] == str(wow64):
            raise Problem(tr("この Wine では「64 bit」を選んでください。32 bit のアプリも同じ環境で使えます。"))
        return runtime

    def create(self, name, runtime="system", arch="win64", windows="win10"):
        runtime = self._runtime_for_arch(runtime, arch)
        with self.store.transaction(write=True) as db:
            key = create_record(db, name, runtime["id"], arch, windows)
        return self.store.get("environments", key)

    def preferred_runtime(self, db):
        from .components import registered_wine
        return registered_wine(self.store, db) or "system"

    def standard(self, *, db=None, create=False, runtime=None):
        """Resolve and, if requested, reserve one shared 64-bit prefix atomically."""
        if db is None:
            with self.store.transaction(write=create) as conn:
                return self.standard(db=conn, create=create, runtime=runtime)
        default = self.store.preference(db, "default")
        if default == "separate":
            if create:
                raise Problem(tr("アプリごとに分ける設定です。先に標準の実行環境を選択してください。"))
            return None
        if not default and create:
            runtime_id = self.store.get("runtimes", runtime or self.preferred_runtime(db), db=db)["id"]
            default = create_record(db, available_name(db, "Windows"), runtime_id, "win64", "win11")
            self.store.set_preference(db, "default", default)
        if not default:
            return None
        env = self.store.get("environments", checked_id(default), db=db)
        if runtime and env["runtime"] != self.store.get("runtimes", runtime, db=db)["id"]:
            raise Problem(tr("標準環境は作成済みです。別の Wine を使うには新しい環境を作成してください。"))
        return env

    def defaults(self):
        with self.store.transaction() as db:
            env = self.standard(db=db)
            if env:
                return dict(env, mode="shared")
            separate = self.store.preference(db, "default") == "separate"
            return {"mode": "separate" if separate else "auto",
                    "name": tr("アプリごとに分ける") if separate else tr("Windows（初回に自動作成）")}

    def set_default(self, key=None, *, separate=False):
        with self.store.transaction(write=True) as db:
            if key is not None:
                env = self.store.get("environments", key, db=db)
                if env["arch"] != "win64":
                    raise Problem(tr("標準環境には 32 bit と 64 bit の両方を扱える win64 環境を選択してください。"))
                value = env["id"]
            else:
                value = "separate" if separate else ""
            self.store.set_preference(db, "default", value)
        return self.defaults()

    def gate(self, key, *, wait=False):
        return locked(self.paths.locks / (checked_id(key) + ".gate"), wait=wait)

    def lease(self, key, *, shared=False):
        return locked(self.paths.locks / (checked_id(key) + ".active"), shared=shared)

    @contextmanager
    def handoff(self, key, *, timeout=6):
        """Wait briefly for a concurrent launch, never retry sending a login link."""
        deadline = time.monotonic() + timeout
        with ExitStack() as locks:
            while True:
                try:
                    locks.enter_context(self.gate(key))
                    break
                except BlockingIOError:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise Problem(tr("ほかのアプリを準備中です。起動が終わってから、もう一度ログインしてください。")) from None
                    time.sleep(min(0.05, remaining))
            locks.enter_context(self.lease(key, shared=True))
            yield

    def prefix(self, env, *, create=False):
        """Bind the catalog to a private directory, never adopt a replacement."""
        path = self.paths.prefix(env["id"])
        if path.parent.resolve() != path.parent or path.is_symlink():
            raise Problem(tr("環境の保存先がシンボリックリンクに変わりました。"))
        if env["phase"] == "purging" and not path.exists() and not create:
            # A crash may have occurred after removal, before catalog cleanup.
            return None
        if env["inode"] is None:
            if not create:
                if path.exists():
                    raise Problem(tr("未登録のデータが環境の保存先にあります。内容を確認してください。"))
                return None
            path.mkdir(mode=0o700)
            info = path.stat()
            self.store.execute("UPDATE environments SET device=?, inode=? WHERE id=?",
                               info.st_dev, info.st_ino, env["id"])
            env.update(device=info.st_dev, inode=info.st_ino)
        if not path.is_dir() or private_dir(path) != path:
            raise Problem(tr("環境のフォルダーが見つかりません: {0}", path))
        st = path.stat()
        if (st.st_dev, st.st_ino) != (env["device"], env["inode"]):
            raise Problem(tr("作成時と異なる環境フォルダーです。自動で上書きしません。"))
        for part in ("drive_c", "dosdevices", "system.reg", "user.reg", "userdef.reg"):
            if (path / part).is_symlink():
                raise Problem(tr("環境の構造が不正です: {0}", part))
        if env["phase"] == "ready":
            self.verify(path, env["arch"])
        return path

    @staticmethod
    def verify(path, arch):
        if ((path / "dosdevices" / "c:").resolve() != path / "drive_c"
                or not (path / "drive_c" / "windows" / "system32").is_dir()):
            raise Problem(tr("環境の C ドライブが破損しています。バックアップを確認してください。"))
        for item in ("system.reg", "user.reg"):
            if not (path / item).is_file():
                raise Problem(tr("環境の {0} がありません。", item))
            with (path / item).open("rb") as f:
                if f"#arch={arch}".encode() not in f.read(1024).splitlines():
                    raise Problem(tr("{0} のアーキテクチャが環境と一致しません。", item))

    def wine(self, env):
        return Wine.detect(self.store.get("runtimes", env["runtime"]))

    @contextmanager
    def maintenance(self, key, *, archived=False):
        key = self.store.get("environments", key, include_archived=archived)["id"]
        try:
            with self.gate(key), self.lease(key):
                env = self.store.get("environments", key, include_archived=archived)
                path = self.prefix(env)
                if path:
                    self.wine(env).session(path, env["arch"]).wait_server(timeout=1)
                yield env, path
        except BlockingIOError as exc:
            raise Problem(tr("この環境は使用中です。実行状況を確認してください。")) from exc

    def configure(self, key, *, name=None, windows=None, runtime=None, accept_update=False):
        with self.maintenance(key) as (env, _):
            name = label(name) if name is not None else env["name"]
            windows = windows or env["windows"]
            check_options(env["arch"], windows)
            runtime = self._runtime_for_arch(runtime or env["runtime"], env["arch"])["id"]
            if env["inode"] is not None and runtime != env["runtime"]:
                raise Problem(tr("初期化した環境の Wine は切り替えられません。別の環境を作成してください。"))
            refresh = accept_update or runtime != env["runtime"] or windows != env["windows"]
            version = self.wine(env).signature if accept_update and env["inode"] is not None else env["version"]
            with self.store.transaction(write=True) as db:
                check_name(db, name, exclude=env["id"])
                db.execute(
                    "UPDATE environments SET name=?,windows=?,runtime=?,phase=?,version=? WHERE id=?",
                    (name, windows, runtime, "new" if refresh else env["phase"], version, env["id"]))
                if refresh:
                    db.execute("UPDATE apps SET trusted='' WHERE environment=?", (env["id"],))
            return self.store.get("environments", env["id"])

    def _menu(self, db, env, *, remove=False, hidden=False):
        from .desktop import update_menu
        apps = db.execute("SELECT id,name,path,arch FROM apps WHERE environment=?", (env["id"],))
        update_menu(self.store, apps, enabled=False if remove else None, hidden=hidden, forget_links=remove or hidden)

    def archive(self, key, *, restore=False):
        with self.maintenance(key, archived=restore) as (env, _):
            if bool(env["archived"]) != restore or env["phase"] == "purging":
                raise Problem(tr("この環境は現在の状態では変更できません。"))
            with self.store.transaction(write=True) as db:
                db.execute("UPDATE environments SET archived=? WHERE id=?", (int(not restore), env["id"]))
                if not restore and self.store.preference(db, "default") == env["id"]:
                    self.store.set_preference(db, "default", "")
                self._menu(db, env, hidden=not restore)

    def purge(self, key, confirmation):
        with self.maintenance(key, archived=True) as (env, path):
            if not env["archived"] or confirmation != env["id"]:
                raise Problem(tr("完全削除には削除済みの環境と、その環境の完全な ID が必要です。"))
            if path:
                if not shutil.rmtree.avoids_symlink_attacks:
                    raise Problem(tr("安全に削除できない保存先です。"))
                check_purge_mounts(path)
            with self.store.transaction(write=True) as db:
                db.execute("UPDATE environments SET phase='purging' WHERE id=?", (env["id"],))
                db.execute("DELETE FROM preferences WHERE key IN "
                           "(SELECT 'skip-links:' || id FROM apps WHERE environment=?)", (env["id"],))
                for kind in ("hidden-program", "drive"):
                    db.execute("DELETE FROM preferences WHERE key GLOB ?", (kind + ":" + env["id"] + ":*",))
                db.execute("DELETE FROM preferences WHERE key IN (?, ?, ?)",
                           ("home:" + env["id"], "fonts:" + env["id"], "resolve-cuda:" + env["id"]))
                self._menu(db, env, remove=True)
            if path:
                shutil.rmtree(path)
            self.store.execute("DELETE FROM environments WHERE id=? AND archived=1", env["id"])

    def stop(self, key):
        key = self.store.get("environments", key)["id"]
        try:
            with self.gate(key):
                env = self.store.get("environments", key)
                path = self.prefix(env)
                if path is None:
                    raise Problem(tr("この環境はまだ初期化されていません。"))
                from . import access
                running = self.store.query("SELECT path FROM jobs WHERE environment=? AND phase='running' "
                                           "AND ended IS NULL", key)
                if any((access.rule(self.store, job["path"]) or {}).get("files") for job in running):
                    raise Problem(tr("ファイルを制限しているアプリは、アプリの画面から終了してください。"))
                self.wine(env).session(path, env["arch"]).stop()
                # The same gate protects the transition from running to draining.
                # Parents that had already exited keep their original outcome.
                self.store.execute(
                    "UPDATE jobs SET phase='stopping' WHERE environment=? "
                    "AND phase IN ('running','waiting_exit') AND ended IS NULL",
                    key)
        except BlockingIOError as exc:
            raise Problem(tr("初期化または起動処理の完了を待ってください。")) from exc

    def prepare(self, env, output, progress, *, restricted=False):
        """Must run under gate. The worker takes a lease before dropping the gate."""
        wine = self.wine(env)
        if env["version"] and env["version"] != wine.signature:
            raise Problem(tr("Wine の版または場所が変わりました。バックアップ後、環境設定で更新を承認してください。"))
        path = self.prefix(env, create=True)
        from .fonts import complete_aliases, configure_session
        session = wine.session(path, env["arch"])
        settings = configure_session(self.store, env["id"], session)
        if env["phase"] == "ready":
            if not restricted:
                complete_aliases(self, env["id"], session, output, progress, settings)
            return session
        try:
            with self.lease(env["id"]):
                session.wait_server(timeout=1)
                self.store.execute("UPDATE environments SET phase='preparing',error='',version=? WHERE id=?",
                                   wine.signature, env["id"])
                try:
                    session.initialize(env["windows"], output, progress)
                    self.verify(path, env["arch"])
                except Exception as exc:
                    self.store.execute("UPDATE environments SET phase='failed',error=? WHERE id=?",
                                       str(exc), env["id"])
                    raise
                self.store.execute("UPDATE environments SET phase='ready' WHERE id=?", env["id"])
        except BlockingIOError as exc:
            raise Problem(tr("環境の設定中は別の処理を開始できません。")) from exc
        return session
