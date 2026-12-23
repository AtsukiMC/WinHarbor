"""GTK front end. desktop FILE uses only the small confirmation window."""

from collections import Counter
from datetime import datetime
from enum import Enum
from pathlib import Path

from . import (
    DESKTOP_ID,
    ICON_NAME,
    diagnostics,
    diskmark,
    documents,
    downloads,
    file_support,
    line_setup,
    packages,
    report_view,
)
from .apps import Applications, unavailable_paths
from .common import Problem, search_key
from .desktop import (
    advertisement,
    asset,
    browser_rules,
    document_shortcuts,
    receipt_revision,
)
from .dialogs import ARCH, WINDOWS, Dialogs
from .document_view import (
    choose_again,
    download_directory,
    download_list,
    offer_shortcut,
)
from .environments import Environments
from .folder_view import FolderView
from .icons import embedded_icon
from .installers import Installers
from .jobs import Jobs, phase_label
from .play import GameLibrary
from .preferences import Preferences
from .store import Store
from .widgets import (
    Adw,
    Form,
    Gdk,
    Gio,
    GLib,
    Gtk,
    adaptive_status,
    box,
    button,
    choose_file,
    details,
    error,
    icon,
    listing,
    placeholder,
    report_errors,
    row,
    scroll,
    text,
)
from .workers import Workers
from .workspace import Workspace


class Page(Enum):
    APPS = "アプリ", "view-grid-symbolic"
    GAMES = "ゲーム", "applications-games-symbolic"
    FOLDERS = "フォルダー", "folder-symbolic"
    ACTIVITY = "実行状況", "applications-system-symbolic"
    SETTINGS = "設定", "preferences-system-symbolic"
    ENVIRONMENTS = "実行環境", "drive-harddisk-symbolic"
    RUNTIMES = "ランタイム", "package-x-generic-symbolic"
    LOGS = "ログ", "text-x-generic-symbolic"

    def __init__(self, title, icon_name):
        self.title = title
        self.icon_name = icon_name


NAVIGATION = (Page.APPS, Page.GAMES, Page.FOLDERS, Page.ACTIVITY, Page.SETTINGS)
LAUNCH_PAGES = {"open": Page.APPS, "games": Page.GAMES, "folders": Page.FOLDERS, "activity": Page.ACTIVITY}
APP_BATCH = 60

ENV_PHASE = {
    "new": "初回起動時に準備", "ready": "使用可能", "preparing": "準備中",
    "failed": "準備に失敗", "purging": "完全削除を中断",
}


def stamp(job):
    return datetime.fromtimestamp(job["started"]).strftime("%m/%d %H:%M")


def job_subtitle(job):
    code = f' ・ 終了値 {job["code"]}' if job["code"] is not None else ""
    phase = phase_label(job)
    if job["phase"] == "running":
        code = ""  # The launcher can exit before its replacement window.
        if job["kind"] in ("msi", "dependency"):
            phase = "インストール中"
    elif job["phase"] == "draining" and job["code"] == 0:
        phase, code = "ほかの処理が続いています", ""
    return f'{stamp(job)}  {job["env_name"]}  ・  {phase}{code}'


GLib.set_prgname(DESKTOP_ID)


