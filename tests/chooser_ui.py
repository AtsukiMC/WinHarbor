"""Browse or drop an arbitrary EXE, cancel, recover and edit its native file types."""

import os
import shutil
import sys
import zipfile
from pathlib import Path

HOME = Path.home()
ROOT = Path(os.environ["WINHARBOR_TEST_ROOT"])
assert ROOT in HOME.parents and str(ROOT).startswith("/tmp/winharbor-qa.") and os.getuid()
DOWNLOADS = HOME / "ダウンロード"
DOWNLOADS.mkdir()
(HOME / ".config/user-dirs.dirs").write_text('XDG_DOWNLOAD_DIR="$HOME/ダウンロード"\n')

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
    wait,
)

from winharbor import desktop, documents
from winharbor.document_view import FileTypes
from winharbor.widgets import Gdk, Gio

OFFER = "「別のアプリケーションで開く」に追加"
CHOOSE = "「Windows アプリで開く」を追加"
RUN_PROGRAMS = "EXE と MSI を WinHarbor で開く"
AGAIN = "別のアプリを選ぶ…"
PROGRAM = Path("build/fixtures/arguments.exe")


def drop(chooser, *paths):
    files = Gdk.FileList.new_from_list([Gio.File.new_for_path(str(path)) for path in paths])
    target = next(item for item in chooser.observe_controllers() if isinstance(item, Gtk.DropTarget))
    return target.emit("drop", files, 0.0, 0.0)


def configure():
    page("設定")

    def settings():
        click(first(app.body, Adw.ActionRow, "ファイルマネージャー"), "設定")
        return dialog()

    form = settings()
    first(form, Adw.SwitchRow, RUN_PROGRAMS).set_active(False)
    assert first(form, Adw.SwitchRow, CHOOSE).get_active()
    click(form, "候補に追加")
    yield from wait(lambda: not form.get_visible())
    helper = desktop.destinations()["entry"].with_name(desktop.CHOOSER_DESKTOP)
    check("Document chooser works without asking WinHarbor to start programs from a file manager",
          helper.is_file() and not desktop.advertisement(app.store) and not desktop.quick_open(app.store))
    form = settings()
    assert first(form, Adw.SwitchRow, CHOOSE).get_active()
    assert not first(form, Adw.SwitchRow, RUN_PROGRAMS).get_active()
    click(form, "候補から外す")
    yield from wait(lambda: not form.get_visible())
    assert not helper.exists()
    form = settings()
    quick = first(form, Adw.SwitchRow, "選んだらすぐに起動")
    assert not quick.get_active()
    quick.set_active(True)
    click(form, "候補に追加")
    yield from wait(lambda: not form.get_visible())
    check("Chooser and EXE launching can be enabled together", helper.exists() and desktop.quick_open(app.store))
    page("アプリ")


