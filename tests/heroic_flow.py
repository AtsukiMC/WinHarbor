"""Offline handoff to an unmodified Heroic release and the Windows build of OpenTTD."""

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from games_flow import ROOT, cli, key, press, shot, unpack, wait_for

HEROIC_SHA256 = "46aa36778f16d98a86823fc42fcb7ef47efab346ff19380165201aa373ebf70a"


PROTON = os.environ.get("WINHARBOR_TEST_PROTON") == "1"
TOOLSET = Path("/tmp/toolset")
PROTON_PACKAGES = {
    "GE-Proton11-19-x86_64.tar.gz": "84f8a906b3bf0597489050ddc709f205ba13668debeb412e26c921675b877f9f",
    "umu-launcher-1.4.4-zipapp.tar": "eb590691841f7fad3fc3ad8fd5db4ccb87849fe7948e62b28ece7a4ee48cc851",
    "SteamLinuxRuntime_4.tar.xz": "137c4bbb3527de425518e404b9b188c88f07886fecc29504134f29e7f28ee0ef",
}


def prepare_proton():
    # Exercise the case where the desktop specifies only LC_ALL. UMU needs
    # LANG as well to preserve Japanese paths through the Steam runtime.
    assert os.environ["LC_ALL"] == "ja_JP.UTF-8" and not os.environ.get("LANG")
    TOOLSET.mkdir()
    for name, digest in PROTON_PACKAGES.items():
        archive = Path("/inputs") / name
        with archive.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"Unexpected Proton test input: {name}")
        subprocess.run(["tar", "--no-same-owner", "-xf", archive, "-C", TOOLSET], check=True, timeout=120)

    runtime = Path.home() / ".local/share/umu/steamrt4"
    runtime.parent.mkdir(parents=True)
    (TOOLSET / "SteamLinuxRuntime_4").rename(runtime)
    platform, = runtime.glob("steamrt4_platform_*")
    subprocess.run([runtime / "pressure-vessel/bin/pv-verify", "--quiet", "--minimized-runtime",
                    platform / "files"], check=True, timeout=45)
    (runtime / "umu").symlink_to("_v2-entry-point")
    print("PASS GE-Proton and UMU digests, Steam Linux Runtime integrity", flush=True)
    runner = TOOLSET / "GE-Proton11-19-x86_64/proton"
    return {
        "wineVersion": {"bin": str(runner), "name": runner.parent.name, "type": "proton"},
        "disableUMU": False,
        "enviromentOptions": [{"key": "UMU_RUNTIME_UPDATE", "value": "0"}, {"key": "UMU_LOG", "value": "1"}],
    }


def prepare_client(executable):
    package = Path("/inputs/Heroic.deb")
    with package.open("rb") as source:
        assert hashlib.file_digest(source, "sha256").hexdigest() == HEROIC_SHA256
    subprocess.run(["dpkg-deb", "-x", package, "/tmp/client"], check=True, timeout=65)
    config = Path.home() / ".config/heroic"
    library = config / "sideload_apps"
    library.mkdir(parents=True)
    settings = config / "GamesConfig"
    settings.mkdir()
    ident = "whopenttd"
    game = {
        "app_name": ident, "runner": "sideload", "title": "OpenTTD", "is_installed": True,
        "canRunOffline": True, "folder_name": str(executable.parent),
        "install": {"platform": "Windows", "executable": str(executable), "is_dlc": False},
    }
    (library / "library.json").write_text(json.dumps({"games": [game]}))
    prefix = ROOT / "heroic-prefix"
    options = {
        "wineVersion": {"bin": "/opt/test-wine/bin/wine", "name": "Wine", "type": "wine",
                        "wineserver": "/opt/test-wine/bin/wineserver"},
        "winePrefix": str(prefix), "autoInstallDxvk": False, "autoInstallVkd3d": False,
        "autoInstallDxvkNvapi": False, "ignoreGameUpdates": True, "offlineMode": True,
        "launcherArgs": "-g -G 12345 -r 1024x640 -s null -m null -v win32",
    }
    if PROTON:
        options.update(prepare_proton())
    (settings / f"{ident}.json").write_text(json.dumps({ident: options}))
    if PROTON:
        return prefix / "pfx/drive_c/users/steamuser"
    # Keep Wine's online Mono prompt out of the isolated test. The actual
    # launch, prefix and saved game must still come from Heroic's settings.
    env = {**os.environ, "WINEPREFIX": str(prefix), "WINEDLLOVERRIDES": "winemenubuilder.exe=;mscoree,mshtml=",
           "WINEDEBUG": "-all"}
    subprocess.run(["wine", "wineboot", "-i"], env=env, check=True, timeout=45)
    subprocess.run(["wineserver", "-w"], env=env, check=True, timeout=45)
    return prefix / "drive_c/users" / os.environ["USER"]


def window():
    result = subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "OpenTTD"],
                            capture_output=True, text=True, timeout=5, check=False)
    return result.stdout.splitlines()


def main():
    assert Path.home() == ROOT / "home" and os.getuid() != 0
    assert {line.partition(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()
            if ":" in line} <= {"lo"}
    games = ROOT / "ゲーム 1"
    unpack("openttd-15.3-windows-win64.zip", games)
    folder = games / "openttd-15.3-windows-win64"
    unpack("opengfx-8.0-all.zip", folder / "baseset")
    exe = folder / "openttd.exe"
    profile = prepare_client(exe)
    print("PASS Heroic 2.22.4 and Windows OpenTTD inputs verified, offline profile prepared", flush=True)
    entry, = cli("games", "list")["heroic"]
    assert entry["id"] == "heroic:native:sideload:whopenttd" and entry["executable"] == str(exe)
    cli("games", "file", str(exe))
    xid = wait_for(window, timeout=60)[-1]
    time.sleep(7)
    key("windowraise", xid, "windowfocus", "--sync", xid)
    shot("heroic-openttd")
    assert not cli("status"), "Heroic should own the game process"
    print("PASS Real Heroic launched the Windows game via its sideload handler", flush=True)
    if PROTON:
        log = Path.home() / ".local/state/Heroic/logs/games/whopenttd_sideload/launch.log"
        content = log.read_text(errors="replace")
        assert "LANG=ja_JP.UTF-8" in content and "umu-launcher version 1.4.4" in content
        assert "Running 'GE-Proton11-19-x86_64' using runtime 'steamrt4'" in content
        assert f"Proton: {exe}" in content
        print("PASS UMU and GE-Proton launched the Japanese path with only LC_ALL supplied", flush=True)
    save = profile / "Documents/OpenTTD/save/whprobe.sav"
    assert not save.exists()
    press("grave")
    time.sleep(1)
    key("type", "--delay", "65", "save whprobe")
    press("Return")
    wait_for(lambda: save.exists() and save.stat().st_size > 4096, timeout=22)
    with save.open("rb") as stream:
        assert stream.read(4) == b"OTTX"
    shot("heroic-saved")
    print("PASS The in-game console saved the generated map in Heroic's own Wine prefix", flush=True)


if __name__ == "__main__":
    main()