class Harbor(Adw.Application):
    def __init__(self, filename=None, failure=None, *, quick=False, document=None, choose_files=None):
        # Only the manager shares one window via the session bus. Independent
        # file opens must never be redirected to an earlier request's dialog.
        standalone = any(value is not None for value in (filename, failure, document, choose_files))
        flags = Gio.ApplicationFlags.NON_UNIQUE if standalone else Gio.ApplicationFlags.HANDLES_COMMAND_LINE
        super().__init__(application_id=DESKTOP_ID, flags=flags)
        self.workers = Workers(self)
        self.filename = filename
        self.document = document
        self.choose_files = choose_files
        self.quick = quick
        self.failure = failure
        self.window = None
        self.page = Page.APPS
        self.filter = ""
        self.app_tools = None
        self.visible_apps = APP_BATCH
        self.runtime_rows = []
        self.error_code = 0
        self.last_change = None
        self.last_active = ()
        self.probe_number = 0
        self.icon_queue = []
        self.menu_rows = []
        self.menu_warnings = []
        self.unavailable_apps = {}
        self.downloads = []
        self.download_directory = None
        self.type_hints = {}
        self.document_shortcuts = None
        self.menu_revision = 0
        self.installers_expanded = False
        self.scanning = False
        self.incompatible = set()
        self.last_toast = None

    def do_command_line(self, command):
        # Accept a navigation request only. Never interpret a filename, an
        # app ID or a general CLI operation from another D-Bus client.
        args = command.get_arguments()[1:]
        if len(args) > 1 or args and args[0] not in LAUNCH_PAGES:
            return 2
        target = args[0] if args else None
        if target and not self.window:
            self.page = LAUNCH_PAGES[target]
        self.activate()
        if not self.window or not target:
            return self.error_code
        active = self.get_active_window()
        if active and active is not self.window and active.get_modal():
            return 0
        with report_errors(self.activation_error):
            if self.page != LAUNCH_PAGES[target]:
                self.show_page(LAUNCH_PAGES[target])
            if target == "open":
                self.pick_file()
        return self.error_code

    def do_activate(self):
        if self.window:
            (self.get_active_window() or self.window).present()
            return
        with report_errors(self.activation_error):
            if Adw.get_minor_version() < 4 or Gtk.get_minor_version() < 10:
                raise Problem("GTK 4.10 以上と libadwaita 1.4 以上が必要です。")
            Gtk.Window.set_default_icon_name(ICON_NAME)
            css = Gtk.CssProvider()
            css.load_from_data(asset("style.css"))
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                      Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            self.store = Store()
            self.apps = Applications(self.store)
            self.envs = Environments(self.store)
            self.jobs = Jobs(self.store)
            self.dialogs = Dialogs(self)
            self.workspace = Workspace(self)
            self.library = GameLibrary(self)
            self.folders = FolderView(self)
            self.installers = Installers(self)
            self.preferences = Preferences(self)
            if self.failure:
                raise Problem(self.failure)
            if self.choose_files is not None:
                self.choose_documents()
            elif self.document:
                self.folders.open_document(*self.document)
            elif self.filename:
                self.dialogs.open_path(self.filename, quick=self.quick)
            else:
                self.build()
                self.refresh()
                self.window.present()
                self.refresh_wine()
                self.recover_links()
                GLib.timeout_add(1100, self.tick)
                report_view.watch(self)

    def choose_documents(self):
        if self.choose_files:
            self.folders.choose_app(self.choose_files, precise=True)
            return
        # With no %F arguments the desktop entry was selected from the app
        # menu. Keep this independent instance alive until the picker returns.
        self.hold()

        def selected(paths):
            with report_errors(self.activation_error):
                self.folders.choose_app(paths, precise=True)
            self.release()

        choose_file(None, selected, programs=False, multiple=True, cancelled=self.release,
                    title="Windows アプリで開くファイルを選択")

    def activation_error(self, exc):
        self.error_code = 1
        if self.window:
            self.window.present()
            error(self.window, exc)
        else:
            window = Form(self, None, "WinHarbor", width=470, height=245)
            window.append(text("ファイルを開けませんでした", "title-3"), text(str(exc), selectable=True))
            if self.document:
                window.append(choose_again(self, window, self.document[1]))
            window.present()

    def build(self):
        self.window = Adw.ApplicationWindow(application=self, title="WinHarbor",
                                            default_width=1024, default_height=680)
        self.window.set_icon_name(ICON_NAME)
        self.window.set_size_request(340, 360)
        self.window.connect("notify::is-active", self._rescan_on_return)
        self.split = Adw.OverlaySplitView(min_sidebar_width=200, max_sidebar_width=350,
                                          sidebar_width_fraction=0.228)
        side = Adw.ToolbarView()
        header = Adw.HeaderBar(show_end_title_buttons=False)
        header.set_title_widget(Gtk.Box())
        header.pack_start(box(icon("icon.svg", 34), text("WinHarbor", "title-2", wrap=False),
                              horizontal=True, gap=8))
        side.add_top_bar(header)
        self.nav = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, vexpand=True)
        self.nav.add_css_class("navigation-sidebar")
        for page in NAVIGATION:
            self.nav.append(box(icon(page.icon_name), text(page.title, "heading", wrap=False),
                                horizontal=True, gap=14, margin=9))
        self._sync_navigation()
        # Collapsing the sidebar can move GTK's selection to the next row.
        # Only an explicit activation (click or Enter) should change pages.
        self.nav.set_activate_on_single_click(True)
        self.nav.connect("row-activated", self.activate_row)
        self.runtime_icon = icon("content-loading-symbolic", 17)
        self.runtime_text = text("確認中…", "caption", hexpand=True)
        self.add_to_menu = button("メニューに追加", self.guard(self.preferences.install),
                                  "list-add-symbolic", style="flat")
        side.set_content(box(scroll(self.nav), box(self.add_to_menu, margin=10), gap=0))
        self.split.set_sidebar(side)
        main = Adw.ToolbarView()
        self.header = Adw.HeaderBar()
        self.heading = Adw.WindowTitle(title=self.page.title)
        self.header.set_title_widget(self.heading)
        self.menu_button = button("サイドバー", self.toggle_sidebar, "open-menu-symbolic", compact=True)
        self.menu_button.set_visible(False)
        self.header.pack_start(self.menu_button)
        self.back = button("設定に戻る", self.go_back, "go-previous-symbolic", compact=True)
        self.header.pack_start(self.back)
        self.actions = box(horizontal=True, gap=6)
        self.header.pack_end(self.actions)
        main.add_top_bar(self.header)
        self.body = box(gap=16, margin=24)
        self.scroller = scroll(self.body)
        main.set_content(self.scroller)
        self.split.set_content(main)
        self.overlay = Adw.ToastOverlay(child=self.split)
        self.window.set_content(self.overlay)
        bp = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 730sp"))
        bp.add_setter(self.split, "collapsed", True)
        bp.add_setter(self.body, "margin-start", 12)
        bp.add_setter(self.body, "margin-end", 12)
        self.window.add_breakpoint(bp)
        self.split.connect("notify::collapsed", self._collapse)
        self.top_actions()
        self._shortcut("open", "<Control>o", self.pick_file)
        self._shortcut("add-app", "<Control>n", self.pick_program)
        self._shortcut("find", "<Control>f", self.find)
        self._shortcut("location", "<Control>l", self.location)
        self._shortcut("back", "<Alt>Left", self.go_back)
        self._shortcut("close-manager", "<Control>q", self.window.close)
        self.drop_target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        self.drop_target.connect("drop", self.open_drop)
        self.window.add_controller(self.drop_target)

    def _shortcut(self, name, key, callback):
        action = Gio.SimpleAction.new(name, None)
        action.connect("activate", lambda *_: self.guard(callback)())
        self.window.add_action(action)
        self.set_accels_for_action("win." + name, [key])

    def find(self):
        if self.page == Page.APPS and self.search_box.get_visible():
            self.search_box.grab_focus()
        elif self.page == Page.GAMES and self.library.search.get_visible():
            self.library.search.grab_focus()

    def location(self):
        if self.page != Page.FOLDERS:
            self.show_page(Page.FOLDERS)
        if self.folders.location:
            self.folders.location.grab_focus()
            self.folders.location.select_region(0, -1)

    def open_drop(self, _, files, x, y):
        paths = [file.get_path() for file in files.get_files()]
        if not paths or not all(paths):
            self.notify("この PC に保存したファイルをドロップしてください。")
            return False
        if len(paths) > 1 and any(documents.extension(path) in documents.BLOCKED for path in paths):
            self.notify("アプリとインストーラーは 1 件ずつ開いてください。")
            return False
        with report_errors(lambda exc: error(self.window, exc)):
            self.open_selection(paths)
            return True
        return False

    def _collapse(self, *_):
        self.split.set_max_sidebar_width(260 if self.split.get_collapsed() else 350)
        self.split.set_show_sidebar(not self.split.get_collapsed())
        # When a focused sidebar row is reparented GTK selects the next row.
        # Release only sidebar focus, leaving typed text and the cursor alone.
        focus = self.window.get_focus()
        if focus and focus.is_ancestor(self.nav):
            self.window.set_focus(None)
        self._sync_navigation()
        self.top_actions()
        if self.page == Page.APPS and hasattr(self, "app_rows"):
            self.refresh()
        elif self.page == Page.GAMES and self.library.search:
            self.library.resize()
        elif self.page == Page.FOLDERS:
            self.refresh()

    def _sync_navigation(self):
        page = self.page if self.page in NAVIGATION else Page.SETTINGS
        self.nav.select_row(self.nav.get_row_at_index(NAVIGATION.index(page)))

    def toggle_sidebar(self):
        self._sync_navigation()
        self.split.set_show_sidebar(not self.split.get_show_sidebar())

    @staticmethod
    def clear(container):
        while child := container.get_first_child():
            container.remove(child)

    def action_menu(self, *items):
        """Keep the page title and window controls reachable on narrow screens."""
        content = box(gap=2)
        popup = Gtk.Popover(child=content)
        menu = Gtk.MenuButton(icon_name="view-more-symbolic", popover=popup)
        label = self.page.title + "の操作"
        menu.set_tooltip_text(label)
        menu.update_property([Gtk.AccessibleProperty.LABEL], [label])
        for title, symbol, action in items:
            def activate(callback=action):
                popup.popdown()
                callback()
            item = button(title, self.guard(activate), symbol, style="flat")
            item.get_child().set_halign(Gtk.Align.START)
            content.append(item)
        self.actions.append(menu)

    def top_actions(self):
        self.clear(self.actions)
        compact = self.split.get_collapsed()
        self.back.set_visible(self.page not in NAVIGATION)
        self.menu_button.set_visible(compact and self.page in NAVIGATION)
        if self.page == Page.SETTINGS:
            return
        if self.page == Page.APPS:
            self.open_files = button("文書や画像を開く", self.guard(self.pick_documents),
                                     "folder-open-symbolic", compact=compact)
            self.actions.append(self.open_files)
            title, symbol, action = "アプリを追加", "list-add-symbolic", self.pick_program
        elif self.page == Page.FOLDERS:
            # FolderView supplies the actions when the first Windows drive is ready.
            return
        elif self.page == Page.ENVIRONMENTS:
            title, symbol, action = "環境を作成", "list-add-symbolic", self.dialogs.create_env
        elif self.page == Page.RUNTIMES:
            title, symbol, action = "Wine を登録", "list-add-symbolic", self.dialogs.add_runtime
            if compact:
                self.action_menu((title, symbol, action), ("再確認", "view-refresh-symbolic", self.refresh_wine))
                return
            self.actions.append(button("再確認", self.refresh_wine, "view-refresh-symbolic", compact=True))
        elif self.page == Page.GAMES:
            if compact:
                self.action_menu(("GPU の設定", "video-display-symbolic", self.library.gpu),
                                 ("更新", "view-refresh-symbolic", self.refresh))
            else:
                self.actions.append(button("GPU の設定", self.guard(self.library.gpu), "video-display-symbolic"))
                self.actions.append(button("更新", self.refresh, "view-refresh-symbolic", compact=True))
            title, symbol, action = "ゲームを追加", "list-add-symbolic", self.library.add
        else:
            self.actions.append(button("更新", self.refresh, "view-refresh-symbolic", compact=True))
            return
        self.primary = button(title, self.guard(action), symbol, style="suggested-action", compact=compact)
        self.actions.append(self.primary)

    def activate_row(self, _, selected):
        page = NAVIGATION[selected.get_index()]
        if page != self.page:
            self.show_page(page)
        elif self.split.get_collapsed():
            self.split.set_show_sidebar(False)

    def go_back(self):
        if self.page not in NAVIGATION:
            self.show_page(Page.SETTINGS)

    def show_page(self, page):
        self.page = page
        self._sync_navigation()
        if self.split.get_collapsed():
            self.split.set_show_sidebar(False)
        self.heading.set_title(page.title)
        self.scroller.get_vadjustment().set_value(0)
        self.top_actions()
        self.refresh()

    def guard(self, callback):
        def invoke(*args):
            with report_errors(lambda exc: error(self.get_active_window(), exc)):
                callback(*args)
        return invoke

    def background(self, compute, done, *, failed=None):
        self.workers.submit(compute, done, failed=failed)

    def refresh_wine(self):
        self.probe_number += 1
        version = self.probe_number
        self.runtime_rows = []
        self.runtime_text.set_label("Wine を確認中")
        self.runtime_icon.remove_css_class("warning")
        self.runtime_icon.remove_css_class("accent")
        self.runtime_icon.set_from_icon_name("content-loading-symbolic")
        if self.page == Page.RUNTIMES:
            self.refresh()

        def done(rows):
            if version != self.probe_number:
                return
            self.runtime_rows = rows
            default = self.envs.defaults().get("runtime")
            current = next((r for r in rows if r["id"] == default), rows[0])
            good = "version" in current
            self.runtime_text.set_label(f'Wine {current["version"]}' if good else "Wine を確認してください")
            self.runtime_text.set_tooltip_text(current.get("error", current["loader"]))
            self.runtime_icon.set_from_icon_name("emblem-ok-symbolic" if good else "dialog-warning-symbolic")
            self.runtime_icon.add_css_class("accent" if good else "warning")
            if self.page == Page.RUNTIMES:
                self.refresh()

        self.background(lambda: self.envs.runtimes(probe=True), done)

    def notify(self, message, *, action=None, callback=None):
        if self.window:
            if self.last_toast:
                self.last_toast.dismiss()
            toast = Adw.Toast.new(GLib.markup_escape_text(message))
            toast.set_timeout(6 if action else 2)
            if action:
                toast.set_button_label(action)
                toast.connect("button-clicked", lambda *_: self.guard(callback)())
            self.last_toast = toast
            toast.connect("dismissed", self.clear_toast)
            self.overlay.add_toast(toast)

    def clear_toast(self, toast):
        if toast is self.last_toast:
            self.last_toast = None

    def recover_links(self):
        from . import browser
        self.background(lambda: browser.recover(self.store), lambda _: None)

    def tick(self):
        if not self.window.get_visible():
            return GLib.SOURCE_REMOVE
        with report_errors(lambda exc: error(self.window, exc)):
            changed = self.store.filename.stat().st_mtime_ns, receipt_revision(self.store)
            if changed != self.last_change or self.last_active:
                active = tuple((j["id"], j["phase"]) for j in self.jobs.list(active=True))
                self.dialogs.sync_stops({key for key, phase in active if phase == "running"})
                if self.last_active and not active:
                    self.recover_links()
                if changed != self.last_change or active != self.last_active:
                    self.refresh()
                self.last_active = active
                self.last_change = changed
            return GLib.SOURCE_CONTINUE
        return GLib.SOURCE_REMOVE

    def refresh(self):
        if not self.window:
            return
        def failed(exc):
            self.clear(self.body)
            self.body.append(placeholder("読み込めませんでした", str(exc), "dialog-warning-symbolic"))
            self.body.append(button("再読み込み", self.refresh))

        with report_errors(failed):
            self.add_to_menu.set_visible(Path(__file__).absolute().parents[1].is_file()
                                         and advertisement(self.store) is None)
            if self.page == Page.APPS and self.app_tools and self.app_tools.get_parent() == self.body:
                self.find_apps.set_visible(self.has_ready_environment())
                self.refresh_apps()
                return
            # Keep editable widgets attached while a background job changes state.
            if self.page == Page.GAMES:
                return self.library.page()
            if self.page == Page.FOLDERS:
                return self.folders.page()
            self.clear(self.body)
            renderer = {
                Page.APPS: self.app_page,
                Page.ACTIVITY: self.status_page,
                Page.SETTINGS: self.settings_page,
                Page.ENVIRONMENTS: self.env_page,
                Page.RUNTIMES: self.runtime_page,
                Page.LOGS: self.logs_page,
            }
            renderer[self.page]()

    def pick_file(self):
        if self.page == Page.GAMES:
            self.library.pick_game()
        else:
            choose_file(self.window, self.open_selection, packages=True, include_documents=True, multiple=True)

    def pick_program(self):
        if self.page == Page.GAMES:
            self.library.pick_game()
            return
        if self.page != Page.APPS:
            self.show_page(Page.APPS)
        choose_file(self.window, self.dialogs.open_path, packages=True, archives=True,
                    initial_folder=download_directory(self.store), title="Windows アプリを選ぶ")

    def pick_documents(self):
        # Choose by file type, just like the desktop's Open With entry. A ZIP here
        # is a document for an app to open, never a request to install a program.
        choose_file(self.window, lambda paths: self.folders.choose_app(paths, precise=True),
                    programs=False, multiple=True, title="Windows アプリで開くファイルを選択")

    def open_selection(self, selection):
        paths = documents.paths(selection)
        suffix = Path(paths[0]).suffix.casefold()
        if len(paths) == 1 and Path(paths[0]).is_dir():
            if self.page == Page.FOLDERS and self.folders.key and self.has_ready_environment():
                self.folders.pin(self.folders.key, paths[0])
            else:
                self.folders.choose_app(paths)
        elif len(paths) == 1 and (suffix == ".zip" or suffix not in documents.GROUPS):
            self.dialogs.open_path(paths[0], game=self.page == Page.GAMES)
        else:
            self.folders.choose_app(paths)

    def has_ready_environment(self):
        return bool(self.store.query("SELECT 1 FROM environments WHERE archived=0 AND phase='ready' LIMIT 1"))

    def app_page(self):
        search = Gtk.SearchEntry(placeholder_text="一覧を絞り込む", hexpand=True)
        search.set_text(self.filter)
        search.connect("search-changed", self.search)
        search.connect("stop-search", lambda *_: search.set_text(""))
        self.search_box = search
        self.find_apps = button("インストール済みを探す", self.guard(self.find_installed), "edit-find-symbolic",
                                style="flat")
        self.find_apps.set_visible(self.has_ready_environment())
        self.app_tools = box(search, self.find_apps, horizontal=True, gap=8)
        self.body.append(self.app_tools)
        self.app_rows = box(gap=12)
        self.app_rows.set_vexpand(True)
        self.body.append(self.app_rows)
        self.refresh_apps()

    def find_installed(self):
        self.dialogs.discover(product=self.search_box.get_text().strip())

    def search(self, search):
        if self.page != Page.APPS or search is not self.search_box:
            return
        self.filter = search.get_text()
        self.visible_apps = APP_BATCH
        self.show_apps()

    def refresh_apps(self):
        # Keep one snapshot per library change. A keystroke should not read
        # SQLite, enumerate all running jobs or parse unrelated executables.
        self.library_rows = [
            (app, search_key(" ".join((app["name"], app["env_name"], app["path"]))))
            for app in self.apps.list()
        ]
        self.app_states = (self.running_apps(), self.jobs.recent_failures(details=True)) if self.library_rows else ({}, {})
        self.installer_rows = {}
        self.menu_revision += 1
        registered = {app["path"] for app, _ in self.library_rows}
        self.menu_rows = [(item, terms) for item, terms in self.menu_rows if item.path not in registered]
        self.scan_menu()
        self.show_apps()

    def _rescan_on_return(self, window, _):
        # Some installers exit before their children create the Start Menu
        # links. Pick them up on return without polling the disk every second.
        if window.is_active() and self.page == Page.APPS and hasattr(self, "library_rows"):
            self.menu_revision += 1
            self.scan_menu()

    def scan_menu(self):
        if self.scanning:
            return
        revision = self.menu_revision
        registered = [app["path"] for app, _ in self.library_rows]
        directory = download_directory(self.store)
        if not directory:
            self.downloads = []

        def read():
            found, warnings = self.apps.scan(menu_only=True)
            unavailable = unavailable_paths(registered)
            paths = [path for path in registered if path not in unavailable]
            paths.extend(item.path for item in found)
            blocked = {path for path in paths if line_setup.client_prefix(self.store, path)}
            hints = file_support.hints(self.store, paths, warnings)
            recent = downloads.find(directory, paths)
            return found, warnings, unavailable, blocked, hints, recent, document_shortcuts(self.store)

        def display(result):
            self.scanning = False
            if not self.window.get_visible() or self.page != Page.APPS:
                return
            if revision != self.menu_revision:
                self.scan_menu()
                return
            found, warnings, unavailable, blocked, hints, recent, shortcuts = result
            rows = [(item, search_key(f"{item.name} {item.env_name} {item.path}")) for item in found]
            if (unavailable != self.unavailable_apps
                    or (rows, warnings, blocked) != (self.menu_rows, self.menu_warnings, self.incompatible)
                    or (hints, recent, shortcuts) != (self.type_hints, self.downloads, self.document_shortcuts)):
                self.unavailable_apps = unavailable
                self.menu_rows, self.menu_warnings, self.incompatible = rows, warnings, blocked
                self.type_hints, self.downloads, self.document_shortcuts = hints, recent, shortcuts
                self.download_directory = directory
                self.show_apps()

        def failed(exc):
            display(([], [str(exc)], {}, set(), {}, [], None))

        self.scanning = True
        self.background(read, display, failed=failed)

    def show_apps(self):
        self.clear(self.app_rows)
        apps = self.library_rows
        total = len(apps) + len(self.menu_rows) + len(self.downloads)
        self.search_box.set_visible(bool(total) and (total > 1 or bool(self.filter)))
        layout = Gtk.Orientation.VERTICAL if self.split.get_collapsed() else Gtk.Orientation.HORIZONTAL
        self.app_tools.set_orientation(layout)
        self.app_tools.set_visible(self.search_box.get_visible() or self.find_apps.get_visible())
        self.open_files.set_visible(bool(total))
        self.primary.set_visible(bool(total))
        if self.menu_warnings:
            self.app_rows.append(text("一部の場所を検索できませんでした。「インストール済みを探す」で詳細を確認できます。",
                                      "warning"))
        if not total:
            self.filter = ""
            self.search_box.set_text("")
            start = placeholder(
                "Windows アプリを追加",
                "ダウンロードしたファイルを選ぶと、起動やインストールに進めます。\n"
                ".exe、.msi、.zip をここにドロップしても開けます。", "icon.svg")
            choose = button("アプリを選ぶ", self.guard(self.pick_program), "folder-open-symbolic",
                            style="suggested-action")
            choose.add_css_class("pill")
            open_files = button("文書や画像を開く", self.guard(self.pick_documents), style="flat")
            actions = box(choose, open_files, gap=6)
            actions.set_halign(Gtk.Align.CENTER)
            start.set_child(actions)
            self.app_rows.append(adaptive_status(start, title="Windows アプリ",
                                                 description=".exe、.msi、.zip を選べます。"))
            return
        query = search_key(self.filter)
        matches = [app for app, terms in apps if query in terms]
        found = [item for item, terms in self.menu_rows if query in terms]
        recent = [item for item in self.downloads if query in search_key(f"{item.product.title} {item.path}")]
        if not matches and not found and not recent:
            hint = ("一覧にないアプリは「インストール済みを探す」で検索できます。"
                    if self.find_apps.get_visible() else "「アプリを追加」からダウンロードしたアプリを選べます。")
            empty = placeholder("見つかりません", hint, "edit-find-symbolic")
            clear = button("すべて表示", lambda: self.search_box.set_text(""))
            clear.set_halign(Gtk.Align.CENTER)
            empty.set_child(clear)
            self.app_rows.append(adaptive_status(empty, title="見つかりません"))
            return
        running, failures = self.app_states
        programs, installers = [], []
        shown = matches[:self.visible_apps]
        for app in shown:
            key = app["id"]
            if key not in self.installer_rows:
                self.installer_rows[key] = self.is_installer(app)
            (installers if self.installer_rows[key] else programs).append(app)
        if any(packages.is_claude(self.store, app) for app in shown):
            self.preferences.claude_hint(self.app_rows)
        suggestions = found[:self.visible_apps - len(shown)]
        duplicates = Counter([app["name"] for app in matches] + [item.name for item in found])
        if programs or suggestions:
            view = listing()
            view.add_css_class("programs")
            for app in programs:
                view.append(self.app_row(app, running, failures, installer=False,
                                         duplicate=duplicates[app["name"]] > 1))
            for program in suggestions:
                view.append(self.menu_row(program, duplicate=duplicates[program.name] > 1))
            self.app_rows.append(view)
        if recent:
            self.app_rows.append(text("ダウンロードから追加", "heading", margin_top=6))
            self.app_rows.append(download_list(self.download_directory, recent, self.guard(self.dialogs.open_download),
                                                accept_drop=self.accept_document))
        if installers:
            view = listing(*(self.app_row(item, running, failures, installer=True) for item in installers))
            view.add_css_class("programs")
            attention = any(item["id"] in running or (item["id"], item["path"], item["environment"]) in failures
                            for item in installers)
            if (programs or suggestions) and not query and not attention:
                group = details(view, title=f"インストーラー（{len(installers)}）")
                group.set_expanded(self.installers_expanded)
                group.connect("notify::expanded", self._show_installers)
                self.app_rows.append(group)
            else:
                self.app_rows.append(text("インストーラー", "heading", margin_top=8))
                self.app_rows.append(view)
        remaining = len(matches) + len(found) - len(shown) - len(suggestions)
        if remaining:
            def more():
                self.visible_apps += APP_BATCH
                self.show_apps()

            self.app_rows.append(button(f"さらに {min(remaining, APP_BATCH)} 件を表示", self.guard(more)))

    def _show_installers(self, group, _):
        self.installers_expanded = group.get_expanded()

    def shortcut_button(self, item, path):
        group = file_support.recommendation(path, self.type_hints)
        if self.document_shortcuts is not None and group:
            return button("開くファイルの種類…", self.guard(lambda: offer_shortcut(self, item, group)),
                          "text-x-generic-symbolic", compact=self.split.get_collapsed(), style="flat")

    def menu_row(self, program, *, duplicate=False):
        blocked = program.path in self.incompatible
        launch = button("原因を確認" if blocked else "起動", self.guard(lambda: self.dialogs.open_program(program)),
                        "dialog-warning-symbolic" if blocked else "media-playback-start-symbolic",
                        compact=self.split.get_collapsed())
        more = button("アプリの詳細", self.guard(lambda: self.dialogs.program_details(program)),
                      "view-more-symbolic", compact=True)
        subtitle = line_setup.ISSUE_TITLE if blocked else Path(program.path).name
        if duplicate:
            subtitle += f"  ・  {program.env_name}"
        controls = [launch]
        if not blocked and (shortcut := self.shortcut_button(program, program.path)):
            controls.append(shortcut)
        item = row(program.name, subtitle, controls=(*controls, more))
        self.program_icon(item, program.path)
        self.accept_document(item, program)
        item.set_tooltip_text(program.path if duplicate else None)
        return item

    def running_apps(self):
        """Index current handoffs once per list, including apps with no browser integration."""
        active = {}
        jobs = self.jobs.list(active=True)
        # A fast exit can precede the next status tick, e.g. when returning from
        # a confirmation dialog. Drop stale close requests before drawing rows.
        self.dialogs.sync_stops({job["id"] for job in jobs if job["phase"] == "running"})
        for job in jobs:
            # A job may still be waiting for the shared Wine session even after
            # its own program closed or was explicitly stopped.
            if job["app"] and job["phase"] not in ("draining", "app_stopped"):
                active.setdefault(job["app"], ([], {}))[0].append(job)
        if active:
            for scheme, rule in browser_rules(self.store).items():
                if rule["app"] in active and (session := rule.get("session")):
                    active[rule["app"]][1][scheme] = session.get("forwarded", False)
        return active

    is_installer = staticmethod(diagnostics.is_installer)

    def app_row(self, app, active, failures, *, installer=None, duplicate=False):
        if installer is None:
            installer = self.is_installer(app)
        settings = button("アプリ設定", self.guard(lambda: self.dialogs.edit_app(app)),
                          "preferences-system-symbolic", compact=True)
        jobs, links = active.get(app["id"], ([], {}))
        running = bool(jobs)
        subtitle = ""
        if not running and not installer and (reason := self.unavailable_apps.get(app["path"])):
            if reason == "missing":
                message = "アプリ本体が見つかりません"
                action = button("場所を選び直す", self.guard(lambda: self.folders.locate_app(app)),
                                "folder-open-symbolic", compact=self.split.get_collapsed())
            else:
                message = "アプリの保存先にアクセスできません"
                action = button("再確認", self.refresh, "view-refresh-symbolic", compact=self.split.get_collapsed())
            if duplicate:
                message += f'  ・  {app["env_name"]}  ・  {Path(app["path"]).name}'
            item = row(app["name"], message, image="dialog-warning-symbolic", controls=(action, settings))
            item.set_tooltip_text(app["path"])
            return item
        if not running and app["path"] in self.incompatible:
            subtitle = line_setup.ISSUE_TITLE
            primary = button("原因を確認", self.guard(lambda: self.dialogs.run_app(app)),
                             "dialog-warning-symbolic", compact=self.split.get_collapsed())
            controls = [primary]
        elif not running:
            title = "インストール" if installer else "起動"
            primary = button(title, self.guard(lambda: self.dialogs.run_app(app)), "media-playback-start-symbolic",
                             compact=self.split.get_collapsed())
            controls = [primary]
        else:
            primary = settings
            stoppable = [job for job in jobs if job["kind"] == "exe" and job["phase"] == "running"]
            if stoppable:
                controls = [self.stop_button(stoppable)]
                if not installer:
                    primary = button("表示", self.guard(lambda: self.dialogs.present_app(app, stoppable)),
                                     "focus-windows-symbolic", compact=self.split.get_collapsed())
                    controls.insert(0, primary)
                subtitle = "実行中" if len(jobs) == 1 else f"{len(jobs)} 件を実行中"
                if len(jobs) == 1 and jobs[0]["id"] in self.dialogs.close_requests:
                    subtitle = "終了を依頼中"
            elif any(job["phase"] in ("running", "app_stopping", "stopping") for job in jobs):
                controls = []
                subtitle = "インストール中" if any(j["phase"] == "running" for j in jobs) else "停止処理中"
            else:
                primary = button("実行状況", lambda: self.show_page(Page.ACTIVITY),
                                 "content-loading-symbolic", compact=self.split.get_collapsed())
                controls = [primary]
                subtitle = "インストールの準備中" if installer else "起動の準備中"
        if links:
            subtitle += " ・ ログイン用リンクをアプリに送りました" if any(links.values()) else " ・ ブラウザー連携中"
        if running and (len(links) == 1 or packages.is_claude(self.store, app)):
            scheme = next(iter(links), "claude")
            controls.append(button("ログイン設定", self.guard(lambda: self.preferences.configure_link(scheme, app)),
                                   "web-browser-symbolic", compact=self.split.get_collapsed()))
        elif (not running and app["path"] not in self.incompatible
              and (failure := failures.get((app["id"], app["path"], app["environment"])))):
            if diskmark.possible_window_close(failure):
                subtitle = f'前回の終了値 {failure["code"]}'
                action, icon = "ログを表示", Page.LOGS.icon_name
            else:
                subtitle = ("前回の実行でエラーが記録されました" if failure["code"]
                            else "前回の起動を確認できませんでした")
                action, icon = "原因を確認", "dialog-warning-symbolic"
            controls.append(button(action, self.guard(lambda: self.dialogs.log(self.jobs.get(failure["id"]))),
                                   icon, compact=self.split.get_collapsed()))
        if installer and not running:
            def find_program():
                env = self.store.get("environments", app["environment"])
                self.dialogs.discover(env, product=diagnostics.installer_product(app["path"]))
            controls.insert(0, button("本体を探す", self.guard(find_program), "edit-find-symbolic",
                                      compact=self.split.get_collapsed()))
        elif not running and not subtitle and self.document_shortcuts is not None:
            if group := self.document_shortcuts.get(app["id"]):
                labels = [documents.type_title(k) for k in documents.groups(group)]
                subtitle = "ファイルの種類  ・  " + "、".join(labels[:2])
                if len(labels) > 2:
                    subtitle += f" ほか {len(labels) - 2} 種類"
            elif shortcut := self.shortcut_button(app, app["path"]):
                controls.append(shortcut)
        if duplicate:
            subtitle = "  ・  ".join(filter(None, (subtitle, app["env_name"])))
        item = row(app["name"], subtitle, controls=(*controls, settings))
        if running:
            # Activating the row itself must never shut down the app.
            item.set_activatable_widget(primary)
        self.program_icon(item, app["path"])
        if not installer:
            self.accept_document(item, app)
        item.set_tooltip_text(app["path"] if duplicate else None)
        return item

    def program_icon(self, item, path):
        item.add_prefix(self.program_image(path, 38))

    def program_image(self, path, size):
        artwork = icon("program.svg", size)
        if Path(path).suffix.lower() != ".msi":
            if not self.icon_queue:
                GLib.idle_add(self.load_icons)
            self.icon_queue.append((path, artwork))
        return artwork

    def accept_document(self, item, app):
        target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        target.connect("drop", self.document_drop, app)
        item.add_controller(target)

    def document_drop(self, _, files, x, y, app):
        paths = [item.get_path() for item in files.get_files()]
        if not paths or not all(paths):
            return False
        if any(Path(path).suffix.lower() in (".exe", ".msi", *packages.SUFFIXES) for path in paths):
            return self.open_drop(None, files, x, y)
        if isinstance(app, downloads.Download):
            self.guard(lambda: self.dialogs.open_download(app, documents.Selection.capture(paths)))()
        else:
            self.guard(lambda: self.folders.open_document(app, paths))()
        return True

    def load_icons(self):
        # Batch file reads and never touch GTK from the worker. Rows can be
        # destroyed by a search or a page change before their icons arrive.
        queue, self.icon_queue = self.icon_queue, []
        paths = [path for path, _ in queue]

        def display(values):
            for (_, widget), value in zip(queue, values):
                if value and widget.get_root():
                    try:
                        widget.set_from_paintable(Gdk.Texture.new_from_bytes(GLib.Bytes.new(value)))
                    except GLib.Error:
                        continue  # Retain the generic icon for an undecodable image.

        self.background(lambda: [embedded_icon(path) for path in paths], display)
        return GLib.SOURCE_REMOVE

    def settings_page(self):
        self.preferences.integrations(self.body)
        self.body.append(text("Windows の設定", "heading"))
        self.body.append(self.workspace.summary())
        options = listing()
        if self.has_ready_environment():
            edit = button("文字と表示を開く", self.guard(self.workspace.display_options),
                          "go-next-symbolic", compact=True, style="flat")
            options.append(row("文字と表示", "文字の大きさや見え方を調整する", image="preferences-desktop-font-symbolic",
                               controls=(edit,)))
        options.append(self.workspace.pc_row())
        self.body.append(options)
        self.body.append(text("詳細", "heading"))
        pages = listing()
        for page, description in (
            (Page.ENVIRONMENTS, "アプリごとの設定や追加ソフトを管理する"),
            (Page.RUNTIMES, "Wine やゲームに必要な機能を管理する"),
            (Page.LOGS, "起動履歴やエラーの詳細を見る"),
        ):
            control = button(page.title + "を開く", self.guard(lambda p=page: self.show_page(p)),
                             "go-next-symbolic", compact=True, style="flat")
            pages.append(row(page.title, description, image=page.icon_name, controls=(control,)))
        self.body.append(pages)
        self.body.append(self.preferences.about())

    def env_page(self):
        envs, deleted = self.envs.list(), self.envs.list(archived=True)
        self.body.append(text("標準環境", "heading"))
        self.body.append(self.workspace.summary())
        default = self.envs.defaults().get("id")
        active = {j["environment"] for j in self.jobs.list(active=True)}
        if not envs and not deleted:
            self.body.append(placeholder("実行環境はありません", "初めてアプリを開くときに自動で作成します。"
                                         "先に用意するには「環境を作成」を選んでください。", Page.ENVIRONMENTS.icon_name))
        if envs:
            self.body.append(text("すべての環境", "heading"))
            view = listing()
            for env in envs:
                state = "使用中" if env["id"] in active else ENV_PHASE[env["phase"]]
                runtime = "システム標準の Wine" if env["runtime"] == "system" else env["runtime_name"]
                subtitle = f'{WINDOWS[env["windows"]]}  ・  {ARCH[env["arch"]]}  ・  {runtime}  ・  {state}'
                actions = [button("管理", self.guard(lambda e=env: self.dialogs.manage(e)))]
                if env["phase"] == "ready":
                    actions.insert(0, button("アプリを探す", self.guard(lambda e=env: self.dialogs.discover(e)),
                                             "edit-find-symbolic", compact=True))
                title = env["name"] + ("  ・  標準" if env["id"] == default else "")
                view.append(row(title, subtitle, image=Page.ENVIRONMENTS.icon_name, controls=actions))
            self.body.append(view)
        if deleted:
            self.body.append(text("削除済み", "heading"))
            view = listing()
            for env in deleted:
                restore = button("復元", self.guard(lambda e=env: self.dialogs.restore(e)))
                view.append(row(env["name"], env["id"], controls=(restore,)))
            self.body.append(view)

    def runtime_page(self):
        if not self.runtime_rows:
            self.body.append(placeholder("確認中", "Wine のバージョンを確認しています。",
                                         "content-loading-symbolic"))
            return
        self.body.append(text("利用できる Wine", "heading"))
        self.body.append(box(self.runtime_icon, self.runtime_text, horizontal=True, gap=8))
        view = listing()
        for runtime in self.runtime_rows:
            name = "システム" if runtime["id"] == "system" else runtime["name"]
            controls = []
            if runtime["id"] != "system":
                controls.append(button("登録解除", self.guard(lambda r=runtime: self.dialogs.remove_runtime(r))))
            detail = runtime.get("error") or f'{runtime["loader"]}\n{runtime["server"]}'
            version = f'Wine {runtime["version"]}' if "version" in runtime else "使用不可"
            view.append(row(f"{name}  ・  {version}", detail, controls=controls,
                            image="dialog-warning-symbolic" if "error" in runtime else Page.RUNTIMES.icon_name))
        self.body.append(view)
        self.body.append(text("別の Wine を使うには、登録してから実行環境の作成時に選びます。"
                              "登録を解除しても Wine 本体は残ります。", "dim-label"))
        self.body.append(text("追加機能", "heading"))
        self.body.append(self.workspace.component_rows())

    def status_page(self):
        active = self.jobs.list(active=True)
        if not active:
            self.body.append(placeholder("実行中の処理はありません", "終了した処理は「ログ」で確認できます。",
                                         Page.ACTIVITY.icon_name))
            return
        for env_id in dict.fromkeys(j["environment"] for j in active):
            jobs = [j for j in active if j["environment"] == env_id]
            name = jobs[0]["env_name"]
            stop = button("環境を停止", self.guard(lambda e=env_id, n=name: self.dialogs.stop(e, n)))
            self.body.append(box(text(name, "heading", hexpand=True), stop, horizontal=True))
            self.body.append(listing(*(self.log_row(job) for job in jobs)))
        self.body.append(text("アプリの画面を閉じても、更新などの処理が続くことがあります。",
                              "dim-label"))

    def stop_button(self, jobs):
        title = self.dialogs.stop_label(jobs[0]) if len(jobs) == 1 else "停止"
        return button(title, self.guard(lambda: self.dialogs.stop_app(jobs)),
                      "media-playback-stop-symbolic", compact=self.split.get_collapsed())

    def log_row(self, job):
        show = button("ログを表示", lambda: self.dialogs.log(job), "go-next-symbolic", compact=True, style="flat")
        warning = job["error"] and not diskmark.possible_window_close(job)
        symbol = "dialog-warning-symbolic" if warning else Page.LOGS.icon_name
        controls = [show]
        if job["phase"] == "running" and job["kind"] == "exe":
            controls.insert(0, self.stop_button([job]))
        result = row(job["title"], job_subtitle(job), image=symbol, controls=controls)
        result.set_activatable_widget(show)
        return result

    def logs_page(self):
        recent = self.jobs.list()
        if recent:
            self.body.append(text("最近の処理（最大 100 件）", "heading"))
            self.body.append(listing(*(self.log_row(job) for job in recent)))
        else:
            self.body.append(placeholder("ログはありません", "アプリの起動や環境の初期化を記録します。", Page.LOGS.icon_name))


def launch(filename=None, failure=None, *, quick=False, document=None, show=None, choose_files=None):
    if not Gtk.init_check() or not Gdk.Display.get_default():
        raise Problem("画面に接続できません。端末では winharbor open または run を使用してください。")
    app = Harbor(filename, failure, quick=quick, document=document, choose_files=choose_files)
    code = app.run(["winharbor", show] if show else ["winharbor"])
    return code or app.error_code
