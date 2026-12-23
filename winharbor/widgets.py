"""Native GTK controls and dialog behavior. No catalog or process logic here."""

import json
import logging
import sqlite3
from contextlib import contextmanager

import gi

from .common import Problem, arguments, parse_arguments
from .desktop import asset
from .i18n import tr


def _gtk():
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    gi.require_version("Gdk", "4.0")
    from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango
    return Adw, Gdk, Gio, GLib, GObject, Gtk, Pango


Adw, Gdk, Gio, GLib, GObject, Gtk, Pango = _gtk()


def box(*children, gap=12, horizontal=False, margin=0):
    result = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL if horizontal else Gtk.Orientation.VERTICAL,
                     spacing=gap, margin_top=margin, margin_bottom=margin,
                     margin_start=margin, margin_end=margin)
    for child in children:
        result.append(child)
    return result


def text(value, *classes, wrap=True, **kwargs):
    result = Gtk.Label(label=value, xalign=0, wrap=wrap, wrap_mode=Pango.WrapMode.WORD_CHAR, **kwargs)
    for style in classes:
        result.add_css_class(style)
    return result


def icon(name, size=18):
    if name.endswith(".svg"):
        paintable = Gdk.Texture.new_from_bytes(GLib.Bytes.new(asset(name)))
        result = Gtk.Image.new_from_paintable(paintable)
    else:
        result = Gtk.Image.new_from_icon_name(name)
    result.set_pixel_size(size)
    return result


def button(title, action, symbol=None, *, style=None, compact=False):
    widget = Gtk.Button(valign=Gtk.Align.CENTER)
    if compact:
        widget.set_icon_name(symbol)
        widget.set_tooltip_text(title)
        widget.update_property([Gtk.AccessibleProperty.LABEL], [title])
    elif symbol:
        content = box(icon(symbol, 16), text(title, wrap=False), horizontal=True, gap=6)
        content.set_halign(Gtk.Align.CENTER)
        widget.set_child(content)
        widget.update_property([Gtk.AccessibleProperty.LABEL], [title])
    else:
        widget.set_label(title)
    if style:
        widget.add_css_class(style)
    widget.connect("clicked", lambda *_: action())
    return widget


def row(title, subtitle="", *, image=None, controls=(), size=22):
    # Some libadwaita versions apply the constructor subtitle before use-markup.
    # Set user-provided labels only after markup has been disabled.
    widget = Adw.ActionRow(use_markup=False, title_lines=2, subtitle_lines=2)
    widget.set_title(title)
    widget.set_subtitle(subtitle)
    if image:
        widget.add_prefix(icon(image, size))
    for control in controls:
        widget.add_suffix(control)
    if controls and isinstance(controls[0], Gtk.Button):
        widget.set_activatable_widget(controls[0])
        widget.set_activatable(True)
    if subtitle:
        widget.set_tooltip_text(title + "\n" + subtitle)
    return widget


def listing(*rows):
    view = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
    view.add_css_class("boxed-list")
    for item in rows:
        view.append(item)
    return view


def details(*children, title=None):
    """Keep optional controls reachable by keyboard without filling the first screen."""
    control = Gtk.Expander(label=title or tr("詳細設定"), expanded=False)
    content = box(*children, gap=10)
    content.set_margin_top(10)
    control.set_child(content)
    return control


def entry(title, value=""):
    result = Adw.EntryRow(title=title, use_markup=False)
    result.set_text(value)
    return result


class LaunchOptions:
    """Edit independent arguments without shell quoting. Preserve empty values."""

    def __init__(self, form, encoded):
        self.form = form
        self.fields = []
        self.values = listing()
        self.raw = entry(tr("起動引数（JSON 配列）"), encoded)
        self.add_button = button(tr("オプションを追加"), self.add, "list-add-symbolic")
        self.mode = button(tr("JSON で編集"), lambda: form.invoke(self.switch), style="flat")
        self.widget = box(text(tr("起動時のオプション"), "heading"), self.values,
                          self.add_button, self.mode, gap=6)
        self._show_fields(parse_arguments(encoded))

    def add(self, value=""):
        field = entry(tr("オプション"), value)
        remove = button(tr("このオプションを削除"), lambda: self._remove(field),
                        "list-remove-symbolic", compact=True, style="flat")
        field.add_suffix(remove)
        self.values.append(field)
        self.fields.append(field)

    def _remove(self, field):
        self.values.remove(field)
        self.fields.remove(field)

    def _show_fields(self, values):
        self.add_button.set_visible(True)
        self.mode.set_label(tr("JSON で編集"))
        for value in values:
            self.add(value)

    def switch(self):
        values = self.read()
        if self.raw.get_parent():
            self.values.remove(self.raw)
            self._show_fields(values)
        else:
            self.raw.set_text(json.dumps(values, ensure_ascii=False))
            for field in self.fields.copy():
                self._remove(field)
            self.values.append(self.raw)
            self.mode.set_label(tr("一つずつ編集"))
            self.add_button.set_visible(False)

    def read(self):
        if self.raw.get_parent():
            return parse_arguments(self.raw.get_text() or "[]")
        return arguments([field.get_text() for field in self.fields])


