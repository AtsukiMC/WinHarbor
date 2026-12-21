"""Bounded discovery in the desktop's Downloads directory. No watcher, writes or execution."""

import os
import re
import stat
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from . import archives, documents, file_support
from .common import Problem, file_identity, inspect_file
from .locations import valid_component

# Restrict directory and ZIP inspection to recognizable distribution names.
# A name is a search hint, not evidence that the file came from the publisher.
_DISTRIBUTION = re.compile(
    r"^(?:sakura(?:-editor)?|サクラエディタ|npp|notepad(?:\+\+|[23])|terapad|emeditor|"
    r"hidemaru|秀丸エディタ|vscode|sublime[ _-]?text|sumatrapdf|qview|iview|vlc|7z)(?=$|[\d ._(-])",
    re.IGNORECASE)
_CHANGED = "ダウンロードしたファイルが変わりました。もう一度選んでください。"


def enabled(store):
    with store.transaction() as db:
        return store.preference(db, "suggest_downloads", "1") == "1"


def set_enabled(store, active):
    with store.transaction(write=True) as db:
        store.set_preference(db, "suggest_downloads", "1" if active else "0")
    if not active:
        _inspect.cache_clear()


def _identify(name):
    if item := file_support.product(name):
        return item, False
    setup = file_support.setup_product(name)
    return setup, bool(setup)


@dataclass(frozen=True)
class Download:
    path: Path
    identity: tuple
    product: file_support.Product
    member: str
    installer: bool

    @property
    def kind(self):
        if self.installer:
            return "インストーラー"
        return "ZIP" if self.member else "アプリ本体"

    def supports(self, selection):
        return all(documents.GROUPS.get(ext) in self.product.types for ext in selection.extensions)

    def check(self):
        try:
            if (self.path.resolve(strict=True) != self.path
                    or file_identity(self.path.lstat()) != self.identity):
                raise Problem(_CHANGED)
        except (OSError, RuntimeError) as exc:
            raise Problem(_CHANGED) from exc


@lru_cache(maxsize=32)
def _inspect(path, identity):
    if path.suffix.casefold() == ".zip":
        programs = archives.program_names(path, identity)
        matches = [(name, *_identify(name)) for name in programs]
        recognized = [item for item in matches if item[1] is not None]
        if len(recognized) != 1:
            return None
        member, product, installer = recognized[0]
        return Download(path, identity, product, member, installer)
    product, installer = _identify(path)
    if product and inspect_file(path).identity == identity:
        return Download(path, identity, product, "", installer)


def _recent(directory):
    """Visit at most one level of unpacked distributions and a fixed number of entries."""
    folders = [directory]
    files = []
    remaining = 4096
    while folders and remaining > 0:
        folder = folders.pop(0)
        try:
            if folder.resolve(strict=True) != folder:
                continue
            with os.scandir(folder) as entries:
                for entry in entries:
                    remaining -= 1
                    if remaining < 0:
                        break
                    name = entry.name
                    package = _DISTRIBUTION.match(name)
                    if not package and not name.casefold().endswith(".exe"):
                        continue
                    if not valid_component(name) or entry.is_symlink():
                        continue
                    path = Path(entry.path)
                    if package and folder == directory and len(folders) < 32 and entry.is_dir(follow_symlinks=False):
                        folders.append(path)
                        continue
                    if not (package and path.suffix.casefold() == ".zip" or _identify(name)[0]):
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_size:
                        files.append((info.st_mtime_ns, path, file_identity(info)))
        except (OSError, RuntimeError):
            continue  # Missing or inaccessible downloads must never hide installed programs.
    return sorted(files, reverse=True)[:12]


def find(directory, existing=()):
    """Use the XDG download location only. Setting it to HOME disables discovery."""
    if not directory:
        return []
    root = Path(directory)
    if not root.is_absolute() or root in (Path("/"), Path.home(), Path.home().resolve()):
        return []
    existing = {Path(path) for path in existing}
    available = {product for path in existing if (product := file_support.product(path)) and path.is_file()}
    results = []
    for _, path, identity in _recent(root):
        if path in existing:
            continue
        try:
            item = _inspect(path, identity)
        except (Problem, OSError, RuntimeError, UnicodeError):
            # Partial browser downloads and unsupported ZIPs remain available
            # through the normal file picker, which explains the actual error.
            continue
        if item and item.product not in available:
            results.append(item)
    return results
