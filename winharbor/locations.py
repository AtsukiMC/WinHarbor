"""Translate real local paths without guessing drive letters or copying user files."""

import os
import pwd
import re
from pathlib import Path

from . import drives
from .common import Problem, checked_id, file_identity, unprivileged, xdg
from .i18n import mark, tr, translate_marked

KNOWN_FOLDERS = (
    ("Desktop", mark("デスクトップ")), ("Documents", mark("ドキュメント")), ("Downloads", mark("ダウンロード")),
    ("Pictures", mark("画像")), ("Music", mark("音楽")), ("Videos", mark("ビデオ")),
)
INVALID = re.compile(r'[/<>:"\\|?*\x00-\x1f]')
RESERVED = re.compile(r"(?i)(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[1-9¹²³]) *(?:\..*)?")


def download_folder():
    """Use the desktop's localized path without executing user-dirs.dirs as a shell script."""
    try:
        from gi.repository import GLib
    except ImportError:
        return None
    if Path(GLib.get_user_config_dir()) != xdg("XDG_CONFIG_HOME", ".config"):
        return None
    value = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
    return Path(value) if value and Path(value).is_absolute() else None


def shared_folder(folder):
    """Never treat the user's entire download area as a single application's assets."""
    home = Path.home().resolve()
    if folder in (home, Path("/"), Path("/tmp"), home / "Downloads", home / "ダウンロード"):
        return True
    configured = download_folder()
    if configured is None:
        return False
    try:
        return folder == configured or folder.samefile(configured)
    except OSError:
        return False


def profile_path(prefix):
    user = pwd.getpwuid(os.getuid()).pw_name
    if Path(user).name != user or user in ("", ".", ".."):
        raise Problem(tr("ユーザーのフォルダーを確認できません。"))
    return prefix / "drive_c/users" / user


def _maps(link, dest):
    try:
        return link.is_symlink() and link.resolve(strict=True) == dest
    except (OSError, RuntimeError):
        return False


def routes(prefix, pins=()):
    """Use chosen folders first, then C: profile links and H: before falling back to Z:."""
    yield from pins
    devices = prefix / "dosdevices"
    drive = prefix / "drive_c"
    if _maps(devices / "c:", drive):
        yield drive, "C:\\"
        profile = profile_path(prefix)
        if profile.is_dir() and profile.resolve() == profile:
            for folder, _ in KNOWN_FOLDERS:
                link = profile / folder
                if not link.is_symlink():
                    continue
                try:
                    resolved = link.resolve(strict=True)
                except (OSError, RuntimeError):
                    continue
                if resolved.is_dir() and resolved not in (Path("/"), Path.home().resolve()):
                    yield resolved, f"C:\\users\\{profile.name}\\{folder}\\"
    home = Path.home().resolve(strict=True)
    if _maps(devices / "h:", home):
        yield home, "H:\\"
    if _maps(devices / "z:", Path("/")):
        yield Path("/"), "Z:\\"


def _local(path):
    try:
        local = Path(path).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise Problem(tr("ファイルの場所を確認できません。{0}", path)) from exc
    if not (local.is_file() or local.is_dir()):
        raise Problem(tr("通常のファイルかフォルダーを選んでください。"))
    return local


def valid_component(part):
    return (part and not INVALID.search(part) and not RESERVED.fullmatch(part)
            and not part.endswith((" ", ".")) and part.replace("　", " ").isprintable())


class _MissingPath(Problem):
    """Only a missing component permits looking on a different drive."""


def windows_case_key(name):
    """Keep case changes reversible within one UTF-16 unit, as in Wine's file lookup."""
    if name.isascii():
        return name.upper()
    result = []
    for char in name:
        upper = char.upper()
        # Full Unicode case folding also joins distinct filenames, e.g.
        # Straße and STRASSE, or the Kelvin sign and an ASCII K.
        if ord(char) <= 0xFFFF and len(upper) == 1 and upper.lower() == char:
            char = upper
        result.append(char)
    return "".join(result)


def local_child(parent, name, *, limit=65536):
    """Prefer exact spelling. Accept a case-insensitive match only if unique."""
    exact = parent / name
    if os.path.lexists(exact):
        return exact
    # Wine accepts case-insensitive paths. Do not guess on a case-sensitive
    # filesystem when two names are equally plausible.
    wanted = windows_case_key(name)
    folded = name.casefold()
    similar = False
    match = None
    with os.scandir(parent) as entries:
        for index, entry in enumerate(entries):
            if index >= limit:
                raise Problem(tr("フォルダーが大きいため、大文字と小文字を区別して入力してください。"))
            if len(entry.name) == len(name) and windows_case_key(entry.name) == wanted:
                if match:
                    raise Problem(tr("同じような名前が複数あります。大文字と小文字を区別して入力してください。"))
                match = Path(entry.path)
            elif entry.name.casefold() == folded:
                similar = True
    if match is None:
        if similar:
            raise Problem(tr("名前の一部が異なります。保存先を選び、正確なファイル名やフォルダー名を入力してください。"))
        raise _MissingPath(tr("指定された場所が見つかりません。パスと保存先を確認してください。"))
    return match


