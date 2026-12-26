"""Exercise the GTK document-first workflow with a local argument recorder, not a third-party app."""

import os
import shutil
import sys
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(os.environ["WINHARBOR_TEST_ROOT"])
HOME = Path.home()
assert ROOT in HOME.parents and str(ROOT).startswith("/tmp/winharbor-qa.") and os.getuid()
DOWNLOAD = HOME / "入手 アプリ"
DOWNLOAD.mkdir()
(HOME / ".config/user-dirs.dirs").write_text('XDG_DOWNLOAD_DIR="$HOME/入手 アプリ"\n')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gtk_flow import (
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
    page,
    pick_from_gtk,
    shot,
    wait,
)

from winharbor import documents, downloads
from winharbor.widgets import Gdk, Gio

OFFER = "「別のアプリケーションで開く」に追加"
MENU = "Linux のアプリメニューにも追加"
PROBE = Path("build/fixtures/arguments.exe")


def rows(widget):
    return [item.get_title() for item in children(widget) if isinstance(item, Adw.ActionRow)]


def unlisted_download(document):
    path = DOWNLOAD / "原稿メモ.exe"
    shutil.copyfile(PROBE, path)
    app.refresh()
    yield from wait(lambda: not app.scanning and path.stem in rows(app.body))
    suggestion = first(app.body, Adw.ActionRow, path.stem)
    assert ".txt" not in suggestion.get_subtitle()
    target = next(c for c in suggestion.observe_controllers() if isinstance(c, Gtk.DropTarget))
    files = Gdk.FileList.new_from_list([Gio.File.new_for_path(str(document))])
    assert target.emit("drop", files, 0.0, 0.0)
    form = dialog()
    check("An unlisted EXE accepts an explicit drop only after review, with no preselected permissions",
          form.info.path == str(path) and form.pending.checked_paths() == [str(document)]
          and not form.menu.files.get_active() and not form.trust.get_active()
          and not cli("app", "list") and not cli("env", "list") and not cli("status", "--all"))
    click(form, "キャンセル")
    path.unlink()


def install_for_image(capture):
    # This program has no built-in file type hints. Its MSI declares supported
    # types in the Wine registry and installs the argument recorder as its EXE.
    photo = HOME / "写真 100% & 日本語.png"
    shutil.copyfile("docs/images/welcome.png", photo)
    installer = HOME / "画像ビューアー.msi"
    shutil.copyfile("build/fixtures/paths.msi", installer)
    key = cli("env", "default")["id"]
    cli("app", "add", installer, "-e", key, "--args", '["/qn"]')
    capture.unlink()
    app.dialogs.add_for_document(installer, documents.Selection.capture(photo))
    setup = dialog()
    assert not setup.menu
    click(setup, "インストール")
    yield from wait(lambda: "Photo Viewer" in rows(setup) or setup.message.get_visible(), 90)
    assert not setup.message.get_visible(), setup.message.get_text()
    check("The MSI ran on its own, without launching the installed program or receiving the file",
          not capture.exists() and not any(a["name"] == "Photo Viewer" for a in cli("app", "list")))
    yield from wait(lambda: not app.jobs.list(active=True))
    app.refresh()
    yield from wait(lambda: not app.scanning and "Photo Viewer" in rows(app.body))
    viewer = first(app.body, Adw.ActionRow, "Photo Viewer")
    check("Wine SupportedTypes makes an unknown image viewer eligible for a native shortcut",
          any(isinstance(w, Gtk.Label) and w.get_label() == "開くファイルの種類…" for w in children(viewer)))
    # Use the retry path in case an installer creates shortcuts after its parent exits.
    tools = next(w for w in children(setup) if isinstance(w, Gtk.Expander)
                 and w.get_label() == "目的のアプリが見つからないとき")
    assert tools.get_expanded()
    click(tools, "以前に入れたアプリも探す")
    search = dialog()
    yield from wait(lambda: "Photo Viewer" in rows(search))
    click(first(search, Adw.ActionRow, "Photo Viewer"), "選択")
    confirm = dialog()
    yield from wait(lambda: confirm.submit_button is not None)
    first(confirm, Adw.SwitchRow, OFFER).set_active(True)
    click(confirm, "開く")
    yield from wait(lambda: capture.exists() and not app.jobs.list(active=True))
    check("Installer rescan keeps the original document until the user chooses the program",
          capture.read_bytes().decode("utf-16le").split("\0") == ["", cli("folders", "path", photo), ""])


