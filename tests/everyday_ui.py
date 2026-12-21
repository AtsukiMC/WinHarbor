"""Use the manager without configuring Wine, then repair a hand-moved application."""

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from unittest.mock import patch

HOME = Path.home()
ROOT = Path(os.environ["WINHARBOR_TEST_ROOT"])
assert os.getuid() and ROOT in HOME.parents and str(ROOT).startswith("/tmp/winharbor-qa.")
DOWNLOADS = HOME / "入手した アプリ"
DOWNLOADS.mkdir()
(HOME / ".config/user-dirs.dirs").write_text('XDG_DOWNLOAD_DIR="$HOME/入手した アプリ"\n')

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
    file_chooser_window,
    first,
    main,
    pick_from_gtk,
    press_shortcut,
    shot,
    wait,
    wait_for_picker,
)

from winharbor import desktop
from winharbor.document_view import download_directory

OFFER = "「別のアプリケーションで開く」に追加"


def verify_preparation(record):
    # Synthetic phases complement the real Wine launch below. There must be
    # no second Start button or destructive row activation while preparing.
    for phase in ("queued", "checking", "initializing", "configuring", "starting"):
        jobs = [{"id": "test", "app": record["id"], "phase": phase, "kind": "exe"}]
        with patch.object(app.jobs, "list", return_value=jobs):
            option = app.app_row(record, app.running_apps(), {})
        assert option.get_subtitle() == "起動の準備中"
        assert first(option.get_activatable_widget(), Gtk.Label).get_label() == "実行状況"
        assert not any(isinstance(w, Gtk.Label) and w.get_text() in ("起動", "停止") for w in children(option))
    for phase in ("draining", "app_stopped"):
        with patch.object(app.jobs, "list", return_value=[dict(jobs[0], phase=phase)]):
            assert record["id"] not in app.running_apps()
    check("Preparing apps offer status only, while a shared Wine session does not block a later launch")


