"""Isolated Open With tests for GNOME and KDE."""

import json
import os
import subprocess
import time
import zipfile
from pathlib import Path

import gi
from PIL import ImageGrab


def accessibility():
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi
    return Atspi


Atspi = accessibility()
ROOT = Path(os.environ["WINHARBOR_TEST_ROOT"])
HOME = Path.home()
assert ROOT in HOME.parents and str(ROOT).startswith("/tmp/winharbor-qa.")
assert os.environ["DISPLAY"].startswith(":") and os.getuid() != 0
EVIDENCE = Path("build/desktop")
EVIDENCE.mkdir(parents=True, exist_ok=True)
APP = HOME / ".local/bin/winharbor"
DATA = Path(os.environ["XDG_DATA_HOME"])
ENTRY = DATA / "applications/io.github.winharbor.WinHarbor.desktop"
EXE = "application/vnd.microsoft.portable-executable"
MSI = "application/x-msi"


def command(*parts, check=True):
    return subprocess.run(parts, check=check, capture_output=True, text=True, timeout=90).stdout.strip()


def cli(*args):
    return json.loads(command(APP, "--json", *args))


def launch(*files):
    # GIO passes its own file descriptors to the desktop application.
    # Don't wait for a pending confirmation dialog to close our capture pipes.
    subprocess.run(["gio", "launch", ENTRY, *files], check=True, timeout=15)


def wait(test, timeout=25):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = test()
        if result:
            return result
        time.sleep(0.15)
    screenshot("failure", 1100, 790)
    raise AssertionError(f"Timed out: {command('xwininfo', '-root', '-tree')}")


def click(x, y, button=1):
    command("xdotool", "mousemove", str(x), str(y), "click", str(button))
    time.sleep(0.36)


def screenshot(name, width, height):
    ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=(0, 0, width, height)).save(EVIDENCE / (name + ".png"))


def find(node, name, role):
    # A GTK child may disappear between AT-SPI's count and index queries.
    if node is None:
        return None
    if node.get_name() == name and node.get_role_name() == role:
        return node
    for index in range(node.get_child_count()):
        result = find(node.get_child_at_index(index), name, role)
        if result:
            return result
    return None


def visible(title):
    return command("xdotool", "search", "--onlyvisible", "--name", "^" + title + "$", check=False)


def default(mime):
    return command("gio", "mime", mime).splitlines()[0]


def setup(*, kde=False):
    # Use a small set of test handlers and the file manager, with a known
    # default, so a mistaken test selection cannot open unrelated programs.
    system = HOME / "system"
    system.mkdir()
    for part in ("icons", "mime", "glib-2.0", "dbus-1", "themes", "fonts", "locale", "nautilus",
                 "kf5", "kservices5", "kservicetypes5", "dolphin", "knotifications5"):
        source = Path("/usr/share") / part
        if source.exists():
            (system / part).symlink_to(source)
    os.environ["XDG_DATA_DIRS"] = str(system)
    if kde and os.getenv("KDE_STAGE"):
        os.environ["XDG_DATA_DIRS"] += ":" + str(Path(os.environ["KDE_STAGE"]) / "usr/share")
    ENTRY.parent.mkdir(parents=True)
    if not kde:
        # Preserve Nautilus itself in the list. The test selects by typing the app name.
        (ENTRY.parent / "org.gnome.Nautilus.desktop").symlink_to(
            "/usr/share/applications/org.gnome.Nautilus.desktop")
        # Ubuntu 24.04 nautilus-sendto.patch queries the mailto handler without a null check.
        (ENTRY.parent / "test.mail.desktop").write_text(
            "[Desktop Entry]\nName=Test Mail\nExec=/usr/bin/false %u\nType=Application\n"
            "NoDisplay=true\nMimeType=x-scheme-handler/mailto;\n")
    (ENTRY.parent / "test.baseline.desktop").write_text(
        "[Desktop Entry]\nName=Baseline Reader\nExec=/usr/bin/false %f\nType=Application\n"
        f"MimeType={EXE};{MSI};application/x-msdownload;application/zip;\n")
    command("update-desktop-database", ENTRY.parent)
    # This is a fixture, not a write to any actual user's preferences.
    config = HOME / ".config/mimeapps.list"
    config.write_text("[Default Applications]\n" + "".join(
        f"{mime}=test.baseline.desktop;\n" for mime in (EXE, MSI, "application/x-msdownload", "application/zip")))
    snapshot = config.read_bytes()
    command("dist/winharbor", "install", *(["--open-with", "--no-quick-open"] if kde else []))
    command("desktop-file-validate", ENTRY)
    assert config.read_bytes() == snapshot
    assert all("test.baseline.desktop" in default(mime) for mime in (EXE, MSI))
    assert ("MimeType=" in ENTRY.read_text()) == kde
    print("PASS user install, desktop-file-validate and existing defaults", flush=True)