def workflow():
    defaults = HOME / ".config/mimeapps.list"
    original = b"[Default Applications]\ntext/plain=fixture.editor.desktop;\n"
    defaults.write_bytes(original)
    page("アプリ")
    package = DOWNLOAD / "npp.8.9.9.1.portable.x64.zip"
    with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_DEFLATED) as data:
        data.write(PROBE, "notepad++.exe")
        data.write(PROBE, "updater/GUP.exe")
    shutil.copyfile(PROBE, DOWNLOAD / "sakura.exe")
    app.refresh()
    yield from wait(lambda: "Notepad++" in rows(app.body) and "サクラエディタ" in rows(app.body))
    check("XDG downloads are separate suggestions before a prefix or app exists",
          not cli("env", "list") and not cli("app", "list") and not cli("status", "--all"))
    yield 250
    shot("downloads")
    click(first(app.body, Adw.ActionRow, "サクラエディタ"), "追加…")
    form = dialog()
    offer = first(form, Adw.SwitchRow, OFFER)
    assert not offer.get_active() and ".txt" in offer.get_subtitle()
    offer.set_active(True)
    assert first(form, Adw.SwitchRow, MENU).get_active()
    offer.set_active(False)
    assert not first(form, Adw.SwitchRow, MENU).get_active()
    click(form, "キャンセル")
    check("EXE suggestion cancelled without changing a preference or registering an app",
          not cli("app", "list") and not cli("env", "list") and defaults.read_bytes() == original)

    first_doc = HOME / "- Linux & 日本語 100%.txt"
    second_doc = HOME / "次の 文書.TXT"
    first_doc.write_text("初稿")
    second_doc.write_text("第二稿")
    yield from unlisted_download(first_doc)
    page("設定")
    first(app.body, Adw.SwitchRow, "ダウンロードしたアプリを表示").set_active(False)
    with patch("winharbor.downloads._recent", wraps=downloads._recent) as scan:
        page("アプリ")
        yield from wait(lambda: not app.scanning)
        app.open_selection(first_doc)
        chooser = dialog()
        yield from wait(lambda: not chooser.busy_box.get_visible() and not chooser.status.get_visible())
        check("Disabling downloads prevents directory access from both the library and the picker",
              not downloads.enabled(app.store) and not app.downloads and not rows(chooser) and not scan.called)
    manual = HOME / "エディターの別名.zip"
    shutil.copyfile(package, manual)
    yield from pick_from_gtk(manual, chooser, "この PC から選ぶ…", "ZIP からアプリを追加")
    form = dialog()
    yield from wait(lambda: form.submit_button is not None)
    assert not form.member and not form.submit_button.get_sensitive() and not chooser.get_visible()
    first(first(form, Adw.ActionRow, "notepad++.exe"), Gtk.CheckButton).set_active(True)
    assert ".txt" in first(form, Adw.SwitchRow, OFFER).get_subtitle()
    check("A manually chosen ZIP remembers the document without auto-selecting an executable",
          form.pending.checked_paths() == [str(first_doc)])
    click(form, "キャンセル")
    page("設定")
    first(app.body, Adw.SwitchRow, "ダウンロードしたアプリを表示").set_active(True)
    page("アプリ")
    yield from wait(lambda: not app.scanning and len(app.downloads) == 2)
    suggestion = first(app.body, Adw.ActionRow, "Notepad++")
    assert ".txt" in suggestion.get_subtitle()
    target = next(c for c in suggestion.observe_controllers() if isinstance(c, Gtk.DropTarget))
    files = Gdk.FileList.new_from_list([Gio.File.new_for_path(str(p)) for p in (first_doc, second_doc)])
    assert target.emit("drop", files, 0.0, 0.0)
    form = dialog()
    yield from wait(lambda: form.submit_button is not None)
    check("Dropping two documents on a download opens a review for the editor without running it",
          form.member == "notepad++.exe" and form.pending.checked_paths() == [str(first_doc), str(second_doc)]
          and not cli("status", "--all") and not cli("env", "list"))
    click(form, "キャンセル")
    app.open_selection([first_doc, second_doc])
    chooser = dialog()
    yield from wait(lambda: "Notepad++" in rows(chooser))
    click(first(chooser, Adw.ActionRow, "Notepad++"), "追加…")
    form = dialog()
    yield from wait(lambda: form.submit_button is not None)
    assert form.member == "notepad++.exe"
    assert "GUP.exe" not in rows(form)
    assert not first(form, Adw.SwitchRow, OFFER).get_active()
    first(form, Adw.SwitchRow, OFFER).set_active(True)
    first_doc.write_text("差し替え")
    click(form, "追加して開く")
    check("Changing a document during ZIP review stops before setup", form.message.get_visible()
          and not cli("app", "list") and not cli("env", "list"))
    click(form, "キャンセル")

    app.open_selection([first_doc, second_doc])
    chooser = dialog()
    yield from wait(lambda: "Notepad++" in rows(chooser))
    click(first(chooser, Adw.ActionRow, "Notepad++"), "追加…")
    form = dialog()
    yield from wait(lambda: form.submit_button is not None)
    first(form, Adw.SwitchRow, OFFER).set_active(True)
    yield 250
    shot("add-editor", form)
    click(form, "追加して開く")
    yield from wait(lambda: not form.get_visible() or form.message.get_visible(), 120)
    assert not form.message.get_visible(), form.message.get_text()
    record, = cli("app", "list")
    prefix = Path(cli("env", "path", record["environment"]))
    capture = prefix / "drive_c/arguments.bin"
    yield from wait(lambda: capture.exists() and not app.jobs.list(active=True))
    sent = capture.read_bytes().decode("utf-16le").split("\0")
    expected = ["", *(cli("folders", "path", p) for p in (first_doc, second_doc)), ""]
    check("Both files reached the selected PE as individual arguments", sent == expected)
    entry, = (HOME / ".local/share/applications").glob("*.App*.desktop")
    check("Open With added only text without a lasting trust grant", not record["trusted"]
          and " --document %f" in entry.read_text() and "text/plain;" in entry.read_text()
          and "text/x-csrc" not in entry.read_text() and defaults.read_bytes() == original)
    yield from wait(lambda: not app.scanning and "Notepad++" not in [x.product.title for x in app.downloads])
    check("Added apps no longer appear as downloads", {x.product.title for x in app.downloads} == {"サクラエディタ"})

    click(first(app.body, Adw.ActionRow, "サクラエディタ"), "追加…")
    form = dialog()
    first(form, Gtk.Expander).set_expanded(True)
    click(form, "登録のみ")
    yield from wait(lambda: not form.get_visible() and not app.scanning)
    row = first(app.body, Adw.ActionRow, "サクラエディタ")
    check("Unknown apps do not advertise file associations in the library",
          app.shortcut_button({}, str(HOME / "Unknown.exe")) is None)
    click(row, "開くファイルの種類…")
    form = dialog()
    check("The title names the file manager action", form.get_title() == OFFER)
    yield 300
    shot("open-with-types", form)
    suggestion = first(form, Adw.ActionRow, "このアプリで開くファイルの種類")
    check("A registered editor proposes text without a path or a second EXE selection",
          suggestion.get_subtitle() == "テキストと Markdown")
    click(form, "キャンセル")
    assert len(list(entry.parent.glob("*.App*.desktop"))) == 1
    click(first(app.body, Adw.ActionRow, "サクラエディタ"), "開くファイルの種類…")
    form = dialog()
    click(form, "追加")
    yield from wait(lambda: not form.get_visible())
    second, = [x for x in entry.parent.glob("*.App*.desktop") if x != entry]
    yield from wait(lambda: {entry.name, second.name} <= {x.get_id() for x in Gio.AppInfo.get_all_for_type("text/plain")})
    check("Two separately authorized editors coexist without changing the default",
          defaults.read_bytes() == original and "Name=サクラエディタ" in second.read_text())
    page("設定")
    click(first(app.body, Adw.ActionRow, "ファイルマネージャー"), "設定")
    form = dialog()
    first(form, Adw.SwitchRow, "テキストを開く候補にも追加").set_active(True)
    click(form, "候補に追加")
    yield from wait(lambda: not form.get_visible())
    launcher = entry.parent / "io.github.winharbor.WinHarbor.desktop"
    assert "text/plain;" in launcher.read_text()
    click(first(app.body, Adw.ActionRow, "ファイルマネージャー"), "設定")
    form = dialog()
    first(form, Adw.SwitchRow, "テキストを開く候補にも追加").set_active(False)
    click(form, "保存")
    yield from wait(lambda: not form.get_visible())
    check("Removing WinHarbor from text choices leaves each editor in place",
          "text/plain;" not in launcher.read_text() and entry.exists() and second.exists()
          and defaults.read_bytes() == original)

    page("アプリ")
    jobs_before = [job["id"] for job in cli("status", "--all")]
    app.document = (app.store.get("apps", record["id"]), [first_doc])
    app.folders.open_document(*app.document)
    form = dialog()
    yield from wait(lambda: form.submit_button is not None)
    first(form, Adw.SwitchRow, "次回からこのアプリの確認を省略").set_active(True)
    app.apps.shortcut(record["id"], remove=True)
    click(form, "開く")
    check("Revoking the shortcut during confirmation blocks the trust grant and launch",
          form.message.get_visible() and not app.store.get("apps", record["id"])["trusted"]
          and [job["id"] for job in cli("status", "--all")] == jobs_before)
    click(form, "キャンセル")
    app.document = None
    renamed = HOME / "もう一つの エディター.exe"
    shutil.copyfile(PROBE, renamed)
    app.open_selection(first_doc)
    chooser = dialog()
    yield from wait(lambda: not chooser.busy_box.get_visible() and not chooser.status.get_visible())
    yield from pick_from_gtk(renamed, chooser, "この PC から選ぶ…", "Windows アプリを開く")
    form = dialog()
    capture.unlink()
    assert not first(form, Adw.SwitchRow, OFFER).get_active()
    click(form, "開く")
    yield from wait(lambda: capture.exists() and not app.jobs.list(active=True))
    assert list(entry.parent.glob("*.App*.desktop")) == [second]
    check("A manually selected program receives the initial text path without another file picker",
          capture.read_bytes().decode("utf-16le").split("\0") == ["", expected[1], ""]
          and defaults.read_bytes() == original)
    yield from wait(lambda: not form.get_visible())
    yield from install_for_image(capture)
    assert defaults.read_bytes() == original


if __name__ == "__main__":
    sys.exit(main(workflow))