def _windows_address(value):
    # A trailing ideographic space is part of a filename, even when pasted
    # without quotes. Only discard whitespace outside the quoted path.
    value = value.lstrip().replace("/", "\\")
    if value.startswith('"'):
        value = value.rstrip()
        if len(value) > 1 and value.endswith('"'):
            value = value[1:-1]
    if len(value) > 32767 or not re.match(r"^[A-Za-z]:\\", value):
        raise Problem(tr("C:\\ など、ドライブ名から始まる Windows のパスを入力してください。"))
    parts = value[3:].rstrip("\\").split("\\") if len(value) > 3 else []
    if len(parts) > 256 or not all(valid_component(part) for part in parts):
        raise Problem(tr("Windows のファイル名やフォルダー名を確認してください。"))
    return value[:3].upper(), parts


def linux_path(prefix, value, pins=()):
    """Resolve an existing local Wine path. Never invoke a shell, Wine or the selected file."""
    drive, parts = _windows_address(value)
    return _resolve_address(prefix, drive, parts, pins)


def _resolve_address(prefix, drive, parts, pins):
    path = next((base for base, route in routes(prefix, pins) if route == drive), None)
    if path is None:
        raise _MissingPath(tr("この場所で使えるドライブのパスを入力してください。"))
    try:
        for part in parts:
            path = local_child(path, part)
        path = _local(path)
    except (OSError, RuntimeError) as exc:
        raise Problem(tr("指定された場所を読み取れません。")) from exc
    # A symlink from C: must still lead to a location mapped in this prefix.
    windows_path(prefix, path, pins)
    return path


def windows_path(prefix, path, pins=()):
    local = _local(path)
    invalid_name = False
    for base, letter in routes(prefix, pins):
        if not local.is_relative_to(base):
            continue
        parts = local.relative_to(base).parts
        if all(valid_component(part) for part in parts):
            return letter + "\\".join(parts)
        invalid_name = True
    if invalid_name:
        raise Problem(tr("Windows で扱えない名前が含まれています。ファイル名やフォルダー名を確認してください。"))
    raise Problem(tr("この環境からその場所を開けません。「フォルダー」でホームを表示するか、C ドライブを選んでください。"))


def document(path):
    local = _local(path)
    return {"path": str(local), "identity": list(file_identity(local.stat()))}


def checked_path(prefix, path, identity, pins=()):
    """Return a Wine address only if the live drive still leads to the selected file."""
    address = windows_path(prefix, path, pins)
    # A drive link may have changed since the drive list was read.
    drive, *parts = address.split("\\")
    target = (prefix / "dosdevices" / drive.lower()).joinpath(*parts)
    if document(target) != {"path": str(path), "identity": list(identity)}:
        raise Problem(tr("選択したファイルが変わりました。もう一度選択してください。"))
    return address


def document_args(prefix, documents, *, store=None):
    pins = drives.routes(store, prefix) if store and documents else ()
    return [checked_path(prefix, item["path"], item["identity"], pins) for item in documents]


def _owned(store, key, link):
    if not _maps(link, Path.home().resolve()):
        return False
    with store.transaction() as db:
        return store.preference(db, "home:" + key) == drives.marker(link)


