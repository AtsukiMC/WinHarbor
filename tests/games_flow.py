"""Play two public Windows builds offline. Inputs are never downloaded by this test."""

import hashlib
import json
import os
import subprocess
import time
import zipfile
from pathlib import Path

from PIL import ImageChops, ImageGrab

ROOT = Path("/tmp/winharbor-qa.offline")
OUTPUT = Path("/evidence")
WH = "/project/dist/winharbor"
FILES = {
    "SuperTux-v0.7.0.1-win32-portable.zip": "8d62fb7635b44fb10d86cadb0357a992aa8131ce793b4ec817c1698fe6dd94ed",
    "opengfx-8.0-all.zip": "43a0c1dabf39cb865394f3a6cc36d4da5c10ecfaaf55652043104806810903be",
    "openttd-15.3-windows-win64.zip": "61c0a6a43d81008c7ff4330fb56351bbf66a980cdad041f1d0e08b51f2eeb34c",
}


def checked(filename):
    path = Path("/inputs") / filename
    with path.open("rb") as stream:
        assert hashlib.file_digest(stream, "sha256").hexdigest() == FILES[filename], filename
    return path


def unpack(filename, folder):
    with zipfile.ZipFile(checked(filename)) as archive:
        archive.extractall(folder)


def portable(filename):
    source = checked(filename)
    info = cli("portable", "info", source)
    exe, = info["executables"]
    initial = None
    if filename.startswith("openttd-"):
        initial = cli("portable", "add", source)
        assert not initial["game"]
    app = cli("portable", "add", source, "--game")
    if initial:
        assert app["id"] == initial["id"] and app["environment"] == initial["environment"]
        print("PASS Explicitly adding a previously registered app as a game kept one copy", flush=True)
    assert app["game"] and app["path"].endswith("/" + exe["path"])
    assert not cli("status")
    return Path(app["path"])


def cli(*args, timeout=200):
    result = subprocess.run([WH, "--json", *args], capture_output=True, text=True, timeout=timeout, check=False)
    if result.returncode:
        raise RuntimeError(f"{args}: {result.stderr[-500:]} {result.stdout[-500:]}")
    return json.loads(result.stdout)


def screen():
    return ImageGrab.grab(xdisplay=os.environ["DISPLAY"])


def shot(name):
    im = screen()
    im.save(OUTPUT / (name + ".png"))
    return im


def wait_for(predicate, timeout=40):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := predicate():
            return result
        time.sleep(0.4)
    shot("timeout")
    raise AssertionError("Game did not reach expected state")


def launch(env, name, path, arch, args):
    found = cli("games", "scan", str(path.parent))
    assert any(item["path"] == str(path) and item["arch"] == arch for item in found["candidates"]), found
    if os.getenv("TEST_PORTABLE_GAMES"):
        app = cli("app", "edit", str(path), "--name", name, "--args", json.dumps(args))
    else:
        app = cli("app", "add", str(path), "--name", name, "--game", "--args", json.dumps(args))
    assert app["environment"] == env["id"] and app["game"] and app["arch"] == arch
    assert any(item["id"] == app["id"] for item in cli("games", "list")["local"])
    if arch == "x86":
        job = cli("games", "run", app["id"], timeout=90)
    else:
        job = cli("run", app["id"], "--detach", timeout=90)
    assert job["environment"] == env["id"]
    if os.getenv("TEST_PORTABLE_GAMES"):
        drive = Path(cli("env", "path", env["id"])) / "drive_c/WinHarbor Apps"
        assert path.is_relative_to(drive) and str(path).isascii() and job["path"] == str(path)
        wait_for(lambda: "ゲーム用 DirectX · DXVK" in cli("logs", job["id"]))
        assert "短いパス名" not in cli("logs", job["id"])
    else:
        wait_for(lambda: "短いパス名を使用" in cli("logs", job["id"]))
    local = "ゲーム専用のフォルダーから DirectX" in cli("logs", job["id"])
    assert local == bool(os.getenv("TEST_LOCAL_DLLS")), "Unexpected DirectX launch method"
    return job["id"]


def key(*args):
    subprocess.run(["xdotool", *args], check=True, timeout=5)


def press(name):
    key("keydown", name)
    time.sleep(0.24)
    key("keyup", name)


def playing():
    # The level has a yellow coin in its HUD and a bright blue ice floor.
    image = screen()
    red, green, blue = image.getpixel((1113, 164))
    if red > 215 and green > 165 and blue < 125 and image.getpixel((610, 721))[2] > 215:
        return image


