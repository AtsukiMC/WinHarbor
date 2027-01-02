"""Edit a real Linux file in Wine Notepad via the same action as a drop."""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gtk_flow import (
    Adw,
    Gtk,
    app,
    check,
    check_width,
    children,
    cli,
    click,
    dialog,
    first,
    main,
    page,
    press_shortcut,
    select_action,
    shot,
    wait,
)

from winharbor.widgets import Gdk, Gio


def visible(title):
    return any(isinstance(w, Adw.ActionRow) and w.get_title() == title for w in children(app.body))


def append_text(xid, value):
    subprocess.run(["xdotool", "windowfocus", "--sync", xid, "key", "--clearmodifiers", "ctrl+End",
                    "type", "--delay", "30", value], check=True, timeout=6)
    subprocess.run(["xdotool", "key", "--clearmodifiers", "ctrl+s"], check=True, timeout=5)


def pinned_document(shortcut, shared, document, window):
    project = shared / "原稿: 2026"
    plain = project / "資料" / document.name
    spaced = project / "資料　" / document.name
    original = document.read_bytes()
    for item in (plain, spaced):
        item.parent.mkdir(parents=True)
        item.write_bytes(original)
    pinned = cli("folders", "pin", project)
    address = cli("folders", "path", spaced.parent)
    check("Pasting a path preserves a final ideographic space",
          address == pinned["windows"] + "資料　" and cli("folders", "locate", address) == str(spaced.parent))
    subprocess.run(["gio", "launch", shortcut, spaced], check=True, timeout=5)
    yield from wait(window, 40)
    append_text(window()[-1], "Pinned")
    yield from wait(lambda: "Pinned".encode("utf-16le") in spaced.read_bytes(), 8)
    check("GIO and Wine Notepad edited only the selected file under a pinned Linux name containing a colon",
          spaced.read_bytes().decode("utf-16").strip() == original.decode("utf-16").strip() + "Pinned"
          and plain.read_bytes() == original and document.read_bytes() == original)
    yield from wait(lambda: first(app.body, Adw.ActionRow, "メモ帳").get_subtitle() == "実行中")
    click(first(app.body, Adw.ActionRow, "メモ帳"), "停止")
    yield from wait(lambda: not app.jobs.list(active=True))
    cli("folders", "unpin", pinned["letter"])


def offline_pin(project):
    """Only the minus button may offer to remove a folder that is not connected."""
    def pinned_row():
        return first(app.body, Adw.ActionRow, project.name)

    cli("folders", "pin", project)
    app.refresh()
    yield from wait(lambda: visible(project.name))
    with patch.object(app.folders, "_open") as opened, patch.object(app.folders, "_unpin") as removed:
        pinned_row().activate()
        yield 600  # GTK clicks the row's default button after a short delay.
        check("Activating an available folder opens it", opened.call_count == 1 and not removed.called)
    offline = project.rename(project.with_name(project.name + " offline"))
    app.refresh()
    yield from wait(lambda: visible(project.name) and "接続されていません" in pinned_row().get_subtitle())
    with patch.object(app.folders, "_open") as opened, patch.object(app.folders, "_unpin") as removed:
        pinned_row().activate()
        yield 600
        check("Activating an unavailable folder does nothing", not opened.called and not removed.called)
    click(pinned_row(), "一覧から外す")
    prompt = dialog()
    assert prompt.get_title() == "よく使うフォルダーから外す"
    click(prompt, "キャンセル")
    check("Cancelling the minus button keeps an unavailable folder in the list",
          any(item.get("letter") for item in cli("folders", "list")))
    offline.rename(project)
    app.refresh()
    yield from wait(lambda: visible(project.name) and "接続されていません" not in pinned_row().get_subtitle())
    letter, = (item["letter"] for item in cli("folders", "list") if item.get("letter"))
    cli("folders", "unpin", letter)


