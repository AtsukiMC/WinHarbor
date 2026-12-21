"""Exercise the guest launchers' actual PowerShell branches with offline test doubles."""

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

FAMILY = "Microsoft.GamingApp_8wekyb3d8bbwe!"
MAIN = FAMILY + "Microsoft.Xbox.App"
EXPLORER = r"C:\Windows\explorer.exe"
STORE = "ms-windows-store://pdp/?ProductId=9MV0B5HZVK9Z"
PRELUDE = r"""
function Get-StartApps {
    foreach ($entry in (ConvertFrom-Json $env:WH_TEST_APPS)) { $entry }
}
function Start-Process($FilePath, $ArgumentList) {
    ConvertTo-Json -Compress -InputObject @($FilePath, $ArgumentList)
}
"""


def command(file):
    source = Path("winharbor/assets", file).read_text(encoding="ascii")
    # Each quoted line is joined by Windows PowerShell's -Command option.
    lines = source.split("-Command ^\n", 1)[1].split("\nif errorlevel", 1)[0].splitlines()
    return " ".join(re.fullmatch(r'  "([^"]+)"(?: \^)?', line)[1] for line in lines)


def check(script, ids, expected, *, title="Xbox", names=None):
    pwsh = shutil.which(os.getenv("PWSH", "pwsh"))
    if not pwsh:
        raise SystemExit("PowerShell 7 for Linux is required for this test.")
    apps = [{"AppID": app, "Name": name} for app, name in zip(ids, names or [title] * len(ids), strict=True)]
    with tempfile.TemporaryDirectory(prefix="winharbor-xbox-test-") as home:
        data = Path(home, "Title.txt")
        data.write_bytes(title.encode())
        result = subprocess.run([pwsh, "-NoProfile", "-NonInteractive", "-Command", PRELUDE + script],
                                cwd=home, check=False, text=True, capture_output=True, timeout=30,
                                env={"HOME": home, "WH_TEST_APPS": json.dumps(apps), "SystemRoot": r"C:\Windows",
                                     "WH_TITLE": str(data), "PATH": "/usr/bin:/bin", "POWERSHELL_UPDATECHECK": "Off",
                                     "POWERSHELL_TELEMETRY_OPTOUT": "1"})
        if expected is None:
            assert result.returncode and not result.stdout, result
            assert "Check the exact game name" in result.stderr or "Open this game" in result.stderr, result
        else:
            assert not result.returncode and json.loads(result.stdout) == expected, result


def main():
    script = command("Xbox.cmd")
    check(script, [], [STORE, None])
    print("PASS Guest script chooses the Xbox PC product in Microsoft Store when absent")
    for name, ids in ((MAIN, [MAIN]), (MAIN, [FAMILY + "Other", MAIN]), (FAMILY + "Updated", [FAMILY + "Updated"])):
        check(script, ids, [EXPLORER, "shell:AppsFolder\\" + name])
    print("PASS Guest script selects the installed Xbox family and the primary entry when available")
    for ids in ([MAIN + " extra"], ["Other.App!Xbox"], [FAMILY + "One", FAMILY + "Two"], [FAMILY + "App;test"],
                [MAIN + "\n"]):
        check(script, ids, [STORE, None])
    print("PASS Guest script refuses unrelated, ambiguous or invalid AppIDs")

    script = command("Play.cmd")
    game = "Example.LocalGame_abcdefghijklm!App"
    title = "日本語 Game * & $(Get-Date) %USERPROFILE%"
    check(script, [MAIN, game], [EXPLORER, "shell:AppsFolder\\" + game],
          title=title, names=["Xbox", title.lower()])
    print("PASS Exact Unicode title matches one locally registered game (case insensitive)")
    check(script, [game], None, title="Game *", names=["Game 1"])
    for ids in ([], [MAIN, game], [game + " --settings"], [game + "\n"], ["unsafe.exe"], ["file:/example"]):
        check(script, ids, None, title=title)
    print("PASS Missing or ambiguous games, wildcards and malformed identifiers never reach Start-Process")


if __name__ == "__main__":
    main()
