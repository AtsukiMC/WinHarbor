"""A test double. Never part of the installed archive."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

args = sys.argv[1:]
server = Path(sys.argv[0]).name == "wineserver"
home = Path.home()
if args == ["--version"]:
    version = (home / "version").read_text() if (home / "version").exists() else "9.0"
    if server and (home / "mismatch").exists():
        version = "8.0"
    print(("Wine " if server else "wine-") + version, file=sys.stderr if server else sys.stdout)
    sys.exit(0)
prefix = Path(os.environ["WINEPREFIX"])
registry = None
if args[0].endswith("reg.exe") and args[1] == "import":
    assert args[2].startswith("C:\\")
    registry = (prefix / "drive_c" / Path(args[2][3:]).name).read_text(encoding="utf-16")
with (prefix / "trace").open("a") as trace:
    trace.write(json.dumps({
        "args": args, "registry": registry, "cwd": os.getcwd(), "arch": os.environ["WINEARCH"],
        "prefix": str(prefix), "override": os.environ.get("WINEDLLOVERRIDES"),
        "server": os.environ["WINESERVER"], "secret": os.environ.get("TEST_SECRET"),
    }) + "\n")
if server:
    if args == ["-w"]:
        while (prefix / "busy").exists():
            time.sleep(0.04)
    elif args == ["-k"]:
        (prefix / "busy").unlink(missing_ok=True)
    else:
        sys.exit(10)
elif args[0].endswith("wineboot.exe"):
    if (home / "badboot").exists():
        print("test initialization failure", file=sys.stderr)
        sys.exit(17)
    time.sleep(0.12)
    (prefix / "drive_c/windows/system32").mkdir(parents=True, exist_ok=True)
    (prefix / "dosdevices").mkdir(exist_ok=True)
    for letter, target in (("c:", "../drive_c"), ("z:", "/")):
        path = prefix / "dosdevices" / letter
        if not path.is_symlink():
            path.symlink_to(target)
    for name in ("system.reg", "user.reg"):
        (prefix / name).write_text("#arch=" + os.environ["WINEARCH"] + "\n")
elif args[0].endswith("winecfg.exe"):
    if len(args) > 2:
        (prefix / "version").write_text(args[2])
    else:
        print((prefix / "version").read_text(), file=sys.stderr)
elif "wait-for-stop" in args:
    (prefix / "busy").touch()
    while (prefix / "busy").exists():
        time.sleep(0.02)
    sys.exit(1)
elif "hold" in args:
    (prefix / "busy").touch()
elif "installer-255" in args:
    print("err:wineboot:process_run_key Error running cmd winemenubuilder.exe -a -r (126)")
    print("err:ole:CoReleaseMarshalData StdMarshal ReleaseMarshalData failed with error 0x8001011d")
    sys.exit(255)
elif "fail" in args:
    print("error \x1b[31mtext\x1b[0m \0", flush=True)
    sys.exit(9)
elif "child-rollback" in args:
    (prefix / "busy").touch()
    # A child inherits stdout and reports a failure after the parent exits.
    subprocess.Popen([sys.executable, "-I", sys.argv[0], "dotnet-rollback", "delayed"])
elif "dotnet-rollback" in args:
    if "delayed" in args:
        for _ in range(300):
            if (prefix / "finish-installer").exists():
                break
            time.sleep(0.04)
        else:
            (prefix / "busy").unlink(missing_ok=True)
            sys.exit(3)
    print("err:mscoree:CLRRuntimeInfo_GetRuntimeHost Wine Mono is not installed")
    print("err:wusa:install_updates Failed to install update Package_for_KB2934520")
    print("err:wusa:install_msu Dry run failed, aborting installation", flush=True)
    if "delayed" in args:
        (prefix / "busy").unlink(missing_ok=True)
elif "flood" in args:
    sys.stdout.buffer.write(b"x" * 5000000)
else:
    print("test application exited")
