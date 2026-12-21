"""Exercise Chrome's actual protocol prompt with a synthetic link, completely offline."""

import hashlib
import html
import json
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from PIL import ImageGrab

HOME = Path.home()
PROGRAM = HOME / ".local/bin/winharbor"
EVIDENCE = Path("/evidence")
PREVIOUS = "com.anthropic.Claude.desktop"
TYPE = "x-scheme-handler/claude"
MARKER = "WINHARBOR_TEST_ONLY_NOT_A_GRANT"
LOGIN = f"claude://login/google-auth?code={MARKER}&anon_id=synthetic"
OTHER = "claude://claude.ai/new"
PORTAL = os.getenv("WINHARBOR_TEST_PORTAL") == "1"
RECEIVER = "io.github.winharbor.WinHarbor.Claude"
# The pinned Windows build reports this only after its Google sign-in handler
# has parsed a callback without a matching, app-initiated login.
REJECTED = b"Google sign-in code does not answer a sign-in this app started; ignoring"


def run(*args):
    result = subprocess.run(args, capture_output=True, check=True, text=True, timeout=35)
    return result.stdout.strip()


def cli(*args):
    return json.loads(run(PROGRAM, "--json", *args))


def permission_store(method, signature, args):
    from gi.repository import Gio, GLib
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    service = "org.freedesktop.impl.portal.PermissionStore"
    return bus.call_sync(service, "/" + service.replace(".", "/"), service, method,
                         GLib.Variant(signature, args), None, Gio.DBusCallFlags.NONE, 10000).unpack()


def prepare_portal():
    # OpenURI on this desktop remembers an application separately from the
    # MIME default. In a private PID namespace it may identify a host browser
    # by the empty key, so exercise both existing choices and a control.
    directory = HOME / ".config/xdg-desktop-portal"
    directory.mkdir(exist_ok=True, parents=True)
    (directory / "portals.conf").write_text("[preferred]\ndefault=gtk\n")
    for source in ("com.google.Chrome", "", "org.example.NotABrowser"):
        permission_store("SetPermission", "(sbssas)", (
            "desktop-used-apps", True, TYPE, source, [PREVIOUS.removesuffix(".desktop"), "3", "3"]))
    assert "org.freedesktop.portal.OpenURI" in run(
        "gdbus", "introspect", "--session", "--dest", "org.freedesktop.portal.Desktop",
        "--object-path", "/org/freedesktop/portal/desktop")
    print("PASS isolated OpenURI portal is available with a remembered Linux receiver", flush=True)


def check_choices(active):
    if PORTAL:
        original = PREVIOUS.removesuffix(".desktop")
        current = RECEIVER if active else original
        choices, _ = permission_store("Lookup", "(ss)", ("desktop-used-apps", TYPE))
        assert choices == {"": [current, "3", "3"], "com.google.Chrome": [current, "3", "3"],
                           "org.example.NotABrowser": [original, "3", "3"]}
        print("PASS portal choices, counters and unrelated application verified, active =", active, flush=True)


def wait(predicate, timeout=25):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(0.2)
    raise AssertionError(f"Timeout waiting for {predicate.__name__}")


def windows(title):
    tree = run("xwininfo", "-root", "-tree")
    return [line.split()[0] for line in tree.splitlines() if title in line]


def claude_window():
    return windows('"Claude": ("claude.exe"')


def app_log():
    files = (HOME / ".local/share/winharbor/prefixes").glob("*/drive_c/users/*/AppData/Local/Claude/logs/main.log")
    return next(files, None)


