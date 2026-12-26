"""Per-app consent and temporary browser integration for supervised Windows apps."""

import logging
import os
import sqlite3
import subprocess
import sys

from . import desktop, drives, packages, protocols
from .common import Problem, digest, inspect_file, unprivileged
from .environments import Environments
from .graphics import launch_session
from .jobs import Jobs
from .store import Store

CHANGED = "リンクを受け取るアプリが変更されています。アプリ設定で連携先を確認してください。"
CLOSED = "対象の Windows アプリを開いたまま、ログインをやり直してください。"
FAILED = "リンクを渡せませんでした。対象のアプリからもう一度お試しください。"


def _targets(store, app):
    """Keep verified package hints separate from mutable registry entries."""
    if packages.is_claude(store, app):
        return {"claude": True}, None
    env = store.get("environments", app["environment"])
    if env["phase"] != "ready" or not (prefix := Environments(store).prefix(env)):
        return {}, None
    options = protocols.discover(prefix, app["path"], drives.routes(store, prefix))
    package = packages.installed_links(store, app)
    if package:
        options.update(package.options)
    return options, package


def candidates(store, app):
    """Read registration metadata only. Discovery never enables a link."""
    return _targets(store, app)[0]


def suggestions(store, app):
    """Only offer a first-time choice for a recognized, unclaimed protocol."""
    with store.transaction() as db:
        if store.preference(db, "skip-links:" + app["id"]):
            return []
    rules = desktop.browser_rules(store)
    if any(rule["app"] == app["id"] for rule in rules.values()):
        return []
    return [name for name in candidates(store, app) if not desktop.link_state(store, name)["configured"]]


def decline(store, app):
    with store.transaction(write=True) as db:
        store.set_preference(db, "skip-links:" + app["id"], "1")


def _binding(store, app, scheme):
    options, package = _targets(store, app)
    if scheme not in options:
        raise Problem("このアプリに対応するログイン用リンクの登録が見つかりません。")
    if scheme == "claude":
        from . import claude_links
        claude_links.verify_payload(store, app["environment"])
        fingerprint = claude_links.PAYLOAD_HASH
    else:
        exe = inspect_file(app["path"])
        if exe.path != app["path"] or exe.kind != "exe" or exe.wine_builtin:
            raise Problem(CHANGED)
        fingerprint = package.verify() if package else digest(exe)
        if package and inspect_file(app["path"]) != exe:
            raise Problem(CHANGED)
    return {"app": app["id"], "environment": app["environment"],
            "sha256": fingerprint, "separator": options[scheme]}


def _running(store, rule):
    return next((job for job in Jobs(store).list(active=True, environment=rule["environment"])
                 if job["app"] == rule["app"] and job["phase"] == "running" and job["pid"]), None)


def _matches(existing, binding):
    return all(existing.get(key) == value for key, value in binding.items())


def allow(store, app, scheme):
    """Opt in once. If the app is already open, apply the choice immediately."""
    unprivileged()
    protocols.check_scheme(scheme)
    envs = Environments(store)
    with envs.gate(app["environment"], wait=True):
        current = store.get("apps", app["id"])
        if any(current[key] != app[key] for key in current):
            raise Problem(CHANGED)
        rule = _binding(store, current, scheme)
        with store.transaction(write=True) as db:
            # App edits and removals take the same catalog lock before updating
            # desktop entries. They cannot leave a dangling permission here.
            if store.get("apps", current["id"], db=db) != current:
                raise Problem(CHANGED)
            if _matches(desktop.browser_rules(store).get(scheme, {}), rule):
                return
            desktop.save_rule(store, scheme, rule)
        if _running(store, rule):
            try:
                desktop.switch_link(store, scheme, True, expected=rule)
            except (OSError, Problem):
                desktop.save_rule(store, scheme, None, expected=rule)
                raise


def start(store, app):
    """Called under the prefix gate, before the application can open a browser."""
    for scheme, rule in desktop.browser_rules(store).items():
        if rule["app"] != app["id"]:
            continue
        if not _matches(rule, _binding(store, app, scheme)):
            raise Problem(CHANGED)
        desktop.switch_link(store, scheme, True, expected=rule)


def finish(store, app_id):
    """Release when the last matching instance exits, independently of wineserver."""
    for scheme, rule in desktop.browser_rules(store).items():
        if rule["app"] == app_id and "session" in rule and not _running(store, rule):
            desktop.switch_link(store, scheme, False, expected=rule)


