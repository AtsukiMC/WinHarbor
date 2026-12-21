"""Opt-in network test of Microsoft prerequisites. Never execute the downloaded EXEs."""

import hashlib
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(os.environ["WINHARBOR_TEST_ROOT"])
assert os.getuid() and str(ROOT).startswith("/tmp/winharbor-qa.") and ROOT in Path.home().parents
PROGRAM = Path("dist/winharbor").resolve()


def cli(*args):
    result = subprocess.run([PROGRAM, "--json", *args], check=False, text=True, capture_output=True, timeout=210)
    assert result.returncode == 0, result.stderr[-500:]
    return json.loads(result.stdout)


def main():
    if directory := os.getenv("COMPONENT_DIR"):
        cli("component", "install", "signatures", "--from-dir", directory)
    env = cli("env", "create", "検証のみ")
    before = cli("env", "list")
    assert len(before) == 1 and before[0]["id"] == env["id"]
    catalog = {item["id"]: item["sources"][0] for item in cli("deps", "catalog")}
    assert set(catalog) == {"vc-x86", "vc-x64", "dotnet10-x86", "dotnet10-x64"}
    for product, source in catalog.items():
        result = cli("deps", "setup", env["id"], product, "--verify-only")
        path = Path(result["path"])
        assert path.resolve() == path and path.is_relative_to(Path.home())
        assert path.stat().st_size == source["size"]
        with path.open("rb") as stream:
            assert hashlib.file_digest(stream, "sha256").hexdigest() == source["sha256"] == result["sha256"]
        assert result["phase"] == "署名検証済み（未実行）"
        print("PASS Microsoft signature, timestamp, revocation and cache digest:", product, flush=True)

    assert cli("status", "--all") == [] and cli("app", "list") == []
    assert cli("env", "list") == before and not Path(before[0]["prefix"]).exists()
    print("PASS Verification launched no installer, created no app and left the environment untouched", flush=True)


if __name__ == "__main__":
    main()
