"""Registration and deterministic environment selection for local files."""

import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from . import documents, file_support, registry, start_menu
from .common import (
    FileInfo,
    Problem,
    arguments,
    digest,
    identifier,
    inspect_file,
    label,
    search_key,
    working_directory,
)
from .desktop import document_settings, update_menu
from .diagnostics import installer_file, is_installer
from .environments import Environments, available_name, create_record
from .i18n import error_text, join_messages, tr
from .locations import shared_folder, valid_component
from .pe_resources import description


def compatible(env, info):
    if env["arch"] == "win32" and info.arch == "x64":
        raise Problem(tr("64 bit アプリには win64 の実行環境を選んでください。"))


def unavailable_paths(paths):
    """A disconnected or unreadable drive must not hide the rest of the library."""
    result = {}
    for path in paths:
        try:
            if not stat.S_ISREG(Path(path).stat().st_mode):
                result[path] = "missing"
        except (FileNotFoundError, NotADirectoryError):
            result[path] = "missing"
        except OSError:
            result[path] = "inaccessible"
    return result


def _folder(path, enabled):
    if not enabled:
        return None
    folder = Path(path).parent
    if shared_folder(folder):
        raise Problem(tr("共有にはアプリ専用のフォルダーを選択してください。"))
    return str(folder)


def discovered_name(info):
    # Keep the filename for Wine utilities and unhelpful / duplicate labels.
    # The actual path and architecture are always presented for confirmation.
    if not info.wine_builtin:
        if file_support.setup_product(info.path):
            return file_support.display_name(info)
        local = start_menu.local_title(info.path)
        if local and local != info.title:
            try:
                return label(local)
            except Problem:
                pass
        title = description(info.path)
        if title and not title.lower().endswith(".exe"):
            try:
                return label(title)
            except Problem:
                pass
    return file_support.display_name(info)


@dataclass(frozen=True)
class Program:
    """A search result, with the exact file and its owning C: drive."""

    info: FileInfo
    name: str
    environment: str
    env_name: str

    @property
    def path(self):
        return self.info.path

    def details(self):
        return {"path": self.path, "name": self.name, "arch": self.info.arch,
                "builtin": self.info.wine_builtin, "environment": self.environment, "env_name": self.env_name}


_SETUP_SUFFIX = re.compile(search_key(
    r"setup|install(?:er)?|セットアップ|インストーラー?|windows|win(?:32|64)|x(?:86|64)|amd64|arm64|v?\d+"
))


def _product_key(value):
    return re.sub(r"[\W_]+", "", search_key(value))


def setup_matches(title, programs):
    """Rank by name only. A match cannot establish origin or grant trust."""
    names = [(_product_key(item.name), _product_key(Path(item.path).stem)) for item in programs]
    words = re.findall(r"[^\W_]+", search_key(title))
    # Preserve numbers that belong to a product name. Try the longest name first.
    while words:
        key = "".join(words)
        matches = [item for item, aliases in zip(programs, names) if key in aliases]
        if matches:
            return matches
        if not _SETUP_SUFFIX.fullmatch(words[-1]):
            break
        words.pop()
    return []


def recommended_programs(prefix, title, programs, warnings):
    """Combine independent installation hints, but never add an application silently."""
    named = setup_matches(title, programs)
    if len(named) == 1 or len(programs) < 2:
        return named
    eligible = named or programs
    try:
        shortcuts = {str(path) for path in start_menu.programs(prefix)}
        registered = {str(path) for path in registry.programs(prefix)}
    except (OSError, Problem) as exc:
        warnings.append(str(exc))
        return named
    for evidence in (shortcuts & registered, shortcuts | registered):
        candidates = [item for item in eligible if item.path in evidence]
        if len(candidates) == 1:
            return candidates
    return named


def _hidden_key(env_id, path):
    return f"hidden-program:{env_id}:{path}"


