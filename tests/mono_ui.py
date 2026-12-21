"""Recover a missing dependency from the GUI, then rerun the same Windows app."""

import json
import os
import subprocess
import sys
from pathlib import Path

from PIL import ImageGrab

assert Path.home() == Path("/tmp/winharbor-qa.offline/home") and os.getuid()
assert {line.partition(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()
        if ":" in line} <= {"lo"}
sys.path.insert(0, str(Path(__file__).resolve().parent))
from gtk_flow import Adw, app, check, cli, click, dialog, first, main, shot, wait

VALUE = "日本語 UI #1"


def window():
    found = subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "^WinHarbor Mono Test$"],
                           check=False, text=True, capture_output=True, timeout=4)
    return found.stdout.splitlines()[0] if found.returncode == 0 else None


def workflow():
    yield 500
    key = cli("env", "create", "検証用 Windows")["id"]
    record = cli("app", "add", "/inputs/日本語 Forms.exe", "-e", key, "--args", json.dumps([VALUE]))
    job = app.jobs.run(app.store.get("apps", record["id"]))
    yield from wait(lambda: app.jobs.get(job)["ended"], 120)
    check("App cannot start before adding Mono", app.jobs.get(job)["phase"] == "failed")
    # Populate the verified download cache locally. No network is available to
    # the GUI, and the MSI must not run until the user accepts the dialog.
    cli("deps", "mono", key, "--verify-only", "--from-dir", "/inputs")
    app.refresh()
    yield 350
    click(first(app.body, Adw.ActionRow, record["name"]), "原因を確認")
    log = dialog()
    yield from wait(lambda: not log.spinner.get_spinning())
    click(log, "Wine Mono を追加")
    confirm = dialog()
    yield from wait(lambda: not confirm.spinner.get_spinning())
    check("One-click recovery opens the correct confirmation dialog without installation",
          confirm.get_title() == "Wine Mono を追加" and not cli("deps", "list", key)["history"])
    click(confirm, "追加")
    yield from wait(lambda: confirm.message.get_visible(), 180)
    if not confirm.message.get_label().startswith("追加しました"):
        raise AssertionError(confirm.message.get_label())
    yield 300
    shot("mono-installed", confirm)
    history = cli("deps", "list", key)["history"]
    check("One installation verified, no automatic retry of the original program",
          len(history) == 1 and history[0]["phase"] == "done" and not cli("status") and not window())
    confirm.close()
    app.refresh()
    click(first(app.body, Adw.ActionRow, record["name"]), "起動")
    yield from wait(window, 45)
    yield 1200
    handle = window()
    subprocess.run(["xdotool", "windowraise", handle, "windowfocus", "--sync", handle], check=True, timeout=4)
    yield 200
    ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save("/evidence/forms-ui.png")
    subprocess.run(["xdotool", "key", "Return"], check=True, timeout=4)
    yield from wait(lambda: not app.jobs.list(active=True))
    last = cli("status", "--all")[0]
    data = Path(cli("env", "path", key)) / "drive_c/managed.txt"
    check("Retry by GUI launched the same EXE, saved Japanese text and returned success",
          last["app"] == record["id"] and last["phase"] == "done" and data.read_bytes() == VALUE.encode())


if __name__ == "__main__":
    sys.exit(main(workflow))
