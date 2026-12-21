"""Real LINE setup, without a network, personal home, or agreement to the license."""

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import ImageGrab

assert os.getuid() and Path.home() == Path("/tmp/winharbor-qa.offline/home")
assert {line.partition(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()
        if ":" in line} == {"lo"}
sys.path.insert(0, str(Path(__file__).resolve().parent))
from gtk_flow import (
    OUT,
    PROGRAM,
    Adw,
    Gtk,
    app,
    check,
    cli,
    click,
    dialog,
    first,
    main,
    shot,
    wait,
)

from winharbor import diagnostics, line_setup

# Re-evaluate button positions and window titles for each new installer.
BOOTSTRAP_SHA = "5dbceadb14d130b76f8d16c3519f0e41ac0cbb5b4c6bdae302a850a7cf0a2462"
FULL_SHA = "4257ff09e79983c4b96010b24c82c8b7280a56ddac57f05ebd2fe8797f2aad81"


def window(title, width, height):
    tree = subprocess.check_output(["xwininfo", "-root", "-tree"], text=True, timeout=5)
    matches = re.findall(
        rf'(0x[0-9a-f]+) "{re.escape(title)}": \("lineinst.exe" "lineinst.exe"\)\s+'
        rf'{width}x{height}[+-]\d+[+-]\d+\s+([+-]\d+)([+-]\d+)', tree)
    if len(matches) != 1:
        return None
    xid, x, y = matches[0]
    if "IsViewable" in subprocess.check_output(["xwininfo", "-id", xid], text=True, timeout=5):
        return int(x), int(y)


def capture(title, width, height, name, point=None):
    yield from wait(lambda: window(title, width, height))
    yield 450
    x, y = window(title, width, height)
    ImageGrab.grab(bbox=(x, y, x + width, y + height), xdisplay=os.environ["DISPLAY"]).save(OUT / f"{name}.png")
    if point:
        # Only the exact dialogs of the two hash-pinned binaries below.
        subprocess.run(["xdotool", "mousemove", str(x + point[0]), str(y + point[1]), "click", "1"],
                       check=True, timeout=5)


def workflow():
    yield 400
    check("Tested versions match production", BOOTSTRAP_SHA == line_setup.BOOTSTRAP_SHA256
          and FULL_SHA == line_setup.FULL.sha256)
    for name, expected in (("bootstrap.exe", BOOTSTRAP_SHA), ("LineInst.exe", FULL_SHA)):
        with (Path("/inputs") / name).open("rb") as stream:
            check(f"Verified input {name}", hashlib.file_digest(stream, "sha256").hexdigest() == expected)
    small = Path.home() / "ダウンロード & Test/LineInst.exe"
    small.parent.mkdir()
    shutil.copyfile("/inputs/bootstrap.exe", small)
    app.dialogs.open_path(small, quick=True)
    offer = dialog()
    yield 400
    shot("line-offer", offer)
    check("Quick open offers full setup before any download", offer.submit_button.get_label() == "取得して開く")
    offer.close()
    check("Cancel leaves environment, app, job and download lists empty",
          not app.envs.list() and not app.apps.list() and not app.jobs.list() and not line_setup.cache_folder(app.store))
    advice = subprocess.run([PROGRAM, "open", small], check=False, capture_output=True, text=True, timeout=10)
    check("CLI offers the same package without starting the downloader",
          advice.returncode != 0 and "winharbor package line" in advice.stderr and not app.jobs.list())

    env = cli("env", "create", "テスト 用", "--windows", "win11")
    key = env["id"]
    original = cli("open", small, "-e", key, "--original", "--detach")
    try:
        yield from wait(lambda: window("LINE", 302, 115))
        pending = app.jobs.get(original["id"])
        check("Original is still running when Wine shows the signature error", pending["code"] is None)
        yield from capture("LINE", 302, 115, "bootstrap-error", (154, 94))
        yield from wait(lambda: not cli("status"))
        failure = app.jobs.get(original["id"])
        check("Real Wine downloader failure reproduced", failure["code"] == 255 and failure["phase"] == "failed")
        report = cli("diagnose", failure["id"])
        check("CLI diagnosis identifies the recovery command and environment",
              diagnostics.LINE_HINT in report["message"] and f"package line -e {key}" in report["message"])
        verified = cli("package", "line", "--verify-only", "--from-dir", "/inputs")
        check("Preparation does not launch another process",
              verified["sha256"] == line_setup.FULL.sha256 and len(app.jobs.list()) == 1)
        app.dialogs.run_app(app.apps.list()[0])
        prompt = dialog()
        advanced = first(prompt, Gtk.Expander)
        check("Setup does not ask the user to select a drive", not advanced.get_expanded())
        advanced.set_expanded(True)
        target = first(prompt, Adw.ComboRow, "インストール先")
        check("Reopening the old registration offers the verified file and original environment",
              target.get_selected_item().get_string() == env["name"]
              and prompt.submit_button.get_label() == "セットアップを開く")
        prompt.close()
        # Use a stale row from before parent exit, as an already-open log would.
        app.dialogs.log(pending)
        log = dialog()
        yield from wait(lambda: not log.spinner.get_spinning())
        click(log, "再読込")
        yield from wait(lambda: not log.spinner.get_spinning())
        yield 350
        shot("line-log", log)
        click(log, "LINE のセットアップを開く")
        recovered = dialog()
        check("Log offers the verified cached package", recovered.submit_button.get_label() == "セットアップを開く")
        click(recovered, "セットアップを開く")
        yield from wait(lambda: any(j["phase"] == "running" for j in app.jobs.list(active=True)))
        running, = app.jobs.list(active=True)
        check("Correct target and trusted content in the worker",
              running["environment"] == key and running["fingerprint"] == verified["sha256"]
              and running["path"] == verified["path"] and running["path"] != str(small))
        yield from capture("Installer Language", 336, 119, "language", (175, 99))
        yield from capture("LINE セットアップ", 579, 361, "welcome", (420, 340))
        # The license page has a trailing space. Never interact with that page.
        yield from capture("LINE セットアップ ", 579, 361, "terms")
        check("Interactive setup reached the license screen without accepting")
        check("No extra setup registration, permission or default change",
              len(app.apps.list()) == 1 and not app.envs.standard() and not app.apps.list()[0]["trusted"])
    finally:
        if cli("status", "-e", key):
            cli("env", "stop", key, "--yes")
            yield from wait(lambda: not cli("status", "-e", key))


if __name__ == "__main__":
    sys.exit(main(workflow))
