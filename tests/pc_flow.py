"""KVM/vTPM boot smoke test. No Windows OS or installation media are involved."""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PIL import ImageGrab

ROOT = Path(os.environ["WINHARBOR_TEST_ROOT"])
assert ROOT in Path.home().parents and str(ROOT).startswith("/tmp/winharbor-qa.")
assert os.getuid() != 0
WH = Path("dist/winharbor").absolute()
sys.path.insert(0, str(WH))


def run(*args, failure=False):
    result = subprocess.run([WH, "--json", *args], timeout=50, text=True, capture_output=True, check=False)
    assert (result.returncode != 0) == failure, (args, result.stdout, result.stderr)
    return result.stderr if failure else json.loads(result.stdout)


def check_disc(pid, directory, expected_name, expected_data, **more):
    """Inspect the exact unlinked image opened by this test's QEMU process."""
    candidates = []
    for fd in Path(f"/proc/{pid}/fd").iterdir():
        try:
            dest = os.readlink(fd)
        except FileNotFoundError:
            continue
        if dest.startswith(str(directory.parent) + "/") and dest.endswith("/data.iso (deleted)"):
            candidates.append(fd)
    source, = candidates
    target = ROOT / ("cd-" + expected_name)
    subprocess.run(["xorriso", "-no_rc", "-osirrox", "on", "-indev", source,
                    "-extract", "/", target], capture_output=True, timeout=20, check=True)
    expected = {expected_name: expected_data, **more}
    assert {f.name: f.read_bytes() for f in target.iterdir()} == expected
    assert not list(directory.glob("cd-*")) and not list(directory.parent.glob("cd-*"))


def test_insert(directory, medium):
    from winharbor.pc import TRAY, _monitor

    def blocks():
        return _monitor(directory, "query-block")

    def drive(device):
        return next(item for item in blocks() if item.get("qdev") == device)

    def remove_disc():
        # The synthetic guest has no desktop that could remove an opened
        # tray's medium. Simulate the complete user action using QMP.
        _monitor(directory, "blockdev-open-tray", arguments={"id": TRAY})
        assert drive(TRAY)["tray_open"]
        _monitor(directory, "blockdev-remove-medium", arguments={"id": TRAY})
        assert "inserted" not in drive(TRAY)

    vm = run("pc", "start", "--memory", "4", "--iso", medium)
    try:
        # Let UEFI finish probing the emulated optical drives first.
        time.sleep(9)
        assert not vm["attached"] and not vm["online"]
        setup = next(item for item in blocks() if item["device"] == "cd1")["inserted"]["file"]
        assert "inserted" not in drive(TRAY)
        assert "接続" in run("games", "xbox", "--online", failure=True)
        assert "inserted" not in drive(TRAY)
        report = run("games", "xbox")
        assert report["attached"] and "Xbox" in report["phase"] and drive(TRAY)["inserted"]["ro"]
        data = Path("winharbor/assets/Xbox.cmd").read_text(encoding="ascii").replace("\n", "\r\n").encode("ascii")
        check_disc(vm["pid"], directory, "Xbox.cmd", data)
        print("PASS A running local VM received only the fixed Xbox launcher, read-only, with no network", flush=True)
        sample = Path.home() / "日本語 $,= (1) & setup.exe"
        shutil.copyfile("build/fixtures/probe.exe", sample)
        assert "取り出し" in run("pc", "send", sample, failure=True)
        remove_disc()
        assert run("pc", "send", sample)["attached"]
        check_disc(vm["pid"], directory, "Setup.exe", sample.read_bytes())
        assert drive(TRAY)["inserted"]["ro"] and not drive(TRAY)["tray_open"]
        assert next(item for item in blocks() if item["device"] == "cd1")["inserted"]["file"] == setup
        assert run("pc", "status")["running"]
        print("PASS In-use disc protected, explicit eject, hot-insert EXE, boot media and VM retained", flush=True)
        remove_disc()
        saved = run("games", "add", "Xbox PC sample",
                    "https://www.xbox.com/ja-JP/games/store/sample/9NKX70BBCDRN?tracked=test")
        assert saved["target"] == "https://apps.microsoft.com/detail/9NKX70BBCDRN"
        assert run("games", "run", saved["id"])["attached"]
        check_disc(vm["pid"], directory, "Store.url",
                   b"[InternetShortcut]\r\nURL=ms-windows-store://pdp/?ProductId=9NKX70BBCDRN\r\n")
        print("PASS Saved Xbox PC product reached the guest CD as a native Store shortcut only", flush=True)
        remove_disc()
        title = "日本語 & (demo) $test! %USERPROFILE%"
        saved = run("games", "add", title, "--installed")
        assert run("games", "run", saved["id"])["attached"]
        script = Path("winharbor/assets/Play.cmd").read_text(encoding="ascii").replace("\n", "\r\n").encode("ascii")
        check_disc(vm["pid"], directory, "Play.cmd", script, **{"Title.txt": title.encode()})
        assert drive(TRAY)["inserted"]["ro"]
        print("PASS Installed game handoff keeps the Unicode name separate from the fixed launcher", flush=True)
    finally:
        if run("pc", "status")["running"]:
            _monitor(directory, "quit")


