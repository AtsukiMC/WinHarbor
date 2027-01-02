"""Discover local games and preserve the client that manages each installation."""

import os
import re
import stat
import subprocess
import threading
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from . import components, diagnostics, heroic, line_setup, pc, steam_runtime
from .apps import Applications
from .common import Problem, identifier, label, search_key, unprivileged, xdg
from .i18n import tr
from .wine import _host
from .xbox import START, STORE, Xbox

SITES = {
    "xbox-pc": "https://www.xbox.com/ja-JP/apps/xbox-app-on-pc",
    "steam": "https://store.steampowered.com/about/",
    "claude": "https://claude.com/download",
    "claude-web": "https://claude.ai/",
    "line-help": "https://help.line.me/line/desktop/?contentId=10002433&lang=ja",
    "line-chrome": "https://chromewebstore.google.com/detail/line/ophjlpahpchlmihnnnihgmmeilfjmjjc?hl=ja",
    "windows": "https://www.microsoft.com/ja-jp/software-download/windows11",
}
CLAUDE = Path("/usr/bin/claude-desktop")
FLATPAK_STEAM = steam_runtime.STEAM_ID
STEAM_FIRST_RUN = tr("初回起動時に Steam 本体を取得します。Steam が更新やクラッシュ報告のために通信することがあります。")


