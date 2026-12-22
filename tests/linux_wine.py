"""Exercise the packaged launcher with a local Wine archive and real Windows fixtures."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROGRAM = Path("dist/winharbor").resolve()
FIXTURES = Path("build/fixtures").resolve()


def main(source):
    if os.getuid() == 0 or not source.is_dir():
        raise SystemExit("Run unprivileged and supply a directory of local Wine downloads.")
    with tempfile.TemporaryDirectory(prefix="winharbor-linux-") as tmp:
        home = Path(tmp)
        env = {k: v for k, v in os.environ.items() if k in ("DISPLAY", "XAUTHORITY", "LANG", "LC_ALL")}
        env.update(HOME=tmp, PATH="/usr/bin:/bin", XDG_RUNTIME_DIR=tmp, USER="tester")

        def cli(*args):
            return json.loads(subprocess.check_output([PROGRAM, "--json", *args], env=env, cwd=home, timeout=250))

        wine = cli("component", "install", "wine", "--from-dir", source)
        print("PASS", wine["name"], flush=True)
        work = home / "テスト & games"
        work.mkdir()
        for name in ("probe.exe", "helper.exe", "probe.msi"):
            shutil.copyfile(FIXTURES / name, work / name)
        job = cli("open", work / "probe.exe", "--wait-env")
        entry, = cli("env", "list")
        assert entry["runtime"] != "system" and entry["phase"] == "ready"
        assert Path(wine["path"]).resolve().as_posix() in entry["version"]
        drive = Path(entry["prefix"]) / "drive_c"
        assert home in drive.resolve().parents
        assert job["code"] == 0 and (drive / "direct.txt").read_text("utf-16le") == "x64"
        print("PASS x64 EXE", flush=True)
        (drive / "release").touch()
        job = cli("open", work / "probe.exe", "--wait-env", "--", "parent")
        assert job["code"] == 0
        for name, expected in (("parent", "x64"), ("child", "x86"), ("grandchild", "x86")):
            assert (drive / f"{name}.txt").read_text("utf-16le") == expected
        print("PASS x64 parent, x86 child and grandchild via cmd.exe, shared registry", flush=True)
        job = cli("open", work / "probe.msi", "--wait-env", "--", "/qn")
        installed = drive / "Program Files (x86)/WinHarbor Probe/helper.exe"
        assert job["code"] == 0 and installed.read_bytes() == (work / "helper.exe").read_bytes()
        assert cli("open", installed, "--wait-env")["code"] == 0
        assert (drive / "direct.txt").read_text("utf-16le") == "x86"
        print("PASS MSI and installed x86 EXE", flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
