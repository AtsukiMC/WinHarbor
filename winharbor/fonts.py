"""Per-prefix typography. Use Wine's registry API, never edit a live registry file."""

import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from . import components
from .common import Problem, private_dir
from .i18n import tr
from .inventory import _decode

ALIAS_VERSION = 1
SCALES = (100, 125, 150, 175, 200)
RENDERING = {"auto": tr("Linux の設定に合わせる"), "lcd": tr("滑らかに表示（RGB）"), "gray": tr("色にじみを抑える")}
DESKTOP = r"Control Panel\Desktop"
FALLBACKS = r"Software\Wine\Fonts\Replacements"
NOTEPAD = r"Software\Microsoft\Notepad"
GOTHIC = ("IPAゴシック", "IPAGothic", "Noto Sans Mono CJK JP", "Noto Sans CJK JP", "Noto Sans JP")
PROPORTIONAL = ("IPA Pゴシック", "IPAPGothic", "IPAゴシック", "IPAGothic", "Noto Sans CJK JP", "Noto Sans JP")
MINCHO = ("IPA明朝", "IPAMincho", "Noto Serif CJK JP", "Noto Serif JP", *GOTHIC)
UI = ("Meiryo UI", "BIZ UDPGothic", *PROPORTIONAL)


def aliases(japanese):
    # Wine consults these only when the requested family is absent. Preserve
    # fixed-width faces for editors and proportional faces for dialog boxes.
    names = {"MS Gothic": GOTHIC, "MS PGothic": PROPORTIONAL, "MS UI Gothic": UI}
    if japanese:
        names.update({
            "Arial": PROPORTIONAL, "Segoe UI": UI, "Meiryo UI": PROPORTIONAL,
            "Meiryo": PROPORTIONAL, "メイリオ": PROPORTIONAL,
            "Yu Gothic UI": UI, "Yu Gothic": PROPORTIONAL, "游ゴシック": PROPORTIONAL,
            "ＭＳ ゴシック": GOTHIC, "ＭＳ Ｐゴシック": PROPORTIONAL,
            "Consolas": GOTHIC, "MS Mincho": MINCHO, "ＭＳ 明朝": MINCHO,
            "MS PMincho": ("IPA P明朝", "IPAPMincho", *MINCHO),
            "Yu Mincho": MINCHO, "游明朝": MINCHO,
        })
        names["ＭＳ Ｐ明朝"] = names["MS PMincho"]
    return names


def _multisz(families):
    value = ("\0".join(families) + "\0\0").encode("utf-16le")
    return "hex(7):" + value.hex(",")


def _import(session, entries, output):
    if not entries:
        return
    lines = ["Windows Registry Editor Version 5.00"]
    for key, values in entries.items():
        lines.extend(("", f"[HKEY_CURRENT_USER\\{key}]"))
        lines.extend(f'"{name}"={value}' for name, value in values.items())
    # The random path is inside an already checked C: drive. Importing all
    # aliases at once avoids a new Windows process per fallback.
    drive = session.prefix / "drive_c"
    with tempfile.NamedTemporaryFile(suffix=".reg", dir=drive) as f:
        f.write(("\r\n".join(lines) + "\r\n").encode("utf-16"))
        f.flush()
        session._setup(session._helper("reg", "import", "C:\\" + Path(f.name).name), output)


def _japanese(session):
    language = session.env.get("LC_ALL") or session.env.get("LC_CTYPE") or session.env.get("LANG", "")
    return language.lower().startswith("ja")


def initialize(session, output):
    japanese = _japanese(session)
    entries = {FALLBACKS: {name: _multisz(values) for name, values in aliases(japanese).items()}}
    if japanese:
        entries[NOTEPAD] = {"lfFaceName": '"MS Gothic"'}
    _import(session, entries, output)


def _values(prefix):
    # Read only the relevant names from the last flushed Wine snapshot.
    sections = {DESKTOP: {}, FALLBACKS: {}}
    keys = {key.casefold(): names for key, names in sections.items()}
    section = None
    with (prefix / "user.reg").open(encoding="utf-8", errors="replace") as source:
        for line in source:
            if line.startswith("["):
                name = line[1:].partition("]")[0].replace("\\\\", "\\")
                section = keys.get(name.casefold())
            elif section is not None and (field := re.fullmatch(r'"([^"]+)"=(.*)', line.rstrip())):
                section[_decode(field[1]).casefold()] = field[2]
    return sections


def _dpi(values):
    raw = values[DESKTOP].get("logpixels")
    if raw is None:
        return None
    if not re.fullmatch(r"dword:[0-9a-fA-F]{8}", raw):
        raise Problem("既存の文字サイズを確認できないため設定を変更しません。")
    return int(raw[6:], 16)


def _preferences(store, key):
    with store.transaction() as db:
        return json.loads(store.preference(db, "fonts:" + key, "{}"))


def _save(store, key, settings):
    with store.transaction(write=True) as db:
        store.set_preference(db, "fonts:" + key, json.dumps(settings))


def _missing(values):
    return {name: _multisz(families) for name, families in aliases(True).items()
            if name.casefold() not in values[FALLBACKS]}


def complete_aliases(envs, key, session, output, progress, settings):
    """Upgrade an idle Japanese prefix once. Keep user-defined substitutions."""
    if not _japanese(session):
        return
    if settings.get("aliases") == ALIAS_VERSION:
        return
    try:
        with envs.lease(key):
            session.wait_server(timeout=1)
            missing = _missing(_values(session.prefix))
            if missing:
                progress("configuring")
                _import(session, {FALLBACKS: missing}, output)
                session.wait_server(timeout=45)
                if _missing(_values(session.prefix)):
                    raise Problem("一部の日本語フォントを登録できませんでした。")
            _save(envs.store, key, {**settings, "aliases": ALIAS_VERSION})
    except BlockingIOError:
        return  # Another managed application is still using this prefix.
    except (Problem, OSError) as exc:
        print(f"[WinHarbor] 日本語フォントの補完を見送りました。{exc}", flush=True)


