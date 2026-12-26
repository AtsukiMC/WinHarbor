"""Verify a real MSIX. Only the offline desktop tests run it, without network access."""

import hashlib
import os
import shutil
import subprocess
import sys
import time
import uuid
import zipfile
from pathlib import Path

ROOT = Path(os.environ["WINHARBOR_TEST_ROOT"])
assert ROOT in Path.home().parents and str(ROOT).startswith("/tmp/winharbor-qa.")
assert os.getuid() != 0
sys.path.insert(0, str(Path(__file__).resolve().parent))


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare():
    from gtk_flow import PROGRAM, check, cli

    from winharbor.packages import CLAUDE_MSIX

    source = Path(os.environ.get("CLAUDE_MSIX", ""))
    folder = Path(os.environ.get("COMPONENT_DIR", ""))
    if not source.is_file() or not folder.is_dir() or not os.environ.get("COMPONENT_DIR"):
        raise RuntimeError("Specify CLAUDE_MSIX and COMPONENT_DIR. See docs/TESTING.md.")
    assert checksum(source) == CLAUDE_MSIX.sha256, "Test requires the pinned official release"
    for component in ("signatures", "wine"):
        cli("component", "install", component, "--from-dir", folder)
    altered = Path.home() / "1 byte 変更.msix"
    shutil.copyfile(source, altered)
    with zipfile.ZipFile(altered) as archive:
        info = next(z for z in archive.infolist() if z.filename.casefold() == "app/claude.exe")
    with altered.open("r+b") as out:
        out.seek(info.header_offset + info.compress_size // 2)
        byte = out.read(1)[0]
        out.seek(-1, os.SEEK_CUR)
        out.write(bytes([byte ^ 1]))
    assert cli("package", "info", altered)["verified"] is False
    result = subprocess.run([PROGRAM, "package", "import", altered], check=False, timeout=155,
                            capture_output=True, text=True)
    check("Modified MSIX rejected before creating an environment or app",
          result.returncode != 0 and "MSIX の署名" in result.stderr and not cli("env", "list") and not cli("app", "list"))
    altered.unlink()
    cli("env", "prepare")
    return source


def setup_record(source, setup):
    """Recreate only the parent/elevated log correlation in this fresh test catalog."""
    from gtk_flow import app

    env = app.envs.create("セットアップのテスト")
    folder = app.envs.prefix(env, create=True) / "drive_c/users/test/Temp"
    folder.mkdir(parents=True)
    cached = folder / "Claude-100.msix"
    shutil.copyfile(source, cached)
    windows = r"C:\users\test\Temp\Claude-100.msix"
    key = uuid.uuid4().hex
    app.store.execute(
        "INSERT INTO jobs(id,environment,env_name,title,path,kind,started,ended,phase,code) "
        "VALUES (?,?,?,?,?,'exe',?,?,'failed',1)",
        key, env["id"], env["name"], "Claude Setup", str(setup), time.time(), time.time())
    app.store.paths.log(key).write_text(
        f"=== Claude Setup test ===\nDownloading MSIX to {windows}\nDownload complete: {cached.stat().st_size} bytes\n")
    (folder / "ClaudeSetup.log").write_text(
        f"Verifying Authenticode signature on {windows}\nMSIX signature is not valid (HRESULT: 0x800B0003)\n")
    assert "0x800B0003" in app.jobs.report(key)["message"]
    return cached


def exercise(source):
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
        page,
        shot,
        wait,
    )

    from winharbor.packages import CLAUDE_MSIX

    cached = source
    if os.environ.get("CLAUDE_SETUP"):
        setup = Path(os.environ["CLAUDE_SETUP"]).resolve(strict=True)
        cached = setup_record(source, setup)
        app.dialogs.open_path(str(setup))
        yield 450
        offer = dialog()
        shot("claude-recovery", offer)
        action = first(offer, Adw.ActionRow, "保存済みの Windows 版を使う")
        click(action, "選択")
        check("Real installer detected and cached package selected using synthetic history")
    else:
        app.dialogs.open_path(str(source))
    yield 350
    form = dialog()
    yield from wait(lambda: not form.spinner.get_spinning())
    check("No execution or registration during preview", not cli("app", "list"))
    shot("claude-preview", form)
    click(form, "検証して追加")
    yield from wait(lambda: not form.spinner.get_spinning(), 170)
    yield 450
    if form.message.get_visible():
        raise AssertionError(form.message.get_text())
    shot("claude-verified", form)
    item, = cli("app", "list")
    default = cli("env", "default")
    exe = Path(item["path"])
    check("Verified real MSIX registered in the prepared shared Wine 11 environment",
          item["name"] == "Claude" and exe.is_file() and item["environment"] == default["id"]
          and CLAUDE_MSIX.sha256 in exe.parts and default["version"].startswith("11.0"))
    check("Only the installer test record and environment initialization are in history",
          not any(j["path"] == str(exe) for j in cli("status", "--all")))
    check("Input unchanged", checksum(cached) == checksum(source) == CLAUDE_MSIX.sha256)
    from winharbor.claude_links import PAYLOAD_HASH, _payload_hash
    check("Login integrity pin matches every signed app resource", _payload_hash(exe.parent) == PAYLOAD_HASH)
    config = Path.home() / ".config/mimeapps.list"
    original = config.read_bytes() if config.exists() else None
    yield from wait(lambda: any(isinstance(w, Gtk.Label) and w.get_text() == "claude://"
                                for w in children(form)), 5)
    click(form, "ログイン設定")
    consent = dialog()
    check("Adding Claude does not set a default automatically",
          consent.get_title() == "Claude のログイン" and not cli("claude-links")["configured"])
    consent.close()
    form.close()
    app.refresh()
    yield 2300
    shot("claude-home")
    click(first(app.body, Adw.ActionRow, item["name"]), "アプリ設定")
    settings = dialog()
    yield from wait(lambda: any(isinstance(w, Gtk.Label) and w.get_text() == "claude://"
                                for w in children(settings)))
    click(settings, "ログイン設定")
    consent = dialog()
    check("App settings opens the login confirmation", consent.get_title() == "Claude のログイン")
    yield 350
    shot("claude-consent", consent)
    check("Opening the sign-in settings makes no changes", not cli("claude-links")["enabled"])
    click(consent, "設定する")
    yield from wait(lambda: not consent.spinner.get_spinning(), 40)
    if consent.message.get_visible():
        raise AssertionError(consent.message.get_text())
    state = cli("claude-links")
    check("GUI opt-in enables temporary routing, leaves previous choice untouched while idle",
          state["enabled"] and state["automatic"] and not state["active"]
          and (config.read_bytes() if config.exists() else None) == original)
    yield 300
    shot("claude-enabled", consent)
    consent.close()
    settings.close()
    page("設定")
    yield 500
    shot("claude-settings")
    click(app.body, "ログイン設定")
    disable = dialog()

    def ready():
        return any(isinstance(w, Gtk.Label) and "次の起動" in w.get_text() for w in children(disable))

    yield from wait(ready)
    click(disable, "もう一度確認")
    yield from wait(ready)
    check("Rechecking the idle login status never activates the handler", not cli("claude-links")["active"])
    yield 300
    shot("claude-status", disable)
    click(disable, "解除する")
    yield from wait(lambda: not disable.get_visible() or disable.message.get_visible())
    check("GUI opt-out restores all user defaults exactly",
          not cli("claude-links")["configured"] and (config.read_bytes() if config.exists() else None) == original)
    page("アプリ")
    if os.environ.get("CLAUDE_SETUP"):
        app.dialogs.open_path(str(setup))
        yield 350
        offer = dialog()
        shot("claude-installed", offer)
        click(first(offer, Adw.ActionRow, "登録済みの Windows 版を開く"), "選択")
        yield 350
        confirm = dialog()
        check("Reopening Setup leads to the registered app confirmation without a new download or launch",
              confirm.submit_button.get_label() == "起動"
              and not any(j["path"] == str(exe) for j in cli("status", "--all")))
        confirm.close()
        result = subprocess.run([PROGRAM, "open", setup], check=False, capture_output=True, timeout=15, text=True)
        check("CLI offers the existing registration by its ID", result.returncode != 0
              and f'winharbor run {item["id"]}' in result.stderr)
        cli("app", "remove", item["id"])
        check("Removing the app registration preserves the signed files", exe.exists() and not cli("app", "list"))
        app.dialogs.open_path(str(setup))
        yield 350
        recover = dialog()
        click(first(recover, Adw.ActionRow, "Windows 版を一覧に戻して開く"), "選択")
        yield from wait(lambda: not recover.get_visible(), 30)
        launch = dialog()
        yield from wait(lambda: not launch.spinner.get_spinning())
        yield 450
        shot("claude-auto", launch)
        restored, = cli("app", "list")
        check("Restore uses the verified local payload, same environment and recommended startup options",
              restored["path"] == str(exe) and restored["environment"] == item["environment"]
              and restored["args"] == item["args"])
        check("First launch offers one-step browser handoff without changing preferences",
              launch.submit_button.get_label() == "連携して起動" and not cli("claude-links")["configured"]
              and not any(j["path"] == str(exe) for j in cli("status", "--all")))
        launch.close()
        cli("app", "remove", restored["id"])
        cli("install", "--open-with", "--quick-open")
        app.dialogs.open_path(str(exe), quick=True)
        form = dialog()
        yield from wait(lambda: not form.get_visible(), 30)
        consent = dialog()
        yield from wait(lambda: not consent.spinner.get_spinning())
        restored, = cli("app", "list")
        check("Opening the remaining Claude EXE recovers the package settings and offers browser return",
              restored["args"] == item["args"] and restored["environment"] == item["environment"]
              and consent.submit_button.get_label() == "連携して起動" and not cli("claude-links")["configured"])
        consent.close()


def main():
    import gtk_flow
    source = prepare()
    result = gtk_flow.main(lambda: exercise(source))
    modes = {"--offline-browser": "links", "--offline-portal": "portal", "--offline-tray": "tray"}
    if not result and len(sys.argv) == 2 and sys.argv[1] in modes:
        (ROOT / "verified-for-browser").touch(exist_ok=False)
        subprocess.run(["sh", "tools/offline.sh", modes[sys.argv[1]], Path.home()], check=True, timeout=450)
    return result


if __name__ == "__main__":
    sys.exit(main())
