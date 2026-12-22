"""Launch supervision. A worker outlives the caller and watches one Wine session."""

import errno
import json
import logging
import os
import pty
import stat
import subprocess
import sys
import threading
import time
import tty
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from pathlib import Path

from . import diskmark, drives, processes, resolve
from .apps import Applications, compatible
from .common import (
    Problem,
    arguments,
    checked_id,
    digest,
    identifier,
    inspect_file,
    label,
    locked,
    working_directory,
)
from .diagnostics import (
    MONO_HINT,
    claude_download,
    decode_log,
    explain,
    failed_framework_install,
    installer_file,
)
from .environments import Environments
from .graphics import launch_session
from .locations import document, document_args
from .store import Store

PHASES = {
    "queued": "起動待ち", "checking": "環境を確認中", "initializing": "環境を初期化中",
    "configuring": "Windows を設定中", "starting": "起動中", "running": "実行中",
    "draining": "同じ環境のほかの処理が終わるのを待っています", "done": "終了", "failed": "エラー",
    "app_stopping": "停止処理中", "app_stopped": "アプリを停止しました",
    "stopping": "停止処理中", "stopped": "環境を停止しました", "lost": "監視が中断されました",
}
WARNING = ("このアプリはパソコン内のファイルを読み書きし、インターネットに接続できます。"
           "信頼できる配布元のファイルだけを開いてください。")
MAX_LOG = 4 * 1024 * 1024
TOOLS = {
    "desktop": ("デスクトップ", "explorer.exe", ("/desktop=WinHarbor,1280x720",)),
    "files": ("ファイル管理", "winefile.exe", ()),
    "uninstall": ("ソフトの追加と削除", "uninstaller.exe", ()),
    "tasks": ("タスク マネージャー", "taskmgr.exe", ()),
    "notepad": ("メモ帳", "notepad.exe", ()),
    "control": ("コントロール パネル", "control.exe", ()),
    "controllers": ("ゲーム コントローラー", "control.exe", ("joy.cpl",)),
}


def phase_label(job):
    if job["phase"] == "failed" and diskmark.possible_window_close(job):
        return "終了値を確認"
    return PHASES[job["phase"]]


@contextmanager
def _output(*, terminal=False):
    """Drain even after the log cap, otherwise a verbose application can deadlock."""
    # Node-based Windows apps treat Wine's anonymous pipe as a socket, then
    # abort at startup with EBADF. A raw PTY still lets us cap and drain output.
    read_fd, write_fd = pty.openpty() if terminal else os.pipe()
    if terminal:
        tty.setraw(write_fd)

    def collect():
        remaining = MAX_LOG
        with os.fdopen(read_fd, "rb", buffering=0) as stream:
            while True:
                try:
                    data = stream.read(65536)
                except OSError as exc:
                    if terminal and exc.errno == errno.EIO:
                        break  # Linux reports the last PTY slave closing as EIO.
                    raise
                if not data:
                    break
                if remaining > 0:
                    sys.stdout.buffer.write(data[:remaining])
                    sys.stdout.buffer.flush()
                    remaining -= len(data)
                    if remaining <= 0:
                        print("\n[WinHarbor] ログの上限に達したため、以降の出力を省略します。", flush=True)

    thread = threading.Thread(target=collect, daemon=True)
    thread.start()
    try:
        yield write_fd
    finally:
        os.close(write_fd)
        thread.join(timeout=2)


def _reap(process):
    # Reap local workers in a long-lived GUI. Exiting this thread must never kill Wine.
    threading.Thread(target=process.wait, daemon=True).start()


