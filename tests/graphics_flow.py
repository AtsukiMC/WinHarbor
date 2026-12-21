"""Exercise both Windows ABIs with real graphics work, without replacing Wine DLLs."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(os.environ["WINHARBOR_TEST_ROOT"])
assert ROOT in Path.home().parents and str(ROOT).startswith("/tmp/winharbor-qa.")
assert os.getuid() != 0
WH = Path("dist/winharbor").absolute()
sys.path.insert(0, str(WH))


def run(*args, timeout=180):
    result = subprocess.run([WH, "--json", *args], capture_output=True, text=True, timeout=timeout, check=False)
    if result.returncode:
        logs = subprocess.run([WH, "logs"], text=True, capture_output=True, timeout=10, check=False)
        raise RuntimeError(f"{args}: {result.stderr} {result.stdout}\n{logs.stdout[-1600:]}")
    return json.loads(result.stdout)


def snapshot(prefix):
    from winharbor.graphics import DLLS
    files = {}
    for path in map(Path, DLLS):
        arch = "system32" if path.parent.name == "x64" else "syswow64"
        dest = prefix / "drive_c/windows" / arch / path.name
        files[str(dest)] = (dest.stat().st_ino, hashlib.sha256(dest.read_bytes()).hexdigest())
    assert len(files) == 14
    return files


def save_roundtrip(env_id, prefix):
    for game in (False, True):
        folder = ROOT / ("ゲーム専用" if game else "通常起動")
        folder.mkdir()
        exe = folder / "Save Test.exe"
        shutil.copyfile("build/graphics/x86_64-d3d8.exe", exe)
        slot = folder / "slot.sav"
        slot.write_bytes(b"0")
        for expected in (b"1", b"2"):
            event = run("open", "--game" if game else "--no-game", exe, "--", "save", timeout=75)
            assert event["environment"] == env_id and event["code"] == 0, event
            copies = list((prefix / "drive_c/WinHarbor Games").glob("*/slot.sav"))
            if game and copies:
                assert len(copies) == 1 and not copies[0].is_symlink()
                assert copies[0].read_bytes() == expected and slot.read_bytes() == b"0"
            else:
                assert not copies and slot.read_bytes() == expected
                assert not game or os.getenv("TEST_LOCAL_DLLS") != "1"
        print(f"PASS MoveFileExW save and relaunch · game={game} local={bool(copies)}", flush=True)


def render(env_id, exe, bits, version, evidence, *, game):
    event = run("open", "--game" if game else "--no-game", exe, timeout=75)
    assert event["environment"] == env_id and event["code"] == 0
    deadline = time.monotonic() + 5
    while True:
        output = run("logs", event["id"])
        if f"PASS D3D{version}" in output or time.monotonic() > deadline:
            break
        time.sleep(0.05)
    assert f"PASS D3D{version} Present" in output and evidence in output, output[-500:]
    assert f"D3D{version} {bits}-bit loaded from" in output
    if version == 10:
        assert "D3D10Core loaded from" in output
    if os.getenv("TEST_LOCAL_DLLS") == "1":
        library = "D3D10Core" if version == 10 else f"D3D{version} {bits}-bit"
        local = library + " loaded from C:\\WinHarbor Games\\" in output
        assert local == game, [line for line in output.splitlines() if "loaded from" in line]
        assert ("ゲーム専用のフォルダーから DirectX" in output) == game
    return output


def main():
    directory = os.environ.get("DIRECTX_DIR")
    if not directory:
        raise SystemExit("DIRECTX_DIR must contain the two pinned DXVK and VKD3D-Proton archives.")
    if root := os.environ.get("WINE_ROOT"):
        wine = Path(root).resolve() / "bin"
        run("runtime", "add", "Test", wine / "wine", "--server", wine / "wineserver")
    run("component", "install", "directx", "--from-dir", directory)
    selected = None
    if vulkan := os.environ.get("VULKAN_DIR"):
        run("component", "install", "vulkan", "--from-dir", vulkan)
        cards = run("games", "gpu")["devices"]
        assert cards
        selected = next((g for g in cards if g["type"] == "DISCRETE_GPU"), cards[0])["name"]
        assert run("games", "gpu", "--use", selected)["selected"] == selected
        print("PASS Real Vulkan device selected by name", flush=True)
    run("env", "prepare", "--runtime", "Test" if root else "system")
    env = run("env", "default")
    assert int(env["version"].split(".")[0]) >= 11, env["version"]
    prefix = Path(run("env", "path", env["id"]))
    before = snapshot(prefix)
    # Keep the default Windows desktop alive while games use temporary DLLs.
    job = run("env", "tool", "notepad", "--detach")
    try:
        save_roundtrip(env["id"], prefix)
        for target, bits in (("x86_64", 64), ("i686", 32)):
            for version, evidence in ((8, "readback 0033cc"), (9, "readback ff226622"), (10, "readback ff0000ff"),
                                      (11, "readback ff00ff00"), (12, "GPU fence 1234")):
                exe = Path("build/graphics") / f"{target}-d3d{version}.exe"
                output = render(env["id"], exe, bits, version, evidence, game=True)
                assert "DXVK: 3.2.1" in output, output[-500:]
                if selected:
                    assert selected in output, output[-500:]
                if version == 12:
                    assert "vkd3d-proton - build:" in output
                print(f"PASS {bits}-bit D3D{version} Present · {evidence}", flush=True)
                if version in (9, 11):
                    ordinary = render(env["id"], exe, bits, version, evidence, game=False)
                    assert "DXVK:" not in ordinary and "vkd3d-proton - build:" not in ordinary
                    print(f"PASS {bits}-bit D3D{version} ordinary Wine after game · {evidence}", flush=True)
        assert any(row["id"] == job["id"] and row["phase"] == "running" for row in run("status"))
        assert before == snapshot(prefix)
        print("PASS All 14 DLLs unchanged and ordinary application still running in the shared prefix")
        if os.getenv("TEST_LOCAL_DLLS") == "1":
            print("PASS DirectX loaded from the game directory only on game launches, both architectures")
    finally:
        run("env", "stop", env["id"], "--yes")
    deadline = time.monotonic() + 20
    while run("status") and time.monotonic() < deadline:
        time.sleep(0.2)
    assert not run("status") and before == snapshot(prefix)
    if selected:
        assert not run("games", "gpu", "--auto")["selected"]
    print("PASS Finished session and released all temporary mounts")


if __name__ == "__main__":
    main()
