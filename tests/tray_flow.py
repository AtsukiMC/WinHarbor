"""Verify Claude exit paths with a real tray, including a hidden tray host."""

import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_flow import (
    EVIDENCE,
    HOME,
    PREVIOUS,
    TYPE,
    app_log,
    claude_window,
    run,
    windows,
)

GNOME = os.environ.get("WINHARBOR_TEST_GNOME_TRAY") == "1"


@contextmanager
def gnome_desktop():
    # Only inside offline.sh's private network, X server, HOME and D-Bus.
    # GNOME probes the system bus too. Never expose the host's bus socket.
    assert not Path("/run/dbus/system_bus_socket").exists()
    env = dict(os.environ, DBUS_SYSTEM_BUS_ADDRESS=os.environ["DBUS_SESSION_BUS_ADDRESS"])
    with subprocess.Popen(["gnome-shell", "--x11", "--sm-disable", "--mode=ubuntu"], env=env) as shell:
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and shell.poll() is None:
                time.sleep(0.5)
                enabled = subprocess.run(["gnome-extensions", "list", "--enabled"], capture_output=True,
                                         timeout=6, text=True, check=False)
                if not enabled.returncode and "ubuntu-appindicators@ubuntu.com" in enabled.stdout.splitlines():
                    break
            else:
                raise AssertionError("Ubuntu AppIndicators is not active")
            check("Ubuntu desktop and AppIndicators running", shell.poll() is None)
            yield
            assert shell.poll() is None
        finally:
            if shell.poll() is None:
                shell.terminate()
                shell.wait(timeout=8)


@contextmanager
def desktop():
    # Optional staging directory for Ubuntu packages extracted without root.
    root = Path("/opt/test-wm") if Path("/opt/test-wm").is_dir() else Path("/")
    env = dict(os.environ, LD_LIBRARY_PATH=str(root / "usr/lib/x86_64-linux-gnu"),
               XDG_DATA_DIRS=f"{root}/usr/share:/usr/share")
    with subprocess.Popen([root / "usr/bin/openbox", "--sm-disable", "--config-file",
                           root / "etc/xdg/openbox/rc.xml"], env=env) as wm:
        try:
            with subprocess.Popen([root / "usr/bin/stalonetray", "--geometry", "3x1-0+0", "--icon-size", "32",
                                   "--grow-gravity", "NE", "--icon-gravity", "NE"], env=env) as tray:
                try:
                    yield
                    assert tray.poll() is None and wm.poll() is None
                finally:
                    tray.terminate()
                    tray.wait(timeout=5)
        finally:
            wm.terminate()
            wm.wait(timeout=5)


def visible():
    return [w for w in claude_window() if "IsViewable" in run("xwininfo", "-id", w)]


def row():
    return first(app.body, Adw.ActionRow, "Claude")


def question():
    return next((w for w in app.get_windows() if isinstance(w, Adw.MessageDialog) and w.get_visible()), None)


def capture(name):
    ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(EVIDENCE / f"{name}.png")


def restored(config, original):
    return (not claude_window() and config.read_text() == original
            and run("xdg-mime", "query", "default", TYPE) == PREVIOUS
            and not cli("claude-links")["active"])


def start(record):
    job = cli("run", record["id"], "--detach")
    yield from wait(visible)
    yield from wait(lambda: "ブラウザー連携中" in row().get_subtitle())
    yield 2500
    return job


def tray_menu(record, config, original):
    # Coordinates correspond to the Japanese x64 release and this fixed 96 dpi display.
    yield from start(record)
    run("xdotool", "mousemove", "1350", "16")
    yield 650
    run("xdotool", "click", "3")
    yield 900
    capture("tray-menu")
    tray_menu = windows('("claude.exe" "claude.exe")  231x219')
    assert len(tray_menu) == 1 and "IsViewable" in run("xwininfo", "-id", tray_menu[0])
    run("xdotool", "mousemove", "1220", "190")
    yield 350
    run("xdotool", "click", "1")
    yield from wait(lambda: not cli("status"))
    check("Tray menu Exit restored the original handler", restored(config, original))


def gnome_tray_menu(record, config, original, attempt):
    # Compare the panel before and after startup. The icon position depends
    # on what else the session displays next to the system menu.
    def panel():
        return ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=(1110, 0, 1314, 32))

    run("xdotool", "mousemove", "581", "365")
    yield 800
    before = panel()
    yield from start(record)
    yield 2000
    after = panel()
    changed = [x for x in range(after.width)
               if sum(before.getpixel((x, y)) != after.getpixel((x, y)) for y in range(2, 30)) >= 2]
    assert 4 <= len(changed) < 120
    x = 1110 + (changed[0] + changed[-1]) // 2
    run("xdotool", "mousemove", str(x), "16")
    yield 650
    run("xdotool", "click", "3")
    yield 1400
    menu, = windows('("claude.exe" "claude.exe")  231x219')
    assert "IsViewable" in run("xwininfo", "-id", menu)
    # The bottom edge includes a shadow. Use the centre of the Japanese
    # Exit row relative to Claude's menu, not the top of the screen.
    run("xdotool", "mousemove", "--window", menu, "100", "158")
    yield 400
    region = ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=(934, 0, 1366, 395))
    region.save(EVIDENCE / f"gnome-tray-{attempt}.png")
    run("xdotool", "click", "1")
    yield from wait(lambda: not cli("status"))
    check(f"GNOME tray Exit restored the original handler, launch {attempt}", restored(config, original))
    yield 2200


