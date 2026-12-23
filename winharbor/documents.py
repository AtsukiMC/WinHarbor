"""Explicit document associations. Each selected path is one Windows argument."""

from dataclasses import dataclass, replace
from pathlib import Path
from string import ascii_lowercase, ascii_uppercase

from .common import Problem
from .i18n import tr
from .locations import document, valid_component

# Keep file types explicit. Never register a generic opener for programs,
# shell commands, shortcuts, URL schemes, or arbitrary binary files.
TYPES = {
    "text": (tr("テキストと Markdown"), {
        "text/plain": (".txt", ".log"),
        "text/markdown": (".md", ".markdown"),
    }),
    "pdf": ("PDF", {"application/pdf": (".pdf",)}),
    "image": (tr("画像"), {
        "image/jpeg": (".jpg", ".jpeg"),
        "image/png": (".png",),
        "image/webp": (".webp",),
        "image/bmp": (".bmp",),
        "image/gif": (".gif",),
        "image/tiff": (".tif", ".tiff"),
    }),
    "word": (tr("ワープロ文書"), {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document": (".docx",),
        "application/vnd.oasis.opendocument.text": (".odt",),
        "application/msword": (".doc",),
        "application/rtf": (".rtf",),
    }),
    "sheet": (tr("表計算と CSV"), {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": (".xlsx",),
        "application/vnd.oasis.opendocument.spreadsheet": (".ods",),
        "application/vnd.ms-excel": (".xls",),
        "text/csv": (".csv",),
    }),
    "slides": (tr("プレゼンテーション"), {
        "application/vnd.openxmlformats-officedocument.presentationml.presentation": (".pptx",),
        "application/vnd.oasis.opendocument.presentation": (".odp",),
    }),
    "data": (tr("データと設定ファイル"), {
        "application/json": (".json",),
        "application/xml": (".xml",),
        "application/yaml": (".yaml", ".yml"),
        "application/toml": (".toml",),
        "text/tab-separated-values": (".tsv",),
    }),
    "source": (tr("ソースコード"), {
        "text/x-csrc": (".c",),
        "text/x-chdr": (".h",),
        "text/x-c++src": (".cpp", ".cxx", ".cc"),
        "text/x-c++hdr": (".hpp", ".hxx", ".hh"),
        "text/x-java": (".java",),
        "text/rust": (".rs",),
        "text/x-go": (".go",),
        "text/css": (".css",),
    }),
    "art": (tr("イラストとデザイン"), {
        "image/svg+xml": (".svg",),
        "image/vnd.adobe.photoshop": (".psd",),
        "image/x-xcf": (".xcf",),
        "image/openraster": (".ora",),
        "application/x-krita": (".kra",),
        "image/vnd.microsoft.icon": (".ico",),
    }),
    "books": (tr("電子書籍とコミック"), {
        "application/epub+zip": (".epub",),
        "application/vnd.comicbook+zip": (".cbz",),
        "application/vnd.comicbook-rar": (".cbr",),
        "application/x-mobipocket-ebook": (".mobi",),
        "image/vnd.djvu": (".djvu", ".djv"),
    }),
    "archives": (tr("圧縮ファイル"), {
        "application/zip": (".zip",),
        "application/x-7z-compressed": (".7z",),
        "application/vnd.rar": (".rar",),
        "application/x-tar": (".tar",),
        "application/gzip": (".gz",),
        "application/x-xz": (".xz",),
        "application/x-bzip": (".bz2",),
        "application/x-bzip2": (".bz2",),
        "application/x-compressed-tar": (".tar.gz", ".tgz"),
        "application/x-xz-compressed-tar": (".tar.xz",),
        "application/x-bzip-compressed-tar": (".tar.bz2",),
        "application/x-bzip2-compressed-tar": (".tar.bz2",),
    }),
    "music": (tr("音楽と音声"), {
        "audio/mpeg": (".mp3",),
        "audio/flac": (".flac",),
        "audio/x-wav": (".wav",),
        "audio/vnd.wave": (".wav",),
        "audio/ogg": (".ogg", ".oga", ".opus"),
        "audio/x-opus+ogg": (".opus",),
        "audio/mp4": (".m4a",),
        "audio/aac": (".aac",),
    }),
    "video": (tr("動画"), {
        "video/mp4": (".mp4", ".m4v"),
        "video/webm": (".webm",),
        "video/x-matroska": (".mkv",),
        "video/quicktime": (".mov",),
        "video/x-msvideo": (".avi",),
        "video/vnd.avi": (".avi",),
        "video/mpeg": (".mpeg", ".mpg"),
        "video/ogg": (".ogv",),
    }),
}
GROUPS = {suffix: group for group, (_, types) in TYPES.items()
          for extensions in types.values() for suffix in extensions}
