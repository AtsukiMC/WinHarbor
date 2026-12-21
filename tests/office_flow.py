"""Windows Writer and Calc round-trip Linux-authored OOXML files. Never use a real profile."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desktop_session import desktop, desktop_open

HOME = Path.home()
OUT = Path("/evidence")
PROGRAM = "/project/dist/winharbor"
MSI = Path("/inputs/LibreOffice_26.8.3_Win_x86-64.msi")
CHECKSUM = "0e6918c273eabbdbbd800ee0dacbbf130a14c13c2e4cec861b06dd59e015bf94"


def cli(*args, refused=None):
    result = subprocess.run([PROGRAM, "--json", *args], check=False, capture_output=True, text=True, timeout=200)
    if refused:
        assert result.returncode == 1 and refused in result.stderr, (args, result.stderr, result.stdout)
        return
    if result.returncode:
        print(result.stdout[-900:], result.stderr[-400:], flush=True)
        subprocess.run([PROGRAM, "logs"], check=False, timeout=5)
        raise AssertionError(args)
    return json.loads(result.stdout)


def screen(name):
    ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(OUT / f"{name}.png")


def xdo(*args, required=True):
    # The splash can disappear while X11 enumerates the window tree. Retry
    # only that read, never keystrokes, activation or other window operations.
    deadline = time.monotonic() + 25
    for attempt in range(4):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(args)
        result = subprocess.run(["xdotool", *args], check=False, text=True, capture_output=True, timeout=remaining)
        if not result.returncode:
            return result.stdout.strip()
        if not required and result.returncode == 1 and not result.stderr:
            return ""
        vanished = (args[0] == "search" and result.returncode == 1 and "BadWindow" in result.stderr
                    and ("X_QueryTree" in result.stderr or "X_GetWindowAttributes" in result.stderr))
        if not vanished or attempt == 3:
            raise AssertionError((args, result.stderr))
        print("A window disappeared during X11 search. Reading the visible windows again.", flush=True)
        time.sleep(min(0.15, remaining))


def wait(test, seconds=16):
    deadline = time.monotonic() + seconds
    while not test():
        assert time.monotonic() < deadline, cli("status")
        time.sleep(0.15)


def converted(ext, content, target):
    source = HOME / f"会議資料 100% & テスト.{ext}"
    source.write_text(content)
    subprocess.run(["soffice", "--headless", "--convert-to", target, "--outdir", HOME, source],
                   check=True, capture_output=True, timeout=20)
    path = source.with_suffix("." + target)
    assert path.is_file()
    return path


def saved(path, member):
    try:
        with zipfile.ZipFile(path) as archive:
            data = archive.read(member)
            return b"WinHarborEdit" in data and b"LinuxOriginal" in data
    except (FileNotFoundError, zipfile.BadZipFile):
        return False


def writer_dialog(job):
    title = "^Welcome to LibreOffice!$"
    welcome = xdo("search", "--sync", "--onlyvisible", "--name", title)
    assert welcome.isdigit()
    time.sleep(0.6)
    cli("stop", job, refused="確認画面")
    assert xdo("search", "--onlyvisible", "--name", title) == welcome
    xdo("windowactivate", "--sync", welcome, "key", "--clearmodifiers", "Escape")
    wait(lambda: not xdo("search", "--onlyvisible", "--name", title, required=False))
    print("PASS Stop left the Windows first-run dialog unanswered", flush=True)


def dismiss_tip():
    title = "^今日のヒント"
    time.sleep(0.8)
    tip = xdo("search", "--onlyvisible", "--name", title, required=False)
    if tip:
        assert tip.isdigit()
        xdo("windowactivate", "--sync", tip, "key", "--clearmodifiers", "Return")
        wait(lambda: not xdo("search", "--onlyvisible", "--name", title, required=False))


def second_document(app, job, first, doc):
    another = HOME / "別の文書.docx"
    shutil.copyfile(doc, another)
    original = another.read_bytes()
    desktop_open(cli, app, another, "word")
    second = xdo("search", "--sync", "--onlyvisible", "--name", "^別の文書.*Writer$")
    dismiss_tip()
    assert second.isdigit() and second != first
    assert xdo("getwindowpid", second) == xdo("getwindowpid", first)
    cli("stop", job, refused="複数の文書")
    xdo("windowminimize", "--sync", second)
    xdo("windowactivate", "--sync", first)
    cli("stop", job, refused="複数の文書")
    xdo("windowactivate", "--sync", second, "key", "--clearmodifiers", "ctrl+w")
    wait(lambda: not xdo("search", "--onlyvisible", "--name", "^別の文書.*Writer$", required=False))
    assert another.read_bytes() == original
    print("PASS A second document, including when minimized, blocks closing the shared process", flush=True)


def edit(entry, doc, client, member):
    app = cli("app", "add", entry["path"], "--name", entry["name"])["id"]
    cli("app", "shortcut", app)
    job = cli("run", app, "--file", doc, "--detach")["id"]
    if client == "Writer":
        writer_dialog(job)
    title = "^会議資料.*LibreOffice " + client + "$"
    window = xdo("search", "--sync", "--onlyvisible", "--name", title)
    assert window.isdigit()
    dismiss_tip()
    cli("stop", job, "--force", "--yes", refused="LibreOffice")
    xdo("windowminimize", "--sync", window)
    subprocess.run([PROGRAM, "desktop", "--app", app], check=True, timeout=12)
    wait(lambda: xdo("getactivewindow") == window)
    keys = ["ctrl+End"] if client == "Writer" else ["ctrl+Home", "Right", "Right", "Right"]
    xdo("key", "--clearmodifiers", "--delay", "80", *keys)
    xdo("type", "--delay", "55", "WinHarborEdit")
    if client == "Calc":
        xdo("key", "Return")
    xdo("key", "--clearmodifiers", "ctrl+s")
    time.sleep(1)
    screen(client + "-save")
    cli("stop", job, refused="確認画面")
    assert not saved(doc, member)
    # Acknowledge the DOCX/XLSX format prompt only in this disposable test.
    xdo("key", "--clearmodifiers", "alt+e")
    wait(lambda: saved(doc, member))
    time.sleep(0.7)
    screen(client)
    print(f"PASS Windows {client} restored the original window, protected the save prompt "
          f"and edited the Linux {doc.suffix} file", flush=True)
    if client == "Writer":
        second_document(app, job, window, doc)
    cli("stop", job)
    wait(lambda: not cli("status"), 38)
    finished = next(item for item in cli("status", "--all") if item["id"] == job)
    assert finished["phase"] == "done" and finished["code"] == 0
    with zipfile.ZipFile(doc) as archive:
        assert archive.testzip() is None
    print(f"PASS Normal stop of {client} closed its document through the shared office host", flush=True)


def main():
    with MSI.open("rb") as source:
        assert hashlib.file_digest(source, "sha256").hexdigest() == CHECKSUM
    cli("install")
    installed = cli("open", MSI, "--wait-env", "--", "/qn", "/norestart")
    assert installed["phase"] == "done" and installed["code"] == 0
    apps = {Path(item["path"]).name: item for item in cli("app", "discover", "--menu")}
    for exe in ("swriter.exe", "scalc.exe", "sdraw.exe", "sbase.exe", "smath.exe", "simpress.exe"):
        assert apps[exe]["environment"] == installed["environment"]
    print("PASS LibreOffice 26.8.3 Windows MSI and automatic discovery of six components", flush=True)
    docx = converted("rtf", r"{\rtf1\ansi{\fonttbl\f0\fswiss Arial;}\f0\fs28 LinuxOriginal }", "docx")
    xlsx = converted("csv", "LinuxOriginal,21,22\nTrial,45,90\n", "xlsx")
    edit(apps["swriter.exe"], docx, "Writer", "word/document.xml")
    edit(apps["scalc.exe"], xlsx, "Calc", "xl/sharedStrings.xml")


if __name__ == "__main__":
    with desktop():
        try:
            main()
        except Exception:
            screen("failure")
            raise