def _run(command):
    unprivileged()
    env = _host()
    env.pop("WINEDLLOVERRIDES")
    env.pop("WINEDEBUG")
    # Some game runtimes generate their locales from LANG alone. With only
    # LC_ALL set, Proton can lose non-ASCII characters in the executable path.
    if env.get("LC_ALL") and not env.get("LANG"):
        env["LANG"] = env["LC_ALL"]
    env["PATH"] = "/usr/local/bin:/usr/bin:/bin:/usr/games:/snap/bin"
    proc = subprocess.Popen(command, cwd=Path.home(), env=env, start_new_session=True,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        code = proc.wait(timeout=0.45)
    except subprocess.TimeoutExpired:
        threading.Thread(target=proc.wait, daemon=True).start()
    else:
        if code:
            raise Problem(tr("{0} に起動を依頼できませんでした（終了値 {1}）。", Path(command[0]).name, code))
    return {"pid": proc.pid, "phase": tr("起動を依頼しました")}


def site(key):
    if key == "line-chrome" and not line_setup.chrome_available():
        raise Problem(tr("Chrome 版 LINE の提供終了日を過ぎています。LINE 公式の対応状況をご確認ください。"))
    if key == "claude-native":
        if not os.access(CLAUDE, os.X_OK):
            raise Problem(tr("Linux 版 Claude Desktop が見つかりません。"))
        return _run([str(CLAUDE)])
    return _browser(SITES[key], window=key == "claude-web")


def _browser(url, *, window=False):
    if window:
        for executable in ("/usr/bin/google-chrome", "/usr/bin/microsoft-edge", "/usr/bin/chromium"):
            if os.access(executable, os.X_OK):
                return _run([executable, "--app=" + url])
    return _run(["/usr/bin/gio", "open", url])


def xbox_url(value):
    """Accept title links and drop tracking parameters. Never follow an arbitrary URL."""
    message = tr("Xbox Cloud Gaming のゲームページ（https://www.xbox.com/ja-JP/play/games/…）を指定してください。")
    if not value or len(value) > 2048 or not value.isprintable():
        raise Problem(message)
    try:
        url = urlsplit(value.strip())
        path = unquote(url.path.rstrip("/"), errors="strict")
    except ValueError as exc:
        raise Problem(message) from exc
    if (url.scheme != "https" or url.netloc.lower() not in ("www.xbox.com", "xbox.com")
            or not re.fullmatch(r"(?i)(?:/[a-z]{2}-[a-z]{2})?/play/(?:games|launch)/[\w.-]+/[a-z0-9]{8,20}", path)
            or any(p in (".", "..") for p in path.split("/"))):
        raise Problem(message)
    return "https://www.xbox.com" + quote(path)


def app_id(value):
    match = re.fullmatch(r"(?:https://store\.steampowered\.com/app/)?([1-9][0-9]{0,9})(?:/[^?#\s]*)?(?:[?#]\S*)?",
                         value.strip())
    if not match or int(match[1]) > 4294967295 or (not value.startswith("https://") and match[1] != value.strip()):
        raise Problem(tr("Steam の App ID（数字）または Steam ストアのゲームページを指定してください。"))
    return match[1]


def _executable(path):
    return path.is_file() and os.access(path, os.X_OK)


def steam_clients(store):
    clients = {}
    native = next((p for p in (Path("/usr/bin/steam"), Path("/usr/games/steam"),
                              Path("/usr/local/bin/steam")) if _executable(p)), None)
    if native:
        clients["system"] = [str(native)]
    if command := steam_runtime.flatpak_command():
        clients["flatpak"] = command
    if _executable(Path("/snap/bin/steam")):
        clients["snap"] = ["/snap/bin/steam"]
    if components.installed(store, "steam"):
        clients["winharbor"] = [str(components.entry(store, "steam"))]
    return clients


def _folders(client):
    home = Path.home()
    if client == "flatpak":
        base = home / ".var/app" / FLATPAK_STEAM
        return [base / ".local/share/Steam", base / "data/Steam", base / ".steam/steam"]
    if client == "snap":
        return [home / "snap/steam/common/.local/share/Steam", home / "snap/steam/common/.steam/steam"]
    return [xdg("XDG_DATA_HOME", ".local/share") / "Steam", home / ".steam/steam",
            home / ".steam/root", home / "Steam"]


def steam_first_run(clients):
    source = next(iter(clients), None)
    return source in ("winharbor", "flatpak") and not any(
        _executable(base / "steam.sh") for base in _folders(source))


def _check_steam_display():
    # A managed client crashed on an X server without GLX, even before
    # login. Check only a known missing extension; xdpyinfo is optional.
    unprivileged()
    probe = "/usr/bin/xdpyinfo"
    if not os.environ.get("DISPLAY") or not os.access(probe, os.X_OK):
        return
    try:
        result = subprocess.run([probe], cwd="/", env=dict(_host(), LC_ALL="C"),
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, check=False, timeout=4)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Problem(tr("Steam の起動前に画面を確認できませんでした。X11 / Xwayland の接続を確認してください。")) from exc
    if result.returncode:
        raise Problem(tr("Steam が使う画面に接続できません。X11 / Xwayland の接続を確認してください。"))
    if b"number of extensions:" in result.stdout and not re.search(rb"(?m)^[ \t]+GLX[ \t]*$", result.stdout):
        raise Problem(tr("この画面では GLX が無効です。Steam を起動するには、GPU ドライバーを確認し、"
                         "GLX に対応した X11 / Xwayland の画面で開いてください。"))


def _vdf(file):
    """Read only quoted KeyValues fields needed for library enumeration."""
    with os.fdopen(os.open(file, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 2 * 1024**2:
            raise Problem(tr("Steam の目録の形式またはサイズが不正です。"))
        data = handle.read(2 * 1024**2 + 1).decode("utf-8-sig")
    result, stack, pending = {}, [], None
    node = result
    tokens = re.compile(r'\s+|//[^\n]*|"(?:[^"\\]|\\.)*"|[{}]')
    index = 0
    while index < len(data):
        match = tokens.match(data, index)
        if not match:
            raise Problem(tr("Steam の目録を読み取れません。"))
        token, index = match[0], match.end()
        if token.isspace() or token.startswith("//"):
            continue
        if token == "{":
            if pending is None or len(stack) >= 24:
                raise Problem(tr("Steam の目録の階層が不正です。"))
            child = {}
            node[pending] = child
            stack.append(node)
            node, pending = child, None
        elif token == "}":
            if not stack or pending is not None:
                raise Problem(tr("Steam の目録の括弧が一致しません。"))
            node = stack.pop()
        else:
            value = re.sub(r'\\(["\\])', r'\1', token[1:-1])
            if pending is None:
                pending = value.casefold()
            else:
                node[pending], pending = value, None
    if stack or pending is not None:
        raise Problem(tr("Steam の目録が途中で切れています。"))
    return result


def _libraries(root, errors):
    yield root
    for base in ("steamapps", "config"):
        file = root / base / "libraryfolders.vdf"
        if not file.is_file():
            continue
        try:
            entries = _vdf(file).get("libraryfolders")
            if not isinstance(entries, dict):
                raise Problem(tr("ライブラリ一覧がありません。"))
            for number, item in entries.items():
                value = item.get("path") if isinstance(item, dict) else item
                if number.isdecimal() and isinstance(value, str) and Path(value).is_absolute() and value.isprintable():
                    yield Path(value)
        except (OSError, ValueError, Problem) as exc:
            errors.append(f"{file.name}: {exc}")


def _manifest(path):
    data = _vdf(path).get("appstate")
    if not isinstance(data, dict) or not all(isinstance(data.get(k), str) for k in ("appid", "name", "installdir")):
        raise Problem(tr("ゲーム情報がありません。"))
    key = app_id(data["appid"])
    if path.name != f"appmanifest_{key}.acf":
        raise Problem(tr("Steam App ID が一致しません。"))
    folder = data["installdir"]
    title = label(data["name"])
    if not re.fullmatch(r"[^/\\]+", folder) or folder in (".", "..") or not folder.isprintable():
        raise Problem(tr("ゲームのフォルダーが不正です。"))
    if re.match(r"(?i)^(?:Steam Linux Runtime|Proton (?:[0-9]|Experimental|Hotfix)|Steamworks Common)", title):
        return None
    flags = data.get("stateflags", "0")
    if not isinstance(flags, str) or not re.fullmatch(r"\d{1,10}", flags):
        raise Problem(tr("インストール状態を読み取れません。"))
    game = path.parent / "common" / folder
    if int(flags) & 4 and game.is_dir():
        return {"id": key, "name": title, "platform": "steam", "target": key, "path": str(game)}
    return None


def _steam_dirs(clients, errors, *, only=None):
    """Preserve client priority, including libraries shared by several clients."""
    checked = set()
    for client in clients:
        for root in _folders(client):
            if not root.is_dir():
                continue
            for folder in _libraries(root, errors):
                try:
                    apps = (folder / "steamapps").resolve()
                    if only and apps != only:
                        continue
                    if apps in checked or not apps.is_dir():
                        continue
                    checked.add(apps)
                    yield client, apps
                    if only:
                        return
                except (OSError, RuntimeError) as exc:
                    errors.append(str(exc))


def _manifests(apps, target):
    if target is not None:
        # Only a validated decimal ID may select a manifest by name.
        yield apps / f"appmanifest_{app_id(target)}.acf"
        return
    with os.scandir(apps) as contents:
        for entry in contents:
            if re.fullmatch(r"appmanifest_[0-9]+\.acf", entry.name):
                yield Path(entry.path)


def _titles(clients, errors, *, only=None, target=None):
    for client, apps in _steam_dirs(clients, errors, only=only):
        try:
            for path in _manifests(apps, target):
                try:
                    if game := _manifest(path):
                        yield dict(game, client=client)
                except FileNotFoundError:
                    continue  # Missing on this drive, or uninstalled while reading.
                except (OSError, ValueError, Problem) as exc:
                    errors.append(f"{path.name}: {exc}")
        except (OSError, RuntimeError) as exc:
            errors.append(str(exc))


def local_games(store):
    ids = {row["app"] for row in store.query("SELECT app FROM game_library")}
    return [app for app in Applications(store).list()
            if app["id"] in ids and not diagnostics.is_installer(app) and not diagnostics.xbox_managed(app["path"])]


def matches_name(item, query):
    return query in search_key(item["name"]) or query in search_key(item.get("installed_name", ""))


def library(store, *, full_apps=False):
    clients = steam_clients(store)
    games, errors = {}, []
    for game in _titles(clients, errors):
        games.setdefault(game["id"], game)
    saved = store.query("SELECT * FROM games ORDER BY name")
    for item in saved:
        if item["platform"] == "steam" and item["target"] in games:
            source = games.pop(item["target"])
            item.update(client=source["client"], path=source["path"], installed_name=source["name"])
    other = heroic.installed(heroic.clients(), errors)
    local = local_games(store)
    if not full_apps:
        local = [{k: app[k] for k in ("id", "name", "path", "env_name", "arch")} for app in local]
    return {"clients": list(clients), "saved": saved, "local": local, "heroic": other,
            "installed": sorted(games.values(), key=lambda g: g["name"].casefold()), "errors": errors[:8]}


def steam_folder(info):
    if info.kind == "exe":
        for folder in Path(info.path).parents:
            if folder.parent.name == "common" and folder.parent.parent.name == "steamapps":
                return folder
    return None


def game_for_file(store, info):
    """Only suggest titles actually installed in this client's known library.

    The filename can be a launcher, game, helper or updater. Steam always gets
    an App ID and selects the executable using its own rules.
    """
    folder = steam_folder(info)
    if not folder:
        return heroic.owner(info.path) if info.kind == "exe" else None
    # Inspect only the library that contains the EXE, before deduplicating
    # App IDs across clients. A different copy may belong to another client.
    match = None
    for item in _titles(steam_clients(store), [], only=folder.parent.parent):
        if item["path"] == str(folder):
            if match:
                return None
            match = item
    if not match:
        return None
    saved = store.query("SELECT * FROM games WHERE platform='steam' AND target=?", match["target"])
    return {**match, **saved[0]} if saved else match


def bookmark(store, name, target, *, installed=False):
    name = label(name)
    if installed:
        if target:
            raise Problem(tr("Windows に追加済みのゲームは名前だけを指定してください。"))
        source, validated = "xbox", START + name
    elif not target:
        raise Problem(tr("ゲームの URL または Steam App ID を入力してください。"))
    elif product := Xbox.from_url(target):
        source, validated = "xbox", STORE + product.product
    elif target.startswith("https://") and not target.startswith("https://store.steampowered.com/"):
        source, validated = "xbox", xbox_url(target)
    else:
        source, validated = "steam", app_id(target)
    key = identifier()
    with store.transaction(write=True) as db:
        if source == "steam":
            existing = db.execute("SELECT name FROM games WHERE platform='steam' AND target=?", (validated,)).fetchone()
            if existing:
                raise Problem(tr("この Steam ゲームは「{0}」として登録済みです。", existing["name"]))
        db.execute("INSERT INTO games VALUES (?,?,?,?)", (key, name, source, validated))
    return {"id": key, "name": name, "platform": source, "target": validated}


def forget(store, key):
    """Remove a saved bookmark or unlist a local game while keeping its app."""
    if store.execute("DELETE FROM games WHERE id=?", key):
        return
    if store.execute("DELETE FROM game_library WHERE app=?", key):
        return
    raise Problem(tr("登録 ID {0} のゲームがありません。games list で確認してください。", key))


def steam_command(store, client=None):
    """Prefer a game's owning client. Never launch a second copy to retry a failed request."""
    clients = steam_clients(store)
    if not clients or (client and client not in clients):
        raise Problem(tr("Steam for Linux が見つかりません。「ゲーム」で Steam を準備してください。"))
    owner = client or next(iter(clients))
    if owner == "winharbor":
        components.validate(components.directory(store, "steam"), "steam")
        _check_steam_display()
        try:
            steam_runtime.require_namespaces()
        except steam_runtime.NeedsFlatpak:
            if "flatpak" not in clients:
                raise
            owner = "flatpak"
    if owner == "flatpak":
        _check_steam_display()
        steam_runtime.check_flatpak(clients[owner])
    return owner, clients[owner]


def launch(store, source, target=None, *, client=None):
    if source == "heroic":
        return _run(heroic.command(target))
    if source == "xbox":
        if target is None:
            return pc.Machine(store).xbox(Xbox())
        if product := Xbox.from_saved(target):
            return pc.Machine(store).xbox(product)
        # Older bookmarks are explicit cloud URLs. Never reinterpret one as
        # consent to start a virtual PC, or fall back to the web on failure.
        return _browser(xbox_url(target), window=True)
    if source != "steam":
        raise Problem(tr("起動先が不正です。"))
    params = ["-applaunch", app_id(target)] if target is not None else ["steam://open/games"]
    _, command = steam_command(store, client)
    return _run([*command, *params])


def run_saved(store, key):
    if key.startswith("heroic:"):
        return launch(store, "heroic", key)
    rows = store.query("SELECT * FROM games WHERE id=?", key)
    if rows and rows[0]["platform"] == "xbox":
        return launch(store, "xbox", rows[0]["target"])
    if rows or re.fullmatch(r"[1-9][0-9]{0,9}", key):
        target = rows[0]["target"] if rows else key
        game = next(_titles(steam_clients(store), [], target=target), None)
        if rows or game:
            return launch(store, "steam", target, client=game["client"] if game else None)
    raise Problem(tr("ゲーム ID {0} が見つかりません。games list で確認してください。", key))