def stop_with_editor(record, config, original, *, hide_tray):
    # Keep an unrelated program running in the same prefix. This also
    # distinguishes release of the link from shutdown of the Wine server.
    prefix = Path(cli("env", "path", record["environment"]))
    editor = cli("open", prefix / "drive_c/windows/system32/notepad.exe",
                 "-e", record["environment"], "--detach")
    yield from wait(lambda: windows('("notepad.exe" "notepad.exe")'))
    job = yield from start(record)
    if hide_tray:
        host, = windows('"stalonetray": ("stalonetray"')
        run("xdotool", "windowunmap", host)
        yield from wait(lambda: "IsViewable" not in run("xwininfo", "-id", host))
        check("Tray host hidden", "IsViewable" not in run("xwininfo", "-id", host))
    check("Two separate apps running in one prefix",
          {item["id"] for item in cli("status") if item["phase"] == "running"} == {editor["id"], job["id"]})
    click(row(), "停止")
    yield from wait(question)
    check("No automatic termination on timeout", not visible() and cli("claude-links")["active"])
    click(question(), "強制停止")
    yield from wait(lambda: not question() and not claude_window() and not cli("claude-links")["active"])
    yield from wait(lambda: any(j["id"] == job["id"] and j["phase"] == "app_stopped" for j in cli("status", "--all")))
    check("Confirmed stop restored both the link and the original handler while Notepad stayed open",
          restored(config, original) and windows('("notepad.exe" "notepad.exe")')
          and [j["id"] for j in cli("status") if j["phase"] == "running"] == [editor["id"]])
    yield from wait(lambda: not app.dialogs.stop_prompts and not app.dialogs.close_requests
                    and not row().get_subtitle())
    capture("stopped")
    cli("stop", editor["id"])
    yield from wait(lambda: not cli("status"))
    check("No remaining app after closing Notepad normally", not claude_window())


def workflow():
    previous = HOME / ".local/share/applications" / PREVIOUS
    previous.write_text("[Desktop Entry]\nType=Application\nName=Test receiver\n"
                        f"Exec=/usr/bin/false %U\nMimeType={TYPE};\n")
    run("update-desktop-database", previous.parent)
    config = HOME / ".config/mimeapps.list"
    original = f"[Default Applications]\n{TYPE}={PREVIOUS}\n"
    config.write_text(original)
    cli("claude-links", "auto")
    record, = cli("app", "list")
    try:
        if GNOME:
            for attempt in (1, 2):
                yield from gnome_tray_menu(record, config, original, attempt)
            yield from stop_with_editor(record, config, original, hide_tray=False)
            return
        yield from tray_menu(record, config, original)
        if os.environ.get("WINHARBOR_TEST_REPEAT_TRAY") == "1":
            # Diagnose the host accepting a new XEmbed icon at the same X11 ID.
            yield from tray_menu(record, config, original)
            return
        job = yield from start(record)
        window, = visible()
        check("Existing tray client started with temporary routing", cli("claude-links")["ready"])
        click(row(), "停止")
        yield from wait(lambda: not visible() and job["id"] in app.dialogs.close_requests)
        check("Close hides the window and keeps the login handoff", cli("claude-links")["active"])
        yield from wait(question)
        prompt = question()
        check("Still running prompt names the chosen app, explains data loss and defaults to cancel",
              record["name"] in prompt.get_heading() and "通知領域" in prompt.get_body() and "保存" in prompt.get_body()
              and prompt.get_default_response() == "close" and not visible())
        yield 550
        capture("still-running")
        click(prompt, "キャンセル")
        yield from wait(lambda: not question() and job["id"] not in app.dialogs.close_requests)
        check("Cancel keeps the same launch and link", cli("claude-links")["ready"]
              and [j["id"] for j in cli("status")] == [job["id"]])
        app.window.present()
        click(row(), "表示")
        yield from wait(question)
        confirm = question()
        check("A hidden client is not silently relaunched",
              confirm.get_default_response() == "close" and "通知領域" in confirm.get_body() and "新しいウィンドウ" in confirm.get_body()
              and [j["id"] for j in cli("status")] == [job["id"]])
        yield 500
        capture("reopen")
        click(confirm, "もう一度開く")
        yield from wait(lambda: visible() == [window] and b"second-instance:" in app_log().read_bytes())
        yield from wait(lambda: [j["id"] for j in cli("status") if j["phase"] == "running"] == [job["id"]])
        check("Reopen returns to exactly the same window and running job",
              app_log().read_bytes().count(b"second-instance:") == 1 and cli("claude-links")["ready"]
              and job["id"] not in app.dialogs.close_requests)
        yield 1600
        run("xdotool", "windowactivate", "--sync", window)
        # Pinned x64 build, Japanese menus on a 96 dpi Xvfb display.
        def point(x, y, *, select=False):
            args = ("click", "1") if select else ()
            run("xdotool", "mousemove", "--window", window, str(x), str(y), *args)

        point(25, 22, select=True)
        yield 550
        point(95, 47)
        yield 650
        capture("claude-exit")
        point(195, 47)
        yield 300
        point(195, 245, select=True)
        yield from wait(lambda: not cli("status"))
        check("File > Exit closes Windows Claude and restores the previous handler",
              restored(config, original))

        yield from stop_with_editor(record, config, original, hide_tray=True)
    finally:
        if cli("status"):
            capture("error")
            cli("env", "stop", record["environment"], "--yes")


if __name__ == "__main__":
    assert Path("/project/tests/tray_flow.py").samefile(__file__)
    assert os.geteuid() != 0 and str(HOME).startswith("/tmp/winharbor-qa.") and HOME.name == "検証 Home"
    assert {line.split(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()[2:]} == {"lo"}

    from gtk_flow import Adw, app, check, cli, click, first, main, wait

    with gnome_desktop() if GNOME else desktop():
        sys.exit(main(workflow))
