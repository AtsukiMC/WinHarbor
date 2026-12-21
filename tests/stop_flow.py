"""One real prefix, two instances of one EXE, and an unrelated 32-bit client."""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

HOME = Path.home()
assert HOME == Path("/tmp/winharbor-qa.offline/home") and os.getuid() != 0


def cli(*args, fail=False):
    result = subprocess.run(["dist/winharbor", "--json", *args], check=False, capture_output=True, text=True, timeout=150)
    if fail:
        assert result.returncode == 1, (args, result.stdout, result.stderr)
        return result.stderr
    assert result.returncode == 0, (args, result.stderr)
    return json.loads(result.stdout) if result.stdout else None


def wait(test, seconds=25):
    deadline = time.monotonic() + seconds
    while not test():
        assert time.monotonic() < deadline, cli("status")
        time.sleep(.10)


def run():
    env = cli("env", "create", "shared")
    prefix = Path(cli("env", "path", env["id"]))
    drive = prefix / "drive_c"
    assert cli("env", "init", env["id"])["phase"] == "done"

    def image(bits):
        program = HOME / f"日本語の テスト {bits}.exe"
        if not program.exists():
            shutil.copyfile(f"build/fixtures/window{bits}.exe", program)
        return program

    def start(name, bits):
        job = cli("open", image(bits), "-e", env["id"], "--detach", "--", name)
        wait(lambda: (drive / f"{name}.visible").exists())
        return job["id"]

    def job(key):
        return next(item for item in cli("status", "--all") if item["id"] == key)

    # The ordinary (non-detached) command must return the parent's status,
    # even though its replacement is still visible and can be closed.
    restarted = cli("open", image(64), "-e", env["id"], "--", "restart")
    wait(lambda: (drive / "restarted.visible").exists())
    assert restarted["phase"] == "running" and restarted["code"] == 0
    owner = subprocess.check_output(
        ["xdotool", "search", "--sync", "--onlyvisible", "--name", "^restarted$", "getwindowpid"],
        text=True, timeout=15)
    assert int(owner) == restarted["pid"]
    assert "使用中" in cli("env", "edit", env["id"], "--windows", "win11", fail=True)
    first = start("editor", 64)
    second = start("busy", 64)
    other = start("different", 32)
    assert restarted["pid"] != job(second)["pid"]
    print("PASS Two simultaneous instances of one image plus an independent 32-bit app", flush=True)
    pending = start("prompt", 64)
    window = subprocess.check_output(
        ["xdotool", "search", "--sync", "--onlyvisible", "--name", "^WinHarbor QA prompt$"],
        text=True, timeout=15).strip()
    assert window.isdigit()
    assert "確認画面" in cli("stop", pending, fail=True)
    assert job(pending)["phase"] == "running" and not (drive / "prompt.answered").exists()
    assert not list(drive.glob("*.requested"))
    cli("stop", restarted["id"])
    wait(lambda: (drive / "restarted.closed").exists() and job(restarted["id"])["phase"] == "draining")
    assert (drive / "restarted.requested").exists()
    assert job(first)["phase"] == job(second)["phase"] == "running"
    assert not (drive / "busy.requested").exists() and not (drive / "editor.requested").exists()
    print("PASS Parent exit preserved. Stop reached only its relaunched instance", flush=True)
    assert "--force" in cli("stop", second, "--force", fail=True)
    assert cli("stop", first)["id"] == first
    wait(lambda: (drive / "editor.closed").exists() and job(first)["code"] == 0)
    assert (drive / "editor.requested").exists()
    assert not (drive / "busy.requested").exists() and not (drive / "different.requested").exists()
    assert cli("stop", first, "--force", "--yes", fail=True)
    assert cli("stop", str(job(second)["pid"]), "--force", "--yes", fail=True)
    print("PASS WM_CLOSE delivered only to the selected instance. Stale job and raw PID rejected", flush=True)
    assert not (drive / "prompt.answered").exists() and not (drive / "prompt.requested").exists()
    subprocess.run(["xdotool", "windowfocus", "--sync", window, "key", "--clearmodifiers", "Escape"],
                   check=True, timeout=5)
    wait(lambda: (drive / "prompt.answered").exists())
    cli("stop", pending)
    wait(lambda: (drive / "prompt.closed").exists() and job(pending)["code"] == 0)
    assert not (drive / "busy.requested").exists() and not (drive / "different.requested").exists()
    print("PASS Modal prompt detected and left untouched. Stop worked after user dismissal", flush=True)
    cli("stop", second)
    wait(lambda: (drive / "busy.requested").exists())
    assert job(second)["phase"] == "running" and not (drive / "busy.closed").exists()
    cli("stop", second, "--force", "--yes")
    wait(lambda: job(second)["phase"] == "app_stopped")
    assert job(other)["phase"] == "running" and not (drive / "different.requested").exists()
    print("PASS An app may refuse a close. Confirmed force stop leaves its neighbour running", flush=True)
    cli("stop", other)
    wait(lambda: (drive / "different.closed").exists() and not cli("status"), 55)
    assert job(first)["phase"] == job(other)["phase"] == "done"
    assert job(restarted["id"])["phase"] == "done" and job(restarted["id"])["code"] == 0
    assert job(second)["phase"] == "app_stopped"
    assert cli("env", "edit", env["id"], "--windows", "win11")["windows"] == "win11"
    print("PASS Independent 32-bit client closed normally. No running or orphaned sessions", flush=True)


if __name__ == "__main__":
    run()
