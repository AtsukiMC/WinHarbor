"""Compare cache behavior across two launch paths. No SSD health or speed rating."""

import hashlib
import json
import os
import re
import select
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fileio_flow import BLOCK, ROOT, SAMPLE, cli, counters

DISKSPD = Path("/inputs/DiskSpd64.exe")
EXPECTED = "7281bf6da6c03797016eddf2e8aaec4c644ae893d403d57a030b7e2e14b61079"
PROBE = Path("/project/build/fixtures/diskspd-probe.exe")


def sample_io(proc):
    pidfd = os.pidfd_open(int(proc.name))
    try:
        for fd in (proc / "fd").iterdir():
            if fd.readlink() == SAMPLE:
                info = (proc / "fdinfo" / fd.name).read_text()
                flags = int(info.split("flags:")[1].split()[0], 8)
                io = counters(proc)
                return io["rchar"], io["read_bytes"], bool(flags & os.O_DIRECT)
    except PermissionError:
        # procfs may revoke access before /proc/PID/stat reports a zombie.
        # Only an exit event for this exact process excuses the missing sample.
        poller = select.poll()
        poller.register(pidfd, select.POLLIN)
        if not any(events & select.POLLIN for _, events in poller.poll(50)):
            raise
    finally:
        os.close(pidfd)


def observe():
    for proc in Path("/proc").iterdir():
        try:
            if not proc.name.isdecimal() or (proc / "comm").read_text().strip().casefold() != "diskspd64.exe":
                continue
            if sample := sample_io(proc):
                return sample
        except (FileNotFoundError, ProcessLookupError):
            continue


def run(prefix, key, mode):
    with SAMPLE.open("rb") as f:
        while f.read(BLOCK):
            pass
    env = dict(os.environ, WINEPREFIX=str(prefix), WINEARCH="win64",
               WINEDLLOVERRIDES="winemenubuilder.exe=", WINEDEBUG="fixme-all")
    if mode == "wine":
        command = ["wine", PROBE]
    else:
        command = ["/project/dist/winharbor", "--json", "open", PROBE, "-e", key, "--wait-env"]
    samples = []
    deadline = time.monotonic() + 75
    with subprocess.Popen(command, cwd=PROBE.parent, env=env if mode == "wine" else None,
                          stdout=subprocess.PIPE) as proc:
        while proc.poll() is None:
            if time.monotonic() >= deadline:
                proc.kill()
                raise AssertionError("DiskSpd timeout")
            if sample := observe():
                samples.append(sample)
            time.sleep(0.025)
        output = proc.communicate(timeout=5)[0].decode(errors="replace")
        assert proc.returncode == 0, output[-500:]
    if mode == "wine":
        subprocess.run(["wineserver", "-w"], env=env, timeout=45, check=True)
    else:
        job = json.loads(output)
        assert job["code"] == 0 and job["phase"] == "done", job
        output = cli("logs", job["id"])
    score = re.search(r"DiskSpd ([\d.]+) MB/s", output)
    assert score and len(samples) >= 2, output[-500:]
    logical = samples[-1][0] - samples[0][0]
    assert logical > 128 * BLOCK and len({i[2] for i in samples}) == 1
    result = {"launch": mode, "reported_MB_s": float(score[1]), "samples": len(samples),
              "logical_read_delta": logical, "read_bytes_delta": samples[-1][1] - samples[0][1],
              "direct": samples[0][2]}
    print(json.dumps(result), flush=True)
    return result


def main():
    assert hashlib.sha256(DISKSPD.read_bytes()).hexdigest() == EXPECTED, "Expected CDM 9.0.3 x64 DiskSpd"
    env = cli("env", "create", "観測用")
    prefix = Path(cli("env", "path", env["id"]))
    assert cli("env", "init", env["id"])["phase"] == "done"
    with SAMPLE.open("xb") as out:
        for i in range(1, 65):
            out.write(bytes([i]) * BLOCK)
        out.flush()
        os.fsync(out.fileno())
    try:
        with SAMPLE.open("rb") as source:
            before = hashlib.file_digest(source, "sha256").digest()
        results = [run(prefix, env["id"], mode) for mode in ("wine", "winharbor", "winharbor", "wine")]
        with SAMPLE.open("rb") as source:
            assert hashlib.file_digest(source, "sha256").digest() == before
        print("PASS Read-only Windows DiskSpd, original data intact in both launch orders")
        assert len({item["direct"] for item in results}) == 1, results
        (ROOT / "diskspd.json").write_text(json.dumps(results, indent=2))
        print("PASS Same Linux direct I/O flag in all four runs")
    finally:
        SAMPLE.unlink()


if __name__ == "__main__":
    main()
