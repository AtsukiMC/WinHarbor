"""User-only installation. Browser handoff is separate from file associations."""

import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import tempfile
import zipfile
from importlib.resources import files
from pathlib import Path

from . import DESKTOP_ID, ICON_NAME, VERSION, associations, documents, portal
from .common import (
    Problem,
    checked_id,
    file_identity,
    label,
    locked,
    private_dir,
    unprivileged,
    xdg,
)
from .i18n import tr
from .icons import menu_icon
from .mimeapps import Preference
from .protocols import check_scheme

MAX_MANAGED_BYTES = 16 * 1024 * 1024
CLAUDE_TYPE = "x-scheme-handler/claude"
CLAUDE_DESKTOP = DESKTOP_ID + ".Claude.desktop"
CHOOSER_DESKTOP = DESKTOP_ID + ".Choose.desktop"


def asset(name):
    return files("winharbor").joinpath("assets", name).read_bytes()


def _exec_argument(executable):
    # First quote the Exec argument, then escape backslashes for the key file.
    path = str(executable)
    if any(ch in path for ch in "\n\r\t"):
        raise Problem(tr("インストール先のパスに改行やタブは使えません。"))
    quoted = "".join("\\" + ch if ch in '"\x60$\\' else ch for ch in path)
    return '"' + quoted.replace("\\", "\\\\").replace("%", "%%") + '"'


def render(executable, *, advertise=False, quick=False, archives=False, text_files=False):
    entry = asset("winharbor.desktop.in").decode().replace("@ICON@", ICON_NAME)
    entry = entry.replace("@EXECUTABLE@", _exec_argument(executable))
    if not advertise:
        # GIO may choose the first advertised handler when no default was specified.
        entry = "".join(line for line in entry.splitlines(True) if not line.startswith("MimeType="))
    elif quick:
        entry = entry.replace(" desktop %f\n", " desktop --quick %f\n")
    if advertise and archives:
        entry = entry.replace("MimeType=", "MimeType=application/zip;")
    if advertise and text_files:
        entry = entry.replace("MimeType=", "MimeType=" + documents.mime_types("text"))
    return entry.encode()


def chooser_entry(executable, types):
    # This separate entry accepts documents only. It must never reuse the
    # EXE/MSI fast path, even if the user selects it for a program or ZIP.
    program = _exec_argument(executable)
    mime = "MimeType=" + ";".join(types) + ";\n" if types else ""
    return ("[Desktop Entry]\nType=Application\nName=Open with a Windows app (WinHarbor)\n"
            "Name[ja]=Windows アプリで開く (WinHarbor)\n"
            "Comment=Choose an installed Windows app or browse for an EXE\n"
            "Comment[ja]=ファイルを開く Windows アプリを一覧や PC から選びます\n"
            f"Icon={ICON_NAME}\nExec=/usr/bin/python3 -I {program} open-with %F\n{mime}"
            "Terminal=false\nStartupNotify=false\nCategories=Utility;\n"
            "Keywords=Windows;WinHarbor;EXE;\n").encode()


def _chooser_changes(paths, old, hashes, enabled, *, target=None):
    """Own only the chooser we installed; upgrades of old receipts are additive."""
    if not enabled and not old:
        return []
    path = paths["entry"].with_name(CHOOSER_DESKTOP)
    if not enabled:
        hashes.pop("chooser", None)
        return [(path, old, None)]
    content = chooser_entry(target or paths["program"], associations.chooser_types())
    hashes["chooser"] = _hash(content)
    return [(path, old, (content, 0o644))]


def _validate_entries(changes):
    validator = shutil.which("desktop-file-validate")
    if not validator:
        return
    for path, _, replacement in changes:
        if not replacement or path.suffix != ".desktop":
            continue
        with tempfile.NamedTemporaryFile(suffix=".desktop") as f:
            f.write(replacement[0])
            f.flush()
            try:
                result = subprocess.run([validator, f.name], check=False, capture_output=True, text=True, timeout=10)
            except subprocess.TimeoutExpired as exc:
                raise Problem(tr("アプリメニューの検査が時間内に終わりませんでした。")) from exc
            if result.returncode:
                raise Problem(result.stdout + result.stderr)


SYSTEM_PROGRAM = Path("/usr/bin/winharbor")


def executable():
    return Path(__file__).absolute().parents[1]


def _program(receipt):
    # Only the launch target can be system-wide. Writes always use destinations().
    return SYSTEM_PROGRAM if receipt.get("system") else destinations()["program"]


def _available(receipt):
    if receipt.get("system"):
        return SYSTEM_PROGRAM.is_file()
    return (receipt.get("version") == VERSION
            and _owned(_program(receipt), receipt.get("hashes", {}).get("program")))


def system_integration(store):
    return bool(_receipt(store.paths.data / "installation.json").get("system"))


def destinations():
    data = xdg("XDG_DATA_HOME", ".local/share")
    return {
        "program": Path.home() / ".local/bin/winharbor",
        "entry": data / "applications" / (DESKTOP_ID + ".desktop"),
        # Keep the app-ID icon for old shortcuts. Give the dock a new cache key.
        "icon": data / "icons/hicolor/scalable/apps" / (DESKTOP_ID + ".svg"),
        "badges": data / "nautilus-python/extensions/winharbor_badges.py",
        "launcher_icon": data / "icons/hicolor/scalable/apps" / (ICON_NAME + ".svg"),
    }


