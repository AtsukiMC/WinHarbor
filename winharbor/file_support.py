"""Suggestions for Open With. A suggestion never changes a shortcut or authorizes a launch."""

import re
from dataclasses import dataclass
from pathlib import Path

from . import documents, registry
from .common import Problem
from .environments import Environments
from .locations import windows_case_key


@dataclass(frozen=True)
class Product:
    title: str
    types: tuple[str, ...]


# Portable programs need not register anything with Windows. Keep these hints
# specific to GUI executables that take a filename, never to an entire folder.
_EDIT = ("text", "source", "data")
_PROGRAMS = {
    "sakura.exe": Product("サクラエディタ", _EDIT),
    "notepad++.exe": Product("Notepad++", _EDIT),
    "notepad2.exe": Product("Notepad2", _EDIT),
    "notepad3.exe": Product("Notepad3", _EDIT),
    "hidemaru.exe": Product("秀丸エディタ", _EDIT),
    "terapad.exe": Product("TeraPad", _EDIT),
    "emeditor.exe": Product("EmEditor", _EDIT),
    "code.exe": Product("Visual Studio Code", _EDIT),
    "sublime_text.exe": Product("Sublime Text", _EDIT),
    "sumatrapdf.exe": Product("SumatraPDF", ("pdf", "books")),
    "qview.exe": Product("qView", ("image",)),
    "i_view32.exe": Product("IrfanView", ("image",)),
    "i_view64.exe": Product("IrfanView", ("image",)),
    "vlc.exe": Product("VLC", ("video", "music")),
    "7zfm.exe": Product("7-Zip", ("archives",)),
    "swriter.exe": Product("LibreOffice Writer", ("word",)),
    "scalc.exe": Product("LibreOffice Calc", ("sheet",)),
    "simpress.exe": Product("LibreOffice Impress", ("slides",)),
}
_SUMATRA = re.compile(r"sumatrapdf-\d+(?:\.\d+){1,3}(?:-(?:32|64))?\.exe")
_SETUPS = (
    (re.compile(r"sakura_install[\d.-]+-x(?:86|64)(?: \(\d+\))?\.exe"), "sakura.exe"),
    (re.compile(r"npp\.[\d.]+installer(?:\.x64)?(?: \(\d+\))?\.exe"), "notepad++.exe"),
)


def product(path):
    name = Path(path).name
    if not name.isascii():
        return None
    name = name.lower()
    if _SUMATRA.fullmatch(name):
        name = "sumatrapdf.exe"
    return _PROGRAMS.get(name)


def setup_product(path):
    name = Path(path).name
    if not name.isascii():
        return None
    name = name.lower()
    for pattern, target in _SETUPS:
        if pattern.fullmatch(name):
            return _PROGRAMS[target]


def display_name(info):
    if item := product(info.path):
        return item.title
    if item := setup_product(info.path):
        return f"{item.title} セットアップ"
    return info.title


def suggested(path):
    item = product(path)
    return item.types if item else ()


def hints(store, paths, warnings):
    """Look up declarations in the owning environment, not a global registry.

    Keep the precise extensions for ranking. A declaration for .csv alone
    must not put a text editor at the top of the list for an Excel workbook.
    """
    result, declarations = {}, {}
    root = store.paths.prefixes
    for source in paths:
        path = Path(source)
        if not path.is_relative_to(root):
            continue
        parts = path.relative_to(root).parts
        if len(parts) < 3 or parts[1] != "drive_c":
            continue
        key = parts[0]
        if key not in declarations:
            declarations[key] = {}
            try:
                env = store.get("environments", key)
                if env["phase"] == "ready" and (prefix := Environments(store).prefix(env)):
                    declarations[key] = registry.file_types(prefix)
            except (OSError, Problem) as exc:
                warnings.append(f"対応するファイルの種類を一部確認できませんでした。{exc}")
        if (extensions := declarations[key].get(windows_case_key(path.name))) is not None:
            result[str(source)] = extensions
    return result


def matches(path, extensions, hints, *, infer=True):
    if not extensions:
        return False
    if path in hints:
        return extensions.issubset(hints[path])
    if not infer:
        return False
    kinds = suggested(path)
    return all(documents.GROUPS.get(ext) in kinds for ext in extensions)


def recommendation(path, hints):
    """Suggest one familiar category or a specific declared format."""
    if path not in hints:
        return next(iter(suggested(path)), None)
    for group, (_, types) in documents.TYPES.items():
        # Recommend a whole group only for its primary format (e.g. .txt).
        if next(iter(types.values()))[0] in hints[path]:
            return group
    # A CSV reader or a PNG utility may support only a secondary format.
    # Never infer the whole category (e.g. all spreadsheets) from that.
    return next((ext for ext in documents.EXACT_TYPES if ext in hints[path]), None)


def label(group):
    if group in documents.EXACT_TYPES:
        return documents.type_title(group)
    name, types = documents.TYPES[group]
    example = next(iter(types.values()))[0]
    return f"{name}（{example} など）"