def main():
    from winharbor.pc import _monitor
    if tpm := os.environ.get("TPM_DIR"):
        run("component", "install", "tpm", "--from-dir", tpm)
    initial = run("pc", "status")
    directory = Path(initial["path"])
    assert not initial["created"] and not initial["missing"] and ROOT in directory.parents, initial
    assert "ISO" in run("pc", "start", failure=True) and not directory.exists()
    assert "ISO" in run("games", "xbox", failure=True) and not directory.exists()
    medium = Path.home() / "検証, $test (1).iso"
    shutil.copyfile("build/uefi-test.iso", medium)
    assert "EXE" in run("pc", "start", "--iso", medium, "--file", medium, failure=True)
    assert not directory.exists()
    print("PASS Invalid transfer rejected before disk creation")
    report = run("pc", "start", "--memory", "4", "--iso", medium, "--file", "build/fixtures/probe.exe")
    assert not report["online"] and report["path"] == str(directory)
    try:
        assert run("pc", "status")["running"]
        assert "既に起動" in run("pc", "start", "--memory", "4", failure=True)
        assert _monitor(directory, "query-kvm")["enabled"]
        assert _monitor(directory, "query-tpm")[0]["model"] == "tpm-tis"
        assert _monitor(directory, "query-memory-size-summary")["base-memory"] == 4 * 1024**3
        disks = {block["device"]: block["inserted"]["ro"] for block in _monitor(directory, "query-block")
                 if "inserted" in block}
        assert disks == {"pflash0": True, "pflash1": False, "disk": False, "cd1": True, "cd2": True}
        assert not list(directory.glob("cd-*")) and not list(directory.parent.glob("cd-*"))
        print("PASS KVM, 4 GiB, TPM, private disk, two read-only CDs, duplicate start rejected", flush=True)
        time.sleep(9)
        ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=(0, 0, 1280, 850)).save("build/uefi-boot.png")
        assert run("pc", "status")["phase"] == "実行中"
        assert "送信" in run("pc", "powerdown")["phase"]
        # The signed test bootloader can also halt without a guest ACPI daemon.
        subprocess.run(["xdotool", "key", "Return"], timeout=5, check=True)
        deadline = time.monotonic() + 20
        while run("pc", "status")["running"] and time.monotonic() < deadline:
            time.sleep(0.2)
        assert not run("pc", "status")["running"] and directory.exists()
        assert (directory / "tpm/tpm2-00.permall").is_file()
        print("PASS ACPI request sent, bootloader shut down and data retained")
    finally:
        if run("pc", "status")["running"]:
            _monitor(directory, "quit")  # Only the private, synthetic test guest above.
    test_insert(directory, medium)


if __name__ == "__main__":
    main()