def workflow():
    # Unlisted names deliberately do not match any product hints.
    program = DOWNLOADS / "私の道具 50% & 日本語.EXE"
    shutil.copyfile("build/fixtures/arguments.exe", program)
    package = DOWNLOADS / "私の道具 配布.ZIP"
    with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.write(program, "Tools/Example.exe")
    document = HOME / "夕方の予定 & 100%.txt"
    document.write_text("原本")
    defaults = HOME / ".config/mimeapps.list"
    original = b"[Default Applications]\ntext/plain=fixture.editor.desktop;\n"
    defaults.write_bytes(original)
    yield from wait(lambda: not app.scanning)
    check("First launch uses the XDG Downloads directory without pre-registering unknown programs",
          download_directory(app.store) == DOWNLOADS and not app.downloads and not app.apps.list())
    press_shortcut("ctrl+n")
    picker = yield from wait_for_picker(12)
    check("Ctrl+N opens the Windows app picker independently of the file manager",
          "Windows アプリを選ぶ" in picker.group(0))
    subprocess.run(["xdotool", "windowfocus", picker[1], "key", "Escape"], check=True, timeout=5)
    yield from wait(lambda: not file_chooser_window(), 8)
    app.window.set_default_size(390, 630)
    yield 550
    shot("welcome-narrow")
    yield from pick_from_gtk(package, app.body, "アプリを選ぶ", "ZIP からアプリを追加")
    click(dialog(), "キャンセル")
    check("Cancelling the unlisted ZIP left the app and Windows environment lists empty",
          not app.apps.list() and not app.envs.list())
    app.window.set_default_size(1024, 680)
    yield 550
    yield from pick_from_gtk(document, app.body, "文書や画像を開く", "アプリを選ぶ")
    chooser = dialog()
    yield from wait(lambda: not chooser.status.get_visible())
    yield 200
    shot("choose-first", chooser)
    yield from pick_from_gtk(program, chooser, "この PC から選ぶ…", "Windows ファイルを開く")
    form = dialog()
    offer = first(form, Adw.SwitchRow, OFFER)
    check("The initial review grants nothing and only suggests the chosen .txt format",
          not form.trust.get_active() and not offer.get_active() and form.pending.groups == ".txt")
    offer.set_active(True)
    form.trust.set_active(True)
    click(form, "追加して開く")
    yield from wait(lambda: not form.get_visible() or form.message.get_visible(), 150)
    assert not form.message.get_visible(), form.message.get_text()
    yield from wait(lambda: not app.jobs.list(active=True))
    record, = app.apps.list()
    capture = Path(cli("env", "path", record["environment"])) / "drive_c/arguments.bin"
    check("The real Windows process received only the Linux document",
          capture.read_bytes().decode("utf-16le").split("\0") == ["", cli("folders", "path", document), ""]
          and document.read_text() == "原本")
    assert record["trusted"] and desktop.document_settings(app.store, record["id"]) == (".txt", False)
    assert defaults.read_bytes() == original
    yield from wait(lambda: not app.scanning and app.primary.get_visible())
    yield from pick_from_gtk(package, app.actions, "文書や画像を開く", "アプリを選ぶ")
    assert dialog().pending.groups == ".zip"
    click(dialog(), "キャンセル")
    yield from pick_from_gtk(package, app.actions, "アプリを追加", "ZIP からアプリを追加")
    click(dialog(), "キャンセル")
    check("The same ZIP can be a document or an app, without implicit extraction or launch",
          app.apps.list() == [record] and len(app.jobs.list()) == 1)

    verify_preparation(record)
    new_folder = HOME / "整理した アプリ"
    new_folder.mkdir()
    moved = program.rename(new_folder / "移動後のアプリ.exe")
    app.refresh()
    yield from wait(lambda: app.unavailable_apps.get(str(program)) == "missing")
    yield 400
    shot("missing-program")
    missing = first(app.body, Adw.ActionRow, record["name"])
    check("A moved app has a repair action instead of a broken launch button",
          "見つかりません" in missing.get_subtitle()
          and not any(isinstance(w, Gtk.Label) and w.get_text() == "起動" for w in children(missing)))
    yield from pick_from_gtk(moved, missing, "場所を選び直す", "アプリの場所を変更")
    form = dialog()
    yield 250
    paths = [w.get_text() for w in children(form) if isinstance(w, Gtk.Label)
             and w.get_selectable() and w.get_wrap() and not w.get_layout().is_ellipsized()]
    check("The review shows both complete paths, with the old location first",
          str(program) in paths and str(moved) in paths and paths.index(str(program)) < paths.index(str(moved)))
    shot("relocate-review", form)
    click(form, "キャンセル")
    check("Cancelling the new location preserves the app and file menu",
          app.apps.list() == [record] and desktop.document_settings(app.store, record["id"]) == (".txt", False))
    yield from pick_from_gtk(moved, app.body, "場所を選び直す", "アプリの場所を変更")
    form = dialog()
    click(form, "変更する")
    yield from wait(lambda: not form.get_visible() or form.message.get_visible())
    assert not form.message.get_visible(), form.message.get_text()
    yield from wait(lambda: not app.scanning and not app.unavailable_apps)
    current, = app.apps.list()
    check("Repair preserved the name and environment without launch, trust or file grants",
          current["path"] == str(moved) and not current["trusted"] and len(app.jobs.list()) == 1
          and all(current[k] == record[k] for k in ("id", "name", "environment"))
          and desktop.document_settings(app.store, record["id"]) == ("none", False)
          and defaults.read_bytes() == original)
    yield from pick_from_gtk(document, app.actions, "文書や画像を開く", "アプリを選ぶ")
    form = dialog()
    yield from wait(lambda: not form.status.get_visible())
    click(first(form, Adw.ActionRow, current["name"]), "選択")
    confirm = dialog()
    yield from wait(lambda: confirm.submit_button is not None)
    assert not first(confirm, Adw.SwitchRow, OFFER).get_active()
    capture.unlink()
    click(confirm, "開く")
    yield from wait(lambda: capture.is_file() and not app.jobs.list(active=True))
    check("Reopening with the moved EXE delivered the same original file and left Linux defaults unchanged",
          capture.read_bytes().decode("utf-16le").split("\0") == ["", cli("folders", "path", document), ""]
          and defaults.read_bytes() == original and not cli("status"))
    yield from wait(lambda: not confirm.get_visible())

    inaccessible = HOME / "取り外し中"
    inaccessible.mkdir()
    other = inaccessible / "別の道具.exe"
    shutil.copyfile(moved, other)
    cli("app", "add", other, "-e", record["environment"])
    inaccessible.chmod(0)
    try:
        app.refresh()
        yield from wait(lambda: app.unavailable_apps.get(str(other)) == "inaccessible")
        check("A directory without access permission is distinct from a moved executable",
              "アクセスできません" in first(app.body, Adw.ActionRow, other.stem).get_subtitle()
              and first(app.body, Adw.ActionRow, current["name"]) and not app.menu_warnings)
        app.folders.choose_app(document, precise=True)
        choices = dialog()
        yield from wait(lambda: not choices.status.get_visible())
        check("An unreadable program does not hide a healthy one in Open With",
              first(choices, Adw.ActionRow, current["name"]) and not choices.message.get_visible())
        choices.close()
    finally:
        inaccessible.chmod(0o700)
    click(app.body, "再確認")
    yield from wait(lambda: not app.unavailable_apps)
    check("Rechecking the reconnected folder restores the original entry without another registration",
          len(app.apps.list()) == 2 and not app.jobs.list(active=True))


if __name__ == "__main__":
    sys.exit(main(workflow))
