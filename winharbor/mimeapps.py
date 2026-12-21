"""Small, reversible edit of a single user default. Preserve comments and other keys."""

import hashlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from .common import Problem, xdg

SECTION = "[Default Applications]"


@dataclass(frozen=True)
class Preference:
    path: Path
    content: str
    mode: int
    exists: bool
    key: str
    section: int | None
    line: int | None

    @classmethod
    def read(cls, key):
        path = xdg("XDG_CONFIG_HOME", ".config") / "mimeapps.list"
        try:
            info = path.lstat()
        except FileNotFoundError:
            return cls(path, "", 0o600, False, key, None, None)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_nlink != 1 or info.st_size > 4 * 1024**2):
            raise Problem("既定アプリの設定ファイルを安全に更新できません。")
        try:
            with path.open(encoding="utf-8", newline="") as file:
                content = file.read()
        except UnicodeError as exc:
            raise Problem("既定アプリの設定を UTF-8 で読み取れません。") from exc
        return cls._parse(path, content, stat.S_IMODE(info.st_mode), True, key)

    @classmethod
    def _parse(cls, path, content, mode, exists, key):
        section = line = None
        active = False
        for index, raw in enumerate(content.splitlines(True)):
            text = raw.strip()
            if text.startswith("["):
                active = text == SECTION
                if active:
                    if section is not None:
                        raise Problem("既定アプリの設定に同じセクションが複数あります。")
                    section = index
            elif active and text.partition("=")[0].strip() == key:
                if line is not None or "=" not in text:
                    raise Problem("既定アプリの設定が重複しているか、形式が正しくありません。")
                line = index
        return cls(path, content, mode, exists, key, section, line)

    @classmethod
    def remove_all(cls, entries):
        """Compose the uninstall of multiple active handlers in a single atomic edit."""
        entries = list(entries)
        if not entries:
            return None
        original = cls.read(entries[0][0])
        content = original.content
        # Undo the key that created the section or file last.
        for key, handler, created in sorted(entries, key=lambda item: (
                item[2]["file"], item[2]["section"], item[2]["eof"])):
            current = cls._parse(original.path, content, original.mode, original.exists, key)
            change = current.remove(handler, created)
            if change:
                if change[2] is None:
                    return original._change(None)
                content = change[2][0].decode()
        return original._change(content) if content != original.content else None

    @property
    def handlers(self):
        if self.line is None:
            return []
        value = self.content.splitlines()[self.line].partition("=")[2]
        return [name.strip() for name in value.split(";") if name.strip()]

    def _change(self, content):
        # The same ownership check as the launcher transaction also detects
        # edits made between reading the preferences and starting the write.
        expected = hashlib.sha256(self.content.encode()).hexdigest() if self.exists else None
        replacement = (content.encode(), self.mode) if content is not None else None
        return self.path, expected, replacement

    def prepend(self, handler):
        """Keep prior choices as fallbacks, including their original formatting."""
        lines = self.content.splitlines(True)
        newline = "\r\n" if "\r\n" in self.content else "\n"
        prefix = handler + ";"
        if handler in self.handlers:
            raise Problem("このリンクの設定は別の場所で変更されています。設定を確認してください。")
        added_newline = False
        if self.line is not None:
            lines[self.line] = lines[self.line].replace("=", "=" + prefix, 1)
        else:
            if self.section is None:
                lines.insert(0, SECTION + newline)
            elif not lines[self.section].endswith("\n"):
                lines[self.section] += newline
                added_newline = True
            lines.insert((self.section or 0) + 1, self.key + "=" + prefix + newline)
        created = {"file": not self.exists, "section": self.section is None, "key": self.line is None,
                   "eof": added_newline}
        return self._change("".join(lines)), created

    def remove(self, handler, created):
        """Never undo a later change to another default or delete unrelated lines."""
        if handler not in self.handlers:
            return None
        lines = self.content.splitlines(True)
        index = self.line
        raw = lines[index]
        left, _, value = raw.partition("=")
        end = value[len(value.rstrip("\r\n")):]
        parts = value.rstrip("\r\n").split(";")
        others = ";".join(part for part in parts if part.strip() != handler)
        if not others.strip("; ") and created["key"]:
            del lines[index]
            section = self.section
            after = (line.strip() for line in lines[section + 1:])
            next_entry = next((line for line in after if line and not line.startswith("#")), "")
            if created["section"] and (not next_entry or next_entry.startswith("[")):
                del lines[section]
            elif created["eof"] and section + 1 == len(lines):
                lines[section] = lines[section].rstrip("\r\n")
        else:
            lines[index] = left + "=" + others + end
        return self._change(None if not lines and created["file"] else "".join(lines))
