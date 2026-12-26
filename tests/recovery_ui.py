"""An unsuccessful Windows launch must be recoverable without replaying a user's files."""

import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gtk_flow import Gtk, app, check, children, cli, click, dialog, main, shot, wait

from winharbor import diagnostics, documents
from winharbor.common import inspect_file


def labels(form):
    return {w.get_text() for w in children(form) if isinstance(w, Gtk.Label)}


def executable(name):
    target = Path.home() / name
    target.write_bytes(Path("build/fixtures/arguments.exe").read_bytes())
    return inspect_file(target)


def workflow():
    cli("env", "prepare")
    env = cli("env", "default")
    drive = Path(cli("env", "path", env["id"])) / "drive_c"
    output = drive / "arguments.bin"
    # The fixture cannot create its result while a directory occupies that name.
    output.mkdir()
    info = executable("検証アプリ #1.exe")
    record = app.apps.add(info, args=["日本語 引数"])
    holder = app.jobs.open(inspect_file("build/fixtures/probe.exe"), extra=["hold"])
    try:
        yield from wait(lambda: (drive / "holding.txt").exists())
        app.dialogs.run_app(record)
        form = dialog()
        yield from wait(lambda: "アプリの一部で問題が起きました" in labels(form))
        key = app.jobs.list()[0]["id"]
        check("Sibling in the same session keeps retry unavailable",
              app.jobs.get(key)["phase"] == "draining" and "開き直す…" not in labels(form))
    finally:
        (drive / "finish").touch()
    yield from wait(lambda: "開き直す…" in labels(form))
    yield from wait(lambda: not app.jobs.list(active=True))
    failed = app.jobs.get(key)
    check("Windows reported an error, the form is usable and the original submit is gone",
          failed["phase"] == "failed" and failed["code"] == 1 and app.jobs.get(holder)["phase"] == "done"
          and form.content_box.get_sensitive() and not form.submit_button
          and not any("親プロセス" in line for line in labels(form)))
    yield 200
    shot("recovery", form)
    with patch.object(app.folders, "_reveal") as reveal:
        click(form, "ファイルの場所を開く")
        reveal.assert_called_once_with(Path(info.path))
    click(form, "ログを表示")
    log = dialog()
    yield from wait(lambda: not log.spinner.get_spinning())
    check("Original log and diagnostic code remain accessible",
          log.get_title() == "実行ログ" and any("終了値 1" in line for line in labels(log)))
    log.close()
    before = app.jobs.list()
    with patch.object(app.jobs, "list", return_value=[dict(failed, phase="running", ended=None)]):
        click(form, "開き直す…")
        check("A launch started elsewhere blocks retry", "すでに起動" in form.message.get_label())
    with patch.object(app.apps, "suggest", return_value=(env, dict(record, args="[]"))):
        click(form, "開き直す…")
        check("Changed launch settings block retry", "変更" in form.message.get_label())
    output.rmdir()
    with patch.object(app.jobs, "list", return_value=[dict(failed, phase="draining", ended=None)]):
        click(form, "開き直す…")
    review = dialog()
    check("Retry reviews the exact registered program without launching",
          review.info == info and review.registered == record and app.jobs.list() == before)
    click(review, "起動")
    yield from wait(lambda: output.is_file() and not app.jobs.list(active=True) and not review.get_visible())
    check("Explicit retry succeeds once with the original arguments",
          len(app.jobs.list()) == len(before) + 1 and app.jobs.list()[0]["phase"] == "done"
          and output.read_bytes().decode("utf-16-le") == "\0日本語 引数\0")

    # Use a harmless fixture in place of a GPU application. A pending reopen
    # must be cancellable, and only a clean exit should trigger a new launch.
    folder = Path.home() / "Blackmagic Design/DaVinci Resolve"
    folder.mkdir(parents=True)
    path = folder / "Resolve.exe"
    path.write_bytes(Path("build/fixtures/arguments.exe").read_bytes())
    previous = dict(failed, phase="running", ended=None, path=str(path))
    resolve = dict(record, path=str(path))
    with patch.object(app.dialogs, "run_app") as run, patch.object(app.jobs, "get") as status:
        status.return_value = previous
        with patch.object(app, "closing_jobs", {previous["id"]}):
            waiting = dict(previous, id="1" * 32, phase="waiting_exit", pid=None)
            queued = app.app_row(resolve, {resolve["id"]: ([previous, waiting], {})}, {})
            check("One pending reopen does not offer a second launch",
                  queued.get_subtitle() == "前のアプリの終了を待っています…"
                  and not labels(queued).intersection({"表示", "開き直す…", "起動"}))
            option = app.app_row(resolve, {resolve["id"]: ([previous], {})}, {})
            check("The app and activity rows distinguish shutdown from running",
                  option.get_subtitle() == "終了処理中" and "終了処理中" in app.log_row(previous).get_subtitle())
            click(option, "開き直す…")
        prompt = dialog()
        click(prompt, "終了後に開く")
        click(prompt, "キャンセル")
        status.return_value = dict(previous, phase="done", ended=1)
        yield 700
        check("Cancelled wait does not reopen a hidden app", not run.called)
        app.dialogs._offer_reopen(resolve, previous)
        prompt = dialog()
        status.return_value = dict(previous, phase="lost", ended=1)
        click(prompt, "終了後に開く")
        yield from wait(lambda: prompt.message.get_visible(), 3)
        check("A lost monitor never triggers an automatic launch", not run.called)
        status.return_value = dict(previous, phase="done", ended=1)
        click(prompt, "終了後に開く")
        yield from wait(lambda: not prompt.get_visible(), 3)
        run.assert_called_once_with(resolve, expected=inspect_file(path))
        check("Reopen waits for exit and preserves the original file identity")

    # Exercise separate document and setup routes with the same in-memory selection.
    file = Path.home() / "未送信の文書 #1.txt"
    file.write_text("変更しない")
    selection = documents.Selection.capture(file, precise=True)
    output.rename(drive / "first.bin")
    output.mkdir()
    changed = Path.home() / "選択後に変わる.txt"
    changed.write_text("元の文書")
    app.folders.open_document(record, documents.Selection.capture(changed, precise=True))
    form = dialog()
    yield from wait(lambda: bool(form.submit_button))
    click(form, "開く")
    yield from wait(lambda: "開き直す…" in labels(form))
    before = app.jobs.list()
    changed.write_text("別の文書に差し替え")
    click(form, "開き直す…")
    check("A changed document cannot be sent on retry", "変わりました" in form.message.get_label()
          and app.jobs.list() == before)
    form.close()

    app.folders.open_document(record, selection)
    form = dialog()
    yield from wait(lambda: bool(form.submit_button))
    click(form, "開く")
    yield from wait(lambda: "開き直す…" in labels(form))
    check("A document launch offers an alternative app", "別のアプリを選ぶ…" in labels(form))
    click(form, "開き直す…")
    review = dialog()
    yield from wait(lambda: bool(review.submit_button))
    check("Document review keeps the original document", file.name in labels(review))
    output.rmdir()
    click(review, "開く")
    yield from wait(lambda: output.is_file() and not app.jobs.list(active=True) and not review.get_visible())
    check("Windows receives the document only after confirmation",
          file.name in output.read_bytes().decode("utf-16-le") and file.read_text() == "変更しない")

    output.rename(drive / "second.bin")
    output.mkdir()
    setup = executable("検証 Setup.exe")
    app.dialogs.add_for_document(setup.path, selection)
    form = dialog()
    click(form, "インストール")
    yield from wait(lambda: "開き直す…" in labels(form))
    click(form, "開き直す…")
    review = dialog()
    check("Setup keeps the same selection for later", review.installer and review.pending == selection)
    output.rmdir()
    click(review, "インストール")
    yield from wait(lambda: output.is_file() and not app.jobs.list(active=True) and not review.spinner.get_spinning())
    check("Setup itself never receives a document", output.read_bytes() == b"\0\0")
    review.close()

    def problem(**changes):
        window = app.dialogs.form("アプリの起動")
        window.present()
        app.dialogs._launch_problem(window, dict(failed, **changes), installer=False,
                                    game=False, pending=None, review=(record, info))
        return window

    before = app.jobs.list()
    form = problem(phase="lost")
    check("An uncertain status has no retry", "開き直す…" not in labels(form))
    form.close()
    form = problem(code=None)
    check("A missing exit status after Windows started has no retry", "開き直す…" not in labels(form))
    form.close()
    form = problem(error=diagnostics.LINE_HINT)
    check("A specific installer remedy takes precedence",
          "LINE のセットアップを開く" in labels(form) and "開き直す…" not in labels(form))
    form.close()
    form = problem(error=diagnostics.explain("", failed=True, code=255))
    check("A non-specific exit code is left in the log", not any("終了値 255" in line for line in labels(form)))
    click(form, "開き直す…")
    check("Newer launches invalidate an old retry page", "起動状況" in form.message.get_label())
    form.close()
    form = problem(error=diagnostics.MONO_HINT)
    click(form, "Wine Mono を追加")
    mono = dialog()
    yield from wait(lambda: not mono.spinner.get_spinning())
    check("Missing Mono still leads to an explicit confirmation",
          mono.get_title() == "Wine Mono を追加" and mono.submit_button and mono.get_transient_for() is form)
    mono.close()
    check("Cancelling a prerequisite returns to the same retry page", dialog() is form and form.get_visible())
    Path(info.path).rename(Path.home() / "移動後.exe")
    click(form, "開き直す…")
    check("A moved EXE gets a readable message", "新しい場所" in form.message.get_label())
    Path(info.path).write_bytes(Path("build/fixtures/probe.exe").read_bytes())
    click(form, "開き直す…")
    check("A replacement EXE does not inherit the retry", "変更" in form.message.get_label()
          and app.jobs.list() == before)
    form.close()


if __name__ == "__main__":
    sys.exit(main(workflow))
