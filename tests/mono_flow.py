"""Run a real Windows Forms EXE before and after opt-in Wine Mono installation."""

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

from PIL import ImageGrab

assert os.getuid() and Path.home() == Path("/tmp/winharbor-qa.offline/home")
assert {line.partition(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()
        if ":" in line} <= {"lo"}
PROGRAM = "/project/dist/winharbor"
FORM = "/inputs/日本語 Forms.exe"
VALUE = "日本語 & Forms #1"


def run(*args):
    return subprocess.run([PROGRAM, "--json", *args], check=False, capture_output=True, text=True, timeout=150)


def cli(*args):
    result = run(*args)
    if result.returncode:
        subprocess.run([PROGRAM, "logs"], check=False, timeout=5)
        raise AssertionError((args, result.stdout, result.stderr))
    return json.loads(result.stdout)


def window():
    deadline = time.monotonic() + 32
    while time.monotonic() < deadline:
        found = subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "^WinHarbor Mono Test$"],
                               check=False, text=True, capture_output=True, timeout=3)
        if found.returncode == 0:
            return found.stdout.splitlines()[0]
        time.sleep(0.2)
    subprocess.run([PROGRAM, "logs"], check=False, timeout=5)
    raise AssertionError("The Windows Forms dialog never appeared")


key = cli("env", "create", "Forms")["id"]
cli("env", "init", key)
print("Wine", cli("env", "list")[0]["version"], flush=True)
prefix = Path(cli("env", "path", key))
missing = run("open", FORM, "-e", key, "--wait-env", "--", VALUE)
assert missing.returncode and "Wine Mono" in cli("diagnose")["message"], missing
print("PASS Missing Wine Mono detected before installation", flush=True)
before = cli("status", "--all")
verified = cli("deps", "mono", key, "--verify-only", "--from-dir", "/inputs")
cache = Path(verified["path"])
assert hashlib.sha256(cache.read_bytes()).hexdigest() == verified["sha256"]
assert cli("status", "--all") == before and not cli("deps", "list", key)["history"]
print("PASS Verified without execution", verified["name"], flush=True)
job = cli("deps", "mono", key, "--wait-env")
assert job["phase"] == "done" and job["fingerprint"] == verified["sha256"], job
inventory = cli("deps", "list", key)
assert len(inventory["history"]) == 1
assert {"Wine Mono Runtime", "Wine Mono Windows Support"} <= {
    p["DisplayName"] for p in inventory["registered"] if "Wine Mono " + p.get("DisplayVersion", "") == verified["name"]}
duplicate = run("deps", "mono", key)
assert duplicate.returncode and "上書き" in duplicate.stderr and cli("deps", "list", key) == inventory
print("PASS Matching Wine Mono MSI installed and a second installation refused", flush=True)

job = cli("open", FORM, "-e", key, "--detach", "--", VALUE)
handle = window()
time.sleep(0.5)
ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save("/evidence/forms.png")
subprocess.run(["xdotool", "windowfocus", "--sync", handle, "key", "Return"], check=True, timeout=4)
deadline = time.monotonic() + 25
while cli("status"):
    if time.monotonic() > deadline:
        raise AssertionError("The form did not close")
    time.sleep(0.25)
result = cli("status", "--all")[0]
assert result["id"] == job["id"] and result["code"] == 0 and result["phase"] == "done", result
assert (prefix / "drive_c/managed.txt").read_bytes() == VALUE.encode()
print("PASS Windows Forms opened, accepted Return, saved exact UTF-8 bytes and closed", flush=True)
