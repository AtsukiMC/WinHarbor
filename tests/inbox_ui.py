"""Check that old report settings cannot reactivate desktop authentication."""
import os
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gtk_flow import Gtk, app, check, children, click, dialog, main, page

from winharbor import report_view


def buttons(parent):
    return {w.get_label() for w in children(parent) if isinstance(w, Gtk.Button)}


def workflow():
    yield 400
    with patch.dict(os.environ, WINHARBOR_REPORT_ORIGIN="https://example.invalid"):
        page("設定")
        yield 350
        check("No reporting account in settings", "報告と通知" not in buttons(app.body))
        with patch.object(report_view, "open_page") as opened:
            click(app.body, "問題を報告")
            form = dialog()
            labels = buttons(form)
            check("Local report available", "報告ファイルを作成" in labels)
            check("No online sign-in or submission", not labels.intersection({
                "GitHub でログイン", "開発者に報告する…", "公式サイトに報告する…",
            }))
            opened.assert_not_called()
            form.close()


main(workflow)