class Jobs:
    def __init__(self, store):
        self.store = store
        self.apps = Applications(store)
        self.envs = Environments(store)

    def tool(self, name, environment=None):
        """Run a built-in in the same session without registering a fake app."""
        env = (self.store.get("environments", environment) if environment
               else self.envs.standard(create=True))
        if env["phase"] != "ready":
            init = self.wait(self.submit(env), mode="session", timeout=600)
            if init["phase"] != "done":
                raise Problem(init["error"] or "環境の初期化に失敗しました。")
            env = self.store.get("environments", env["id"])
        title, program, args = TOOLS[name]
        folder = self.envs.prefix(env) / "drive_c/windows/system32"
        path = folder / program
        if path.resolve() != path:
            raise Problem("環境内の標準ツールがリンクに置き換わっています。")
        return self.submit(env, inspect_file(path), extra=args, tool=title)

    def open(self, info, *, environment=None, extra=(), fresh=False, game=None):
        """CLI/desktop routing. An explicit override is a one-off, not a rebind."""
        if fresh:
            if environment:
                raise Problem("新規作成と既存環境の指定は同時に使えません。")
            return self.run(self.apps.add(info, fresh=True), extra, expected=info, game=game)
        env, app = self.apps.suggest(info, environment)
        if app:
            return self.run(app, extra, expected=info, game=game)
        if env and self.store.query("SELECT id FROM apps WHERE path=?", info.path):
            return self.submit(env, info, extra=extra, game=game)
        app = self.apps.add(info, environment, reuse=True)
        return self.run(app, extra, expected=info, game=game)

    def file_changed(self, record, info):
        """A quick open is not a permanent grant of trust to a path or a shortcut."""
        if not record:
            return False
        expected = record["trusted"]
        if not expected:
            rows = self.store.query(
                "SELECT fingerprint FROM jobs WHERE app=? AND path=? AND fingerprint<>'' AND pid IS NOT NULL "
                "ORDER BY started DESC LIMIT 1", record["id"], info.path)
            expected = rows[0]["fingerprint"] if rows else ""
        return bool(expected and digest(info) != expected)

    def run(self, app, extra=(), *, expected=None, game=None, desktop=False, files=()):
        info = inspect_file(app["path"])
        if (expected and expected != info) or info.path != app["path"]:
            raise Problem("登録または確認したファイルが変更されました。もう一度選択してください。")
        env = self.store.get("environments", app["environment"])
        return self.submit(env, info, app=app, extra=extra, game=app["game"] if game is None else game,
                           expected_digest=app["trusted"] if desktop else None, files=files)

    def submit(self, env, info=None, *, app=None, extra=(), dependency=None,
               expected_digest=None, game=False, tool=None, mono=False, discord_setup=False, files=()):
        key = identifier()
        if info:
            compatible(env, info)
        name = label(dependency) if dependency is not None else None
        kind = "dependency" if name else (info.kind if info else "init")
        title = name or tool or (app["name"] if app else info.title if info else "環境の初期化")
        path = info.path if info else ""
        stored = json.loads(app["args"]) if app else []
        if files and (kind != "exe" or len(files) > 64):
            raise Problem("ファイルやフォルダーを渡せるのは EXE だけです。一度に 64 件まで選べます。")
        if files and installer_file(path):
            raise Problem("インストーラーには文書を渡せません。インストール後にアプリ本体を選んでください。")
        request = {
            "files": [document(path) for path in files],
            "identity": info.identity if info else None,
            "args": arguments(stored + list(extra)), "app": app,
            "cwd": working_directory(app["cwd"]) if app else "",
            "windows": env["windows"], "runtime": env["runtime"],
            "game": bool(game), "expected_digest": expected_digest, "mono": mono,
            "discord_setup": discord_setup,
        }
        # A job becomes visible only after its ownership lock is held. stdout/stderr
        # in the worker inherit that same open description, independent of PID reuse.
        with locked(self.store.paths.log(key)) as fd:
            self.store.execute(
                "INSERT INTO jobs(id,environment,env_name,app,title,path,kind,started,phase) "
                "VALUES (?,?,?,?,?,?,?,?,'queued')",
                key, env["id"], env["name"], app and app["id"], title, path, kind, time.time())
            try:
                entry = Path(__file__).absolute().parents[1]
                process = subprocess.Popen(
                    [sys.executable, "-I", str(entry), "_worker", key],
                    stdin=subprocess.PIPE, stdout=fd, stderr=fd, start_new_session=True, cwd="/")
                _reap(process)
                with process.stdin as pipe:
                    pipe.write(json.dumps(request).encode())
            except Exception as exc:
                self.store.update_job(key, phase="failed", error=str(exc), ended=time.time())
                raise
        return key

    def _supervised(self, key):
        # Shared probes cannot be mistaken for a worker by another reader.
        try:
            with locked(self.store.paths.log(key), shared=True, create=False):
                return False
        except BlockingIOError:
            return True
        except FileNotFoundError:
            return False

    def _refresh(self, item):
        if item["ended"] is None and not self._supervised(item["id"]):
            # The worker may have committed its final status and released the
            # log since this reader's SELECT. Never replace a completed result.
            self.store.execute("UPDATE jobs SET phase='lost', ended=?, error=? WHERE id=? AND ended IS NULL",
                               time.time(), "監視プロセスが見つかりません。環境内でアプリが続行中の可能性があります。",
                               item["id"])
            return self.store.get("jobs", item["id"])
        return item

    def get(self, key):
        return self._refresh(self.store.get("jobs", key))

    def follow_children(self, item, prefix, info, code):
        """Keep a verified successor actionable while preserving the original exit code."""
        try:
            for pid in processes.successors(prefix, item["id"], info):
                # A concurrent app or environment stop must win. Do not hold
                # a database transaction or the startup gate while waiting.
                if not self.store.execute(
                    "UPDATE jobs SET pid=?, code=? WHERE id=? AND phase='running' AND ended IS NULL",
                    pid, code, item["id"],
                ):
                    return
        except (Problem, OSError) as exc:
            print(f"[WinHarbor] 子プロセスを確認できません。環境の終了を待ちます。{exc}", flush=True)

    @contextmanager
    def _running_app(self, key):
        """Recheck the running job under the same gate as worker exit and cleanup."""
        key = checked_id(key)
        env_id = self.get(key)["environment"]
        try:
            with self.envs.gate(env_id):
                item = self.get(key)
                if (item["ended"] is not None or item["phase"] != "running" or not item["pid"]
                        or item["kind"] != "exe" or not self._supervised(key)):
                    raise Problem("実行中のアプリを選んでください。")
                prefix = self.envs.prefix(self.store.get("environments", env_id))
                if not prefix:
                    raise Problem("実行環境が見つかりません。")
                yield item, prefix
        except BlockingIOError as exc:
            raise Problem("アプリの起動や終了が完了してからお試しください。") from exc

    def present(self, key):
        """Request activation only. No process is started if the window is absent."""
        with self._running_app(key) as (item, prefix):
            return processes.present(item, prefix)

    def present_existing(self, app):
        """Prefer the newest visible window; a later launcher may have no window of its own."""
        for job in self.list(active=True, environment=app["environment"]):
            if (job["kind"] == "exe" and job["phase"] == "running"
                    and job["app"] == app["id"] and job["path"] == app["path"]):
                try:
                    if self.present(job["id"]):
                        return True
                except Problem:
                    # A normal exit may win the race between listing and activation.
                    if self.get(job["id"])["phase"] == "running":
                        raise
        return False

    def stop(self, key, *, force=False):
        with self._running_app(key) as (item, prefix):
            if not processes.stop(item, prefix, force=force):
                return False
            if force:
                self.store.update_job(item["id"], phase="app_stopping")
        return True

    def recent_failures(self, *, details=False):
        """Show a shortcut to the last failed attempt, only for the same EXE and prefix."""
        recent = self.store.query(
            "SELECT id,app,path,environment,phase,code,error,fingerprint FROM jobs WHERE app IS NOT NULL "
            "ORDER BY started DESC, rowid DESC LIMIT 100")
        latest = {}
        for item in recent:
            latest.setdefault((item["app"], item["path"], item["environment"]), item)
        # Some installers report a confirmed rollback despite returning zero.
        # Show it even while another program keeps the shared prefix busy.
        return {key: job if details else (job["id"], job["code"]) for key, job in latest.items()
                if job["phase"] in ("failed", "lost")
                or (job["phase"] == "draining" and (job["code"] or job["error"]))}

    def list(self, *, active=False, environment=None, dependencies=False, limit=100):
        conditions, params = [], []
        if active:
            conditions.append("ended IS NULL")
        if environment:
            conditions.append("environment=?")
            params.append(environment)
        if dependencies:
            conditions.append("kind='dependency'")
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        rows = self.store.query(
            f"SELECT * FROM jobs{where} ORDER BY started DESC LIMIT ?", *params, -1 if active else limit)
        rows = [self._refresh(item) for item in rows]
        return [r for r in rows if not active or r["ended"] is None]

    def _read(self, key):
        path = self.store.paths.log(key)
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            st = os.fstat(f.fileno())
            if st.st_nlink != 1 or st.st_uid != os.getuid() or not stat.S_ISREG(st.st_mode):
                raise Problem("通常のログファイルを確認できません。")
            return decode_log(f.read(MAX_LOG + 65536))

    def report(self, key):
        row = self.get(key)
        try:
            output = self._read(key)
        except FileNotFoundError:
            # A lost worker may have lost its log too. Keep the catalog's
            # interruption notice available to diagnose, even without output.
            if row["phase"] != "lost":
                raise
            output = ""
        message = row["error"]
        # An interrupted supervisor isn't proof that the program failed.
        if row["phase"] != "lost":
            prefix = self.store.paths.prefix(row["environment"])
            message = explain(output, failed=bool(row["code"] or message), prefix=prefix, path=row["path"],
                              code=row["code"], fingerprint=row["fingerprint"]) or message
            if not message:
                message = diskmark.measurement_note(output, row["code"], row["fingerprint"])
        return {"id": key, "phase": row["phase"], "code": row["code"], "message": message,
                "output": output}

    def log(self, key):
        report = self.report(key)
        if report["message"]:
            return f'[WinHarbor] {report["message"]}\n\n{report["output"]}'
        return report["output"]

    def cached_claude(self, path):
        for row in self.store.query(
            "SELECT j.id, j.environment FROM jobs j JOIN environments e ON j.environment=e.id "
            "WHERE j.path=? AND e.archived=0 ORDER BY j.started DESC LIMIT 12", str(path)
        ):
            try:
                output = self._read(row["id"])
            except FileNotFoundError:
                continue
            found, _ = claude_download(self.store.paths.prefix(row["environment"]), output)
            if found and "Download complete:" in output:
                return found
        return None

    def wait(self, key, *, mode="parent", progress=None, timeout=None):
        deadline = None if timeout is None else time.monotonic() + timeout
        previous = None
        while True:
            row = self.get(key)
            if previous != row["phase"] and progress:
                progress(row)
            previous = row["phase"]
            # A worker writes its final row just before it releases the log.
            # Session callers must be able to take ownership as soon as we return.
            if ((row["ended"] is not None and (mode != "session" or not self._supervised(key)))
                    or (mode == "parent" and row["code"] is not None)
                    or (mode == "started" and row["pid"] is not None)):
                return row
            if deadline is not None and time.monotonic() >= deadline:
                raise Problem(f"待機期限を過ぎました。処理は継続しています。実行 ID: {key}")
            time.sleep(0.12)


