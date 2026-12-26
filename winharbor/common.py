"""Paths, file identity and validation shared by all front ends."""

import fcntl
import hashlib
import json
import os
import re
import stat
import struct
import unicodedata
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .i18n import tr


class Problem(Exception):
    """An actionable error, safe to report in either front end."""


# UI search only. Never use normalized display text as a path or identity.
_KATAKANA = str.maketrans({code: code - 0x60 for code in range(ord("ァ"), ord("ヶ") + 1)})


def search_key(value):
    """Match kana, character widths and case without changing the stored name."""
    return unicodedata.normalize("NFKC", value).strip().casefold().translate(_KATAKANA)


def unprivileged():
    if 0 in (os.getuid(), os.geteuid()) or os.getuid() != os.geteuid():
        raise Problem(tr("root または権限を変更した状態では実行できません。一般ユーザーで起動してください。"))


def xdg(variable, default):
    value = Path(os.getenv(variable, ""))
    return value if value.is_absolute() else Path.home() / default


def private_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise Problem(tr("本人だけが読み書きできる専用ディレクトリが必要です（権限 700）: {0}", path))
    return path.resolve(strict=True)


@dataclass(frozen=True)
class Paths:
    data: Path
    logs: Path
    locks: Path
    prefixes: Path

    @classmethod
    def current(cls):
        data = private_dir(xdg("XDG_DATA_HOME", ".local/share") / "winharbor")
        state = private_dir(xdg("XDG_STATE_HOME", ".local/state") / "winharbor")
        return cls(data, private_dir(state / "logs"), private_dir(data / "locks"),
                   private_dir(data / "prefixes"))

    def prefix(self, key):
        return self.prefixes / checked_id(key)

    def log(self, key):
        return self.logs / (checked_id(key) + ".log")


def identifier():
    return uuid.uuid4().hex


def checked_id(key):
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{32}", key):
        raise Problem(tr("管理用の ID が不正です。"))
    return key


def label(value):
    value = value.strip()
    if not value or len(value) > 120 or not value.replace("　", " ").isprintable():
        raise Problem(tr("名前を 1～120 文字で入力してください。制御文字は使えません。"))
    if re.fullmatch("[a-f0-9]{32}", value):
        raise Problem(tr("管理用 ID と区別できる名前を入力してください。"))
    return value


def arguments(values):
    if (not isinstance(values, (tuple, list))
            or any(not isinstance(v, str) or re.search(r"[\0\ud800-\udfff]", v) for v in values)
            or sum(len(v.encode("utf-16le")) + 2 for v in values) > 64000):
        raise Problem(tr("引数には NUL や不正な文字を含まない文字列の配列（合計約 32000 文字以内）を指定してください。"))
    return list(values)


def parse_arguments(value):
    try:
        return arguments(json.loads(value))
    except (json.JSONDecodeError, RecursionError) as exc:
        raise Problem(tr("起動引数は文字列の JSON 配列で入力してください。")) from exc


def _resolve(value):
    try:
        return Path(value).expanduser().resolve(strict=True)
    except RuntimeError as exc:
        raise Problem(tr("パスを解決できません: {0}", value)) from exc


def working_directory(value):
    if not value:
        return ""
    location = _resolve(value)
    if not location.is_dir() or not os.access(location, os.X_OK):
        raise Problem(tr("作業フォルダーを開けません: {0}", location))
    return str(location)


