"""Operate the packaged GTK components and verify the same records with the installed CLI."""

import json
import logging
import os
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path
from unittest.mock import patch

from PIL import ImageGrab

ROOT = Path(os.environ["WINHARBOR_TEST_ROOT"])
assert ROOT in Path.home().parents and str(ROOT).startswith("/tmp/winharbor-qa.")
assert os.getuid() != 0
OUT = Path("build/ui")
OUT.mkdir(parents=True, exist_ok=True)
PROGRAM = Path.home() / ".local/bin/winharbor"


def installed_components():
    subprocess.run(["dist/winharbor", "install"], check=True)
    sys.path.insert(0, str(PROGRAM))
    from winharbor.ui import Harbor
    from winharbor.widgets import Adw, Form, GLib, Gtk
    return Harbor(), Adw, Form, GLib, Gtk


app, Adw, Form, GLib, Gtk = installed_components()
passed = []
uncaught = []


def check(name, condition=True):
    if not condition:
        raise AssertionError(name)
    passed.append(name)
    print("PASS", name, flush=True)


def cli(*args):
    result = subprocess.run([PROGRAM, "--json", *args], check=False, capture_output=True, text=True, timeout=40)
    if result.returncode:
        raise RuntimeError(result.stderr + result.stdout)
    return json.loads(result.stdout)


def children(widget):
    yield widget
    child = widget.get_first_child()
    while child:
        yield from children(child)
        child = child.get_next_sibling()


def first(widget, kind, title=None):
    for item in children(widget):
        if isinstance(item, kind) and (title is None or item.get_title() == title):
            return item
    raise AssertionError(f"{kind} {title} missing")


def click(widget, title):
    for item in children(widget):
        if not isinstance(item, Gtk.Button) or not item.get_visible() or not item.get_sensitive():
            continue
        if (item.get_label() == title or item.get_tooltip_text() == title
                or any(isinstance(part, Gtk.Label) and part.get_text() == title for part in children(item))):
            item.emit("clicked")
            return
    raise AssertionError(f"button not found: {title}")


def dialog():
    return next(window for window in app.get_windows() if isinstance(window, Form) and window.get_visible())


def page(title):
    section = "設定" if title in ("実行環境", "ランタイム", "ログ") else title
    target = next(item for item in children(app.nav) if isinstance(item, Gtk.ListBoxRow)
                  and any(isinstance(label, Gtk.Label) and label.get_text() == section for label in children(item)))
    app.nav.select_row(target)
    target.emit("activate")
    assert app.heading.get_title() == section
    if section != title:
        click(app.body, title + "を開く")
        assert app.back.get_visible()
    assert app.heading.get_title() == title


def check_width(title):
    width = app.window.get_width()
    minimum = app.overlay.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
    # Long row subtitles can push a suffix past the edge even if the overall
    # requested width fits. Check the actual button bounds after allocation.
    for widget in children(app.body):
        if isinstance(widget, Gtk.Button) and widget.get_mapped():
            ok, rect = widget.compute_bounds(app.window)
            assert ok and 0 <= rect.get_x() <= width - rect.get_width(), (title, widget.get_tooltip_text())
    check(f"{title} fits the available {width}px, including the window controls",
          minimum <= width and app.overlay.get_width() <= width)


def select_action(title):
    menu = first(app.actions, Gtk.MenuButton)
    menu.popup()
    popup = menu.get_popover()
    yield from wait(popup.get_mapped)
    click(popup, title)
    yield from wait(lambda: not popup.get_mapped())


def shot(name, window=None):
    window = window or app.window
    assert not any(w.get_visible() and w is not window and isinstance(w, Adw.MessageDialog)
                   for w in Gtk.Window.list_toplevels()), "Another dialog covers the capture"
    surface = window.get_surface()
    width, height = surface.get_width(), surface.get_height()
    assert width > 100 and height > 100
    ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=(0, 0, width, height)).save(OUT / f"{name}.png")


def wait(condition, timeout=45):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("UI did not reach expected state")
        yield 125


def file_chooser_window():
    tree = subprocess.check_output(["xwininfo", "-root", "-tree"], text=True, timeout=6)
    return re.search(r'(0x[0-9a-f]+) "(?:ファイルを開く|Windows アプリを選ぶ|Windows アプリで開くファイルを選択|Open File|Open)"', tree)


def wait_for_picker(timeout):
    # X11 can report a title before the window accepts keyboard focus.
    yield from wait(file_chooser_window, timeout)
    window = file_chooser_window()
    yield from wait(lambda: "Map State: IsViewable" in subprocess.check_output(
        ["xwininfo", "-id", window[1]], text=True, timeout=4), 8)
    return window


def verify_large_library():
    from winharbor.ui import APP_BATCH

    sample = next(item for item in app.apps.list() if item["name"] == "メモ帳")
    records = [dict(sample, id=f"{i:032x}", name=f"登録例 {i}") for i in range(1000)]
    search = app.search_box

    def rows():
        return [w.get_title() for w in children(app.app_rows) if isinstance(w, Adw.ActionRow)]

    with patch.object(app.apps, "list", return_value=records) as reads, \
            patch.object(app.jobs, "recent_failures", return_value={}) as history:
        app.refresh_apps()
        check("Large library creates only the initial batch of GTK rows", len(rows()) == APP_BATCH)
        click(app.body, f"さらに {APP_BATCH} 件を表示")
        check("More results remain accessible", len(rows()) == 2 * APP_BATCH)
        search.set_text("登録例 999")
        app.search(search)
        check("Search covers every record without querying jobs or apps again",
              rows() == ["登録例 999"] and reads.call_count == history.call_count == 1)
        search.set_text("")
        app.search(search)
    app.refresh_apps()


def press_shortcut(key):
    subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "^WinHarbor$",
                    "windowfocus", "key", key], check=True, timeout=5)


