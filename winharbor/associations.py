"""Read desktop preferences to offer a chooser without displacing a default."""

import os
import re
import stat
from pathlib import Path

from . import documents
from .common import Problem, xdg

EMPTY_FILE = "application/x-zerosize"


def _preference_paths(glib):
    # GLib caches these paths on first use. Never treat another profile's
    # defaults as permission to advertise new types in the current profile.
    if (Path(glib.get_user_config_dir()) != xdg("XDG_CONFIG_HOME", ".config")
            or Path(glib.get_user_data_dir()) != xdg("XDG_DATA_HOME", ".local/share")):
        return
    # A desktop-specific list may override the general one. GIO below
    # determines precedence and checks whether the chosen app is installed.
    names = [name.lower() + "-mimeapps.list"
             for name in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":")
             if re.fullmatch(r"[a-zA-Z0-9_-]+", name)]
    names.append("mimeapps.list")
    locations = [Path(glib.get_user_config_dir()), *map(Path, glib.get_system_config_dirs())]
    locations.extend(Path(folder) / "applications"
                     for folder in (glib.get_user_data_dir(), *glib.get_system_data_dirs()))
    for base in locations:
        for name in names:
            yield base / name


def _declared_defaults(paths, allowed):
    result = {}
    for path in paths:
        try:
            # Settings in a removable or unreadable data directory are
            # optional. Never follow a pipe and block application startup.
            if not stat.S_ISREG(path.stat().st_mode):
                continue
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size > 4 * 1024 * 1024:
                    continue
                lines = stream.read(4 * 1024 * 1024).decode("utf-8").splitlines()
        except (OSError, UnicodeError):
            continue
        active = False
        for line in lines:
            line = line.strip()
            if line.startswith("["):
                active = line == "[Default Applications]"
            elif active:
                mime, _, value = line.partition("=")
                if mime.strip() in allowed:
                    result.setdefault(mime.strip(), set()).update(id_.strip() for id_ in value.split(";") if id_.strip())
    return result


def chooser_types():
    """No catch-all and no new fallback default for previously unassigned types.

    The entry can still be found in All Applications for other file types.
    No paths, names or arbitrary strings from the config go into Exec or MimeType.
    """
    allowed = {mime for mimes in documents.EXACT_TYPES.values() for mime in mimes}
    return _with_defaults(allowed | {EMPTY_FILE})


def shortcut_types(group):
    # GIO cannot distinguish an empty .txt from any other empty file.
    # Advertise the editor, but keep the extension check in Selection.authorized.
    types = documents.mime_types(group)
    if documents.covers(documents.groups(group), ".txt") and _with_defaults({EMPTY_FILE}, optional=True):
        types += EMPTY_FILE + ";"
    return types


def _with_defaults(allowed, *, optional=False):
    try:
        from gi.repository import Gio, GLib
    except ImportError as exc:
        if optional:
            return ()
        raise Problem("Windows アプリを選ぶには PyGObject（python3-gi）が必要です。") from exc
    declared = _declared_defaults(_preference_paths(GLib), allowed)
    selected = []
    for mime, handlers in sorted(declared.items()):
        current = Gio.AppInfo.get_default_for_type(mime, False)
        if current and current.get_id() in handlers:
            selected.append(mime)
    return tuple(selected)
