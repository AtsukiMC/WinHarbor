"""Recognize a narrow subset of Wine's URL Protocol registrations as data.

The registry never supplies a command to execute. A link can target only
the exact EXE the user registered, using one of two fixed argument layouts.
"""

import os
import re
import stat
from pathlib import Path
from urllib.parse import urlsplit

from . import locations
from .common import Problem
from .registry import registry_string

SCHEME = re.compile(r"[a-z][a-z0-9+.-]{1,62}")
# Never offer desktop services, file transports, known shells, or the
# managed Claude route through the generic registration reader.
RESERVED = {
    "about", "apt", "apturl", "blob", "callto", "chrome", "chrome-extension", "claude",
    "claude-cli", "data", "dav", "davs", "desktop", "disk", "file", "ftp", "ftps", "geo",
    "git", "ghelp", "gopher", "help", "http", "https", "imap", "info", "irc", "ircs",
    "javascript", "magnet", "mailto", "man", "market", "mms", "ms-settings", "news", "nntp",
    "resource", "rtsp", "sftp", "shell", "sip", "sips", "smb", "sms", "smsto", "ssh",
    "steam", "steamlink", "tel", "telnet", "trash", "urn", "vbs", "view-source", "webcal",
    "webcals", "wine", "ws", "wss",
}
SECTION = re.compile(
    r"^\[Software\\\\(?P<view>(?:Wow6432Node\\\\)?Classes|Classes\\\\Wow6432Node)"
    r"\\\\(?P<scheme>[a-z][a-z0-9+.-]{1,62})(?P<command>\\\\shell\\\\open\\\\command)?"
    r"\](?:\s+\d+)?$", re.IGNORECASE | re.ASCII)
COMMAND = re.compile(r'"([^"]+\.exe)"\s+(?:(--)\s+)?"%1"', re.IGNORECASE)
CALLBACK = re.compile(
    r"(?:^|[/._-])(?:auth(?:enticate|entication)?|login|sign-?in|oauth2?|callback|redirect)"
    r"(?:$|[/._-])", re.IGNORECASE)
INVALID = "ブラウザーからのリンクを確認できません。アプリからやり直してください。"


def app_scheme(value):
    return isinstance(value, str) and bool(SCHEME.fullmatch(value)) and value not in RESERVED


def check_scheme(scheme):
    if scheme != "claude" and not app_scheme(scheme):
        raise Problem("この種類のリンクは設定できません。")
    return scheme


def parse_uri(uri, scheme, invalid=INVALID):
    """Validate syntax without decoding, normalizing or inspecting the grant."""
    if (not uri or len(uri) > 16384 or not uri.isascii() or not uri.isprintable()
            or any(c in uri for c in ' "\\<>')
            or re.search(r"%(?![a-f0-9]{2})|%(?:[01][a-f0-9]|7f)", uri, re.IGNORECASE)):
        raise Problem(invalid)
    try:
        link = urlsplit(uri)
    except ValueError:
        raise Problem(invalid) from None
    # Check the route without rewriting the authorization parameters.
    route = re.sub(r"%2e", ".", link.path, flags=re.IGNORECASE)
    if (link.scheme != scheme or not (link.netloc or link.path.startswith("/"))
            or (link.netloc and not re.fullmatch(r"[a-zA-Z0-9._-]+", link.netloc))
            or uri.partition(":")[2].startswith("////")
            or re.search(r"%(?:2f|5c)", route, re.IGNORECASE)
            or any(part in (".", "..") for part in route.split("/"))):
        raise Problem(invalid)
    return link


def is_callback(uri, scheme):
    link = parse_uri(uri, check_scheme(scheme))
    return bool(CALLBACK.search(link.netloc + link.path) and (link.query or link.fragment))


def _registrations(path):
    """Read ordinary Wine registry files only. Never follow a link to a host file."""
    if not path.exists():
        return {}
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 32 * 1024**2:
            raise Problem("アプリのリンク設定を安全に読み取れません。")
        sections = {}
        entry = None
        for line in stream:
            if line.startswith(b"["):
                entry = None
                section = SECTION.fullmatch(line.decode("ascii", "replace").rstrip())
                if not section or not app_scheme(scheme := section["scheme"].lower()):
                    continue
                view = section["view"].lower()
                entry = sections.setdefault(scheme, {"view": view})
                # Never combine a protocol marker and command from different
                # registry views, or guess which target Wine would prefer.
                if entry and entry["view"] != view:
                    sections[scheme] = entry = None
                command_section = section["command"]
                continue
            if not entry:
                continue
            if not command_section and line.strip().lower().startswith(b'"url protocol"='):
                entry["protocol"] = "protocol" not in entry and line.strip().lower() == b'"url protocol"=""'
            if command_section and line.startswith(b'@='):
                value = line.rstrip().decode("utf-8", "replace")
                command = (COMMAND.fullmatch(registry_string(value[3:-1]))
                           if value.startswith('@="') and value.endswith('"') else None)
                entry["command"] = command if "command" not in entry else None
    return sections


def discover(prefix, executable, pins=()):
    """Map a scheme to whether the registered pattern uses a '--' separator."""
    prefix, exe = Path(prefix), Path(executable)
    if exe.suffix.lower() != ".exe" or not exe.is_file() or exe.resolve() != exe:
        return {}
    targets = set()
    for base, route in locations.routes(prefix, pins):
        if exe.is_relative_to(base):
            parts = exe.relative_to(base).parts
            if all(locations.valid_component(part) for part in parts):
                targets.add(locations.windows_case_key(route + "\\".join(parts)))
    if not targets:
        return {}
    # A user key shadows the machine registration, even if it is incomplete.
    entries = _registrations(prefix / "system.reg")
    entries.update(_registrations(prefix / "user.reg"))
    matches = {}
    for name, entry in entries.items():
        if not entry or not entry.get("protocol") or not (command := entry.get("command")):
            continue
        if locations.windows_case_key(command[1]) not in targets:
            continue
        # A case-insensitive comparison alone can select a different file on
        # Linux. Check the exact receiver again, including current drive links.
        try:
            if locations.linux_path(prefix, command[1], pins) == exe:
                matches[name] = bool(command[2])
        except Problem:
            continue  # The path is ambiguous or no longer available.
    return matches
