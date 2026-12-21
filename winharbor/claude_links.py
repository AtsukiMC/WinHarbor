"""Return one browser link to a running, verified copy of Claude for Windows.

The URI is opaque. Never parse authorization parameters, put it in a catalog
or log, retry it, or dispatch it to a second recipient after an error.
"""

import hashlib
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

from . import desktop, packages, protocols
from .apps import Applications
from .common import Problem, inspect_file, unprivileged
from .environments import Environments
from .graphics import launch_session
from .jobs import Jobs
from .store import Store

# The MSIX digest identifies the download. Also validate what will actually
# execute, including Electron resources, native modules and adjacent DLLs.
# Derived from the signed app/ tree of packages.CLAUDE_MSIX (19.9903.1.0).
PAYLOAD_HASH = "f15d79d0d57837f6f25f40fa3bffaa57f960913fe146057bc7713a98c42b9b0a"
INVALID = "Claude のリンクを確認できません。アプリからログインをやり直してください。"
CLOSED = "Windows 版 Claude を開いたまま、もう一度ログインしてください。"
FAILED = "Claude に戻れませんでした。WinHarbor の Claude の設定を確認してください。"


def is_login(uri):
    """Only the login authority belongs to the Windows sign-in flow."""
    link = protocols.parse_uri(uri, "claude", INVALID)
    if not re.fullmatch(r"[A-Za-z0-9.-]+", link.netloc):
        raise Problem(INVALID)
    if link.netloc.lower() != "login":
        return False
    if not re.fullmatch(r"/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*", link.path) or not link.query:
        raise Problem(INVALID)
    return True


def _payload_hash(folder):
    value = hashlib.sha256()
    files = {}
    for path in folder.rglob("*"):
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            continue
        if not stat.S_ISREG(mode):
            raise Problem("Claude のファイルが変更されています。")
        files[path.relative_to(folder).as_posix()] = path
    for name, path in sorted(files.items()):
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            value.update(name.encode() + b"\0" + hashlib.file_digest(stream, "sha256").digest())
    return value.hexdigest()


def verify_payload(store, env_id):
    path = packages.claude_executable(store, env_id)
    exe = inspect_file(path)
    if (exe.path != str(path) or _payload_hash(path.parent) != PAYLOAD_HASH or inspect_file(path) != exe):
        raise Problem("Claude のファイルが署名済みの内容と異なるため、ログインを中止しました。")
    return exe


def restore(store, environment=None):
    """Recover the verified local installation without downloading or overwriting files."""
    unprivileged()
    envs = Environments(store)
    env = store.get("environments", environment) if environment else envs.standard()
    if not env:
        raise Problem("Windows 版 Claude が残っている実行環境を指定してください。")
    key = env["id"]
    with envs.gate(key), envs.lease(key, shared=True):
        env = store.get("environments", key)
        if env["phase"] != "ready" or not envs.prefix(env):
            raise Problem("使用できる Windows 環境に Claude が見つかりません。")
        info = verify_payload(store, key)
        return Applications(store).add(info, key, name="Claude", args=["--disable-gpu"], reuse=True)


def _running(store):
    registered = {app["id"]: app for app in packages.registered_claude(store)}
    running = {}
    for job in Jobs(store).list(active=True):
        if job["phase"] != "running" or Path(job["path"]) != packages.claude_executable(store, job["environment"]):
            continue
        app = registered.get(job["app"])
        # A running managed app that has lost its registration or executable
        # is an error. Falling back here would disclose its link to another app.
        if (not app or not job["pid"] or job["path"] != app["path"]
                or job["environment"] != app["environment"]):
            raise Problem(CLOSED)
        running[app["id"]] = job
    if len(running) > 1:
        raise Problem("複数の Windows 版 Claude が開いています。ログインするアプリだけを開いてください。")
    return next(iter(running.values()), None)


def _windows(store, job, uri, settings):
    envs = Environments(store)
    key = job["environment"]
    with envs.handoff(key):
        env = store.get("environments", key)
        if env["phase"] != "ready" or env["archived"]:
            raise Problem(CLOSED)
        exe = verify_payload(store, key)
        session = envs.prepare(env, subprocess.DEVNULL, lambda _: None)
        launch = launch_session(store, env, session, game=False)
        current = _running(store)
        if not current or current["id"] != job["id"] or desktop.claude_links(store, verify=True) != settings:
            raise Problem(CLOSED)
        # The MSIX windows.protocol entry specifies -- "%1". Launching a
        # short-lived second instance notifies Electron's existing main window.
        child = launch.start(exe, ["--disable-gpu", "--", uri], None, subprocess.DEVNULL)
    try:
        code = child.wait(timeout=20)
    except subprocess.TimeoutExpired:
        # Do not kill a user's application or replay a possibly consumed link.
        raise Problem(FAILED) from None
    if code:
        raise Problem(FAILED)


def _previous(handler, uri):
    if not handler or handler == desktop.CLAUDE_DESKTOP:
        if is_login(uri):
            raise Problem(CLOSED)
        raise Problem("この種類のリンクを開くアプリがありません。通常のリンクには元の Claude が必要です。")
    from gi.repository import Gio
    app = Gio.DesktopAppInfo.new(handler)
    if not app or not app.supports_uris() or not app.launch_uris([uri], None):
        raise Problem(FAILED)


def dispatch(store, uri):
    unprivileged()
    login = is_login(uri)
    settings = desktop.claude_links(store, verify=True)
    if not settings.get("active", settings["enabled"]):
        raise Problem("WinHarbor の Claude の設定で、ブラウザーからのログインを有効にしてください。")
    job = _running(store) if login else None
    if job:
        if settings.get("automatic") and settings["app"] != job["app"]:
            raise Problem(CLOSED)
        _windows(store, job, uri, settings)
        if settings.get("automatic"):
            desktop.confirm_handoff(store, "claude", job)
    else:
        if settings.get("automatic"):
            from .browser import recover
            recover(store, "claude")
            if login:
                raise Problem(CLOSED)
        _previous(settings["previous"], uri)


def _receive(args):
    unprivileged()
    if len(args) != 1:
        raise Problem(INVALID)
    try:
        dispatch(Store(), args[0])
    except Problem:
        raise
    except Exception as exc:
        # GIO and process errors can contain the authorization URI. Only the
        # outer, sanitized message may reach stderr or a desktop notification.
        raise Problem(FAILED) from exc


def receive(args):
    """Desktop entry point. Never print an exception containing a link."""
    try:
        _receive(args)
        return 0
    except Problem as exc:
        message = str(exc)
    return report_failure(message)


def report_failure(message):
    print(f"WinHarbor: {message}", file=sys.stderr)
    if os.environ.get("DBUS_SESSION_BUS_ADDRESS") and os.access("/usr/bin/notify-send", os.X_OK):
        try:
            subprocess.run(["/usr/bin/notify-send", "WinHarbor", message], timeout=4, check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            pass  # A desktop notification is optional. The handler still reports failure.
    return 1