class Applications:
    def __init__(self, store):
        self.store = store

    def list(self):
        return self.store.query(
            "SELECT a.*,e.name AS env_name,EXISTS(SELECT 1 FROM game_mode WHERE app=a.id) AS game, "
            "EXISTS(SELECT 1 FROM app_controls WHERE app=a.id) AS app_controls "
            "FROM apps a JOIN environments e ON a.environment=e.id "
            "WHERE e.archived=0 ORDER BY a.rowid")

    def _contained(self, db, info):
        path = Path(info.path)
        root = self.store.paths.prefixes
        if not path.is_relative_to(root):
            return None
        parts = path.relative_to(root).parts
        if len(parts) < 3 or parts[1] != "drive_c":
            raise Problem(tr("管理フォルダー内では各環境の C ドライブにあるアプリだけを起動できます。"))
        return self.store.get("environments", parts[0], db=db)

    def _resolve(self, db, info, requested=None):
        """Exact registration, managed C: drive, then longest opted-in folder."""
        owner = self._contained(db, info)
        record = db.execute("SELECT * FROM apps WHERE path=?", (info.path,)).fetchone()
        app = self.store.get("apps", record["id"], db=db) if record else None
        if requested:
            env = self.store.get("environments", requested, db=db)
        elif app:
            env = self.store.get("environments", app["environment"], db=db)
        elif owner:
            env = owner
        else:
            parent = Path(info.path).parent
            for folder in (parent, *parent.parents):
                match = db.execute("SELECT environment FROM apps WHERE folder=? LIMIT 1",
                                   (str(folder),)).fetchone()
                if match and not shared_folder(folder):
                    env = self.store.get("environments", match[0], db=db)
                    break
            else:
                return Environments(self.store).standard(db=db), None
        if owner and owner["id"] != env["id"]:
            raise Problem(tr("別の環境の C ドライブにあるアプリは共有できません。"))
        if app and app["environment"] != env["id"]:
            app = None
        return env, app

    def suggest(self, info, requested=None):
        with self.store.transaction() as db:
            return self._resolve(db, info, requested)

    def add(self, info, environment=None, *, name=None, cwd="", args=(), share=False,
            fresh=False, reuse=False, trusted="", game=False, menu=False, file_types=None, multiple=None,
            app_controls=False):
        name = label(file_support.display_name(info) if name is None else name)
        cwd = working_directory(cwd)
        args = json.dumps(arguments(args), ensure_ascii=False)
        folder = _folder(info.path, share)
        key = identifier()
        with self.store.transaction(write=True) as db:
            env, app = self._resolve(db, info, environment)
            if reuse and app and not fresh:
                # An explicit re-import from Games changes the DLLs used to run
                # this program. Keep its settings but ask again on the next launch.
                if game and not app["game"]:
                    self._game(db, app["id"], info, env, True)
                    db.execute("UPDATE apps SET trusted='' WHERE id=?", (app["id"],))
                    app = self.store.get("apps", app["id"], db=db)
                if file_types:
                    old, _ = document_settings(self.store, app["id"])
                    groups = dict.fromkeys(documents.groups(old) + documents.groups(file_types))
                    file_types = ",".join(groups) or None
                if menu or file_types:
                    update_menu(self.store, [app], enabled=True, group=file_types, multiple=multiple)
                return app
            if db.execute("SELECT 1 FROM apps WHERE path=?", (info.path,)).fetchone():
                raise Problem(tr("このパスは登録済みです。アプリ設定から実行環境を変更できます。"))
            if fresh and self._contained(db, info):
                raise Problem(tr("このアプリは保存先の環境を使用してください。"))
            if not env and not fresh and self.store.preference(db, "default") != "separate":
                env = Environments(self.store).standard(db=db, create=True)
            if fresh or not env:
                runtime = Environments(self.store).preferred_runtime(db)
                env_id = create_record(db, available_name(db, info.title), runtime, "win64", "win10")
                env = self.store.get("environments", env_id, db=db)
            compatible(env, info)
            self._check_folder(db, folder, env["id"], key)
            db.execute("INSERT INTO apps VALUES (?,?,?,?,?,?,?,?,?)",
                       (key, name, info.path, env["id"], info.arch, cwd, args, folder, trusted))
            self._game(db, key, info, env, game)
            self._controls(db, key, info, app_controls)
            db.execute("DELETE FROM preferences WHERE key=?", (_hidden_key(env["id"], info.path),))
            record = self.store.get("apps", key, db=db)
            if menu or file_types:
                update_menu(self.store, [record], enabled=True, group=file_types, multiple=multiple)
            return record

    @staticmethod
    def _game(db, key, info, env, enabled):
        if enabled:
            if info.kind != "exe" or env["arch"] != "win64":
                raise Problem(tr("ゲーム用 DirectX は 64 bit 環境に登録した EXE に設定できます。"))
            if db.execute("INSERT OR IGNORE INTO game_mode(app) VALUES (?)", (key,)).rowcount:
                db.execute("INSERT OR IGNORE INTO game_library(app) VALUES (?)", (key,))
        else:
            db.execute("DELETE FROM game_mode WHERE app=?", (key,))

    @staticmethod
    def _controls(db, key, info, enabled):
        if enabled:
            if info.kind != "exe" or installer_file(info.path):
                raise Problem(tr("タイトルバーの設定はアプリ本体の EXE を選んでください。"))
            db.execute("INSERT INTO app_controls(app) VALUES (?) ON CONFLICT DO NOTHING", (key,))
        else:
            db.execute("DELETE FROM app_controls WHERE app=?", (key,))

    def confirm(self, record, info, *, game, fingerprint, selection=None):
        """Apply a file-manager confirmation only to the exact settings the user saw."""
        key = record["id"]
        with self.store.transaction(write=True) as db:
            if record != self.store.get("apps", key, db=db) or info.path != record["path"]:
                raise Problem(tr("確認中にアプリの設定が変更されました。もう一度開いてください。"))
            if selection:
                # Digest calculation may take time. Check the shortcut again
                # under the same write lock used by shortcut edits.
                group, multiple = document_settings(self.store, key, verify=True)
                documents.selected_files(group, selection.checked_paths(), multiple=multiple)
                if inspect_file(info.path) != info:
                    raise Problem(tr("確認中にアプリ本体が変更されました。もう一度選んでください。"))
            env = self.store.get("environments", record["environment"], db=db)
            self._game(db, key, info, env, game)
            db.execute("UPDATE apps SET trusted=? WHERE id=?", (fingerprint, key))
            return self.store.get("apps", key, db=db)

    @staticmethod
    def _check_folder(db, folder, environment, key):
        if folder and db.execute(
            "SELECT 1 FROM apps WHERE folder=? AND environment<>? AND id<>?",
            (folder, environment, key)
        ).fetchone():
            raise Problem(tr("このフォルダーは既に別の環境で共有されています。"))

    def edit(self, key, *, name=None, environment=None, cwd=None, args=None, share=None,
             path=None, trust=None, game=None, menu=None, documents=None, multiple=None, relocation=None,
             app_controls=None, listed_game=None):
        before = self.store.get("apps", key)
        info = inspect_file(path or before["path"])
        name = label(name if name is not None else before["name"])
        cwd = working_directory(before["cwd"] if cwd is None else cwd)
        values = json.loads(before["args"]) if args is None else args
        args = json.dumps(arguments(values), ensure_ascii=False)
        folder = _folder(info.path, bool(before["folder"]) if share is None else share)
        fingerprint = digest(info) if trust else ""
        with self.store.transaction(write=True) as db:
            if before != self.store.get("apps", before["id"], db=db):
                raise Problem(tr("別の操作で登録が変更されました。もう一度開いてください。"))
            if relocation:
                self._check_relocation(db, before, info, *relocation)
            taken = db.execute("SELECT name FROM apps WHERE path=? AND id<>?", (info.path, before["id"])).fetchone()
            if taken:
                raise Problem(tr("このファイルは「{0}」として登録済みです。別のファイルを選んでください。", taken["name"]))
            self.store.get("environments", before["environment"], db=db)
            env, _ = self._resolve(db, info, environment or before["environment"])
            compatible(env, info)
            self._check_folder(db, folder, env["id"], before["id"])
            db.execute("UPDATE apps SET name=?,path=?,environment=?,arch=?,cwd=?,args=?,folder=?,"
                       "trusted=? WHERE id=?", (name, info.path, env["id"], info.arch, cwd, args,
                                              folder, fingerprint, before["id"]))
            self._game(db, before["id"], info, env, before["game"] if game is None else game)
            if listed_game is not None:
                if listed_game and info.kind == "exe":
                    db.execute("INSERT OR IGNORE INTO game_library(app) VALUES (?)", (before["id"],))
                else:
                    db.execute("DELETE FROM game_library WHERE app=?", (before["id"],))
            moved = before["path"] != info.path or before["environment"] != env["id"]
            if moved or app_controls is not None:
                self._controls(db, before["id"], info, app_controls)
            app = self.store.get("apps", before["id"], db=db)
            if moved:
                db.execute("DELETE FROM preferences WHERE key=?", ("skip-links:" + app["id"],))
            if moved or menu is not None or documents is not None or multiple is not None or before["name"] != app["name"]:
                update_menu(self.store, [app], enabled=menu, forget_links=moved, group=documents, multiple=multiple)
            return app

    @staticmethod
    def _check_relocation(db, before, info, original, selected):
        if before != original or info != selected or inspect_file(info.path) != selected:
            raise Problem(tr("確認中にアプリが変わりました。もう一度選んでください。"))
        old_path = before["path"]
        reason = unavailable_paths([old_path]).get(old_path)
        if reason == "inaccessible":
            raise Problem(tr("元の場所にアクセスできません。接続やアクセス権を確認してください。"))
        if not reason:
            raise Problem(tr("元の場所にアプリがあります。一覧から開き直してください。"))
        if db.execute("SELECT 1 FROM jobs WHERE app=? AND ended IS NULL", (before["id"],)).fetchone():
            raise Problem(tr("アプリが終了してから場所を変更してください。"))
        if db.execute("SELECT 1 FROM apps WHERE path=?", (info.path,)).fetchone():
            raise Problem(tr("このアプリは既に登録されています。一覧から開いてください。"))

    def relocate(self, original, selected):
        """Repair a moved EXE without granting the replacement access to old shortcuts."""
        if is_installer(original) or selected.kind != "exe" or installer_file(selected.path):
            raise Problem(tr("インストーラーではなく、アプリ本体の .exe を選んでください。"))
        # An explicit working directory follows the EXE only if it was its own
        # folder. Never redirect an unrelated directory or inherit a folder rule.
        cwd = "" if original["cwd"] == str(Path(original["path"]).parent) else original["cwd"]
        return self.edit(original["id"], path=selected.path, share=False, trust=False, cwd=cwd,
                         relocation=(original, selected))

    def shortcut(self, key, *, remove=False, documents=None, multiple=None):
        with self.store.transaction(write=True) as db:
            app = self.store.get("apps", key, db=db)
            self.store.get("environments", app["environment"], db=db)
            update_menu(self.store, [app], enabled=not remove, group=documents, multiple=multiple)
            return {"name": app["name"], "phase": tr("メニューから削除しました") if remove else tr("メニューに追加しました")}

    def offer_documents(self, app, info, previous, groups, *, multiple=None):
        """Add only the types the user chose in the file-open dialog."""
        with self.store.transaction(write=True) as db:
            key = app["id"]
            self.store.get("environments", app["environment"], db=db)
            if (self.store.get("apps", key, db=db) != app or inspect_file(app["path"]) != info
                    or document_settings(self.store, key) != previous):
                raise Problem(tr("アプリかファイルの設定が変わりました。もう一度選び直してください。"))
            old, _ = previous
            group = ",".join(([old] if old != "none" else []) + list(groups))
            update_menu(self.store, [app], enabled=True, group=group, multiple=multiple)

    def remove(self, key):
        with self.store.transaction(write=True) as db:
            app = self.store.get("apps", key, db=db)
            self.store.get("environments", app["environment"], db=db)
            db.execute("DELETE FROM apps WHERE id=?", (app["id"],))
            if Path(app["path"]).is_relative_to(self.store.paths.prefix(app["environment"]) / "drive_c"):
                self.store.set_preference(db, _hidden_key(app["environment"], app["path"]), "1")
            db.execute("DELETE FROM preferences WHERE key=?", ("skip-links:" + app["id"],))
            update_menu(self.store, [app], enabled=False, forget_links=True)

    def hide(self, item):
        with self.store.transaction(write=True) as db:
            self.store.get("environments", item.environment, db=db)
            self.store.set_preference(db, _hidden_key(item.environment, item.path), "1")

    def register(self, item, *, game=False, menu=False, file_types=None, multiple=None):
        env = self.store.get("environments", item.environment)
        prefix = Environments(self.store).prefix(env)
        if (not prefix or env["phase"] != "ready" or not Path(item.path).is_relative_to(prefix / "drive_c")
                or inspect_file(item.path) != item.info):
            raise Problem(tr("検索したアプリが変更されました。もう一度アプリを探してください。"))
        return self.add(item.info, item.environment, name=item.name, game=game, menu=menu,
                        file_types=file_types, multiple=multiple)

    def scan(self, environments=None, *, menu_only=False):
        """Keep results from healthy drives if another drive is unavailable."""
        if environments is None:
            environments = [env for env in Environments(self.store).list() if env["phase"] == "ready"]
        registered = {row["path"] for row in self.store.query("SELECT path FROM apps")}
        hidden = set()
        if menu_only:
            hidden = {row["key"] for row in self.store.query(
                "SELECT key FROM preferences WHERE key GLOB 'hidden-program:*'")}
        results, warnings = [], []
        for env in environments:
            try:
                for info in self._candidates(env, registered, menu_only=menu_only, warnings=warnings):
                    if _hidden_key(env["id"], info.path) not in hidden:
                        results.append(Program(info, discovered_name(info), env["id"], env["name"]))
            except (Problem, OSError) as exc:
                warnings.append(tr("{0} を検索できませんでした。{1}", env['name'], error_text(exc)))
        results.sort(key=lambda item: (item.info.wine_builtin, item.name.casefold(), item.env_name, item.path))
        return results, warnings

    def discover(self, env=None, *, menu_only=False, warn=None):
        items, warnings = self.scan([env] if env else None, menu_only=menu_only)
        if warnings:
            problem = Problem(join_messages("", "\n", warnings))
            if not items or warn is None:
                raise problem
            warn(error_text(problem))
        return [item.details() for item in items]

    def recent_programs(self, env, started, *, warnings=None):
        """Offer likely additions. A timestamp alone cannot prove which process installed a file."""
        # Installers frequently preserve mtime from their archive. The inode's
        # change time reflects the local write, even for files dated years ago.
        since = int(started * 1_000_000_000)
        registered = {row["path"] for row in self.store.query("SELECT path FROM apps")}
        found = [info for info in self._candidates(env, registered, warnings=warnings)
                 if not info.wine_builtin and info.identity[-1] >= since
                 and not start_menu.auxiliary(Path(info.path).stem) and not installer_file(info.path)]
        # Preserve menu/registry order. The caller ranks matches by the
        # installer name or declared file types, including unlisted apps.
        return found

    def _candidates(self, env, registered, *, menu_only=False, warnings=None):
        """Return candidates only. Never execute registry commands or follow user links."""
        if env["phase"] != "ready" or not (path := Environments(self.store).prefix(env)):
            raise Problem(tr("先にこの実行環境を初期化してください。"))
        root = path / "drive_c"
        seen = set(registered)

        def entries():
            # A damaged menu must not prevent a manual scan of Program Files.
            for source in (start_menu.programs, registry.programs, start_menu.local_programs):
                try:
                    yield from source(path)
                except (Problem, OSError) as exc:
                    if warnings is None:
                        raise
                    warnings.append(tr("{0} の候補を一部読み取れませんでした。{1}", env['name'], error_text(exc)))

        for candidate in entries():
            if str(candidate) in seen:
                continue
            try:
                if not candidate.is_file() or candidate.resolve(strict=True) != candidate:
                    continue
                info = inspect_file(candidate)
                compatible(env, info)
            except (Problem, FileNotFoundError):
                continue
            if info.path == str(candidate) and not info.wine_builtin and not installer_file(info.path):
                seen.add(info.path)
                yield info
        if menu_only:
            return

        roots = [root / "Program Files", root / "Program Files (x86)",
                 root / "WinHarbor Packages", root / "WinHarbor Apps"]
        users = root / "users"
        if users.is_dir() and not users.is_symlink():
            roots.extend(p / "AppData/Local/Programs" for p in users.iterdir() if not p.is_symlink())
        visited = 0
        for top in roots:
            if not top.is_dir() or top.resolve() != top:
                continue
            for folder, dirs, files in os.walk(top, followlinks=False, onerror=_raise):
                visited += 1
                if visited > 20000:
                    raise Problem(tr("検索対象が多すぎます。必要なアプリの .exe を直接選んでください。"))
                dirs.sort()
                for name in sorted(files):
                    path = Path(folder) / name
                    if (path.suffix.lower() != ".exe" or str(path) in seen
                            or not valid_component(name) or path.is_symlink() or name.lower().startswith(("unins", "unwise"))):
                        continue
                    try:
                        info = inspect_file(path)
                        compatible(env, info)
                    except (Problem, FileNotFoundError):
                        continue  # Ignore DLLs, invalid files and disappearing installer temporaries.
                    if info.path == str(path):
                        yield info


def _raise(exc):
    raise exc