OPTIONS = {"none": tr("追加しない"), **{key: title for key, (title, _) in TYPES.items()}}


# Opening a document first grants a narrower permission than selecting a
# category in Settings. Only these reviewed mappings can reach a desktop file.
# Multiple extensions can be indistinguishable to a Linux file manager.
EXACT_TYPES = {
    suffix: tuple(mime for mime, extensions in TYPES[key][1].items() if suffix in extensions)
    for suffix, key in GROUPS.items()
}
EXACT_TYPES.update({
    ".log": ("text/x-log",),
    ".rst": ("text/x-rst",),
    ".avif": ("image/avif",),
    ".heic": ("image/heif",),
    ".heif": ("image/heif",),
    ".wmf": ("image/wmf",),
    ".emf": ("image/emf",),
    ".eps": ("image/x-eps",),
    ".ai": ("application/illustrator",),
    ".dwg": ("image/vnd.dwg",),
    ".dxf": ("image/vnd.dxf",),
    ".stl": ("model/stl",),
    ".odg": ("application/vnd.oasis.opendocument.graphics",),
    ".gpx": ("application/gpx+xml",),
    ".kml": ("application/vnd.google-earth.kml+xml",),
    ".vsd": ("application/vnd.visio",),
    ".vsdx": ("application/vnd.ms-visio.drawing.main+xml",),
    ".dbf": ("application/vnd.dbf",),
    ".aiff": ("audio/x-aiff",),
})
# Never infer an arbitrary MIME string from a filename, an installer or a
# registry command. A file outside the list may still be opened interactively.
BLOCKED = frozenset({
    ".exe", ".com", ".msi", ".msp", ".mst", ".msix", ".appx", ".msixbundle", ".appxbundle",
    ".appinstaller", ".scr", ".cpl", ".dll", ".sys", ".ocx", ".drv", ".pif", ".hta",
    ".lnk", ".url", ".website", ".desktop", ".service", ".bat", ".cmd", ".vbs", ".vbe",
    ".wsf", ".wsh", ".js", ".jse", ".ps1", ".psm1", ".reg", ".inf", ".scf",
    ".chm", ".jar", ".run", ".appimage", ".sh", ".bash", ".zsh", ".fish", ".py",
    ".pyw", ".pl", ".rb", ".so", ".deb", ".rpm",
})
_COMPOUND = tuple(key for key in EXACT_TYPES if key.count(".") > 1)
_ASCII_LOWER = str.maketrans(ascii_uppercase, ascii_lowercase)


def extension(path):
    # Shortcuts grant access to ASCII suffixes only. A lookalike suffix
    # must not inherit that grant, but keep blocking script lookalikes.
    name = Path(path).name.translate(_ASCII_LOWER)
    suffix = next((ext for ext in _COMPOUND if name.endswith(ext)), Path(name).suffix)
    folded = suffix.casefold()
    return folded if folded in BLOCKED else suffix


def category(path):
    return GROUPS.get(extension(path))


def type_title(key):
    if key in TYPES:
        return TYPES[key][0]
    return " / ".join(ext for ext, mimes in EXACT_TYPES.items() if mimes == EXACT_TYPES[key])


def covers(granted, key):
    """A category covers its formats. A single format never grants a category."""
    return (key in granted or GROUPS.get(key) in granted
            or key in EXACT_TYPES and any(EXACT_TYPES.get(other) == EXACT_TYPES[key] for other in granted))


