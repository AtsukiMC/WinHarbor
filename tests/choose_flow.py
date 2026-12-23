"""Open a Linux file with an unknown Win32 app, then use its named shortcut."""

import hashlib
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from gi.repository import GLib
from PIL import Image, ImageGrab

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

MODE = os.environ["WINHARBOR_CHOOSER"]
KDE = MODE == "choose-kde"
MANAGER = MODE in ("choose-manager", "choose-manager-image")
PICTURE = MODE in ("choose-image", "choose-manager-image")
INSTALLER = MODE in ("choose-msi", "choose-setup")
ONCE = MODE == "choose-once"
MIME = "image/png" if PICTURE else "text/plain"
TITLE = "Document Probe" if INSTALLER else "JPEGView" if PICTURE else "Notepad4"
CHOOSER = ENTRY.with_name("io.github.winharbor.WinHarbor.Choose.desktop")
CONFIG = HOME / ".config/mimeapps.list"
HASHES = {
    "Notepad4_ja_Win32_v26.12r6496.zip": "a6e19339e39ab17351d7d00d8acec1f73b0153c443725df33cbc3046b5197a4c",
    "Notepad4_ja_x64_v26.12r6496.zip": "261ce3b287b70cbe2cf82541f644ecca02ddd671aab5e9cd9af2595152a692eb",
    "JPEGView_1.3.46.zip": "ba71d5983b6c9e2dc55abbec0da53be54e67cf3251d6e9d2d8be82fe7d85bbe5",
}


def element(label, role="label"):
    # A previous dialog may disappear while AT-SPI enumerates the desktop.
    # Re-read that tree only. Never repeat a button press or accept an absent item.
    for attempt in range(3):
        try:
            return find(Atspi.get_desktop(0), label, role)
        except GLib.Error as exc:
            if exc.domain != "atspi_error" or exc.message != "The application no longer exists" or attempt == 2:
                raise
            time.sleep(0.1)


def press(label):
    button = wait(lambda: element(label, "push button"), 12)
    assert button.do_action(0), label


