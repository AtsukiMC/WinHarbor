"""Optional real-world, offline 7-Zip test. Invoke only via tools/offline.sh sevenzip."""

import json
import os
import subprocess
import time
from pathlib import Path

from PIL import ImageGrab

assert Path.home() == Path("/tmp/winharbor-qa.offline/home") and os.getuid() != 0
assert {line.partition(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()
        if ":" in line} <= {"lo"}
subprocess.run(["xwininfo", "-root"], check=True, stdout=subprocess.DEVNULL)
PROGRAM = "/project/dist/winharbor"
DATA = "WinHarbor 文字コードとデータ整合性のテスト\n".encode() * 4096


def cli(*args):
    result = subprocess.run([PROGRAM, "--json", *args], check=False, capture_output=True, text=True, timeout=185)
    if result.returncode:
        print(result.stdout, result.stderr, flush=True)
        subprocess.run([PROGRAM, "logs"], check=False, timeout=5)
        raise AssertionError(args)
    return json.loads(result.stdout)


def test(arch, setup, windows, program_files, silent):
    env = cli("env", "create", arch, "--windows", windows)
    prefix = Path(cli("env", "path", arch))
    installed = cli("open", f"/inputs/{setup}", "-e", arch, "--wait-env", "--", silent)
    assert installed["phase"] == "done"
    drive = prefix / "drive_c"
    folder = drive / program_files / "7-Zip"
    apps = cli("app", "discover", env["id"])
    assert str(folder / "7zFM.exe") in {app["path"] for app in apps}
    print(f"PASS {arch} {windows}: installed {setup} and discovered 7zFM.exe", flush=True)

    menu = cli("app", "discover", "--menu")
    assert [(row["path"], row["environment"]) for row in menu if row["environment"] == env["id"]] == [
        (str(folder / "7zFM.exe"), env["id"])
    ], menu
    print(f"PASS {arch}: only the installed file manager appears in the automatic list", flush=True)
    tool = cli("app", "add", folder / "7z.exe")
    assert tool["environment"] == env["id"] and tool["arch"] == arch
    filename = "日本語 & test.txt"
    (drive / filename).write_bytes(DATA)
    archive = r"C:\試験 archive.7z"
    for args in (["a", "-t7z", archive, "C:\\" + filename], ["t", archive],
                 ["x", archive, r"-oC:\unpacked", "-y"]):
        result = cli("run", tool["id"], "--wait-env", "--", *args)
        assert result["code"] == 0 and result["phase"] == "done"
    assert (drive / "unpacked" / filename).read_bytes() == DATA
    print(f"PASS {arch} archive, test, extract, exact byte comparison", flush=True)
    gui = cli("open", folder / "7zFM.exe", "--detach", "--", archive)
    deadline = time.monotonic() + 28
    while True:
        tree = subprocess.check_output(["xwininfo", "-root", "-tree"], text=True)
        if "archive.7z" in tree:
            break
        if time.monotonic() > deadline:
            raise AssertionError(tree)
        time.sleep(0.2)
    time.sleep(0.65)
    ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(f"/evidence/7-zip-{arch}.png")
    assert any(item["id"] == gui["id"] and item["phase"] == "running" for item in cli("status"))
    print(f"PASS {arch} 7-Zip File Manager displayed the generated archive", flush=True)
    cli("env", "stop", env["id"], "--yes")
    while cli("status"):
        if time.monotonic() > deadline + 20:
            raise AssertionError("7-Zip did not stop")
        time.sleep(0.2)


test("x64", "7z2606-x64.msi", "win11", "Program Files", "/qn")
test("x86", "7z2606.exe", "win10", "Program Files (x86)", "/S")
