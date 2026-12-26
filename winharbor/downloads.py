"""Bounded discovery in the desktop's Downloads directory. No watcher, writes or execution."""

import os
import re
import stat
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from . import archives, diagnostics, documents, file_support, start_menu
from .common import Problem, file_identity, inspect_file
from .locations import valid_component

# Inspect only distribution-like folders and archives. A Windows or portable
# build marker works for new apps without adding their names to a catalogue.
_BUILD = re.compile(
    r"(?:^|[ ._(-])(?:win(?:dows)?[ ._-]?(?:32|64|x86|x64|amd64)|portable)(?=$|[ ._()-])",
    re.IGNORECASE | re.ASCII)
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
        extensions = selection.extensions
        return bool(extensions) and all(documents.GROUPS.get(ext) in self.product.types for ext in extensions)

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
        # A known filename is not a reason to pick it over a second app.
        # Exclude updater subdirectories before counting candidates.
        candidates = [name for name in programs if not any(
            start_menu.auxiliary(part) for part in Path(name).parts)]
        if len(candidates) != 1:
            return None
        member, = candidates
        product, installer = _identify(member)
        if not product:
            if not _BUILD.search(path.stem):
                return None
            product = file_support.Product(Path(member).stem, ())
            installer = bool(diagnostics.INSTALLER.search(Path(member).stem))
        return Download(path, identity, product, member, installer)
    info = inspect_file(path)
    if info.identity != identity or info.path != str(path) or info.wine_builtin:
        return None
    kind = diagnostics.kind(info)
    if kind in ("exe", "setup"):
        product = _identify(path)[0] or file_support.Product(info.title, ())
        return Download(path, identity, product, "", kind == "setup")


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
                    package = _DISTRIBUTION.match(name) or _BUILD.search(name)
                    executable = name.lower().endswith(".exe") and not start_menu.auxiliary(name)
                    if name.startswith(".") or not (package or executable):
                        continue
                    if not valid_component(name) or entry.is_symlink():
                        continue
                    path = Path(entry.path)
                    if package and folder == directory and len(folders) < 32 and entry.is_dir(follow_symlinks=False):
                        folders.append(path)
                        continue
                    if not (package and path.suffix.casefold() == ".zip" or executable):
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
