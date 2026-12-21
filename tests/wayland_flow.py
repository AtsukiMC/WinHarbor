"""GTK Wayland client and Wine X11 client on one isolated Weston compositor."""

import json
import logging
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from PIL import ImageGrab

assert Path.home() == Path("/tmp/winharbor-qa.offline/home") and os.getuid() != 0
OUTER = os.environ["DISPLAY"]
PROGRAM = Path.home() / ".local/bin/winharbor"
LOG = Path("/tmp/weston.log")
WIDTH, HEIGHT = 1280, 840


def weston():
    """Support system Weston or a locally extracted Ubuntu 24.04 Weston 13."""
    # The private /dev has no GPU. GLX can still load vendor EGL libraries even
    # with glamor disabled, so limit the nested compositor to software Mesa.
    environment = dict(os.environ, XWAYLAND_NO_GLAMOR="1", LIBGL_ALWAYS_SOFTWARE="1")
    mesa = Path("/usr/share/glvnd/egl_vendor.d/50_mesa.json")
    if mesa.exists():
        environment["__EGL_VENDOR_LIBRARY_FILENAMES"] = str(mesa)
    base = Path("/opt/weston")
    executable = "weston"
    if base.is_dir():
        libs = base / "lib/x86_64-linux-gnu"
        modules = [libs / "libweston-13/x11-backend.so", libs / "libweston-13/xwayland.so",
                   libs / "weston/kiosk-shell.so"]
        environment.update(WESTON_MODULE_MAP=";".join(f"{p.name}={p}" for p in modules),
                           WESTON_DATA_DIR=str(base / "share/weston"),
                           LD_LIBRARY_PATH=f"{libs}:{libs}/weston")
        executable = str(base / "bin/weston")
    return subprocess.Popen(
        [executable, "--backend=x11", "--renderer=pixman", "--shell=kiosk", "--no-config",
         "--socket=wayland-wh", "--xwayland", "--idle-time=0", f"--log={LOG}",
         f"--width={WIDTH}", f"--height={HEIGHT}"], env=environment)


def connect(server):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and server.poll() is None:
        value = LOG.read_text() if LOG.is_file() else ""
        match = re.search(r"xserver listening on display (:\d+)", value)
        if match and (Path(os.environ["XDG_RUNTIME_DIR"]) / "wayland-wh").is_socket():
            assert match[1] != OUTER
            os.environ.update(DISPLAY=match[1], WAYLAND_DISPLAY="wayland-wh", XDG_SESSION_TYPE="wayland",
                              GDK_BACKEND="wayland", GSK_RENDERER="cairo", GSETTINGS_BACKEND="memory")
            return
        time.sleep(0.1)
    raise RuntimeError("Weston or Xwayland failed to start")


def cli(*args):
    return json.loads(subprocess.check_output([PROGRAM, "--json", *args], text=True, timeout=200))


def screenshot(name):
    # The parent Xvfb hosts only Weston's X11 output. No host session is mounted.
    ImageGrab.grab(xdisplay=OUTER, bbox=(0, 0, WIDTH, HEIGHT)).save(f"/evidence/{name}.png")


def exercise():
    subprocess.run(["dist/winharbor", "install"], check=True)
    runtime = cli("runtime", "list")[0]
    print("Wine:", runtime["version"], runtime["loader"], flush=True)
    if Path("/opt/test-wine").is_dir():
        assert runtime["loader"] == "/opt/test-wine/bin/wine"
    cli("env", "create", "Wayland 検証用")
    assert cli("env", "init", "Wayland 検証用")["phase"] == "done"
    prefix = Path(cli("env", "path", "Wayland 検証用"))
    document = prefix / "drive_c/日本語 文書.txt"
    original = "WinHarbor\r\n日本語のテキストファイルをメモ帳で開きました。\r\n"
    document.write_bytes(original.encode("utf-16"))
    record = cli("app", "add", prefix / "drive_c/windows/system32/notepad.exe", "--name", "メモ帳",
                 "--args", json.dumps(["C:\\" + document.name]))
    sys.path.insert(0, str(PROGRAM))
    from winharbor.ui import Harbor
    from winharbor.widgets import GLib
    app = Harbor()
    checks = []

    def run():
        assert app.window.get_visible() and app.window.get_mapped()
        assert app.window.get_display().__gtype__.name == "GdkWaylandDisplay"
        print("PASS installed GTK manager mapped on a native Wayland display", flush=True)
        screenshot("manager")
        app.dialogs.run_app(record)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            tree = subprocess.check_output(["xwininfo", "-root", "-tree"], text=True, timeout=6)
            if document.name in tree:
                break
            yield 200
        else:
            raise AssertionError("Wine window with document not present on Xwayland: " + tree)
        yield 1800
        assert any(j["app"] == record["id"] and j["phase"] == "running" for j in cli("status"))
        print("PASS GTK launch and matching Wine Notepad window on Xwayland", flush=True)
        # Send key events only to the isolated nested X server.
        suffix = "Wayland + Xwayland"
        for action in (["key", "ctrl+End"], ["type", "--delay", "35", suffix], ["key", "ctrl+s"]):
            subprocess.run(["xdotool", *action], check=True, timeout=8)
            yield 350
        screenshot("notepad")
        actual = document.read_bytes()
        assert actual == (original + suffix).encode("utf-16"), repr(actual)
        print("PASS keyboard edit and save of the exact Unicode document bytes", flush=True)
        cli("env", "stop", record["environment"], "--yes")
        deadline = time.monotonic() + 30
        while cli("status"):
            assert time.monotonic() < deadline
            yield 125
        assert cli("status", "--all")[0]["phase"] == "stopped"
        print("PASS CLI stop and final session status", flush=True)
        checks.append(True)

    steps = run()

    def step():
        try:
            delay = next(steps)
        except StopIteration:
            app.quit()
        except Exception:
            logging.getLogger(__name__).exception("Wayland の操作テストに失敗しました")
            app.quit()
        else:
            GLib.timeout_add(delay, step)
        return GLib.SOURCE_REMOVE

    app.connect("activate", lambda _: GLib.timeout_add(1500, step))
    assert app.run(["winharbor"]) == 0 and checks and app.error_code == 0


def main():
    server = weston()
    try:
        connect(server)
        exercise()
    except Exception:
        if LOG.is_file():
            print(LOG.read_text())
        raise
    finally:
        server.terminate()
        server.wait(timeout=10)


if __name__ == "__main__":
    main()
