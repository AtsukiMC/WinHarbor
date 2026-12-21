"""Small bounded PE resource reader for display hints, never a trust decision."""

import os
import stat
import struct
from functools import lru_cache

from .common import file_identity

DIRECTORY = 1 << 31


def _read(fd, offset, size):
    data = os.pread(fd, size, offset)
    if len(data) != size:
        raise ValueError("truncated resource")
    return data


def _resource(fd):
    header = _read(fd, 0, 64)
    if header[:2] != b"MZ":
        return None
    offset = struct.unpack_from("<I", header, 60)[0]
    pe = _read(fd, offset, 24)
    sections, optional = struct.unpack_from("<H12xH", pe, 6)
    if pe[:4] != b"PE\0\0" or not 0 < sections <= 96 or not 120 <= optional <= 4096:
        return None
    nt = _read(fd, offset + 24, optional)
    table = {0x10B: 96, 0x20B: 112}.get(struct.unpack_from("<H", nt)[0])
    if not table:
        return None
    rva, size = struct.unpack_from("<II", nt, table + 16)
    if not rva or size < 16:
        return None
    data = _read(fd, offset + 24 + optional, sections * 40)
    for pos in range(0, len(data), 40):
        start, length, raw_offset = struct.unpack_from("<III", data, pos + 12)
        if start <= rva < start + length:
            return raw_offset + rva - start, rva, min(size, start + length - rva)
    return None


def _primary_icons(read, children, location, group):
    """The first RT_GROUP_ICON identifies application art. Other groups can be document icons."""
    if group is None:
        return None
    first = next((value ^ DIRECTORY for _, value in children(group) if value & DIRECTORY), None)
    if first is None:
        return None
    blob = next((value for _, value in children(first) if not value & DIRECTORY), None)
    if blob is None:
        return None
    offset, size = location(blob)
    if not 20 <= size <= 6 + 64 * 14:
        return None
    data = read(offset, size)
    reserved, kind, count = struct.unpack_from("<3H", data)
    if reserved or kind != 1 or len(data) != 6 + count * 14:
        return None
    return {key for key, in struct.iter_unpack("<12xH", data[6:])}


def _items(fd, kind):
    resource = _resource(fd)
    if not resource:
        return
    base, rva, length = resource

    def read(start, count):
        if start < 0 or start + count > length:
            raise ValueError("outside resource section")
        return _read(fd, base + start, count)

    def location(entry):
        address, size = struct.unpack("<II", read(entry, 8))
        return address - rva, size

    def children(start):
        named, ids = struct.unpack("<HH", read(start + 12, 4))
        count = min(named + ids, 256)
        return struct.iter_unpack("<II", read(start + 16, count * 8))

    roots = {key: value ^ DIRECTORY for key, value in children(0) if value & DIRECTORY}
    root = roots.get(kind)
    if root is None:
        return
    icons = _primary_icons(read, children, location, roots.get(14)) if kind == 3 else None
    yielded = 0
    for identifier, value in children(root):
        if yielded >= 64:
            break
        if not value & DIRECTORY or icons and identifier not in icons:
            continue
        data = next((entry for _, entry in children(value ^ DIRECTORY) if not entry & DIRECTORY), None)
        if data is not None:
            yielded += 1
            yield read, *location(data)


@lru_cache(maxsize=256)
def _extract(path, identity, kind, decode):
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
            fd = stream.fileno()
            if file_identity(os.fstat(fd)) == identity:
                return decode(_items(fd, kind))
    except (OSError, ValueError, OverflowError, struct.error):
        return None  # Malformed resources must never block the actual app.


def extract(path, kind, decode):
    try:
        meta = os.stat(path, follow_symlinks=False)
    except OSError:
        return None
    if stat.S_ISREG(meta.st_mode):
        return _extract(path, file_identity(meta), kind, decode)


def _blocks(data, start, end):
    # All blocks start on a DWORD boundary. Values are bytes for binary
    # records, UTF-16 code units for text. Children occupy the remaining span.
    while start + 6 <= end:
        size, units, kind = struct.unpack_from("<HHH", data, start)
        stop = start + size
        if size < 8 or stop > end:
            break
        key = start + 6
        terminator = next((i for i in range(key, min(stop - 1, key + 256), 2) if data[i:i+2] == b"\0\0"), None)
        if terminator is not None:
            name = data[key:terminator].decode("utf-16le")
            value = (terminator + 5) & ~3
            after = value + units * (2 if kind else 1)
            if after <= stop:
                yield name, data[value:after], (after + 3) & ~3, stop
        start = (stop + 3) & ~3


def _description(resources):
    for read, offset, size in resources:
        if not 32 <= size <= 65535:
            continue
        data = read(offset, size)
        root = next(_blocks(data, 0, len(data)), None)
        if not root or root[0] != "VS_VERSION_INFO":
            return None
        for key, _, begin, end in _blocks(data, root[2], root[3]):
            if key != "StringFileInfo":
                continue
            for _, _, first, last in _blocks(data, begin, end):
                for name, value, _, _ in _blocks(data, first, last):
                    if name == "FileDescription" and 2 <= len(value) <= 1024:
                        title = value.decode("utf-16le").rstrip("\0").strip()
                        if 0 < len(title) <= 100 and title.replace("　", " ").isprintable():
                            return title
        break


def description(path):
    return extract(path, 16, _description) or ""
