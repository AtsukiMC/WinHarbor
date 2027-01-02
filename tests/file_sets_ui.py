"""Packaged GTK file set workflow, isolated from real applications and documents."""

import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gtk_flow import Adw, app, check, children, click, dialog, first, main, page, wait
from support import pe

from winharbor import file_sets
from winharbor.common import Problem, inspect_file


def exercise():
    files = [str(Path.home() / name) for name in ("計画.txt", "図面.pdf")]
    for path in files:
        Path(path).write_text("test")
    apps = [app.apps.add(inspect_file(pe(Path.home() / name))) for name in ("write.exe", "read.exe")]
    page("ファイルセット")
    click(app.header, "セットを作成")
    form = dialog()
    first(form, Adw.EntryRow, "セット名").set_text("週末の企画")

    def choose(parent, callback, **options):
        assert parent == form and options["multiple"] and not options["programs"]
        callback(files)

    with patch("winharbor.file_set_view.choose_file", choose):
        click(form, "ファイルを追加")
    click(form, "保存")
    check("Each file needs an explicit app", form.message.get_visible())
    choices = [item for item in children(form) if isinstance(item, Adw.ComboRow)]
    assert len(choices) == 2
    for index, picker in enumerate(choices, start=1):
        picker.set_selected(index)
    click(form, "保存")
    yield from wait(lambda: not form.get_visible(), 10)
    group, = file_sets.saved_sets(app.store)
    check("File pairs survive save", [item.app_id for item in group.entries] == [a["id"] for a in apps])

    page("アプリ")
    renamed = "New Writer"
    original_name = group.entries[0].app_name
    app.apps.edit(apps[0]["id"], name=renamed)
    page("ファイルセット")
    card_row = first(app.body, Adw.ActionRow, Path(files[0]).name)
    check("Card shows the current app name after rename", card_row.get_subtitle() == renamed)
    check("Saved entry keeps its stored app name",
          file_sets.saved_sets(app.store)[0].entries[0].app_name == original_name)
    click(app.body, "編集")
    form = dialog()
    picker = first(form, Adw.ComboRow, "開くアプリ")
    check("Editor shows the current app name after rename",
          picker.get_selected_item().get_string() == renamed)
    form.close()
    page("アプリ")
    changed = dict(apps[0], path=str(Path.home() / "other.exe"), name="Different app")
    for registered in ({}, {changed["id"]: changed}):
        card = app.file_sets.card(group, registered)
        saved = first(card, Adw.ActionRow, Path(files[0]).name)
        check("A missing or replaced app keeps its saved label", saved.get_subtitle() == original_name)
    app.apps.edit(apps[0]["id"], name=original_name)
    page("ファイルセット")

    target = Path.home() / "移動先" / "予定.txt"
    target.parent.mkdir()
    Path(files[0]).rename(target)
    click(app.body, "編集")
    form = dialog()

    def displayed_paths():
        return [str(Path(item.get_subtitle()) / item.get_title()) for item in children(form)
                if isinstance(item, Adw.ActionRow) and item.get_subtitle()]

    with patch("winharbor.file_set_view.choose_file") as pick:
        click(form, "ファイルを選び直す")  # Dismissing the picker never calls its callback.
        check("Cancelling keeps both documents", displayed_paths() == files)
        click(form, "ファイルを選び直す")
        try:
            pick.call_args.args[1](files[1])
        except Problem:
            check("A duplicate leaves both rows intact", displayed_paths() == files)
        else:
            raise AssertionError("Reconnecting to the other document should fail")
        click(form, "ファイルを選び直す")
        pick.call_args.args[1](str(target))
    files[0] = str(target)
    check("The reconnected document is still first in the editor", displayed_paths() == files)
    with patch("winharbor.file_set_view.choose_file") as pick:
        click(form, "ファイルを選び直す")
        pick.call_args.args[1](files[0])
        check("Choosing the current document again keeps both rows", displayed_paths() == files)
        click(form, "ファイルを選び直す")
        try:
            pick.call_args.args[1](files[1])
        except Problem:
            check("The other document is still rejected afterwards", displayed_paths() == files)
        else:
            raise AssertionError("Reconnecting to the other document should fail")
    check("The tooltip shows the new location", first(form, Adw.ActionRow, target.name).get_tooltip_text()
          == f"{target.name}\n{target.parent}")
    click(form, "保存")
    yield from wait(lambda: not form.get_visible(), 10)
    group, = file_sets.saved_sets(app.store)
    expected = [(path, app_record["id"]) for path, app_record in zip(files, apps)]
    check("Reload preserves document order and apps", [(e.path, e.app_id) for e in group.entries] == expected)

    failure = {"phase": "failed", "ended": 1, "pid": None, "title": "read", "error": "test"}
    with patch.object(app.jobs, "submit", side_effect=["a", "b"]) as submit, (
        patch.object(app.jobs, "get", return_value=failure)
    ):
        click(app.body, "まとめて開く")
        yield from wait(lambda: not app.file_sets.opening, 10)
        check("Open all submits both documents with their apps in order",
              [(call.kwargs["files"].checked_paths()[0], call.kwargs["app"]["id"])
               for call in submit.call_args_list] == expected)
        yield from wait(lambda: app.last_toast and app.last_toast.get_button_label() == "ログを表示", 5)
        check("Startup failures offer the log", "read" in app.last_toast.get_title())
    # A different window can keep the same prefix busy after this process exits.
    draining = {"phase": "draining", "ended": None, "code": 1, "pid": 42, "title": "write", "error": ""}
    with patch.object(app.jobs, "submit", side_effect=["c", "d"]), patch.object(app.jobs, "get", return_value=draining):
        click(app.body, "まとめて開く")
        yield from wait(lambda: app.last_toast and "write" in app.last_toast.get_title(), 5)
        check("Early nonzero exit offers the log before Wine exits", app.last_toast.get_button_label() == "ログを表示")
        check("An unfinished child is not offered for retry", not app.file_sets.retries[(group.id, group.revision)])
        draining.update(phase="lost", ended=1, error="worker lost")
        yield 2000
        check("Losing contact cannot offer duplicate document launches", not app.file_sets.retries[(group.id, group.revision)])
    missing = Path(files[1])
    moved = missing.rename(missing.with_suffix(".moved"))
    ended = {"phase": "done", "code": 0, "pid": 42, "ended": 1, "error": ""}
    with patch.object(app.jobs, "submit", return_value="e") as submit, patch.object(app.jobs, "get", return_value=ended):
        click(app.body, "まとめて開く")
        yield from wait(lambda: not app.file_sets.opening, 10)
        check("Missing documents require review before any launch", not submit.called)
        click(dialog(), "開ける 1 件だけ開く")
        yield from wait(lambda: not app.file_sets.opening and submit.called, 10)
        check("Approved subset passes only the original available document",
              submit.call_count == 1 and submit.call_args.kwargs["files"].checked_paths()[0] == files[0])
        yield 2100
    moved.rename(missing)
    # Cancelling a review must keep the previous retry list until a launch starts.
    partial = {
        "a": {"phase": "done", "code": 0, "pid": 42, "ended": 1, "error": ""},
        "b": {"phase": "failed", "ended": 1, "pid": None, "title": "read", "error": "test"},
    }
    with patch.object(app.jobs, "submit", side_effect=["a", "b"]), patch.object(app.jobs, "get", side_effect=partial.get):
        click(app.body, "まとめて開く")
        yield from wait(lambda: not app.file_sets.opening, 10)
        yield from wait(lambda: app.file_sets.retries.get((group.id, group.revision)) == {group.entries[1]}, 5)
    moved = missing.rename(missing.with_suffix(".moved"))
    with patch.object(app.jobs, "submit") as submit:
        click(app.body, "開けなかった 1 件を再試行")
        yield from wait(lambda: not app.file_sets.opening, 10)
        check("Review opens without submitting any job", not submit.called)
        form = dialog()
        form.close()
        yield from wait(lambda: not form.get_visible(), 5)
        check("Cancelling review keeps only the failed document for retry",
              app.file_sets.retries.get((group.id, group.revision)) == {group.entries[1]})
    moved.rename(missing)
    with patch.object(app.jobs, "submit", return_value="f") as submit, patch.object(app.jobs, "get", return_value=ended):
        click(app.body, "開けなかった 1 件を再試行")
        yield from wait(lambda: not app.file_sets.opening and submit.called, 10)
        check("Retrying after cancel submits only the failed document once",
              submit.call_count == 1 and submit.call_args.kwargs["files"].checked_paths()[0] == files[1])
        check("Starting the retry clears the previous retry list",
              not app.file_sets.retries.get((group.id, group.revision)))
        yield 2100
    # Reconnect and remove in the same dialog: reopening would rebuild the remove callback.
    files[0] = str(target.rename(target.with_name("移動後.txt")))
    click(app.body, "編集")
    form = dialog()
    with patch("winharbor.file_set_view.choose_file") as pick:
        click(form, "ファイルを選び直す")
        pick.call_args.args[1](files[0])
    click(form, "セットから外す")
    check("Removing the reconnected first row leaves the second", displayed_paths() == files[1:])
    click(form, "保存")
    yield from wait(lambda: not form.get_visible(), 10)
    edited, = file_sets.saved_sets(app.store)
    check("Editing leaves one pair", edited.entries == group.entries[1:])
    click(app.body, "削除")
    prompt = next(window for window in app.get_windows() if isinstance(window, Adw.MessageDialog))
    prompt.response("accept")
    yield from wait(lambda: not file_sets.saved_sets(app.store), 10)
    check("Deleting the set preserves original files and apps",
          all(Path(path).read_text() == "test" for path in files) and len(app.apps.list()) == 2)


if __name__ == "__main__":
    sys.exit(main(exercise))