def pick_from_gtk(path, parent, button, expected):
    # This is the disposable X server's clipboard, never the user's desktop.
    def key(value):
        subprocess.run(["xdotool", "key", value], check=True, timeout=6)

    click(parent, button)
    window = (yield from wait_for_picker(15))[1]
    subprocess.run(["xdotool", "windowfocus", window], check=True, timeout=6)
    yield 500
    key("ctrl+l")
    yield 300
    app.window.get_clipboard().set(str(path))
    key("ctrl+v")
    yield 500
    if button == "アプリを選ぶ":
        ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=(0, 0, 1100, 800)).save(OUT / "file-picker.png")
    key("Return")
    yield from wait(lambda: any(isinstance(win, Form) and win.get_visible() and win.get_title() == expected
                               for win in app.get_windows()), 12)
    if expected == "アプリを選ぶ":
        check("The document picker preserved the exact file and requested only its format",
              dialog().pending.checked_paths() == [str(path)] and dialog().pending.precise)
        return
    if expected == "Windows アプリを開く":
        advanced = first(dialog(), Gtk.Expander)
        check("Technical settings are initially collapsed", not advanced.get_expanded())
        advanced.set_expanded(True)
    if expected == "ZIP からアプリを追加":
        yield from wait(lambda: dialog().submit_button is not None)
        advanced = next(w for w in children(dialog()) if isinstance(w, Gtk.Expander) and w.get_label() == "詳細設定")
        advanced.set_expanded(True)
    check(f"Native file picker passed the exact path to {expected}",
          any(isinstance(w, Gtk.Label) and w.get_text() == str(path) for w in children(dialog())))
    if expected in ("Windows アプリを開く", "ZIP からアプリを追加"):
        advanced.set_expanded(False)


def drag_from_gtk(file):
    """Use a real GTK drag source on the test display, without touching the user's desktop."""
    from winharbor.widgets import Gdk, Gio

    source = Gtk.Window(application=app, title="Test file source", default_width=220, default_height=175)
    target = Gtk.Label(label=file.name)
    source.set_child(target)
    drag = Gtk.DragSource(actions=Gdk.DragAction.COPY)
    files = Gdk.FileList.new_from_array([Gio.File.new_for_path(str(file))])
    drag.set_content(Gdk.ContentProvider.new_for_value(files))
    target.add_controller(drag)
    source.present()
    yield 400

    def mouse(*args):
        subprocess.run(["xdotool", *args], check=True, timeout=6)

    try:
        mouse("search", "--onlyvisible", "--name", "^Test file source$", "windowmove", "1170", "125")
        yield 350
        mouse("mousemove", "1280", "220", "mousedown", "1")
        for x in (1240, 1180, 1070, 970, 810, 630):
            yield 160
            mouse("mousemove", str(x), "235")
        yield 400
    finally:
        mouse("mouseup", "1")
    yield 400
    source.close()
    yield from wait(lambda: any(isinstance(w, Form) and w.get_visible() for w in app.get_windows()), 8)
    form = dialog()
    check("Dropping one local file on the manager opens the exact path for approval",
          form.get_title() == "Windows アプリを開く"
          and any(isinstance(w, Gtk.Label) and w.get_text() == str(file) for w in children(form))
          and not app.apps.list() and not app.jobs.list())
    form.close()
    many = Gdk.FileList.new_from_array([Gio.File.new_for_path(str(file))] * 2)
    remote = Gdk.FileList.new_from_array([Gio.File.new_for_uri("https://example.invalid/file.exe")])
    for invalid in (many, remote):
        assert not app.open_drop(app.drop_target, invalid, 0, 0)
    check("Multiple and remote drops cannot trigger a launch", not app.apps.list() and not app.jobs.list())


def verify_installer_result(*, game=False):
    from shutil import copyfile

    setup = Path.home() / "新しい アプリ.msi"
    copyfile("build/fixtures/probe.msi", setup)
    default = cli("env", "default")
    cli("app", "add", setup, "-e", default["id"], "--args", '["/qn"]')
    if game:
        from winharbor.widgets import Gdk, Gio
        page("ゲーム")
        files = Gdk.FileList.new_from_array([Gio.File.new_for_path(str(setup))])
        assert app.open_drop(app.drop_target, files, 0, 0)
    else:
        app.dialogs.open_path(str(setup))
    form = dialog()
    if game:
        yield 350
        first(form, Gtk.Expander).set_expanded(True)
        check("Installer inherits the choice from Games", first(form, Adw.SwitchRow, "ゲーム用 DirectX").get_active())
    click(form, "インストール")
    yield from wait(lambda: form.message.get_visible() or any(
        isinstance(widget, Adw.ActionRow) and widget.get_title() == "helper" for widget in children(form)), 90)
    if form.message.get_visible():
        raise AssertionError(form.message.get_text())
    yield 450
    shot("new-game" if game else "new-program", form)
    executable = Path(cli("env", "path", default["id"])) / "drive_c/Program Files (x86)/WinHarbor Probe/helper.exe"
    check("New applications appear after MSI completion without a manual search or automatic registration",
          executable.read_bytes() == Path("build/fixtures/helper.exe").read_bytes()
          and not any(a["path"] == str(executable) for a in cli("app", "list")))
    menu = first(form, Adw.SwitchRow, "選んだアプリを Linux のメニューにも追加")
    assert not menu.get_active()
    menu.set_active(True)
    click(first(form, Adw.ActionRow, "helper"), "ゲームに追加" if game else "一覧に追加")
    yield from wait(lambda: not form.get_visible())
    check("One click adds the actual EXE to the same environment, without launching it",
          any(a["path"] == str(executable) and a["environment"] == default["id"]
              and bool(a["game"]) == game for a in cli("app", "list"))
          and not any(j["path"] == str(executable) for j in cli("status", "--all")))
    added = next(item for item in cli("app", "list") if item["path"] == str(executable))
    entries = Path(os.environ["XDG_DATA_HOME"]) / "applications"
    entry, = entries.glob(f'*.App{added["id"]}.desktop')
    check("The optional menu entry refers only to the selected product",
          f'desktop --app {added["id"]}' in entry.read_text() and not added["trusted"])


