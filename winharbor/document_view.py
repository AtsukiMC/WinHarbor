"""Per-application file types. Edit a draft until the application form is saved."""

from pathlib import Path

from . import desktop, documents, downloads, file_support
from .apps import Program
from .common import Problem, inspect_file
from .i18n import tr
from .locations import download_folder
from .widgets import (
    Form,
    Gtk,
    Pango,
    box,
    button,
    details,
    listing,
    row,
    text,
    toggle,
)
from .workspace import task


def download_directory(store):
    if not downloads.enabled(store):
        return None
    if folder := download_folder():
        return folder
    for name in ("Downloads", "ダウンロード"):
        folder = Path.home() / name
        if folder.is_dir():
            return folder


def _location(path):
    return text(path, "dim-label", "caption", wrap=False, ellipsize=Pango.EllipsizeMode.MIDDLE,
                selectable=True, can_focus=False, hexpand=True, tooltip_text=path)


def program_heading(app, title, path):
    """Show which executable receives the document, even for apps with the same name."""
    return box(app.program_image(path, 42), box(text(title, "title-2"), _location(path), gap=5),
               horizontal=True, gap=14)


def remember_choice():
    return toggle(tr("次回からこのアプリの確認を省略"), False,
                  tr("次回は確認画面を表示せずに開きます。アプリ本体が変わると再確認します。"))


def choose_again(app, form, selection):
    """Keep the original files when the user picked the wrong application."""
    def reopen():
        app.folders.choose_app(selection, precise=True)
        # A new, explicitly chosen program cannot inherit a named shortcut's authority.
        app.document = None
        app.error_code = 0
        form.close()

    return button(tr("別のアプリを選ぶ…"), lambda: form.invoke(reopen), "go-previous-symbolic", style="flat")


def pending_label(selection, *, installer):
    message = (tr("インストール後に、このファイルを開くアプリを選んでください。") if installer else
               tr("上書き保存すると、Linux 上の元のファイルが更新されます。"))
    paths = "\n".join(item["path"] for item in selection.files)
    if selection.folder and not installer:
        message = tr("Linux 上のフォルダーを開きます。ここで削除したファイルは Linux からも消えます。")
    if len(selection.files) == 1:
        name = text(selection.title, "heading", wrap=False, ellipsize=Pango.EllipsizeMode.MIDDLE,
                    tooltip_text=selection.title)
        summary = box(name, _location(paths), gap=3)
    else:
        summary = details(text(paths, selectable=True), title=tr("{0}を確認", selection.title))
        if not installer:
            message = tr("{0}をまとめて開きます。上書き保存すると、Linux 上の元のファイルが更新されます。", selection.title)
    if not installer and not selection.folder and not selection.groups:
        message += tr(" この種類のファイルは右クリックの候補に追加できません。")
    return box(summary, text(message, "dim-label"), gap=4)


def download_list(directory, items, on_select, *, accept_drop=None):
    view = listing()
    for item in items:
        choose = button(tr("追加…"), lambda source=item: on_select(source))
        source = f"{item.kind}  ·  {item.path.relative_to(directory)}"
        if accept_drop and item.product.types:
            source = f"{file_support.label(item.product.types[0])}\n{source}"
        option = row(item.product.title, source, image="folder-download-symbolic", controls=(choose,))
        option.set_tooltip_text(str(item.path))
        if accept_drop:
            accept_drop(option, item)
        view.append(option)
    return view


def offer_shortcut(app, item, group):
    """A short path from an existing app to the file manager, without editing launch settings."""
    program = isinstance(item, Program)
    info = item.info if program else inspect_file(item["path"])
    title = item.name if program else item["name"]
    before = ("none", False)
    if not program and desktop.document_settings(app.store, item["id"]) != before:
        raise Problem(tr("ファイルの種類はすでに登録されています。アプリ設定で確認できます。"))
    form = app.dialogs.form(tr("「別のアプリケーションで開く」に追加"), width=490, height=380)
    types = FileTypes(app, form, (group, False))
    types.widget.set_title(tr("このアプリで開くファイルの種類"))
    form.append(text(title, "title-2"), listing(types.widget),
                text(tr("選んだ種類のファイルを右クリックすると、このアプリを選べます。Linux のアプリメニューにも追加します。")),
                text(tr("既定のアプリがない場合は、このアプリで自動的に開くことがあります。"), "dim-label"),
                text(info.path, "caption", "dim-label", selectable=True))

    def save():
        selected, multiple = types.selection, types.multiple
        if selected == "none":
            raise Problem(tr("ファイルの種類を選んでください。"))

        def register(_):
            if program:
                app.apps.register(item, file_types=selected, multiple=multiple)
            else:
                record = app.store.get("apps", item["id"])
                if any(item.get(key) != value for key, value in record.items()):
                    raise Problem(tr("アプリの設定が変わりました。もう一度選んでください。"))
                app.apps.offer_documents(record, info, before, documents.groups(selected), multiple=multiple)

        task(app, form, tr("候補に追加中…"), register,
             lambda _: app.dialogs.saved(form, tr("{0} を「別のアプリケーションで開く」に追加しました", title)))

    form.submit(tr("追加"), save)
    form.present()


