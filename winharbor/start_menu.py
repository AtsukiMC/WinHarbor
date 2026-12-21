"""Read a small, local-only subset of MS-SHLLINK. Never invoke a shortcut."""

import os
import re
import stat
import struct
from functools import lru_cache
from pathlib import Path

from .common import Problem, file_identity
from .locations import local_child, profile_path, valid_component, windows_case_key

_HEADER = bytes.fromhex("4c000000 01140200 0000 0000 c000 000000000046")
_MAX_LINK = 64 * 1024
_MAX_ENTRIES = 4096
_SKIP = re.compile(r"unins|unwise|update|crashreport|reporter|diagnostic|アンインストール|アップデート", re.IGNORECASE)
# ForceNoLinkInfo, HasExpString, HasDarwinID, RunAsUser and PreferEnvironmentPath.
_UNSUPPORTED = 0x100 | 0x200 | 0x1000 | 0x2000 | 0x2000000


@lru_cache(maxsize=16)
def _ansi_encoding(registry, identity):
    # A legacy LinkInfo field uses *Windows'* active code page. Never infer
    # it from the Linux locale, which is often UTF-8 even for a Japanese drive.
    if identity[2] > 16 * 1024**2:
        return
    with os.fdopen(os.open(registry, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
        entry = os.fstat(stream.fileno())
        if not stat.S_ISREG(entry.st_mode) or file_identity(entry) != identity:
            return
        data = stream.read(entry.st_size)
        if file_identity(os.fstat(stream.fileno())) != identity:
            return
    key = re.search(rb"(?mi)^\[System\\\\(?:ControlSet001|CurrentControlSet)\\\\Control\\\\Nls\\\\Codepage\]", data)
    if key:
        section = data[key.end():key.end() + 16384].partition(b"\n[")[0]
        page = re.search(rb'(?m)^"ACP"="(874|932|936|949|950|125[0-8]|65001)"\r?$', section)
        if page:
            return "cp" + page[1].decode("ascii")


def _local_name(data, prefix):
    """Accept only a LinkInfo local base path without arguments or a network target.

    Offsets in LinkInfo are relative to its own header. The remaining StringData
    fields are length-prefixed, with lengths in characters, not bytes.
    """
    if len(data) < 76 or not data.startswith(_HEADER):
        return
    flags, = struct.unpack_from("<I", data, 20)
    if not flags & 2 or flags & _UNSUPPORTED:
        return
    offset = 76
    if flags & 1:  # LinkTargetIDList
        size, = struct.unpack_from("<H", data, offset)
        offset += 2 + size
    size, header, kind, _, base, _, suffix = struct.unpack_from("<7I", data, offset)
    if kind != 1 or not (28 <= header < size <= len(data) - offset):
        return
    info = data[offset:offset + size]
    if header >= 36:
        base, suffix = struct.unpack_from("<II", info, 28)
        encoding = "utf-16-le"
    elif header == 28:
        encoding = "ascii"
    else:
        return
    if not (header <= base < suffix < size):
        return
    width = 2 if encoding == "utf-16-le" else 1
    if info[suffix:suffix + width] != bytes(width) or info[suffix - width:suffix] != bytes(width):
        return  # Do not try to join suffixes or resolve relative paths.
    raw = info[base:suffix - width]
    if encoding == "ascii" and not raw.isascii():
        registry = prefix / "system.reg"
        encoding = _ansi_encoding(registry, file_identity(registry.lstat()))
        if not encoding:
            return
    path = raw.decode(encoding)
    if path.encode(encoding) != raw:
        return
    offset += size
    width = 2 if flags & 0x80 else 1
    for flag in (4, 8, 16, 32, 64):
        if flags & flag:
            count, = struct.unpack_from("<H", data, offset)
            offset += 2
            end = offset + count * width
            if end > len(data) or flag == 32 and any(data[offset:end]):
                return  # Even valid command arguments are outside this reader's scope.
            offset = end
    return path


def _read(prefix, link):
    entry = link.lstat()
    if (not stat.S_ISREG(entry.st_mode) or entry.st_size > _MAX_LINK
            or link.resolve(strict=True) != link):
        return
    with os.fdopen(os.open(link, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if file_identity(os.fstat(stream.fileno())) != file_identity(entry):
            return
        data = stream.read(_MAX_LINK + 1)
        if file_identity(os.fstat(stream.fileno())) != file_identity(entry):
            return
    if len(data) == entry.st_size:
        return _local_name(data, prefix)


def auxiliary(name):
    return bool(_SKIP.search(name))


def local_program(prefix, value):
    """Restrict automatic discovery to regular EXEs inside local application folders."""
    try:
        if not value or not value.upper().startswith("C:\\") or not value.lower().endswith(".exe"):
            return
        parts = value[3:].split("\\")
        if (len(parts) > 64 or not all(valid_component(part) for part in parts)
                or auxiliary(parts[-1])):
            return
        drive = prefix / "drive_c"
        roots = (drive / "Program Files", drive / "Program Files (x86)", profile_path(prefix) / "AppData/Local")
        folded = tuple(map(windows_case_key, parts))
        for root in roots:
            base = root.relative_to(drive).parts
            if len(parts) <= len(base) or folded[:len(base)] != tuple(map(windows_case_key, base)):
                continue
            if root == roots[-1] and folded[len(base)] == "TEMP":
                return
            if root.resolve(strict=True) != root:
                return
            # Resolve even the root's spelling. An exact PROGRAM FILES sibling
            # must never redirect discovery into the approved Program Files.
            path = drive
            for index, name in enumerate(parts):
                path = local_child(path, name, limit=2048)
                if path.is_symlink() or (index < len(base) and path.name != base[index]):
                    return
            if path.resolve(strict=True) == path and path.is_file() and not auxiliary(path.name):
                return path
    except (Problem, OSError, RuntimeError, UnicodeError):
        return


def target(prefix, link):
    """Read a literal EXE path. Never execute shortcuts or expand arguments."""
    try:
        if not auxiliary(link.stem):
            return local_program(prefix, _read(prefix, link))
    except (OSError, RuntimeError, UnicodeError, struct.error):
        # Invalid or disappearing shortcuts do not invalidate other menu entries.
        return


def programs(prefix):
    roots = (prefix / "drive_c/ProgramData", profile_path(prefix) / "AppData/Roaming")
    remaining = _MAX_ENTRIES
    seen = set()
    for root in roots:
        folder = root / "Microsoft/Windows/Start Menu/Programs"
        if not folder.is_dir():
            continue
        pending = [(folder, 0)]
        while pending:
            directory, depth = pending.pop()
            if directory.resolve() != directory:
                continue
            with os.scandir(directory) as entries:
                for item in entries:
                    remaining -= 1
                    if remaining < 0:
                        raise Problem("スタートメニューの項目が多すぎます。「インストール済みを探す」から選んでください。")
                    if depth < 6 and item.is_dir(follow_symlinks=False):
                        pending.append((Path(item.path), depth + 1))
                    elif item.name.lower().endswith(".lnk"):
                        path = target(prefix, Path(item.path))
                        if path and path not in seen:
                            seen.add(path)
                            yield path
