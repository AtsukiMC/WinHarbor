"""Observe Linux I/O on one disposable file. Not a speed or health benchmark."""

import json
import mmap
import os
import shutil
import subprocess
import time
from pathlib import Path

ROOT = Path("/evidence")
SAMPLE = ROOT / "sample.bin"
BLOCK = 1024 * 1024
PROGRAM = "/project/dist/winharbor"
assert Path.home() == Path("/tmp/winharbor-qa.offline/home") and os.getuid() != 0


def cli(*args):
    result = subprocess.run([PROGRAM, "--json", *args], check=False, capture_output=True, text=True, timeout=180)
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


def counters(process):
    return {k: int(v) for k, v in (line.split(":") for line in (process / "io").read_text().splitlines())}


def observe():
    """Only inspect our offline fixture's descriptors in a private PID namespace."""
    for proc in Path("/proc").iterdir():
        try:
            if not proc.name.isdigit() or (proc / "comm").read_text().strip().lower() != "fileio.exe":
                continue
            flags = {}
            for fd in (proc / "fd").iterdir():
                target = fd.readlink()
                if target.name in ("sample.bin", "copy.bin") and target.parent == ROOT:
                    info = (proc / "fdinfo" / fd.name).read_text()
                    flags[target.name] = int(info.split("flags:")[1].split()[0], 8)
            if flags.keys() == {"sample.bin", "copy.bin"}:
                io = counters(proc)
                assert io["rchar"] >= BLOCK * 16 * 8, io
                return {"input_direct": bool(flags["sample.bin"] & os.O_DIRECT),
                        "output_direct": bool(flags["copy.bin"] & os.O_DIRECT),
                        "output_sync": flags["copy.bin"] & os.O_SYNC == os.O_SYNC,
                        "read_bytes": io["read_bytes"], "logical_read": io["rchar"]}
        except FileNotFoundError:
            continue
    raise AssertionError("Windows process did not retain both files")


def windows(prefix, key, mode):
    for filename in ("ready", "finish", "copy.bin"):
        (ROOT / filename).unlink(missing_ok=True)
    program = ROOT / "fileio.exe"
    with SAMPLE.open("rb") as f:
        while f.read(BLOCK):
            pass
    if mode == "direct":
        process = subprocess.Popen(["wine", program], cwd=ROOT,
                                   env=dict(os.environ, WINEPREFIX=str(prefix), WINEARCH="win64",
                                            WINEDLLOVERRIDES="winemenubuilder.exe=", WINEDEBUG="fixme-all"))
    else:
        job = cli("open", program, "-e", key, "--detach")
    deadline = time.monotonic() + 50
    while not (ROOT / "ready").exists():
        assert time.monotonic() < deadline, mode
        time.sleep(.03)
    try:
        report = observe()
        print(mode, report, flush=True)
    finally:
        (ROOT / "finish").touch()
    if mode == "direct":
        assert process.wait(timeout=25) == 0
        subprocess.run(["wineserver", "-w"], env=dict(os.environ, WINEPREFIX=str(prefix)), check=True, timeout=60)
    else:
        while cli("status"):
            assert time.monotonic() < deadline, mode
            time.sleep(.15)
        result = next(row for row in cli("status", "--all") if row["id"] == job["id"])
        assert result["code"] == 0 and result["phase"] == "done", result
    assert (ROOT / "copy.bin").read_bytes() == bytes([16]) * BLOCK
    return report


def linux():
    with mmap.mmap(-1, BLOCK) as buf:
        fd = os.open(SAMPLE, os.O_RDONLY | os.O_DIRECT)
        try:
            before = counters(Path("/proc/self"))
            for _ in range(8):
                os.lseek(fd, 0, os.SEEK_SET)
                for i in range(16):
                    assert os.readv(fd, [buf]) == BLOCK and buf[0] == i + 1
            after = counters(Path("/proc/self"))
        finally:
            os.close(fd)
    physical = after["read_bytes"] - before["read_bytes"]
    print("Linux O_DIRECT read_bytes", physical, flush=True)
    assert after["rchar"] - before["rchar"] >= 128 * BLOCK
    return physical


def main():
    shutil.copyfile("build/fixtures/fileio.exe", ROOT / "fileio.exe")
    env = cli("env", "create", "計測用")
    prefix = Path(cli("env", "path", env["id"]))
    assert cli("env", "init", env["id"])["phase"] == "done"
    with SAMPLE.open("xb") as f:
        for i in range(1, 17):
            f.write(bytes([i]) * BLOCK)
        f.flush()
        os.fsync(f.fileno())
    direct = windows(prefix, env["id"], "direct")
    managed = windows(prefix, env["id"], "WinHarbor")
    for field in ("input_direct", "output_direct", "output_sync"):
        assert direct[field] == managed[field], (field, direct, managed)
    print("PASS Identical open flags and verified 128 MiB reads + flushed 1 MiB copies")
    physical = linux()
    print("PASS Linux O_DIRECT control on the same file and filesystem")
    (ROOT / "io.json").write_text(json.dumps({"wine": direct, "winharbor": managed,
                                              "linux_direct_read_bytes": physical}, indent=2))
    for name in ("sample.bin", "copy.bin", "ready", "finish", "fileio.exe"):
        (ROOT / name).unlink()


if __name__ == "__main__":
    main()
