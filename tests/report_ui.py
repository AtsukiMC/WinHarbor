"""Exercise the installed feedback dialog without sending any information."""

import subprocess
import sys
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gtk_flow import (
    Adw,
    Gtk,
    app,
    check,
    children,
    click,
    dialog,
    first,
    main,
    page,
    shot,
    wait,
)
from support import fake_runtime

from winharbor import report_view, reports
from winharbor.common import Problem


def log_reload():
    runtime = app.envs.register("Test Wine", fake_runtime(Path.home()) / "wine")
    environment = app.envs.create("Log checks", runtime=runtime["id"])
    job_id = app.jobs.submit(environment)
    yield from wait(lambda: app.jobs.get(job_id)["ended"] is not None)
    job = app.jobs.get(job_id)
    assert job["phase"] == "done"
    callbacks = []

    def defer_report(_compute, done, *, failed):
        callbacks.append((done, failed))

    with patch.object(app, "background", side_effect=defer_report):
        app.dialogs.log(job)
        form = dialog()
        click(form, "再読込")
        buffer = first(form, Gtk.TextView).get_buffer()
        callbacks[1][0]({"message": "", "output": "Second read"})
        callbacks[0][0]({"message": "", "output": "First read"})
        callbacks[0][1](Problem("Stale error"))
        check("Older log results and errors leave the latest log visible",
              buffer.props.text == "Second read" and not form.message.get_visible())
        click(form, "再読込")
        click(form, "再読込")
        callbacks[2][1](Problem("Stale error"))
        check("An older failure does not clear the current loading state", form.spinner.get_spinning())
        callbacks[3][1](Problem("Latest error"))
        check("The latest log failure is visible", form.message.get_label() == "Latest error")
        form.close()


def masking_status():
    jobs = [{"id": str(n) * 32, "started": 1797739200, "title": f"App {n}"} for n in (1, 2)]
    message = "説明とログを処理しました。画像も含め、保存前に内容をご確認ください。"
    with patch.object(app.jobs, "list", return_value=jobs), patch.object(app.jobs, "log", return_value="ready"):
        form = report_view.show(app, app.window)
        description, log = [w.get_buffer() for w in children(form) if isinstance(w, Gtk.TextView)]
        selector = first(form, Adw.ComboRow, "実行ログ")

        def confirmations():
            return [w for w in children(form) if isinstance(w, Gtk.Label)
                    and w.get_text() == message and w.get_visible()]

        def mask():
            for _ in range(3):
                click(form, "説明とログの個人情報を隠す")

        description.set_text("test@example.org")
        check("No confirmation before masking", not confirmations())
        mask()
        check("Repeated masking keeps one confirmation",
              "test@example.org" not in description.props.text and len(confirmations()) == 1)
        description.insert(description.get_end_iter(), " edited")
        check("Editing the description clears the confirmation", not confirmations())
        selector.set_selected(1)
        yield from wait(lambda: log.props.text == "ready")
        mask()
        check("Masking again shows the confirmation", len(confirmations()) == 1)
        log.insert(log.get_end_iter(), " edited")
        check("Editing the log clears the confirmation", not confirmations())
        mask()
        selector.set_selected(2)
        check("Choosing another log clears the confirmation", not confirmations())
        yield from wait(lambda: log.props.text == "ready")
        mask()
        selector.set_selected(0)
        check("Removing the log clears the confirmation", not confirmations())
        form.close()


def workflow():
    yield 400
    xid = str(app.window.get_surface().get_xid())
    props = subprocess.check_output(["xprop", "-id", xid, "WM_CLASS", "_GTK_APPLICATION_ID",
                                     "_NET_WM_ICON"], text=True, timeout=4)
    check("Manager desktop identity and icon", props.count("io.github.winharbor.WinHarbor") >= 3
          and "_NET_WM_ICON(CARDINAL)" in props)
    page("設定")
    yield 350
    for widget in children(app.window):
        if isinstance(widget, Gtk.ScrolledWindow):
            adjustment = widget.get_vadjustment()
            adjustment.set_value(adjustment.get_upper())
    yield 450
    shot("report-settings")
    yield 350
    click(app.body, "問題を報告")
    form = dialog()
    click(form, "報告ファイルを作成")
    check("Empty description rejected", form.message.get_visible())
    form.close()
    job = {"id": "1" * 32, "started": 1797739200, "title": "サクラエディタ"}
    with patch.object(app.jobs, "log", return_value="[WinHarbor] 起動中\n[WinHarbor] 実行中\ntoken=private"):
        form = report_view.show(app, app.window, job)
        yield from wait(lambda: not form.spinner.get_spinning())
    fields = [w.get_buffer() for w in children(form) if isinstance(w, Gtk.TextView)]
    fields[0].set_text("文書を開くと、文字が小さく表示されます。")
    check("Credentials are omitted", "private" not in fields[1].props.text)
    image = Path("winharbor/assets/icon.svg")
    with patch.object(report_view, "choose_file", side_effect=lambda _, add, **kw: add([str(image)])):
        click(form, "画像を追加")
        yield from wait(lambda: not form.spinner.get_spinning())
        check("Reject unsupported input", form.message.get_visible())
    image = Path("docs/images/welcome.png")
    with patch.object(report_view, "choose_file", side_effect=lambda _, add, **kw: add([str(image)])):
        click(form, "画像を追加")
        yield from wait(lambda: not form.spinner.get_spinning())
        click(form, "外す")
        click(form, "画像を追加")
        yield from wait(lambda: not form.spinner.get_spinning())
    yield 500
    shot("report-ready", form)
    click(form, "報告ファイルを作成")
    yield from wait(lambda: not form.spinner.get_spinning())
    shot("report-saved", form)
    path, = (app.store.paths.logs.parent / "reports").glob("*.zip")
    with zipfile.ZipFile(path) as archive:
        check("Only selected data saved", archive.namelist() == ["report.txt", "log.txt", "image-1.png"])
        check("Exact preview saved", fields[1].props.text == archive.read("log.txt").decode())
    labels = [item.get_text() for item in children(form) if isinstance(item, Gtk.Label)]
    check("Saving is clearly distinguished from posting", any("まだ送信していません" in v for v in labels))
    with patch.object(report_view, "open_page") as opened:
        click(form, "説明をコピーして GitHub を開く")
        opened.assert_called_once_with(form, reports.ISSUES)
        check("Only a fixed issue template goes into the browser URL",
              reports.ISSUES == "https://github.com/AtsukiMC/WinHarbor/issues/new?template=bug.yml")
        click(form, "報告済みの不具合を見る")
        check("Open the bug inbox", opened.call_args.args[1] == reports.INBOX)
    form.close()
    form = report_view.show(app, app.window)
    with patch.object(report_view, "open_page") as opened:
        click(form, "セキュリティの問題を非公開で報告")
        opened.assert_called_once_with(form, reports.SECURITY)
        check("Security reports never use the public issue template", reports.SECURITY.endswith("/security/advisories/new"))
    form.close()

    yield from masking_status()
    yield from log_reload()


main(workflow)
