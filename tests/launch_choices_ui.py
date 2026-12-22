"""Review local programs, installers and ZIPs in the packaged GTK app before launching anything."""

import os
import shutil
import sys
import zipfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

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
    shot,
    wait,
)

from winharbor import components, documents, wine
from winharbor.common import Problem, inspect_file
from winharbor.file_prompt import FilePrompt
from winharbor.jobs import WARNING
from winharbor.workspace import amount

PROGRAM = Path("build/fixtures/arguments.exe")


def visible_text(form):
    return "\n".join(w.get_text() for w in children(form) if isinstance(w, Gtk.Label) and w.get_mapped())


@contextmanager
def without_wine(*, can_download=True):
    with (patch("winharbor.file_prompt.available", return_value=can_download),
          patch("winharbor.file_prompt.system_available", return_value=False)):
        yield


def review_files():
    program = Path.home() / "ノート & メモ.exe"
    shutil.copyfile(PROGRAM, program)
    app.dialogs.open_path(program)
    form = dialog()
    yield 250
    before = visible_text(form)
    check("A standalone EXE explains where to keep it and requires no environment selection",
          form.submit_button.get_label() == "起動" and "元の場所" in before and WARNING in before
          and "実行環境" not in before and "初回" in before and form.options.target() == "auto"
          and form.menu.menu.get_mapped() and form.trust.get_mapped())
    shot("launch-exe", form)
    advanced = first(form, Gtk.Expander)
    advanced.set_expanded(True)
    yield 150
    check("Browsing the settings grants neither trust nor a shortcut",
          first(form, Adw.ComboRow, "実行環境").get_mapped() and not form.trust.get_active()
          and form.menu.values() == (False, None))
    click(form, "キャンセル")

    for source, name in (("setup.exe", "メモ Setup.exe"), ("probe.msi", "メモ.msi")):
        setup = Path.home() / name
        shutil.copyfile(Path("build/fixtures") / source, setup)
        app.dialogs.open_path(setup)
        form = dialog()
        yield 200
        check(f"{source} distinguishes the installer from the final application",
              form.submit_button.get_label() == "インストール" and "アプリ本体" in visible_text(form)
              and WARNING in visible_text(form) and not form.menu and not form.trust.get_mapped())
        if source == "probe.msi":
            shot("launch-installer", form)
        first(form, Gtk.Expander).set_expanded(True)
        yield 150
        assert form.trust.get_mapped() and not form.trust.get_active()
        click(form, "キャンセル")

    # Simulate a supported machine without Wine. No component may be downloaded.
    with without_wine():
        app.dialogs.open_path(program)
    form = dialog()
    yield 250
    check("First use shows both provider and size before expanding settings",
          components.wine_provider() in visible_text(form) and amount("wine") in visible_text(form)
          and not first(form, Gtk.Expander).get_expanded())
    shot("launch-download", form)
    form.options.directx.set_active(True)
    assert amount("directx") in form.options.downloads.get_label()
    form.options.directx.set_active(False)
    assert amount("directx") not in form.options.downloads.get_label()
    form.options.wine.set_active(False)
    check("Disabling the only available Wine download explains how to restore it",
          "詳細設定" in form.options.preparation.get_label() and not form.options.downloads.get_visible())
    with without_wine():
        click(form, "起動")
        check("Declining the download leaves no empty environment or app record",
              form.message.get_visible() and "詳細設定" in form.message.get_text()
              and not app.apps.list() and not app.envs.list())
    form.options.wine.set_active(True)
    shutil.copyfile("build/fixtures/helper.exe", program)
    with patch("winharbor.file_prompt.components.install") as install:
        click(form, "起動")
        yield from wait(lambda: form.message.get_visible())
        check("A replaced executable stops before the first download",
              "変更" in form.message.get_text() and not install.called)
    click(form, "キャンセル")

    with without_wine(can_download=False):
        app.dialogs.open_path(program)
    form = dialog()
    yield 200
    check("Unavailable automatic setup never promises to prepare Wine",
          "自動で準備できません" in visible_text(form) and not form.options.wine
          and not form.options.downloads.get_visible())
    click(form, "キャンセル")