def recover(store, scheme=None):
    """Restore idle defaults after a crash without racing a launcher in startup."""
    envs = Environments(store)
    for name, rule in desktop.browser_rules(store).items():
        if "session" not in rule or (scheme and name != scheme):
            continue
        try:
            with envs.gate(rule["environment"]):
                if desktop.browser_rules(store).get(name) == rule and not _running(store, rule):
                    desktop.switch_link(store, name, False, expected=rule)
        except BlockingIOError:
            # A supervisor is preparing, launching or finishing this prefix.
            continue


def _deliver(store, scheme, rule, job, uri):
    """Refuse stale grants, command changes and a receiver that closed mid-check."""
    envs = Environments(store)
    key = rule["environment"]
    with envs.handoff(key):
        env = store.get("environments", key)
        app = store.get("apps", rule["app"])
        if env["phase"] != "ready" or app["path"] != job["path"] or app["environment"] != key:
            raise Problem(CHANGED)
        info = inspect_file(app["path"])
        binding = _binding(store, app, scheme)
        if dict(binding, session=rule["session"]) != rule or info != inspect_file(app["path"]):
            raise Problem(CHANGED)
        session = envs.prepare(env, subprocess.DEVNULL, lambda _: None)
        launch = launch_session(store, env, session, game=bool(app["game"]))
        current = _running(store, rule)
        if (not current or current["id"] != job["id"] or desktop.browser_rules(store).get(scheme) != rule
                or not desktop.link_state(store, scheme, verify=True)["active"]):
            raise Problem(CLOSED)
        # Never replay saved app arguments, interpolate registry text, invoke
        # a shell, or create a second job that could retain a login grant.
        argv = ["--", uri] if rule["separator"] else [uri]
        child = launch.start(info, argv, app["cwd"] or None, subprocess.DEVNULL)
    wait_for_receiver(child, FAILED)


def wait_for_receiver(child, failure):
    """A timed-out helper may have received the URI. Never kill it or retry."""
    try:
        if child.wait(timeout=20):
            raise Problem(failure)
    except subprocess.TimeoutExpired:
        raise Problem(failure) from None


def confirm_handoff(store, scheme, job):
    if desktop.confirm_handoff(store, scheme, job) and os.environ.get("DISPLAY"):
        # Some clients consume the link without restoring their minimized
        # window. Only activate the exact receiver. Never resend the URI.
        try:
            Jobs(store).present(job["id"])
        except (Problem, OSError, sqlite3.Error, ValueError):
            logging.getLogger(__name__).debug("リンクの受け取り後にアプリを表示できませんでした。")


def dispatch(store, scheme, uri):
    unprivileged()
    if not protocols.app_scheme(scheme):
        raise Problem(protocols.INVALID)
    callback = protocols.is_callback(uri, scheme)
    state = desktop.link_state(store, scheme, verify=True)
    rule = desktop.browser_rules(store).get(scheme)
    if not state["active"] or not rule or "session" not in rule:
        raise Problem(CLOSED)
    if callback:
        job = _running(store, rule)
        if not job:
            recover(store, scheme)
            raise Problem(CLOSED)
        _deliver(store, scheme, rule, job, uri)
        confirm_handoff(store, scheme, job)
        return
    recover(store, scheme)
    if not state["previous"]:
        raise Problem("この種類のリンクを開くアプリがありません。")
    from gi.repository import Gio
    app = Gio.DesktopAppInfo.new(state["previous"])
    if not app or not app.supports_uris() or not app.launch_uris([uri], None):
        raise Problem(FAILED)


def _receive(args):
    if len(args) != 2:
        raise Problem(protocols.INVALID)
    try:
        dispatch(Store(), args[0], args[1])
    except Exception as exc:
        # Even messages from the desktop or the receiver might contain the URI.
        raise Problem(FAILED) from exc


def receive(args):
    """Handle before argparse, which may quote rejected arguments."""
    try:
        _receive(args)
        return 0
    except Problem as exc:
        return report_failure(str(exc))


def report_failure(message):
    print(f"WinHarbor: {message}", file=sys.stderr)
    if os.environ.get("DBUS_SESSION_BUS_ADDRESS") and os.access("/usr/bin/notify-send", os.X_OK):
        try:
            subprocess.run(["/usr/bin/notify-send", "WinHarbor", message], timeout=4, check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            pass  # A desktop notification is optional. The handler still reports failure.
    return 1
