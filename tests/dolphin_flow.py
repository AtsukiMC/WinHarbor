"""Dolphin 23.08 / KF5 Open With test on the virtual display in isolated.sh."""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desktop_support import (
    APP,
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
    open_zip,
    screenshot,
    setup,
    visible,
    wait,
    zip_preview,
)


def configure():
    os.environ.update(XDG_CURRENT_DESKTOP="KDE", KDE_FULL_SESSION="true",
                      QT_QPA_PLATFORM="xcb", QT_STYLE_OVERRIDE="Fusion")
    if staged := os.getenv("KDE_STAGE"):
        # Optional unpacked Ubuntu packages for development without a KDE installation.
        stage = Path(staged).resolve(strict=True)
        libs = stage / "usr/lib/x86_64-linux-gnu"
        os.environ.update(
            XDG_CONFIG_DIRS=f"{stage}/etc/xdg:/etc/xdg",
            PATH=f"{stage}/usr/bin:{libs}/libexec/kf5:" + os.environ["PATH"],
            LD_LIBRARY_PATH=str(libs), QT_PLUGIN_PATH=str(libs / "qt5/plugins"))
    setup(kde=True)
    command("kbuildsycoca5", "--noincremental")
    print(command("dolphin", "--version"), flush=True)


def choose(path, label, stem, *, quick=False):
    process = subprocess.Popen(["dolphin", "--select", path])
    try:
        wait(lambda: path.parent.name + " — Dolphin" in command("xwininfo", "-root", "-tree"))
        time.sleep(1.4)
        click(324, 119, 3)
        click(415, 158)
        time.sleep(0.6)
        screenshot("dolphin-" + stem + "-menu", 874, 428)
        click(678, 158)
        if stem == "zip":
            return zip_preview(path, "dolphin")
        if quick:
            return direct_launch(path)
        wait(lambda: visible("Windows アプリを開く"))
        wait(lambda: find(Atspi.get_desktop(0), str(path), "label"))
        wait(lambda: find(Atspi.get_desktop(0), label, "push button"))
        time.sleep(0.3)
        screenshot("dolphin-" + stem + "-confirm", 510, 510)
        click(464, 28)
        wait(lambda: any(j["path"] == str(path) for j in cli("status", "--all")))
        wait(lambda: not cli("status"), timeout=200)
        result = next(j for j in cli("status", "--all") if j["path"] == str(path))
        assert result["phase"] == "done", command(APP, "logs", result["id"])
        return result["environment"]
    finally:
        process.terminate()
        process.wait(timeout=10)


def main():
    configure()
    config = HOME / ".config/mimeapps.list"
    snapshot = config.read_bytes()
    exe, msi = HOME / "KDEexe/試験 1 % (2).exe", HOME / "KDEmsi/日本語 製品.msi"
    for source, path in [("probe.exe", exe), ("probe.msi", msi)]:
        path.parent.mkdir()
        shutil.copyfile(Path("build/fixtures") / source, path)
    env = choose(exe, "起動", "exe")
    drive = Path(cli("env", "path", env)) / "drive_c"
    assert (drive / "direct.txt").read_text(encoding="utf-16le") == "x64"
    print("PASS Dolphin EXE right-click -> Open With -> WinHarbor -> Wine", flush=True)
    command(APP, "install", "--open-with", "--quick-open")
    command("kbuildsycoca5", "--noincremental")
    direct = HOME / "KDEdirect/初回 100% & 新規.exe"
    direct.parent.mkdir()
    shutil.copyfile(Path("build/fixtures/probe.exe"), direct)
    before = (drive / "direct.txt").stat().st_mtime_ns
    assert choose(direct, None, "direct", quick=True) == env
    assert (drive / "direct.txt").stat().st_mtime_ns != before
    print("PASS Dolphin Open With starts a new EXE immediately without confirmation", flush=True)
    command(APP, "install", "--no-quick-open")
    command("kbuildsycoca5", "--noincremental")
    cli("app", "add", msi, "-e", env, "--args", '["/qn"]')
    assert choose(msi, "インストール", "msi") == env
    installed = drive / "Program Files (x86)/WinHarbor Probe/helper.exe"
    assert installed.read_bytes() == Path("build/fixtures/helper.exe").read_bytes()
    print("PASS Dolphin MSI right-click -> same environment -> installed bytes", flush=True)
    open_zip(choose, env, kde=True)
    assert config.read_bytes() == snapshot
    assert all("test.baseline.desktop" in default(mime) for mime in (EXE, MSI))
    print("PASS Dolphin original defaults retained", flush=True)


if __name__ == "__main__":
    main()
