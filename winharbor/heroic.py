"""Read only Heroic's installed-game lists. Heroic owns the runtime and saves."""

import json
import os
import re
import stat
from pathlib import Path
from urllib.parse import urlencode

from .common import Problem, label, xdg
from .steam_runtime import flatpak_command

APP_ID = "com.heroicgameslauncher.hgl"
NATIVE = (Path("/usr/bin/heroic"), Path("/usr/local/bin/heroic"), Path("/opt/Heroic/heroic"))
CATALOGS = {
    "legendary": ("Epic Games", "legendaryConfig/legendary/installed.json"),
    "gog": ("GOG", "gog_store/installed.json"),
    "nile": ("Amazon Games", "nile_config/nile/installed.json"),
    "sideload": ("手動で追加", "sideload_apps/library.json"),
}
MAX_BYTES = 8 * 1024 * 1024
MAX_ITEMS = 8192
ID = re.compile("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}")


def clients():
    result = {}
    native = next((path for path in NATIVE if path.is_file() and os.access(path, os.X_OK)), None)
    if native:
        result["native"] = ([str(native)], xdg("XDG_CONFIG_HOME", ".config") / "heroic")
    if command := flatpak_command(APP_ID):
        result["flatpak"] = (command, Path.home() / ".var/app" / APP_ID / "config/heroic")
    return result


def _read(file, runner):
    with os.fdopen(os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        meta = os.fstat(stream.fileno())
        if not stat.S_ISREG(meta.st_mode) or meta.st_size > MAX_BYTES:
            raise ValueError
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError
    values = json.loads(data)
    if runner == "legendary" and isinstance(values, dict) and len(values) <= MAX_ITEMS:
        return values.items()
    if isinstance(values, dict):
        if runner == "gog":
            values = values.get("installed")
        elif runner == "sideload":
            values = values.get("games")
    keys = {"nile": "id", "gog": "appName", "sideload": "app_name"}
    if runner in keys and isinstance(values, list) and len(values) <= MAX_ITEMS:
        key = keys[runner]
        return ((item.get(key), item) for item in values if isinstance(item, dict))
    raise ValueError


def _game(client, runner, app_id, item):
    if not isinstance(app_id, str) or not ID.fullmatch(app_id) or app_id in (".", ".."):
        return None
    if not isinstance(item, dict) or item.get("is_dlc"):
        return None
    if runner == "sideload":
        install = item.get("install")
        if (item.get("runner") != runner or item.get("is_installed") is not True or item.get("browserUrl")
                or not isinstance(install, dict) or install.get("platform") != "Windows"):
            return None
        value = install.get("executable")
    else:
        value = item.get("path" if runner == "nile" else "install_path")
    if not isinstance(value, str) or not value.replace("　", " ").isprintable():
        return None
    folder = Path(value)
    if not folder.is_absolute() or ".." in folder.parts:
        return None
    folder = folder.resolve(strict=True)
    if runner == "sideload":
        if folder.suffix.casefold() != ".exe" or not folder.is_file():
            return None
        executable, folder = folder, folder.parent
    if not folder.is_dir() or len(folder.parts) < 3 or Path.home().resolve().is_relative_to(folder):
        return None
    title = item.get("title")
    name = label(title if isinstance(title, str) and title.strip() else folder.name)
    key = f"heroic:{client}:{runner}:{app_id}"
    game = {"id": key, "name": name, "platform": "heroic", "client": client, "store": CATALOGS[runner][0],
            "target": key, "path": str(folder)}
    if runner == "sideload":
        # Manually added games often share a download folder. Only the exact
        # executable belongs to this entry, never an unrelated sibling.
        game["executable"] = str(executable)
    return game


def installed(sources, errors, *, target=None):
    games = {}
    for client, (_, config) in sources.items():
        for runner, (store, relative) in CATALOGS.items():
            if target and not target.startswith(f"heroic:{client}:{runner}:"):
                continue
            try:
                entries = _read(config / relative, runner)
            except FileNotFoundError:
                continue
            except (OSError, ValueError, RecursionError):
                errors.append(f"Heroic の {store} のゲーム一覧を読み取れません。")
                continue
            for app_id, item in entries:
                if target and target != f"heroic:{client}:{runner}:{app_id}":
                    continue
                try:
                    if game := _game(client, runner, app_id, item):
                        games[game["id"]] = game
                except (OSError, RuntimeError, ValueError, Problem):
                    continue  # Stale entry, offline drive or unsupported filename.
    return sorted(games.values(), key=lambda item: item["name"].casefold())


def command(target):
    # Never accept launch arguments, executable paths or a URI from the manifest.
    sources = clients()
    if not isinstance(target, str) or not target or not installed(sources, [], target=target):
        raise Problem("Heroic でゲームを確認できません。インストール先と接続中のドライブを確認してください。")
    _, client, runner, app_id = target.split(":")
    query = urlencode({"appName": app_id, "runner": runner})
    return [*sources[client][0], "heroic://launch?" + query]


def has_library():
    return any((config / relative).is_file() for _, config in clients().values()
               for _, relative in CATALOGS.values())


def owner(filename):
    path = Path(filename)
    matches = [game for game in installed(clients(), [])
               if (path == Path(game["executable"]) if "executable" in game else path.is_relative_to(game["path"]))]
    return matches[0] if len(matches) == 1 else None
