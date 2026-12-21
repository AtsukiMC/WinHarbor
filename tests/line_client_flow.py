"""Recognize the tested installed LINE binaries without starting them or using a personal account."""

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

assert os.getuid() and Path.home() == Path("/tmp/winharbor-qa.offline/home")
assert {line.partition(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()
        if ":" in line} == {"lo"}
sys.path.insert(0, str(Path(__file__).resolve().parent))
from gtk_flow import (
    PROGRAM,
    Adw,
    Gtk,
    app,
    check,
    children,
    cli,
    click,
    dialog,
    first,
    main,
    shot,
    wait,
)

from winharbor import diagnostics, line_setup


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def problem_visible():
    return any(isinstance(item, Adw.ActionRow) and item.get_title() == "LINE"
               and item.get_subtitle() == line_setup.ISSUE_TITLE for item in children(app.app_rows))


def assert_advice(*args):
    proc = subprocess.run([PROGRAM, *args], check=False, capture_output=True, text=True, timeout=10)
    assert proc.returncode != 0 and line_setup.CLIENT_HINT in proc.stderr, (args, proc.stderr)


def workflow():
    cli("env", "prepare")
    key = cli("env", "default")["id"]
    prefix = Path(cli("env", "path", key))
    launcher = line_setup.launcher(prefix)
    client = launcher.parent / line_setup.VERSION / "LINE.exe"
    client.parent.mkdir(parents=True)
    shutil.copyfile("/inputs/LINE.exe", client)
    shutil.copyfile("/inputs/LineLauncher.exe", launcher)
    full = Path("/inputs/LineInst.exe")
    small = Path.home() / "LineInst (1).exe"
    shutil.copyfile("/inputs/bootstrap.exe", small)
    library = prefix / "drive_c/windows/system32/crypt32.dll"
    snapshot = {p: sha(p) for p in (library, small, full, launcher, client)}
    check("Verified both setup files and client combination in an isolated Wine drive",
          snapshot[small] == line_setup.BOOTSTRAP_SHA256 and snapshot[full] == line_setup.FULL.sha256
          and line_setup.client_issue(prefix))
    before = cli("status", "--all")
    check("Completed setup and a client compatibility failure can coexist",
          diagnostics.explain("", failed=False, prefix=prefix, path=full, code=0, fingerprint=snapshot[full])
          == line_setup.CLIENT_HINT)
    app.refresh()
    yield from wait(problem_visible)
    yield 500
    shot("line-apps")
    app.window.set_default_size(390, 640)
    yield from wait(lambda: app.split.get_collapsed())
    yield 450
    shot("line-apps-narrow")
    click(first(app.app_rows, Adw.ActionRow, "LINE"), "原因を確認")
    prompt = dialog()
    yield 300
    shot("line-issue", prompt)
    check("The problem is identified before showing technical details",
          any(isinstance(item, Gtk.Label) and "Wine 側のファイルに署名がない" in item.get_text()
              for item in children(prompt)) and not first(prompt, Gtk.Expander).get_expanded())
    first(prompt, Gtk.Expander).set_expanded(True)
    check("The first action explains the signature problem without running LINE",
          any(isinstance(item, Gtk.Label) and item.get_text() == line_setup.CLIENT_HINT
              for item in children(prompt)) and not cli("app", "list"))
    prompt.close()
    for target in (launcher, client, small, full):
        app.dialogs.open_path(target, quick=True)
        prompt = dialog()
        check(f"Quick open shows the compatibility issue for {target.name}",
              prompt.get_title() == "Windows 版 LINE" and prompt.submit_button is None)
        prompt.close()
        assert_advice("open", target)
    assert_advice("package", "line", "--from-dir", "/inputs")
    check("No installer or browser started, no user data created", cli("status", "--all") == before
          and not cli("app", "list") and not line_setup.cache_folder(app.store))
    click(first(app.app_rows, Adw.ActionRow, "LINE"), "アプリの詳細")
    form = dialog()
    first(form, Adw.SwitchRow, "Linux のアプリメニューにも表示").set_active(True)
    click(form, "登録")
    yield from wait(lambda: not form.get_visible() and problem_visible())
    record, = cli("app", "list")
    assert_advice("run", record["id"])
    entry, = (Path.home() / ".local/share/applications").glob("*.App*.desktop")
    subprocess.run(["desktop-file-validate", entry], check=True, timeout=5)
    icon = Path(next(line[5:] for line in entry.read_text().splitlines() if line.startswith("Icon=")))
    check("Opt-in desktop shortcut contains the application icon but no executable path or trust grant",
          icon.read_bytes().startswith(b"\x89PNG\r\n\x1a\n") and not record["trusted"]
          and str(launcher) not in entry.read_text() and "MimeType=" not in entry.read_text())
    cli("app", "edit", record["id"], "--trust")
    with subprocess.Popen([PROGRAM, "desktop", "--app", record["id"]]) as handler:
        def prompt_window():
            result = subprocess.run(["xdotool", "search", "--all", "--onlyvisible", "--pid", str(handler.pid),
                                     "--name", "^Windows 版 LINE$"], check=False, timeout=4,
                                    capture_output=True, text=True)
            return result.stdout.splitlines()

        try:
            yield from wait(prompt_window, 12)
            xid = prompt_window()[-1]
            check("Trusted desktop shortcuts still stop at the known compatibility issue",
                  cli("status", "--all") == before)
            subprocess.run(["xdotool", "windowfocus", "--sync", xid, "key", "Escape"], check=True, timeout=6)
            yield from wait(lambda: handler.poll() is not None, 8)
            assert handler.returncode == 0
        finally:
            if handler.poll() is None:
                handler.terminate()
                handler.wait(timeout=5)
    cli("app", "remove", record["id"])
    yield from wait(lambda: not problem_visible())
    check("Removing the shortcut leaves the client files and DLL intact", not icon.exists() and not entry.exists()
          and all(sha(path) == value for path, value in snapshot.items()) and cli("status", "--all") == before)


if __name__ == "__main__":
    sys.exit(main(workflow))
