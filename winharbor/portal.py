"""Keep the OpenURI portal's *existing* browser choices in sync with a login session.

OpenURI can prefer desktop-used-apps over the MIME default for custom schemes.
Change only the selected receiver, never the choice count, threshold, always-ask
flag or other applications' permissions. This module never receives a login URI.
"""

import os
import re
from pathlib import Path

from .common import Problem
from .protocols import check_scheme

SERVICE = "org.freedesktop.impl.portal.PermissionStore"
OBJECT = "/org/freedesktop/impl/portal/PermissionStore"
TABLE = "desktop-used-apps"
ERROR = "ブラウザーの戻り先を確認できません。デスクトップにログインして、もう一度お試しください。"
CHANGED = "ブラウザーの戻り先が変わりました。アプリを閉じて、もう一度開いてください。"


def _call(method, signature, args, reply):
    try:
        from gi.repository import Gio, GLib
    except ImportError as exc:
        raise Problem("ブラウザーとの連携には PyGObject（python3-gi）が必要です。") from exc
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        return bus.call_sync(SERVICE, OBJECT, SERVICE, method, GLib.Variant(signature, args),
                             GLib.VariantType.new(reply), Gio.DBusCallFlags.NONE, 3000).unpack()
    except GLib.Error as exc:
        if method == "Lookup":
            name = Gio.DBusError.get_remote_error(exc)
            if name == "org.freedesktop.portal.Error.NotFound":
                return {}, {}
            if name in ("org.freedesktop.DBus.Error.ServiceUnknown", "org.freedesktop.DBus.Error.NameHasNoOwner"):
                return None
        raise Problem(ERROR) from exc


def _lookup(scheme):
    key = "x-scheme-handler/" + check_scheme(scheme)
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS") and not (runtime and (Path(runtime) / "bus").is_socket()):
        return None
    return _call("Lookup", "(ss)", (TABLE, key), "(a{sas}v)")


def _set(scheme, source, value):
    key = "x-scheme-handler/" + check_scheme(scheme)
    _call("SetPermission", "(sbssas)", (TABLE, False, key, source, value), "()")


def _automatic(numbers):
    # The legacy two-field form uses a default threshold of three. G_MAXINT
    # means "always ask" even if the counter has somehow reached that value.
    if not isinstance(numbers, list) or len(numbers) not in (1, 2):
        return False
    if any(not isinstance(n, str) or not re.fullmatch(r"[0-9]{1,10}", n) for n in numbers):
        return False
    threshold = int(numbers[1]) if len(numbers) == 2 else 3
    return 0 < threshold < 2**31 - 1 and threshold <= int(numbers[0]) < 2**31


def valid(snapshot):
    return isinstance(snapshot, dict) and all(
        isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9._+-]{0,255}", key) and _automatic(numbers)
        for key, numbers in snapshot.items())


def _browsers():
    from gi.repository import Gio
    # Portals without application identification use the empty key for local
    # desktop callers. Never create such an entry if there isn't one already.
    return {""} | {app.get_id().removesuffix(".desktop")
                   for app in Gio.AppInfo.get_all_for_type("x-scheme-handler/https")
                   if app.get_id() and app.supports_uris()}


def snapshot(scheme, previous):
    """Only a remembered choice for the original desktop app is eligible."""
    if not previous:
        return {}
    result = _lookup(scheme)
    if not result:
        return {}
    choices, options = result
    if not choices or isinstance(options, dict) and options.get("always-ask"):
        return {}
    browsers = _browsers()
    return {source: values[1:] for source, values in choices.items()
            if source in browsers and values and values[0] + ".desktop" == previous
            and valid({source: values[1:]})}


def matches(scheme, session, handler):
    """Read-only check for the settings view and CLI."""
    saved = session.get("portal", {})
    result = _lookup(scheme)
    if not result:
        return not saved
    choices, options = result
    if any(choices.get(source) != [handler, *numbers] for source, numbers in saved.items()):
        return False
    if not choices or isinstance(options, dict) and options.get("always-ask"):
        return True
    # An unrelated choice is not ours to change. Do not promise automatic
    # delivery when another receiver can still be selected without a prompt.
    browsers = _browsers()
    return not any(source in browsers and values and values[0] != handler and _automatic(values[1:])
                   for source, values in choices.items())


class Changes:
    """Coordinate the portal writes with the desktop installer's file rollback."""

    def __init__(self):
        self.undo = []

    def switch(self, scheme, session, handler, *, activating):
        saved = session.get("portal", {})
        previous = session["previous"].removesuffix(".desktop")
        for source, numbers in saved.items():
            before, after = [previous, *numbers], [handler, *numbers]
            if not activating:
                before, after = after, before
            result = _lookup(scheme)
            if not result:
                raise Problem(ERROR)
            choices, options = result
            if choices.get(source) != before or (activating and isinstance(options, dict) and options.get("always-ask")):
                if activating:
                    raise Problem(CHANGED)
                continue  # Already restored, removed or edited by the user.
            # A bus timeout can follow a successful write. Record the inverse first.
            self.undo.append((scheme, source, before, after))
            _set(scheme, source, after)
            result = _lookup(scheme)
            if not result or result[0].get(source) != after:
                raise Problem(CHANGED)

    def rollback(self):
        failed = False
        for scheme, source, before, after in reversed(self.undo):
            try:
                current = _lookup(scheme)
                if not current:
                    failed = True
                elif current[0].get(source) == after:
                    _set(scheme, source, before)
            except Problem:
                failed = True
        if failed:
            raise Problem(ERROR)
