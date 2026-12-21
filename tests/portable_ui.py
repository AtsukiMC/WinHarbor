"""Exercise ZIP preview, registration and multi-file handoff through packaged GTK, GIO and Wine."""

import os
import subprocess
import sys
import zipfile
from pathlib import Path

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
    shot,
    wait,
)

from winharbor.widgets import Gdk, Gio


def selection(*paths):
    return Gdk.FileList.new_from_list([Gio.File.new_for_path(str(item)) for item in paths])


def contains(root, title):
    return any(isinstance(w, Adw.ActionRow) and w.get_title() == title for w in children(root))


def picked(form, title):
    return first(first(form, Adw.ActionRow, title), Gtk.CheckButton)


def workflow():
    page("アプリ")
    home = Path.home()
    defaults = Path(os.environ["XDG_CONFIG_HOME"]) / "mimeapps.list"
    baseline = b"[Default Applications]\napplication/zip=file-roller.desktop;\ntext/plain=editor.desktop;\n"
    defaults.write_bytes(baseline)
    package = home / "テスト & メモ 100%.ZIP"
    with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_DEFLATED) as data:
        data.write("build/fixtures/arguments.exe", "テスト & 記録.exe")
        data.write("build/fixtures/arguments.exe", "updater/update.exe")
        data.writestr("設定/サンプル.ini", "値=Linux")
    assert app.open_drop(None, selection(package), 0, 0)
    form = dialog()
    yield from wait(lambda: form.submit_button is not None)
    check("Ambiguous ZIP never defaults to a program or updater",
          not form.submit_button.get_sensitive() and not picked(form, "テスト & 記録.exe").get_active())
    click(form, "キャンセル")
    check("Cancelling does not reserve a prefix, register or run anything",
          not cli("env", "list") and not cli("app", "list") and not cli("status", "--all"))
    app.dialogs.open_path(package, quick=True)
    form = dialog()
    yield from wait(lambda: form.submit_button is not None)
    assert not form.submit_button.get_sensitive()
    picked(form, "テスト & 記録.exe").set_active(True)
    assert not picked(form, "update.exe").get_active()
    menu = first(form, Adw.SwitchRow, "Linux のアプリメニューにも追加")
    assert not menu.get_active()
    menu.set_active(True)
    yield 300
    shot("portable", form)
    click(form, "追加して開く")
    yield from wait(lambda: not form.get_visible() or form.message.get_visible(), 100)
    assert not form.message.get_visible(), form.message.get_text()
    record, = cli("app", "list")
    path = Path(record["path"])
    env = cli("env", "default")["id"]
    prefix = Path(cli("env", "path", env))
    capture = prefix / "drive_c/arguments.bin"
    yield from wait(lambda: capture.exists() and not app.jobs.list(active=True))
    check("The selected EXE ran on the shared drive and its Japanese assets are intact",
          path.name == "テスト & 記録.exe" and env == record["environment"]
          and capture.read_bytes() == b"\0\0"
          and (path.parent / "設定/サンプル.ini").read_text() == "値=Linux")
    package.unlink()
    yield from wait(lambda: contains(app.body, record["name"]))
    entries = Path(os.environ["XDG_DATA_HOME"]) / "applications"
    shortcut, = entries.glob("*.App" + record["id"] + ".desktop")
    assert "--document" not in shortcut.read_text()
    check("ZIP menu opt-in alone grants neither trust nor file access", not record["trusted"])
    click(first(app.body, Adw.ActionRow, record["name"]), "アプリ設定")
    form = dialog()
    click(form, "ファイルの種類を選ぶ")
    chooser = dialog()
    for name in ("テキストと Markdown", "PDF", "画像"):
        picked(chooser, name).set_active(True)
    first(chooser, Adw.SwitchRow, "複数のファイルをまとめて開く").set_active(True)
    yield 260
    shot("multiple-types", chooser)
    click(chooser, "選択")
    assert "--document" not in shortcut.read_text()
    first(form, Gtk.Expander).set_expanded(True)
    first(form, Adw.SwitchRow, "ファイルを開くときの確認を省略").set_active(True)
    click(form, "保存")
    yield from wait(lambda: not form.get_visible())
    assert " --document %F\n" in shortcut.read_text()
    subprocess.run(["desktop-file-validate", shortcut], check=True, timeout=5)
    for mime in ("text/plain", "application/pdf", "image/png"):
        yield from wait(lambda m=mime: shortcut.name in {item.get_id() for item in Gio.AppInfo.get_all_for_type(m)}, 12)
    check("Three file categories share one GIO entry that keeps explicit Linux defaults",
          defaults.read_bytes() == baseline)
    docs = [home / name for name in ("資料 100% & $1.txt", "画像 2.png", "読書 & 日本語.pdf")]
    for doc in docs:
        doc.write_text("before")
    expected = ["", *(cli("folders", "path", item) for item in docs), ""]
    capture.unlink()
    count = len(cli("status", "--all"))
    subprocess.run(["gio", "launch", shortcut, *docs], check=True, timeout=8)
    yield from wait(lambda: capture.exists() and not app.jobs.list(active=True))
    check("GIO delivered three mixed paths in the original order to one real Windows process",
          capture.read_bytes().decode("utf-16le").split("\0") == expected
          and len(cli("status", "--all")) == count + 1)
    record, = cli("app", "list")
    capture.unlink()
    assert app.open_drop(None, selection(*docs), 0, 0)
    choose = dialog()
    yield from wait(lambda: contains(choose, record["name"]))
    click(first(choose, Adw.ActionRow, record["name"]), "選択")
    confirm = dialog()
    yield from wait(lambda: confirm.submit_button is not None)
    first(confirm, Gtk.Expander).set_expanded(True)
    yield 300
    shot("multiple-files", confirm)
    docs[-1].write_text("changed after the preview")
    click(confirm, "開く")
    check("Changed files reject the full batch before Windows starts",
          confirm.message.get_visible() and not capture.exists() and not app.jobs.list(active=True))
    click(confirm, "キャンセル")
    assert app.document_drop(None, selection(*docs), 0, 0, record)
    confirm = dialog()
    yield from wait(lambda: confirm.submit_button is not None)
    click(confirm, "開く")
    yield from wait(lambda: capture.exists() and not app.jobs.list(active=True))
    check("Dropping multiple documents on the app agrees with the GIO launch",
          capture.read_bytes().decode("utf-16le").split("\0") == expected
          and defaults.read_bytes() == baseline and not package.exists())
    regular = home / "資料.zip"
    with zipfile.ZipFile(regular, "w") as data:
        data.writestr("notes.txt", "Hello")
    app.open_selection([regular])
    form = dialog()
    yield from wait(lambda: not form.busy_box.get_visible())
    check("A data ZIP does not offer to launch or import a program", form.submit_button is None)
    click(form, "ZIP のまま別のアプリで開く…")
    choose = dialog()
    yield from wait(lambda: contains(choose, record["name"]))
    click(choose, "キャンセル")
    assert not choose.get_visible()
    check("Data ZIP leaves the catalog and explicit defaults unchanged",
          cli("app", "list") == [record] and defaults.read_bytes() == baseline)

    unsupported = home / "別の圧縮形式.zip"
    with zipfile.ZipFile(unsupported, "w", compression=zipfile.ZIP_BZIP2) as data:
        data.write("build/fixtures/arguments.exe", "app.exe")
    app.open_selection([unsupported])
    form = dialog()
    yield from wait(lambda: not form.busy_box.get_visible())
    assert form.submit_button is None
    click(form, "ZIP のまま別のアプリで開く…")
    choose = dialog()
    yield from wait(lambda: contains(choose, record["name"]))
    click(choose, "キャンセル")
    assert not choose.get_visible()
    check("An unsupported compression method permits only explicit use as a document",
          cli("app", "list") == [record] and not cli("status"))

    suite = home / "ツール集.zip"
    with zipfile.ZipFile(suite, "w") as data:
        for i in range(8):
            data.write("build/fixtures/arguments.exe", f"編集/{i}.exe")
    app.open_selection([suite])
    form = dialog()
    yield from wait(lambda: form.submit_button is not None)
    picked(form, "5.exe").set_active(True)
    search = first(form, Gtk.SearchEntry)
    search.set_text("4.exe")
    check("Filtering out the previous ZIP selection disables both actions",
          not form.submit_button.get_sensitive() and not form.add_only.get_sensitive())
    search.set_text("見つからない")
    assert form.empty.get_visible()
    search.set_text("編集/4")
    picked(form, "4.exe").set_active(True)
    assert form.submit_button.get_sensitive() and form.add_only.get_sensitive()
    before = cli("status", "--all")
    click(form, "追加のみ")
    yield from wait(lambda: not form.get_visible() or form.message.get_visible())
    assert not form.message.get_visible(), form.message.get_text()
    added = next(item for item in cli("app", "list") if item["id"] != record["id"])
    check("Add-only keeps the chosen program and does not launch it",
          Path(added["path"]).name == "4.exe" and before == cli("status", "--all")
          and len(list(entries.glob("*.App*.desktop"))) == 1)

    app.open_drop(None, selection(home), 0, 0)
    choose = dialog()
    yield from wait(lambda: contains(choose, record["name"]))
    click(first(choose, Adw.ActionRow, record["name"]), "選択")
    form = dialog()
    yield from wait(lambda: form.submit_button is not None)
    click(form, "キャンセル")
    check("A directory on the Apps page asks which app to use and can be cancelled",
          cli("status", "--all") == before and defaults.read_bytes() == baseline)

    manual = home / "Linux メニュー.exe"
    manual.write_bytes(Path("build/fixtures/arguments.exe").read_bytes())
    app.open_selection([manual])
    form = dialog()
    menu = first(form, Adw.SwitchRow, "Linux のアプリメニューにも追加")
    assert not menu.get_active()
    menu.set_active(True)
    first(form, Gtk.Expander).set_expanded(True)
    click(form, "登録のみ")
    yield from wait(lambda: not form.get_visible())
    item = next(item for item in cli("app", "list") if item["path"] == str(manual))
    direct, = entries.glob(f'*.App{item["id"]}.desktop')
    check("Manual EXE registration can also add a menu item without starting or trusting it",
          not item["trusted"] and "--document" not in direct.read_text()
          and cli("status", "--all") == before and defaults.read_bytes() == baseline)

    capture.unlink()
    for accept in (False, True):
        app.folders.open_document(item, [docs[0]])
        form = dialog()
        yield from wait(lambda current=form: current.submit_button is not None)
        offer = first(form, Adw.SwitchRow, "「別のアプリケーションで開く」に追加")
        assert not offer.get_active() and offer.get_subtitle() == "テキストと Markdown"
        offer.set_active(True)
        if not accept:
            click(form, "キャンセル")
            assert "--document" not in direct.read_text() and not capture.exists()
            continue
        yield 300
        shot("document-offer", form)
        click(form, "開く")
        yield from wait(lambda: capture.exists() and not app.jobs.list(active=True))
        yield from wait(lambda current=form: not current.get_visible())
        assert capture.read_bytes().decode("utf-16le").split("\0") == ["", expected[1], ""]
    check("A single opt-in on open adds only the displayed types, retaining defaults and trust",
          " --document %f" in direct.read_text() and "text/plain;" in direct.read_text()
          and "application/pdf" not in direct.read_text() and defaults.read_bytes() == baseline
          and not next(row for row in cli("app", "list") if row["id"] == item["id"])["trusted"])


if __name__ == "__main__":
    sys.exit(main(workflow))