class MenuChoice:
    """Opt in to the launcher or to the launcher and its displayed file types."""

    def __init__(self, group=None, *, menu_title=None, precise=False):
        self.precise = precise
        self.menu = toggle(menu_title or tr("Linux のアプリメニューにも追加"))
        self.files = toggle(tr("「別のアプリケーションで開く」に追加"))
        self.files.connect("notify::active", self._sync)
        self.widget = listing(self.files, self.menu)
        self.group = None
        self.select(group)

    def select(self, group):
        # Consent for one ZIP member must not travel to another one.
        self.files.set_active(False)
        self.group = group
        self.files.set_visible(bool(group))
        self.menu.set_visible(not (group and self.precise))
        if group:
            labels = tr("、").join(file_support.label(k) for k in documents.groups(group))
            if self.precise:
                labels = tr("{0} の候補と Linux のアプリメニューに表示します。", labels)
            self.files.set_subtitle(labels)

    def _sync(self, *_):
        adding = self.files.get_active()
        if adding:
            self.previous = self.menu.get_active()
            self.menu.set_active(True)
            self.menu.set_subtitle(tr("右クリックの候補に追加すると、こちらもオンになります。"))
        else:
            self.menu.set_active(self.previous)
            self.menu.set_subtitle("")
        self.menu.set_sensitive(not adding)

    def values(self):
        return self.menu.get_active(), self.group if self.files.get_active() else None


class OpenWithChoice:
    """An optional shortcut for the file types in the current selection."""

    def __init__(self, app, record, selection):
        self.widget = None
        if not desktop.installed(app.store):
            return
        if not selection.groups or not all(Path(item["path"]).is_file() for item in selection.files):
            return
        self.previous = desktop.document_settings(app.store, record["id"]) if record else ("none", False)
        current = documents.groups(self.previous[0])
        self.groups = [key for key in documents.groups(selection.groups) if not documents.covers(current, key)]
        if not self.groups:
            return
        labels = tr("、").join(documents.type_title(key) for key in self.groups)
        self.toggle = toggle(tr("「別のアプリケーションで開く」に追加"), False, labels)
        note = tr("Linux のアプリメニューにも追加します。既定のアプリがない場合は、このアプリで自動的に開くことがあります。")
        if self.previous[1]:
            note += tr("複数のファイルをまとめて開く設定を引き継ぎます。")
        self.widget = box(listing(self.toggle), text(note, "dim-label", "caption"), gap=6)

    def active(self):
        return self.widget is not None and self.toggle.get_active()


class FileTypes:
    def __init__(self, app, parent, settings):
        self.app = app
        self.parent = parent
        self.selection, self.multiple = settings
        edit = button(tr("ファイルの種類を選ぶ"), self.edit, "go-next-symbolic", compact=True, style="flat")
        self.widget = row(tr("「別のアプリケーションで開く」"), controls=(edit,))
        self.describe()

    def describe(self):
        names = [documents.type_title(key) for key in documents.groups(self.selection)]
        summary = tr("、").join(names[:2]) or tr("追加しない")
        if len(names) > 2:
            summary += tr(" ほか {0} 種類", len(names) - 2)
        if self.multiple:
            summary += tr("  ·  まとめて開く")
        self.widget.set_subtitle(summary)

    def edit(self):
        form = Form(self.app, self.parent, tr("ファイルの種類"), width=490, height=575)
        form.append(text(tr("このアプリで開くファイルの種類を選んでください。既定のアプリがない場合は、このアプリで自動的に開くことがあります。")))
        multiple = toggle(tr("複数のファイルをまとめて開く"), self.multiple,
                          tr("複数のファイルを同時に開けるアプリでのみオンにしてください。"))
        types = listing()
        states = {}

        def update(*_):
            multiple.set_sensitive(any(check.get_active() for check in states.values()))

        current = documents.groups(self.selection)

        def add(key, subtitle):
            check = Gtk.CheckButton(active=key in current, valign=Gtk.Align.CENTER)
            item = row(documents.type_title(key), subtitle)
            item.add_prefix(check)
            item.set_activatable_widget(check)
            item.set_activatable(True)
            types.append(item)
            states[key] = check
            check.connect("toggled", update)
            return item

        for key in current:
            if key in documents.EXACT_TYPES:
                add(key, tr("ファイルを開いたときに追加した種類"))
        for key, (_, mimes) in documents.TYPES.items():
            extensions = list(dict.fromkeys(suffix for items in mimes.values() for suffix in items))
            sample = "  ".join(extensions[:5]) + (tr("  など") if len(extensions) > 5 else "")
            add(key, sample).set_tooltip_text("  ".join(extensions))

        def apply():
            selected = [key for key, check in states.items() if check.get_active()]
            self.selection = ",".join(documents.groups(",".join(selected))) if selected else "none"
            self.multiple = bool(selected) and multiple.get_active()
            self.describe()
            form.close()

        update()
        form.append(listing(multiple), types)
        form.submit(tr("選択"), apply)
        form.present()