def workflow():
    config = HOME / ".config/mimeapps.list"
    baseline = desktop.destinations()["entry"].with_name("empty-test.desktop")
    baseline.parent.mkdir(parents=True, exist_ok=True)
    baseline.write_text("[Desktop Entry]\nType=Application\nName=Empty\nExec=/bin/true %F\n"
                        "MimeType=application/x-zerosize;\n")
    original = b"[Default Applications]\ntext/plain=old.desktop;\napplication/x-zerosize=empty-test.desktop;\n"
    config.write_bytes(original)
    yield from configure()
    fake_known = DOWNLOADS / "notepad++.exe"
    program = DOWNLOADS / "自由な名前 %F & tool.exe"
    for file in (program, fake_known):
        shutil.copyfile(PROGRAM, file)
    bad = DOWNLOADS / "not-a-program.exe"
    bad.write_bytes(b"invalid executable")
    archive = DOWNLOADS / "empty.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("sample.txt", "document")
    text = HOME / "文書 & %u.TXT"
    photo = HOME / "画像 %F.png"
    custom = HOME / ("自分のデータ" * 12 + ".myformat")
    for item in (text, photo, custom):
        item.write_text("sample")
    app.folders.choose_app(text, precise=True)
    chooser = dialog()
    yield from wait(lambda: not chooser.status.get_visible())
    check("A catalog filename in Downloads gives no priority in the general picker",
          not any(isinstance(w, Adw.ActionRow) for w in children(chooser)))
    assert not drop(chooser, bad, program)
    assert chooser.message.get_visible()
    drop(chooser, bad)
    assert chooser.get_visible() and chooser.message.get_visible()
    assert drop(chooser, program)
    form = dialog()
    offer = first(form, Adw.SwitchRow, OFFER)
    check("Dropping an unlisted EXE opens a review without enabling registration or trust",
          not form.trust.get_active() and not offer.get_active() and ".txt" in offer.get_subtitle()
          and form.pending.checked_paths() == [str(text)] and not app.apps.list() and not app.envs.list())
    offer.set_active(True)
    form.trust.set_active(True)
    click(form, AGAIN)
    chooser = dialog()
    assert chooser.pending.checked_paths() == [str(text)]
    assert drop(chooser, archive)
    review = dialog()
    yield from wait(lambda: not review.busy_box.get_visible())
    click(review, AGAIN)
    chooser = dialog()
    assert drop(chooser, program)
    form = dialog()
    check("A wrong EXE and a data-only ZIP can be reselected without losing the file or inheriting consent",
          not form.trust.get_active() and not first(form, Adw.SwitchRow, OFFER).get_active()
          and form.pending.checked_paths() == [str(text)])
    assert form.submit_button.get_label() == "開く"
    form.menu.files.set_active(True)
    text.write_text("changed")
    click(form, "追加して開く")
    assert form.message.get_visible()
    click(form, AGAIN)
    check("Changing the original file blocks both registration and reuse of the old confirmation",
          form.get_visible() and form.message.get_visible() and not app.apps.list()
          and not app.jobs.list() and not app.envs.list())
    click(form, "キャンセル")

    app.folders.choose_app(custom, precise=True)
    assert drop(dialog(), program)
    form = dialog()
    check("An unknown file type may be sent directly but cannot register a catch-all",
          not form.menu.files.get_visible() and not form.pending.groups)
    click(form, "キャンセル")

    app.folders.choose_app([text, photo], precise=True)
    assert drop(dialog(), program)
    form = dialog()
    assert form.pending.groups == ".txt,.png"
    offer = first(form, Adw.SwitchRow, OFFER)
    offer.set_active(True)
    click(form, "追加して開く")
    yield from wait(lambda: not form.get_visible() or form.message.get_visible(), 160)
    assert not form.message.get_visible(), form.message.get_text()
    yield from wait(lambda: not app.jobs.list(active=True))
    app_record, = cli("app", "list")
    capture = Path(cli("env", "path", app_record["environment"])) / "drive_c/arguments.bin"
    received = capture.read_bytes().decode("utf-16le").split("\0")
    assert received == ["", cli("folders", "path", text), cli("folders", "path", photo), ""]
    entry, = desktop.destinations()["entry"].parent.glob("*.App*.desktop")
    check("One explicit multiselection stays ordered and grants just two formats, without permanent batch access",
          not app_record["trusted"] and "MimeType=text/plain;image/png;application/x-zerosize;\n" in entry.read_text()
          and " --document %f\n" in entry.read_text() and config.read_bytes() == original)
    file_types = FileTypes(app, app.window, desktop.document_settings(app.store, app_record["id"]))
    file_types.edit()
    form = dialog()
    first(first(form, Adw.ActionRow, ".png"), Gtk.CheckButton).set_active(False)
    click(form, "選択")
    check("An individual format can be removed without changing the family",
          file_types.selection == ".txt" and not file_types.multiple)
    capture.unlink()
    app.folders.choose_app(custom, precise=True)
    assert drop(dialog(), program)
    form = dialog()
    yield from wait(lambda: form.submit_button is not None)
    assert OFFER not in [w.get_title() for w in children(form) if isinstance(w, Adw.SwitchRow)]
    yield from wait(lambda: form.get_width() > 0)
    labels = [item.get_text() for item in children(form) if isinstance(item, Gtk.Label)]
    check("Review shows the registered EXE path and long document path within a compact window",
          str(program) in labels and str(custom) in labels and custom.name in labels and form.get_width() <= 560)
    click(form, "開く")
    yield from wait(lambda: capture.exists() and not app.jobs.list(active=True))
    check("No type hints required to send a custom data file once to a registered program",
          capture.read_bytes().decode("utf-16le").split("\0") == ["", cli("folders", "path", custom), ""]
          and desktop.document_group(app.store, app_record["id"]) == ".txt,.png" and config.read_bytes() == original)
    assert documents.Selection.capture(custom, precise=True).groups == ""

    # The Apps screen also accepts one folder for a program, e.g. a project editor.
    folder = HOME / "資料.txt"
    folder.mkdir()
    second = DOWNLOADS / "フォルダーを扱うツール.exe"
    shutil.copyfile(PROGRAM, second)
    capture.unlink()
    app.open_selection(folder)
    assert drop(dialog(), second)
    form = dialog()
    assert form.pending.folder and not form.menu.files.get_visible()
    click(form, "開く")
    yield from wait(lambda: capture.exists() and not app.jobs.list(active=True))
    check("Manual EXE selection also preserves a dropped folder without assigning its suffix",
          capture.read_bytes().decode("utf-16le").split("\0") == ["", cli("folders", "path", folder), ""]
          and list(entry.parent.glob("*.App*.desktop")) == [entry])


if __name__ == "__main__":
    sys.exit(main(workflow))