def _replace(path, value, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(value)
            f.flush()
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _valid_handler(name):
    return (isinstance(name, str) and name.endswith(".desktop") and not name.startswith(DESKTOP_ID + ".")
            and name.isprintable() and not any(ch in name for ch in "/;\\"))


def _check_session(settings):
    if (not isinstance(settings, dict) or not isinstance(settings.get("hash"), str)
            or (settings.get("previous") != "" and not _valid_handler(settings.get("previous")))
            or not portal.valid(settings.get("portal", {})) or (settings.get("portal") and not settings["previous"])
            or not isinstance(settings.get("forwarded", False), bool)
            or not isinstance(settings.get("created"), dict)
            or not all(isinstance(settings["created"].get(k), bool) for k in ("file", "section", "key", "eof"))):
        raise Problem(tr("ブラウザーとの連携設定の記録を確認できません。"))


def managed_snapshot(path):
    """Read an optional user installation file without following a link or blocking on a pipe."""
    try:
        before = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(before.st_mode):
        raise Problem(tr("通常のファイルではないため、変更せずに中止しました。\n{0}", path))
    if before.st_size > MAX_MANAGED_BYTES:
        raise Problem(tr("ファイルが大きすぎるため、変更せずに中止しました。\n{0}", path))
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        identity = file_identity(before)
        if identity != file_identity(os.fstat(stream.fileno())):
            raise Problem(tr("確認中にファイルが変更されました。もう一度お試しください。"))
        data = stream.read(before.st_size + 1)
        if len(data) != before.st_size or file_identity(path.lstat()) != identity:
            raise Problem(tr("読み込み中にファイルが変更されました。もう一度お試しください。"))
    return data, before.st_mode & 0o777


def _receipt(record):
    snapshot = managed_snapshot(record)
    try:
        data = json.loads(snapshot[0].decode("utf-8")) if snapshot is not None else {}
    except (ValueError, RecursionError) as exc:
        raise Problem(tr("インストール記録を読み取れません。ファイルを確認してください。\n{0}", record)) from exc
    if not isinstance(data, dict) or not all(isinstance(data.get(k, {}), dict)
                                             for k in ("shortcuts", "hashes", "browser", "documents", "shortcut_icons",
                                                       "file_set_shortcuts")):
        raise Problem(tr("インストール記録を確認できません。"))
    if not isinstance(data.get("system", False), bool) or (
            data.get("system") and "program" in data.get("hashes", {})):
        raise Problem(tr("インストール記録を確認できません。"))
    # The OS owns the binary and upgrades it independently of this receipt.
    if data.get("system") and executable() == SYSTEM_PROGRAM:
        data["version"] = VERSION
    for group in ("shortcuts", "hashes", "file_set_shortcuts"):
        for key, digest in data.get(group, {}).items():
            if group in ("shortcuts", "file_set_shortcuts"):
                checked_id(key)
            if not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest):
                raise Problem(tr("インストール記録のファイル情報が壊れています。"))
    for key, digest in data.get("shortcut_icons", {}).items():
        if (checked_id(key) not in data.get("shortcuts", {}) or not isinstance(digest, str)
                or not re.fullmatch("[a-f0-9]{64}", digest)):
            raise Problem(tr("アプリのアイコンの記録を確認できません。"))
    if not all(isinstance(data.get(k, False), bool) for k in ("advertise", "quick", "archives", "text_files")):
        raise Problem(tr("ファイルマネージャーの設定を確認できません。"))
    batches = data.get("multiple_documents", [])
    if (not isinstance(batches, list)
            or any(checked_id(key) not in data.get("documents", {}) for key in batches)
            or len(set(batches)) != len(batches)):
        raise Problem(tr("複数ファイルを開くアプリの設定を確認できません。"))
    for key, group in data.get("documents", {}).items():
        if (checked_id(key) not in data.get("shortcuts", {}) or not isinstance(group, str)
                or not documents.groups(group)):
            raise Problem(tr("文書を開くアプリの設定を確認できません。"))
    if "claude_links" in data:
        _check_session(data["claude_links"])
    for scheme, rule in data.get("browser", {}).items():
        check_scheme(scheme)
        if (not isinstance(rule, dict) or not isinstance(rule.get("separator"), bool)
                or not isinstance(rule.get("sha256"), str) or not re.fullmatch("[a-f0-9]{64}", rule["sha256"])
                or (scheme == "claude" and "claude_links" in data)):
            raise Problem(tr("アプリのリンク設定の記録を確認できません。"))
        checked_id(rule.get("app"))
        checked_id(rule.get("environment"))
        if "session" in rule:
            _check_session(rule["session"])
    return data


def _owned(path, expected_hash):
    original = managed_snapshot(path)
    if original is not None and (not expected_hash or _hash(original[0]) != expected_hash):
        raise Problem(tr("既存または変更済みのファイルを保護するため中止しました: {0}", path))
    return original


