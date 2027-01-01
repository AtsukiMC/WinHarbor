"""Translate UI strings without changing identifiers, filenames or user data."""

import gettext
import os
import tempfile
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from importlib.resources import files
from pathlib import Path

LANGUAGES = ("auto", "ja", "en")
_source_messages = ContextVar("source_messages", default=False)


@contextmanager
def source_messages():
    """Preserve pre-localization values while constructing CLI JSON results."""
    token = _source_messages.set(True)
    try:
        yield
    finally:
        _source_messages.reset(token)


def _settings():
    from .common import xdg

    return xdg("XDG_CONFIG_HOME", ".config") / "winharbor" / "language"


def preference():
    try:
        path = _settings()
        if path.is_symlink() or not path.is_file():
            return "auto"
        with path.open(encoding="ascii") as stream:
            value = stream.read(16).strip()
    except (OSError, UnicodeError):
        return "auto"
    return value if value in LANGUAGES else "auto"


def save_language(value):
    from .common import Problem, private_dir

    if value not in LANGUAGES:
        raise ValueError(value)
    path = _settings()
    folder = private_dir(path.parent)
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise Problem(tr("言語の設定を保存できません。"))
    with tempfile.TemporaryDirectory(dir=folder) as staging:
        source = Path(staging) / "language"
        source.write_text(value + "\n", encoding="ascii")
        source.replace(path)


def language(env, choice="auto"):
    override = env.get("WINHARBOR_LANG")
    if override in ("ja", "en"):
        return override
    if choice in ("ja", "en"):
        return choice
    # LANGUAGE may be a colon-separated list. Keep the original Japanese
    # strings in the C locale for existing command-line scripts.
    locales = env.get("LANGUAGE") or next(
        (env[key] for key in ("LC_ALL", "LC_MESSAGES", "LANG") if env.get(key)), "C"
    )
    for tag in locales.split(":"):
        code = tag.split(".")[0].split("@")[0].replace("-", "_").split("_")[0].lower()
        if code in ("c", "posix", "ja"):
            return "ja"
        if code == "en":
            return "en"
    return "en"


@lru_cache(maxsize=1)
def catalog():
    if language(os.environ, preference()) == "ja":
        return gettext.NullTranslations()
    resource = files("winharbor").joinpath("locale", "en", "LC_MESSAGES", "winharbor.mo")
    if not resource.is_file():
        # Source trees don't contain compiled translations. See po/README.md.
        return gettext.NullTranslations()
    with resource.open("rb") as stream:
        return gettext.GNUTranslations(stream)


def mark(message):
    """Mark a module-level label for gettext without choosing a language yet."""
    return message


def translate_marked(message):
    """Translate a marked label when the output context (UI or CLI JSON) is known."""
    return message if _source_messages.get() else catalog().gettext(message)


def _localized(message, values):
    translated = catalog().gettext(message)
    return translated.format(*values) if values else translated


class _SourceMessage(str):
    """Keep the JSON string intact, but retain its template if it reaches stderr."""

    def __new__(cls, message, values=()):
        text = super().__new__(cls, message.format(*values) if values else message)
        text.template = message
        text.values = values
        return text

    def localized(self):
        values = tuple(v.localized() if isinstance(v, _SourceMessage) else v for v in self.values)
        return _localized(self.template, values)


class _CompositeMessage(str):
    """Preserve per-part localization when assembling marked messages with literal items."""

    def __new__(cls, parts):
        text = super().__new__(cls, "".join(parts))
        text.parts = tuple(parts)
        return text

    def localized(self):
        return "".join(part.localized() if isinstance(part, (_SourceMessage, _CompositeMessage)) else part
                       for part in self.parts)


def join_messages(prefix, separator, items):
    """Combine a prefix, separator, and items without losing stderr localization."""
    items = tuple(items)
    if _source_messages.get():
        parts = [prefix]
        for index, item in enumerate(items):
            if index:
                parts.append(separator)
            parts.append(item)
        return _CompositeMessage(parts)
    return prefix + separator.join(items)


def error_text(exc):
    """Render only marked messages after leaving the JSON context, never arbitrary user text."""
    if len(exc.args) == 1 and isinstance(exc.args[0], (_SourceMessage, _CompositeMessage)):
        return exc.args[0].localized()
    return str(exc)


def tr(message, *values):
    if _source_messages.get():
        return _SourceMessage(message, values)
    return _localized(message, values)
