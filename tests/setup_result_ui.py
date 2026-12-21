"""Exercise a zero-exit bootstrapper, delayed files and manual EXE selection under Wine."""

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
    children,
    cli,
    click,
    dialog,
    file_chooser_window,
    main,
    pick_from_gtk,
    shot,
    wait,
    wait_for_picker,
)

from winharbor import diagnostics, documents

PROBE = Path("build/fixtures/arguments.exe")
PICK = "アプリ本体を選ぶ…"


def labels(form):
    return [item.get_text() for item in children(form) if isinstance(item, Gtk.Label)]


def rejected(form, drive, path, message):
    # Drive the real selection callback directly for error cases. A successful
    # selection below uses the native GTK file picker and the actual Wine loader.
    with patch("winharbor.installers.choose_file") as picker:
        click(form, PICK)
        assert picker.call_args.kwargs["initial_folder"] == drive
        picker.call_args.args[1](str(path))
    assert dialog() is form and form.message.get_visible()
    assert message in form.message.get_text(), form.message.get_text()


def delayed_child(drive, key):
    # Real parent and child processes share the same Wine drive. The child waits
    # until the test has copied an application to a discoverable location.
    setup = Path.home() / "Delayed Setup.exe"
    shutil.copyfile("build/fixtures/probe.exe", setup)
    shutil.copyfile("build/fixtures/helper.exe", setup.with_name("helper.exe"))
    cli("app", "add", setup, "-e", key, "--args", '["parent"]')
    app.dialogs.open_path(setup)
    form = dialog()
    click(form, "インストール")
    try:
        yield from wait(lambda: "アプリ本体はまだ見つかりません。" in labels(form)
                        and (drive / "child.txt").exists())
        assert form.get_title() == "起動するアプリを選択"
        assert any(job["phase"] == "draining" and job["path"] == str(setup)
                   for job in app.jobs.list(active=True))
        viewer = drive / "Program Files/Delayed Viewer.exe"
        shutil.copyfile(PROBE, viewer)
    finally:
        (drive / "release").touch()
    yield from wait(lambda: "Delayed Viewer" in labels(form))
    check("The last child exiting triggers a new scan without automatically opening or adding the EXE",
          (drive / "grandchild.txt").is_file() and not (drive / "arguments.bin").exists()
          and all(a["path"] != str(viewer) for a in cli("app", "list")))
    tools = next(w for w in children(form) if isinstance(w, Gtk.Expander)
                 and w.get_label() == "目的のアプリが見つからないとき")
    tools.set_expanded(True)
    yield 250
    yield from pick_from_gtk(viewer, form, PICK, "Windows ファイルを開く")
    confirm = dialog()
    click(confirm, "キャンセル")
    yield from wait(lambda: not confirm.get_visible())
    check("Cancelling the final review does not register or launch the selected program",
          not (drive / "arguments.bin").exists() and all(a["path"] != str(viewer) for a in cli("app", "list")))


def bundled_tools(drive, setup_job):
    folder = drive / "Program Files/Studio"
    folder.mkdir()
    for name in [f"Audio Tool {i}" for i in range(12)] + ["Video Studio"]:
        shutil.copyfile(PROBE, folder / f"{name}.exe")
    original = cli("app", "list")
    form = app.dialogs.form("セットアップ")
    form.present()
    app.installers.finished(form, dict(setup_job, title="Video_Studio_21.2.2_Windows"), game=False)
    yield from wait(lambda: not form.spinner.get_spinning())
    yield 350
    rows = [w for w in children(form) if isinstance(w, Adw.ActionRow)]
    assert rows[0].get_title() == "Video Studio"
    assert "起動" in labels(rows[0]) and "一覧に追加" in labels(rows[0])
    shot("setup-product", form)
    extra = next(w for w in children(form) if isinstance(w, Gtk.Expander)
                 and w.get_label().startswith("その他の候補"))
    assert not extra.get_expanded()
    extra.set_expanded(True)
    yield 250
    more = next(w for w in children(extra) if isinstance(w, Gtk.Button)
                and (w.get_label() or "").startswith("さらに表示"))
    click(extra, more.get_label())
    yield 250
    names = [w.get_title() for w in children(extra) if isinstance(w, Adw.ActionRow)]
    assert all(names.count(f"Audio Tool {i}") == 1 for i in range(12))
    check("Product beyond the first four is shown first and every utility remains accessible",
          not more.get_visible() and cli("app", "list") == original and not (drive / "arguments.bin").exists())
    form.close()


