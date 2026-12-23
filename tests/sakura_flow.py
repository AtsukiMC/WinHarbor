"""Two official Sakura Editor distributions, an offline Windows session and the real Linux desktop."""

import hashlib
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desktop_support import (
    APP,
    ENTRY,
    EVIDENCE,
    HOME,
    Atspi,
    cli,
    click,
    command,
    default,
    find,
    launch,
    screenshot,
    setup,
    visible,
    wait,
)

KIND = os.environ["WINHARBOR_TEST_SAKURA"]
LIBRARY = os.getenv("WINHARBOR_TEST_LIBRARY") == "1"
KDE = os.getenv("WINHARBOR_TEST_DOLPHIN") == "1"
CHECKSUMS = {
    "Exe": "9973140125159c1615cb1841af2ecf700a87aa3f45c3414b87a0e8c6c864700c",
    "Installer": "abdbfcd349c47885c1db6911c83d73cf9057acc1fabd1f4e4e4da84c79752f03",
}
NAME = "サクラエディタ"
FILES = "「別のアプリケーションで開く」に追加"


def press(label):
    action = wait(lambda: find(Atspi.get_desktop(0), label, "push button"), 12)
    assert action.do_action(0), label


def enable(label):
    time.sleep(0.4)
    target = wait(lambda: find(Atspi.get_desktop(0), label, "label"), 6)
    rect = target.get_extents(Atspi.CoordType.WINDOW)
    click(rect.x + 5, rect.y + rect.height // 2)


def download_while_open(source, download):
    """Returning to the manager must pick up new files without a restart."""
    launch()
    manager = wait(lambda: visible("WinHarbor"))
    command("xdotool", "windowfocus", "--sync", manager)
    switch = subprocess.Popen(["xmessage", "-title", "Downloading", "Download"])
    try:
        other = wait(lambda: visible("Downloading"))
        command("xdotool", "windowfocus", "--sync", other)
        time.sleep(0.45)
        shutil.copyfile(source, download)
        command("xdotool", "windowfocus", "--sync", manager)
    finally:
        switch.terminate()
        switch.wait(timeout=8)


def prepare():
    assert HOME == Path("/tmp/winharbor-qa.offline/home") and os.getuid() != 0
    assert {line.partition(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()
            if ":" in line} <= {"lo"}
    source, = Path("/inputs").glob("*.zip")
    assert hashlib.sha256(source.read_bytes()).hexdigest() == CHECKSUMS[KIND]
    (HOME / ".config").mkdir(exist_ok=True)
    (HOME / ".config/user-dirs.dirs").write_text('XDG_DOWNLOAD_DIR="$HOME/ダウンロード"\n')
    if KDE:
        from dolphin_flow import configure
        configure()
    else:
        setup()
    baseline = ENTRY.parent / "test.baseline.desktop"
    baseline.write_text(baseline.read_text().replace("MimeType=", "MimeType=text/plain;text/markdown;"))
    defaults = HOME / ".config/mimeapps.list"
    defaults.write_text(defaults.read_text() + "text/plain=test.baseline.desktop;\ntext/markdown=test.baseline.desktop;\n")
    saved = defaults.read_bytes()
    options = [] if LIBRARY else ["--text-files"]
    command(APP, "install", "--open-with", "--quick-open", *options)
    if KDE:
        command("kbuildsycoca5", "--noincremental")
    assert "test.baseline.desktop" in default("text/plain")
    assert (ENTRY.name in command("gio", "mime", "text/plain")) == (not LIBRARY)
    download = HOME / "ダウンロード" / source.name
    download.parent.mkdir(exist_ok=True)
    if LIBRARY:
        download_while_open(source, download)
    else:
        shutil.copyfile(source, download)
    print("PASS verified", source.name, command("wine", "--version"), flush=True)
    return download, saved


def install():
    title = "サクラエディタ セットアップ"
    language = wait(lambda: visible("セットアップに使用する言語の選択"), 90)
    command("xdotool", "windowfocus", "--sync", language, "key", "Return")
    wizard = wait(lambda: visible(title))
    for _ in range(8):
        time.sleep(0.55)
        assert visible(title) == wizard
        command("xdotool", "windowfocus", "--sync", wizard, "key", "Return")
    wait(lambda: any(Path(item["path"]).name == "sakura.exe" for item in cli("app", "discover")))
    time.sleep(1)
    command("xdotool", "windowfocus", "--sync", wizard, "key", "Return")
    wait(lambda: not visible(title))
    wait(lambda: find(Atspi.get_desktop(0), "新しいアプリの候補", "label"))
    time.sleep(0.4)
    screenshot("installed-editor", 620, 680)
    assert not list(ENTRY.parent.glob("*.App*.desktop"))
    assert all("sakura_install" in Path(app["path"]).stem for app in cli("app", "list"))
    press(NAME)
    wait(lambda: visible("ファイルを開く"))
    enable(FILES)
    press("開く")


def editor_window(path):
    # xdotool interprets the pattern as a regular expression. Only match
    # the editor name here; compare the literal filename (including $) below.
    ids = command("xdotool", "search", "--onlyvisible", "--name", "サクラエディタ32bit", check=False)
    for xid in ids.splitlines():
        title = command("xdotool", "getwindowname", xid, check=False)
        if path.name in title and "サクラエディタ32bit" in title:
            return xid


def check_close_prompt(xid, path):
    """A redirected stderr used to swallow the question and leave the editor open."""
    saved = path.read_bytes()
    command("xdotool", "type", "--delay", "45", "unsaved")
    title = "サクラエディタ32bit"
    for key in ("Escape", "n"):
        command("xdotool", "windowfocus", "--sync", xid, "key", "--clearmodifiers", "alt+F4")
        dialog = wait(lambda: visible(title), 8)
        owner = command("xprop", "-id", dialog, "WM_TRANSIENT_FOR")
        assert owner.split()[-1] == hex(int(xid)), owner
        command("xdotool", "windowfocus", "--sync", dialog, "key", "--clearmodifiers", key)
        wait(lambda: not visible(title), 8)
        if key == "Escape":
            assert editor_window(path) == xid
    wait(lambda: not editor_window(path), 8)
    assert path.read_bytes() == saved


def edit(path, original, encoding, extra, stem, *, still_open=None):
    xid = wait(lambda: editor_window(path), 95)
    time.sleep(0.9)
    assert editor_window(path) == xid
    window_icon = command("xprop", "-id", xid, "-f", "_NET_WM_ICON", "32c", "_NET_WM_ICON")
    print("Window icon:", window_icon[:85], flush=True)
    assert "64, 64," in window_icon, window_icon[:120]
    command("xdotool", "windowfocus", "--sync", xid, "key", "ctrl+End")
    command("xdotool", "type", "--delay", "45", extra)
    command("xdotool", "key", "--clearmodifiers", "ctrl+s")
    wait(lambda: path.read_bytes() == (original + extra).encode(encoding), 10)
    time.sleep(0.4)
    screenshot(stem, 1020, 665)
    check_close_prompt(xid, path)
    if still_open:
        wait(lambda: not editor_window(path) and editor_window(still_open))
    else:
        wait(lambda: not cli("status"), 45)
    print("PASS edited the original", encoding, "document in Sakura Editor", flush=True)


def from_nautilus(doc, *, first=False):
    prefix = "first-" if first else ""
    env = {**os.environ, "LANGUAGE": "ja" if LIBRARY else "en"}
    process = subprocess.Popen(["nautilus", "--select", doc], env=env)
    try:
        window = wait(lambda: visible(doc.parent.name)).splitlines()[0]
        wait(lambda: find(Atspi.get_desktop(0), doc.name, "table cell"))
        time.sleep(0.6)
        command("xdotool", "windowfocus", window)
        click(281, 142, 3)
        screenshot(prefix + "menu", 580, 620)
        click(330, 196)
        chooser = wait(lambda: visible("ファイルを開く" if LIBRARY else "Open File"), 8).splitlines()[0]
        command("xdotool", "windowfocus", chooser)
        time.sleep(0.5)
        screenshot(prefix + "nautilus", 446 if LIBRARY else 460, 560 if LIBRARY else 570)
        # Nautilus 46 does not expose individual app names over AT-SPI.
        # The first recommendation is WinHarbor, then Sakura once registered.
        click(95, 234)
        option = "常にこのファイルの種類を使用する" if LIBRARY else "Always use for this file type"
        always = find(Atspi.get_desktop(0), option, "check box")
        assert always and not always.get_state_set().contains(Atspi.StateType.CHECKED)
        screenshot(prefix + "nautilus-selected", 446 if LIBRARY else 460, 560 if LIBRARY else 570)
        click(399, 30)
        if LIBRARY:
            wait(lambda: find(Atspi.get_desktop(0), "次回からこのアプリの確認を省略", "label"), 12)
        else:
            wait(lambda: visible("アプリを選ぶ" if first else "ファイルを開く"), 12)
    finally:
        command("nautilus", "-q", check=False)
        process.wait(timeout=12)


def from_dolphin(doc, *, first=False):
    # Do not manually rebuild the cache after registering an application.
    process = subprocess.Popen(["dolphin", "--select", doc])
    try:
        wait(lambda: doc.parent.name + " — Dolphin" in command("xwininfo", "-root", "-tree"))
        time.sleep(1.4)
        click(324, 119, 3)
        click(415, 158)
        time.sleep(0.6)
        screenshot("first-dolphin" if first else "dolphin", 936, 428)
        # KF5 may change the order when rebuilding its application database.
        # Match the original WinHarbor icon, then click the other entry. The
        # resulting dialog, executable, document, default and bytes are checked below.
        position = 161
        if not first:
            with Image.open(EVIDENCE / "first-dolphin.png") as before, Image.open(EVIDENCE / "dolphin.png") as after:
                original = before.crop((640, 152, 657, 170)).tobytes()
                position, = [y for y in (161, 189) if after.crop((640, y - 9, 657, y + 9)).tobytes() != original]
        click(678, position)
        wait(lambda: visible("アプリを選ぶ" if first else "ファイルを開く"), 12)
    finally:
        process.terminate()
        process.wait(timeout=10)


def from_library():
    manager = wait(lambda: visible("WinHarbor"))
    wait(lambda: find(Atspi.get_desktop(0), "ダウンロードから追加", "label"))
    assert not cli("app", "list") and not cli("status", "--all") and not cli("env", "list")
    time.sleep(0.6)
    screenshot("library", 1024, 680)
    press(NAME)
    wait(lambda: visible("ZIP からアプリを追加"))
    enable(FILES)
    screenshot("add-only", 525, 620)
    press("追加のみ")
    wait(lambda: not visible("ZIP からアプリを追加"))
    wait(lambda: any(ENTRY.parent.glob("*.App*.desktop")))
    preparation, = cli("status", "--all")
    assert preparation["kind"] == "init" and preparation["phase"] == "done" and not preparation["app"]
    assert ENTRY.name not in command("gio", "mime", "text/plain")
    time.sleep(0.7)
    command("xdotool", "mousemove", "1100", "720")
    screenshot("added", 1024, 680)
    command("xdotool", "windowfocus", manager, "key", "ctrl+q")
    wait(lambda: not visible("WinHarbor"))
    print("PASS returned to manager and added only the editor, no text handler for WinHarbor or editor launch",
          flush=True)


def from_document(initial, manager, choose, defaults):
    first = HOME / "Draft" / "下書き 100% 日本語.txt"
    first.parent.mkdir()
    first.write_bytes(initial.encode("utf-8-sig"))
    if KIND == "Installer":
        launch(first)
    else:
        choose(first, first=True)
        assert "test.baseline.desktop" in default("text/plain")
        # Nautilus may remember a manual selection in Added Associations.
        defaults = (HOME / ".config/mimeapps.list").read_bytes()
        print("PASS", manager, "text file -> WinHarbor before any Windows app was registered", flush=True)
    wait(lambda: visible("アプリを選ぶ"))
    wait(lambda: find(Atspi.get_desktop(0), NAME, "push button"), 12)
    assert not cli("app", "list") and not cli("status", "--all") and not cli("env", "list")
    time.sleep(0.45)
    screenshot("choose-editor", 510, 465)
    press(NAME)
    wait(lambda: visible("ZIP からアプリを追加"))
    if KIND == "Installer":
        press("セットアップを開く")
        install()
    else:
        enable(FILES)
        screenshot("add-editor", 525, 620)
        press("追加して開く")
    edit(first, initial, "utf-8-sig", "Linux", "utf8-bom")
    return defaults


def main():
    download, defaults = prepare()
    initial = "Linux で作成した文書です。カタカナと漢字　123 "
    manager = "Dolphin" if KDE else "Nautilus"
    choose = from_dolphin if KDE else from_nautilus
    if LIBRARY:
        from_library()
    else:
        defaults = from_document(initial, manager, choose, defaults)
    editor, = [app for app in cli("app", "list") if Path(app["path"]).name == "sakura.exe"]
    assert editor["name"] == NAME and not editor["trusted"]
    entry, = ENTRY.parent.glob("*.App*.desktop")
    assert editor["id"] in entry.name
    command("desktop-file-validate", entry)
    icon = Path(next(line[5:] for line in entry.read_text().splitlines() if line.startswith("Icon=")))
    assert icon.is_absolute()
    with Image.open(icon) as image:
        assert image.size == (32, 32) and hashlib.sha256(image.convert("RGBA").tobytes()).hexdigest() == (
            "0516f0fed4ad170734675331dd0a6c5e02d5333140b052add9600804a7ad82ba")
    assert entry.name in command("gio", "mime", "text/plain")
    assert entry.name in command("gio", "mime", "text/markdown")
    assert (HOME / ".config/mimeapps.list").read_bytes() == defaults
    assert "test.baseline.desktop" in default("text/plain")
    assert hashlib.sha256(download.read_bytes()).hexdigest() == CHECKSUMS[KIND]
    download.unlink()  # Only the test's private copy. An installed editor must be self-contained.
    print("PASS suggested and registered the editor, not the setup or a helper", flush=True)

    doc = HOME / "Notes" / "テスト原稿.txt"
    doc.parent.mkdir()
    doc.write_bytes(initial.encode("cp932"))
    choose(doc)
    enable("次回からこのアプリの確認を省略")
    press("開く")
    edit(doc, initial, "cp932", "Win32", "cp932")
    assert "test.baseline.desktop" in default("text/plain")
    assert any(app["id"] == editor["id"] and app["trusted"] for app in cli("app", "list"))
    print("PASS", manager, "Open With, explicit confirmation, existing text default retained", flush=True)
    third = HOME / "最終版 100% & $1.txt"
    third.write_text(initial)
    subprocess.run(["gio", "launch", entry, third], check=True, timeout=8)
    first_window = wait(lambda: editor_window(third))
    markdown = HOME / "資料 & 100%.md"
    heading = "# 作業中の資料 "
    markdown.write_text(heading)
    subprocess.run(["gio", "launch", entry, markdown], check=True, timeout=8)
    assert wait(lambda: editor_window(markdown)) != first_window
    edit(markdown, heading, "utf-8", "Markdown", "markdown", still_open=third)
    assert editor_window(third) == first_window and third.read_text() == initial
    assert "test.baseline.desktop" in default("text/markdown")
    print("PASS opened and saved Markdown while the first TXT window stayed open and unchanged", flush=True)
    edit(third, initial, "utf-8", "Linux", "utf8")
    assert not visible("ファイルを開く")
    assert len([job for job in cli("status", "--all") if job["app"] == editor["id"]]) == (3 if LIBRARY else 4)
    print("PASS direct reopening after approval, no original ZIP or extra settings", flush=True)

    if LIBRARY:
        before = (HOME / ".config/mimeapps.list").read_bytes()
        cli("app", "shortcut", editor["id"], "--remove")
        assert not entry.exists() and not icon.exists()
        assert entry.name not in command("gio", "mime", "text/plain")
        assert Path(editor["path"]).is_file() and editor["id"] == cli("app", "list")[0]["id"]
        assert (HOME / ".config/mimeapps.list").read_bytes() == before
        assert "test.baseline.desktop" in default("text/plain")
        print("PASS removed the menu entry without removing the program or changing the default", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        screenshot("failure", 1200, 850)
        raise