def platformer(env, exe, user):
    job = launch(env, "SuperTux", exe, "x86", ["--window", "--geometry", "1024x640", "--renderer", "sdl",
                                            "--disable-sound", "--disable-music", "--show-fps"])
    wait_for(lambda: "Presenter: Actual swapchain" in cli("logs", job))
    output = cli("logs", job)
    assert "DXVK: 3.2.1" in output and "D3D9DeviceEx::ResetSwapChain" in output
    # A fresh profile always asks about online features. Select the right
    # button (No) and keep the pointer inside the window for X11 focus.
    time.sleep(5)
    shot("supertux-first-run")
    key("mousemove", "825", "526")
    time.sleep(0.5)
    key("click", "1")
    time.sleep(2)
    key("mousemove", "240", "230")
    for action, name in (("Return", "intro"), ("Escape", "world"), ("Down", "level"), ("Return", "title")):
        press(action)
        time.sleep(3.2)
        shot("supertux-" + name)
    # The level title card waits for a jump/confirm input.
    press("space")
    save = user / "AppData/Roaming/SuperTux/supertux2/profile1/world1.stsg"
    wait_for(lambda: save.is_file() and "(supertux-savegame" in save.read_text())
    start = wait_for(playing, timeout=22)
    start.save(OUTPUT / "supertux.png")
    source = "portable ZIP" if os.getenv("TEST_PORTABLE_GAMES") else "Japanese path"
    print(f"PASS 32-bit SuperTux: {source}, D3D9 via DXVK, first level and save", flush=True)
    for _ in range(2):
        key("keydown", "Right")
        time.sleep(1)
        key("keydown", "space")
        time.sleep(0.45)
        key("keyup", "space", "Right")
        time.sleep(0.85)
        moved = wait_for(playing, timeout=4)
        # The floor is static unless the level scrolls horizontally.
        floor = ImageChops.difference(start, moved).crop((198, 545, 1118, 710)).convert("L")
        if sum(floor.histogram()[25:]) > 15_000:
            moved.save(OUTPUT / "supertux-move.png")
            print("PASS Keyboard movement and scrolling terrain while the HUD remains visible", flush=True)
            return job
    raise AssertionError("SuperTux did not scroll after movement")


def simulation(env, exe, user):
    job = launch(env, "OpenTTD", exe, "x64",
                 ["-g", "-G", "12345", "-r", "1024x640", "-s", "null", "-m", "null", "-v", "win32"])
    time.sleep(7)
    key("mousemove", "610", "435")
    shot("openttd")
    save = user / "Documents/OpenTTD/save/whprobe.sav"
    assert not save.exists()
    press("grave")
    time.sleep(1)
    key("type", "--delay", "65", "save whprobe")
    press("Return")
    wait_for(lambda: save.exists() and save.stat().st_size > 4096, timeout=20)
    with save.open("rb") as stream:
        assert stream.read(4) == b"OTTX"
    shot("openttd-saved")
    print("PASS 64-bit OpenTTD: generated map and saved it via in-game console", flush=True)
    return job


def main():
    assert Path.home() == ROOT / "home" and os.getuid() != 0
    assert {line.partition(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()
            if ":" in line} <= {"lo"}
    cli("component", "install", "directx", "--from-dir", "/inputs")
    cli("env", "prepare")
    if os.getenv("TEST_PORTABLE_GAMES"):
        transport = portable("openttd-15.3-windows-win64.zip").parent
        tux = portable("SuperTux-v0.7.0.1-win32-portable.zip")
        print("PASS Added both games via the portable ZIP workflow", flush=True)
    else:
        games = ROOT / "ゲーム 1"
        unpack("openttd-15.3-windows-win64.zip", games)
        transport = games / "openttd-15.3-windows-win64"
        unpack("SuperTux-v0.7.0.1-win32-portable.zip", games)
        tux = games / "SuperTux-portable/bin/supertux2.exe"
    unpack("opengfx-8.0-all.zip", transport / "baseset")
    print("PASS Verified Windows games and OpenGFX archives, no network", flush=True)
    env = cli("env", "default")
    assert int(env["version"].split(".")[0]) >= 11 and env["phase"] == "ready"
    prefix = Path(cli("env", "path", env["id"]))
    user = prefix / "drive_c/users" / os.environ["USER"]
    try:
        first = platformer(env, tux, user)
        second = simulation(env, transport / "openttd.exe", user)
        running = {j["id"] for j in cli("status") if j["phase"] == "running" and j["environment"] == env["id"]}
        assert {first, second} == running
        print("PASS Two Windows games running in one environment", flush=True)
    finally:
        if cli("status"):
            cli("env", "stop", env["id"], "--yes")
        wait_for(lambda: not cli("status"))


if __name__ == "__main__":
    main()
