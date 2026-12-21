"""User-selected Linux folders shown as Wine drives. Never move or erase the target."""

import json
import os
import stat
from pathlib import Path

from .common import Problem, checked_id, unprivileged

LETTERS = "PQRSTUVWXY"


def marker(link):
    info = link.lstat()
    return f"{info.st_dev}:{info.st_ino}:{info.st_ctime_ns}"


def _key(prefix, letter):
    return "drive:" + checked_id(prefix.name) + ":" + letter


def _link(prefix, letter):
    return prefix / "dosdevices" / (letter.lower() + ":")


def _matches(link, saved):
    try:
        return (link.is_symlink() and link.readlink() == Path(saved["path"])
                and marker(link) == saved["marker"])
    except OSError:
        return False


def _target_id(path):
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode):
        raise Problem("フォルダーを選択してください。")
    return [info.st_dev, info.st_ino]


def _available(path, expected):
    try:
        return path.resolve(strict=True) == path and _target_id(path) == expected
    except (OSError, RuntimeError, Problem):
        return False


def entries(store, prefix):
    result = []
    for item in store.query("SELECT key,value FROM preferences WHERE key GLOB ? ORDER BY key", _key(prefix, "?")):
        letter = item["key"][-1]
        try:
            saved = json.loads(item["value"])
            path = Path(saved["path"])
            if letter not in LETTERS or not path.is_absolute():
                raise ValueError
            managed = _matches(_link(prefix, letter), saved)
            ready = managed and _available(path, saved["target"])
        except (KeyError, TypeError, ValueError) as exc:
            raise Problem("追加したフォルダーの記録を確認できません。") from exc
        result.append({"id": "Drive" + letter, "name": path.name, "windows": letter + ":\\",
                       "path": str(path), "shared": True, "letter": letter,
                       "managed": managed, "available": ready})
    return result


def active_routes(items):
    # A nested project gets its own drive even if its parent was pinned first.
    active = [(Path(item["path"]), item["windows"]) for item in items if item["available"]]
    return sorted(active, key=lambda pair: len(pair[0].parts), reverse=True)


def routes(store, prefix):
    return active_routes(entries(store, prefix))


def selection(store, path):
    try:
        target = Path(path).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise Problem("選択したフォルダーの場所を確認できません。") from exc
    if target == Path.home().resolve():
        raise Problem("ホーム全体を表示するには「ホームを H ドライブに表示」を使ってください。")
    if (target == Path("/") or target.is_relative_to(store.paths.data) or store.paths.data.is_relative_to(target)
            or any(target.is_relative_to(base) for base in ("/dev", "/proc", "/sys"))
            or not str(target).replace("　", " ").isprintable()):
        raise Problem("パソコン内の作業フォルダーを選んでください。")
    return {"path": str(target), "target": _target_id(target)}


def pin(store, prefix, selected):
    """Caller owns the environment maintenance lock, including a quiescent wineserver."""
    unprivileged()
    path = Path(selected["path"])
    if selection(store, path) != selected:
        raise Problem("フォルダーが変更されました。もう一度選択してください。")
    current = entries(store, prefix)
    for item in current:
        if item["path"] == str(path):
            if item["available"]:
                return item
            raise Problem("以前の割り当てが残っています。一覧から外して、もう一度追加してください。")
    reserved = {item["letter"] for item in current}
    for letter in LETTERS:
        link = _link(prefix, letter)
        # A single colon is the drive, a double colon its raw device, even when unmounted.
        if letter in reserved or os.path.lexists(link) or os.path.lexists(link.with_name(link.name + ":")):
            continue
        link.symlink_to(path, target_is_directory=True)
        saved = dict(selected, marker=marker(link))
        try:
            if not _matches(link, saved) or not _available(path, selected["target"]):
                raise Problem("追加中にフォルダーの場所が変わりました。")
            with store.transaction(write=True) as db:
                store.set_preference(db, _key(prefix, letter), json.dumps(saved, ensure_ascii=False))
        except Exception:
            if _matches(link, saved):
                link.unlink()
            raise
        return next(item for item in entries(store, prefix) if item["letter"] == letter)
    raise Problem("使用できるドライブがありません。使わないフォルダーを一覧から外してください。")


def unpin(store, prefix, drive, *, expected=None):
    unprivileged()
    letter = drive.upper().removesuffix(":")
    if len(letter) != 1 or letter not in LETTERS:
        raise Problem("一覧で確認したドライブ名を指定してください（例 P:）。")
    item = next((row for row in entries(store, prefix) if row["letter"] == letter), None)
    if not item or expected is not None and expected != item:
        raise Problem("フォルダーの登録が見つからないか、内容が変わりました。もう一度確認してください。")
    key = _key(prefix, letter)
    link = _link(prefix, letter)
    with store.transaction(write=True) as db:
        saved = json.loads(store.preference(db, key))
        if _matches(link, saved):
            link.unlink()
            message = f"{letter} ドライブの表示を解除しました。ファイルは元の場所にあります。"
        else:
            message = "WinHarbor の一覧から外しました。変更されたドライブには触れていません。"
        db.execute("DELETE FROM preferences WHERE key=?", (key,))
    return message
