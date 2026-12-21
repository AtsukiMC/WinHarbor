"""A portable Windows editor must be able to save a Linux document in place."""

import hashlib
import io
import json
import os
import subprocess
import time
import zipfile
from pathlib import Path

from PIL import ImageGrab

HOME = Path.home()
assert HOME == Path("/tmp/winharbor-qa.offline/home") and os.getuid() != 0
OUT = Path("/evidence")
USE_IME = os.environ.get("WINHARBOR_TEST_IME") == "1"
ARCHIVES = (
    ("x64", "npp.8.9.9.1.portable.x64.zip", "cbcefa34677e10fe6dd19802f7d6b3b9860cd6de62afeaae7680e09c51b47779"),
    ("x86", "npp.8.9.9.1.portable.zip", "7b48fceec762e80c2bc781a59739403f7af8b6136ed0ffc369a2680c535ab78a"),
)


def cli(*args):
    raw = subprocess.check_output(["dist/winharbor", "--json", *args], timeout=120)
    return json.loads(raw)


def x11(*args):
    return subprocess.check_output(["xdotool", *args], text=True, timeout=6)


def wait(check, seconds=40):
    deadline = time.monotonic() + seconds
    while not (value := check()):
        if time.monotonic() >= deadline:
            ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(OUT / "timeout.png")
            raise AssertionError("Timed out waiting for the input method, editor, clipboard, or file change")
        time.sleep(0.15)
    return value


def window():
    result = subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "日本語の 資料"],
                            check=False, capture_output=True, text=True, timeout=4)
    return result.stdout.splitlines()


def start_mozc():
    import gi

    gi.require_version("IBus", "1.0")
    from gi.repository import IBus

    config = HOME / ".config/mozc/ibus_config.textproto"
    config.parent.mkdir(parents=True)
    config.write_text('engines { name: "mozc-jp" longname: "Mozc" layout: "default" rank: 80 }\n'
                      'active_on_launch: True\n')
    subprocess.run(["ibus-daemon", "-d", "-x", "--panel=disable", "--emoji-extension=disable",
                    "--config=disable", "--cache=none"], check=True, timeout=8)
    wait(lambda: "@server=ibus" in subprocess.check_output(
        ["xprop", "-root", "XIM_SERVERS"], text=True, timeout=4), 12)
    IBus.init()
    bus = IBus.Bus.new()
    if not bus.is_connected() or not bus.set_global_engine("mozc-jp"):
        raise RuntimeError("Cannot select Mozc in the private IBus session")
    wait(lambda: (engine := bus.get_global_engine()) and engine.get_name() == "mozc-jp", 6)
    print("PASS Mozc selected in a private IBus session", flush=True)


def compose_japanese(arch):
    # Send only ASCII keystrokes. Conversion must come from Mozc through XIM.
    x11("type", "--delay", "140", "nihongo")
    for stage, key in (("hiragana", "space"), ("kanji", "Return")):
        time.sleep(0.6)
        ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(OUT / f"{stage}-{arch}.png")
        x11("key", key)
    time.sleep(0.5)


def clipboard_roundtrip(arch, doc, original, xid):
    # Use two real applications on offline.sh's private X server. X11 clipboard
    # owners must keep dispatching events while another client requests text.
    import gi

    gi.require_version("Gdk", "4.0")
    gi.require_version("Gtk", "4.0")
    from gi.repository import Gdk, GLib, Gtk

    Gtk.init()
    clipboard = Gdk.Display.get_default().get_clipboard()
    context = GLib.MainContext.default()

    def until(check):
        def step():
            for _ in range(40):
                if not context.iteration(False):
                    break
            return check()
        wait(step, 10)

    paste = "　貼り付け「Linux → Windows」& １００％"
    clipboard.set(paste)
    until(clipboard.is_local)
    x11("key", "--clearmodifiers", "ctrl+End", "ctrl+v", "ctrl+s")
    expected = original + paste
    until(lambda: doc.read_bytes() == expected.encode("utf-8-sig"))
    print(f"PASS {arch} pasted Linux text in the Windows editor and saved the original file", flush=True)

    x11("key", "--clearmodifiers", "ctrl+a", "ctrl+c")
    view = Gtk.Window(title="WinHarbor QA Paste")
    entry = Gtk.Entry()
    view.set_child(entry)
    view.present()
    entry.grab_focus()
    until(view.get_mapped)
    receiver = x11("search", "--onlyvisible", "--name", "^WinHarbor QA Paste$").strip()
    x11("windowfocus", "--sync", receiver)
    until(lambda: not clipboard.is_local())
    x11("key", "--clearmodifiers", "ctrl+v")
    until(lambda: entry.get_text() == expected)
    print(f"PASS {arch} the Linux text field received the full Windows selection", flush=True)
    view.close()
    until(lambda: not view.get_visible())
    # On Wine 9, focusing the X11 frame alone leaves Scintilla unfocused
    # after switching from GTK. Click inside the document as a user would.
    x11("windowfocus", "--sync", xid, "mousemove", "--window", xid, "180", "180", "click", "1")
    x11("key", "--clearmodifiers", "ctrl+End", "ctrl+z", "ctrl+s")
    until(lambda: doc.read_bytes() == original.encode("utf-8-sig"))


