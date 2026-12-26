"""Run only inside tools/isolated.sh's private X server."""

import os
import subprocess
from pathlib import Path

root = Path(os.environ["WINHARBOR_TEST_ROOT"])
assert root in Path.home().parents and str(root).startswith("/tmp/winharbor-qa.")
fixture = root / "wine"
subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "tests/presentation.c", "-lX11", "-o", fixture],
               check=True, timeout=20)
for name, mode in (("Discord.exe", "_program-auto"), ("Resolve.exe", "_program-windows"),
                   ("Example.exe", "_program-auto"), ("UnknownTool.exe", "_program-windows"),
                   ("Resolve.exe", "_program-icons")):
    with subprocess.Popen(["dist/winharbor", mode, name, "WINHARBOR_JOB=test"],
                          stdin=subprocess.PIPE) as helper:
        helper.stdin.write(b"\xff" * (64 * 64 * 4))
        helper.stdin.flush()
        subprocess.run([fixture, name.lower(), mode], env=dict(os.environ, WINHARBOR_JOB="test"),
                       check=True, timeout=6)
        helper.stdin.close()
        assert helper.wait(timeout=2) == 0
