"""Choose a Windows application for local documents without executing the documents."""

from collections import Counter
from pathlib import Path

from . import desktop, documents, downloads, file_support
from .apps import Program, unavailable_paths
from .common import Problem, search_key
from .document_view import download_directory, download_list
from .i18n import tr
from .widgets import Form, Gdk, Gtk, box, button, choose_file, listing, row, text


def _path(item):
    return Path(item.path if isinstance(item, Program) else item["path"])


class AppChooser(Form):
    """The file picker stays available even if scanning a C drive fails or is slow."""

    def __init__(self, app, selection, *, precise=False):
        if isinstance(selection, documents.Selection):
            selection.checked_paths()
            self.pending = selection.by_format()
        else:
            self.pending = documents.Selection.capture(selection, precise=precise, allow_folder=not precise)
        title = self.pending.title
        super().__init__(app, app.window, tr("アプリを選ぶ"), width=520, height=485)
        self.app = app
        self.directory = download_directory(app.store)
        self.group = self.pending.groups
        self.dismiss.set_label(tr("キャンセル"))
        prompt = tr("フォルダーを開く Windows アプリ") if self.pending.folder else tr("このファイルを開く Windows アプリ")
        browse = button(tr("この PC から選ぶ…"), self._browse, "folder-open-symbolic", style="suggested-action")
        browse.set_halign(Gtk.Align.START)
        heading = text(title, "title-3", selectable=True, can_focus=False)
        self.append(box(heading, text(prompt, "dim-label"), gap=4), browse)
        self.set_focus(browse)
        self.append(text(tr("アプリ本体（.exe）、ZIP、インストーラーを選ぶか、ここにドロップしてください。"),
                         "dim-label", "caption"))
        target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        target.connect("drop", self._drop)
        self.add_controller(target)
        self.status = text(tr("登録済みのアプリを探しています…"), "dim-label")
        self.append(self.status)

    def show_choices(self):
        self.present()
        self.app.background(self._read, self._display, failed=self._failed)

    def _failed(self, exc):
        if self.get_visible():
            self.status.set_visible(False)
            self.failure(exc)

    def _browse(self):
        choose_file(self, lambda path: self.invoke(lambda: self._add(path)), archives=True,
                    initial_folder=self.directory, title=tr("Windows アプリを選ぶ"))

    def _drop(self, _, files, x, y):
        paths = [file.get_path() for file in files.get_files()]
        if len(paths) != 1 or not paths[0]:
            self.failure(Problem(tr("この PC の Windows アプリを 1 件だけ選んでください。")))
            return False
        self.invoke(lambda: self._add(paths[0]))
        return True

    def _add(self, path):
        if not self.get_visible():
            return
        self.app.dialogs.add_for_document(path, self.pending.by_format())
        self.close()

    def _read(self):
        app = self.app
        preferred = desktop.document_apps(app.store, self.group) if self.group else set()
        catalog = app.apps.list()
        unavailable = unavailable_paths(record["path"] for record in catalog)
        records = [r for r in catalog if r["path"] not in unavailable and not app.is_installer(r)]
        programs, warnings = app.apps.scan(menu_only=True)
        if unavailable:
            warnings.append(tr("見つからないアプリがあります。WinHarbor の「アプリ」で保存場所を確認してください。"))
        sources = [a["path"] for a in records] + [item.path for item in programs]
        hints = {} if self.pending.folder else file_support.hints(app.store, sources, warnings)

        extensions = self.pending.extensions

        def rank(path):
            matches = file_support.matches(path, extensions, hints, infer=not self.pending.precise)
            return 1 if matches else 2

        rows = [(0 if item["id"] in preferred else rank(item["path"]), item["name"], item["env_name"], item)
                for item in records]
        rows.extend((rank(item.path), item.name, item.env_name, item) for item in programs)
        rows.sort(key=lambda row: (row[0], row[1].casefold(), row[2]))
        # Browsing for an EXE is independent of the optional download suggestions.
        # Only the legacy library flow scans a folder for known products.
        recent = []
        if not self.pending.precise:
            recent = [item for item in downloads.find(self.directory, sources) if item.supports(self.pending)]
        return rows, recent, warnings

    def _select(self, item):
        if isinstance(item, downloads.Download):
            self.app.dialogs.open_download(item, self.pending)
        else:
            self.app.folders.open_document(item, self.pending)
        self.close()

    def _programs(self, choices, counts):
        view = listing()
        for priority, name, env_name, item in choices[:60]:
            source = _path(item)
            subtitle = source.name
            if priority == 0:
                subtitle = "、".join(documents.type_title(k) for k in documents.groups(self.group))
            if counts[name] > 1:
                subtitle = f"{source}  ·  {env_name}"
            pick = button(tr("選択"), lambda target=item: self.invoke(lambda: self._select(target)),
                          "go-next-symbolic", compact=True, style="flat")
            option = row(name, subtitle, controls=(pick,))
            option.set_tooltip_text(str(source))
            self.app.program_icon(option, str(source))
            view.append(option)
        return view

    def _display(self, result):
        if not self.get_visible():
            return
        rows, recent, warnings = result
        self.status.set_visible(False)
        for message in warnings:
            self.append(text(message, "warning"))
        if not rows and not recent:
            self.set_default_size(520, 300)
            return
        search = Gtk.SearchEntry(placeholder_text=tr("アプリを検索"), visible=len(rows) + len(recent) > 6)
        results = box()

        def render(*_):
            self.app.clear(results)
            query = search_key(search.get_text())
            choices = [item for item in rows if not query or query in search_key(item[1])
                       or query in search_key(_path(item[3]).name)]
            available = [item for item in recent if query in search_key(f"{item.product.title} {item.path.name}")]
            counts = Counter(name for _, name, _, _ in choices)
            matches = [item for item in choices if item[0] < 2]
            others = [item for item in choices if item[0] == 2]
            if matches:
                results.append(self._programs(matches, counts))
            if available:
                results.append(text(tr("ダウンロードから追加"), "heading"))
                results.append(download_list(self.directory, available, lambda item: self.invoke(lambda: self._select(item))))
            if others:
                results.append(text(tr("その他のアプリ") if matches or available else tr("登録済みのアプリ"), "heading"))
                results.append(self._programs(others, counts))
            if not choices and not available:
                results.append(text(tr("一致するアプリがありません。"), "dim-label"))
            elif len(matches) > 60 or len(others) > 60:
                results.append(text(tr("先頭の 60 件を表示しています。検索で絞り込めます。"), "dim-label"))

        self.append(search, results)
        search.connect("search-changed", render)
        render()
