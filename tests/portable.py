"""Exercise the extracted distribution, GIO expansion and user-only uninstall."""

import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import time
from pathlib import Path

ROOT = Path(os.environ["WINHARBOR_TEST_ROOT"])
assert ROOT in Path.home().parents and str(ROOT).startswith("/tmp/winharbor-qa.")
assert os.getuid() != 0
HOME = ROOT / "試験 10% %f & $money '引用' (x)"
PROGRAM = HOME / ".local/bin/winharbor"
DATA = HOME / ".local/share"
CONFIG = HOME / ".config"
MANIFEST = json.loads(Path("dist/manifest.json").read_bytes())
TOP = "WinHarbor-" + MANIFEST["version"]
PACKAGE = Path("dist", f'{TOP}-{MANIFEST["target"]}.tar.gz').absolute()
ENTRY = DATA / "applications" / (MANIFEST["desktopId"] + ".desktop")


def execute(*args, cwd=None):
    return subprocess.check_output(args, cwd=cwd, text=True, timeout=45).strip()


def cli(*args):
    return json.loads(execute(PROGRAM, "--json", *args))


def open_with(path, count):
    subprocess.run(["gio", "launch", ENTRY, path], timeout=15, check=True)
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        events = cli("status", "--all")
        if len(events) == count and events[0]["ended"] is not None:
            event = events[0]
            assert event["phase"] == "done" and event["path"] == str(path), execute(PROGRAM, "logs", event["id"])
            return event
        time.sleep(0.4)
    raise AssertionError("GIO did not start the expected app or the app failed to finish")


def main():
    HOME.mkdir()
    os.environ.update(HOME=str(HOME), XDG_DATA_HOME=str(DATA), XDG_STATE_HOME=str(HOME / ".local/state"),
                      XDG_CACHE_HOME=str(HOME / ".cache"), XDG_CONFIG_HOME=str(CONFIG))
    CONFIG.mkdir()
    defaults = CONFIG / "mimeapps.list"
    baseline = b"[Default Applications]\napplication/x-msi=test.reader.desktop;\n"
    defaults.write_bytes(baseline)

    execute("sha256sum", "-c", "SHA256SUMS", cwd="dist")
    destination = HOME / "展開 先"
    destination.mkdir()
    expected = {"LICENSE", "README.md", "CONTRIBUTING.md", "SECURITY.md", "docs/GUIDE.md",
                "docs/QUICKSTART.en.md", "docs/TESTING.md", "docs/ARCHITECTURE.md", "docs/COMPATIBILITY.md",
                "docs/images/welcome.png",
                "dist/winharbor", "dist/manifest.json", "dist/SHA256SUMS"}
    with tarfile.open(PACKAGE, "r:gz") as tar:
        assert sorted(tar.getnames()) == sorted(f"{TOP}/{path}" for path in expected)
        assert all(item.isfile() for item in tar)
    execute("tar", "-xzf", PACKAGE, cwd=destination)
    dist = destination / TOP / "dist"
    execute("sha256sum", "-c", "SHA256SUMS", cwd=dist)
    assert json.loads((dist / "manifest.json").read_bytes()) == MANIFEST
    for item in MANIFEST["files"]:
        content = (dist.parent / item["path"]).read_bytes()
        assert hashlib.sha256(content).hexdigest() == item["sha256"]
    print("PASS tar extraction, checksum lists, documentation and manifest", flush=True)

    execute(dist / "winharbor", "install")
    execute("desktop-file-validate", ENTRY)
    assert "MimeType=" not in ENTRY.read_text()
    assert execute(PROGRAM, "--version") == "WinHarbor " + MANIFEST["version"]
    assert cli("env", "list") == []
    assert not cli("install", "--open-with", "--quick-open")["error"]
    execute("desktop-file-validate", ENTRY)
    assert "application/x-msi;" in ENTRY.read_text() and defaults.read_bytes() == baseline
    assert PROGRAM.read_bytes() == Path("dist/winharbor").read_bytes()
    print("PASS extracted install, version, menu, opt-in handlers and preferences", flush=True)

    path = HOME / "日本語 & 試験 10% %U $(touch BAD).exe"
    shutil.copyfile("build/fixtures/probe.exe", path)
    assert not cli("app", "list") and not cli("env", "list")
    first = open_with(path, 1)
    app, = cli("app", "list")
    assert first["app"] == app["id"] and not app["trusted"]
    assert first["fingerprint"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert cli("env", "default")["id"] == app["environment"] == first["environment"]
    print("PASS First GIO Open With launch registered an unknown EXE and prepared one environment", flush=True)
    cli("app", "edit", app["id"], "--trust")
    event = open_with(path, 2)
    assert first["app"] == event["app"]
    marker = Path(cli("env", "path", app["environment"])) / "drive_c/direct.txt"
    assert marker.read_text("utf-16le") == "x64"
    assert not (HOME / "BAD").exists()
    print("PASS actual GIO launch in a Unicode HOME with shell and desktop field characters", flush=True)

    cli("app", "shortcut", app["id"])
    shortcut = ENTRY.with_name(f'{MANIFEST["desktopId"]}.App{app["id"]}.desktop')
    execute("desktop-file-validate", shortcut)
    subprocess.run(["gio", "launch", shortcut], timeout=15, check=True)
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        events = cli("status", "--all")
        if len(events) == 3 and events[0]["ended"] is not None:
            break
        time.sleep(0.25)
    else:
        raise AssertionError("registered app shortcut did not finish")
    launched = events[0]
    assert launched["id"] != event["id"] and launched["app"] == app["id"]
    assert launched["phase"] == "done" and launched["environment"] == event["environment"]
    assert defaults.read_bytes() == baseline and not (HOME / "BAD").exists()
    print("PASS GIO shortcut starts the same registered app in the same environment", flush=True)

    msi = HOME / "追加の アプリ %f ＆ %u.msi"
    shutil.copyfile("build/fixtures/probe.msi", msi)
    installed = open_with(msi, 4)
    assert installed["kind"] == "msi" and installed["environment"] == first["environment"]
    assert installed["fingerprint"] == hashlib.sha256(msi.read_bytes()).hexdigest()
    helper = marker.parent / "Program Files (x86)/WinHarbor Probe/helper.exe"
    assert helper.read_bytes() == Path("build/fixtures/helper.exe").read_bytes()
    print("PASS GIO Open With launched an unregistered MSI and installed its real payload", flush=True)

    cli("uninstall")
    assert not PROGRAM.exists() and not ENTRY.exists()
    assert not shortcut.exists()
    assert not (DATA / "icons/hicolor/scalable/apps" / (MANIFEST["desktopId"] + ".svg")).exists()
    assert defaults.read_bytes() == baseline
    assert marker.is_file() and path.is_file()
    assert (DATA / "winharbor/catalog.sqlite3").is_file()
    assert (HOME / ".local/state/winharbor/logs" / (event["id"] + ".log")).is_file()
    print("PASS uninstall retains prefix, preferences, original EXE, catalog and log", flush=True)


if __name__ == "__main__":
    main()
