"""Offline Chrome protocol prompt -> exact minimized Wine receiver -> original window."""

import html
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desktop_session import desktop

HOME = Path.home()
OUT = Path("/evidence")
SCHEME = "winharbor-demo"
CALLBACK = SCHEME + "://auth/callback?test=HELLO%2BQA%3D&mode=local"


def cli(*args):
    result = subprocess.check_output(["dist/winharbor", "--json", *args], timeout=100)
    return json.loads(result)


def xdo(*args):
    return subprocess.check_output(["xdotool", *args], text=True, timeout=12).strip()


def wait(test, timeout=15):
    deadline = time.monotonic() + timeout
    while not test():
        if time.monotonic() > deadline:
            raise AssertionError("Expected the private browser, Windows app or link owner to change state")
        time.sleep(0.15)


def screenshot(name):
    ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(OUT / (name + ".png"))


def in_chrome(receiver, drive):
    page = Path("/tmp/return.html")
    page.write_text('<!doctype html><meta charset="utf-8"><title>Local integration test</title>'
                    '<style>body{margin:0}a{display:block;padding:140px;font:24px sans-serif}</style>'
                    f'<a href="{html.escape(CALLBACK)}">Return to Windows application</a>')
    command = ["google-chrome", "--no-first-run", "--no-default-browser-check", "--password-store=basic",
               "--user-data-dir=/tmp/offline-chrome", "--disable-gpu", "--disable-sync",
               "--disable-background-networking", "--window-position=5,5", "--window-size=720,600",
               f"--app={page.as_uri()}"]
    with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as chrome:
        try:
            window = xdo("search", "--sync", "--onlyvisible", "--name", "^Local integration test$")
            assert window.isdigit() and window != receiver
            xdo("windowactivate", "--sync", window)
            time.sleep(1.1)
            xdo("mousemove", "--window", window, "220", "195", "click", "1")
            time.sleep(1.1)
            screenshot("prompt")
            assert not (drive / "received.txt").exists()
            assert xdo("getactivewindow") != receiver
            # Confirm the one local link only. Leave the 'always allow' option off.
            xdo("mousemove", "--window", window, "485", "200", "click", "1")
            wait(lambda: (drive / "holding.txt").is_file())
            wait(lambda: xdo("getactivewindow") == receiver)
            # The WM can set _NET_ACTIVE_WINDOW before the restored frame is
            # mapped. It must then stay visible in front of the live browser.
            visible = xdo("search", "--sync", "--onlyvisible", "--name", "^WinHarbor QA login$")
            assert visible == receiver
            for _ in range(5):
                time.sleep(0.2)
                assert chrome.poll() is None and xdo("getactivewindow") == receiver
            assert xdo("search", "--onlyvisible", "--name", "^WinHarbor QA login$") == receiver
            screenshot("restored")
        except Exception:
            screenshot("failure")
            raise
        finally:
            chrome.terminate()
            try:
                chrome.wait(timeout=8)
            except subprocess.TimeoutExpired:
                chrome.kill()


def main():
    print(subprocess.check_output(["google-chrome", "--version"], text=True, timeout=5).strip(), flush=True)
    config = HOME / ".config/mimeapps.list"
    config.parent.mkdir(exist_ok=True)
    previous = b"[Default Applications]\napplication/zip=earlier.desktop;\n"
    config.write_bytes(previous)
    program = HOME / "確認用アプリ.exe"
    shutil.copyfile("build/fixtures/probe.exe", program)
    cli("install")
    app = cli("app", "add", program)
    drive = Path(cli("env", "path", app["environment"])) / "drive_c"
    assert not cli("run", app["id"], "--wait-env", "--", "register-protocol")["code"]
    cli("links", "enable", app["id"], SCHEME)
    assert config.read_bytes() == previous
    job = cli("run", app["id"], "--detach", "--", "wait-in-window")
    try:
        wait(lambda: (drive / "waiting.txt").is_file())
        receiver = xdo("search", "--sync", "--onlyvisible", "--name", "^WinHarbor QA login$")
        assert receiver.isdigit()
        xdo("windowminimize", "--sync", receiver)
        history = cli("status", "--all")
        assert history[0]["id"] == job["id"] and len(history) == 2
        in_chrome(receiver, drive)
        assert cli("status", "--all") == history and cli("links", "status", SCHEME)["forwarded"]
        assert (drive / "received.txt").read_text(encoding="utf-16le") == "ok"
        print("PASS A local Chrome click delivered the exact callback and restored the original Wine window", flush=True)
    finally:
        (drive / "finish").touch()
    wait(lambda: not cli("status"), 35)
    assert all(j["phase"] == "done" for j in cli("status", "--all"))
    assert config.read_bytes() == previous and not cli("links", "status", SCHEME)["active"]
    data = HOME / ".local/share/winharbor"
    logs = list((HOME / ".local/state/winharbor/logs").glob("*.log"))
    assert {job["id"] for job in history} <= {log.stem for log in logs}
    database = data / "catalog.sqlite3"
    for file in (data / "installation.json", database, *data.glob("catalog.sqlite3-*"), *logs):
        contents = file.read_bytes()
        for token in ("HELLO%2BQA", "HELLO+QA"):
            assert token.encode() not in contents and token.encode("utf-16le") not in contents
    print("PASS No duplicate launch, previous desktop preferences restored and no callback in WinHarbor logs", flush=True)


if __name__ == "__main__":
    with desktop():
        main()