def _system_noto():
    """A match for a generic family may be a substitute. Check the exact name."""
    try:
        result = subprocess.run(
            ["/usr/bin/fc-list", ":family=Noto Sans CJK JP", "--format=%{family}\\n"],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=3, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None  # A failed inventory cannot establish that a font is missing.
    return any(b"Noto Sans CJK JP" in line.split(b",") for line in result.stdout.splitlines())


def describe(envs, key):
    env = envs.store.get("environments", key)
    if env["phase"] != "ready":
        raise Problem("先に実行環境を準備してください。")
    values = _values(envs.prefix(env))
    dpi = _dpi(values)
    settings = _preferences(envs.store, env["id"])
    return {"id": env["id"], "name": env["name"], "scale": round((dpi or 96) * 100 / 96),
            "render": settings.get("render", "auto"), "fonts": components.installed(envs.store, "fonts"),
            "noto": components.installed(envs.store, "noto"), "system_noto": _system_noto(),
            "missing": sum(name.casefold() not in values[FALLBACKS] for name in aliases(True))}


def change(envs, key, *, scale=None, render=None, repair=False, reset=False):
    if scale is not None and scale not in SCALES or render is not None and render not in RENDERING:
        raise Problem("文字サイズまたは描画方法が不正です。")
    if reset and (scale is not None or render is not None or repair):
        raise Problem("元に戻す操作と新しい設定は同時に使えません。")
    with envs.maintenance(key) as (env, prefix):
        if env["phase"] != "ready" or not prefix:
            raise Problem("先に実行環境を準備してください。")
        session = envs.wine(env).session(prefix, env["arch"])
        if session.wine.signature != env["version"]:
            raise Problem("Wine が変更されました。先に実行環境の設定を確認してください。")
        key = env["id"]
        stored = _preferences(envs.store, key)
        before = _values(prefix)
        old_dpi = _dpi(before)
        settings = stored.copy()
        # A prior reg import may have succeeded before an interrupted SQLite
        # commit. Reconcile only if the live setting still matches that import.
        pending = settings.pop("pending", None)
        if pending and old_dpi == pending["applied"]:
            settings.update(pending)
        entries = {}
        if repair:
            if replacements := _missing(before):
                entries[FALLBACKS] = replacements
            settings["aliases"] = ALIAS_VERSION
        if reset:
            if "original" in settings:
                if old_dpi != settings["applied"]:
                    raise Problem("サイズが別のツールで変更されています。以前の値で上書きしません。")
                dpi = settings["original"]
                entries[DESKTOP] = {"LogPixels": f"dword:{dpi:08x}" if dpi is not None else "-"}
            settings = {k: v for k, v in settings.items() if k == "aliases"}
        else:
            if scale is not None:
                dpi = scale * 96 // 100
                if "original" not in settings or old_dpi != settings["applied"]:
                    settings["original"] = old_dpi
                settings["applied"] = dpi
                pending = {"original": settings["original"], "applied": dpi}
                _save(envs.store, key, {**stored, "pending": pending})
                entries[DESKTOP] = {"LogPixels": f"dword:{dpi:08x}"}
            if render:
                settings["render"] = render
        if entries:
            with open(os.devnull, "wb") as log:
                _import(session, entries, log.fileno())
            session.wait_server(timeout=45)
            after = _values(prefix)
            if DESKTOP in entries and _dpi(after) != dpi:
                raise Problem("Wine が表示サイズを反映できませんでした。")
            if any(name.casefold() not in after[FALLBACKS] for name in entries.get(FALLBACKS, ())):
                raise Problem("Wine が一部の代替フォントを登録できませんでした。")
        _save(envs.store, key, settings)
    return describe(envs, key)


def configure_session(store, key, session):
    """Scope fontconfig to the Wine process tree, never the user's Linux session."""
    settings = _preferences(store, key)
    style = settings.get("render", "auto")
    private_fonts = [key for key in ("noto", "fonts") if components.installed(store, key)]
    if style == "auto" and not private_fonts:
        return settings
    lines = ['<?xml version="1.0"?>', '<fontconfig>', '<include>/etc/fonts/fonts.conf</include>']
    for package in private_fonts:
        directory = components.directory(store, package) / "usr/share/fonts/opentype"
        lines.append(f"<dir>{escape(str(directory))}</dir>")
    if style in ("lcd", "gray"):
        rgba = "rgb" if style == "lcd" else "none"
        lines.extend(('<match target="font">', '<edit name="antialias" mode="assign"><bool>true</bool></edit>',
                      f'<edit name="rgba" mode="assign"><const>{rgba}</const></edit>', '</match>'))
    content = ("\n".join([*lines, "</fontconfig>"]) + "\n").encode()
    folder = private_dir(store.paths.data / "fontconfig")
    path = folder / (hashlib.sha256(content).hexdigest() + ".conf")
    if path.is_symlink():
        raise Problem("文字設定の保存先がリンクに置き換わっています。")
    if not path.exists():
        with tempfile.NamedTemporaryFile(dir=folder) as f:
            f.write(content)
            f.flush()
            try:
                os.link(f.name, path)
            except FileExistsError:
                pass  # A concurrent prefix may use the same immutable profile.
    if not path.is_file() or path.is_symlink() or path.stat().st_size != len(content) or path.read_bytes() != content:
        raise Problem("文字設定の内容が一致しません。")
    session.env["FONTCONFIG_FILE"] = str(path)
    return settings