def game_install():
    folder = os.environ.get("COMPONENT_DIR")
    if not folder or not Path(folder).is_dir():
        raise RuntimeError("Specify COMPONENT_DIR with the Wine and DirectX packages. See docs/TESTING.md.")
    for component in ("wine", "directx"):
        cli("component", "install", component, "--from-dir", folder)
    cli("env", "prepare")
    default = cli("env", "default")
    assert default["version"].startswith("11.")
    drive = Path(cli("env", "path", default["id"])) / "drive_c"
    yield from verify_installer_result(game=True)
    check("MSI remains an ordinary installer", not any(
        a["game"] and a["arch"] == "msi" for a in cli("app", "list")))
    page("ゲーム")
    yield from wait(lambda: any(isinstance(item, Adw.ActionRow) and item.get_title() == "helper"
                                for item in children(app.body)))
    marker = drive / "direct.txt"
    assert not marker.exists()
    click(first(app.body, Adw.ActionRow, "helper"), "起動")
    yield from wait(lambda: marker.exists() and not cli("status"), 80)
    started = cli("status", "--all")[0]
    check("Newly installed 32-bit EXE launches from Games in the original 64-bit environment",
          started["phase"] == "done" and started["code"] == 0 and started["environment"] == default["id"]
          and marker.read_text(encoding="utf-16le") == "x86")
    check("No uncaught GTK errors", not uncaught)


