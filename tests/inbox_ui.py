"""Exercise the packaged GTK inbox with no network or external accounts."""
import os
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gtk_flow import Gtk, app, check, children, click, dialog, first, main, page, wait

from winharbor import report_view


def workflow():
    yield 400
    page("設定")
    yield 350
    with patch.dict(os.environ, WINHARBOR_REPORT_ORIGIN="https://example.invalid"):
        client = report_view.Inbox(app.store.paths.logs.parent)
        click(app.body, "報告と通知")
        form = dialog()
        yield from wait(lambda: not form.spinner.get_spinning())
        check("Sign-in available", any(isinstance(w, Gtk.Button) and w.get_label() == "GitHub でログイン"
                                        for w in children(form)))
        form.close()
        client.path.write_text("dummy")
        account = {"login": "tester", "items": []}
        with patch.object(report_view.Inbox, "request", return_value=account) as api:
            click(app.body, "問題を報告")
            original = dialog()
            first(original, Gtk.TextView).get_buffer().set_text("公開用テスト")
            click(original, "公式サイトに報告する…")
            form = dialog()
            yield from wait(lambda: not form.spinner.get_spinning())
            first(form, Gtk.Entry).set_text("件名")
            api.return_value = {"id": 7}
            click(form, "件名と本文を公開する")
            yield from wait(lambda: not form.spinner.get_spinning())
            api.assert_called_with("issues", {"title": "件名", "body": "公開用テスト"}, token="dummy")
            check("Only reviewed title and body sent")
            form.close()
            original.close()
            account["items"] = [{"id": 7, "resolved": 1, "seen": None, "title": "件名"}]
            api.return_value = account
            with patch.object(app, "notify") as notify:
                report_view.watch(app)
                yield from wait(lambda: notify.called)
                check("Resolution notice", "1 件解決" in notify.call_args.args[0])
                notify.call_args.kwargs["callback"]()
                form = dialog()
                yield from wait(lambda: not form.spinner.get_spinning())
                api.assert_called_with("seen", {"ids": [7]}, token="dummy")
                check("Read only after viewing")
                form.close()


main(workflow)
