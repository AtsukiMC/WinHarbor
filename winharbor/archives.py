"""Inspect portable ZIPs without running their contents or writing to C:."""

import hashlib
import io
import os
import stat
import struct
import zipfile
import zlib
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from .common import Problem, file_identity, pe_arch
from .locations import valid_component, windows_case_key
from .start_menu import auxiliary

MAX_COMPRESSED = 2 * 1024**3
MAX_EXPANDED = 4 * 1024**3
MAX_ENTRIES = 20_000
MAX_DIRECTORY = 8 * 1024**2
MAX_PROGRAMS = 128
_HEADER = 128 * 1024
_END = struct.Struct("<4s4H2LH")
_CHANGED = "確認中に ZIP が変更されました。もう一度選択してください。"


@dataclass(frozen=True)
class Candidate:
    path: str
    arch: str


@dataclass(frozen=True)
class Archive:
    path: Path
    identity: tuple
    expanded: int
    executables: tuple[Candidate, ...]

    def details(self):
        return {"name": self.path.name, "expanded": self.expanded,
                "executables": [asdict(item) for item in self.executables]}

    def select(self, member=None):
        if not self.executables:
            raise Problem("この ZIP に起動できる Windows アプリが見つかりません。")
        if member is None:
            if len(self.executables) == 1:
                return self.executables[0]
            raise Problem("候補が複数あります。portable info で確認し、--exe でアプリ本体を指定してください。")
        for item in self.executables:
            if item.path == member:
                return item
        raise Problem("選択された実行ファイルは ZIP 内の候補にありません。")


def _directory_encoding(stream, size, *, discovery=False):
    # ZipFile reads and materializes the entire central directory on construction.
    # Limit it first, including the actual number of entries, even for a forged count.
    if size > MAX_COMPRESSED:
        raise Problem("2 GiB を超える ZIP は展開できません。")
    # Include space for a ZIP64 locator even with a full 65535-byte comment.
    start = max(0, size - _END.size - 65535 - 20)
    stream.seek(start)
    tail = stream.read(size - start)
    pos = tail.rfind(b"PK\x05\x06")
    if pos < 0 or pos + _END.size > len(tail):
        raise Problem("ZIP の末尾を読み取れません。ダウンロードが完了しているか確認してください。")
    _, disk, first, count, total, length, offset, comment = _END.unpack_from(tail, pos)
    if (disk or first or count != total or offset + length != start + pos
            or pos >= 20 and tail[pos - 20:pos - 16] == b"PK\x06\x07"
            or pos + _END.size + comment != len(tail)):
        raise Problem("分割 ZIP、ZIP64、自己解凍形式、または破損した ZIP は開けません。")
    if total > MAX_ENTRIES or length > MAX_DIRECTORY:
        raise Problem("ZIP のファイル一覧が大きすぎます。")
    if discovery and (total > 2048 or length > 512 * 1024):
        raise Problem("大きな ZIP は自動で検索できません。ファイルを直接選んでください。")
    stream.seek(offset)
    directory = stream.read(length)
    cursor = 0
    unmarked = []
    for _ in range(total):
        if directory[cursor:cursor + 4] != b"PK\x01\x02":
            raise Problem("ZIP のファイル一覧を読み取れません。")
        flags, = struct.unpack_from("<H", directory, cursor + 8)
        name_size, extra, note = struct.unpack_from("<HHH", directory, cursor + 28)
        cursor += 46
        if not flags & 0x800:
            name = directory[cursor:cursor + name_size]
            if not name.isascii():
                unmarked.append(name)
        cursor += name_size + extra + note
    if cursor != length or len(directory) != length:
        raise Problem("ZIP のファイル一覧の件数が一致しません。")
    # Choose one encoding for the whole archive. Guessing per file could
    # split a program and its resources across differently named folders.
    # zipfile always decodes explicitly marked names as UTF-8.
    for encoding in ("utf-8", "cp932"):
        try:
            for name in unmarked:
                name.decode(encoding)
            return encoding
        except UnicodeDecodeError:
            continue
    return "cp437"


@contextmanager
def _source(path, expected=None, *, discovery=False):
    if path.suffix.lower() != ".zip" or not path.is_file():
        raise Problem("このパソコンにある .zip ファイルを選んでください。")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
        info = os.fstat(stream.fileno())
        identity = file_identity(info)
        if not stat.S_ISREG(info.st_mode) or (expected and identity != expected):
            raise Problem(_CHANGED)
        try:
            encoding = _directory_encoding(stream, info.st_size, discovery=discovery)
            with zipfile.ZipFile(stream, metadata_encoding=encoding) as archive:
                yield stream, archive, identity
        except (zipfile.BadZipFile, UnicodeError, NotImplementedError, zlib.error,
                struct.error, EOFError, ValueError) as exc:
            raise Problem("ZIP を読み取れません。ファイルの破損や圧縮形式を確認してください。") from exc
        if file_identity(os.fstat(stream.fileno())) != identity or file_identity(path.stat()) != identity:
            raise Problem(_CHANGED)