@contextmanager
def locked(path, *, shared=False, wait=False, create=True):
    """Use stable, private files. Never unlink lock files when releasing them."""
    flags = os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
    fd = os.open(path, flags | (os.O_CREAT if create else 0), 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Problem(tr("通常ファイルではありません: {0}", path))
        op = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
        fcntl.flock(fd, op if wait else op | fcntl.LOCK_NB)
        yield fd
    finally:
        # Close only: a spawned supervisor can still own this open file description.
        os.close(fd)


@dataclass(frozen=True)
class FileInfo:
    path: str
    kind: str
    arch: str
    identity: tuple
    wine_builtin: bool = False
    gui: bool = False

    @property
    def title(self):
        title = Path(self.path).stem[:100].strip() or tr("Windows アプリ")
        return "アプリ " + title if re.fullmatch("[a-f0-9]{32}", title) else title

    @property
    def detail(self):
        return {"x86": "32 bit", "x64": "64 bit", "msi": "MSI"}[self.arch]


def _pe_header(f, header, length):
    if len(header) < 64 or not header.startswith(b"MZ"):
        raise Problem(tr("Windows 実行ファイルの MZ ヘッダーがありません。"))
    offset, = struct.unpack_from("<I", header, 60)
    if offset < 64 or offset + 26 > length:
        raise Problem(tr("PE ヘッダーの位置が不正です。"))
    f.seek(offset)
    # Subsystem is at byte 68 in both PE32 and PE32+ optional headers.
    pe = f.read(24 + 70)
    if len(pe) != 24 + 70 or pe[:4] != b"PE\0\0":
        raise Problem(tr("Win32 / Win64 の PE ファイルではありません。"))
    machine, count, _, _, _, size, flags, magic = struct.unpack_from("<HHIIIHHH", pe, 4)
    if not flags & 2 or flags & 0x2000:
        raise Problem(tr("DLL や実行属性のない PE は直接起動できません。"))
    if not 1 <= count <= 96 or size < 96 or offset + 24 + size + count * 40 > length:
        raise Problem(tr("PE のセクション情報が不正です。"))
    subsystem, = struct.unpack_from("<H", pe, 24 + 68)
    if (machine, magic) == (0x14C, 0x10B):
        return "x86", subsystem
    if (machine, magic) == (0x8664, 0x20B):
        return "x64", subsystem
    raise Problem(tr("この CPU 形式には対応していません（PE Machine 0x{0:04x}）。", machine))


def pe_arch(f, header, length):
    return _pe_header(f, header, length)[0]


def _msi(f, header, length):
    # Distinguish an MSI database from other OLE documents, patches and transforms.
    if len(header) < 512 or header[:8] != bytes.fromhex("d0cf11e0a1b11ae1"):
        raise Problem(tr("Windows Installer の複合ファイルヘッダーがありません。"))
    major, order, shift = struct.unpack_from("<HHH", header, 26)
    if order != 0xFFFE or (major, shift) not in ((3, 9), (4, 12)):
        raise Problem(tr("MSI のセクター設定が不正です。"))
    first, = struct.unpack_from("<I", header, 48)
    offset = (first + 1) << shift
    if offset + (1 << shift) > length:
        raise Problem(tr("MSI のディレクトリが破損しています。"))
    f.seek(offset)
    entry = f.read(128)
    package = uuid.UUID("000c1084-0000-0000-c000-000000000046").bytes_le
    if len(entry) != 128 or entry[66] != 5 or entry[80:96] != package:
        raise Problem(tr("Windows Installer のインストール用データベースではありません。"))
    return "msi"


def file_identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def inspect_file(filename):
    path = _resolve(filename)
    suffix = path.suffix.lower()
    if suffix not in (".exe", ".msi"):
        raise Problem(tr("ローカルの .exe または .msi を選択してください。"))
    if not str(path).replace("　", " ").isprintable() or "\\" in str(path):
        raise Problem(tr("制御文字やバックスラッシュを含まないファイルパスを指定してください。"))
    if not path.is_file():
        raise Problem(tr("通常ファイルではありません: {0}", path))
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise Problem(tr("通常ファイルを選択してください。"))
        header = f.read(512)
        if suffix == ".exe":
            arch, subsystem = _pe_header(f, header, info.st_size)
        else:
            arch, subsystem = _msi(f, header, info.st_size), None
    # A presentation hint only. Never use the DOS stub to establish trust.
    builtin = suffix == ".exe" and header.startswith((b"Wine builtin DLL\0", b"Wine placeholder DLL\0"), 64)
    return FileInfo(str(path), suffix[1:], arch, file_identity(info), builtin, gui=subsystem == 2)


def digest(info):
    with os.fdopen(os.open(info.path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as f:
        if file_identity(os.fstat(f.fileno())) != info.identity:
            raise Problem(tr("確認中にファイルが変更されました。もう一度選択してください。"))
        value = hashlib.file_digest(f, "sha256").hexdigest()
    if inspect_file(info.path) != info:
        raise Problem(tr("確認中にファイルが変更されました。もう一度選択してください。"))
    return value
