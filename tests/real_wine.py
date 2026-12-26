"""End-to-end acceptance test with real, locally built Windows binaries."""

import concurrent.futures
import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

HOME = Path.home()
ROOT = Path(os.environ["WINHARBOR_TEST_ROOT"])
assert ROOT in HOME.parents and ROOT.as_posix().startswith("/tmp/winharbor-qa.")
assert os.getuid() != 0
ARCHIVE = Path("dist/winharbor").resolve()
PROGRAM = HOME / ".local/bin/winharbor"
FIXTURES = Path("build/fixtures")
START = time.monotonic()
passed = []


def check(description, condition=True):
    if not condition:
        raise AssertionError(description)
    passed.append(description)
    print(f"PASS {time.monotonic() - START:.1f}s  {description}", flush=True)


def cli(*args, expect=0, raw=False, env=None, program=PROGRAM):
    command = [program] + ([] if raw else ["--json"]) + list(args)
    result = subprocess.run(command, check=False, capture_output=True, text=True, env=env, timeout=245)
    if result.returncode != expect:
        raise AssertionError(f"{command}: exit {result.returncode}\n{result.stdout}\n{result.stderr}")
    if raw or not result.stdout:
        return result.stdout or result.stderr
    return json.loads(result.stdout)


def until(test, timeout=55):
    deadline = time.monotonic() + timeout
    while not test():
        if time.monotonic() >= deadline:
            raise AssertionError("Timed out waiting for marker or job transition")
        time.sleep(0.15)


def read(path):
    return path.read_text(encoding="utf-16le")


def protocol_handoff(app, drive, *, restart=False):
    scheme = "winharbor-demo"
    uri = scheme + "://auth/callback?test=HELLO%2BQA%3D&mode=local"
    cli("run", app["id"], "--wait-env", "--", "register-protocol")
    candidates = cli("links", "list", app["id"])
    check("Read custom URL Protocol written by the Windows app",
          any(c["name"] == scheme and c["phase"] == "未設定" for c in candidates))
    config = HOME / ".config/mimeapps.list"
    cli("links", "enable", app["id"], scheme)
    check("Idle browser permission changes no desktop default", not config.exists())
    if restart:
        job = cli("run", app["id"], "--", "restart-for-protocol")
        check("Keep the login handler and running state across a same-EXE restart",
              job["phase"] == "running" and job["code"] == 0 and job["ended"] is None)
    else:
        job = cli("run", app["id"], "--detach", "--", "wait-for-protocol")
    until(lambda: (drive / "waiting.txt").exists())
    check("Windows app is waiting with a temporary handler",
          f"x-scheme-handler/{scheme}=io.github.winharbor.WinHarbor.Link-{scheme}.desktop;" in config.read_text())
    subprocess.run(["gio", "open", uri], check=True, timeout=20)
    until(lambda: (drive / "received.txt").exists(), timeout=40)
    until(lambda: not cli("status"))
    final = next(j for j in cli("status", "--all") if j["id"] == job["id"])
    check("GIO preserved URI bytes and the callback signaled the original Windows event",
          read(drive / "received.txt") == "ok" and final["phase"] == "done" and final["code"] == 0)
    check("Restored the desktop and omitted link data from history and logs",
          not config.exists() and "HELLO%2BQA" not in cli("logs", job["id"]) and
          b"HELLO%2BQA" not in (HOME / ".local/share/winharbor/catalog.sqlite3").read_bytes())
    cli("links", "disable", scheme)
    for marker in ("waiting.txt", "received.txt"):
        (drive / marker).unlink()


