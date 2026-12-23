"""Double-click the extracted executable, add it to the menu and check user consent."""

import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desktop_support import (
    APP,
    ENTRY,
    HOME,
    Atspi,
    click,
    command,
    find,
    launch,
    screenshot,
    visible,
    wait,
)


def press(name):
    target = wait(lambda: find(Atspi.get_desktop(0), name, "push button"), 8)
    assert target.do_action(0), name


def main():
    manifest = json.loads(Path("dist/manifest.json").read_bytes())
    version = manifest["version"]
    archive = Path("dist", f'WinHarbor-{version}-{manifest["target"]}.tar.gz')
    base = HOME / "ダウンロード"
    base.mkdir()
    command("tar", "-xzf", archive, "-C", base)
    path = base / f"WinHarbor-{version}" / "dist/winharbor"
    assert path.read_bytes() == Path("dist/winharbor").read_bytes()
    assert command("xdg-mime", "query", "filetype", path) == "application/x-executable"
    assert command(path, "--version") == "WinHarbor " + version
    chooser = ENTRY.with_name("io.github.winharbor.WinHarbor.Choose.desktop")
    defaults = HOME / ".config/mimeapps.list"
    preferences = b"[Default Applications]\napplication/x-msi=test.reader.desktop;\n"
    defaults.write_bytes(preferences)
    print("PASS extracted Linux executable, detected type and CLI version", flush=True)
    process = subprocess.Popen(["nautilus", "--select", path])
    try:
        window = wait(lambda: visible("dist")).splitlines()[0]
        wait(lambda: find(Atspi.get_desktop(0), path.name, "table cell"))
        time.sleep(0.7)
        command("xdotool", "windowfocus", window)
        # The third icon is the selected executable in the extracted dist/ folder.
        command("xdotool", "mousemove", "615", "141", "click", "--repeat", "2", "--delay", "100", "1")
        wait(lambda: visible("WinHarbor"))
        wait(lambda: find(Atspi.get_desktop(0), "メニューに追加", "push button"))
        time.sleep(0.5)
        assert not ENTRY.exists() and not APP.exists()
        screenshot("first-open", 1024, 680)
        print("PASS file manager launches the portable app without installing anything", flush=True)
        click(104, 645)
        wait(lambda: visible("WinHarbor を追加"))
        wait(lambda: find(Atspi.get_desktop(0), "追加", "push button"))
        time.sleep(0.3)
        screenshot("first-install", 510, 390)
        assert not ENTRY.exists() and defaults.read_bytes() == preferences
        click(450, 140)  # Opt out of the proposed Open With entry, retaining menu-only installation.
        assert not ENTRY.exists() and defaults.read_bytes() == preferences
        click(458, 27)
        wait(lambda: ENTRY.exists() and not visible("WinHarbor を追加"))
        command("desktop-file-validate", ENTRY)
        assert APP.read_bytes() == path.read_bytes()
        assert not chooser.exists()
        assert "MimeType=" not in ENTRY.read_text() and defaults.read_bytes() == preferences
        print("PASS menu addition from GUI with opt-in file types and unmodified defaults", flush=True)
        click(995, 28)
        wait(lambda: not visible("WinHarbor"))
        launch()
        wait(lambda: visible("WinHarbor"))
        time.sleep(0.8)
        assert not find(Atspi.get_desktop(0), "メニューに追加", "push button")
        # Each window opens at (0, 0) in Xvfb. Follow the label when pages change order.
        settings = wait(lambda: find(Atspi.get_desktop(0), "設定", "label"))
        bounds = settings.get_extents(Atspi.CoordType.WINDOW)
        assert bounds.width > 0 and bounds.height > 0
        click(bounds.x + bounds.width // 2, bounds.y + bounds.height // 2)
        press("アンインストール")
        press("キャンセル")
        time.sleep(0.4)
        assert APP.is_file() and ENTRY.is_file()
        print("PASS installed menu relaunch and uninstall cancellation", flush=True)
        press("アンインストール")
        press("削除する")
        wait(lambda: not visible("WinHarbor"))
        assert not ENTRY.exists() and not APP.exists()
        assert path.is_file() and defaults.read_bytes() == preferences
        assert (HOME / ".local/share/winharbor/catalog.sqlite3").is_file()
        print("PASS GUI uninstall retains the original executable, preferences and catalog", flush=True)
        # Repeat using the default choice. Nothing in Settings or in a
        # terminal should be necessary to make Open With work.
        with subprocess.Popen([path]) as second:
            wait(lambda: visible("WinHarbor"))
            press("メニューに追加")
            wait(lambda: visible("WinHarbor を追加"))
            press("追加")
            wait(lambda: ENTRY.exists() and not visible("WinHarbor を追加"))
            command("desktop-file-validate", ENTRY)
            command("desktop-file-validate", chooser)
            assert " open-with %F\n" in chooser.read_text() and "--quick" not in chooser.read_text()
            launcher = ENTRY.read_text()
            assert " desktop %f\n" in launcher and "--quick" not in launcher and "application/x-msi;" in launcher
            assert "application/vnd.microsoft.portable-executable;" in launcher
            assert defaults.read_bytes() == preferences
            print("PASS Default GUI addition advertises Open With with confirmation", flush=True)
            click(995, 28)
            second.wait(timeout=12)
    finally:
        command("nautilus", "-q", check=False)
        process.wait(timeout=15)


if __name__ == "__main__":
    main()
