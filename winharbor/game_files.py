"""Local DLL search directory for desktops that cannot create bind mounts.

Wine searches next to the main image before System32. Use an app-specific
view on C: with links to the original game and its assets. Keep this folder
between launches: a portable game might create a save beside its executable.
"""

import hashlib
import os
import shutil
import stat
import tempfile
from pathlib import Path

from . import components
from .common import Problem, inspect_file, private_dir
from .locations import shared_folder, windows_case_key

BIN_DIRS = {"bin", "bin32", "bin64", "x86", "x64", "win32", "win64", "binaries"}
SAVE_SUFFIXES = {".sav", ".save", ".srm", ".rpgsave", ".rmmzsave", ".dat", ".ini", ".cfg", ".settings"}
CONFLICT = "ゲーム用のフォルダーに別のファイルがあります。ファイルを保護するため起動を中止しました。"


def _sources(folder, base, executable, libraries):
    """Take only direct siblings, and never recurse through host links or the view itself."""
    if shared_folder(folder):
        # No need to enumerate unrelated downloads, including any DLLs there.
        return {windows_case_key(executable.name): executable} if executable.parent == folder else {}
    files = {}
    with os.scandir(folder) as entries:
        for entry in entries:
            path = Path(entry.path)
            name = windows_case_key(entry.name)
            # Only the verified Resolve bridge may shadow a bundled CUDA DLL.
            if (name == "NVCUDA.DLL" and name in libraries
                    and libraries[name][1] == components.CUDA_HASH and entry.name == "nvcuda.dll"):
                continue
            if name in libraries:
                raise Problem("ゲームに独自の DirectX ファイルが付属しています。"
                              "アプリ設定で「ゲーム用 DirectX」をオフにしてお試しください。")
            if entry.name.startswith(".") or base.is_relative_to(path) or entry.is_symlink():
                continue
            if not entry.is_file(follow_symlinks=False) and not entry.is_dir(follow_symlinks=False):
                continue
            if len(files) >= 8192:
                raise Problem("ゲームと同じ場所にファイルが多すぎます。ゲーム専用のフォルダーを使ってください。")
            if name in files:
                raise Problem("大文字と小文字だけが異なる名前のファイルがゲームのフォルダーにあります。")
            files[name] = path
    return files


def _copy_library(source, dest, expected):
    """A partial download or full disk must not leave a broken DLL for next launch."""
    with tempfile.NamedTemporaryFile(dir=dest.parent) as tmp:
        with source.open("rb") as inp:
            shutil.copyfileobj(inp, tmp)
        tmp.flush()
        components.verify_file(Path(tmp.name), expected)
        os.link(tmp.name, dest)  # Atomic and fails if another file has appeared.


def _private_save(item, source):
    # A game can atomically replace a save link with its own regular file.
    # Never infer that a directory, link or arbitrary game asset is a save.
    if not item.suffix.isascii() or item.suffix.lower() not in SAVE_SUFFIXES or not source.is_file():
        return False
    info = item.lstat()
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid()


def _populate(folder, target, base, executable, *, child=None, libraries=None):
    libraries = libraries or {}
    sources = _sources(folder, base, executable, libraries)
    if child:
        sources.pop(windows_case_key(child.name), None)
    private_saves = set()
    for item in target.iterdir():
        name = windows_case_key(item.name)
        if name in sources:
            source = sources[name]
            if item.name != source.name:
                raise Problem(CONFLICT)
            if item.is_symlink() and item.readlink() == source:
                continue
            if not _private_save(item, source):
                raise Problem(CONFLICT)
            private_saves.add(name)
        elif name in libraries:
            if item.name != libraries[name][0].name:
                raise Problem(CONFLICT)
            components.verify_file(item, libraries[name][1])
        elif item.is_symlink() and item.readlink() == folder / item.name and not os.path.lexists(folder / item.name):
            # A game update can retire an asset. A dangling link to that exact
            # missing source is harmless and may become valid on the next update.
            continue
        elif item.is_symlink() or item.suffix.lower() in {".dll", ".exe", ".com", ".asi"}:
            raise Problem(CONFLICT)
    if private_saves:
        print(f"[WinHarbor] セーブデータや設定の名前が重複しています。ゲーム用のフォルダー（{target}）を優先し、"
              f"元のフォルダー（{folder}）には書き戻しません。", flush=True)
    for name, source in sources.items():
        if name in private_saves:
            continue
        link = target / source.name
        if not link.is_symlink():
            link.symlink_to(source)
    for source, expected in libraries.values():
        dest = target / source.name
        if not dest.exists():
            _copy_library(source, dest, expected)


def executable(prefix, info, dlls):
    """Called while holding the same gate that protects Wine setup and launch."""
    path = Path(info.path)
    cuda = components.CUDA_HASH in dlls.values()
    base = private_dir(prefix / "drive_c" / ("WinHarbor Resolve" if cuda else "WinHarbor Games"))
    if path.is_relative_to(base):
        raise Problem("起動元としてゲーム本体のファイルを指定してください。")
    # Preserve layouts such as Game/bin/title.exe with ../data assets.
    root = path.parent
    while root.name.lower() in BIN_DIRS and len(root.parts) > 2 and len(path.parts) - len(root.parts) <= 4:
        root = root.parent
    identity = hashlib.sha256(os.fsencode(path) + b"\0" + info.arch.encode()).hexdigest()[:32]
    target = private_dir(base / identity)
    source = root
    for part in path.parent.relative_to(root).parts:
        child = source / part
        _populate(source, target, base, path, child=child)
        target = private_dir(target / part)
        source = child
    libraries = {windows_case_key(dll.name): (dll, checksum) for dll, checksum in dlls.items()
                 if (dll.parent.name == "x64") == (info.arch == "x64")}
    _populate(path.parent, target, base, path, libraries=libraries)
    alias = target / path.name
    if not alias.is_symlink() or alias.readlink() != path or inspect_file(alias) != info:
        raise Problem("ゲームの実行ファイルが変更されました。もう一度選択してください。")
    if not cuda:
        print("[WinHarbor] ゲーム専用のフォルダーに短いパス名を使用します。", flush=True)
    return "C:\\" + str(alias.relative_to(prefix / "drive_c")).replace("/", "\\")
