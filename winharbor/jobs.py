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
from pathlib import Path

from . import diskmark, documents, log_storage, processes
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
    shutdown_hint,
)
from .environments import Environments
from .i18n import tr
from .locations import document
from .store import Store

PHASES = {
    "queued": tr("起動待ち"), "checking": tr("環境を確認中"), "initializing": tr("環境を初期化中"),
    "configuring": tr("Windows を設定中"), "starting": tr("起動中"), "running": tr("実行中"),
    "waiting_exit": tr("前のアプリの終了を待っています…"),
    "draining": tr("同じ環境のほかの処理が終わるのを待っています"), "done": tr("終了"), "failed": tr("エラー"),
    "app_stopping": tr("停止処理中"), "app_stopped": tr("アプリを停止しました"),
    "stopping": tr("停止処理中"), "stopped": tr("環境を停止しました"), "lost": tr("監視が中断されました"),
}
WARNING = (tr("このアプリはパソコン内のファイルを読み書きし、インターネットに接続できます。"
           "信頼できる配布元のファイルだけを開いてください。"))
MAX_LOG = 4 * 1024 * 1024
TOOLS = {
    "desktop": (tr("デスクトップ"), "explorer.exe", ("/desktop=WinHarbor,1280x720",)),
    "files": (tr("ファイル管理"), "winefile.exe", ()),
    "uninstall": (tr("ソフトの追加と削除"), "uninstaller.exe", ()),
    "tasks": (tr("タスク マネージャー"), "taskmgr.exe", ()),
    "notepad": (tr("メモ帳"), "notepad.exe", ()),
    "control": (tr("コントロール パネル"), "control.exe", ()),
    "controllers": (tr("ゲーム コントローラー"), "control.exe", ("joy.cpl",)),
}


def launch_failed(job):
    """A nonzero exit can precede the shared Wine server shutting down."""
    return job["phase"] in ("failed", "lost") or (
        job["phase"] == "draining" and bool(job["code"] or job["error"])
    )


def phase_label(job):
    if job["phase"] == "failed" and diskmark.possible_window_close(job):
        return tr("終了値を確認")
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

    def file_changed(self, record, info, *, fingerprint=None):
        """A quick open is not a permanent grant of trust to a path or a shortcut."""
        if not record:
            return False
        expected = record["trusted"]
        if not expected:
            rows = self.store.query(
                "SELECT fingerprint FROM jobs WHERE app=? AND path=? AND fingerprint<>'' AND pid IS NOT NULL "
                "ORDER BY started DESC LIMIT 1", record["id"], info.path)
            expected = rows[0]["fingerprint"] if rows else ""
        return bool(expected and (fingerprint or digest(info)) != expected)

    def run(self, app, extra=(), *, expected=None, game=None, desktop=False, files=()):
        info = inspect_file(app["path"])
        if (expected and expected != info) or info.path != app["path"]:
            raise Problem("登録または確認したファイルが変更されました。もう一度選択してください。")
        env = self.store.get("environments", app["environment"])
        return self.submit(env, info, app=app, extra=extra, game=app["game"] if game is None else game,
                           expected_digest=app["trusted"] if desktop else None, files=files)

    def submit(self, env, info=None, *, app=None, extra=(), dependency=None,
               expected_digest=None, game=False, tool=None, mono=False, discord_setup=False, files=()):
        log_storage.expire(self.store)
        key = identifier()
        if info:
            compatible(env, info)
        name = label(dependency) if dependency is not None else None
        kind = "dependency" if name else (info.kind if info else "init")
        title = name or tool or (app["name"] if app else info.title if info else "環境の初期化")
        path = info.path if info else ""
        stored = json.loads(app["args"]) if app else []
        # Keep the identities captured during set validation through worker handoff.
        selection = isinstance(files, documents.Selection)
        if files and (kind != "exe" or len(files.files if selection else files) > 64):
            raise Problem("ファイルやフォルダーを渡せるのは EXE だけです。一度に 64 件まで選べます。")
        if files and installer_file(path):
            raise Problem("インストーラーには文書を渡せません。インストール後にアプリ本体を選んでください。")
        request = {
            "files": files.files if selection else [document(path) for path in files],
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

    def hidden(self, key):
        """A failed observation must not trigger a force-stop prompt."""
        try:
            with self._running_app(key) as (item, prefix):
                return processes.hidden(item, prefix)
        except (Problem, OSError) as exc:
            # Exit between the ordinary close request and this probe is common.
            logging.getLogger(__name__).debug("Window probe skipped: %s", exc)
            return False

    def exclusive(self, environment):
        """Does an existing operation prevent any additional Wine client?"""
        try:
            with self.envs.lease(environment, shared=True):
                return False
        except BlockingIOError:
            return True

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
                if launch_failed(job)}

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

    def closing(self, job):
        """Only verified shutdowns may delay another launch for this prefix."""
        if job["phase"] in ("draining", "app_stopped", "app_stopping"):
            return True
        return job["phase"] == "running" and shutdown_hint(
            job["path"], self.store.paths.prefix(job["environment"]), job["started"])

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
            # Retention removes completed logs but preserves the job and its error.
            if row["ended"] is None:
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


def _closing_jobs(store, env_id):
    """Wait only for known shutdowns. Other live programs must be left alone."""
    closing = []
    jobs = Jobs(store)
    for job in jobs.list(active=True, environment=env_id):
        if jobs.closing(job):
            closing.append(job["id"])
        elif job["phase"] in ("running", "stopping"):
            return []
    return closing


def _wait_for_exit(store, key, closing, *, timeout):
    # The old worker needs the same startup gate to finish. Never hold it here.
    jobs = Jobs(store)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        current = store.get("jobs", key)
        if current["phase"] == "stopping":
            return
        previous = [jobs.get(other) for other in closing]
        for job in previous:
            reopening = job["path"] == current["path"] and job["ended"] is not None
            if job["phase"] == "lost" or (reopening and job["phase"] != "done"):
                raise Problem(tr("正常に終了しなかったため、開き直しを中止しました。"))
        if all(job["ended"] is not None for job in previous):
            return
        time.sleep(0.2)
    raise Problem(tr("前のアプリがまだ終了していません。「実行状況」で確認してください。"))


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
            from .launch import LeaseBusy, start
            for retry in (False, True):
                with envs.gate(env_id, wait=True):
                    if retry and store.get("jobs", key)["phase"] == "stopping":
                        progress("stopped", ended=time.time())
                        return 0
                    env = store.get("environments", env_id)
                    if env["windows"] != request["windows"] or env["runtime"] != request["runtime"]:
                        raise Problem("起動前に環境設定が変更されました。もう一度お試しください。")
                    if row["app"] and store.get("apps", row["app"]) != request["app"]:
                        raise Problem("起動前にアプリの登録が変更されました。もう一度お試しください。")
                    session = envs.prepare(env, output, progress)
                    if row["kind"] == "init":
                        progress("done", ended=time.time(), code=0)
                        return 0
                    try:
                        child, info, setup = start(store, envs, env, row, request, session, output, stack, progress)
                    except LeaseBusy:
                        if retry or not (closing := _closing_jobs(store, env_id)):
                            raise
                        progress("waiting_exit")
                    else:
                        progress("running", pid=child.pid)
                        break
                # An app can spend over a minute flushing data after its
                # window closes. Match the explicit desktop reopen action.
                _wait_for_exit(store, key, closing, timeout=75)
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
            if request.get("mono") and not code and not stopped:
                from . import wine_mono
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