def workflow():
    default = cli("env", "create", "標準")["id"]
    cli("env", "default", default)
    key = cli("env", "create", "別の場所")["id"]
    # The recorder returns 0, writes its argument list and installs nothing.
    setup = Path.home() / "Simple Setup.exe"
    shutil.copyfile(PROBE, setup)
    cli("app", "add", setup, "-e", key)
    document = Path.home() / "最初の文書 100% & 日本語.txt"
    document.write_text("unchanged")
    pending = documents.Selection.capture(document, precise=True)
    app.dialogs.add_for_document(setup, pending)
    form = dialog()
    click(form, "インストール")
    yield from wait(lambda: "アプリ本体はまだ見つかりません。" in labels(form) or form.message.get_visible(), 90)
    assert not form.message.get_visible(), form.message.get_text()
    drive = Path(cli("env", "path", key)) / "drive_c"
    capture = drive / "arguments.bin"
    check("Exit 0 without an application shows the next steps and never passes the document to setup",
          form.get_title() == "ファイルを開くアプリを選択" and not form.submit_button.get_visible()
          and any(document.name in value for value in labels(form))
          and capture.read_bytes() == b"\0\0" and len(cli("app", "list")) == 1)
    capture.unlink()
    yield 250
    shot("setup-wait", form)
    click(form, PICK)
    picker = yield from wait_for_picker(15)
    subprocess.run(["xdotool", "windowfocus", picker[1], "key", "Escape"], check=True, timeout=6)
    yield from wait(lambda: not file_chooser_window(), 8)
    check("Cancelling the file picker keeps the original selection and search window",
          dialog() is form and not form.message.get_visible() and any(document.name in s for s in labels(form))
          and not capture.exists() and len(cli("app", "list")) == 1)

    # Simulate an asynchronous installer creating its EXE after the first scan.
    late = drive / "Program Files/Late Editor/Late Editor.exe"
    late.parent.mkdir()
    shutil.copyfile(PROBE, late)
    for _ in range(2):
        click(form, "もう一度探す")
        yield from wait(lambda: not form.spinner.get_spinning())
        assert [item.get_title() for item in children(form) if isinstance(item, Adw.ActionRow)] == ["Late Editor"]
    check("Repeated search finds a delayed candidate once, without registering or executing it",
          not capture.exists() and len(cli("app", "list")) == 1)
    different = drive / "別の場所/選んだ エディター.exe"
    different.parent.mkdir()
    shutil.copyfile(PROBE, different)
    outside = drive / "持ち出し.exe"
    outside.symlink_to(setup)
    unwanted = drive / "EditorSetup.exe"
    shutil.copyfile(PROBE, unwanted)
    rejected(form, drive, setup, "同じ C ドライブ")
    rejected(form, drive, outside, "同じ C ドライブ")
    rejected(form, drive, unwanted, "アプリ本体")
    check("Setup and paths outside the selected drive are rejected without losing the selection",
          not capture.exists() and len(cli("app", "list")) == 1)

    yield from pick_from_gtk(different, form, PICK, "Windows ファイルを開く")
    confirm = dialog()
    check("The native picker keeps the original document, with a new confirmation for the selected EXE",
          not form.get_visible() and confirm.pending == pending and confirm.options.target() == key
          and not confirm.trust.get_active() and not confirm.menu.files.get_active() and not capture.exists())
    click(confirm, "開く")
    yield from wait(lambda: capture.exists() and not app.jobs.list(active=True))
    record, = [a for a in cli("app", "list") if a["path"] != str(setup)]
    check("Only the chosen EXE receives the original file in the setup drive, without changing defaults",
          record["path"] == str(different) and record["environment"] == key and not record["trusted"]
          and cli("env", "default")["id"] == default
          and capture.read_bytes().decode("utf-16le").split("\0") == ["", cli("folders", "path", document, "-e", key), ""]
          and not list((Path.home() / ".local/share/applications").glob("*.App*.desktop")))
    capture.unlink()
    yield from wait(lambda: not confirm.get_visible())
    # A previously approved EXE in this C: drive was overwritten by another
    # installer. Selecting it through the result screen must not bypass the
    # document handler's fingerprint check or reset its old grant.
    cli("app", "edit", record["id"], "--trust")
    original = app.store.get("apps", record["id"])
    assert original["trusted"]
    shutil.copyfile("build/fixtures/probe.exe", different)
    jobs = app.jobs.list()
    setup_job = next(item for item in jobs if item["path"] == str(setup))
    result = app.dialogs.form("セットアップ")
    result.present()
    app.installers.finished(result, setup_job, game=False, pending=pending)
    yield from wait(lambda: not result.spinner.get_spinning())
    yield from pick_from_gtk(different, result, PICK, "ファイルを開く")
    review = dialog()
    yield from wait(lambda: not review.spinner.get_spinning())
    check("A replaced registered EXE cannot receive the file or inherit a new grant via setup",
          review.submit_button is None and review.message.get_visible()
          and "変更" in review.message.get_text() and not capture.exists()
          and app.store.get("apps", record["id"]) == original and app.jobs.list() == jobs)
    review.close()
    # Simulate the job transition after the launcher has already returned 0.
    late = app.dialogs.form("セットアップ")
    late.present()
    waiting = dict(setup_job, phase="draining", ended=None, code=0)
    failed = dict(setup_job, phase="failed", code=0, error=diagnostics.MONO_HINT)
    with (patch.object(app.apps, "recent_programs", return_value=[]),
          patch.object(app.jobs, "get", return_value=failed)):
        app.installers.finished(late, waiting, game=False, pending=pending)
        yield from wait(lambda: "Wine Mono を追加" in labels(late), 8)
        check("A late setup failure keeps the original document and offers recovery",
              any(document.name in value for value in labels(late)) and not capture.exists()
              and app.jobs.list() == jobs and PICK not in labels(late))
    late.close()
    yield from bundled_tools(drive, setup_job)
    yield from delayed_child(drive, key)


if __name__ == "__main__":
    sys.exit(main(workflow))