def enable(label):
    target = wait(lambda: element(label), 10)
    time.sleep(0.4)
    rect = target.get_extents(Atspi.CoordType.WINDOW)
    click(rect.x + 5, rect.y + rect.height // 2)


def prepare():
    assert HOME == Path("/tmp/winharbor-qa.offline/home") and os.getuid() != 0
    assert {line.partition(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()
            if ":" in line} <= {"lo"}
    package, = Path("/inputs").iterdir()
    if INSTALLER:
        assert package.name == "menu.msi"  # Built from tests/fixtures/menu.wxs
    else:
        assert hashlib.sha256(package.read_bytes()).hexdigest() == HASHES[package.name]
    downloads = HOME / "ダウンロード"
    (HOME / ".config").mkdir(exist_ok=True)
    (HOME / ".config/user-dirs.dirs").write_text('XDG_DOWNLOAD_DIR="$HOME/ダウンロード"\n')
    if KDE:
        from dolphin_flow import configure
        configure()
    else:
        setup()
    baseline = ENTRY.parent / "test.baseline.desktop"
    types = ["text/plain", "text/markdown", "image/png", "image/jpeg", "application/pdf"]
    if MODE == "choose-dual":
        types.append("application/x-zerosize")
    baseline.write_text(baseline.read_text().replace("MimeType=", "MimeType=" + ";".join(types) + ";"))
    explicit = [key for key in types if not ONCE or key != MIME]
    CONFIG.write_text(CONFIG.read_text() + "".join(f"{key}={baseline.name};\n" for key in explicit))
    command("update-desktop-database", ENTRY.parent)
    original = CONFIG.read_bytes()
    assert all(baseline.name in default(key) for key in types)
    command(APP, "install", "--open-with", "--quick-open", "--choose-files")
    command("desktop-file-validate", CHOOSER)
    if KDE:
        command("kbuildsycoca5", "--noincremental")
    assert original == CONFIG.read_bytes() and all(baseline.name in default(key) for key in types)
    advertised = command("gio", "mime", MIME)
    assert ENTRY.name not in advertised
    if ONCE:
        assert CHOOSER.name not in advertised and "text/plain=" not in CONFIG.read_text()
        print("PASS implicit text handler unchanged; the chooser is available in All Applications", flush=True)
    else:
        assert CHOOSER.name in advertised
    assert CHOOSER.name not in command("gio", "mime", "application/x-msi")
    assert not cli("status", "--all") and not cli("app", "list") and not cli("env", "list")
    assert not list(ENTRY.parent.glob("*.App*.desktop"))
    print("PASS no Windows apps registered; chooser present, all test defaults unchanged", flush=True)
    source = downloads / "手動 & 100%" / "Windows"
    source.mkdir(parents=True)
    if MODE == "choose-setup":
        chosen = source / "ファイルを開くプログラム Setup.exe"
        shutil.copyfile("/opt/setup.exe", chosen)
    elif MODE in ("choose-zip", "choose-msi"):
        chosen = source / package.name
        shutil.copyfile(package, chosen)
    else:
        with zipfile.ZipFile(package) as archive:
            archive.extractall(source)
        chosen = source / ("JPEGView64/JPEGView.exe" if PICTURE else "Notepad4.exe")
    assert chosen.is_file()
    print("PASS verified", package.name, command("wine", "--version"), flush=True)
    return chosen


def nautilus(doc, first):
    process = subprocess.Popen(["nautilus", "--select", doc])
    try:
        window = wait(lambda: visible(doc.parent.name)).splitlines()[0]
        wait(lambda: element(doc.name, "table cell"))
        time.sleep(0.65)
        command("xdotool", "windowfocus", window)
        click(281, 142, 3)
        screenshot("menu", 585, 600)
        click(330, 196)
        chooser = wait(lambda: visible("ファイルを開く"), 8).splitlines()[0]
        command("xdotool", "windowfocus", chooser)
        time.sleep(0.6)
        # Without an explicit default the same item is under Other Applications.
        if ONCE:
            click(175, 274)
        else:
            click(100, 234)
        always = element("常にこのファイルの種類を使用する", "check box")
        assert always and not always.get_state_set().contains(Atspi.StateType.CHECKED)
        screenshot("nautilus-chooser" if first else "nautilus-app", 446, 560)
        click(396, 30)
        wait(lambda: visible("アプリを選ぶ" if first else "ファイルを開く"), 12)
    finally:
        command("nautilus", "-q", check=False)
        process.wait(timeout=12)


def dolphin(doc, first):
    process = subprocess.Popen(["dolphin", "--select", doc])
    try:
        wait(lambda: doc.parent.name + " — Dolphin" in command("xwininfo", "-root", "-tree"))
        time.sleep(1.4)
        click(324, 119, 3)
        click(415, 158)
        time.sleep(0.65)
        screenshot("dolphin-chooser" if first else "dolphin-app", 1030, 435)
        y = 161
        if not first:
            with Image.open(EVIDENCE / "dolphin-chooser.png") as before, Image.open(EVIDENCE / "dolphin-app.png") as after:
                icon = before.crop((640, 152, 657, 170)).tobytes()
                y, = [pos for pos in (161, 189) if after.crop((640, pos-9, 657, pos+9)).tobytes() != icon]
        click(680, y)
        wait(lambda: visible("アプリを選ぶ" if first else "ファイルを開く"), 12)
    finally:
        process.terminate()
        process.wait(timeout=10)


def menu_without_files(program):
    # Selecting the helper in the app grid must open a document picker. In
    # particular an EXE supplied as the *document* must never run, even while
    # WinHarbor's regular desktop entry is configured to start EXEs directly.
    def launch(*paths):
        subprocess.run(["gio", "launch", CHOOSER, *paths], check=True, timeout=10)

    launch()
    dialog = "Windows アプリで開くファイルを選択"
    win = wait(lambda: visible(dialog), 12).splitlines()[0]
    command("xdotool", "windowfocus", "--sync", win)
    time.sleep(0.5)
    command("xdotool", "key", "Escape")
    wait(lambda: not visible(dialog))
    launch(program)
    wait(lambda: element("ファイルを開けませんでした"))
    press("閉じる")
    wait(lambda: not visible("WinHarbor"))
    assert not cli("status", "--all") and not cli("app", "list") and not cli("env", "list")
    print("PASS no-argument file chooser and refusal to execute documents", flush=True)


def explicit_default(entry, doc):
    """A user may opt in to double-click inside this disposable desktop."""
    assert HOME == Path("/tmp/winharbor-qa.offline/home")
    assert CONFIG.is_relative_to(HOME) and not CONFIG.is_symlink()
    assert "test.baseline.desktop" in default(MIME)
    try:
        command("gio", "mime", MIME, entry.name)
        assert entry.name in default(MIME)
        subprocess.run(["gio", "open", doc], check=True, timeout=15)
        save(doc, "DoubleClick")
        assert entry.name in default(MIME)
    finally:
        command("gio", "mime", MIME, "test.baseline.desktop")
    assert "test.baseline.desktop" in default(MIME)
    print("PASS optional GIO default in a disposable desktop opens the original file without another chooser",
          flush=True)


def missing_program(program, entry, doc):
    program.rename(program.with_name("Relocated.exe"))
    history = cli("status", "--all")
    subprocess.run(["gio", "launch", entry, doc], check=True, timeout=10)
    wait(lambda: element("ファイルを開けませんでした"))
    press("別のアプリを選ぶ…")
    wait(lambda: element(doc.name))
    wait(lambda: element("この PC から選ぶ…", "push button"))
    time.sleep(0.5)
    assert not element(TITLE)
    press("キャンセル")
    wait(lambda: not visible("アプリを選ぶ"))
    assert history == cli("status", "--all")
    assert "test.baseline.desktop" in default(MIME)
    print("PASS missing executable offers to choose again for the original file without transferring trust", flush=True)


def browse(path):
    press("この PC から選ぶ…")
    win = wait(lambda: visible("Windows アプリを選ぶ"), 12).splitlines()[0]
    # The clipboard owner must exit or continue serving X11 selections while
    # Dolphin starts again. Use an independent GTK process for the paste.
    command(sys.executable, "-I", __file__, "--paste", win, path)


def paste(win, path):
    # Serve a Japanese path on the private X server's clipboard. No access to
    # the user's clipboard, portal, Wine prefix or file manager instance.
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk, GLib, Gtk
    Gtk.init()
    command("xdotool", "windowfocus", "--sync", win)
    time.sleep(0.6)
    command("xdotool", "key", "ctrl+l")
    time.sleep(0.3)
    Gdk.Display.get_default().get_clipboard().set(str(path))
    command("xdotool", "key", "ctrl+v")
    end = time.monotonic() + 1
    while time.monotonic() < end:
        GLib.MainContext.default().iteration(False)
        time.sleep(0.01)
    screenshot("browse", 1110, 765)
    command("xdotool", "key", "Return")
    end = time.monotonic() + 0.45
    while time.monotonic() < end:
        GLib.MainContext.default().iteration(False)
        time.sleep(0.01)


def from_manager(doc):
    launch()
    wait(lambda: visible("WinHarbor"))
    wait(lambda: element("アプリを選ぶ", "push button"))
    screenshot("welcome", 1024, 680)
    press("文書や画像を開く")
    picker = wait(lambda: visible("Windows アプリで開くファイルを選択")).splitlines()[0]
    command(sys.executable, "-I", __file__, "--paste", picker, doc)
    wait(lambda: visible("アプリを選ぶ"))
    print("PASS the startup page let the user pick the original file with no apps or prefixes", flush=True)


def close_manager():
    wait(lambda: element("アプリを追加", "push button"))
    wait(lambda: element(TITLE))
    window = visible("WinHarbor").splitlines()[0]
    command("xdotool", "windowfocus", "--sync", window)
    time.sleep(0.5)
    screenshot("after", 1024, 680)
    command("xdotool", "key", "ctrl+q")
    wait(lambda: not visible("WinHarbor"))
    print("PASS the same app appeared in the manager and the manager closed before the second file", flush=True)


def open_first(doc, chosen):
    if MANAGER:
        from_manager(doc)
    else:
        (dolphin if KDE else nautilus)(doc, True)
    assert "test.baseline.desktop" in default(MIME)
    previous = CONFIG.read_bytes()
    wait(lambda: element("この PC から選ぶ…", "push button"))
    time.sleep(0.5)
    assert not element(TITLE, "push button")
    assert not cli("status", "--all") and not cli("app", "list")
    screenshot("chooser", 520, 300)
    source = "WinHarbor" if MANAGER else "file manager"
    print(f"PASS {source} supplied document, unlisted app still absent; browsing for the EXE", flush=True)
    browse(chosen)
    if MODE == "choose-zip":
        wait(lambda: visible("ZIP からアプリを追加"))
        wait(lambda: element("Notepad4.exe"))
        row = element("Notepad4.exe").get_extents(Atspi.CoordType.WINDOW)
        click(row.x, row.y + row.height // 2)
        wait(lambda: element(chosen.name))
    else:
        wait(lambda: visible("Windows アプリを開く"), 9)
        wait(lambda: element(str(chosen)), 10)
    wait(lambda: element(doc.name), 10)
    assert not cli("app", "list") and not cli("env", "list")
    if INSTALLER:
        press("インストール")
        wait(lambda: element("新しいアプリの候補"), 90)
        assert not list(ENTRY.parent.glob("*.App*.desktop"))
        screenshot("installed", 620, 612)
        wait(lambda: element(TITLE))
        assert not capture_file().exists()
        click(548, 204)  # The only freshly installed application.
        wait(lambda: visible("ファイルを開く"))
    if ONCE:
        assert element("「別のアプリケーションで開く」に追加")
    else:
        enable("「別のアプリケーションで開く」に追加")
    screenshot("confirm", 525, 635)
    press("開く" if INSTALLER or ONCE else "追加して開く")
    return previous


def windows_app(doc):
    for xid in command("xdotool", "search", "--onlyvisible", "--name", TITLE, check=False).splitlines():
        name = command("xdotool", "getwindowname", xid, check=False)
        if doc.name in name and TITLE in name:
            return xid


def capture_file():
    env, = cli("env", "list")
    return Path(cli("env", "path", env["id"])) / "drive_c/arguments.bin"


def save(doc, extra, *, keep_open=False):
    if INSTALLER:
        capture = capture_file()
        wait(lambda: capture.exists() and not cli("status"), 60)
        assert capture.read_bytes().decode("utf-16le").split("\0") == ["", cli("folders", "path", doc), ""]
        assert all(job["code"] == 0 and not job["error"] for job in cli("status", "--all"))
        print("PASS only the application chosen after setup received", doc.name, flush=True)
        return
    xid = wait(lambda: windows_app(doc), 70)
    time.sleep(0.8)
    command("xdotool", "windowfocus", "--sync", xid)
    original = doc.read_bytes()
    if not PICTURE:
        command("xdotool", "key", "ctrl+End")
        command("xdotool", "type", "--delay", "45", extra)
        command("xdotool", "key", "--clearmodifiers", "ctrl+s")
        wait(lambda: doc.read_bytes() == original + extra.encode(), 12)
    time.sleep(0.4)
    geometry = dict(line.split("=", 1) for line in command("xdotool", "getwindowgeometry", "--shell", xid).splitlines())
    x, y, width, height = (int(geometry[key]) for key in ("X", "Y", "WIDTH", "HEIGHT"))
    frame = ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=(x, y, x + width, y + height))
    frame.save(EVIDENCE / ("application-" + extra + ".png"))
    if PICTURE:
        assert frame.convert("RGB").tobytes().count(bytes((25, 121, 223))) > 1000
        assert original == doc.read_bytes()
    if keep_open:
        return xid
    command("xdotool", "key", "--clearmodifiers", "alt+F4")
    wait(lambda: not cli("status"), 40)
    assert all(job["code"] == 0 and not job["error"] for job in cli("status", "--all"))
    print("PASS verified original file in", TITLE, doc.name, flush=True)


def two_apps(first, second, baseline):
    """Add another program for the same type without closing the first one."""
    editor = save(first, "First", keep_open=True)
    first_saved = first.read_bytes()
    editor_entry, = ENTRY.parent.glob("*.App*.desktop")
    assert cli("status") and editor_entry.name in command("gio", "mime", MIME)
    print("PASS first Windows editor remains running after an actual save", flush=True)

    folder = HOME / "別の場所 %F %u & 日本語"
    folder.mkdir()
    program = folder / "任意の Windows アプリ & 100% %F.EXE"
    shutil.copyfile("/opt/arguments.exe", program)
    original = second.read_bytes()
    subprocess.run(["gio", "launch", CHOOSER, second], timeout=10, check=True)
    wait(lambda: element("この PC から選ぶ…", "push button"))
    wait(lambda: element(TITLE))
    browse(program)
    wait(lambda: visible("Windows アプリを開く"), 12)
    wait(lambda: element(str(program)) and element(second.name))
    enable("「別のアプリケーションで開く」に追加")
    press("追加して開く")

    capture = capture_file()

    def received(document):
        expected = ["", cli("folders", "path", document), ""]
        wait(lambda: capture.exists() and capture.read_bytes().decode("utf-16le").split("\0") == expected, 40)
        assert windows_app(first) == editor and first.read_bytes() == first_saved

    received(second)
    wait(lambda: not visible("Windows アプリを開く"))
    assert second.read_bytes() == original
    records = cli("app", "list")
    assert len(records) == 2 and not any(record["trusted"] for record in records)
    item, = [record for record in records if record["path"] == str(program)]
    entry, = [file for file in ENTRY.parent.glob("*.App*.desktop") if file != editor_entry]
    command("desktop-file-validate", entry)
    assert "Name=" + item["name"] + "\n" in entry.read_text()
    assert "MimeType=text/plain;application/x-zerosize;\n" in entry.read_text()
    assert all(file.name in command("gio", "mime", "application/x-zerosize") for file in (entry, editor_entry))
    assert "test.baseline.desktop" in default("application/x-zerosize")
    assert all(file.name in command("gio", "mime", MIME) for file in (entry, editor_entry))
    assert "test.baseline.desktop" in default(MIME) and CONFIG.read_bytes() == baseline
    assert len(cli("env", "list")) == 1
    print("PASS two independent text candidates in a shared environment without changing the default", flush=True)

    third = folder / "--次のファイル %f & $データ.txt"
    third.write_text("三枚目", encoding="utf-8")
    subprocess.run(["gio", "launch", entry, third], timeout=10, check=True)
    wait(lambda: element("次回からこのアプリの確認を省略"))
    press("開く")
    received(third)
    assert third.read_text(encoding="utf-8") == "三枚目"
    print("PASS second named entry received a different file with no path selection", flush=True)

    # X input focus alone may leave Wine's active window on the previous program.
    wait(lambda: not visible("ファイルを開く") and not visible("Windows アプリを開く"))
    time.sleep(0.7)
    command("xdotool", "windowfocus", "--sync", editor)
    command("xdotool", "mousemove", "--window", editor, "175", "125", "click", "1")
    assert command("xdotool", "getwindowfocus") == editor
    save(first, "Again")
    assert first.read_bytes() == first_saved + b"Again" and CONFIG.read_bytes() == baseline
    assert len(cli("status", "--all")) == 3
    print("PASS first editor saved another edit after both launches and all three jobs exited", flush=True)


def main():
    chosen = prepare()
    if MODE == "choose":
        menu_without_files(chosen)
    files = []
    for folder, name in [("First", "最初の 文書 & 100%"), ("Next", "次の 原稿 %u %F")]:
        doc = HOME / folder / (name + (".png" if PICTURE else ".txt"))
        doc.parent.mkdir()
        if PICTURE:
            Image.new("RGB", (512, 384), (25, 121, 223)).save(doc)
        else:
            doc.write_text("Linux で作ったファイルです。" + name + " ", encoding="utf-8-sig")
        files.append(doc)
    before = open_first(files[0], chosen)
    if MODE == "choose-dual":
        two_apps(files[0], files[1], before)
        return
    save(files[0], "First")
    if MANAGER:
        close_manager()
    assert before == CONFIG.read_bytes()
    if ONCE:
        assert not list(ENTRY.parent.glob("*.App*.desktop"))
        record, = cli("app", "list")
        assert not record["trusted"] and Path(record["path"]) == chosen
        assert "test.baseline.desktop" in default(MIME)
        print("PASS one-time save through All Applications without changing file associations", flush=True)
        return
    entry, = ENTRY.parent.glob("*.App*.desktop")
    command("desktop-file-validate", entry)
    record, = [item for item in cli("app", "list") if Path(item["path"]).name == TITLE + ".exe"]
    if INSTALLER:
        assert Path(record["path"]) != chosen and Path(record["path"]).name == "Document Probe.exe"
        if MODE == "choose-setup":
            print("PASS setup EXE accepted zero document arguments and is distinct from the chosen program", flush=True)
    elif chosen.suffix == ".exe":
        assert Path(record["path"]) == chosen
    assert record["arch"] == ("x86" if MODE == "choose-x86" else "x64")
    assert not record["trusted"]
    label = "Notepad4 Text Editor" if MODE == "choose-zip" else TITLE
    assert "Name=" + label + "\n" in entry.read_text() and "MimeType=" + MIME + ";\n" in entry.read_text()
    assert entry.name in command("gio", "mime", MIME)
    assert "test.baseline.desktop" in default(MIME)
    print("PASS registered only", MIME, "without adding a trust grant or changing the default", flush=True)
    if chosen.suffix == ".zip":
        chosen.unlink()  # Only our disposable copy.
    (dolphin if KDE else nautilus)(files[1], False)
    wait(lambda: element("次回からこのアプリの確認を省略"))
    enable("次回からこのアプリの確認を省略")
    press("開く")
    save(files[1], "Next")
    record, = [item for item in cli("app", "list") if item["id"] == record["id"]]
    assert record["trusted"] and len(cli("env", "list")) == 1
    assert "test.baseline.desktop" in default(MIME)
    print("PASS second file opens through the app's own entry with no path selection", flush=True)
    if MODE in ("choose", "choose-image"):
        explicit_default(entry, files[1])
    if MODE == "choose":
        missing_program(chosen, entry, files[0])


if __name__ == "__main__":
    if sys.argv[1:2] == ["--paste"]:
        paste(*sys.argv[2:])
    else:
        main()
