"""Nautilus 46, GNOME Open With, installed desktop file, GTK and real Wine.

Inputs are confined to the Xvfb display and disposable XDG tree made by isolated.sh.
A baseline app makes it possible to assert that the chosen default is preserved.
"""

import hashlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desktop_support import (
    APP,
    ENTRY,
    EXE,
    HOME,
    MSI,
    Atspi,
    cli,
    click,
    command,
    default,
    direct_launch,
    find,
    launch,
    open_zip,
    screenshot,
    setup,
    visible,
    wait,
    zip_preview,
)


def choose(path, label, stem, *, quick=False):
    process = subprocess.Popen(["nautilus", "--select", path])
    try:
        window = wait(lambda: visible(path.parent.name)).splitlines()[0]
        wait(lambda: find(Atspi.get_desktop(0), path.name, "table cell"))
        time.sleep(0.6)
        command("xdotool", "windowfocus", window)
        click(281, 142, 3)
        screenshot(stem + "-menu", 580, 602)
        # ZIPs also have “Extract” and “Extract to…” above “Open With…”.
        click(330, 262 if stem == "zip" else 196)
        chooser = wait(lambda: visible("Open File")).splitlines()[0]
        command("xdotool", "windowfocus", chooser)
        click(122, 156)  # focus the chooser's tree view, initially on the default
        command("xdotool", "type", "--delay", "45", "WinHarbor")
        time.sleep(0.5)
        command("xdotool", "key", "Escape")  # dismiss the search popup, retaining its selection
        time.sleep(0.3)
        assert visible("Open File")
        always = wait(lambda: find(Atspi.get_desktop(0), "Always use for this file type", "check box"))
        assert not always.get_state_set().contains(Atspi.StateType.CHECKED)
        screenshot(stem + "-choice", 446, 560)
        click(399, 30)
        if stem == "line":
            wait(lambda: visible("Windows 版 LINE"))
            wait(lambda: find(Atspi.get_desktop(0), label, "push button"))
            screenshot("line-from-files", 480, 405)
            assert not cli("status", "--all") and not cli("app", "list")
            click(57, 27)  # Cancel. The offline LINE test exercises the other button.
            wait(lambda: not visible("Windows 版 LINE"))
            return
        if stem == "zip":
            return zip_preview(path, "nautilus")
        if quick:
            return direct_launch(path)
        wait(lambda: visible("Windows アプリを開く"))
        wait(lambda: find(Atspi.get_desktop(0), str(path), "label"))
        submit = wait(lambda: find(Atspi.get_desktop(0), label, "push button"))
        time.sleep(0.35)
        screenshot(stem + "-confirm", 510, 510)
        if stem == "exe":
            # The preparation and download notices can change the row position.
            trust = wait(lambda: find(Atspi.get_desktop(0), "次回からこのファイルの確認を省略", "label"))
            rect = trust.get_extents(Atspi.CoordType.WINDOW)
            click(rect.x + 5, rect.y + rect.height // 2)
        assert submit.do_action(0), label
        wait(lambda: any(j["path"] == str(path) for j in cli("status", "--all")))
        screenshot(stem + "-progress", 510, 510)
        wait(lambda: not cli("status"), timeout=200)
        result = next(j for j in cli("status", "--all") if j["path"] == str(path))
        assert result["phase"] == "done", command(APP, "logs", result["id"])
        return result["environment"]
    finally:
        command("nautilus", "-q", check=False)
        process.wait(timeout=15)


def line_from_files(source):
    setup()
    command(APP, "install", "--open-with", "--quick-open")
    assert " desktop --quick %f" in ENTRY.read_text()
    sys.path.insert(0, str(APP))
    from winharbor.line_setup import BOOTSTRAP_SHA256
    if not source.is_file():
        raise ValueError("Set LINE_BOOTSTRAP. See docs/TESTING.md.")
    with source.open("rb") as file:
        data = file.read(4 * 1024**2 + 1)
    assert hashlib.sha256(data).hexdigest() == BOOTSTRAP_SHA256
    path = HOME / "FilesEXE/LineInst (1).exe"
    path.parent.mkdir()
    path.write_bytes(data)
    before = cli("env", "list")
    choose(path, "取得して開く", "line")
    print("PASS Nautilus Open With offers LINE setup for a numbered download", flush=True)
    assert not cli("status", "--all") and not cli("app", "list")
    assert before == cli("env", "list") and "test.baseline.desktop" in default(EXE)
    print("PASS Cancel leaves jobs, apps, environments and the EXE default unchanged", flush=True)


def main():
    setup()
    files = []
    for folder, filename, source in (("FilesEXE", "試験 1 % (2).exe", "probe.exe"),
                                     ("FilesMSI", "日本語 製品.msi", "probe.msi")):
        path = HOME / folder / filename
        path.parent.mkdir()
        shutil.copyfile(Path("build/fixtures") / source, path)
        files.append(path)
    exe, msi = files
    env_id = choose(exe, "起動", "exe")
    prefix = Path(cli("env", "path", env_id))
    marker = prefix / "drive_c/direct.txt"
    assert marker.read_text(encoding="utf-16le") == "x64"
    record = next(a for a in cli("app", "list") if a["path"] == str(exe))
    assert record["trusted"]
    assert "test.baseline.desktop" in default(EXE)
    print("PASS Nautilus EXE right-click -> Open With -> WinHarbor -> Wine", flush=True)

    original = marker.stat().st_mtime_ns
    launch(exe)
    wait(lambda: marker.stat().st_mtime_ns != original)
    wait(lambda: not cli("status"))
    assert not visible("Windows アプリを開く")
    with exe.open("ab") as f:
        f.write(b"changed")
    launch(exe)
    wait(lambda: visible("Windows アプリを開く"))
    time.sleep(0.4)
    click(54, 28)  # cancel
    wait(lambda: not visible("Windows アプリを開く"))
    assert len(cli("status", "--all")) == 2
    print("PASS trusted replay, changed executable confirmation and cancel", flush=True)

    command(APP, "install", "--open-with", "--quick-open")
    direct = HOME / "DirectEXE/初回 100% & 新規.exe"
    direct.parent.mkdir()
    shutil.copyfile("build/fixtures/probe.exe", direct)
    original = marker.stat().st_mtime_ns
    assert choose(direct, None, "direct", quick=True) == env_id
    assert marker.stat().st_mtime_ns != original
    print("PASS Nautilus Open With starts a new EXE immediately without confirmation", flush=True)
    with direct.open("ab") as file:
        file.write(b"update")
    launch(direct)
    wait(lambda: visible("Windows アプリを開く"))
    time.sleep(0.4)
    click(54, 28)
    wait(lambda: not visible("Windows アプリを開く"))
    assert len(cli("status", "--all")) == 3
    print("PASS quick open detects changed bytes and allows cancellation", flush=True)
    command(APP, "install", "--no-quick-open")

    cli("app", "add", msi, "-e", env_id, "--args", '["/qn"]')
    assert choose(msi, "インストール", "msi") == env_id
    installed = prefix / "drive_c/Program Files (x86)/WinHarbor Probe/helper.exe"
    assert installed.read_bytes() == Path("build/fixtures/helper.exe").read_bytes()
    assert "test.baseline.desktop" in default(MSI)
    print("PASS Nautilus MSI right-click -> same environment -> installed bytes", flush=True)

    command(APP, "install", "--open-with", "--quick-open")
    for mime in (EXE, MSI, "application/x-msdownload"):
        assert ENTRY.name in command("gio", "mime", mime)
        assert "test.baseline.desktop" in default(mime)
    open_zip(choose, env_id)
    launch()
    wait(lambda: visible("WinHarbor"))
    print("PASS advertised MIME handlers, defaults preserved and menu launch", flush=True)
    window = visible("WinHarbor").splitlines()[0]
    command("xdotool", "windowfocus", window)
    time.sleep(0.5)
    click(995, 28)
    wait(lambda: not visible("WinHarbor"))
    command(APP, "uninstall")
    assert not ENTRY.exists() and marker.is_file()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--line"]:
        line_from_files(Path(sys.argv[2]))
    else:
        main()
