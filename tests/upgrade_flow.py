"""Upgrade a disposable older installation while its real Wine job is still running."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
ROOT = Path(os.environ["WINHARBOR_TEST_ROOT"])
assert os.getuid() and ROOT in HOME.parents and str(ROOT).startswith("/tmp/winharbor-qa.")
PROGRAM = HOME / ".local/bin/winharbor"
BATCH_VERSIONS = {"2.6.0", "2.7.0", "2.8.0", "2.9.3", "2.11.4"}
CHOOSER_VERSIONS = {"2.8.0", "2.9.3", "2.11.4"}
PREVIOUS_VERSIONS = {
    "ee5da554338a67044aa2065a5de4c3f85f518d7c3882bbff166fcd265d6ba8ff": ("2.11.4", " desktop --quick %f\n"),
    "6f9e178e58237ead0f2eb4138e5e0ebd71890d5847d8f3a05fbd1cec613530cf": ("2.9.3", " desktop --quick %f\n"),
    "0a3c72520fce2ddca2304e7e04bda791fb244ee6cd2caade9021538fe91ba3b6": ("2.8.0", " desktop --quick %f\n"),
    "a5782cb2afbfc4cd8b46f8246174823b04030ad8301eaffdeba3f9a8db7b8c99": ("2.7.0", " desktop --quick %f\n"),
    "43cb5b24ff0e5afa977cb3ff15a4cf8be4c1946b3d02eb3097aed0c7541591ef": ("2.6.0", " desktop --quick %f\n"),
    "3751eb181073db9e64eddacac3f6a0f1058dabfbce738c6aa128063c02cb4b7a": ("2.5.0", " desktop --quick %f\n"),
    "699a9b1eadd632e4024819ee9e6778bd05515851bfd209e93ef52f9bb9f5bc78": ("2.4.2", " desktop --quick %f\n"),
    "d4e65a0ef42205dd646a2950452ac311eed0df09a79810f8882dc35fd3dd2a32": ("2.4.1", " desktop --quick %f\n"),
    "505c8dfcf20b1c162ff1204bf88ad4f72e3386e4373aec2b70a49243876e9b94": ("2.4", " desktop --quick %f\n"),
    "f9b1a49f7145ccf93ae96013eca7cf699534d58583b13a9333927dd5fa217255": ("2.3", " desktop --quick %f\n"),
    "4aacb71816e0ac964966580b3bb7cea0c6fe2b12e2687d03b236c7d0e35d99fe": ("2.1", " desktop %f\n"),
    "606f19190ad8b07f02599c16572e4196876bea152a17c3a5c1a57fcbc2930f87": ("2.2", " desktop --quick %f\n"),
}


def cli(*args, program=PROGRAM):
    return json.loads(subprocess.check_output([program, "--json", *args], timeout=150))


def wait(check):
    deadline = time.monotonic() + 60
    while not check():
        if time.monotonic() >= deadline:
            raise AssertionError("Expected the previous installation's job to make progress")
        time.sleep(0.2)


def with_menu_actions(previous):
    """All old bytes must survive, followed by the exact new navigation commands."""
    assert b"Actions=" not in previous
    command, = [line for line in previous.splitlines() if line.startswith(b"Exec=")]
    launcher = command.decode().split(" desktop ")[0]
    expected = "Actions=Open;Games;Folders;Activity;\n"
    for action, title, name, icon in (
        ("Open", "Open File…", "ファイルを開く…", "document-open"),
        ("Games", "Games", "ゲーム", "applications-games"),
        ("Folders", "Folders", "フォルダー", "folder"),
        ("Activity", "Running Applications", "実行状況", "utilities-system-monitor"),
    ):
        expected += (f"\n[Desktop Action {action}]\nName={title}\nName[ja]={name}\n"
                     f"Icon={icon}\n{launcher} gui --show {action.lower()}\n")
    return previous + expected.encode()


def temporary_handoff(old, new, version, prefs, baseline):
    """Upgrade only when the previous worker has put its handler back."""
    scheme = "winharbor-demo"
    entry = Path(cli("install", "--open-with", program=old)["entry"])
    record = Path(os.environ["XDG_DATA_HOME"]) / "winharbor/installation.json"
    path = HOME / "連携の確認.exe"
    helper = HOME / "別のアプリ.exe"
    shutil.copyfile("build/fixtures/probe.exe", path)
    shutil.copyfile(path, helper)
    app = cli("app", "add", path)
    key = app["id"]
    drive = Path(cli("env", "path", app["environment"])) / "drive_c"
    assert cli("run", key, "--wait-env", "--", "register-protocol")["phase"] == "done"
    cli("links", "enable", key, scheme)
    assert prefs.read_bytes() == baseline
    other = cli("open", helper, "-e", app["environment"], "--detach", "--", "hold")
    try:
        wait(lambda: (drive / "holding.txt").exists())
        callback = cli("run", key, "--detach", "--", "wait-for-protocol")
        wait(lambda: (drive / "waiting.txt").exists() and scheme in prefs.read_text())
        previous = {file: file.read_bytes() for file in (PROGRAM, record, entry, prefs)}
        refused = subprocess.run([new, "install"], check=False, text=True, capture_output=True, timeout=30)
        assert refused.returncode == 1 and "連携中" in refused.stderr, refused
        assert all(file.read_bytes() == data for file, data in previous.items())
        print(f"PASS {version} temporary login receiver blocks upgrade without modifying any settings", flush=True)

        subprocess.run(["gio", "open", scheme + "://auth/callback?test=HELLO%2BQA%3D&mode=local"],
                       check=True, timeout=15)
        wait(lambda: (drive / "received.txt").exists() and prefs.read_bytes() == baseline)
        assert (drive / "received.txt").read_text(encoding="utf-16le") == "ok"
        active = {job["id"]: job["phase"] for job in cli("status")}
        assert active[other["id"]] == "running" and active[callback["id"]] == "draining", active
        print("PASS Old worker received the callback and restored defaults with another app still open", flush=True)

        assert not cli("install", program=new)["error"] and PROGRAM.read_bytes() == new.read_bytes()
        state = cli("links", "status", scheme)
        assert state["app"] == key and state["automatic"] and not state["active"]
        assert prefs.read_bytes() == baseline
        if version in BATCH_VERSIONS:
            assert b"Actions=Open;Games;Folders;Activity;\n" in previous[entry]
            assert entry.read_bytes() == previous[entry]
        else:
            assert entry.read_bytes() == with_menu_actions(previous[entry])
        subprocess.run(["desktop-file-validate", entry], check=True, timeout=5)
        assert {job["id"]: job["phase"] for job in cli("status")} == active
        print("PASS Idle authorization and another running job survived the update", flush=True)
    finally:
        (drive / "finish").touch()
    wait(lambda: not cli("status"))
    assert all(job["phase"] == "done" for job in cli("status", "--all"))
    assert prefs.read_bytes() == baseline
    cli("uninstall")


def main():
    old = Path(os.environ["PREVIOUS"]).resolve(strict=True)
    if not old.is_file() or (checksum := hashlib.sha256(old.read_bytes()).hexdigest()) not in PREVIOUS_VERSIONS:
        raise SystemExit("Use a verified x86_64 binary listed in PREVIOUS_VERSIONS for PREVIOUS.")
    version, command = PREVIOUS_VERSIONS[checksum]
    new = Path("dist/winharbor").resolve()
    prefs = HOME / ".config/mimeapps.list"
    baseline = b"[Default Applications]\napplication/x-msi=original.desktop;\n"
    prefs.write_bytes(baseline)
    if sys.argv[1:] == ["--temporary"]:
        if version == "2.1":
            raise SystemExit("Temporary login handoff requires version 2.2.0 or later.")
        return temporary_handoff(old, new, version, prefs, baseline)
    batch = version in BATCH_VERSIONS
    flags = ["--zip"] if batch else []
    if version in CHOOSER_VERSIONS:
        flags.append("--choose-files")
    legacy = cli("install", "--open-with", *flags, program=old)
    entry = Path(legacy["entry"])
    assert PROGRAM.read_bytes() == old.read_bytes() and command in entry.read_text()
    assert cli("claude-links", "enable")["enabled"]
    saved = prefs.read_bytes()
    previous_entry = entry.read_bytes()
    chooser = entry.with_name("io.github.winharbor.WinHarbor.Choose.desktop")
    if version in CHOOSER_VERSIONS:
        previous_chooser = chooser.read_bytes()
        assert b" open-with %F\n" in previous_chooser
    path = HOME / "更新の確認.exe"
    shutil.copyfile("build/fixtures/probe.exe", path)
    app = cli("app", "add", path)
    cli("app", "shortcut", app["id"])
    shortcut, = entry.parent.glob("*.App*.desktop")
    before = shortcut.read_bytes()
    if version == "2.5.0" or batch:
        reader_path = HOME / "旧エディター.exe"
        shutil.copyfile("build/fixtures/arguments.exe", reader_path)
        reader = cli("app", "add", reader_path)
        cli("app", "edit", reader["id"], "--trust")
        cli("app", "shortcut", reader["id"], "--documents", "text", *(["--multiple"] if batch else []))
        reader_menu, = entry.parent.glob(f'*.App{reader["id"]}.desktop')
        legacy_menu = reader_menu.read_bytes()
        assert (b" --document %F\n" if batch else b" --document %f\n") in legacy_menu
    job = cli("run", app["id"], "--detach", "--", "hold")
    drive = Path(cli("env", "path", app["environment"])) / "drive_c"
    try:
        wait(lambda: (drive / "holding.txt").exists())
        env = cli("env", "default")
        history = cli("status", "--all")
        assert history[0]["id"] == job["id"] and history[0]["phase"] == "running"
        assert not cli("install", program=new)["error"]
        assert PROGRAM.read_bytes() == new.read_bytes()
        if version in CHOOSER_VERSIONS:
            assert chooser.read_bytes() == previous_chooser
            print("PASS The existing generic Open With entry survived the upgrade", flush=True)
        if version == "2.5.0":
            assert entry.read_bytes() == with_menu_actions(previous_entry)
        elif batch:
            assert entry.read_bytes() == previous_entry and b"text/plain;" not in previous_entry
        assert cli("env", "default") == env and cli("status", "--all") == history
        assert cli("app", "list")[0]["id"] == app["id"] and shortcut.read_bytes() == before
        print(f"PASS {version} upgrade preserved the running job, environment, app and shortcut", flush=True)
        state = cli("claude-links", "status")
        assert state["active"] and not state["automatic"] and prefs.read_bytes() == saved
        assert command in entry.read_text() and "MimeType=" in entry.read_text()
        assert not cli("claude-links", "disable")["configured"] and prefs.read_bytes() == baseline
        assert not cli("install", "--quick-open")["error"]
        assert " desktop --quick %f\n" in entry.read_text() and prefs.read_bytes() == baseline
        print("PASS Preserved previous opt-ins, restored defaults and explicitly enabled quick launch", flush=True)
    finally:
        (drive / "finish").touch()
    wait(lambda: not cli("status"))
    assert cli("status", "--all")[0]["phase"] == "done"
    assert cli("run", app["id"], "--wait-env")["phase"] == "done"
    if subprocess.run(["locale", "-a"], check=True, text=True, capture_output=True).stdout.find("ja_JP.utf8") >= 0:
        os.environ["LC_ALL"] = "ja_JP.UTF-8"
        assert cli("env", "fonts", env["id"])["missing"] > 0
        assert cli("run", app["id"], "--wait-env")["phase"] == "done"
        assert cli("env", "fonts", env["id"])["missing"] == 0
        print("PASS First Japanese launch filled missing font aliases without replacing the C drive", flush=True)
    assert (drive / "direct.txt").read_text(encoding="utf-16le") == "x64"
    if version == "2.5.0" or batch:
        assert reader_menu.read_bytes() == legacy_menu
        assert ("application/zip;" in entry.read_text()) == batch
        doc = HOME / "更新前からの 文書.txt"
        files = [doc, HOME / "更新前からの 資料.md"] if batch else [doc]
        for file in files:
            file.write_text("original")
        marker = drive / "arguments.bin"
        subprocess.run(["gio", "launch", reader_menu, *files], check=True, timeout=8)
        wait(lambda: marker.exists() and not cli("status"))
        expected = ["", *(cli("folders", "path", file) for file in files), ""]
        assert marker.read_bytes().decode("utf-16le").split("\0") == expected
        assert all(file.read_text() == "original" for file in files) and prefs.read_bytes() == baseline
        print("PASS Existing multi-file and ZIP preferences retained without adding text to the main menu"
              if batch else "PASS An existing single-file association still works without enabling ZIP or batch mode",
              flush=True)
    cli("uninstall")
    assert not entry.exists() and not shortcut.exists() and path.exists() and prefs.read_bytes() == baseline
    print("PASS Old process exited normally and the new launcher used the original C drive", flush=True)


if __name__ == "__main__":
    main()