def groups(value):
    """A single group keeps the original receipt format. Never accept arbitrary MIME strings."""
    if value == "none":
        return ()
    if not isinstance(value, str) or len(value) > 1024:
        raise Problem(tr("ファイルの種類を選択してください。"))
    keys = value.split(",")
    if any(key not in TYPES and key not in EXACT_TYPES for key in keys) or len(set(keys)) != len(keys):
        raise Problem(tr("ファイルの種類が不正か、重複しています。"))
    selected = [key for key in TYPES if key in keys]
    for ext in EXACT_TYPES:
        if ext in keys and not covers(selected, ext):
            selected.append(ext)
    return tuple(selected)


def mime_types(group):
    selected = groups(group)
    if not selected:
        raise Problem(tr("メニューに表示するファイルの種類を選択してください。"))
    mimes = dict.fromkeys(mime for key in selected
                          for mime in (TYPES[key][1] if key in TYPES else EXACT_TYPES[key]))
    return "".join(mime + ";" for mime in mimes)


def paths(selection):
    if isinstance(selection, (str, Path)):
        return (selection,)
    if not isinstance(selection, (list, tuple)) or not 1 <= len(selection) <= 64:
        raise Problem(tr("ファイルは一度に 1～64 件まで選択できます。"))
    return tuple(selection)


def selected_file(group, path):
    return selected_files(group, [path], multiple=False)[0]


def selected_files(group, selection, *, multiple):
    return [item["path"] for item in Selection.authorized(group, selection, multiple=multiple).files]


@dataclass(frozen=True)
class Selection:
    """Keep the selected files in memory, including while a setup wizard is running."""

    files: tuple[dict, ...]
    precise: bool = False
    folder: bool = False

    @classmethod
    def capture(cls, selection, *, precise=False, allow_folder=False):
        files = []
        selected = paths(selection)
        for path in selected:
            source = Path(path)
            item = document(source)
            target = Path(item["path"])
            if allow_folder and len(selected) == 1 and target.is_dir():
                return cls((item,), precise=True, folder=True)
            # A Linux parent such as "Drafts: 2026" may be the root of P:\.
            # Validate the visible directories once the app's drive is known.
            if (extension(source) in BLOCKED or extension(target) in BLOCKED or not target.is_file()
                    or not valid_component(target.name) or not str(target).replace("　", " ").isprintable()):
                raise Problem(tr("文書、画像などのファイルを選んでください。実行ファイルやフォルダーは指定できません。"))
            if extension(source) != extension(target):
                raise Problem(tr("リンク先とファイルの種類が違います。元のファイルを選んでください。"))
            files.append(item)
        return cls(tuple(files), precise)

    @classmethod
    def authorized(cls, group, selection, *, multiple):
        """Recheck the shortcut's scope before looking up an application to launch."""
        allowed = groups(group)
        if not allowed:
            raise Problem(tr("このアプリにファイルを渡す設定が解除されています。"))
        files = paths(selection)
        if not multiple and len(files) != 1:
            raise Problem(tr("このアプリにはファイルを 1 件ずつ渡してください。"))
        result = cls.capture(files, precise=True)
        if not all(covers(allowed, ext) for ext in result.extensions):
            names = "、".join(type_title(key) for key in allowed)
            raise Problem(tr("このアプリには「{0}」のファイルを指定してください。", names))
        return result

    def by_format(self):
        return self if self.precise else replace(self, precise=True)

    @property
    def extensions(self):
        return set() if self.folder else {extension(item["path"]) for item in self.files}

    @property
    def groups(self):
        extensions = self.extensions
        if not extensions or not extensions.issubset(EXACT_TYPES):
            return ""
        if self.precise or not extensions.issubset(GROUPS):
            return ",".join(groups(",".join(extensions)))
        kinds = {GROUPS[ext] for ext in extensions}
        return ",".join(key for key in TYPES if key in kinds)

    @property
    def title(self):
        if len(self.files) > 1:
            return tr("{0} 件のファイル", len(self.files))
        path = Path(self.files[0]["path"])
        return path.name or str(path)

    def checked_paths(self):
        selected = [item["path"] for item in self.files]
        if any(document(path) != item for path, item in zip(selected, self.files)):
            raise Problem(tr("選択したファイルが変わりました。もう一度選択してください。"))
        return selected