def choice(title, values, current=None):
    keys = list(values)
    if not keys:
        raise Problem(tr("選択肢がありません。"))
    control = Adw.ComboRow(title=title, use_markup=False,
                           model=Gtk.StringList.new(list(values.values())))
    control.set_selected(keys.index(current) if current in keys else 0)
    return control, lambda: keys[control.get_selected()]


def toggle(title, checked=False, subtitle=""):
    widget = Adw.SwitchRow(use_markup=False, active=checked, title_lines=2, subtitle_lines=3)
    widget.set_title(title)
    widget.set_subtitle(subtitle)
    return widget


def scroll(content):
    scroller = Gtk.ScrolledWindow(vexpand=True, hexpand=True, child=content)
    scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    return scroller


def placeholder(title, subtitle, image):
    page = Adw.StatusPage(title=GLib.markup_escape_text(title),
                          description=GLib.markup_escape_text(subtitle), vexpand=True)
    if image.endswith(".svg"):
        page.set_paintable(Gdk.Texture.new_from_bytes(GLib.Bytes.new(asset(image))))
    else:
        page.set_icon_name(image)
    return page


def adaptive_status(page, *, title, description=""):
    """Keep the action above the fold on short windows and when the user enlarges text."""
    area = Adw.BreakpointBin(child=page, width_request=200, height_request=160, vexpand=True)
    short = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-height: 460sp"))
    short.add_setter(page, "css-classes", GObject.Value(GObject.TYPE_STRV, ["compact"]))
    # PyGObject cannot infer the property's type from None.
    if page.get_paintable():
        short.add_setter(page, "paintable", GObject.Value(Gdk.Paintable))
    else:
        short.add_setter(page, "icon-name", GObject.Value(GObject.TYPE_STRING))
    short.add_setter(page, "title", title)
    short.add_setter(page, "description", description)
    area.add_breakpoint(short)
    return area


