"""Exercise the packaged controls without connecting to GitHub or starting Resolve."""

import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gtk_flow import Gtk, app, check, children, click, dialog, main, page, shot, wait

from winharbor import ICON_NAME, VERSION, diagnostics, updates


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

    with (patch.object(diagnostics, "RESOLVE_LINUX", Path("/usr/bin/true")),
          patch("winharbor.games.launch_resolve") as native):
        form = app.dialogs.form("起動")
        form.present()
        retries = []
        app.dialogs.resolve_gpu(form, lambda: retries.append(True))
        prompt = dialog()
        yield 400
        shot("gpu-help", prompt)
        check("The native app is optional and no launch is automatic", not native.called and not retries)
        click(prompt, "Windows 版を再試行")
        check("Retry stays on Windows", retries == [True] and not native.called)
        form = app.dialogs.form("起動")
        form.present()
        app.dialogs.resolve_gpu(form, lambda: retries.append(True))
        prompt = dialog()
        click(prompt, "Linux 版を起動")
        yield from wait(lambda: not prompt.get_visible())
        check("Explicit Linux choice starts just one native app", native.call_count == 1 and retries == [True])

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