class Folders:
    def __init__(self, envs):
        self.envs = envs
        self.store = envs.store

    def _ready(self, key):
        env = self.store.get("environments", key) if key else self.envs.standard()
        if not env or env["phase"] != "ready":
            raise Problem(tr("先に使いたい環境を準備してください。"))
        return env, self.envs.prefix(env)

    def convert(self, key, path):
        path = _local(path)
        if not key and path.is_relative_to(self.store.paths.prefixes):
            parts = path.relative_to(self.store.paths.prefixes).parts
            if len(parts) >= 2 and parts[1] == "drive_c":
                key = checked_id(parts[0])
        _, prefix = self._ready(key)
        return windows_path(prefix, path, drives.routes(self.store, prefix))

    def locate(self, key, value):
        """Prefer the standard C: drive. A project letter must identify one folder."""
        if key:
            _, prefix = self._ready(key)
            return str(linux_path(prefix, value, drives.routes(self.store, prefix)))
        drive, parts = _windows_address(value)
        project = drive[0] in drives.LETTERS
        primary = self.envs.standard()
        targets = [env for env in self.envs.list() if env["phase"] == "ready"]
        if not targets:
            raise Problem(tr("先に Windows アプリを開いてください。"))
        if primary and primary["phase"] == "ready":
            targets.sort(key=lambda env: env["id"] != primary["id"])
        matches = set()
        assignments = set()
        missing = None
        for env in targets:
            try:
                prefix = self.envs.prefix(env)
                items = drives.entries(self.store, prefix)
                if project:
                    # A disconnected project can still own P:. Never fall
                    # through to an unrelated project with the same letter.
                    assignments.update((item["path"], item["available"]) for item in items if item["windows"] == drive)
                    if len(assignments) > 1:
                        raise Problem(tr("同じドライブ名が複数の場所で使われています。保存先を選んでください。"))
                target = _resolve_address(prefix, drive, parts, drives.active_routes(items))
            except _MissingPath as exc:
                if drive == "H:\\":
                    # A custom or disconnected H: still owns this letter.
                    devices = prefix / "dosdevices"
                    if any(os.path.lexists(devices / name) for name in ("h:", "h::")):
                        raise
                elif drive != "C:\\" and not project:
                    raise
                missing = exc
                continue
            if not project and primary and env["id"] == primary["id"]:
                return str(target)
            matches.add(target)
            if len(matches) > 1:
                raise Problem(tr("同じパスが複数の場所にあります。保存先を選んでからもう一度開いてください。"))
        if not matches:
            raise missing
        return str(matches.pop())

    def checked_folder(self, key, entry):
        """Check a displayed shortcut again before opening or copying it."""
        path = Path(entry["path"])
        try:
            current = self.locate(key, entry["windows"])
        except Problem as exc:
            raise Problem(tr("フォルダーを確認できません。一覧を更新してください。")) from exc
        if current != str(path) or not path.is_dir():
            raise Problem(tr("フォルダーの場所が変わりました。一覧を更新してください。"))
        return path

    def places(self, key=None):
        env, prefix = self._ready(key)
        link = prefix / "dosdevices/h:"
        home = Path.home().resolve()
        drive = prefix / "drive_c"
        items = []
        shortcuts = drives.entries(self.store, prefix)
        pins = drives.active_routes(shortcuts)

        def add(kind, name, path):
            if not path.is_dir():
                return
            try:
                target = path.resolve(strict=True)
                windows = windows_path(prefix, target, pins)
            except (Problem, OSError, RuntimeError):
                return
            items.append({"id": kind, "name": name, "path": str(target), "windows": windows,
                          "shared": not target.is_relative_to(drive)})

        add("Home", tr("ホーム"), home)
        profile = profile_path(prefix)
        if profile.is_dir() and profile.resolve() == profile:
            for kind, name in KNOWN_FOLDERS:
                add(kind, translate_marked(name), profile / kind)
        add("Drive", tr("C ドライブ"), drive)
        add("Programs", tr("インストール先"), drive / "Program Files")
        add("Programs32", tr("インストール先（32 bit）"), drive / "Program Files (x86)")
        items.extend(shortcuts)
        return {"environment": env["id"], "items": items, "connected": _maps(link, home),
                "managed": _owned(self.store, env["id"], link),
                "available": not any(os.path.lexists(p) for p in (link, link.with_name("h::")))}

    def pin(self, key, selected):
        env, _ = self._ready(key)
        with self.envs.maintenance(env["id"]) as (_, prefix):
            return drives.pin(self.store, prefix, selected)

    def unpin(self, key, drive, *, expected=None):
        env, _ = self._ready(key)
        with self.envs.maintenance(env["id"]) as (_, prefix):
            return drives.unpin(self.store, prefix, drive, expected=expected)

    def home_drive(self, key, *, connect):
        """Only remove a link we created, never replace a drive or touch its target."""
        unprivileged()
        env, _ = self._ready(key)
        key = env["id"]
        with self.envs.maintenance(key) as (env, prefix):
            if not prefix or env["phase"] != "ready":
                raise Problem(tr("先に使いたい環境を準備してください。"))
            link = prefix / "dosdevices/h:"
            if connect:
                if os.path.lexists(link) or os.path.lexists(link.with_name("h::")):
                    raise Problem(tr("H ドライブはすでに使われています。既存の割り当ては変更しません。"))
                home = Path.home().resolve(strict=True)
                if home == Path("/") or not home.is_dir():
                    raise Problem(tr("ホームの場所を確認できません。"))
                link.symlink_to(home, target_is_directory=True)
                marker = drives.marker(link)
                try:
                    with self.store.transaction(write=True) as db:
                        self.store.set_preference(db, "home:" + key, marker)
                except Exception:
                    if _maps(link, home) and drives.marker(link) == marker:
                        link.unlink()
                    raise
            else:
                if not _owned(self.store, key, link):
                    raise Problem(tr("WinHarbor が作成した H ドライブを確認できないため解除しません。"))
                link.unlink()
                self.store.execute("DELETE FROM preferences WHERE key=?", "home:" + key)
        return tr("ホームを H ドライブに表示しました。") if connect else tr("H ドライブの表示を解除しました。")
