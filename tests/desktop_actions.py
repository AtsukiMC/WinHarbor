"""Invoke real desktop actions in an isolated session through GIO."""

import shutil
import subprocess
import sys
from pathlib import Path

from gi.repository import Gio

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desktop_support import (
    APP,
    ENTRY,
    HOME,
    Atspi,
    cli,
    command,
    find,
    launch,
    visible,
    wait,
)


def element(name, role="label"):
    return find(Atspi.get_desktop(0), name, role)


def dismiss(window):
    command("xdotool", "windowfocus", window, "key", "Escape")


def main():
    defaults = HOME / ".config/mimeapps.list"
    baseline = b"[Default Applications]\napplication/zip=test-archive.desktop;\n"
    defaults.write_bytes(baseline)
    command("dist/winharbor", "install", "--open-with", "--no-quick-open")
    command("desktop-file-validate", ENTRY)
    entry = Gio.DesktopAppInfo.new_from_filename(str(ENTRY))
    assert entry.list_actions() == ["Open", "Games", "Folders", "Activity"]
    entry.launch_action("Folders", None)
    wait(lambda: element("今すぐ準備", "push button"))
    original = visible("WinHarbor")
    assert original.isdigit()
    entry.launch_action("Games", None)
    wait(lambda: element("ゲームを追加", "push button"))
    entry.launch_action("Activity", None)
    wait(lambda: element("実行中の処理はありません"))
    assert visible("WinHarbor") == original
    print("PASS GIO activated Folders, Games and Activity in the same manager window", flush=True)

    entry.launch_action("Open", None)
    picker = wait(lambda: visible("ファイルを開く"))
    assert picker.isdigit() and original == visible("WinHarbor")
    dismiss(picker)
    wait(lambda: not visible("ファイルを開く"))
    assert not cli("status", "--all")
    print("PASS Cancelling the native file picker launched nothing", flush=True)

    # A second invocation must not need the first manager to close.
    subprocess.run([APP, "gui", "--show", "folders"], check=True, timeout=8)
    wait(lambda: element("今すぐ準備", "push button"))
    assert visible("WinHarbor") == original
    files = [HOME / name for name in ("エディター 1.exe", "テスト 2.exe")]
    for source, name in zip(("arguments.exe", "window64.exe"), files):
        shutil.copyfile(Path("build/fixtures", source), name)
        launch(name)
    prompts = wait(lambda: (ids if len(ids := visible("Windows ファイルを開く").splitlines()) == 2 else None))
    assert all(element(file.name) for file in files)
    main_pid = command("xdotool", "getwindowpid", original)
    assert len({main_pid, *(command("xdotool", "getwindowpid", window) for window in prompts)}) == 3
    for window in prompts:
        dismiss(window)
    wait(lambda: not visible("Windows ファイルを開く"))
    assert not cli("app", "list") and not cli("status", "--all")
    assert visible("WinHarbor") == original and defaults.read_bytes() == baseline
    print("PASS Two independent EXE prompts left the manager, catalog and defaults intact", flush=True)
    command("xdotool", "windowfocus", original, "key", "ctrl+q")
    wait(lambda: not visible("WinHarbor"), 8)


if __name__ == "__main__":
    main()
