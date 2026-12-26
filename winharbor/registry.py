"""Read Wine registry snapshots and import trusted settings through Wine."""

import os
import re
import stat
import tempfile
from functools import lru_cache
from pathlib import Path

from .common import Problem, file_identity
from .documents import EXACT_TYPES
from .locations import valid_component, windows_case_key
from .start_menu import local_program

_ESCAPE = re.compile(r'\\(?:x([0-9a-fA-F]{1,4})|(["\\]))')
_SECTION = re.compile(
    r"^\[Software\\\\(?:(Wow6432Node)\\\\)?Microsoft\\\\Windows\\\\CurrentVersion"
    r"\\\\App Paths\\\\([^\]]+\.exe)\](?: \d+)?$", re.IGNORECASE)
_APPLICATION = re.compile(
    r"^\[Software\\\\(?:Wow6432Node\\\\)?Classes\\\\(?:Wow6432Node\\\\)?Applications"
    r"\\\\([^\]]+\.exe)(\\\\SupportedTypes)?\](?: \d+)?$", re.IGNORECASE)
_OPEN_WITH = re.compile(
    r"^\[Software\\\\(?:Wow6432Node\\\\)?Classes\\\\(?:Wow6432Node\\\\)?"
    r"(\.[a-z0-9+.-]{1,20})\\\\OpenWithList\\\\([^\]]+\.exe)\](?: \d+)?$",
    re.ASCII | re.IGNORECASE)
_EXTENSION = re.compile(rb'^"(\.[a-zA-Z0-9+.-]{1,20})"=')
_MAX_REGISTRY = 32 * 1024**2
_MAX_KEYS = 1024


def registry_string(text):
    def replace(match):
        number, literal = match.groups()
        return chr(int(number, 16)) if number else literal
    raw = _ESCAPE.sub(replace, text)
    return raw.encode("utf-16le", "surrogatepass").decode("utf-16le", "replace")


def user_values(prefix, *names):
    # Read only the relevant names from the last flushed Wine snapshot.
    sections = {key: {} for key in names}
    keys = {key.casefold(): values for key, values in sections.items()}
    section = None
    with (prefix / "user.reg").open(encoding="utf-8", errors="replace") as source:
        for line in source:
            if line.startswith("["):
                name = line[1:].partition("]")[0].replace("\\\\", "\\")
                section = keys.get(name.casefold())
            elif section is not None and (field := re.fullmatch(r'"([^"]+)"=(.*)', line.rstrip())):
                section[registry_string(field[1]).casefold()] = field[2]
    return sections


def import_settings(session, entries, output):
    if not entries:
        return
    lines = ["Windows Registry Editor Version 5.00"]
    for key, values in entries.items():
        lines.extend(("", f"[HKEY_CURRENT_USER\\{key}]"))
        lines.extend(f'"{name}"={value}' for name, value in values.items())
    # The random path is inside an already checked C: drive. Importing all
    # settings at once avoids a new Windows process per value.
    drive = session.prefix / "drive_c"
    with tempfile.NamedTemporaryFile(suffix=".reg", dir=drive) as f:
        f.write(("\r\n".join(lines) + "\r\n").encode("utf-16"))
        f.flush()
        session._setup(session._helper("reg", "import", "C:\\" + Path(f.name).name), output)


def _program_name(line):
    match = _SECTION.fullmatch(line.decode("utf-8", "replace").rstrip())
    if match:
        name = registry_string(match[2])
        if "\ufffd" not in name and valid_component(name):
            return bool(match[1]), windows_case_key(name)


def _application(line):
    match = _APPLICATION.fullmatch(line.decode("utf-8", "replace").rstrip())
    if match:
        name = registry_string(match[1])
        if "\ufffd" not in name and valid_component(name):
            return windows_case_key(name), bool(match[2])


def _open_with(line):
    # Only the executable subkey of a file type. Never use Explorer history,
    # a ProgID command string, or a path taken from the registry.
    match = _OPEN_WITH.fullmatch(line.decode("utf-8", "replace").rstrip())
    if match and (suffix := match[1].lower()) in EXACT_TYPES:
        name = registry_string(match[2])
        if "\ufffd" not in name and valid_component(name):
            return windows_case_key(name), suffix