def supervise(key):
    """Private worker entry point. Only the Wine loader starts Windows processes."""
    from . import browser
    checked_id(key)
    store = Store()
    if not os.path.samestat(os.fstat(1), store.paths.log(key).stat()):
        raise Problem("監視プロセスの呼び出し方が不正です。")
    if store.execute("UPDATE jobs SET phase='checking' WHERE id=? AND phase='queued'", key) != 1:
        raise Problem("実行リクエストは既に処理されています。")
    row = store.get("jobs", key)
    envs = Environments(store)

    def progress(phase, **kwargs):
        store.update_job(key, phase=phase, **kwargs)
        label = phase_label(store.get("jobs", key)) if phase == "failed" else PHASES[phase]
        print(f"[WinHarbor] {label}", flush=True)

    try:
        request = json.load(sys.stdin)
        env_id = row["environment"]
        with ExitStack() as stack:
            electron = bool(row["path"]) and (Path(row["path"]).parent / "resources/app.asar").is_file()
            output = stack.enter_context(_output(terminal=electron))
            with envs.gate(env_id, wait=True):
                env = store.get("environments", env_id)
                if env["windows"] != request["windows"] or env["runtime"] != request["runtime"]:
                    raise Problem("起動前に環境設定が変更されました。もう一度お試しください。")
                if row["app"] and store.get("apps", row["app"]) != request["app"]:
                    raise Problem("起動前にアプリの登録が変更されました。もう一度お試しください。")
                session = envs.prepare(env, output, progress)
                if row["kind"] == "init":
                    progress("done", ended=time.time(), code=0)
                    return 0
                mono = request.get("mono", False)
                discord_setup = request.get("discord_setup", False)
                info = inspect_file(row["path"])
                cuda = resolve.supported(info) and resolve.configured(store, session.prefix)
                try:
                    # The first Wine client determines how wineserver reads
                    # System32. Keep the Resolve runtime out of other clients.
                    stack.enter_context(envs.lease(env_id, shared=not (mono or discord_setup or cuda)))
                except BlockingIOError as exc:
                    raise Problem("この環境は使用中です。アプリやインストーラーを閉じてからやり直してください。") from exc
                if info.path != row["path"] or list(info.identity) != request["identity"]:
                    raise Problem("起動前にファイルが変更されました。もう一度選択してください。")
                compatible(env, info)
                # Determine this before a self-deleting installer disappears.
                setup = row["kind"] in ("dependency", "msi") or installer_file(info.path)
                if row["kind"] == "dependency" or request.get("expected_digest") is not None:
                    fingerprint = digest(info)
                    if request.get("expected_digest") and request["expected_digest"] != fingerprint:
                        raise Problem("確認後にファイルが変更されました。実行を中止します。")
                    store.update_job(key, fingerprint=fingerprint)
                    if mono:
                        from . import wine_mono
                        wine_mono.before_install(session, fingerprint)
                if discord_setup:
                    from . import discord
                    discord.before_setup(session, output)
                progress("starting")
                game = request.get("game", False)
                if game:
                    if info.kind != "exe":
                        raise Problem("ゲーム用 DirectX は EXE にだけ使用できます。")
                    print("[WinHarbor] ゲーム用 DirectX · DXVK / VKD3D-Proton", flush=True)
                args = arguments(request["args"] + document_args(session.prefix, request.get("files", ()), store=store))
                if row["app"] and Path(info.path).name == "Discord.exe":
                    from . import discord
                    if discord.first_run(store, session.prefix, info):
                        args = ["--squirrel-firstrun", *args]
                if cuda:
                    session.wait_server(timeout=8)
                    launch = resolve.launch(store, env, session, info, stack=stack)
                else:
                    launch = launch_session(store, env, session, game=game)
                if row["kind"] == "exe":
                    # A per-application tag or preload must not affect later
                    # session helpers, even when launch_session returned session.
                    launch = replace(launch, env=launch.env.copy())
                    if diskmark.prepare(info, launch.env, stack):
                        store.update_job(key, fingerprint=diskmark.DISKMARK)
                    launch.env["WINHARBOR_JOB"] = processes.launch_tag(key, info)
                    stack.enter_context(processes.program_windows(info, launch.env["WINHARBOR_JOB"]))
                try:
                    if row["app"]:
                        browser.start(store, request["app"])
                    pins = drives.routes(store, session.prefix) if info.kind == "msi" else ()
                    child = launch.start(info, args, working_directory(request["cwd"]), output, pins=pins)
                except Exception:
                    if row["app"]:
                        browser.finish(store, row["app"])
                    raise
                progress("running", pid=child.pid)
            code = child.wait()
            print(f"[WinHarbor] 親の終了値 {code}", flush=True)
            # A launcher may give its own window and login session to a second
            # instance. Other executables sharing the server are independent.
            if row["kind"] == "exe" and code == 0:
                Jobs(store).follow_children(row, session.prefix, info, code)
            check_setup = setup and not code
            failure = MONO_HINT if check_setup and failed_framework_install(Jobs(store)._read(key)) else ""
            with envs.gate(env_id, wait=True):
                phase = store.get("jobs", key)["phase"]
                stopped = {"app_stopping": "app_stopped", "stopping": "stopped"}.get(phase)
                progress("app_stopped" if stopped == "app_stopped" else
                         "stopping" if stopped else "draining", code=code, error="" if stopped else failure)
                if row["app"]:
                    browser.finish(store, row["app"])
            session.wait_server()
            if mono and not code and not stopped:
                wine_mono.verify_install(session)
        # A bootstrapper can report success before the installer rolls back.
        # At this point the server and the job's output collector have drained.
        if check_setup and not stopped and not failure and failed_framework_install(Jobs(store)._read(key)):
            failure = MONO_HINT
        if stopped:
            progress(stopped, ended=time.time())
        elif code or failure:
            message = failure or Jobs(store).report(key)["message"]
            progress("failed", ended=time.time(),
                     error=message or f"親プロセスの終了値 {code}。ログを確認してください。")
        else:
            progress("done", ended=time.time())
        return 0
    except Exception as exc:
        if isinstance(exc, (Problem, OSError, ValueError)):
            print(f"[WinHarbor] {exc}", flush=True)
        else:
            logging.getLogger(__name__).exception("Windows アプリの監視中に予期しないエラーが発生しました")
        progress("failed", ended=time.time(), error=str(exc))
        return 1