def _name(item):
    name = item.filename.replace("\\", "/")
    directory = name.endswith("/")
    path = name.removesuffix("/")
    parts = path.split("/")
    if (item.orig_filename != item.filename or len(parts) > 32 or len(path.encode()) > 2048
            or any(not valid_component(p) or len(p.encode()) > 255 for p in parts)):
        raise Problem("ZIP に Windows で安全に展開できないパスがあります。")
    kind = stat.S_IFMT(item.external_attr >> 16)
    if (kind not in (0, stat.S_IFDIR if directory else stat.S_IFREG)
            or item.external_attr & 0x400 or directory and item.file_size):
        raise Problem("リンクや特殊ファイルを含む ZIP は展開できません。")
    if item.flag_bits & (1 | 0x20 | 0x40) or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise Problem("暗号化されていない通常の ZIP（保存または Deflate）を選んでください。")
    if parts[-1].casefold() in {"appxmanifest.xml", "appxbundlemanifest.xml"}:
        raise Problem("Windows のアプリパッケージは ZIP として追加できません。")
    return path, directory


def _entries(archive):
    seen, folders, files = set(), {}, set()
    expanded = 0
    for item in archive.infolist():
        path, directory = _name(item)
        key = windows_case_key(path)
        parents = path.split("/")
        # Even implicit parents must have an unambiguous spelling on Linux and Wine.
        for depth in range(1, len(parents) + int(directory)):
            parent = "/".join(parents[:depth])
            folded = windows_case_key(parent)
            if folded in files or folders.setdefault(folded, parent) != parent:
                raise Problem("ZIP 内に同じ名前のファイルやフォルダーがあります。")
        if key in seen or not directory and key in folders:
            raise Problem("ZIP 内に同じ名前のファイルやフォルダーがあります。")
        seen.add(key)
        if not directory:
            files.add(key)
            expanded += item.file_size
            if expanded > MAX_EXPANDED:
                raise Problem("展開後に 4 GiB を超える ZIP は追加できません。")
        # A single deep entry can cause many implicit directories to be created.
        if len(files) + len(folders) > MAX_ENTRIES:
            raise Problem("ZIP 内のファイルとフォルダーが多すぎます。")
        yield item, path, directory


def _program(archive, item, path):
    with archive.open(item) as source:
        header = source.read(_HEADER)
    try:
        arch = pe_arch(io.BytesIO(header), header, item.file_size)
    except Problem:
        return None
    return Candidate(path, arch)


def program_names(path, identity):
    """Only read the directory while suggesting downloads. Never inflate any members."""
    with _source(path, identity, discovery=True) as (_, archive, _):
        return tuple(name for _, name, directory in _entries(archive)
                     if not directory and name.lower().endswith(".exe"))


def preview(filename, *, expected=None):
    try:
        path = Path(filename).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise Problem("ZIP の保存場所を確認できません。") from exc
    if expected is not None and path != Path(filename):
        raise Problem(_CHANGED)
    with _source(path, expected) as (_, archive, identity):
        programs = []
        expanded = count = 0
        for item, name, directory in _entries(archive):
            expanded += item.file_size
            if directory or not name.lower().endswith(".exe"):
                continue
            count += 1
            if count > MAX_PROGRAMS:
                raise Problem("ZIP 内の実行ファイルが多すぎます。")
            if candidate := _program(archive, item, name):
                programs.append(candidate)
    programs.sort(key=lambda p: (auxiliary(p.path), p.path.count("/"), len(p.path), p.path.casefold()))
    return Archive(path, identity, expanded, tuple(programs))


def extract(source, stage, progress):
    """Stream only into a new private staging tree. ZipExtFile checks the CRC at EOF."""
    written = 0
    previous = -1
    with _source(source.path, source.identity) as (stream, archive, _):
        stream.seek(0)
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        for item, name, directory in _entries(archive):
            destination = stage / name
            if directory:
                destination.mkdir(parents=True, exist_ok=True)
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as entry, destination.open("xb") as target:
                while chunk := entry.read(1024 * 1024):
                    written += len(chunk)
                    if written > source.expanded:
                        raise Problem(_CHANGED)
                    target.write(chunk)
                    percent = written * 100 // source.expanded
                    if percent != previous:
                        progress(f"アプリを展開中… {percent}%")
                        previous = percent
                if target.tell() != item.file_size:
                    raise Problem("ZIP 内のファイルサイズが一致しません。")
    if written != source.expanded:
        raise Problem(_CHANGED)
    return checksum
