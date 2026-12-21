"""Edit a document using an actual IBus conversion or GTK clipboard across Windows and Linux."""
import hashlib
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parent))
from editor_flow import (
    HOME,
    OUT,
    USE_IME,
    cli,
    clipboard_roundtrip,
    compose_japanese,
    start_mozc,
    wait,
    x11,
)


def editor(doc):
    result = subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "サクラエディタ32bit"],
                            check=False, capture_output=True, text=True, timeout=5)
    for xid in result.stdout.splitlines():
        if doc.name in x11("getwindowname", xid):
            return xid


def exercise(app, codec):
    doc = HOME / f"テスト & %u 原稿 {codec}.txt"
    initial = "大阪で　資料を編集します。　日本語の原稿　"
    doc.write_bytes(initial.encode(codec))
    job = cli("run", app, "--file", doc, "--detach")
    xid = wait(lambda: editor(doc))
    time.sleep(1)
    assert editor(doc) == xid
    x11("windowfocus", "--sync", xid, "key", "--clearmodifiers", "ctrl+End")
    if USE_IME:
        compose_japanese(codec)
        x11("key", "--clearmodifiers", "ctrl+s")
        expected = (initial + "日本語").encode(codec)
        wait(lambda: doc.read_bytes() == expected, 12)
        print(f"PASS Sakura Editor saved Mozc input in place, byte-exact {codec}", flush=True)
    else:
        clipboard_roundtrip("Sakura", doc, initial, xid)
        expected = initial.encode(codec)
        assert doc.read_bytes() == expected
        print("PASS restored the original text via Undo", flush=True)
    ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(OUT / f"edited-{codec}.png")
    x11("key", "--clearmodifiers", "alt+F4")
    wait(lambda: not editor(doc) and not cli("status"), 50)
    end = next(j for j in cli("status", "--all") if j["id"] == job["id"])
    assert end["phase"] == "done" and end["code"] == 0 and doc.read_bytes() == expected
    print("PASS changes survived editor exit", flush=True)


def main():
    assert {x.partition(":")[0].strip() for x in Path("/proc/net/dev").read_text().splitlines()
            if ":" in x} <= {"lo"}
    package, = Path("/inputs").glob("*.zip")
    assert hashlib.sha256(package.read_bytes()).hexdigest() == (
        "9973140125159c1615cb1841af2ecf700a87aa3f45c3414b87a0e8c6c864700c")
    if USE_IME:
        start_mozc()
    archive = HOME / package.name
    shutil.copyfile(package, archive)
    app = cli("portable", "add", archive, "--exe", "sakura.exe")
    assert app["arch"] == "x86" and not app["trusted"]
    print("PASS Sakura Editor x86 ready for input", flush=True)
    for codec in (["utf-8-sig", "cp932"] if USE_IME else ["utf-8-sig"]):
        exercise(app["id"], codec)


if __name__ == "__main__":
    main()
