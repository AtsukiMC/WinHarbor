"""Check the two first-run choices using a keyboard in a private Xvfb session."""

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gtk_flow import (
    Adw,
    Gtk,
    app,
    check,
    check_width,
    children,
    cli,
    click,
    file_chooser_window,
    main,
    page,
    press_shortcut,
    select_action,
    shot,
    wait,
    wait_for_picker,
)


def action(title):
    for item in children(app.app_rows):
        if not isinstance(item, Gtk.Button) or not item.get_mapped() or not item.get_sensitive():
            continue
        if any(isinstance(label, Gtk.Label) and label.get_text() == title for label in children(item)):
            return item
    raise AssertionError(f"Missing button: {title}")


def inside_window(widget):
    ok, rect = widget.compute_bounds(app.window)
    return (ok and rect.get_width() > 0 and rect.get_height() > 0
            and rect.get_x() >= 0 and rect.get_y() >= app.header.get_height()
            and rect.get_x() + rect.get_width() <= app.window.get_width()
            and rect.get_y() + rect.get_height() <= app.window.get_height())


def open_from_keyboard(label, picker, shot_name):
    for _ in range(20):
        press_shortcut("Tab")
        yield 150
        if app.window.get_focus() == action(label):
            break
    else:
        raise AssertionError(f"Tab did not reach {label}")
    yield 400
    shot(shot_name)
    press_shortcut("space")
    window = yield from wait_for_picker(10)
    check("Tab and Space open " + picker + " via " + label, picker in window.group(0))
    yield 350
    subprocess.run(["xdotool", "windowfocus", window[1], "key", "Escape"], timeout=6, check=True)
    yield from wait(lambda: not file_chooser_window(), 10)
    yield 300
    check("Escape returns to the empty manager after " + label,
          app.window.get_visible() and not app.apps.list() and not app.jobs.list() and not app.envs.list())


def workflow():
    yield from wait(lambda: app.window and not app.scanning)
    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
    zoom = os.environ.get("WINHARBOR_TEST_SCALE", "1")
    settings = Gtk.Settings.get_default()
    dpi = round(96 * 1024 * float(zoom))
    settings.set_property("gtk-xft-dpi", dpi)
    yield 250
    check(f"GTK text DPI set to {dpi / 1024:g}", settings.get_property("gtk-xft-dpi") == dpi)
    for width, height in [(1536, 1024), (390, 630), (340, 360)]:
        app.window.set_default_size(width, height)
        yield 650
        surface = app.window.get_surface()
        program = action("アプリを選ぶ")
        documents = action("文書や画像を開く")
        check(f"{width}x{height} at text scale {zoom}, choices mapped and enabled",
              (surface.get_width(), surface.get_height()) == (width, height)
              and program != documents and inside_window(program) and inside_window(documents)
              and not app.search_box.get_visible() and not app.primary.get_visible())
        shot(f"welcome-{width}")
    yield from open_from_keyboard("アプリを選ぶ", "Windows アプリを選ぶ", "keyboard-app")
    yield from open_from_keyboard("文書や画像を開く", "Windows アプリで開くファイルを選択", "keyboard-document")
    app.window.set_default_size(1024, 680)
    style.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    yield 1200
    check("Dark appearance with both actions", style.get_dark() and action("アプリを選ぶ") and action("文書や画像を開く"))
    shot("welcome-dark")
    welcome = next(w for w in children(app.app_rows) if isinstance(w, Adw.StatusPage))
    check("Enlarging the window restores the icon and the original instructions",
          welcome.get_paintable() and ".exe、.msi、.zip をここにドロップしても開けます。" in welcome.get_description())
    for exe in ("probe.exe", "helper.exe"):
        cli("app", "add", Path("build/fixtures", exe).resolve())
    app.refresh()
    yield from wait(lambda: not app.scanning and app.search_box.get_visible())
    app.window.set_default_size(340, 360)
    yield 500
    app.search_box.set_text("no-match")
    yield from wait(lambda: app.filter == "no-match")
    yield 650
    shot("compact-search")
    check("The reset button stays visible on a short empty result page", inside_window(action("すべて表示")))
    click(app.body, "すべて表示")
    yield from wait(lambda: not app.filter and not app.search_box.get_text())
    check("Resetting shows both original apps", len(app.library_rows) == 2 and not app.jobs.list())
    cli("games", "add", "テストゲーム", "--installed")
    page("ゲーム")
    yield from wait(lambda: app.library.catalog and app.library.catalog["saved"])
    yield 400
    check_width("Games with a saved Windows game")
    shot("compact-games")
    app.library.search.set_text("てすと")
    before = app.library.revision
    yield from select_action("更新")
    yield from wait(lambda: app.library.revision > before)
    check("Compact refresh keeps the game search without starting a game",
          app.library.search.get_text() == "てすと" and not app.jobs.list())
    app.window.set_default_size(760, 630)
    yield 550
    check_width("Games at intermediate width")
    check("The sidebar adapts to text size and keeps the selected page",
          app.split.get_collapsed() == (dpi > 96 * 1024)
          and any(isinstance(w, Gtk.Label) and w.get_text() == "ゲーム" for w in children(app.nav.get_selected_row()))
          and app.library.search.get_text() == "てすと")
    app.window.set_default_size(340, 360)
    yield 500
    page("ランタイム")
    yield 400
    check_width("Runtimes")
    before = app.probe_number
    yield from select_action("再確認")
    check("The secondary page has a working refresh action", app.probe_number > before)
    click(app.header, "設定に戻る")
    check("Back restores the compact sidebar button",
          app.heading.get_title() == "設定" and app.menu_button.get_visible() and not app.back.get_visible())


if __name__ == "__main__":
    sys.exit(main(workflow))
