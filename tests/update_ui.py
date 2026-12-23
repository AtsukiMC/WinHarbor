"""Exercise the packaged controls without connecting to GitHub or starting Resolve."""

import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gtk_flow import Gtk, app, check, children, click, dialog, main, page, shot, wait

from winharbor import ICON_NAME, VERSION, updates


def labels(form):
    return [w.get_text() for w in children(form) if isinstance(w, Gtk.Label)]


def workflow():
    yield 400
    check("The dock uses the refreshed icon name", app.window.get_icon_name() == ICON_NAME)
    page("設定")
    with patch.object(updates, "latest", return_value=None):
        click(app.body, "更新を確認")
        form = dialog()
        yield from wait(lambda: not form.spinner.get_spinning())
        check("Current version is reported", "利用できる更新はありません。" in labels(form))
        form.close()
    release = updates.Release("99.0.0", 1, 20, "a" * 64)
    with (patch.object(updates, "latest", return_value=release), patch.object(updates, "apply") as apply):
        click(app.body, "更新を確認")
        form = dialog()
        yield from wait(lambda: not form.spinner.get_spinning())
        check("Update waits for the user's decision", not apply.called and any(VERSION in v for v in labels(form)))
        click(form, "キャンセル")
        check("No update after cancellation", not apply.called)

    with (patch.object(updates, "latest", return_value=release),
          patch.object(updates, "install_source", return_value="system"),
          patch.object(updates, "apply") as apply):
        click(app.body, "更新を確認")
        form = dialog()
        yield from wait(lambda: not form.spinner.get_spinning())
        check("System packages lead to the release page without a shadow install",
              "システムのパッケージ" in labels(form) and "配布ページを開く" in labels(form)
              and "更新する" not in labels(form) and not apply.called)
        form.close()
    click(app.body, "ログの管理")
    form = dialog()
    yield from wait(lambda: not form.spinner.get_spinning())
    check("Log retention is opt-in and the usage is visible",
          any("MiB" in label for label in labels(form)) and "自動で削除しない" in labels(form))
    click(form, "キャンセル")

    with patch("winharbor.resolve.prepare") as prepare:
        retries = []
        for action in ("追加せずに起動", "準備して起動"):
            form = app.dialogs.form("起動")
            form.present()
            previous = len(retries)
            app.dialogs.resolve_gpu(form, lambda: retries.append(True), "test")
            prompt = dialog()
            yield 400
            shot("gpu-help", prompt)
            check("No automatic setup or launch", not prepare.called and len(retries) == previous)
            click(prompt, action)
            yield from wait(lambda prompt=prompt: not prompt.get_visible())
            check("Exactly one Windows launch", len(retries) == previous + 1)
            check("Only install on request", prepare.call_count == int(action == "準備して起動"))
        form = app.dialogs.form("起動")
        form.present()
        app.dialogs.resolve_gpu(form, lambda: retries.append(True))
        prompt = dialog()
        click(prompt, "もう一度起動")
        check("Retry without installing", len(retries) == 3 and prepare.call_count == 1)

    with (patch.object(updates, "latest", return_value=release), patch.object(updates, "apply") as apply):
        click(app.body, "更新を確認")
        form = dialog()
        yield from wait(lambda: not form.spinner.get_spinning())
        click(form, "更新する")
        yield from wait(lambda: not form.spinner.get_spinning())
        apply.assert_called_once_with(release, app.jobs)
        check("Success explains how to open the new version", any("更新が完了" in v for v in labels(form)))


if __name__ == "__main__":
    sys.exit(main(workflow))