@contextmanager
def chrome():
    # No real page, session or authorization data ever enters this browser.
    page = Path("/tmp/login.html")
    page.write_text('<!doctype html><meta charset=utf-8><style>body{margin:0}a{display:block;'
                    'padding:140px;font:24px sans-serif;background:#ecd0b1}</style>'
                    f'<a href="{html.escape(LOGIN)}">Open offline link</a>')
    with subprocess.Popen(["google-chrome", "--no-first-run", "--no-default-browser-check", "--password-store=basic",
                           "--user-data-dir=/tmp/isolated-browser", "--disable-gpu", "--disable-sync",
                           "--disable-background-networking", "--window-position=5,5", "--window-size=720,600",
                           f"--app={page.as_uri()}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as browser:
        try:
            wait(lambda: windows('"login.html": ('))
            time.sleep(1.2)
            yield
        finally:
            browser.terminate()
            try:
                browser.wait(timeout=8)
            except subprocess.TimeoutExpired:
                browser.kill()


def open_link(screenshot):
    handle, = wait(lambda: windows('"login.html": ('))
    run("xdotool", "windowraise", handle, "windowfocus", handle)
    run("xdotool", "mousemove", "220", "199", "click", "1")
    time.sleep(1)
    ImageGrab.grab().crop((0, 0, 723, 261)).save(EVIDENCE / screenshot)
    # Japanese Google Chrome on Xvfb, 96 dpi. Keep 'always allow' off.
    run("xdotool", "mousemove", "490", "205", "click", "1")


def test_browser():
    assert str(HOME).startswith("/tmp/winharbor-qa.") and HOME.name == "検証 Home"
    assert Path("/project/tests/browser_flow.py").samefile(__file__)
    assert {name.split(":")[0].strip() for name in Path("/proc/net/dev").read_text().splitlines()[2:]} == {"lo"}
    assert os.getuid() and os.environ["DISPLAY"].startswith(":")
    if not os.getenv("DBUS_SESSION_BUS_ADDRESS"):
        os.execv("/usr/bin/dbus-run-session", ["dbus-run-session", "--", sys.executable, "-I", __file__])
    if sys.argv[1:2] == ["--capture"]:
        with (HOME / "received").open("a") as out:
            print(hashlib.sha256(sys.argv[2].encode()).hexdigest(), file=out)
        return

    print("PASS Chrome test has no external network or personal browser profile", flush=True)
    print(run("google-chrome", "--version"), flush=True)
    entry = HOME / ".local/share/applications" / PREVIOUS
    entry.write_text(
        "[Desktop Entry]\nType=Application\nName=Offline receiver\nNoDisplay=true\n"
        f"Exec=/usr/bin/python3 -I /project/tests/browser_flow.py --capture %U\nMimeType={TYPE};\n")
    # Include a second Linux client with the same registration as on the
    # reported desktop. Both Linux receivers store only test-link hashes.
    entry.with_name("claude-url-handler.desktop").write_bytes(entry.read_bytes())
    run("update-desktop-database", entry.parent)
    config = HOME / ".config/mimeapps.list"
    original = f"[Default Applications]\n{TYPE}={PREVIOUS}\nx-scheme-handler/claude-cli=other.desktop\n"
    if PORTAL:
        original += f"[Added Associations]\n{TYPE}={PREVIOUS};\n"
        prepare_portal()
    config.write_text(original)
    settings = cli("claude-links", "enable")
    assert settings["enabled"] and settings["previous"] == PREVIOUS
    assert settings["ready"] is not PORTAL and not settings["forwarded"]
    assert run("xdg-mime", "query", "default", TYPE) == "io.github.winharbor.WinHarbor.Claude.desktop"
    print("PASS explicit opt-in and effective desktop handler", flush=True)
    cli("claude-links", "disable")
    settings = cli("claude-links", "auto")
    assert settings["enabled"] and settings["automatic"] and not settings["active"]
    check_choices(False)
    assert config.read_text() == original
    assert run("xdg-mime", "query", "default", TYPE) == PREVIOUS
    print("PASS automatic mode leaves original desktop handler alone before launch", flush=True)

    with chrome():
        test_switching(config, original)
    cli("claude-links", "disable")
    assert config.read_text() == original
    assert run("xdg-mime", "query", "default", TYPE) == PREVIOUS
    print("PASS previous URI association restored exactly", flush=True)


def test_switching(config, original):
    receipt = HOME / "received"
    digest = hashlib.sha256(LOGIN.encode()).hexdigest()
    open_link("before.png")
    wait(lambda: receipt.exists() and receipt.stat().st_size)
    assert receipt.read_text().splitlines() == [digest]
    receipt.unlink()
    print("PASS Chrome first used the prior desktop receiver while Windows was closed", flush=True)

    app, = cli("app", "list")
    job = cli("run", app["id"], "--detach")
    try:
        first, = wait(claude_window, 40)
        settings = cli("claude-links")
        assert settings["active"] and settings["ready"] and not settings["forwarded"]
        assert settings["browser_choices"] == (2 if PORTAL else 0)
        assert cli("links", "status", "claude")["ready"]
        check_choices(True)
        assert run("xdg-mime", "query", "default", TYPE) == "io.github.winharbor.WinHarbor.Claude.desktop"
        print("PASS Windows launch activated the browser handler without a separate setup step", flush=True)
        log = wait(app_log)
        time.sleep(2)
        initial = log.read_bytes()
        assert b"second-instance:" not in initial and REJECTED not in initial
        assert job["pid"] and job["phase"] == "running"
        before = cli("status", "--all")
        open_link("confirmation.png")
        wait(lambda: REJECTED in log.read_bytes() or receipt.exists())
        assert not receipt.exists(), "Chrome sent the login link to the Linux receiver"
        # A sign-in handler can run before the second process actually exits.
        # Do not stop the prefix mid-handoff or ignore a failed child exit.
        wait(lambda: cli("claude-links")["forwarded"])
        print("PASS Login handoff process returned successfully and reported delivery only", flush=True)
        time.sleep(1.2)
        assert claude_window() == [first]
        activity = log.read_bytes()
        events = re.findall(rb"second-instance: [^\r\n]+", activity)
        assert len(events) == 1 and b"the main window" in events[0]
        assert not (HOME / "received").exists()
        print("PASS Chrome -> desktop -> existing Windows Claude window, one second-instance event", flush=True)
        assert activity.count(REJECTED) == 1 and activity.index(events[0]) < activity.index(REJECTED)
        print("PASS Windows Claude sign-in handler rejected the unmatched test code", flush=True)
        assert cli("status", "--all") == before
        data = HOME / ".local/share/winharbor"
        logs = HOME / ".local/state/winharbor/logs"
        for file in [data / "catalog.sqlite3", data / "installation.json", *logs.glob("*.log")]:
            assert MARKER.encode() not in file.read_bytes()
        print("PASS unchanged jobs, same primary PID and no callback in WinHarbor logs, database or receipt", flush=True)
        subprocess.run(["gio", "open", OTHER], check=True, timeout=15)
        wait(lambda: receipt.exists() and receipt.stat().st_size)
        assert receipt.read_text().splitlines() == [hashlib.sha256(OTHER.encode()).hexdigest()]
        assert log.read_bytes().count(b"second-instance:") == 1
        print("PASS non-login link went only to the previous application", flush=True)
        assert cli("stop", job["id"])["id"] == job["id"]
        # An app can decline WM_CLOSE or hide in the tray. Record this
        # separately, and require real process exit in the same environment.
        time.sleep(4)
        if any(item["id"] == job["id"] and item["phase"] == "running" for item in cli("status")):
            print("PARTIAL Claude remained running after a normal close request", flush=True)
            assert cli("stop", job["id"], "--force", "--yes")["id"] == job["id"]
            print("PASS Confirmed per-app stop requested for the remaining Claude processes", flush=True)
        else:
            print("PASS Claude exited after a normal close request", flush=True)
        try:
            wait(lambda: not cli("status"), 45)
        except AssertionError:
            # Only process names from the private PID namespace. Never print
            # a browser command line, a callback or the test account's data.
            print("Timed out after stopping Claude. Remaining job phases:",
                  [item["phase"] for item in cli("status")], flush=True)
            print(run("ps", "-e", "-o", "stat,comm"), flush=True)
            raise
        assert not claude_window()
        print("PASS Windows Claude exited without stopping its environment", flush=True)
    finally:
        forced_cleanup = bool(cli("status"))
        if forced_cleanup:
            cli("env", "stop", job["environment"], "--yes")
            wait(lambda: not cli("status"))
        state = cli("claude-links")
        assert not state["active"] and not state["forwarded"]
        check_choices(False)
        assert config.read_text() == original
        assert run("xdg-mime", "query", "default", TYPE) == PREVIOUS
        if forced_cleanup:
            print("Desktop handler verified after test environment cleanup", flush=True)
        else:
            print("PASS Windows exit alone restored the previous desktop handler", flush=True)

    open_link("after.png")
    wait(lambda: len(receipt.read_text().splitlines()) >= 2)
    assert receipt.read_text().splitlines() == [hashlib.sha256(OTHER.encode()).hexdigest(), digest]
    print("PASS The same open Chrome window used the prior receiver again after Windows exited", flush=True)


if __name__ == "__main__":
    test_browser()
