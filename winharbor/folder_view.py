"""GTK access to the same files from both sides of a Wine drive."""

from pathlib import Path

from . import diagnostics, documents, drives, line_setup
from .apps import Program
from .chooser import AppChooser
from .common import Problem, digest, inspect_file
from .desktop import document_settings
from .document_view import (
    OpenWithChoice,
    choose_again,
    pending_label,
    program_heading,
    remember_choice,
)
from .locations import Folders
from .widgets import (
    Gio,
    Gtk,
    box,
    button,
    choice,
    choose_file,
    details,
    listing,
    placeholder,
    row,
    text,
)
from .workspace import task

ICONS = {
    "Home": "user-home-symbolic", "Desktop": "user-desktop-symbolic",
    "Documents": "folder-documents-symbolic", "Downloads": "folder-download-symbolic",
    "Pictures": "folder-pictures-symbolic", "Music": "folder-music-symbolic",
    "Videos": "folder-videos-symbolic", "Drive": "drive-harddisk-symbolic",
}


class FolderView:
    def __init__(self, app):
        self.app = app
        self.folders = Folders(app.envs)
        self.key = None
        self.automatic = True
        self.location = None
        self.selection = None

    def page(self):
        app = self.app
        ready = {env["id"]: env["name"] for env in app.envs.list() if env["phase"] == "ready"}
        # Preparation can finish with this page still open. Avoid replacing
        # the menu during unrelated updates while a user is choosing an action.
        if not app.actions.get_first_child() or bool(ready) != (self.location is not None):
            self._actions(bool(ready))
        if not ready:
            app.clear(app.body)
            self.location = None
            empty = placeholder("フォルダーを表示するには", "初めて Windows アプリを開くと、ここに保存先が表示されます。",
                                "folder-open-symbolic")
            empty.set_child(button("今すぐ準備", app.guard(app.workspace.prepare)))
            app.body.append(empty)
            return
        if self.automatic or self.key not in ready:
            self.automatic = True
            default = app.envs.defaults().get("id")
            self.key = default if default in ready else next(iter(ready))
        selection = (self.key, self.automatic, tuple(ready.items()))
        if self.selection == selection and self.location and self.location.is_ancestor(app.body):
            # Do not interrupt an IME conversion or change the cursor position.
            app.body.remove(self.details)
        else:
            app.clear(app.body)
            self._fields(ready)
            self.selection = selection
        self._load(self.key)

    def _actions(self, ready):
        app = self.app
        app.clear(app.actions)
        copy_file = ("ファイルのパスをコピー", "text-x-generic-symbolic", self.choose)
        copy_folder = ("フォルダーのパスをコピー", "folder-symbolic", lambda: self.choose(folder=True))
        if ready and app.split.get_collapsed():
            app.action_menu(copy_file, copy_folder, ("更新", "view-refresh-symbolic", app.refresh))
            return
        app.actions.append(button("更新", app.refresh, "view-refresh-symbolic", compact=True))
        if ready:
            for title, symbol, action in (copy_file, copy_folder):
                app.actions.append(button(title, app.guard(action), symbol))

    def _fields(self, ready):
        app = self.app
        if len(ready) > 1:
            options = {"auto": "自動", **ready}
            field, selected = choice("保存先", options, "auto" if self.automatic else self.key)

            def change(*_):
                self.automatic = selected() == "auto"
                if not self.automatic:
                    self.key = selected()
                app.refresh()

            field.connect("notify::selected", change)
            title = "保存先を選ぶ" if self.automatic else f"保存先  ·  {ready[self.key]}"
            app.body.append(details(listing(field), title=title))
        key = self.key
        previous = self.location.get_text() if self.location else ""
        location = Gtk.Entry(hexpand=True, placeholder_text=r"Windows のパスを入力（例 C:\Program Files）",
                             text=previous)
        self.location = location
        show = button("場所を開く", app.guard(lambda: self.locate(key, location)))
        location.connect("activate", lambda *_: show.emit("clicked") if show.get_sensitive() else None)
        location.connect("changed", lambda *_: show.set_sensitive(bool(location.get_text().strip())))
        show.set_sensitive(bool(previous.strip()))
        app.body.append(box(location, show, horizontal=True, gap=8))

    def _load(self, key):
        app = self.app
        self.details = body = box(gap=12)
        app.body.append(body)

        def failed(exc):
            if body.get_parent():
                body.append(text(str(exc), "error", selectable=True))

        def loaded(places):
            if body.get_parent():
                self._display(body, places)

        app.background(lambda: self.folders.places(key), loaded, failed=failed)

    def _display(self, body, places):
        key = places["environment"]
        shared, private, pinned = listing(), listing(), listing()
        add = button("フォルダーを追加", self.app.guard(lambda: self._choose_pin(key)),
                     "list-add-symbolic", compact=self.app.split.get_collapsed())
        body.append(box(text("よく使うフォルダー", "heading", hexpand=True), add, horizontal=True))
        for item in places["items"]:
            view = pinned if "letter" in item else (shared if item["shared"] else private)
            show = button("フォルダーを開く", self.app.guard(lambda entry=item: self._open(key, entry)),
                          "folder-open-symbolic", compact=True, style="flat")
            copy = button("Windows のパスをコピー", self.app.guard(lambda entry=item: self._open(key, entry, copy=True)),
                          "edit-copy-symbolic", compact=True, style="flat")
            location = item["windows"]
            if item["shared"]:
                source = Path(item["path"])
                home = Path.home().resolve()
                local = Path("~") / source.relative_to(home) if source.is_relative_to(home) else source
                location = f"{local}  ↔  {location}"
            controls = [show, copy]
            if "letter" in item:
                if not item["available"]:
                    location += "（場所が変わったか、接続されていません）"
                    controls = []
                controls.append(button("一覧から外す", self.app.guard(lambda saved=item: self._unpin(key, saved)),
                                       "list-remove-symbolic", compact=True, style="flat"))
            view.append(row(item["name"], location, image=ICONS.get(item["id"], "folder-symbolic"),
                            controls=controls))
        if pinned.get_first_child():
            body.append(pinned)
        else:
            body.append(text("ここにフォルダーをドロップすると、Windows アプリの「開く」や「保存」からも選べます。",
                             "dim-label"))
        if shared.get_first_child():
            body.append(text("Linux と共通の場所", "heading"))
            body.append(text("Linux と Windows で同じファイルを編集できます。右のボタンで Windows 用のパスをコピーできます。",
                             "dim-label"))
            body.append(shared)
        if places["managed"] or places["available"]:
            connect = not places["managed"]
            label = "表示する" if connect else "解除"
            action = button(label, self.app.guard(lambda: self.drive(key, connect)))
            title = "ホームを H ドライブに表示" if connect else "ホームを H ドライブに表示中"
            body.append(listing(row(title, "Windows アプリの「開く」や「保存」でホームを選べます。",
                                    controls=(action,), image="drive-harddisk-symbolic")))
        if private.get_first_child():
            body.append(text("Windows アプリの保存先", "heading", margin_top=6))
            body.append(private)

    def locate(self, key, field):
        value = field.get_text()

        def resolved(target):
            if field.get_root() and field.get_text() == value and self.key == key:
                self._reveal(Path(target))

        scope = None if self.automatic else key
        self.app.background(lambda: self.folders.locate(scope, value), resolved)

    def _open(self, key, entry, *, copy=False):
        path = self.folders.checked_folder(key, entry)
        if copy:
            self._copy_path(entry["windows"])
        else:
            self._reveal(path)

    def reveal_program(self, info):
        if info != inspect_file(info.path):
            raise Problem("アプリの場所が変わりました。もう一度選択してください。")
        self._reveal(Path(info.path))

    def _reveal(self, path):
        # Use the containing-folder operation for files, including programs.
        # A pasted path must never double as a request to execute anything.
        launcher = Gtk.FileLauncher.new(Gio.File.new_for_path(str(path)))
        if path.is_dir():
            launcher.launch(self.app.window, None,
                            lambda widget, result: self.app.guard(lambda: widget.launch_finish(result))())
        else:
            launcher.open_containing_folder(self.app.window, None, lambda widget, result: self.app.guard(
                lambda: widget.open_containing_folder_finish(result))())

    def copy(self, key, path):
        if self.automatic and Path(path).is_relative_to(self.app.store.paths.prefixes):
            key = None
        self._copy_path(self.folders.convert(key, path))

    def _copy_path(self, value):
        self.app.window.get_clipboard().set(value)
        self.app.notify("Windows のパスをコピーしました。")

    def choose(self, *, folder=False):
        key = self.key
        choose_file(self.app.window, lambda path: self.copy(key, path), programs=False, folder=folder)

    def _choose_pin(self, key):
        choose_file(self.app.window, lambda path: self.pin(key, path), programs=False, folder=True)

    def pin(self, key, path):
        selected = drives.selection(self.app.store, path)
        name = self.app.store.get("environments", key)["name"]
        form = self.app.dialogs.form("フォルダーを追加", height=365, width=480)
        form.append(text(Path(selected["path"]).name, "title-3"), text(selected["path"], selectable=True),
                    text(f"「{name}」のアプリから、この場所をドライブとして開けます。"
                         "ファイルは移動しません。変更や削除は Linux 側にも反映されます。"),
                    text("追加する前に、このフォルダーを使っている Windows アプリを閉じてください。", "dim-label"))

        def done(item):
            self.app.dialogs.saved(form, f'{item["name"]} を {item["letter"]} ドライブに表示しました')

        form.submit("追加", lambda: task(self.app, form, "フォルダーを追加中…",
                                       lambda _: self.folders.pin(key, selected), done))
        form.present()

    def _unpin(self, key, item):
        form = self.app.dialogs.form("よく使うフォルダーから外す", height=320, width=480)
        message = (f'{item["letter"]} ドライブへのショートカットを外します。元のファイルは残ります。'
                   if item["managed"] else "ドライブの設定はそのまま残し、一覧から外します。")
        form.append(text(item["name"], "title-3"), text(item["path"], selectable=True),
                    text(message), text("一覧から外しても、Windows アプリからのアクセスは制限されません。", "dim-label"))
        form.submit("外す", lambda: task(
            self.app, form, "表示を解除中…", lambda _: self.folders.unpin(key, item["letter"], expected=item),
            lambda notice: self.app.dialogs.saved(form, notice)))
        form.present()

    def drive(self, key, connect):
        form = self.app.dialogs.form("ホームを H ドライブに表示" if connect else "H ドライブの表示を解除",
                                     height=285, width=475)
        message = ("この環境の Windows アプリからホーム内のファイルを直接読み書きできます。"
                   "信頼できるアプリにだけ使ってください。"
                   if connect else "H ドライブへのショートカットだけを外します。ホームのファイルは残ります。"
                   "解除しても、アプリからホームへのアクセスは制限されません。")
        form.append(text(message), text("この環境のアプリを閉じてから変更してください。", "dim-label"))
        form.submit("表示する" if connect else "解除", lambda: task(
            self.app, form, "表示を変更中…", lambda _: self.folders.home_drive(key, connect=connect),
            lambda message: self.app.dialogs.saved(form, message)))
        form.present()

    def choose_app(self, selection, *, precise=False):
        AppChooser(self.app, selection, precise=precise).show_choices()

    def locate_app(self, app):
        """Let the user identify a moved app. Never launch it from the repair flow."""
        record = self.app.store.get("apps", app["id"])
        if any(app.get(key) != value for key, value in record.items()):
            raise Problem("アプリの登録が変わりました。もう一度選んでください。")

        def location(title, path):
            # The directories may be the only difference between two identical names.
            return box(text(title, "heading"), text(path, selectable=True), gap=4)

        def review(path):
            info = inspect_file(path)
            if info.kind != "exe" or diagnostics.installer_file(info.path):
                raise Problem("インストーラーではなく、アプリ本体の .exe を選んでください。")
            form = self.app.dialogs.form("アプリの場所を変更", height=445, width=510)
            form.append(box(self.app.program_image(info.path, 42), text(record["name"], "title-2"),
                            horizontal=True, gap=14),
                        location("変更前の場所", record["path"]),
                        location("新しい場所", info.path),
                        text("次回は新しい場所から起動します。ファイルは移動も削除もしません。"),
                        text("起動時の確認を再開します。右クリックの候補、ログイン連携、"
                             "同じフォルダー内での設定の共有は解除されます。", "dim-label"))

            def save():
                task(self.app, form, "場所を変更中…", lambda _: self.app.apps.relocate(record, info),
                     lambda _: self.app.dialogs.saved(form, "アプリの場所を変更しました"))

            form.submit("変更する", save)
            form.set_focus(form.dismiss)
            form.present()

        choose_file(self.app.window, review, initial_folder=Path(record["path"]).parent,
                    title="Windows アプリを選ぶ")

    def open_document(self, app, selection, *, original=False):
        """A drop is never permission to execute an unreviewed replacement EXE."""
        if isinstance(app, Program):
            record = None
            info, title = app.info, app.name
        else:
            record = self.app.store.get("apps", app["id"])
            if any(app.get(key) != value for key, value in record.items()):
                raise Problem("アプリの登録が変わりました。もう一度選んでください。")
            info, title = inspect_file(record["path"]), record["name"]
            if info.path != app["path"] or info.kind != "exe" or self.app.is_installer(app):
                raise Problem("文書を開くアプリの本体を選んでください。")
        request = (selection if isinstance(selection, documents.Selection) else
                   documents.Selection.capture(selection, allow_folder=True))
        paths = request.checked_paths()
        selected = request.files
        if not original and line_setup.client_prefix(self.app.store, info.path):
            self.app.installers.line_problem(lambda: self.open_document(app, request, original=True))
            return
        offer = OpenWithChoice(self.app, record, request)
        height = (330 if len(paths) == 1 else 415) + (130 if offer.widget else 0)
        form = self.app.dialogs.form("ファイルを開く", height=height, width=495)
        form.append(program_heading(self.app, title, info.path), pending_label(request, installer=False))

        if offer.widget:
            form.append(offer.widget)
        remember = None
        if self.app.document and record and not record["trusted"]:
            remember = remember_choice()
            form.set_default_size(495, height + 130)
            form.append(listing(remember))

        if request.precise:
            form.append(choose_again(self.app, form, request))

        def check_files():
            request.checked_paths()
            if self.app.document and record:
                # The shortcut can be edited or removed while this dialog is open.
                kinds, multiple = document_settings(self.app.store, record["id"], verify=True)
                documents.selected_files(kinds, paths, multiple=multiple)

        def start(target):
            check_files()
            key = self.app.jobs.run(target, expected=info, files=[item["path"] for item in selected],
                                    desktop=bool(self.app.document))
            self.app.dialogs.watch(form, key, pending=request, review=(target, info))

        def launch():
            nonlocal record
            check_files()
            if remember and remember.get_active():
                def trust(_):
                    return self.app.apps.confirm(record, info, game=bool(record["game"]), fingerprint=digest(info),
                                                 selection=request)
                task(self.app, form, "アプリを確認中…", trust, start)
            elif not record:
                group = ",".join(offer.groups) if offer.active() else None
                record = self.app.apps.register(app, file_types=group)
                start(record)
            elif offer.active():
                def register(_):
                    self.app.apps.offer_documents(record, info, offer.previous, offer.groups)
                    return record
                task(self.app, form, "ファイルを開く候補に追加中…", register, start)
            else:
                start(record)

        def ready(changed):
            if changed:
                form.failure(Problem("アプリ本体が変更されています。先に「アプリ」から本体を確認してください。"))
                return
            form.submit("開く", launch)

        form.present()
        task(self.app, form, "アプリを確認中…", lambda _: self.app.jobs.file_changed(record, info), ready)
