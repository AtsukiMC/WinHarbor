"""The app list offers actions for the current state, regardless of the program."""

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
    click,
    dialog,
    first,
    main,
    shot,
    wait,
)
from support import pe

from winharbor import desktop, packages
from winharbor.common import inspect_file


def actions(row):
    result = []
    for button in children(row):
        if isinstance(button, Gtk.Button) and button.get_visible():
            label = button.get_tooltip_text() or button.get_label()
            if not label:
                label = next(item.get_text() for item in children(button) if isinstance(item, Gtk.Label))
            result.append(label)
    return result


def running(record, links):
    job = {"id": "1" * 32, "kind": "exe", "phase": "running"}
    return app.app_row(record, {record["id"]: ([job], links)}, {})


def exercise():
    def add(path, name):
        path.parent.mkdir(parents=True, exist_ok=True)
        return app.apps.add(inspect_file(pe(path)), name=name)

    editor = add(Path.home() / "editor.exe", "Editor")
    resolve = add(Path.home() / "Blackmagic Design/DaVinci Resolve/Resolve.exe", "Resolve")
    claude = add(packages.claude_executable(app.store, editor["environment"]), "Claude")
    apps = (editor, resolve, claude)
    app.refresh()
    yield from wait(lambda: len(app.library_rows) == len(apps), 5)
    yield 350
    shot("app-rows")

    for record in apps:
        name = record["name"]
        row = first(app.app_rows, Adw.ActionRow, name)
        check(f"{name} has the standard idle actions", actions(row) == ["起動", "アプリ設定"])
        check(f"{name} has the standard running actions",
              actions(running(record, {})) == ["表示", "停止", "アプリ設定"])
        check(f"{name} does not pick a login link when multiple are active",
              actions(running(record, {"first": False, "second": True})) == ["表示", "停止", "アプリ設定"])
        linked = running(record, {"example": False})
        with patch.object(app.preferences, "configure_link") as configure:
            click(linked, "ログイン設定")
            configure.assert_called_once_with("example", record)
        check(f"{name} routes settings to the active link")

    check("No app-specific banner above the list",
          app.app_rows.get_first_child().has_css_class("programs"))
    click(first(app.app_rows, Adw.ActionRow, "Claude"), "アプリ設定")
    settings = dialog()
    yield from wait(lambda: any(isinstance(w, Gtk.Label) and w.get_text() == "claude://"
                                for w in children(settings)), 5)
    click(settings, "ログイン設定")
    consent = dialog()
    check("App settings offers login without changing the default",
          consent.get_title() == "Claude のログイン" and not desktop.link_state(app.store, "claude")["configured"])
    consent.close()
    settings.close()


if __name__ == "__main__":
    sys.exit(main(exercise))