def _publish(record, metadata, changes, *, verify=None, reserve=False):
    """Validate first, then commit the files and receipt, reversing in order on failure."""
    content = json.dumps(metadata, indent=2).encode() if metadata is not None else None
    if content is not None and len(content) > MAX_MANAGED_BYTES:
        raise Problem(tr("インストール記録が大きすぎるため、変更を中止しました。"))
    receipt_before = managed_snapshot(record)
    if reserve:
        if receipt_before is None:
            raise Problem(tr("インストール記録が見つかりません。"))
        # Persist the recovery information *before* a temporary handler can
        # become the default. Interruption during cache refresh then leaves
        # enough information for the next invocation to undo just our edit.
        changes = [(record, _hash(receipt_before[0]), (content, 0o600)), *changes]
    originals = {path: _owned(path, expected) for path, expected, _ in changes}
    old = dict(_sessions(_receipt(record)))
    new = dict(_sessions(metadata or {}))
    routes = portal.Changes()
    changed = []
    try:
        # A portal choice must never point to an entry we have already removed.
        for scheme in old.keys() - new.keys():
            routes.switch(scheme, old[scheme], _link_path(scheme).stem, activating=False)
        for path, expected, replacement in changes:
            # Another application can edit these files without taking our lock.
            if managed_snapshot(path) != originals[path]:
                raise Problem(tr("別の操作でファイルが変更されました。もう一度お試しください。\n{0}", path))
            if path.name == "mimeapps.list" and (expected is not None) != (originals[path] is not None):
                raise Problem(tr("既定のアプリが変更されました。もう一度お試しください。"))
            if replacement:
                _replace(path, *replacement)
            else:
                path.unlink(missing_ok=True)
            changed.append((path, replacement))
        if verify:
            verify()
        for scheme in new.keys() - old.keys():
            routes.switch(scheme, new[scheme], _link_path(scheme).stem, activating=True)
        if reserve:
            return
        if managed_snapshot(record) != receipt_before:
            raise Problem(tr("インストール記録が変更されました。もう一度お試しください。"))
        if content is None:
            record.unlink()
        else:
            _replace(record, content, 0o600)
    except (OSError, Problem) as exc:
        conflict = None
        try:
            routes.rollback()
        except Problem as restore_error:
            conflict = restore_error
        for path, replacement in reversed(changed):
            if conflict and reserve and path == record:
                # Keep the saved choices available for recovery after a bus outage.
                continue
            try:
                # A desktop settings dialog can update mimeapps.list while
                # the cache is rebuilt. Do not clobber that newer version.
                expected = _hash(replacement[0]) if replacement else None
                if bool(_owned(path, expected)) != bool(replacement):
                    raise Problem(tr("インストール中に別の操作でファイルが変更されました。"))
                if originals[path]:
                    _replace(path, *originals[path])
                else:
                    path.unlink(missing_ok=True)
            except (OSError, Problem) as restore_error:
                conflict = restore_error
        if conflict:
            raise Problem(tr("変更をすべて元に戻せませんでした。{0}", conflict)) from exc
        raise


def _shortcut_path(key):
    return destinations()["entry"].with_name(f"{DESKTOP_ID}.App{checked_id(key)}.desktop")


def _icon_path(base, key):
    return base / f"app-{checked_id(key)}.png"


def _window_hint(app):
    """Wine's X11 driver uses the lowercase EXE name for WM_CLASS, across prefixes."""
    from .diagnostics import is_installer
    name = Path(app["path"]).name
    # StartupWMClass is an ASCII desktop-entry string. Omit the hint for
    # unsupported names and setup programs. Never use it for process control.
    if (name.isascii() and re.fullmatch(r"[a-z0-9_][a-z0-9_ .()+-]{0,250}\.exe", name.lower())
            and not is_installer(app)):
        return f"StartupWMClass={name.lower()}\n"
    return ""


class ShortcutExists(Problem):
    """Raised when exporting a file-set shortcut collides with an existing path."""

    def __init__(self, message, path, *, existing_name=None, can_refresh=False):
        super().__init__(message)
        self.path = path
        self.existing_name = existing_name
        self.can_refresh = can_refresh


def _parse_set_shortcut(text, program, key):
    """Return the desktop entry Name if text matches the WinHarbor set shortcut format."""
    pattern = (
        r"\[Desktop Entry\]\nType=Application\nName=([^\r\n]*)\n"
        + re.escape(f"Icon={ICON_NAME}\nExec=/usr/bin/python3 -I {program} file-set {key}\nTerminal=false\n")
    )
    match = re.fullmatch(pattern, text)
    return match.group(1) if match else None


def _owned_set_shortcut(path, expected_hash, program, key):
    """Return (snapshot, display_name) only when path matches the recorded hash."""
    if not expected_hash:
        return None
    try:
        snapshot = managed_snapshot(path)
    except (OSError, Problem):
        return None
    if snapshot is None or _hash(snapshot[0]) != expected_hash:
        return None
    try:
        text = snapshot[0].decode("utf-8")
    except UnicodeDecodeError:
        return None
    name = _parse_set_shortcut(text, program, key)
    if name is None:
        return None
    return snapshot, name