def review_archive():
    archive = Path.home() / "セット & 編集.zip"
    with zipfile.ZipFile(archive, "w") as out:
        for path in ("本体/メモ.exe", "ほか/メモ.exe", "セットアップ/Setup.exe", "保守/Updater.exe"):
            out.write(PROGRAM, path)
    document = Path.home() / "開く文章.txt"
    document.write_text("変更なし")
    app.dialogs.add_for_document(archive, documents.Selection.capture(document))
    form = dialog()
    yield from wait(lambda: form.submit_button is not None)
    yield 200
    check("Multiple ZIP members require a choice and label setup and maintenance tools",
          not form.submit_button.get_sensitive() and not form.add_only.get_sensitive()
          and not form.menu.widget.get_visible() and WARNING in visible_text(form)
          and "展開後" in form.size.get_label() and "補助" in form.rows["保守/Updater.exe"].get_subtitle()
          and "セットアップ" in form.rows["セットアップ/Setup.exe"].get_subtitle())
    shot("launch-zip", form)
    first(form.rows["本体/メモ.exe"], Gtk.CheckButton).set_active(True)
    assert form.menu.values() == (False, None)
    form.menu.menu.set_active(True)
    form.menu.files.set_active(True)
    assert form.menu.values() == (True, "text")
    first(form.rows["ほか/メモ.exe"], Gtk.CheckButton).set_active(True)
    check("Switching to a same-named program resets both menu and file-type consent",
          form.menu.values() == (False, None) and form.submit_button.get_sensitive()
          and form.submit_button.get_label() == "追加して開く" and "元の ZIP" in form.note.get_label())
    form.menu.menu.set_active(True)
    first(form.rows["セットアップ/Setup.exe"], Gtk.CheckButton).set_active(True)
    check("The installer cannot inherit a shortcut or become the document opener",
          form.submit_button.get_label() == "セットアップを開く" and "アプリ本体" in form.note.get_label()
          and not form.menu.widget.get_visible() and form.menu.values() == (False, None))
    click(form, "キャンセル")

    changed = Path.home() / "変更される文章.txt"
    changed.write_text("before")
    with without_wine():
        app.dialogs.add_for_document(archive, documents.Selection.capture(changed))
        form = dialog()
        yield from wait(lambda: form.submit_button is not None)
    first(form.rows["本体/メモ.exe"], Gtk.CheckButton).set_active(True)
    form.menu.files.set_active(True)
    with patch("winharbor.file_prompt.components.install", side_effect=lambda *a, **kw: changed.write_text("after")):
        click(form, "追加して開く")
        yield from wait(lambda: form.message.get_visible())
        check("A document changed during component preparation stops before ZIP registration",
              "変わりました" in form.message.get_text() and not app.apps.list() and not app.envs.list())
    click(form, "キャンセル")

    with zipfile.ZipFile(archive, "a") as out:
        out.write(PROGRAM, "保守/Uninstaller.exe")
        for index in range(3):
            out.write(PROGRAM, f"付属/ツール{index}.exe")
    with without_wine():
        app.dialogs.open_path(archive)
        form = dialog()
        yield from wait(lambda: form.submit_button is not None)
    removal = form.rows["保守/Uninstaller.exe"]
    first(removal, Gtk.CheckButton).set_active(True)
    check("An uninstaller does not look like the recommended setup",
          "補助" in removal.get_subtitle() and "削除" in form.note.get_label()
          and form.submit_button.get_label() != "セットアップを開く")
    picked = first(form.rows["本体/メモ.exe"], Gtk.CheckButton)
    picked.set_active(True)
    form.menu.menu.set_active(True)
    first(form, Gtk.SearchEntry).set_text("ツール")
    check("Filtering out a ZIP member clears the previous choice and consent",
          not picked.get_active() and form.member is None and form.menu.values() == (False, None)
          and not form.submit_button.get_sensitive() and not form.add_only.get_sensitive())
    first(form.rows["付属/ツール1.exe"], Gtk.CheckButton).set_active(True)
    assert form.options.needs_wine()
    archive.write_bytes(b"changed")
    with patch("winharbor.file_prompt.components.install") as install:
        click(form, "追加して開く")
        yield from wait(lambda: form.message.get_visible())
        check("A changed ZIP also stops before downloading any components",
              "変更" in form.message.get_text() and not install.called)
    click(form, "キャンセル")
    check("Cancelled reviews leave the document, app library and environment list intact",
          document.read_text() == "変更なし" and not cli("env", "list")
          and not cli("app", "list") and not cli("status", "--all"))


