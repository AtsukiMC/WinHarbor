"""Nautilus 4 extension. Never write metadata or open the user's documents."""

import re
from pathlib import Path
from string import ascii_lowercase, ascii_uppercase

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Nautilus", "4.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Nautilus

_APP = re.compile(r"io\.github\.winharbor\.WinHarbor\.App([0-9a-f]{32})\.desktop")
_LOWER = str.maketrans(ascii_uppercase, ascii_lowercase)
_ICONS = Path(GLib.get_user_data_dir()) / "winharbor"


def _badge(mime):
    app = Gio.AppInfo.get_default_for_type(mime, False)
    match = _APP.fullmatch(app.get_id() or "") if app else None
    if not match or mime not in (app.get_supported_types() or ()):
        return None
    icon = "app-" + match[1]
    path = _ICONS / (icon + ".png")
    suffixes = app.get_string("X-WinHarbor-Extensions")
    if not suffixes or app.get_string("Icon") != str(path) or not path.is_file():
        return None
    return icon, tuple(suffixes.rstrip(";").split(";"))


class WinHarborBadges(GObject.GObject, Nautilus.InfoProvider):
    def __init__(self):
        super().__init__()
        self.defaults = {}
        self.visible = {}
        self.monitor = Gio.AppInfoMonitor.get()
        self.monitor.connect("changed", self._changed)
        theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        if str(_ICONS) not in theme.get_search_path():
            theme.add_search_path(str(_ICONS))

    def _changed(self, monitor):
        changed = set()
        for mime, previous in self.defaults.items():
            current = _badge(mime)
            if current != previous:
                self.defaults[mime] = current
                changed.add(mime)
        if not changed:
            return
        for ref in list(self.visible.values()):
            file = ref()
            if file is not None and file.get_mime_type() in changed:
                file.invalidate_extension_info()

    def update_file_info(self, file):
        if file.get_uri_scheme() != "file" or file.is_directory():
            return
        mime = file.get_mime_type()
        if not mime:
            return
        # Keep the native file lifetime, even when PyGObject drops its wrapper.
        key = hash(file)
        if key not in self.visible:
            self.visible[key] = file.weak_ref(self.visible.pop, key)
        if mime not in self.defaults:
            self.defaults[mime] = _badge(mime)
        badge = self.defaults[mime]
        if badge:
            name = file.get_name().translate(_LOWER)
            if Path(name).suffix and name.endswith(badge[1]):
                file.add_emblem(badge[0])