def run(env, arch, archive, expected):
    package = (Path("/inputs") / archive).read_bytes()
    if hashlib.sha256(package).hexdigest() != expected:
        raise ValueError(f"Unexpected Notepad++ archive: {archive}")
    local = HOME / f"テスト用エディター & {arch}.ZIP"
    local.write_bytes(package)
    index = cli("portable", "info", local)
    assert {"path": "notepad++.exe", "arch": arch} in index["executables"]
    assert any(item["path"] == "updater/GUP.exe" for item in index["executables"])
    app = cli("portable", "add", local, "--exe", "notepad++.exe", "-e", env)
    program = Path(app["path"])
    assert app["arch"] == arch and app["environment"] == env
    assert program.parent.name == expected[:24]
    with zipfile.ZipFile(io.BytesIO(package)) as source:
        assert source.testzip() is None
        for entry in source.infolist():
            if not entry.is_dir():
                assert (program.parent / entry.filename).read_bytes() == source.read(entry)
    assert local.read_bytes() == package
    local.unlink()
    print(f"PASS {arch} Notepad++ ZIP import preserved every file in a separate directory", flush=True)
    shared = HOME / f"文書 & メモ 100% {arch}"
    shared.mkdir()
    doc = shared / "日本語の 資料 & $ 100%.txt"
    initial = "Linux で作成した文書　設定を開く　カタカナとひらがな　資料 １２３ 123.45 MB/s "
    doc.write_bytes(initial.encode("utf-8-sig"))
    win = cli("folders", "path", doc)
    assert win.startswith("H:\\") and cli("folders", "locate", win) == str(doc)
    job = cli("run", app["id"], "--file", doc, "--detach")
    xid = wait(window)[-1]
    # The top-level window appears before Scintilla can accept input.
    time.sleep(1.2)
    title = x11("getwindowname", xid)
    assert doc.name in title and "Notepad++" in title, title
    print(f"PASS {arch} Notepad++ opened the original Linux document", flush=True)
    x11("windowfocus", "--sync", xid, "key", "--clearmodifiers", "ctrl+End")
    if USE_IME:
        compose_japanese(arch)
        edit = "日本語"
    else:
        edit = "WinHarbor-" + arch
        x11("type", "--delay", "35", edit)
    x11("key", "--clearmodifiers", "ctrl+s")
    expected_doc = (initial + edit).encode("utf-8-sig")
    wait(lambda: doc.read_bytes() == expected_doc, 10)
    if USE_IME:
        print(f"PASS {arch} Mozc converted nihongo to 日本語 and saved it", flush=True)
    print(f"PASS {arch} UTF-8 BOM, Japanese text, punctuation, and user edit saved in place", flush=True)
    time.sleep(0.5)
    ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(OUT / f"editor-{arch}.png")
    if not USE_IME:
        clipboard_roundtrip(arch, doc, initial + edit, xid)
    assert cli("stop", job["id"])["id"] == job["id"]
    wait(lambda: not window() and not cli("status"))
    event = next(entry for entry in cli("status", "--all") if entry["id"] == job["id"])
    assert event["phase"] == "done" and event["code"] == 0, (event["phase"], event["code"])
    assert doc.read_bytes() == expected_doc
    print(f"PASS {arch} normal close completed and preserved the edit", flush=True)


def main():
    net = Path("/proc/net/dev").read_text().splitlines()
    assert {s.partition(":")[0].strip() for s in net if ":" in s} <= {"lo"}
    if USE_IME:
        start_mozc()
    env = cli("env", "create", "日本語")["id"]
    assert cli("env", "init", env)["phase"] == "done"
    cli("env", "default", env)
    cli("folders", "connect")
    for archive in ARCHIVES:
        run(env, *archive)


if __name__ == "__main__":
    main()