def _replace_if_hash(path, expected_hash, value, mode):
    """Replace path atomically only if its snapshot still matches expected_hash."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(value)
            f.flush()
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
            try:
                current = managed_snapshot(path)
            except (OSError, Problem):
                return False
            if current is None or _hash(current[0]) != expected_hash:
                return False
            os.replace(tmp, path)
            return True
        finally:
            tmp.unlink(missing_ok=True)


def export_set(store, group, directory, *, replace=False):
    """An explicitly exported shortcut holds a set ID, never paths or executable arguments."""
    record = store.paths.data / "installation.json"
    with locked(store.paths.data / "installation.lock", wait=True):
        data = _receipt(record)
        if not _available(data):
            raise Problem(tr("先に WinHarbor をアプリメニューに追加してください。"))
        program = _exec_argument(_program(data))
        name = label(group.name).replace("\\", "\\\\")
        key = checked_id(group.id)
        content = (f"[Desktop Entry]\nType=Application\nName={name}\nIcon={ICON_NAME}\n"
                   f"Exec=/usr/bin/python3 -I {program} file-set {key}\nTerminal=false\n")
        payload = content.encode("utf-8")
        digest = _hash(payload)
        path = Path(directory) / f"WinHarbor-{key}.desktop"
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o700)
            with os.fdopen(fd, "wb") as f:
                f.write(payload)
                f.flush()
                os.fchmod(f.fileno(), 0o700)
                os.fsync(f.fileno())
        except FileExistsError as exc:
            expected_hash = data.get("file_set_shortcuts", {}).get(key)
            owned = _owned_set_shortcut(path, expected_hash, program, key)
            if owned is not None:
                _, existing_name = owned
                if replace:
                    if _replace_if_hash(path, expected_hash, payload, 0o700):
                        data.setdefault("file_set_shortcuts", {})[key] = digest
                        _replace(record, json.dumps(data, indent=2).encode(), 0o600)
                        return path
                    raise ShortcutExists(
                        tr("既存のファイル「{0}」は変更されているか別のファイルのため上書きできません。名前を変えるか削除してからもう一度追加してください。", path.name),
                        path,
                        can_refresh=False,
                    ) from exc
                raise ShortcutExists(
                    tr("同じセットのショートカット「{0}」(表示名: {1}) が既にあります。更新して新しい名前にするか、既存のファイルを削除してからもう一度追加してください。", path.name, existing_name),
                    path,
                    existing_name=existing_name,
                    can_refresh=True,
                ) from exc
            raise ShortcutExists(
                tr("既存のファイル「{0}」は変更されているか別のファイルのため上書きできません。名前を変えるか削除してからもう一度追加してください。", path.name),
                path,
                can_refresh=False,
            ) from exc
        data.setdefault("file_set_shortcuts", {})[key] = digest
        _replace(record, json.dumps(data, indent=2).encode(), 0o600)
        return path


def _shortcut(app, *, target=None, hidden, group=None, icon=None, multiple=False):
    # An app name, file path or saved argument is never part of the Exec command.
    name = label(app["name"]).replace("\\", "\\\\")
    program = _exec_argument(target or destinations()["program"])
    icon_name = str(icon).replace("\\", "\\\\") if icon else ICON_NAME
    if any(ch in icon_name for ch in "\n\r\t"):
        raise Problem(tr("アイコンの保存先に改行やタブは使えません。"))
    field = "%F" if multiple else "%f"
    argument = f" --document {field}" if group and not hidden else ""
    mime = f"MimeType={associations.shortcut_types(group)}\n" if argument else ""
    if argument and icon:
        granted = documents.groups(group)
        suffixes = (ext for ext in documents.EXACT_TYPES if documents.covers(granted, ext))
        mime += "X-WinHarbor-Extensions=" + ";".join(suffixes) + ";\n"
    return (f"[Desktop Entry]\nType=Application\nName={name}\nIcon={icon_name}\n"
            f"Exec=/usr/bin/python3 -I {program} desktop --app {checked_id(app['id'])}{argument}\n{mime}"
            f"NoDisplay={'true' if hidden else 'false'}\nTerminal=false\nStartupNotify=false\n"
            f"{_window_hint(app) if not hidden else ''}Categories=Utility;\n").encode()


def document_settings(store, key, *, verify=False):
    record = store.paths.data / "installation.json"
    data = _installed(record) if verify else _receipt(record)
    group = data.get("documents", {}).get(key)
    if verify and group and not _owned(_shortcut_path(key), data["shortcuts"][key]):
        raise Problem(tr("文書を開くアプリのメニューが見つかりません。"))
    return group or "none", key in data.get("multiple_documents", ())


def document_group(store, key, *, verify=False):
    return document_settings(store, key, verify=verify)[0]


def document_apps(store, group):
    """A display preference for the chooser. Never authorizes a document launch."""
    data = _receipt(store.paths.data / "installation.json")
    wanted = documents.groups(group)
    result = set()
    for key, value in data.get("documents", {}).items():
        granted = documents.groups(value)
        if wanted and all(documents.covers(granted, item) for item in wanted):
            result.add(key)
    return result


def document_shortcuts(store):
    """One snapshot for the entire application list. None means shortcuts are unavailable."""
    data = _receipt(store.paths.data / "installation.json")
    if data.get("version") == VERSION and _program(data).is_file():
        return data.get("documents", {})


def _menu_entries(store):
    receipt = _receipt(store.paths.data / "installation.json")
    if receipt.get("version") == VERSION and _program(receipt).is_file():
        return receipt.get("shortcuts", {})


def installed(store):
    return _menu_entries(store) is not None


def in_menu(store, key):
    """None indicates a portable build without a matching user installation."""
    entries = _menu_entries(store)
    return None if entries is None else key in entries


def advertisement(store):
    data = _receipt(store.paths.data / "installation.json")
    if data.get("version") == VERSION:
        return bool(data.get("advertise"))
    return None


def receipt_revision(store):
    """Link handoffs update only the private receipt, never the job database."""
    try:
        info = (store.paths.data / "installation.json").lstat()
    except FileNotFoundError:
        return None
    return info.st_ino, info.st_mtime_ns


def quick_open(store):
    data = _receipt(store.paths.data / "installation.json")
    return data.get("version") == VERSION and data.get("advertise") is True and data.get("quick") is True


def archive_open(store):
    data = _receipt(store.paths.data / "installation.json")
    return data.get("version") == VERSION and data.get("advertise") is True and data.get("archives") is True


def text_open(store):
    data = _receipt(store.paths.data / "installation.json")
    return data.get("version") == VERSION and data.get("advertise") is True and data.get("text_files") is True


def chooser_enabled(store):
    data = _receipt(store.paths.data / "installation.json")
    return data.get("version") == VERSION and "chooser" in data.get("hashes", {})


def set_advertisement(store, enabled, *, quick=False, archives=None, text_files=None, choose_files=None):
    """Change only the owned launcher and its receipt, never mimeapps.list."""
    unprivileged()
    paths = destinations()
    record = store.paths.data / "installation.json"
    with locked(store.paths.data / "installation.lock"):
        data = _receipt(record)
        hashes = data.get("hashes", {})
        if not _available(data):
            raise Problem(tr("現在のインストールを確認できません。WinHarbor を更新してください。"))
        if archives is None:
            archives = data.get("archives", False)
        if text_files is None:
            text_files = data.get("text_files", False)
        data["archives"] = enabled and archives
        data["text_files"] = enabled and text_files
        content = render(_program(data), advertise=enabled, quick=quick, archives=archives, text_files=text_files)
        previous = hashes.get("entry")
        hashes["entry"] = _hash(content)
        data["advertise"] = enabled
        data["quick"] = enabled and quick
        if choose_files is None:
            choose_files = enabled and "chooser" in hashes
        changes = [(paths["entry"], previous, (content, 0o644))]
        changes.extend(_chooser_changes(paths, hashes.get("chooser"), hashes, choose_files, target=_program(data)))
        _validate_entries(changes)
        _publish(record, data, changes)
        return _update_cache(paths["entry"].parent)


def update_menu(store, apps, *, enabled=None, hidden=False, forget_links=False, group=None, multiple=None):
    """Sync opted-in shortcuts and forget grants when their original app goes away."""
    unprivileged()
    record = store.paths.data / "installation.json"
    if enabled is not True and not record.exists():
        return
    with locked(store.paths.data / "installation.lock", wait=True):
        data = _receipt(record)
        shortcuts = data.setdefault("shortcuts", {})
        groups = data.setdefault("documents", {})
        icons = data.setdefault("shortcut_icons", {})
        batches = set(data.get("multiple_documents", ()))
        if group is not None or multiple is not None:
            if enabled is not True:
                raise Problem(tr("文書を開くにはアプリをメニューに登録してください。"))
            if group is not None:
                group = ",".join(documents.groups(group)) or "none"
        rebuild_cache = False
        removed = set()
        changes = []
        if enabled is True and not _available(data):
            raise Problem(tr("メニューに追加する前に、この版の WinHarbor をインストールしてください。"))
        for app in apps:
            key = checked_id(app["id"])
            if forget_links:
                removed.add(key)
            if enabled is not True and key not in shortcuts:
                continue
            before = shortcuts.get(key)
            path = _shortcut_path(key)
            rebuild_cache |= key in groups
            # Archive hides the menu temporarily without changing the app or its files.
            if enabled is False or (forget_links and not hidden) or group == "none":
                groups.pop(key, None)
                batches.discard(key)
            elif group:
                from .diagnostics import is_installer
                if is_installer(app):
                    raise Problem(tr("インストーラーで文書を開く設定にはできません。アプリ本体を登録してください。"))
                groups[key] = group
                rebuild_cache = True
            if multiple and not forget_links:
                if key not in groups:
                    raise Problem(tr("まとめて開くファイルの種類を選択してください。"))
                batches.add(key)
            elif multiple is False:
                batches.discard(key)
            icon = _icon_path(store.paths.data, key)
            if enabled is not None or (forget_links and not hidden):
                content = menu_icon(app["path"]) if enabled is not False else None
                if content:
                    changes.append((icon, icons.get(key), (content, 0o600)))
                    icons[key] = _hash(content)
                elif key in icons:
                    changes.append((icon, icons.pop(key), None))
            if enabled is False:
                shortcuts.pop(key)
                changes.append((path, before, None))
            else:
                content = _shortcut(app, target=_program(data), hidden=hidden, group=groups.get(key), multiple=key in batches,
                                    icon=icon if key in icons else None)
                shortcuts[key] = _hash(content)
                changes.append((path, before, (content, 0o644)))
        if batches:
            data["multiple_documents"] = sorted(batches)
        else:
            data.pop("multiple_documents", None)
        rules = data.get("browser", {})
        revoked = [name for name, rule in rules.items() if rule["app"] in removed]
        if revoked:
            links = _release(data, revoked)
            for scheme in revoked:
                del rules[scheme]
            _publish_links(record, data, links + changes)
        elif changes and rebuild_cache:
            _publish_links(record, data, changes)
        elif changes:
            _publish(record, data, changes)


def _update_cache(directory):
    tool = shutil.which("update-desktop-database")
    if not tool:
        return tr("MIME キャッシュを更新できません。desktop-file-utils を確認してください。")
    try:
        subprocess.run([tool, str(directory)], check=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        return tr("MIME キャッシュを更新できませんでした: {0}", exc)
    return ""


def _link_path(scheme):
    check_scheme(scheme)
    # Preserve the ID browsers and older WinHarbor installations know.
    filename = CLAUDE_DESKTOP if scheme == "claude" else f"{DESKTOP_ID}.Link-{scheme}.desktop"
    return destinations()["entry"].with_name(filename)


def _link_entry(scheme, target=None):
    check_scheme(scheme)
    program = _exec_argument(target or destinations()["program"])
    name = "Claude" if scheme == "claude" else scheme
    command = "_claude-link" if scheme == "claude" else "_app-link " + scheme
    return (f"[Desktop Entry]\nType=Application\nName={name} (WinHarbor)\nNoDisplay=true\n"
            f"Icon={ICON_NAME}\nExec=/usr/bin/python3 -I {program} {command} %u\n"
            f"MimeType=x-scheme-handler/{scheme};\nTerminal=false\nStartupNotify=false\n").encode()


def _previous_handler(scheme):
    # Read the same desktop ID used by GIO to forward links. xdg-mime's
    # generic shell parser can misidentify an existing CRLF preference.
    try:
        from gi.repository import Gio
    except ImportError as exc:
        raise Problem(tr("ブラウザーと連携するには PyGObject（python3-gi）が必要です。")) from exc
    app = Gio.AppInfo.get_default_for_uri_scheme(scheme)
    if not app:
        return ""
    name = app.get_id()
    if not _valid_handler(name) or not app.supports_uris():
        raise Problem(tr("元のアプリにリンクを渡せないため、設定を変更しませんでした。"))
    return name


def _handler(scheme):
    # A separate query observes the desktop's order of precedence, including
    # desktop-specific overrides. Long-lived GTK processes can cache old IDs.
    try:
        result = subprocess.run(["xdg-mime", "query", "default", "x-scheme-handler/" + scheme],
                                capture_output=True, text=True, timeout=8, check=True)
    except (OSError, UnicodeError, subprocess.SubprocessError) as exc:
        raise Problem(tr("リンクの既定アプリを確認できません。xdg-utils を確認してください。")) from exc
    name = result.stdout.strip()
    if name and ("/" in name or not name.endswith(".desktop") or not name.isprintable()):
        raise Problem(tr("リンクを開くアプリを特定できません。"))
    return name


def browser_rules(store):
    return _receipt(store.paths.data / "installation.json").get("browser", {})


def _session(data, scheme):
    if scheme == "claude" and "claude_links" in data:
        return data["claude_links"]
    return data.get("browser", {}).get(scheme, {}).get("session")


def link_state(store, scheme, *, verify=False):
    data = _receipt(store.paths.data / "installation.json")
    path = _link_path(scheme)
    settings = _session(data, scheme)
    rule = data.get("browser", {}).get(scheme)
    active = bool(settings and Preference.read("x-scheme-handler/" + scheme).handlers[:1] == [path.name]
                  and _owned(path, settings["hash"]))
    if active and verify:
        active = _handler(scheme) == path.name
    return {"installed": data.get("version") == VERSION, "active": active, "automatic": bool(rule),
            "app": rule["app"] if rule else "", "enabled": active or bool(rule and not settings),
            "configured": bool(rule or settings), "previous": settings["previous"] if settings else ""}


def claude_links(store, *, verify=False):
    return link_state(store, "claude", verify=verify)


def routing_status(store, scheme):
    """Check the two independent decisions used by browsers, off the GTK thread."""
    state = link_state(store, scheme, verify=True)
    settings = _session(_receipt(store.paths.data / "installation.json"), scheme)
    if not settings:
        phase = tr("次の起動から自動で切り替えます") if state["automatic"] else tr("未設定")
        return dict(state, phase=phase, browser_choices=0, ready=False, forwarded=False)
    count = len(settings.get("portal", {}))
    ready = state["active"] and portal.matches(scheme, settings, _link_path(scheme).stem)
    forwarded = settings.get("forwarded", False)
    if not state["active"]:
        phase = tr("戻り先が変わりました。アプリを終了し、開き直してください。")
    elif not ready:
        phase = tr("ブラウザーが別のアプリを記憶しています。いったん連携を解除し、"
                   "普段使うアプリを確認してから自動切り替えを設定してください。")
    elif forwarded:
        phase = tr("ログイン用リンクを Windows 版に渡しました。ログイン結果はアプリで確認してください。")
    elif count:
        phase = tr("ブラウザーの保存済みの選択も切り替えました")
    else:
        phase = tr("WinHarbor で受け取れます。確認が出たら WinHarbor を選んでください。")
    return dict(state, phase=phase, browser_choices=count, ready=ready, forwarded=forwarded)


def confirm_handoff(store, scheme, job):
    """Show a successful handoff until exit. Never persist the URI or imply authentication."""
    from .environments import Environments
    record = store.paths.data / "installation.json"
    try:
        # The receiver may exit immediately after delivery. Give its supervisor
        # a moment to restore the desktop before deciding whether it still exists.
        with Environments(store).handoff(job["environment"], timeout=0.7), locked(store.paths.data / "installation.lock"):
            data = _receipt(record)
            rule = data.get("browser", {}).get(scheme, {})
            session = rule.get("session")
            if not session or rule["app"] != job["app"] or store.get("jobs", job["id"])["phase"] != "running":
                return False
            if not session.get("forwarded"):
                session["forwarded"] = True
                _publish(record, data, [])
            return True
    except (OSError, Problem, sqlite3.Error, ValueError):
        # The receiver already ran. A status-only failure must not cause a retry.
        logging.getLogger(__name__).warning(tr("リンクを渡しましたが、表示用の状態を更新できませんでした。"))
        return False


def _installed(record):
    data = _receipt(record)
    if not _available(data):
        raise Problem(tr("WinHarbor を自分のアカウントにインストールしてから設定してください。"))
    return data


def _publish_links(record, data, changes, *, activating=None):
    """Publish the launcher, defaults and receipt together, or roll back all three."""
    if not changes:
        _publish(record, data, [])
        return
    directory = destinations()["entry"].parent

    def verify():
        warning = _update_cache(directory)
        if warning:
            raise Problem(warning)
        if activating and _handler(activating) != _link_path(activating).name:
            raise Problem(tr("デスクトップの設定が優先されたため、変更を取り消しました。"))

    try:
        _publish(record, data, changes, verify=verify, reserve=activating in data.get("browser", {}))
    except (Problem, OSError):
        _update_cache(directory)
        raise


def _activate(record, data, scheme):
    path = _link_path(scheme)
    prior = _previous_handler(scheme)
    content = _link_entry(scheme, _program(data))
    change, created = Preference.read("x-scheme-handler/" + scheme).prepend(path.name)
    session = {"hash": _hash(content), "previous": prior, "created": created}
    if rule := data.get("browser", {}).get(scheme):
        if saved := portal.snapshot(scheme, prior):
            session["portal"] = saved
        rule["session"] = session
    else:
        data["claude_links"] = session  # 2.1 permanent opt-in
    _publish_links(record, data, [(path, None, (content, 0o644)), change], activating=scheme)


def save_rule(store, scheme, binding, *, expected=None):
    """Persist consent. An idle app does not own its browser links."""
    unprivileged()
    check_scheme(scheme)
    record = store.paths.data / "installation.json"
    with locked(store.paths.data / "installation.lock", wait=True):
        data = _installed(record)
        rules = data.setdefault("browser", {})
        if expected is not None and rules.get(scheme) != expected:
            return
        if binding:
            if _session(data, scheme) or (scheme in rules and rules[scheme] != binding):
                raise Problem(tr("このリンクは設定済みです。切り替える前に、現在の設定を解除してください。"))
            rules[scheme] = binding
        elif scheme in rules:
            changes = _release(data, [scheme])
            del rules[scheme]
            _publish_links(record, data, changes)
            return
        _publish(record, data, [])


def switch_link(store, scheme, enabled, *, expected=None):
    """Serialize with upgrades, removals and competing Wine workers."""
    unprivileged()
    check_scheme(scheme)
    record = store.paths.data / "installation.json"
    with locked(store.paths.data / "installation.lock", wait=True):
        data = _installed(record)
        rule = data.get("browser", {}).get(scheme)
        if expected is not None:
            if rule != expected:
                raise Problem(tr("連携先が変わりました。もう一度アプリを開いてください。"))
        elif scheme != "claude" or rule:
            raise Problem(tr("このリンクはアプリごとの自動切り替えを使っています。"))
        settings = _session(data, scheme)
        if bool(settings) == enabled:
            if enabled and not link_state(store, scheme, verify=True)["active"]:
                raise Problem(tr("リンクの設定が変わっています。一度解除してから設定し直してください。"))
            return
        if enabled:
            _activate(record, data, scheme)
        else:
            _publish_links(record, data, _release(data, [scheme]))


def set_claude_links(store, enabled):
    """Keep the explicit 2.1 opt-in working for existing users and scripts."""
    if "claude" in browser_rules(store):
        if not enabled:
            save_rule(store, "claude", None)
        return
    switch_link(store, "claude", enabled)


def _sessions(data):
    if settings := data.get("claude_links"):
        yield "claude", settings
    for scheme, rule in data.get("browser", {}).items():
        if settings := rule.get("session"):
            yield scheme, settings


def _release(data, schemes):
    """Undo only our keys. Concurrent sessions can finish in any order."""
    preferences, changes = [], []
    for scheme, settings in list(_sessions(data)):
        if scheme not in schemes:
            continue
        path = _link_path(scheme)
        preferences.append(("x-scheme-handler/" + scheme, path.name, settings["created"]))
        changes.append((path, settings["hash"], None))
        if scheme in data.get("browser", {}):
            del data["browser"][scheme]["session"]
        else:
            del data["claude_links"]
    preference = Preference.remove_all(preferences)
    # If we created the file, section or final newline, its last remaining
    # key is responsible for restoring the original layout on exit.
    remaining = next(_sessions(data), None)
    if remaining and preference:
        for flag in ("file", "section", "eof"):
            if any(created[flag] for _, _, created in preferences):
                remaining[1]["created"][flag] = True
    return ([preference] if preference else []) + changes


def _refresh_shortcuts(base, data, changes):
    """Upgrade only unchanged, visible menu entries that we previously created."""
    if not data["shortcuts"]:
        return
    from .store import Store
    store = Store()
    icons = data.setdefault("shortcut_icons", {})
    for key, previous in list(data["shortcuts"].items()):
        path = _shortcut_path(key)
        try:
            existing = _owned(path, previous)
            if not existing or b"NoDisplay=false" not in existing[0]:
                continue
            app = store.get("apps", key)
            icon = _icon_path(base, key)
            _owned(icon, icons.get(key))
            image = menu_icon(app["path"])
            if not image and key in icons:
                continue
            entry = _shortcut(app, target=_program(data), hidden=False, group=data.get("documents", {}).get(key),
                              icon=icon if image else None, multiple=key in data.get("multiple_documents", ()))
        except (Problem, OSError) as exc:
            logging.getLogger(__name__).warning(tr("ショートカットを変更せずに残しました: %s"), exc)
            continue
        if image and (icons.get(key) != _hash(image) or not icon.exists()):
            changes.append((icon, icons.get(key), (image, 0o600)))
            icons[key] = _hash(image)
        if entry != existing[0]:
            changes.append((path, previous, (entry, 0o644)))
            data["shortcuts"][key] = _hash(entry)


def install(*, remove=False, advertise=None, quick=None, archives=None, text_files=None, choose_files=None):
    unprivileged()
    paths = destinations()
    base = private_dir(xdg("XDG_DATA_HOME", ".local/share") / "winharbor")
    record = base / "installation.json"
    with locked(base / "installation.lock"):
        installation = _receipt(record)
        previous = installation.get("hashes", {})
        if choose_files is None:
            choose_files = advertise is not False and "chooser" in previous
        if quick is None:
            # Advertising a file type never implies consent to skip confirmation.
            quick = advertise is not False and installation.get("quick", False)
        if advertise is None:
            advertise = installation.get("advertise", False)
        if archives is None:
            archives = advertise and installation.get("archives", False)
        if text_files is None:
            text_files = advertise and installation.get("text_files", False)
        if text_files and not advertise:
            raise Problem(tr("テキストの候補に追加するには --open-with も指定してください。"))
        if archives and not advertise:
            raise Problem(tr("ZIP の候補に追加するには --open-with も指定してください。"))
        if quick and not advertise:
            raise Problem(tr("直接起動を使うには --open-with で候補に追加してください。"))
        if remove and not previous:
            raise Problem(tr("このユーザーのインストール記録がありません。"))
        sessions = [name for name, _ in _sessions(installation)]
        handoff = any("session" in rule for rule in installation.get("browser", {}).values())
        if handoff and not remove and installation.get("version") != VERSION:
            raise Problem(tr("ブラウザーと連携中の Windows アプリを終了してから、もう一度更新してください。"))
        if remove:
            metadata = None
            changes = [(path, previous[key], None) for key, path in paths.items() if key in previous]
            changes.extend(_chooser_changes(paths, previous.get("chooser"), {}, False))
            changes.extend((_shortcut_path(key), checksum, None)
                           for key, checksum in installation.get("shortcuts", {}).items())
            changes.extend((_icon_path(base, key), checksum, None)
                           for key, checksum in installation.get("shortcut_icons", {}).items())
            changes = _release(installation, sessions) + changes
        else:
            archive = executable()
            system = archive == SYSTEM_PROGRAM
            if system and "program" in previous:
                raise Problem(tr("個人用の WinHarbor がインストールされています。先に個人用の登録を解除してください。"))
            target = SYSTEM_PROGRAM if system else paths["program"]
            if not archive.is_file() or not zipfile.is_zipfile(archive):
                raise Problem(tr("make build の後、dist/winharbor install を実行してください。"))
            payload = {"badges": asset("winharbor_badges.py"),
                       "entry": render(target, advertise=advertise, quick=quick, archives=archives,
                                       text_files=text_files),
                       "icon": asset("icon.svg")}
            if not system:
                payload["program"] = archive.read_bytes()
            payload["launcher_icon"] = payload["icon"]
            hashes = {k: _hash(v) for k, v in payload.items()}
            metadata = {"version": VERSION, "hashes": hashes, "advertise": advertise, "quick": quick,
                        "archives": archives, "text_files": text_files, "shortcuts": installation.get("shortcuts", {})}
            changes = [(path, previous.get(key), (payload[key], 0o755 if key == "program" else 0o644))
                       for key, path in paths.items() if key in payload]
            if system:
                metadata["system"] = True
            changes.extend(_chooser_changes(paths, previous.get("chooser"), hashes, choose_files, target=target))
            for key in ("claude_links", "browser", "documents", "multiple_documents", "shortcut_icons"):
                if key in installation:
                    metadata[key] = installation[key]
            _refresh_shortcuts(base, metadata, changes)
            for scheme, settings in _sessions(installation):
                content = _link_entry(scheme, _program(metadata))
                changes.append((_link_path(scheme), settings["hash"], (content, 0o644)))
                settings["hash"] = _hash(content)
            _validate_entries(changes)

        _publish(record, metadata, changes)
        warning = ""
        if (advertise or installation.get("advertise") or choose_files or "chooser" in previous
                or sessions or installation.get("documents")):
            warning = _update_cache(paths["entry"].parent)
        installed = tr("インストール完了（右クリックの候補も登録）") if advertise or choose_files else tr("インストール完了（メニュー登録）")
        return {"name": tr("アンインストール完了（環境と設定は保持）") if remove else installed,
                "path": str(_program(installation if remove else metadata)), "entry": str(paths["entry"]), "error": warning}