def review_runtime():
    # Exercise the real safe PATH lookup. The files must never be executed.
    loader, server = Path.home() / "loader", Path.home() / "server"
    for folder, binary in ((loader, "wine"), (server, "wineserver")):
        folder.mkdir()
        (folder / binary).touch(mode=0o700)
    with patch("winharbor.wine._probe", side_effect=AssertionError("unexpected probe")):
        with patch.dict(os.environ, PATH=f"{loader}:{os.path.relpath(server)}"):
            assert not wine.system_available()
        with patch.dict(os.environ, PATH=f"{loader}:{server}"):
            check("Both Wine executables must be on absolute PATH entries, without a version probe",
                  wine.system_available())

    package = Path.home() / "文具.zip"
    with zipfile.ZipFile(package, "w") as out:
        out.write(PROGRAM, "メモ.exe")
    with (patch("winharbor.wine._search_path", return_value=str(loader)),
          patch("winharbor.file_prompt.available", return_value=False)):
        app.dialogs.open_path(package)
        form = dialog()
        yield from wait(lambda: form.submit_button is not None)
        first(form, Gtk.Expander).set_expanded(True)
        first(form, Adw.ComboRow, "実行環境").set_selected(1)
        click(form, "追加して開く")
        check("A loader without wineserver blocks a new ZIP environment before extraction",
              form.message.get_visible() and "wineserver" in form.message.get_text()
              and form.options.prepare(run=False)[0] == "separate"
              and not app.envs.list() and not app.apps.list() and not app.jobs.list())
        click(form, "キャンセル")

        program = Path.home() / "手動登録.exe"
        shutil.copyfile(PROGRAM, program)
        app.dialogs.quick_start(inspect_file(program), installer=False)
        form = dialog()
        check("File-manager quick launch asks for preparation when wineserver is missing",
              isinstance(form, FilePrompt) and not app.apps.list() and not app.envs.list())
        click(form, "起動")
        assert form.message.get_visible() and not app.envs.list() and not app.apps.list()
        first(form, Gtk.Expander).set_expanded(True)
        click(form, "登録のみ")
        yield from wait(lambda: not form.get_visible())
        record, = app.apps.list()
        app.dialogs.open_path(program)
        form = dialog()
        check("Registration without launching and existing environment selections remain available",
              form.options.prepare(run=True)[0] == record["environment"]
              and not record["trusted"] and not app.jobs.list())
        click(form, "キャンセル")

    document = Path.home() / "確認.txt"
    document.write_text("unchanged")
    try:
        FilePrompt(app, inspect_file(program), game=False, installer=False,
                   pending=documents.Selection.capture(document))
    except Problem as exc:
        check("A concurrent registration requires choosing the document handler again",
              "登録が変わりました" in str(exc) and not app.jobs.list())
    else:
        raise AssertionError("The stale registration review was accepted")


def workflow():
    yield from review_files()
    yield from review_archive()
    yield from review_runtime()


if __name__ == "__main__":
    sys.exit(main(workflow))
