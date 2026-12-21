"""Exercise installed and local game discovery without a client login or network."""

import json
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
    press_shortcut,
    shot,
    wait,
)

from winharbor import heroic


def has_row(parent, name):
    return any(isinstance(w, Adw.ActionRow) and w.get_title() == name for w in children(parent))


def workflow():
    home = Path.home()
    fixture = Path("build/fixtures/probe.exe").read_bytes()
    source = home / "ゲーム & タイトル"
    source.mkdir()
    exe = source / "草原の旅.exe"
    exe.write_bytes(fixture)
    (source / "草原の旅_Data").mkdir()
    (source / "UnityCrashHandler64.exe").write_bytes(fixture)
    (source / "Setup.exe").write_bytes(fixture)
    store = source / "XboxGames" / "ひまわり" / "Content"
    store.mkdir(parents=True)
    (store / "Game.exe").write_bytes(fixture)
    folder = home / "Heroic/ひまわり"
    folder.mkdir(parents=True)
    (folder / "Summer.exe").write_bytes(fixture)
    config = home / ".config/heroic"
    catalog = config / "gog_store/installed.json"
    catalog.parent.mkdir(parents=True)
    catalog.write_text(json.dumps({"installed": [{"appName": "123", "install_path": str(folder)}]}))
    clients = {"native": (["/usr/bin/heroic"], config)}
    with patch.object(heroic, "clients", return_value=clients), \
            patch("winharbor.games._browser") as web, patch("winharbor.pc.Machine.xbox") as xbox, \
            patch("winharbor.games._run", return_value={"phase": "テスト用の起動依頼"}) as launch:
        page("ゲーム")
        yield from wait(lambda: has_row(app.body, "ひまわり"))
        yield 550
        shot("pc-games")
        press_shortcut("ctrl+f")
        field = first(app.body, Gtk.SearchEntry)
        yield from wait(lambda: app.window.get_focus() == field or app.window.get_focus().is_ancestor(field))
        field.set_text("ひま")
        field.set_position(1)
        previous = app.library.catalog
        app.refresh()
        yield from wait(lambda: app.library.catalog is not previous and has_row(app.body, "ひまわり"))
        check("Ctrl+F search and cursor survive a catalog refresh",
              first(app.body, Gtk.SearchEntry) is field and field.get_text() == "ひま" and field.get_position() == 1
              and (app.window.get_focus() == field or app.window.get_focus().is_ancestor(field)))
        field.set_text("")
        click(first(app.body, Adw.ActionRow, "Xbox PC アプリ"), "PC 版を探す")
        local = dialog()
        yield from wait(lambda: has_row(local, "ひまわり"))
        check("Local Xbox title search lists the installed Heroic copy before any launch",
              not web.called and not xbox.called and not launch.called)
        search = first(local, Gtk.SearchEntry)
        search.set_text("別のゲーム")
        yield from wait(lambda: not has_row(local, "ひまわり"))
        search.set_text("ひま")
        yield from wait(lambda: has_row(local, "ひまわり"))
        yield 350
        shot("pc-game-search", local)
        click(first(local, Adw.ActionRow, "ひまわり"), "開く")
        yield from wait(lambda: launch.called and not app.library.pending)
        launch.assert_called_once_with(["/usr/bin/heroic", "heroic://launch?appName=123&runner=gog"])
        check("Only the owning client receives the game ID", not web.called and not xbox.called)
        launch.reset_mock()
        app.dialogs.open_path(str(folder / "Summer.exe"), quick=True)
        form = dialog()
        yield from wait(lambda: not form.spinner.get_spinning())
        check("Heroic manifest does not authorize a silent redirect", not launch.called)
        click(form, "Heroic で起動")
        yield from wait(lambda: launch.called and not app.library.pending)
        launch.assert_called_once_with(["/usr/bin/heroic", "heroic://launch?appName=123&runner=gog"])
        launch.reset_mock()
        click(app.body, "フォルダーから探す")
        scan = dialog()
        directory = first(scan, Adw.EntryRow, "ゲームのフォルダー")
        directory.set_text(str(source))
        click(scan, "検索")
        yield from wait(lambda: has_row(scan, "草原の旅"))
        yield 250
        shot("game-scan", scan)
        check("Scanner ignores installers, helpers and protected Xbox packages",
              not has_row(scan, "Game") and not has_row(scan, "Setup") and not has_row(scan, "UnityCrashHandler64"))
        check("CLI finds the same file without registering it",
              [item["path"] for item in cli("games", "scan", source)["candidates"]] == [str(exe)]
              and cli("app", "list") == [])
        directory.set_text(str(folder))
        check("Changing the folder clears the previous results", not has_row(scan, "草原の旅"))
        directory.set_text(str(source))
        click(scan, "検索")
        yield from wait(lambda: has_row(scan, "草原の旅"))
        click(first(scan, Adw.ActionRow, "草原の旅"), "選択")
        yield from wait(lambda: dialog().get_title() == "Windows ファイルを開く")
        opening = dialog()
        check("Selecting a candidate shows the actual file and awaits explicit confirmation",
              not web.called and not xbox.called and not launch.called and not cli("status")
              and any(isinstance(w, Gtk.Label) and w.get_text() == str(exe) for w in children(opening)))
        opening.close()
        app.dialogs.open_path(str(store / "Game.exe"), quick=True)
        choice = dialog()
        click(choice, "PC 版を探す")
        local = dialog()
        yield from wait(lambda: has_row(local, "ひまわり"))
        check("An Xbox-managed EXE searches local copies by title without accepting it as authority",
              first(local, Gtk.SearchEntry).get_text() == "ひまわり" and not web.called
              and not xbox.called and not launch.called and not cli("status"))
        local.close()
        installer = home / "XboxInstaller.exe"
        installer.write_bytes(fixture)
        app.dialogs.open_path(str(installer))
        click(first(dialog(), Adw.ActionRow, "この PC のゲームを探す"), "選択")
        local = dialog()
        yield from wait(lambda: has_row(local, "ひまわり"))
        check("Xbox setup has a local path that does not boot Windows or start a cloud session",
              not web.called and not xbox.called and not launch.called and not cli("pc", "status")["created"])
        local.close()


if __name__ == "__main__":
    sys.exit(main(workflow))