def windows_names(app, drive):
    """A visually similar spelling can still denote a different file in Wine."""
    folder = drive / "Names"
    folder.mkdir()
    stored = ["Straße", "oﬃce", "İstanbul", "Iowa", "ıdob", "Kettle", "ＦＩＬＥ", "𐐀A", "Αθήνα", "ſub", "げ", "ΤΕΛΟΣ"]
    for index, name in enumerate(stored):
        (folder / f"{name}.txt").write_text(chr(65 + index))
    probes = ["Straße", "STRAßE", "STRASSE", "STRAẞE", "office", "oﬃce", "istanbul", "ıowa", "Idob",
              "Kettle", "ｆｉｌｅ", "𐐨a", "ΑΘΉΝΑ", "Sub", "げ", "τελος"]
    addresses = [f"C:\\Names\\{name}.txt" for name in probes]
    cli("run", app["id"], "--", "open-names", *addresses)
    observed = read(drive / "lookup.txt")
    check("CreateFileW distinguishes the 16 case and Unicode probes", observed == "AA---B----G-I---")
    for letter, address in zip(observed, addresses, strict=True):
        if letter == "-":
            cli("folders", "locate", address, "-e", app["environment"], raw=True, expect=1)
        else:
            actual = Path(cli("folders", "locate", address, "-e", app["environment"]))
            assert actual.parent == folder and actual.read_text() == letter, address
    check("Linux resolves the same file or refuses the missing spelling in all 16 cases")


def pinned_msi(environment, prefix):
    # Only this disposable prefix is changed. Retain the existing Wine link
    # and restore it after testing a machine with no root filesystem drive.
    source = HOME / "追加した場所: テスト"
    source.mkdir()
    installer = source / "動作確認 100%.msi"
    shutil.copyfile(FIXTURES / "probe.msi", installer)
    pin = cli("folders", "pin", "-e", environment, source)
    z = prefix / "dosdevices/z:"
    saved = z.with_name("z.winharbor-test")
    assert z.is_symlink() and z.readlink() == Path("/") and not os.path.lexists(saved)
    z.rename(saved)
    try:
        installed = cli("deps", "install", environment, installer, "--name", "別ドライブの MSI", "--wait-env", "--", "/qn")
        target = prefix / "drive_c/Program Files (x86)/WinHarbor Probe/helper.exe"
        check("Install from a pinned drive with no Z: without restoring access to /",
              pin["letter"] == "P" and installed["code"] == 0 and not os.path.lexists(z)
              and target.read_bytes() == (FIXTURES / "helper.exe").read_bytes())
    finally:
        if not os.path.lexists(z):
            saved.rename(z)