def workflow():
    home = Path.home()
    shared = home / "資料 & テスト 100%"
    shared.mkdir()
    config = Path(os.environ["XDG_CONFIG_HOME"]) / "user-dirs.dirs"
    config.write_text('XDG_DOCUMENTS_DIR="$HOME/資料 & テスト 100%"\n')
    document = shared / "日本語の 文書 & $.txt"
    document.write_bytes(b"\xff\xfe" + "Linux で作成 ".encode("utf-16le"))
    page("フォルダー")
    check("Copy actions wait for an available drive", app.folders.location is None and
          not any(isinstance(w, Gtk.Label) and "パスをコピー" in w.get_text() for w in children(app.actions)))
    cli("env", "prepare")
    env = cli("env", "default")
    prefix = Path(cli("env", "path", env["id"]))
    note = cli("app", "add", prefix / "drive_c/windows/system32/notepad.exe", "--name", "メモ帳", "-e", env["id"])
    app.refresh()
    yield from wait(lambda: visible("ホーム") and visible("C ドライブ"))
    check("File and folder copy actions appear without leaving the page after preparation",
          {w.get_text() for w in children(app.actions) if isinstance(w, Gtk.Label)}
          >= {"ファイルのパスをコピー", "フォルダーのパスをコピー"})
    click(app.body, "表示する")
    form = dialog()
    click(form, "表示する")
    yield from wait(lambda: not form.get_visible() and visible("ホームを H ドライブに表示中"))
    check("Explicit H drive is a link to the original home, never a copy",
          (prefix / "dosdevices/h:").resolve() == home)
    app.window.present()
    subprocess.run(["xdotool", "mousemove", "12", "650"], check=True, timeout=3)
    yield 2450
    check("Folder names are rendered literally, including ampersands",
          any(isinstance(w, Gtk.Label) and "資料 & テスト" in w.get_text() for w in children(app.body)))
    shot("folders")
    click(first(app.body, Adw.ActionRow, "ホーム"), "Windows のパスをコピー")
    copied = []
    app.window.get_clipboard().read_text_async(None, lambda source, result: copied.append(source.read_text_finish(result)))
    yield from wait(lambda: bool(copied))
    check("The folder page copied the real Windows path", copied == ["H:\\"])
    path = cli("folders", "path", document)
    check("Linux file has a usable path in the selected prefix",
          path.startswith(("C:\\users\\", "H:\\")) and path.endswith(document.name))
    check("A Windows path copied from an app resolves to the same Linux document",
          cli("folders", "locate", '"' + path + '"') == str(document))
    page("アプリ")
    press_shortcut("ctrl+l")
    yield from wait(lambda: app.heading.get_title() == "フォルダー")
    field = app.folders.location
    field.set_text(path)
    field.set_position(6)
    app.refresh()
    yield from wait(lambda: visible("ホーム"))
    check("Refreshing the folder list keeps the path, focus and cursor during typing",
          app.folders.location is field and field.get_text() == path and field.get_position() == 6
          and (app.window.get_focus() == field or app.window.get_focus().is_ancestor(field)))
    app.window.set_default_size(340, 360)
    yield 500
    check_width("Folders with a prepared environment")
    yield from select_action("更新")
    yield from wait(lambda: visible("ホーム"))
    check("A compact menu refresh keeps the path and cursor",
          app.folders.location is field and field.get_text() == path and field.get_position() == 6)
    app.window.set_default_size(1024, 680)
    yield 500
    click(app.body, "場所を開く")

    def folder_open():
        return subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "資料 & テスト"],
                              check=False, capture_output=True, timeout=4).returncode == 0

    yield from wait(folder_open, 15)
    check("Ctrl+L and the pasted Windows file path revealed its folder, without launching another program",
          not app.jobs.list(active=True))
    # Focus first. Sending key-up to a window destroyed on key-down is a BadWindow.
    subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "資料 & テスト",
                    "windowfocus", "--sync"], check=True, timeout=5)
    subprocess.run(["xdotool", "key", "--clearmodifiers", "ctrl+w"], check=True, timeout=5)
    yield from wait(lambda: not folder_open(), 10)
    app.window.present()
    page("アプリ")
    yield from wait(lambda: visible("メモ帳"))
    selected = first(app.body, Adw.ActionRow, "メモ帳")
    drop = next(c for c in selected.observe_controllers() if isinstance(c, Gtk.DropTarget))
    selection = Gdk.FileList.new_from_list([Gio.File.new_for_path(str(document))])
    assert app.open_drop(app.drop_target, selection, 0.0, 0.0)
    choice = dialog()
    yield from wait(lambda: not choice.spinner.get_spinning() and not choice.status.get_visible())
    click(first(choice, Adw.ActionRow, "メモ帳"), "選択")
    approval = dialog()
    yield from wait(lambda: approval.submit_button is not None)
    check("Opening a Linux document on the manager asks before sending it to a program",
          str(document) in [w.get_text() for w in children(approval) if isinstance(w, Gtk.Label)])
    approval.close()
    check("Cancelling leaves the Linux document untouched and no editor running",
          not app.jobs.list(active=True) and document.read_bytes().decode("utf-16") == "Linux で作成 ")
    assert drop.emit("drop", selection, 0.0, 0.0)
    form = dialog()
    yield from wait(lambda: form.submit_button is not None)
    click(form, "開く")

    def window():
        return subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "日本語の 文書"],
                              check=False, capture_output=True, text=True, timeout=3).stdout.splitlines()

    yield from wait(window, 40)
    yield from wait(lambda: not form.get_visible())
    xid = window()[-1]
    append_text(xid, "WineNotepad")
    yield from wait(lambda: "WineNotepad".encode("utf-16le") in document.read_bytes(), 8)
    check("Wine Notepad saved an edit back to the original Linux file with Japanese, spaces and symbols",
          document.read_bytes().decode("utf-16").strip() == "Linux で作成 WineNotepad")
    app.window.present()
    yield 400
    shot("running-editor")
    click(first(app.body, Adw.ActionRow, "メモ帳"), "停止")
    yield 100
    yield from wait(lambda: not app.jobs.list(active=True))
    check("GUI stop closed the editor normally and left no active job", cli("status", "--all")[0]["code"] == 0)
    defaults = config.with_name("mimeapps.list")
    baseline = b"[Default Applications]\ntext/plain=already-selected.desktop;\n"
    defaults.write_bytes(baseline)
    click(first(app.body, Adw.ActionRow, "メモ帳"), "アプリ設定")
    form = dialog()
    enable = first(form, Adw.SwitchRow, "Linux のアプリメニューに表示")
    types = first(form, Adw.ActionRow, "「別のアプリケーションで開く」")
    check("Document types are opt-in and follow the app menu switch",
          not types.get_visible() and not enable.get_active())
    enable.set_active(True)
    assert types.get_visible() and types.get_subtitle() == "追加しない"
    click(types, "ファイルの種類を選ぶ")
    selection = dialog()
    assert selection != form and selection.get_title() == "ファイルの種類"
    batch = first(selection, Adw.SwitchRow, "複数のファイルをまとめて開く")
    assert not batch.get_active() and not batch.get_sensitive()
    text_choice = first(first(selection, Adw.ActionRow, "テキストと Markdown"), Gtk.CheckButton)
    assert not text_choice.get_active()
    text_choice.set_active(True)
    assert batch.get_sensitive()
    yield 300
    shot("document-types", selection)
    click(selection, "選択")
    yield from wait(lambda: not selection.get_visible())
    check("Saving the text category does not enable batch mode or other file types",
          types.get_subtitle() == "テキストと Markdown")
    yield 350
    shot("open-with-documents", form)
    first(form, Gtk.Expander).set_expanded(True)
    first(form, Adw.SwitchRow, "ファイルを開くときの確認を省略").set_active(True)
    click(form, "保存")
    yield from wait(lambda: not form.get_visible())
    entries = Path(os.environ["XDG_DATA_HOME"]) / "applications"
    shortcut, = entries.glob("*.App" + note["id"] + ".desktop")
    subprocess.run(["desktop-file-validate", shortcut], check=True, timeout=5)

    def available():
        return {item.get_id() for item in Gio.AppInfo.get_all_for_type("text/plain")}

    yield from wait(lambda: shortcut.name in available(), 10)
    check("GIO lists the editor for text and preserves the previous default",
          defaults.read_bytes() == baseline and shortcut.name in available())
    subprocess.run(["gio", "launch", shortcut, document], check=True, timeout=5)
    yield from wait(window, 40)
    xid = window()[-1]
    wm_class = subprocess.check_output(["xprop", "-id", xid, "WM_CLASS"], text=True, timeout=5)
    hint = Gio.DesktopAppInfo.new_from_filename(str(shortcut)).get_startup_wm_class()
    check("Desktop menu matches the WM_CLASS of the real editor window",
          hint == "notepad.exe" and wm_class.strip().endswith(f'"{hint}"'))
    append_text(xid, "Desktop")
    yield from wait(lambda: "Desktop".encode("utf-16le") in document.read_bytes(), 8)
    check("GIO opened a real Linux file in Wine Notepad for a second in-place edit",
          document.read_bytes().decode("utf-16").strip() == "Linux で作成 WineNotepadDesktop")
    yield from wait(lambda: first(app.body, Adw.ActionRow, "メモ帳").get_subtitle() == "実行中")
    click(first(app.body, Adw.ActionRow, "メモ帳"), "停止")
    yield from wait(lambda: not app.jobs.list(active=True))
    yield from pinned_document(shortcut, shared, document, window)
    cli("app", "shortcut", note["id"], "--remove")
    yield from wait(lambda: shortcut.name not in available(), 10)
    check("Removing the shortcut keeps the original file and the user's default",
          not shortcut.exists() and document.is_file() and defaults.read_bytes() == baseline)
    page("フォルダー")
    yield from wait(lambda: visible("ホームを H ドライブに表示中"))
    click(app.body, "解除")
    form = dialog()
    click(form, "解除")
    yield from wait(lambda: not form.get_visible())
    check("Unlinking H: left the edited original intact", not (prefix / "dosdevices/h:").is_symlink()
          and "WineNotepad" in document.read_bytes().decode("utf-16"))
    page("設定")
    click(app.body, "文字と表示を開く")
    form = dialog()
    yield from wait(lambda: form.submit_button is not None)
    first(form, Adw.ComboRow, "表示サイズ").set_selected(1)
    first(form, Adw.ComboRow, "文字の輪郭").set_selected(1)
    yield 250
    shot("typography", form)
    click(form, "保存")
    yield from wait(lambda: not form.get_visible())
    settings = cli("env", "fonts", env["id"])
    check("Settings changed the shared prefix and filled missing Japanese aliases",
          settings["scale"] == 125 and settings["render"] == "lcd" and settings["missing"] == 0)
    click(app.body, "文字と表示を開く")
    form = dialog()
    yield from wait(lambda: form.submit_button is not None)
    click(form, "サイズと輪郭を元に戻す")
    yield from wait(lambda: not form.get_visible())
    check("Display reset changes only the selected environment", cli("env", "fonts", env["id"])["scale"] == 100)
    capture = shared / "引数.exe"
    shutil.copyfile("build/fixtures/arguments.exe", capture)
    recorder = cli("app", "add", capture, "-e", note["environment"])
    cli("run", recorder["id"], "--file", document, "--file", shared, "--wait-env")
    argv = (prefix / "drive_c/arguments.bin").read_bytes().decode("utf-16le").split("\0")
    check("Real Windows argv agrees with the CLI and saved settings are untouched",
          argv == ["", cli("folders", "path", document), cli("folders", "path", shared), ""])

    project = shared / "共同作業 & $ メモ"
    project.mkdir()
    original = project / document.name
    original.write_bytes(document.read_bytes())
    page("フォルダー")
    yield from wait(lambda: visible("ホーム"))
    folder_list = Gdk.FileList.new_from_list([Gio.File.new_for_path(str(project))])
    assert app.open_drop(app.drop_target, folder_list, 0, 0)
    confirm = dialog()
    assert confirm.get_title() == "フォルダーを追加"
    click(confirm, "キャンセル")
    check("Cancelling a folder drop leaves the drive list unchanged",
          not any(item.get("letter") for item in cli("folders", "list")))
    assert app.open_drop(app.drop_target, folder_list, 0, 0)
    confirm = dialog()
    click(confirm, "追加")
    yield from wait(lambda: not confirm.get_visible() and visible(project.name))
    pinned, = (item for item in cli("folders", "list") if item.get("letter"))
    address = pinned["windows"] + original.name
    check("The selected project has a short path without enabling a home drive",
          cli("folders", "path", original) == address and cli("folders", "locate", address) == str(original)
          and not (prefix / "dosdevices/h:").is_symlink())
    yield 350
    shot("pinned-folder")
    cli("run", recorder["id"], "--file", original, "--wait-env")
    argv = (prefix / "drive_c/arguments.bin").read_bytes().decode("utf-16le").split("\0")
    check("Windows actually receives the short drive path", argv == ["", address, ""])
    job = cli("run", note["id"], "--file", original, "--detach")
    yield from wait(window, 45)
    yield 650
    append_text(window()[-1], "Project")
    yield from wait(lambda: "Project".encode("utf-16le") in original.read_bytes(), 10)
    cli("stop", job["id"])
    yield from wait(lambda: not app.jobs.list(active=True))
    app.window.present()
    click(first(app.body, Adw.ActionRow, project.name), "一覧から外す")
    click(dialog(), "外す")
    yield from wait(lambda: not visible(project.name) and not (prefix / "dosdevices/p:").is_symlink())
    check("Wine edited the real Linux file through the project drive and unpin preserved both originals",
          original.read_bytes().decode("utf-16").strip() == "Linux で作成 WineNotepadDesktopProject"
          and document.read_bytes().decode("utf-16").strip() == "Linux で作成 WineNotepadDesktop"
          and defaults.read_bytes() == baseline)
    added = cli("folders", "pin", project)
    assert added["path"] == str(project) and added["available"]
    cli("folders", "unpin", added["letter"] + ":")
    check("CLI and GTK agree on adding and removing a folder",
          not any(item.get("letter") for item in cli("folders", "list")) and original.is_file())
    yield from offline_pin(project)


if __name__ == "__main__":
    sys.exit(main(workflow))