def exercise():
    yield 750
    check("Manager opened from installed archive", app.window and app.window.get_visible())
    shot("empty")
    check("Initial empty state", first(app.body, Adw.StatusPage).get_title() == "Windows アプリを追加")
    navigation = [first(item, Gtk.Label).get_text() for item in children(app.nav)
                  if isinstance(item, Gtk.ListBoxRow)]
    check("No search or runtime controls before adding the first app",
          not app.search_box.get_visible() and not app.primary.get_visible()
          and navigation == ["アプリ", "ゲーム", "ファイルセット", "フォルダー", "実行状況", "設定"])
    yield from drag_from_gtk(Path("build/fixtures/probe.exe").resolve())
    yield 400
    press_shortcut("ctrl+o")
    picker = yield from wait_for_picker(12)
    yield 450
    subprocess.run(["xdotool", "windowfocus", picker[1], "key", "Escape"], check=True, timeout=5)
    yield from wait(lambda: not file_chooser_window(), 8)
    check("Ctrl+O opens the chooser and cancellation leaves the library empty", not app.apps.list())
    page("実行環境")
    click(app.header, "設定に戻る")
    check("Settings subpages have a working back button",
          not app.back.get_visible() and app.heading.get_title() == "設定")
    page("実行環境")
    click(app.actions, "環境を作成")
    form = dialog()
    yield 320
    click(form, "作成")
    check("Reject empty environment name", form.message.get_visible() and not app.envs.list())
    arch = first(form, Adw.ComboRow, "アーキテクチャ")
    check("Short architecture label with separate 32-bit compatibility guidance",
          arch.get_selected_item().get_string() == "64 bit" and any(
              isinstance(w, Gtk.Label) and "32 bit アプリ" in w.get_text() for w in children(form)))
    yield 200
    shot("invalid", form)
    first(form, Adw.EntryRow, "環境名").set_text("標準環境")
    first(form, Adw.SwitchRow).set_active(True)
    click(form, "作成")
    yield 420
    check("Corrected entry clears error and shows progress",
          not form.message.get_visible() and form.spinner.get_spinning())
    shot("initializing", form)
    yield from wait(lambda: not form.get_visible() or form.message.get_visible(), 180)
    if form.message.get_visible():
        raise AssertionError(form.message.get_label())
    env = cli("env", "list")[0]
    check("Created real prefix via GTK", env["phase"] == "ready")
    prefix = Path(env["prefix"])
    drive = prefix / "drive_c"
    cli("env", "create", "検証用")
    app.refresh()
    click(app.body, "管理")
    form = dialog()
    yield 250
    shot("manage", form)
    click(form, "アプリを探す")
    form = dialog()
    yield from wait(lambda: not form.spinner.get_spinning())
    yield 200
    shot("discover", form)
    check("Found EXEs under Program Files", any(
        isinstance(x, Adw.ActionRow) and "wordpad" in x.get_title() for x in children(form)))
    form.close()
    page("アプリ")
    yield from pick_from_gtk(drive / "windows/system32/notepad.exe", app.body,
                            "アプリを選ぶ", "Windows アプリを開く")
    form = dialog()
    yield 250
    advanced = first(form, Gtk.Expander)
    check("Opening a file needs no settings or runtime selection",
          not advanced.get_expanded() and form.submit_button.get_label() == "起動")
    shot("open-simple", form)
    advanced.set_expanded(True)
    yield 280
    click(form, "登録のみ")
    app.refresh()
    click(app.body, "アプリ設定")
    form = dialog()
    first(form, Adw.EntryRow, "表示名").set_text("メモ帳")
    advanced = first(form, Gtk.Expander)
    check("App settings hide internal paths and JSON by default", not advanced.get_expanded())
    advanced.set_expanded(True)
    click(form, "オプションを追加")
    first(form, Adw.EntryRow, "オプション").set_text(r"C:\日本語 のファイル\読書.txt")
    click(form, "オプションを追加")
    click(form, "JSON で編集")
    arg_field = first(form, Adw.EntryRow, "起動引数（JSON 配列）")
    check("Separate fields preserve spaces, backslashes and empty arguments without shell quoting",
          json.loads(arg_field.get_text()) == [r"C:\日本語 のファイル\読書.txt", ""])
    arg_field.set_text("[")
    click(form, "保存")
    check("Reject malformed arguments", form.message.get_visible())
    arg_field.set_text("null")
    click(form, "保存")
    check("Null arguments are not silently accepted", form.message.get_visible())
    arg_field.set_text('["一つ"]')
    click(form, "一つずつ編集")
    check("Advanced format round trips to editable fields", first(form, Adw.EntryRow, "オプション").get_text() == "一つ")
    click(form, "このオプションを削除")
    first(form, Adw.SwitchRow, "Linux のアプリメニューに表示").set_active(True)
    click(form, "保存")
    yield from wait(lambda: not form.get_visible())
    check("GUI registration visible from CLI", cli("app", "list")[0]["name"] == "メモ帳")
    shortcut = next((Path.home() / ".local/share/applications").glob("*.App*.desktop"))
    check("Menu shortcut from settings uses the registered ID",
          "desktop --app " + cli("app", "list")[0]["id"] in shortcut.read_text())
    click(app.body, "インストール済みを探す")
    form = dialog()
    yield from wait(lambda: not form.spinner.get_spinning())
    click(first(form, Adw.ActionRow, "wordpad"), "一覧に追加")
    yield from wait(lambda: not form.get_visible())
    check("Discovered app registered from the app page", any(
        a["name"] == "wordpad" and a["environment"] == env["id"] for a in cli("app", "list")))
    cli("app", "edit", "wordpad", "--name", "ワードパッド")
    cli("app", "add", "build/fixtures/helper.exe", "-e", "検証用", "--name", "テストツール")
    cli("app", "add", "build/fixtures/probe.exe", "-e", "検証用", "--name", "検証用アプリ")
    app.refresh()
    yield 7100  # let all native success toasts clear
    shot("apps")
    app.window.set_default_size(1536, 1024)
    yield 420
    shot("apps-wide")
    app.window.set_default_size(390, 630)
    yield 550
    shot("apps-narrow")
    check("Narrow layout exposes navigation", app.split.get_collapsed() and app.menu_button.get_visible())
    app.toggle_sidebar()
    yield 450
    shot("sidebar-narrow")
    check("Narrow sidebar can be dismissed outside its bounds",
          app.split.get_sidebar().get_width() <= 265)
    app.toggle_sidebar()
    app.window.set_default_size(1024, 680)
    yield 600
    verify_large_library()
    search = first(app.body, Gtk.SearchEntry)
    press_shortcut("ctrl+f")
    yield 350
    check("The search shortcut focuses the app list filter",
          app.window.get_focus().is_ancestor(search) or app.window.get_focus() == search)
    search.set_text("not-found")
    yield 400
    check("Search with no matches", first(app.body, Adw.StatusPage).get_title() == "見つかりません")
    shot("search-empty")
    click(app.body, "すべて表示")
    yield from wait(lambda: not search.get_text() and not app.filter)
    check("Returning from an empty search restores the library", first(app.body, Adw.ActionRow, "メモ帳"))
    search.set_text("　メモ ")
    yield 400
    check("Search by Japanese display name", len([w for w in children(app.body)
                                                 if isinstance(w, Adw.ActionRow)]) == 1)
    search.set_text("めも")
    yield from wait(lambda: app.filter == "めも")
    check("Hiragana also finds the original katakana title", first(app.body, Adw.ActionRow, "メモ帳"))
    press_shortcut("ctrl+f")
    yield 200
    press_shortcut("Escape")
    yield from wait(lambda: not search.get_text() and not app.filter)
    check("Escape resets the list filter without closing the window", app.window.get_visible())
    click(app.body, "起動")

    def notepad():
        tree = subprocess.check_output(["xwininfo", "-root", "-tree"], text=True)
        return "Notepad" in tree or "notepad.exe" in tree

    yield from wait(notepad, 45)
    yield 1600
    check("Visible Wine Notepad window and matching CLI status",
          any(j["title"] == "メモ帳" and j["phase"] == "running" for j in cli("status")))
    ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=(0, 0, 1100, 750)).save(OUT / "wine-notepad.png")
    page("実行状況")
    app.window.present()
    yield 350
    shot("active")
    click(app.body, "環境を停止")
    yield 300
    prompt = next(w for w in Gtk.Window.list_toplevels() if isinstance(w, Adw.MessageDialog))
    check("Stop requires explicit confirmation", prompt.get_default_response() != "accept")
    shot("stop-confirm", prompt)
    click(prompt, "強制停止")
    yield from wait(lambda: not prompt.get_visible(), 4)
    yield from wait(lambda: not app.jobs.list(active=True))
    check("User-requested stop is distinct from a crash", cli("status", "--all")[0]["phase"] == "stopped")
    page("ログ")
    yield 350
    shot("logs")
    click(app.body, "ログを表示")
    form = dialog()
    yield from wait(lambda: not form.spinner.get_spinning())
    yield 350
    shot("log", form)
    check("Readable log", first(form, Gtk.TextView).get_buffer().get_char_count() > 10)
    form.close()
    page("アプリ")
    probe = app.store.get("apps", "検証用アプリ")
    key = app.jobs.run(probe, ["exit7"])
    yield from wait(lambda: app.jobs.get(key)["ended"])
    app.refresh()
    yield 380
    failed = first(app.body, Adw.ActionRow, "検証用アプリ")
    check("A failed Windows EXE offers help on its own app row", "エラー" in failed.get_subtitle())
    shot("launch-problem")
    click(failed, "原因を確認")
    log = dialog()
    yield from wait(lambda: not log.spinner.get_spinning())
    check("Problem button opens the right log and exit code",
          any(isinstance(w, Gtk.Label) and "終了値 7" in w.get_label() for w in children(log)))
    log.close()
    # Only the display is simulated here. diskmark_flow exercises the real
    # benchmark and verifies the code returned when closing its window.
    from winharbor import diskmark
    from winharbor.ui import job_subtitle
    completed = dict(app.jobs.get(key), phase="done", code=0, error="")
    check("Exit code zero is not reported as a crash",
          job_subtitle(completed).endswith("終了 ・ 終了値 0"))
    failure = dict(app.jobs.get(key), fingerprint=diskmark.DISKMARK, code=115,
                   error=diskmark.measurement_note("", 115, diskmark.DISKMARK))
    last = {(probe["id"], probe["path"], probe["environment"]): failure}
    with patch.object(app.jobs, "recent_failures", return_value=last):
        app.refresh()
        closed = first(app.body, Adw.ActionRow, "検証用アプリ")
        check("A verified possible window close keeps its code without asserting launch failure",
              closed.get_subtitle() == "前回の終了値 115")
        failure["error"] = "測定ファイルの読み書きに失敗しました。"
        app.refresh()
        check("A specific failure takes precedence over a possible window close",
              "エラー" in first(app.body, Adw.ActionRow, "検証用アプリ").get_subtitle())
    key = app.jobs.run(probe)
    yield from wait(lambda: app.jobs.get(key)["ended"])
    app.refresh()
    check("A successful retry clears the previous problem",
          app.jobs.get(key)["code"] == 0 and not first(app.body, Adw.ActionRow, "検証用アプリ").get_subtitle())
    page("ランタイム")
    yield 400
    shot("runtimes")
    search_path = os.environ["PATH"]
    try:
        os.environ["PATH"] = ""
        click(app.actions, "再確認")
        yield from wait(lambda: bool(app.runtime_rows))
        check("Missing system Wine explained in the manager",
              "見つかりません" in app.runtime_rows[0]["error"] and app.runtime_icon.has_css_class("warning"))
        yield 300
        shot("missing-wine")
    finally:
        os.environ["PATH"] = search_path
    click(app.actions, "再確認")
    yield from wait(lambda: bool(app.runtime_rows))
    check("Rechecking Wine clears the warning", "version" in app.runtime_rows[0]
          and not app.runtime_icon.has_css_class("warning"))
    click(app.actions, "Wine を登録")
    form = dialog()
    first(form, Adw.EntryRow, "表示名").set_text("別名テスト")
    first(form, Adw.EntryRow, "wine の絶対パス").set_text("/not-found")
    click(form, "確認して登録")
    yield from wait(lambda: form.message.get_visible())
    check("Missing Wine rejected by GUI", not form.spinner.get_spinning())
    first(form, Adw.EntryRow, "wine の絶対パス").set_text(app.runtime_rows[0]["loader"])
    click(form, "確認して登録")
    yield from wait(lambda: not form.get_visible() and len(app.runtime_rows) == 2)
    check("Valid custom runtime registered", len(cli("runtime", "list")) == 2)
    click(app.body, "登録解除")
    yield 300
    prompt = next(w for w in Gtk.Window.list_toplevels() if isinstance(w, Adw.MessageDialog))
    click(prompt, "登録解除")
    yield from wait(lambda: not prompt.get_visible(), 4)
    yield from wait(lambda: len(app.runtime_rows) == 1)
    page("実行環境")
    yield 300
    shot("environments")
    click(app.body, "管理")
    form = dialog()
    click(form, "依存ソフトと導入履歴")
    form = dialog()
    yield from wait(lambda: not form.spinner.get_spinning())
    yield 250
    shot("dependencies", form)
    check("Dependency view opened", form.get_title() == "依存ソフトと導入履歴")
    count = len(cli("status", "--all"))
    click(form, "Wine Mono を追加")
    form = dialog()
    yield from wait(lambda: not form.spinner.get_spinning())
    yield 250
    shot("mono", form)
    check("Wine Mono asks before downloading or installing", form.get_title() == "Wine Mono を追加"
          and form.submit_button and form.submit_button.get_label() == "追加"
          and len(cli("status", "--all")) == count and not (app.store.paths.data / "installers").exists())
    form.close()
    app.dialogs.dependencies(app.store.get("environments", "標準環境"))
    form = dialog()
    yield from wait(lambda: not form.spinner.get_spinning())
    click(form, "Visual C++・.NET を取得")
    form = dialog()
    picker = first(form, Adw.ComboRow, "種類とアーキテクチャ")
    check("VC++ and .NET options include both target architectures", picker.get_model().get_n_items() == 4)
    picker.set_selected(3)
    yield 350
    shot("microsoft", form)
    check("Selecting an installer alone starts no download", not any(c["installed"] for c in cli("component", "list")))
    form.close()
    app.dialogs.dependencies(app.store.get("environments", "標準環境"))
    form = dialog()
    yield from wait(lambda: not form.spinner.get_spinning())
    yield from pick_from_gtk(Path("build/fixtures/probe.exe").resolve(), form,
                            "インストーラーを選択", "依存ソフトを導入")
    form = dialog()
    first(form, Adw.EntryRow, "履歴の表示名").set_text("動作確認 EXE")
    yield 250
    shot("dependency-confirm", form)
    click(form, "導入")
    yield from wait(lambda: not form.get_visible() or form.message.get_visible())
    if form.get_visible():
        raise AssertionError(form.message.get_label())
    yield from wait(lambda: not app.jobs.list(active=True))
    installed = cli("deps", "list", "標準環境")["history"][0]
    check("GUI dependency installer writes the selected C drive and CLI history",
          installed["title"] == "動作確認 EXE" and installed["phase"] == "done"
          and len(installed["fingerprint"]) == 64 and (drive / "direct.txt").read_text("utf-16le") == "x64")
    app.refresh()
    click(app.body, "管理")
    form = dialog()
    click(form, "実行環境を削除")
    yield 300
    prompt = next(w for w in Gtk.Window.list_toplevels() if isinstance(w, Adw.MessageDialog))
    click(prompt, "削除済みに移す")
    yield from wait(lambda: not form.get_visible())
    check("Archived via GUI without deleting prefix or leaving apps visible",
          (drive / "direct.txt").exists() and cli("env", "list", "--deleted")[0]["id"] == env["id"]
          and not any(a["environment"] == env["id"] for a in cli("app", "list")))
    yield 300
    shot("archived")
    click(app.body, "復元")
    yield from wait(lambda: not app.envs.list(archived=True))
    check("Restore brings back registrations and files", (drive / "direct.txt").is_file()
          and any(a["environment"] == env["id"] and a["name"] == "メモ帳" for a in cli("app", "list")))
    page("アプリ")
    with subprocess.Popen([PROGRAM, "deps", "install", "検証用", "build/fixtures/probe.msi",
                           "--name", "検証用 MSI", "--wait-env", "--", "/qn"]) as install:
        yield from wait(lambda: install.poll() is not None, 180)
        check("CLI MSI installation while manager remains open", install.returncode == 0)
    click(app.body, "インストール済みを探す")
    form = dialog()
    yield from wait(lambda: not form.spinner.get_spinning())
    scope = first(form, Gtk.Expander)
    check("Installed programs from other drives are visible without selecting an environment",
          not scope.get_expanded() and first(form, Adw.ActionRow, "helper"))
    scope.set_expanded(True)
    selector = first(form, Adw.ComboRow, "実行環境")
    check("Global search is the default", selector.get_selected_item().get_string() == "すべて")
    selector.set_selected(1)
    yield from wait(lambda: not form.spinner.get_spinning())
    yield 400
    shot("installed", form)
    visible_rows = [r for r in children(form) if isinstance(r, Adw.ActionRow) and not isinstance(r, Adw.ComboRow)]
    check("Newly installed tools are listed before Wine built-ins",
          visible_rows[0].get_title() == "helper" and visible_rows[0].get_subtitle().startswith("32 bit"))
    search = next(w for w in children(form) if isinstance(w, Gtk.SearchEntry) and w.get_mapped())
    search.set_text("WinHarbor Probe")
    yield 450
    shot("installed-filtered", form)
    check("Installed-program search accepted the typed text", search.get_text() == "WinHarbor Probe")
    check("Filter installed EXEs by parent directory", [r.get_title() for r in children(form)
          if isinstance(r, Adw.ActionRow) and not isinstance(r, Adw.ComboRow)] == ["helper"])
    click(first(form, Adw.ActionRow, "helper"), "一覧に追加")
    yield from wait(lambda: not form.get_visible())
    check("Correct environment retained for a newly installed EXE", any(
        a["name"] == "helper" and a["env_name"] == "検証用" for a in cli("app", "list")))
    page("設定")
    click(app.body, "準備")
    form = dialog()
    yield 350
    shot("prepare", form)
    # Test the offline system runtime. No component downloads in the GTK suite.
    runtime = first(form, Adw.ComboRow)
    labels = [runtime.get_model().get_string(i) for i in range(runtime.get_model().get_n_items())]
    runtime.set_selected(labels.index("システム"))
    for toggle in children(form):
        if isinstance(toggle, Adw.SwitchRow):
            toggle.set_active(False)
    click(form, "準備する")
    yield from wait(lambda: not form.get_visible() or form.message.get_visible(), 180)
    check("Shared workspace created and initialized from GTK", not form.get_visible()
          and cli("env", "default")["phase"] == "ready" and cli("env", "default")["windows"] == "win11")
    app.refresh()
    click(app.body, "ツール")
    form = dialog()
    yield 300
    shot("tools", form)
    click(first(form, Adw.ActionRow, "メモ帳"), "開く")
    yield from wait(notepad, 35)
    yield from wait(lambda: not form.get_visible())
    current = cli("env", "default")
    check("Workspace tool opens in the selected Windows prefix",
          any(job["environment"] == current["id"] and job["phase"] == "running" for job in cli("status")))
    click(app.body, "ツール")
    form = dialog()
    click(first(form, Adw.ActionRow, "ゲーム コントローラー"), "開く")
    yield from wait(lambda: "Game Controllers" in subprocess.check_output(
        ["xwininfo", "-root", "-tree"], text=True), 25)
    yield from wait(lambda: not form.get_visible())
    check("Wine game controller panel opens in the shared environment",
          any(job["environment"] == current["id"] and job["title"] == "ゲーム コントローラー"
              for job in cli("status")))
    cli("env", "stop", current["id"], "--yes")
    yield from wait(lambda: not cli("status"))
    click(app.body, "標準環境を変更")
    form = dialog()
    combo = first(form, Adw.ComboRow)
    combo.set_selected(0)
    click(form, "保存")
    check("Default can change without moving existing apps", cli("env", "default")["id"] == env["id"]
          and any(a["name"] == "helper" and a["env_name"] == "検証用" for a in cli("app", "list")))
    cli("env", "default", current["id"])
    page("設定")
    yield 300
    shot("settings")
    click(first(app.body, Adw.ActionRow, "Windows 仮想 PC"), "開く")
    form = dialog()
    yield from wait(lambda: not form.spinner.get_spinning())
    yield 350
    shot("pc", form)
    check("PC wizard does not create any guest without confirmation", not cli("pc", "status")["created"])
    form.close()
    menu = Path.home() / ".local/share/applications/io.github.winharbor.WinHarbor.desktop"
    defaults = Path.home() / ".config/mimeapps.list"
    before = defaults.read_bytes() if defaults.exists() else None
    for verb, enabled in [("候補に追加", True), ("候補から外す", False)]:
        click(first(app.body, Adw.ActionRow, "ファイルマネージャー"), "設定")
        form = dialog()
        check(f"File-manager dialog waits for explicit {verb}", ("MimeType=" in menu.read_text()) != enabled)
        if enabled:
            quick = first(form, Adw.SwitchRow, "選んだらすぐに起動")
            assert not quick.get_active()
            quick.set_active(True)
        click(form, verb)
        yield from wait(lambda current=form: not current.get_visible())
        check(f"User launcher updated by {verb} without editing defaults",
              ("MimeType=" in menu.read_text()) == enabled
              and (defaults.read_bytes() if defaults.exists() else None) == before)
        if enabled:
            check("New Open With entry includes quick start", " desktop --quick %f" in menu.read_text())
            click(first(app.body, Adw.ActionRow, "ファイルマネージャー"), "設定")
            mode = dialog()
            first(mode, Adw.SwitchRow, "選んだらすぐに起動").set_active(False)
            click(mode, "保存")
            yield from wait(lambda form=mode: not form.get_visible())
            check("Confirmation can be restored without removing the file-manager entry",
                  "MimeType=" in menu.read_text() and " desktop %f" in menu.read_text())
    cli("app", "edit", "テストツール", "--game")
    page("ゲーム")
    yield from wait(lambda: any(isinstance(item, Adw.ActionRow) and item.get_title() == "テストツール"
                                for item in children(app.body)))
    with patch("winharbor.games._browser") as web, patch("winharbor.pc.Machine.start") as boot, \
            patch("winharbor.pc.missing", return_value=[]):
        click(first(app.body, Adw.ActionRow, "Xbox PC アプリ"), "開く")
        form = dialog()
        yield from wait(lambda: not form.spinner.get_spinning())
        check("Xbox opens local Windows setup with networking off",
              form.get_title() == "Xbox PC アプリ" and not first(form, Adw.SwitchRow, "ネットワーク接続を許可").get_active())
        yield 250
        shot("xbox-pc", form)
        click(form, "作成して起動")
        check("Missing Windows media never selects a web fallback or creates a disk",
              "ISO" in form.message.get_text() and not web.called and not boot.called and not cli("pc", "status")["created"])
        form.close()
    click(first(app.body, Adw.ActionRow, "テストツール"), "アプリ設定")
    game_settings = dialog()
    first(game_settings, Gtk.Expander).set_expanded(True)
    check("Local games expose the shared app settings with DirectX enabled",
          first(game_settings, Adw.SwitchRow, "ゲーム用 DirectX").get_active())
    game_settings.close()
    game_file = Path.home() / "ゲームのテスト.exe"
    game_file.write_bytes(Path("build/fixtures/probe.exe").read_bytes())
    with patch("winharbor.file_prompt.available", return_value=True):
        app.dialogs.open_path(str(game_file), game=True)
        form = dialog()
        first(form, Gtk.Expander).set_expanded(True)
        target = first(form, Adw.ComboRow, "実行環境")
        if int(current["version"].split(".")[0]) < 11:
            check("New game can use a newer runtime without migrating the shared Windows directory",
                  target.get_selected_item().get_string() == "専用の環境を新しく作成"
                  and first(form, Adw.SwitchRow, "新しい環境で Wine 11 を使用").get_active())
        check("Opening game settings makes no changes before confirmation",
              cli("env", "default")["id"] == current["id"]
              and not any(c["installed"] for c in cli("component", "list")))
        form.close()
    click(app.actions, "GPU の設定")
    form = dialog()
    yield from wait(lambda: not form.spinner.get_spinning())
    check("GPU settings report devices or an actionable diagnostic without installing anything",
          not form.message.get_visible() and any(isinstance(w, Adw.ComboRow) or
          isinstance(w, Gtk.Label) and ("ドライバー" in w.get_text() or "vulkaninfo" in w.get_text())
          for w in children(form)))
    form.close()
    yield 280
    click(app.actions, "ゲームを追加")
    form = dialog()
    first(form, Adw.EntryRow, "ゲーム名").set_text("OpenTTD")
    url = first(form, Adw.EntryRow, "ゲームの URL または Steam App ID")
    url.set_text("file:///tmp/example")
    click(form, "追加")
    check("No arbitrary URI in game links", form.message.get_visible() and cli("games", "list")["saved"] == [])
    url.set_text("https://store.steampowered.com/app/1536610/OpenTTD/")
    click(form, "追加")
    yield from wait(lambda: any(isinstance(r, Adw.ActionRow) and r.get_title() == "OpenTTD"
                                for r in children(app.body)))
    check("Game link visible to CLI", cli("games", "list")["saved"][0]["target"] == "1536610")
    yield 2500
    shot("games")
    app.window.set_default_size(390, 630)
    yield 450
    check_width("Resized games library")
    check("A local game switches to compact launch controls after resizing",
          any(isinstance(b, Gtk.Button) and b.get_tooltip_text() == "起動"
              for b in children(first(app.body, Adw.ActionRow, "テストツール"))))
    shot("games-narrow")
    app.window.set_default_size(1024, 680)
    yield 400
    check("Restoring the sidebar keeps the active page selected",
          any(isinstance(w, Gtk.Label) and w.get_text() == "ゲーム" for w in children(app.nav.get_selected_row()))
          and app.heading.get_title() == "ゲーム")
    click(first(app.body, Adw.ActionRow, "OpenTTD"), "登録を解除")
    yield 300
    prompt = next(w for w in Gtk.Window.list_toplevels() if isinstance(w, Adw.MessageDialog))
    click(prompt, "登録解除")
    yield from wait(lambda: not prompt.get_visible())
    check("Game bookmark removal is reflected in CLI", cli("games", "list")["saved"] == [])
    click(app.actions, "ゲームを追加")
    form = dialog()
    first(form, Adw.SwitchRow, "仮想 PC にインストール済み").set_active(True)
    first(form, Adw.EntryRow, "スタートメニューのゲーム名").set_text("日本語 Test Game")
    click(form, "追加")
    yield from wait(lambda: any(isinstance(r, Adw.ActionRow) and r.get_title() == "日本語 Test Game"
                                for r in children(app.body)))
    saved = cli("games", "list")["saved"][0]
    check("Saved native PC game appears in CLI without a cloud URL", saved["target"] == "start:日本語 Test Game")
    click(first(app.body, Adw.ActionRow, "日本語 Test Game"), "Windows で開く")
    form = dialog()
    yield from wait(lambda: not form.spinner.get_spinning())
    yield 300
    check("Native game uses the local Windows dialog and starts nothing on selection",
          form.get_title() == "Windows で開く" and not cli("pc", "status")["running"])
    shot("windows-game", form)
    form.close()
    cli("games", "remove", saved["id"])
    app.refresh()
    yield 350
    steam = Path.home() / ".local/share/Steam/steamapps"
    title = steam / "common/Test Title"
    title.mkdir(parents=True)
    (steam / "appmanifest_456.acf").write_text(
        '"AppState" { "appid" "456" "name" "Test Title" "installdir" "Test Title" "StateFlags" "4" }')
    game = title / "game.exe"
    game.write_bytes(Path("build/fixtures/probe.exe").read_bytes())
    with patch("winharbor.games.steam_clients", return_value={"system": ["/usr/bin/steam"]}), \
            patch("winharbor.games.launch") as steam_launch:
        app.dialogs.open_path(str(game))
        form = dialog()
        yield from wait(lambda: not form.spinner.get_spinning())
        check("Matching Steam folder shows a choice before any launch", not steam_launch.called)
        click(form, "選択した EXE を Wine で開く")
        check("Manual Wine path remains available for Steam files",
              dialog().get_title() == "Windows アプリを開く" and not steam_launch.called)
        dialog().close()
        steam_launch.return_value = {"phase": "起動を依頼しました"}
        app.dialogs.open_path(str(game))
        form = dialog()
        yield from wait(lambda: not form.spinner.get_spinning())
        click(form, "Steam で起動")
        yield from wait(lambda: not form.get_visible())
        steam_launch.assert_called_once_with(app.store, "steam", "456", client="system")
        check("Steam choice passes only the detected App ID and client to the mock")
        steam_launch.reset_mock()
        cli("install", "--open-with", "--quick-open")
        app.dialogs.open_path(str(game), quick=True)
        yield from wait(lambda: steam_launch.called and not app.library.pending)
        steam_launch.assert_called_once_with(app.store, "steam", "456", client="system")
        check("Direct Open With routes a matching Steam title without manually choosing a launcher",
              not any(item["path"] == str(game) for item in cli("app", "list")))
        cli("install", "--no-open-with")
    from winharbor import steam_runtime
    with patch("winharbor.games.steam_clients", return_value={}), \
            patch("winharbor.steam_runtime.require_namespaces", side_effect=steam_runtime.NeedsFlatpak("test")), \
            patch("winharbor.steam_runtime.install") as installation, patch("winharbor.games.launch") as start, \
            patch("winharbor.steam_runtime.FLATPAK", "/usr/bin/true"):
        app.library.launch("steam")
        yield from wait(lambda: not app.library.pending)
        consent = dialog()
        check("Blocked Steam launcher offers the user-scoped Flatpak installer without changing anything",
              consent.get_title() == "Steam を準備" and consent.submit_button.get_label() == "追加して開く"
              and not installation.called and not start.called)
        yield 350
        shot("steam-consent", consent)
        consent.close()
        yield 150
        check("Cancelling Steam setup leaves all clients untouched", not installation.called and not start.called)
    # A copied probe with recognizable *text* is not authorized to execute.
    for name in ("Claude Setup.exe", "SteamSetup.exe", "XboxInstaller.exe"):
        path = Path.home() / name
        path.write_bytes(Path("build/fixtures/probe.exe").read_bytes()
                         + b"ClaudeSetup.log api.anthropic.com/api/desktop --msix-path")
        app.dialogs.open_path(str(path))
        form = dialog()
        yield 300
        check(f"Offers safe choices for {name} without execution",
              form.get_title() == "インストール方法" and not cli("status"))
        if name.startswith("Claude"):
            shot("installer-options", form)
            click(first(form, Adw.ActionRow, "Windows 版を取得"), "選択")
            form = dialog()
            yield 300
            shot("package-confirmation", form)
            check("No download until explicit consent", not any(c["installed"] for c in cli("component", "list")))
        if name.startswith("Xbox"):
            shot("xbox-installer", form)
            with patch("winharbor.pc.Machine.status", return_value={"running": True, "phase": "実行中", "path": ""}), \
                    patch("winharbor.pc.Machine.send", return_value={"phase": "Setup", "attached": True}) as send:
                click(first(form, Adw.ActionRow, "このファイルを Windows に渡す"), "選択")
                form = dialog()
                yield from wait(lambda current=form: not current.spinner.get_spinning())
                check("Installer keeps the selected EXE and waits before sending to Windows",
                      first(form, Adw.EntryRow, "Windows に渡すファイル").get_text() == str(path) and not send.called)
                click(form, "Windows に渡す")
                yield from wait(lambda current=form: not current.spinner.get_spinning())
                check("Guest transfer reports the next action without claiming the installer ran",
                      send.call_args.args == (str(path),) and not form.submit_button.get_visible() and not cli("status"))
        form.close()
    for suffix in (".msixbundle", ".AppxBundle"):
        path = Path.home() / ("アプリ" + suffix)
        path.write_bytes(b"preview only")
        app.dialogs.open_path(str(path))
        form = dialog()
        check(f"{suffix} offers Windows only, without running an installer or starting a PC",
              form.get_title() == "Windows パッケージ" and not form.submit_button and not cli("status")
              and not cli("pc", "status")["created"])
        form.close()
    page("アプリ")
    yield from verify_installer_result()
    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    yield 3200
    shot("apps-dark")
    check("No uncaught GTK errors", not uncaught)
    print(f"{len(passed)} GTK checks passed", flush=True)


def main(scenario=exercise):
    steps = scenario()

    def hook(*exc):
        uncaught.append(exc)
        traceback.print_exception(*exc)

    def step():
        try:
            delay = next(steps)
        except StopIteration:
            app.quit()
        except Exception:
            logging.getLogger(__name__).exception("GTK の操作テストに失敗しました")
            uncaught.append("test failed")
            try:
                window = app.get_active_window()
                if window and window.get_width() > 100 and window.get_height() > 100:
                    shot("failure", window)
            finally:
                app.quit()
        else:
            GLib.timeout_add(delay, step)
        return GLib.SOURCE_REMOVE

    sys.excepthook = hook
    app.connect("activate", lambda _: GLib.timeout_add(200, step))
    result = app.run(["winharbor"])
    return result or int(bool(uncaught)) or app.error_code


if __name__ == "__main__":
    sys.exit(main(game_install if sys.argv[1:] == ["--game-install"] else exercise))
