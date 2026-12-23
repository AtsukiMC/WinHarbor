"""Preview a portable application and let the user choose what to add."""

from pathlib import Path

from . import archives, desktop, diagnostics, file_support, portable
from .common import Problem, file_identity, inspect_file, search_key
from .document_view import MenuChoice, choose_again, pending_label
from .file_prompt import LaunchSettings
from .i18n import tr
from .start_menu import auxiliary
from .widgets import (
    Form,
    GLib,
    Gtk,
    box,
    button,
    details,
    icon,
    listing,
    row,
    text,
)
from .workspace import task


def _setup(member):
    return bool(member and diagnostics.INSTALLER.search(Path(member).stem))


def _description(item):
    path = Path(item.path)
    parts = []
    # "Uninstaller" also contains the word "installer".
    if auxiliary(path.name):
        parts.append(tr("更新・削除などの補助ツールの可能性があります"))
    elif _setup(item.path):
        parts.append(tr("セットアップ"))
    parts.append("64 bit" if item.arch == "x64" else "32 bit")
    if path.parent != Path("."):
        parts.append(str(path.parent))
    return "  ·  ".join(parts)


class PortablePrompt(Form):
    def __init__(self, app, path, *, game=False, download=None, pending=None):
        super().__init__(app, app.window, tr("ZIP からアプリを追加"), width=525, height=665 if pending else 620)
        self.app = app
        self.path = Path(path)
        self.game = game
        self.download = download
        self.pending = pending
        self.member = None
        self.selected_check = None
        self.menu = None
        self.size = text("", "dim-label")
        self.title_label = text(self.path.name, "title-3", selectable=True)
        self.append(box(icon("package-x-generic-symbolic", 42),
                        box(self.title_label, self.size, gap=4), horizontal=True, gap=14))

    def review(self):
        self.present()

        def inspect(_):
            try:
                expected = self.download.identity if self.download else None
                return archives.preview(self.path, expected=expected)
            except Problem as exc:
                # An encrypted or unsupported ZIP can still be opened as a
                # document, but must never fall back to launching a program.
                return exc

        task(self.app, self, tr("ZIP の中身を確認中…"), inspect, self._display)

    def _document(self):
        self.app.folders.choose_app(self.path)
        self.close()

    def _display(self, archive):
        document = button(tr("ZIP のまま別のアプリで開く…"), lambda: self.invoke(self._document), style="flat")
        if self.pending:
            document = choose_again(self.app, self, self.pending)
        if isinstance(archive, Problem):
            self.append(text(str(archive), "warning"), document)
            return
        self.archive = archive
        self.size.set_label(tr("展開後 {0}", GLib.format_size(archive.expanded)))
        if not archive.executables:
            self.append(text(tr("この ZIP には起動できる Windows アプリが見つかりませんでした。")), document)
            return
        self.selection = box()
        self.append(self.selection)
        self.options = LaunchSettings(self.app, self.app.envs.standard(), game=self.game)
        self.note = text("")
        # Keep the download and safety notice above even a long list of programs.
        self.append(self.note, self.options.notice)
        self.add_only = button(tr("追加のみ"), lambda: self.invoke(lambda: self._add(run=False)))
        self.submit(tr("追加して開く"), lambda: self._add(run=True))
        if desktop.installed(self.app.store):
            self.menu = MenuChoice(precise=bool(self.pending and self.pending.precise))
        programs = archive.executables
        more = [self.options.widget, text(str(self.path), "caption", "dim-label", selectable=True)]
        if self.download:
            # Only the reviewed product may receive a pending document. Updaters
            # and other bundled executables are still visible in the details.
            programs = (archive.select(self.download.member),)
            others = [item.path for item in archive.executables if item.path != self.download.member]
            if others:
                more.extend((text(tr("一緒に展開されるプログラム"), "heading"), text("\n".join(others), selectable=True)))
        self._programs(programs)
        if self.menu:
            self.append(self.menu.widget)
        self._update()
        # Saving without opening would discard a document the user just chose.
        if self.pending:
            more.append(self.add_only)
        else:
            self.append(self.add_only)
        self.append(details(*more), document)

    def _programs(self, programs):
        multiple = len(programs) > 1
        if multiple:
            self.append(text(tr("開くファイルを選んでください"), "heading"))
        else:
            self.member = programs[0].path
        choices = listing()
        group = None
        self.rows = {}
        for item in programs:
            path = Path(item.path)
            option = row(path.name, _description(item))
            if multiple:
                check = Gtk.CheckButton(valign=Gtk.Align.CENTER)
                if group is None:
                    group = check
                else:
                    check.set_group(group)
                check.connect("toggled", self._select, item.path)
                option.add_prefix(check)
                option.set_activatable_widget(check)
                option.set_activatable(True)
            self.rows[item.path] = option
            choices.append(option)
        if len(programs) > 6:
            search = Gtk.SearchEntry(placeholder_text=tr("ファイル名やフォルダーで絞り込む"))
            self.empty = text(tr("一致するアプリがありません。"), "dim-label", visible=False)
            self.append(search, self.empty)
            search.connect("changed", self._filter)
        self.append(choices)

    def _filter(self, search):
        query = search_key(search.get_text())
        for path, option in self.rows.items():
            option.set_visible(query in search_key(path))
        self.empty.set_visible(not any(row.get_visible() for row in self.rows.values()))
        if self.selected_check and not self.rows[self.member].get_visible():
            self.selected_check.set_active(False)
            self.selected_check = None
            self.member = None
            self._update()

    def _select(self, widget, member):
        if widget.get_active():
            self.selected_check = widget
            self.member = member
            self._update()

    def _update(self):
        setup = _setup(self.member)
        helper = self.member and auxiliary(Path(self.member).name)
        product = None
        if self.member:
            product = file_support.setup_product(self.member) if setup else file_support.product(self.member)
        if self.pending:
            self.app.clear(self.selection)
            if self.member:
                self.selection.append(pending_label(self.pending, installer=setup))
            else:
                self.selection.append(text(self.pending.title, "heading", selectable=True))
        self.selection.set_visible(bool(self.pending))
        self.title_label.set_label(product.title if product else self.path.name)
        description = tr("展開後 {0}", GLib.format_size(self.archive.expanded))
        self.size.set_label(f"{self.path.name}  ·  {description}" if product else description)
        self.submit_button.set_sensitive(bool(self.member))
        self.add_only.set_sensitive(bool(self.member))
        self.submit_button.set_label(tr("セットアップを開く") if setup and not helper else tr("追加して開く"))
        self.note.remove_css_class("warning")
        if not self.member:
            self.note.set_label(tr("ZIP は自動で展開します。アプリ名を目印に、本体のファイルを選んでください。"))
        elif helper:
            self.note.set_label(tr("更新や削除に使うプログラムかもしれません。アプリ本体を開く場合は選び直してください。"))
            self.note.add_css_class("warning")
        elif setup:
            self.note.set_label(tr("ZIP を展開してセットアップを開始します。完了後にアプリ本体を選べます。"))
        else:
            self.note.set_label(tr("ZIP は自動で展開します。次回は元の ZIP がなくても「アプリ」から開けます。"))
        if self.menu:
            self.menu.widget.set_visible(bool(self.member) and not setup)
            group = product.types[0] if product else None
            if self.pending:
                group = self.pending.groups
            self.menu.select(group if self.menu.widget.get_visible() else None)
            # Reset the independent launcher opt-in too, after select() has
            # restored the value from before the file-type switch was enabled.
            self.menu.menu.set_active(False)

    def _add(self, *, run):
        if not self.member or not self.rows[self.member].get_visible():
            raise Problem(tr("表示されているアプリから選び直してください。"))
        member = self.archive.select(self.member).path
        if self.download and self.download.member != member:
            raise Problem(tr("選んだアプリと ZIP の内容が一致しません。"))
        if self.pending and run:
            self.pending.checked_paths()
        target, game, install = self.options.prepare(run=run)
        key = None if target in ("auto", "separate") else target
        menu, file_types = self.menu.values() if self.menu and self.menu.widget.get_visible() else (False, None)

        def work(progress):
            if install:
                try:
                    identity = file_identity(self.archive.path.lstat())
                except OSError as exc:
                    raise Problem(tr("ZIP を確認できません。保存場所を確認してください。")) from exc
                if identity != self.archive.identity:
                    raise Problem(tr("確認中に ZIP が変更されました。もう一度選択してください。"))
                install(progress)
                if self.pending and run:
                    self.pending.checked_paths()
            record = portable.add(self.app.store, self.archive, member=member, environment=key,
                                  separate=target == "separate", game=game, menu=menu,
                                  file_types=file_types, progress=progress)
            info = inspect_file(record["path"])
            if self.pending and run and self.app.jobs.file_changed(record, info):
                raise Problem(tr("アプリ本体が変更されました。先にアプリ一覧で確認してください。"))
            return record, info

        def complete(result):
            record, info = result
            self.app.refresh()
            if run:
                self.app.dialogs.run_app(record, expected=info, pending=self.pending)
            else:
                self.app.notify(tr("{0} を追加しました", record['name']))
            self.close()

        task(self.app, self, tr("アプリを準備中…"), work, complete)