def _literal(line, key):
    line = line.rstrip()
    if not line.startswith(b'@="') or not line.endswith(b'"'):
        return
    value = registry_string(line[3:-1].decode("utf-8", "replace"))
    if value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
    if '"' in value or "\ufffd" in value:
        return
    # App Paths permits an omitted extension on the default value only.
    leaf = windows_case_key(value.rsplit("\\", 1)[-1])
    if leaf == key:
        return value
    if leaf and leaf + ".EXE" == key:
        return value + ".exe"


class _RegistryChanged(Exception):
    """Wine replaced or rewrote the registry during this scan."""


@lru_cache(maxsize=32)
def _index(path, identity):
    """Cache metadata only. Revalidate every actual file on every scan."""
    values = {}
    extensions = {}
    declared = set()
    hidden = set()
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if file_identity(os.fstat(stream.fileno())) != identity:
            raise _RegistryChanged
        current = application = None
        remaining = _MAX_REGISTRY
        for line in stream:
            remaining -= len(line)
            if remaining < 0:
                raise Problem("アプリの登録情報が大きすぎます。")
            if line.startswith(b"["):
                current = application = None
                if len(line) > 4096:
                    continue
                section = line.lower()
                if b"openwithlist" in section and (entry := _open_with(line)):
                    name, suffix = entry
                    if len(extensions) < _MAX_KEYS or name in extensions:
                        extensions.setdefault(name, set()).add(suffix)
                elif b"app paths" in section:
                    current = _program_name(line)
                    if current:
                        if current in values:
                            # Conflicting registrations in the same registry view
                            # are not a reliable launch hint.
                            values[current] = None
                            current = None
                        elif len(values) >= _MAX_KEYS:
                            raise Problem("アプリの登録項目が多すぎます。")
                        else:
                            values[current] = ""
                elif b"applications" in section:
                    application = _application(line)
                    if application and len(extensions) < _MAX_KEYS:
                        extensions.setdefault(application[0], set())
                    elif application and application[0] not in extensions:
                        application = None
                    if application and application[1]:
                        declared.add(application[0])
            elif current and line.startswith(b"@="):
                values[current] = (_literal(line, current[1])
                                   if values[current] == "" and len(line) <= 8192 else None)
            elif application and len(line) <= 1024:
                name, supported = application
                if supported and (match := _EXTENSION.match(line)):
                    suffix = match[1].decode("ascii").lower()
                    if suffix in EXACT_TYPES:
                        extensions[name].add(suffix)
                elif not supported and line.lower().startswith(b'"noopenwith"='):
                    hidden.add(name)
        if file_identity(os.fstat(stream.fileno())) != identity:
            raise _RegistryChanged
    # A SupportedTypes declaration outside the reviewed formats still takes
    # precedence over portable filename hints.
    types = {key: frozenset(items) for key, items in extensions.items() if items or key in declared}
    return tuple(values.items()), types, frozenset(hidden)


def _registries(prefix):
    for name in ("system.reg", "user.reg"):
        source = prefix / name
        for attempt in range(2):
            try:
                info = source.lstat()
            except FileNotFoundError:
                if attempt:
                    raise Problem("登録情報が見つかりません。少し待ってから再検索してください。") from None
                break
            if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_REGISTRY:
                raise Problem("アプリの登録情報を安全に読み取れません。")
            try:
                index = _index(source, file_identity(info))
            except (_RegistryChanged, FileNotFoundError) as exc:
                # Recheck the replacement file, including its type and size.
                if attempt:
                    raise Problem("アプリの登録情報を更新中です。少し待ってから再検索してください。") from exc
                continue
            yield index
            break


def file_types(prefix):
    """An application can explicitly opt out, even if its name is familiar."""
    result, excluded = {}, set()
    for _, types, hidden in _registries(prefix):
        result.update(types)
        excluded.update(hidden)
    for name in excluded:
        result[name] = frozenset()
    return result


def programs(prefix):
    # An invalid per-user key must not expose a different machine-wide target.
    entries = {}
    for paths, _, _ in _registries(prefix):
        entries.update(paths)
    for value in entries.values():
        if value and (path := local_program(prefix, value)):
            yield path