def alert(parent, title, message, *, confirm=None, action=None, destructive=True):
    dlg = Adw.MessageDialog.new(parent, title, message)
    if parent:
        dlg.set_application(parent.get_application())
        dlg.set_destroy_with_parent(True)
    dlg.set_heading_use_markup(False)
    dlg.set_body_use_markup(False)
    dlg.add_response("close", tr("キャンセル") if confirm else tr("閉じる"))
    dlg.set_close_response("close")
    dlg.set_default_response("close")
    if confirm:
        dlg.add_response("accept", confirm)
        if destructive:
            dlg.set_response_appearance("accept", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.connect("response", lambda _, value: action() if value == "accept" else None)
    dlg.present()
    return dlg


def error(parent, exc):
    alert(parent, tr("操作を完了できませんでした"), str(exc))


@contextmanager
def report_errors(report):
    """Always notify the user at a GTK callback boundary, retaining unexpected tracebacks."""
    try:
        yield
    except (Problem, OSError, ValueError, sqlite3.Error, GLib.Error) as exc:
        report(exc)
    except Exception as exc:
        logging.getLogger(__name__).exception(tr("WinHarbor の操作中に予期しないエラーが発生しました"))
        report(exc)


def choose_file(parent, action, *, programs=True, folder=False, packages=False, include_documents=False,
                multiple=False, archives=False, initial_folder=None, title=None, cancelled=None):
    dialog = Gtk.FileDialog(title=title or (tr("フォルダーを選択") if folder else tr("ファイルを開く")))
    if initial_folder and initial_folder.is_dir():
        dialog.set_initial_folder(Gio.File.new_for_path(str(initial_folder)))
    if programs and not folder:
        formats = Gtk.FileFilter()
        if include_documents:
            formats.set_name(tr("Windows アプリと文書"))
        elif archives:
            formats.set_name(tr("Windows アプリ（EXE、MSI、ZIP など）"))
        else:
            formats.set_name(tr("Windows アプリとインストーラー"))
        formats.add_suffix("exe")
        formats.add_suffix("msi")
        if archives:
            formats.add_suffix("zip")
        if packages:
            from .packages import SUFFIXES
            for suffix in SUFFIXES:
                formats.add_suffix(suffix[1:])
        if include_documents:
            from .documents import EXACT_TYPES
            for suffix in EXACT_TYPES:
                formats.add_suffix(suffix[1:])
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(formats)
        if include_documents:
            any_file = Gtk.FileFilter()
            any_file.set_name(tr("すべてのファイル"))
            any_file.add_pattern("*")
            filters.append(any_file)
        dialog.set_filters(filters)
        dialog.set_default_filter(formats)

    def selected(dialog, result):
        def failed(exc):
            if not isinstance(exc, GLib.Error) or not exc.matches(Gtk.DialogError.quark(), Gtk.DialogError.DISMISSED):
                error(parent, exc)
            if cancelled:
                cancelled()

        with report_errors(failed):
            if multiple:
                paths = [file.get_path() for file in dialog.open_multiple_finish(result)]
                if not paths or not all(paths):
                    raise Problem(tr("このパソコンにあるファイルを選択してください。"))
                action(paths)
            else:
                finish = dialog.select_folder_finish if folder else dialog.open_finish
                path = finish(result).get_path()
                if not path:
                    raise Problem(tr("ローカルファイルを選択してください。"))
                action(path)

    if multiple:
        dialog.open_multiple(parent, None, selected)
    elif folder:
        dialog.select_folder(parent, None, selected)
    else:
        dialog.open(parent, None, selected)


def file_entry(parent, title, value="", *, programs=True, folder=False):
    field = entry(title, value)
    field.add_suffix(button(tr("参照"), lambda: choose_file(parent, field.set_text,
                                                    programs=programs, folder=folder),
                            "folder-open-symbolic", compact=True, style="flat"))
    return field


class Form(Adw.Window):
    """A scrollable modal with inline recoverable errors and a fixed submit action."""

    def __init__(self, app, parent, title, *, width=510, height=480):
        super().__init__(application=app, title=title, default_width=width, default_height=height,
                         modal=bool(parent), transient_for=parent, destroy_with_parent=True)
        self.content_box = box(gap=14, margin=20)
        self.header = Adw.HeaderBar(show_start_title_buttons=False, show_end_title_buttons=False)
        self.dismiss = button(tr("閉じる"), self.close)
        self.header.pack_start(self.dismiss)
        self.set_focus(self.dismiss)
        self.header.set_title_widget(Adw.WindowTitle(title=title))
        self.message = text("", "error", visible=False, selectable=True, margin_start=18,
                            margin_end=18, margin_top=6, margin_bottom=12, hexpand=True)
        self.spinner = Gtk.Spinner()
        self.progress = text("")
        self.busy_box = box(self.spinner, self.progress, horizontal=True, margin=12)
        self.busy_box.set_visible(False)
        self.submit_button = None
        view = Adw.ToolbarView()
        view.add_top_bar(self.header)
        view.set_content(scroll(self.content_box))
        # GtkBox measures wrapped messages for the allocated width. A toolbar's
        # fixed height can clip multi-line Japanese errors on narrow windows.
        self.set_content(box(view, self.message, self.busy_box, gap=0))
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)

    def _key(self, _, key, code, state):
        if key == Gdk.KEY_Escape:
            self.close()
            return True
        return False

    def append(self, *widgets):
        for widget in widgets:
            self.content_box.append(widget)

    def submit(self, title, callback):
        self.dismiss.set_label(tr("キャンセル"))
        self.submit_button = button(title, lambda: self.invoke(callback), style="suggested-action")
        self.header.pack_end(self.submit_button)
        return self.submit_button

    def invoke(self, callback):
        self.message.set_visible(False)
        with report_errors(self.failure):
            callback()

    def busy(self, message):
        if message and not self.busy_box.get_visible():
            self.dismiss.grab_focus()
        self.progress.set_label(message)
        self.busy_box.set_visible(bool(message))
        self.spinner.set_spinning(bool(message))
        self.content_box.set_sensitive(not message)
        if self.submit_button:
            self.submit_button.set_sensitive(not message)

    def failure(self, exc):
        self.busy("")
        self.message.set_label(str(exc))
        self.message.set_visible(True)
