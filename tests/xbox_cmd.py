"""Check the batch files themselves via Wine cmd.exe and an argument recording EXE."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

assert os.getuid() and Path.home() == Path("/tmp/winharbor-qa.offline/home")
assert {line.partition(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()
        if ":" in line} <= {"lo"}
PROGRAM = "/project/dist/winharbor"
SHELL = br'"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"'
RECORD = br'"C:\Argument Check.exe"'


def main():
    sys.path.insert(0, PROGRAM)
    from winharbor.xbox import Xbox

    def cli(*args):
        return subprocess.check_output([PROGRAM, *args], text=True, timeout=150).strip()

    cli("env", "create", "Guest")
    cli("env", "init", "Guest")
    prefix = Path(cli("env", "path", "Guest"))
    drive = prefix / "drive_c"
    shutil.copyfile("/project/build/fixtures/arguments.exe", drive / "Argument Check.exe")
    disc = prefix / "WINHARBOR"
    disc.mkdir()
    (prefix / "dosdevices/r:").symlink_to(disc, target_is_directory=True)
    title = "日本語 & 100% ! ! %USERPROFILE% $(Test)"
    env = dict(os.environ, WINEPREFIX=str(prefix), WINEDLLOVERRIDES="winemenubuilder.exe=d")
    for name, xbox in (("Xbox.cmd", Xbox()), ("Play.cmd", Xbox(title=title))):
        files = xbox.disc_files()
        batch = files[name]
        assert batch.count(SHELL) == 1
        for path, data in files.items():
            # Substitute only the executable, keeping the packaged CRLF and batch syntax.
            (disc / path).write_bytes(data.replace(SHELL, RECORD) if path == name else data)
        expected = batch.split(b"-Command ^\r\n", 1)[1].split(b"\r\nif errorlevel", 1)[0]
        lines = [line.strip().removesuffix(' ^') for line in expected.decode("ascii").splitlines()]
        assert all(line.startswith('"') and line.endswith('"') and line.count('"') == 2 for line in lines)
        output = drive / "arguments.bin"
        assert not output.exists()
        command = ["wine", "cmd.exe", "/d", "/v:on", "/c", "R:\\" + name]
        subprocess.run(command, env=env, check=True, stdin=subprocess.DEVNULL, timeout=40)
        fields = output.read_bytes().decode("utf-16le").split("\0")
        assert fields[0] == (r"R:\Title.txt" if xbox.title else "")
        assert fields[1:4] == ["-NoProfile", "-NonInteractive", "-Command"]
        assert fields[4:] == [line[1:-1] for line in lines] + [""], fields[4:]
        assert title not in " ".join(fields)
        output.unlink()
        print("PASS Wine cmd.exe preserved every PowerShell argument and kept the title separate:", name, flush=True)
        launcher = disc / name
        launcher.write_bytes(launcher.read_bytes().replace(br"%SystemRoot%\System32", br"C:\MissingFolder"))
        failure = subprocess.run(command, env=env, check=False, stdin=subprocess.DEVNULL, timeout=40)
        assert failure.returncode != 0 and not output.exists()
        print("PASS Unavailable working directory stopped the batch file before launch:", name, flush=True)
    subprocess.run(["wineserver", "-w"], env=env, check=True, timeout=30)


if __name__ == "__main__":
    main()