def run():
    cli("install", "--open-with", "--quick-open", program=ARCHIVE)
    check("Installed zipapp is byte-identical", PROGRAM.read_bytes() == ARCHIVE.read_bytes())
    system = cli("runtime", "list")[0]
    check("Probed Wine " + system["version"], system["server"] and system["loader"])
    loader = os.getenv("WINHARBOR_TEST_WINE", system["loader"])
    server = str(Path(loader).with_name("wineserver")) if "WINHARBOR_TEST_WINE" in os.environ else system["server"]
    runtime = cli("runtime", "add", "検証用 Wine", loader, "--server", server)
    custom = next(r for r in cli("runtime", "list") if r["id"] == runtime["id"])
    base = HOME / "ソフト & (試験) $100% '確認'"
    base.mkdir()
    parent = base / "親 アプリ.EXE"
    helper = base / "helper.exe"
    msi = base / "インストール 100%.MsI"
    for file, dest in [("probe.exe", parent), ("helper.exe", helper), ("probe.msi", msi)]:
        shutil.copyfile(FIXTURES / file, dest)
    first = cli("env", "create", "製品 A")
    second = cli("env", "create", "製品 B", "--windows", "win11", "--runtime", runtime["id"])
    third = cli("env", "create", "32 bit 版", "--arch", "win32")
    a, b, c = [Path(cli("env", "path", e["id"])) / "drive_c" for e in (first, second, third)]
    check("Three distinct, named environments", len({a, b, c}) == 3)
    main = cli("app", "add", parent, "-e", first["id"], "--name", "テスト A", "--share-folder")
    app = cli("app", "add", helper)
    check("Explicit software folder groups helpers", app["environment"] == main["environment"])
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(lambda e: cli("env", "init", e["id"]), (first, second)))
    check("Parallel initialization in win10 and win11", all(r["phase"] == "done" for r in results))
    for prefix, target in [(a, "10"), (b, "11")]:
        check("Windows " + target + " in registry",
              f'"ProductName"="Microsoft Windows {target}"' in (prefix.parent / "system.reg").read_text())

    # Independent Windows B must still be alive while A's parent has already exited.
    holding = cli("open", helper, "-e", second["id"], "--detach", "--", "hold")
    until(lambda: (b / "holding.txt").exists())
    check("Explicit one-off environment override", holding["environment"] == second["id"])
    job = cli("run", main["id"], "--", "parent")
    until(lambda: (a / "child.txt").exists())
    check("64-bit parent returned while 32-bit child remains",
          job["phase"] == "draining" and job["code"] == 0
          and read(a / "parent.txt") == "x64" and read(a / "child.txt") == "x86")
    check("Active environment cannot be removed",
          "使用中" in cli("env", "delete", first["id"], expect=1, raw=True))
    check("Active environment settings are locked",
          "使用中" in cli("env", "edit", first["id"], "--windows", "win11", expect=1, raw=True))
    second_a = cli("open", helper, "--detach", "--", "hold")
    until(lambda: (a / "holding.txt").exists())
    active = cli("status")
    check("Two active prefixes plus concurrent apps inside one prefix",
          {job["id"], second_a["id"], holding["id"]} <= {r["id"] for r in active})
    cli("run", main["id"], "--", "version")
    cli("open", helper, "-e", second["id"], "--", "version")
    check(f'Windows-side runtime versions {system["version"]} and {custom["version"]}',
          read(a / "runtime.txt").startswith(system["version"])
          and read(b / "runtime.txt").startswith(custom["version"]))
    windows_names(main, a)
    argument = '日本語 "引用" & $HOME $(touch no-file) 100% ; [test]'
    cli("run", app["id"], "--", "argument", argument)
    check("Unicode and literal shell characters in argument", read(a / "argument.txt") == argument)
    recorder = base / "文書 の確認.exe"
    setup = base / "Setup.exe"
    document = base / "試験 100%.txt"
    document.write_text("unchanged")
    for destination in (recorder, setup):
        shutil.copyfile(FIXTURES / "arguments.exe", destination)
    test_args = ["", "文書 と 末尾の空白 ", '"引用"', "C:\\日本 語\\", "--", ""]
    editor = cli("app", "add", recorder, "-e", first["id"])
    cli("run", editor["id"], "--file", document, "--", *test_args)
    dump = a / "arguments.bin"
    values = read(dump).split("\0")
    check("Empty, quoted and trailing-backslash arguments and document reach the Windows program in order",
          values[1:-2] == test_args and values[-2] == "Z:" + str(document).replace("/", "\\"))
    dump.unlink()
    graphical = base / "別の画像アプリ.exe"
    shutil.copyfile(FIXTURES / "graphical.exe", graphical)
    gui = cli("app", "add", graphical, "-e", first["id"], "--app-controls")
    check("Custom window controls are scoped to the selected app",
          gui["app_controls"] and not editor["app_controls"])
    cli("run", gui["id"], "--file", document, "--", *test_args)
    check("A GUI program receives the same literal arguments and document", read(dump).split("\0") == values)
    dump.unlink()
    check("Desktop controls can be restored", not cli(
        "app", "edit", gui["id"], "--no-app-controls")["app_controls"])
    installer = cli("app", "add", setup, "-e", first["id"])
    check("An installer receives neither the document nor a launch via run --file",
          "インストーラー" in cli("run", installer["id"], "--file", document, raw=True, expect=1)
          and not dump.exists() and document.read_text() == "unchanged")
    cli("open", helper, "-e", second["id"], "--", "isolated")
    check("Isolation of HKCU and C drive across simultaneous sessions",
          read(b / "isolated.txt") == "x86" and not (b / "parent.txt").exists())
    (a / "release").touch()
    until(lambda: (a / "grandchild.txt").exists())
    check("Child launched cmd.exe and a grandchild after parent exit, sharing HKCU and C drive",
          read(a / "grandchild.txt") == "x86")
    (a / "finish").touch()
    until(lambda: not cli("status", "-e", first["id"]))
    check("Environment A drained independently", len(cli("status", "-e", second["id"])) > 0)
    cli("env", "stop", second["id"], "--yes")
    until(lambda: not cli("status"))
    stopped = next(j for j in cli("status", "--all") if j["id"] == holding["id"])
    check("Targeted wineserver shutdown completed", stopped["phase"] == "stopped" and not stopped["error"])
    installed = cli("deps", "install", first["id"], msi, "--name", "検証用 MSI", "--wait-env", "--", "/qn")
    installed_file = a / "Program Files (x86)/WinHarbor Probe/helper.exe"
    check("Real MSI installed the expected file",
          installed["code"] == 0 and installed_file.read_bytes() == helper.read_bytes())
    candidates = cli("app", "discover", "製品 A")
    check("Discovered app installed by MSI", str(installed_file) in {item["path"] for item in candidates})
    check("Newly installed file ahead of Wine utilities",
          candidates[0]["path"] == str(installed_file) and not candidates[0]["builtin"])
    inventory = cli("deps", "list", "製品 A")
    check("Registered product and installer fingerprint",
          any(p.get("DisplayName") == "WinHarbor Probe" and p.get("DisplayVersion") == "1.0.0"
              for p in inventory["registered"]) and inventory["history"][0]["fingerprint"]
          == hashlib.sha256(msi.read_bytes()).hexdigest())
    internal = cli("open", installed_file, "--wait-env")
    check("Installed EXE inherits its containing prefix",
          internal["environment"] == first["id"] and read(a / "direct.txt") == "x86")
    check("Cross-prefix misuse is rejected",
          "別の環境" in cli("open", installed_file, "-e", second["id"], raw=True, expect=1))
    cli("open", helper, "-e", third["id"], "--wait-env")
    check("32-bit-only prefix and EXE",
          read(c / "direct.txt") == "x86" and (c.parent / "system.reg").read_bytes().find(b"#arch=win32") > 0)
    check("Reject 64-bit EXE in win32",
          "64 bit" in cli("open", parent, "-e", third["id"], raw=True, expect=1))
    gui_result = cli("run", gui["id"], "--wait-env", "--", "--check-dialog-handles", expect=7)
    check("A GUI program gets desktop handles and propagates its exit code", gui_result["code"] == 7)
    result = cli("run", main["id"], "--wait-env", "--", "exit7", expect=7)
    check("Nonzero Windows exit code retained", result["code"] == 7 and result["phase"] == "failed")
    pinned_msi(second["id"], b.parent)
    cli("env", "delete", first["id"])
    check("Soft delete retains C drive and hides registrations", installed_file.exists() and not cli("app", "list"))
    cli("env", "restore", first["id"])
    check("Restore returns registrations", {main["id"], app["id"]} <= {r["id"] for r in cli("app", "list")})
    check("Wine default prefix untouched", not (HOME / ".wine").exists())
    check("No Wine desktop entries or MIME defaults created",
          not (HOME / ".config/mimeapps.list").exists()
          and not (HOME / ".local/share/applications/wine").exists())
    protocol_handoff(main, a)
    protocol_handoff(main, a, restart=True)
    cli("uninstall")
    check("App-only uninstall", not PROGRAM.exists() and installed_file.exists())
    print(f"{len(passed)} real Wine checks passed", flush=True)


if __name__ == "__main__":
    try:
        run()
    except Exception:
        if PROGRAM.exists():
            print(cli("status", "--all", raw=True), flush=True)
            print(cli("logs", raw=True), flush=True)
        raise
