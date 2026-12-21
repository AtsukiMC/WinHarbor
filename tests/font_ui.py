"""Use an offline copy of the verified Noto package through the packaged GTK dialog."""

import os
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
    first,
    main,
    page,
    shot,
    wait,
)

from winharbor import components


def confirm(response):
    prompt, = [w for w in Gtk.Window.list_toplevels() if isinstance(w, Adw.MessageDialog) and w.get_visible()]
    assert "Noto CJK" in prompt.get_body() and "61.2 MB" in prompt.get_body()
    click(prompt, response)
    yield from wait(lambda: not prompt.get_visible(), 5)


def workflow():
    assert Path.home() == Path("/tmp/winharbor-qa.offline/home") and os.getuid() != 0
    cli("env", "prepare")
    env = cli("env", "default")["id"]
    assert cli("env", "fonts", env)["system_noto"] is False
    page("設定")
    click(app.body, "文字と表示を開く")
    form = dialog()
    yield from wait(lambda: form.submit_button is not None)
    size = first(form, Adw.ComboRow, "表示サイズ")
    size.set_selected(1)
    yield 250
    shot("font-offer", form)
    fetch = components.fetch

    def local_package(source, target, progress, local):
        assert local is None and source == components.CATALOG["noto"].sources[0]
        return fetch(source, target, progress, Path("/inputs"))

    with patch.object(components, "fetch", side_effect=local_package) as request:
        click(form, "追加…")
        yield from confirm("キャンセル")
        check("Cancelling the font download does not fetch or install anything",
              not request.called and not cli("env", "fonts", env)["noto"])
        click(form, "追加…")
        yield from confirm("追加")
        yield from wait(lambda: any(isinstance(w, Adw.ActionRow) and w.get_title() == "日本語フォント"
                                    for w in children(form)))
        request.assert_called_once()
    check("Font installation preserved the unsaved scaling choice", size.get_selected() == 1)
    yield 200
    shot("font-added", form)
    click(form, "保存")
    yield from wait(lambda: not form.get_visible())
    status = cli("env", "fonts", env)
    check("The same Windows environment reports the new fonts and scale",
          status["noto"] and not status["system_noto"] and status["scale"] == 125)
    click(app.body, "文字と表示を開く")
    form = dialog()
    yield from wait(lambda: form.submit_button is not None)
    check("A private installation does not prompt for a second download",
          "追加済み" in first(form, Adw.ActionRow, "日本語フォント").get_subtitle())


if __name__ == "__main__":
    sys.exit(main(workflow))
