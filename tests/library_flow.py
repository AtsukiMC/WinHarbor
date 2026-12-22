"""Install a real MSI outside the default drive. Click, open a document and remove the menu entry."""

import os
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
    first,
    main,
    page,
    shot,
    wait,
)

from winharbor.widgets import Gdk, Gio

NAME = "Document Probe"


def visible():
    return any(isinstance(w, Adw.ActionRow) and w.get_title() == NAME for w in children(app.app_rows))


def workflow():
    cli("env", "prepare")
    default = Path(cli("env", "path", cli("env", "default")["id"]))
    extra = cli("env", "create", "別の場所")
    key = extra["id"]
    setup = cli("open", "build/fixtures/menu.msi", "-e", key, "--wait-env", "--", "/qn")
    check("Real MSI ran in the non-default prefix", setup["phase"] == "done" and not setup["code"])
    prefix = Path(cli("env", "path", key))
    target = prefix / "drive_c/Program Files (x86)/Menu Probe/Document Probe.exe"
    check("Windows Installer wrote the expected EXE",
          target.read_bytes() == Path("build/fixtures/arguments.exe").read_bytes())
    address = r"C:\Program Files (x86)\Menu Probe\Document Probe.exe"
    check("The CLI finds the only copy on another drive and converts both ways",
          cli("folders", "path", target) == address and cli("folders", "locate", address) == str(target))
    page("フォルダー")
    yield from wait(lambda: app.folders.location and app.folders.location.get_mapped())
    check("No drive selection required", not first(app.body, Gtk.Expander).get_expanded())
    app.folders.location.set_text(address)
    revealed = []
    with patch.object(app.folders, "_reveal", side_effect=revealed.append):
        click(app.body, "場所を開く")
        yield from wait(lambda: bool(revealed))
    check("GUI location lookup selected the right EXE to reveal, not run", revealed == [target])
    page("アプリ")
    found = cli("app", "discover", "--menu")
    check("A real Windows Start Menu link resolves to the installed EXE",
          [row["path"] for row in found] == [str(target)] and found[0]["environment"] == key)
    app.refresh()
    yield from wait(visible)
    yield 300
    check("Discovery only shows a candidate without running or registering it",
          all(a["path"] != str(target) for a in cli("app", "list")) and len(cli("status", "--all")) == 2)
    shot("library-wide")
    app.window.set_default_size(390, 640)
    yield from wait(lambda: app.split.get_collapsed())
    yield 400
    check("Resizing after a folder lookup keeps the apps page",
          app.heading.get_title() == "アプリ" and app.app_rows.get_mapped())
    shot("library-narrow")
    installer_list = first(app.app_rows, Gtk.Expander)
    check("Completed installers stay out of the program list", not installer_list.get_expanded())
    installer_list.set_expanded(True)
    check("The actual installer remains accessible", first(app.app_rows, Adw.ActionRow, "menu"))
    installer_list.set_expanded(False)
    note = Path.home() / "未登録.txt"
    note.write_text("unchanged")
    row = first(app.app_rows, Adw.ActionRow, NAME)
    receiver = next(c for c in row.observe_controllers() if isinstance(c, Gtk.DropTarget))
    selection = Gdk.FileList.new_from_list([Gio.File.new_for_path(str(note))])
    assert receiver.emit("drop", selection, 0.0, 0.0)
    approval = dialog()
    yield from wait(lambda: approval.submit_button is not None)
    approval.close()
    check("Cancelling a drop on a menu candidate leaves it unregistered",
          all(a["path"] != str(target) for a in cli("app", "list")) and note.read_text() == "unchanged")
    click(first(app.app_rows, Adw.ActionRow, NAME), "アプリの詳細")
    info = dialog()
    yield 200
    shot("program-details", info)
    click(info, "一覧から隠す")
    yield from wait(lambda: not visible())
    check("Hiding a suggestion does not remove the installed program", target.exists() and not cli("app", "discover", "--menu"))

    app.window.set_default_size(1024, 680)
    yield from wait(lambda: not app.split.get_collapsed())
    click(app.body, "インストール済みを探す")
    search = dialog()
    yield from wait(lambda: not search.spinner.get_spinning())
    yield 300
    shot("library-search", search)
    check("Hidden programs remain available in global search",
          first(search, Adw.ActionRow, NAME) and not first(search, Gtk.Expander).get_expanded())
    click(first(search, Adw.ActionRow, NAME), "起動")
    marker = prefix / "drive_c/arguments.bin"
    yield from wait(lambda: marker.exists() and not app.jobs.list(active=True))
    record, = [entry for entry in cli("app", "list") if entry["path"] == str(target)]
    check("Open launched the unchanged EXE in the original prefix without shortcut arguments",
          marker.read_bytes() == b"\0\0" and record["environment"] == key
          and not (default / "drive_c/arguments.bin").exists())
    yield from wait(visible)
    document = Path.home() / "日本語 & Linux の文書.txt"
    document.write_text("Linux", encoding="utf-8")
    files = Gdk.FileList.new_from_list([Gio.File.new_for_path(str(document))])
    assert app.open_drop(app.drop_target, files, 0.0, 0.0)
    chooser = dialog()
    yield from wait(lambda: not chooser.spinner.get_spinning() and not chooser.status.get_visible())
    check("The document chooser excludes the installer",
          [w.get_title() for w in children(chooser) if isinstance(w, Adw.ActionRow)] == [NAME])
    yield 350
    shot("choose-app", chooser)
    click(first(chooser, Adw.ActionRow, NAME), "選択")
    confirmation = dialog()
    yield from wait(lambda: confirmation.submit_button is not None)
    document.write_text("changed", encoding="utf-8")
    click(confirmation, "開く")
    check("A changed document is rejected before starting another job",
          confirmation.message.get_visible() and marker.read_bytes() == b"\0\0")
    confirmation.close()
    app.open_selection(document)
    chooser = dialog()
    yield from wait(lambda: not chooser.spinner.get_spinning() and not chooser.status.get_visible())
    click(first(chooser, Adw.ActionRow, NAME), "選択")
    confirmation = dialog()
    yield from wait(lambda: confirmation.submit_button is not None)
    click(confirmation, "開く")
    yield from wait(lambda: marker.stat().st_size > 2 and not app.jobs.list(active=True))
    check("A Linux document arrives at the real Windows process as a single argument",
          marker.read_bytes().decode("utf-16le").split("\0") == ["", cli("folders", "path", document, "-e", key), ""])
    yield from wait(lambda: not confirmation.get_visible())
    click(first(app.app_rows, Adw.ActionRow, NAME), "アプリ設定")
    settings = dialog()
    click(settings, "アプリ登録を解除")
    prompt = next(w for w in Gtk.Window.list_toplevels() if isinstance(w, Adw.MessageDialog) and w.get_visible())
    click(prompt, "登録解除")
    yield from wait(lambda: not prompt.get_visible() and not settings.get_visible(), 5)
    yield from wait(lambda: not visible())
    check("Unregistering does not immediately re-suggest the same program", not cli("app", "discover", "--menu"))
    check("No automatic desktop integration was written",
          not list((Path(os.environ["XDG_DATA_HOME"]) / "applications").glob("*.App*.desktop")))
    second = Path.home() / "二つ目のセットアップ.msi"
    shutil.copyfile("build/fixtures/menu.msi", second)
    cli("app", "add", second, "--args", '["/qn"]')
    app.dialogs.open_path(second)
    prompt = dialog()
    click(prompt, "インストール")
    yield from wait(lambda: any(isinstance(w, Adw.ActionRow) and w.get_title() == NAME for w in children(prompt)))
    yield 200
    shot("open-installed", prompt)
    click(first(prompt, Adw.ActionRow, NAME), "起動")
    default_marker = default / "drive_c/arguments.bin"
    yield from wait(lambda: default_marker.is_file() and not app.jobs.list(active=True))
    check("The setup result opens the installed program directly on its own drive",
          default_marker.read_bytes() == b"\0\0" and marker.stat().st_size > 2)
    paths = cli("open", "build/fixtures/paths.msi", "-e", key, "--wait-env", "--", "/qn")
    assert paths["phase"] == "done" and not paths["code"]
    registered = prefix / "drive_c/Program Files (x86)/Registry Probe/Photo Viewer.exe"
    assert registered.read_bytes() == Path("build/fixtures/arguments.exe").read_bytes()
    tool = registered.with_name("Note Tool.exe")
    check("App Paths accepts an omitted extension and restores the original filename on disk",
          tool.read_bytes() == Path("build/fixtures/helper.exe").read_bytes()
          and any(row["path"] == str(tool) and row["environment"] == key
                  for row in cli("app", "discover", "--menu")))
    check("MSI registered an App Paths target without a Start Menu shortcut",
          any(row["path"] == str(registered) and row["environment"] == key
              for row in cli("app", "discover", "--menu"))
          and not any(row["path"] == str(registered) for row in cli("app", "list")))
    page("アプリ")
    app.refresh()
    yield from wait(lambda: any(isinstance(w, Adw.ActionRow) and w.get_title() == "Photo Viewer"
                                for w in children(app.app_rows)))
    yield 250
    shot("app-paths")
    marker.unlink()
    click(first(app.app_rows, Adw.ActionRow, "Photo Viewer"), "起動")
    yield from wait(lambda: marker.is_file() and not app.jobs.list(active=True))
    check("The visible App Paths candidate ran in its original non-default prefix",
          marker.read_bytes() == b"\0\0" and any(a["path"] == str(registered) and a["environment"] == key
                                                 for a in cli("app", "list")))
    subprocess.run(["desktop-file-validate", *Path(os.environ["XDG_DATA_HOME"]).glob("applications/*.desktop")],
                   timeout=5, check=True)


if __name__ == "__main__":
    sys.exit(main(workflow))