def direct_launch(path):
    """No simulated click is permitted after choosing WinHarbor."""
    wait(lambda: any(j["path"] == str(path) for j in cli("status", "--all")))
    assert not visible("Windows ファイルを開く")
    wait(lambda: not cli("status"), timeout=200)
    result, = (j for j in cli("status", "--all") if j["path"] == str(path))
    assert result["phase"] == "done" and len(result["fingerprint"]) == 64, result
    app, = (a for a in cli("app", "list") if a["path"] == str(path))
    assert not app["trusted"], "A one-time open must not make the menu shortcut trusted"
    assert app["environment"] == result["environment"]
    assert "test.baseline.desktop" in default(EXE)
    return result["environment"]

def zip_preview(path, stem):
    wait(lambda: visible("ZIP からアプリを追加"))
    wait(lambda: find(Atspi.get_desktop(0), path.name, "label"))
    wait(lambda: find(Atspi.get_desktop(0), "追加して開く", "push button"))
    time.sleep(0.4)
    screenshot(stem + "-zip", 525, 620)
    assert not any(Path(a["path"]).name == "MyTool.exe" for a in cli("app", "list"))
    click(461, 28)
    wait(lambda: any(Path(j["path"]).name == "MyTool.exe" for j in cli("status", "--all")), timeout=50)
    wait(lambda: not cli("status"), timeout=90)
    job, = (j for j in cli("status", "--all") if Path(j["path"]).name == "MyTool.exe")
    assert job["phase"] == "done" and job["code"] == 0
    return job["environment"]


def open_zip(choose, env, *, kde=False):
    system = "Dolphin" if kde else "Nautilus"
    assert "application/zip;" not in ENTRY.read_text()
    command(APP, "install", "--open-with", "--quick-open", "--zip")
    if kde:
        command("kbuildsycoca5", "--noincremental")
    command("desktop-file-validate", ENTRY)
    assert "application/zip;" in ENTRY.read_text() and ENTRY.name in command("gio", "mime", "application/zip")
    package = HOME / "FilesZIP/日本語 & 100%.zip"
    package.parent.mkdir()
    with zipfile.ZipFile(package, "w") as data:
        data.write("build/fixtures/probe.exe", "MyTool.exe")
        data.writestr("設定.txt", "テスト")
    marker = Path(cli("env", "path", env)) / "drive_c/direct.txt"
    before = marker.stat().st_mtime_ns
    assert choose(package, "追加して開く", "zip") == env
    assert marker.stat().st_mtime_ns != before
    assert marker.read_text(encoding="utf-16le") == "x64"
    record, = (a for a in cli("app", "list") if Path(a["path"]).name == "MyTool.exe")
    assert Path(record["path"]).with_name("設定.txt").read_text() == "テスト"
    assert "test.baseline.desktop" in default("application/zip")
    print(f"PASS {system} ZIP Open With previews first, runs only after approval, preserves defaults", flush=True)
    command(APP, "install", "--no-zip")
    assert "application/zip;" not in ENTRY.read_text()
