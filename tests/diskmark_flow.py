"""Check disk-backed C: and memory-backed P: through the actual Windows UI."""

import hashlib
import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import ImageGrab

sys.path.insert(0, "/project/dist/winharbor")
from winharbor import diskmark

ROOT = Path("/evidence")
assert Path.home() == Path("/tmp/winharbor-qa.offline/home") and os.getuid() != 0


def command(*args):
    return subprocess.check_output(["xdotool", *args], text=True, timeout=75).strip()


def sample(proc, data):
    with os.fdopen(os.pidfd_open(int(proc.name)), "rb", buffering=0) as pid:
        try:
            for fd in (proc / "fd").iterdir():
                target = fd.readlink()
                if target.suffix != ".tmp" or not target.is_relative_to(data):
                    continue
                flags = (proc / "fdinfo" / fd.name).read_text().split("flags:")[1].split()[0]
                counts = dict(line.split(": ") for line in (proc / "io").read_text().splitlines())
                return bool(int(flags, 8) & os.O_DIRECT), int(counts["read_bytes"]), int(counts["write_bytes"])
        except PermissionError:
            poll = select.poll()
            poll.register(pid, select.POLLIN)
            if not any(events & select.POLLIN for _, events in poll.poll(50)):
                raise


def measure(window, data, name, y, *, writes, memory):
    geometry = command("getwindowgeometry", "--shell", window)
    assert "WIDTH=480\n" in geometry and "HEIGHT=319\n" in geometry, geometry
    # Two DiskSpd processes per direction. Only RND4K Q1T1 may write.
    expected = 4 if writes else 2
    command("mousemove", "--window", window, "43", str(y), "click", "1", "mousemove", "10", "10")
    seen = {}
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        active = False
        for proc in Path("/proc").glob("[0-9]*"):
            try:
                if (proc / "comm").read_text().strip().casefold() != "diskspd64.exe":
                    continue
                active = True
                if item := sample(proc, data):
                    seen.setdefault(proc.name, []).append(item)
            except (FileNotFoundError, ProcessLookupError):
                continue
        if len(seen) >= expected and not active:
            break
        time.sleep(0.025)
    time.sleep(0.5)
    ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(ROOT / f"{name}.png")
    results = []
    for samples in seen.values():
        assert len(samples) >= 3 and all(s[0] for s in samples), samples
        results.append({"samples": len(samples), "direct": True,
                        "read_bytes": samples[-1][1] - samples[0][1],
                        "write_bytes": samples[-1][2] - samples[0][2]})
    print(json.dumps(results), flush=True)
    assert len(results) == expected, results
    if memory:
        assert all(item["read_bytes"] == 0 for item in results)
    else:
        assert all(item["read_bytes"] > 0 for item in results[:2])
    assert all(item["write_bytes"] > 0 for item in results[2:])
    (ROOT / f"{name}.json").write_text(json.dumps(results, indent=2))


def main():
    program = Path.home() / "DiskMark64.exe"
    shutil.copyfile("/inputs/DiskMark64.exe", program)
    program.with_name("CdmResource").symlink_to("/inputs/CdmResource")
    for path, expected in [(program, diskmark.DISKMARK),
                           (Path("/inputs/CdmResource/DiskSpd/DiskSpd64.exe"), diskmark.DISKSPD)]:
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected
    with tempfile.TemporaryDirectory(dir=ROOT) as data:
        env = dict(os.environ, XDG_DATA_HOME=data)
        cases = (("sequential", 162), ("sequential-q8", 103), ("random-q32", 210),
                 ("random", 256), ("memory", 256))
        for name, y in cases:
            writes = name == "random"
            memory = name == "memory"
            target = Path(data)
            drive = 2  # C:
            if memory:
                # offline.sh mounts a disposable tmpfs at /tmp. O_DIRECT can
                # still be set here, even when no data can reach the disk.
                target = Path.home() / "RAM"
                target.mkdir()
                pin = json.loads(subprocess.check_output(
                    ["/project/dist/winharbor", "--json", "folders", "pin", target], env=env, timeout=20))
                assert pin["letter"] == "P"
                drive = 15  # P:
            program.with_suffix(".ini").write_text(
                "[Setting]\nTestCount=0\nTestSize=2\nMeasureTime=1\nIntervalTime=1\n"
                f"Benchmark={3 if writes else 1}\nDriveLetter={drive}\nLanguage=English\n")
            logs = Path.home() / ".local/state/winharbor/logs"
            previous = set(logs.glob("*.log"))
            child = subprocess.Popen(["/project/dist/winharbor", "open", program, "--wait-env"], env=env)
            window = None
            try:
                window = command("search", "--sync", "--onlyvisible", "--name", "CrystalDiskMark 9").splitlines()[0]
                time.sleep(1)
                measure(window, target, name, y, writes=writes, memory=memory)
                log, = set(logs.glob("*.log")) - previous
                output = log.read_bytes()
                if memory:
                    assert "メモリー上".encode() in output and b"DiskSpd: O_DIRECT" not in output
                else:
                    assert output.count("DiskSpd: O_DIRECT（読み取り）".encode()) >= 2
                write_events = output.count("DiskSpd: O_DIRECT（書き込み）".encode())
                assert (write_events >= 2 if writes else write_events == 0), write_events
                assert "測定値は使用しない".encode() not in output
            finally:
                if child.poll() is None:
                    if window:
                        command("windowfocus", window, "key", "alt+F4")
                    else:
                        child.terminate()
                code = child.wait(timeout=40)
                print("Launcher exit after closing the window:", code, flush=True)
            result = json.loads(subprocess.check_output(
                ["/project/dist/winharbor", "--json", "diagnose", log.stem], env=env, timeout=20))
            assert result["code"] == code, result
            if memory:
                assert "メモリー上" in result["message"], result
                print("PASS Memory-backed drive has O_DIRECT but never reports a disk transfer")
            elif code in (2, 115):
                assert "画面を閉じたとき" in result["message"], result
        print("PASS CrystalDiskMark 9.0.3 x64 direct read and write on the disposable drive")


if __name__ == "__main__":
    main()
