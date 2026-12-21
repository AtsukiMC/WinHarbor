"""Find launch candidates in a chosen game folder without executing or importing them."""

import os
import re
from collections import deque
from pathlib import Path

from .common import Problem, inspect_file, working_directory
from .diagnostics import installer_file

MAX_ENTRIES = 65536
MAX_DIRS = 4096
MAX_DEPTH = 8
MAX_GAMES = 256
PROTECTED = {"windowsapps", "wpsystem", "msixvc"}
SKIP = {"_commonredist", "redist", "redistributables", "prerequisites", "directx", "dotnet",
        "engine", "windows", "dosdevices", "appdata", "winharbor games", "node_modules"}
HELPER = re.compile(
    r"unins(?:tall)?\d*|unitycrashhandler(?:32|64)?|crashreportclient.*|crashpad_handler|"
    r"vc[_-]?redist.*|dxsetup|ue.*prereq.*|gamelaunchhelper|easyanticheat.*|"
    r"beservice.*|dotnet|cefsharp\.browsersubprocess|steam(?:service|webhelper)?|"
    r"updater?|reporter|.*(?:crashreporter|crashhandler|_uninstall)"
)
STORE_NOTE = ("Microsoft Store や Xbox のパッケージは検索から除いています。"
              "Gaming Services や Game Pass の認証が必要な版は、Linux だけでは起動できません。")
LIMIT_NOTE = "検索範囲の上限に達しました。ゲームごとのフォルダーを選ぶと、さらに詳しく探せます。"


def _package(path):
    parts = {part.casefold() for part in path.parts}
    return bool(parts & PROTECTED or "xboxgames" in parts and "content" in parts)


def _candidate(path, names, gdk):
    name = path.stem.casefold()
    if HELPER.fullmatch(name) or installer_file(path):
        return None
    info = inspect_file(path)
    if info.path != str(path) or info.wine_builtin:
        return None
    if name + "_data" in names or "unityplayer.dll" in names:
        kind = "Unity"
    elif name + ".pck" in names:
        kind = "Godot"
    elif "engine" in names:
        kind = "Unreal Engine"
    elif name.endswith("-shipping"):
        kind = "Unreal Engine 内部ファイル"
    else:
        kind = ""
    # A GDK configuration can exist in a Steam release as well. It is not
    # evidence of an entitlement or a reason to select a different launcher.
    if gdk:
        kind = "GDK  ·  配布元の起動設定を確認してください"
    return {"name": info.title, "arch": info.arch, "path": info.path, "detail": kind}


def scan(folder):
    if not folder:
        raise Problem("ゲームのフォルダーを選択してください。")
    base = Path(working_directory(folder))
    if base in {Path("/"), Path.home().resolve()} or base.parts[1:2] in (("dev",), ("sys",), ("proc",)):
        raise Problem("検索範囲をゲームのフォルダーに絞ってください。")
    queue = deque([(base, 0, False)])
    games, notes = [], set()
    count = 0
    visited = 0
    while queue:
        path, depth, inherited = queue.popleft()
        if _package(path):
            notes.add(STORE_NOTE)
            continue
        visited += 1
        children, files, names = [], [], set()
        try:
            if path.resolve(strict=True) != path:
                continue
            with os.scandir(path) as entries:
                for entry in entries:
                    count += 1
                    if count > MAX_ENTRIES:
                        notes.add(LIMIT_NOTE)
                        break
                    if entry.name.startswith("."):
                        continue
                    name = entry.name.casefold()
                    # Recognize package markers by name, even when the
                    # manifest is a link. Never inspect a link's target.
                    names.add(name)
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if name in SKIP or name.endswith("_data"):
                            continue
                        if depth == MAX_DEPTH or visited + len(queue) + len(children) >= MAX_DIRS:
                            notes.add(LIMIT_NOTE)
                        else:
                            children.append(Path(entry.path))
                    elif name.endswith(".exe") and entry.is_file(follow_symlinks=False):
                        files.append(Path(entry.path))
        except (OSError, RuntimeError) as exc:
            if path == base:
                raise Problem("ゲームのフォルダーを読み取れません。") from exc
            notes.add("読み取れないフォルダーはスキップしました。")
            continue
        if count > MAX_ENTRIES:
            # The unread part of this folder may still contain a manifest.
            break
        if "appxmanifest.xml" in names or "appxblockmap.xml" in names or (
            "microsoftgame.config" in names and "gamelaunchhelper.exe" in names
        ):
            notes.add(STORE_NOTE)
            continue
        gdk = inherited or "microsoftgame.config" in names
        queue.extend((child, depth + 1, gdk) for child in sorted(children))
        for file in sorted(files):
            try:
                if item := _candidate(file, names, gdk):
                    games.append(item)
            except (OSError, Problem, RuntimeError):
                notes.add("未対応の形式や読み取れないファイルはスキップしました。")
            if len(games) >= MAX_GAMES:
                notes.add(LIMIT_NOTE)
                queue.clear()
                break

    def order(item):
        return (item["name"].casefold().endswith("-shipping"), not item["detail"],
                len(Path(item["path"]).parts), item["name"].casefold(), item["path"])

    return {"folder": str(base), "candidates": sorted(games, key=order), "notes": sorted(notes)}
