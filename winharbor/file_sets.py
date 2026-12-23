"""Saved document/app pairs. Never register file associations or copy a document."""

from dataclasses import dataclass
from pathlib import Path

from .common import Problem, digest, identifier, inspect_file, label
from .diagnostics import is_installer
from .documents import Selection
from .i18n import tr

MAX_FILES = 12


@dataclass(frozen=True)
class Entry:
    path: str
    app_id: str
    app_name: str
    app_path: str
    fingerprint: str


@dataclass(frozen=True)
class FileSet:
    id: str
    name: str
    revision: int
    entries: tuple[Entry, ...]


def saved_sets(store):
    with store.transaction() as db:
        entries = {}
        for row in db.execute("SELECT * FROM file_set_entries ORDER BY rowid"):
            entry = Entry(row["path"], row["app_id"], row["app_name"], row["app_path"], row["fingerprint"])
            entries.setdefault(row["set_id"], []).append(entry)
        return [
            FileSet(row["id"], row["name"], row["revision"], tuple(entries.get(row["id"], ())))
            for row in db.execute("SELECT * FROM file_sets ORDER BY name")
        ]


def _check_revision(db, previous):
    row = db.execute("SELECT revision FROM file_sets WHERE id=?", (previous.id,)).fetchone()
    if not row or row[0] != previous.revision:
        raise Problem(tr("セットが変更または削除されました。もう一度選んでください。"))


def remove(store, previous):
    with store.transaction(write=True) as db:
        _check_revision(db, previous)
        db.execute("DELETE FROM file_sets WHERE id=?", (previous.id,))


def _check_size(pairs):
    if not 1 <= len(pairs) <= MAX_FILES:
        raise Problem(tr("セットには 1～{0} 件のファイルを追加してください。", MAX_FILES))


def _checked_app(jobs, app):
    current = jobs.store.get("apps", app["id"])
    if any(app[key] != value for key, value in current.items()) or is_installer(current):
        raise Problem(tr("アプリの登録が変わりました。もう一度選んでください。"))
    info = inspect_file(current["path"])
    if info.kind != "exe" or info.path != current["path"]:
        raise Problem(tr("文書を開くアプリの本体を選んでください。"))
    fingerprint = digest(info)
    if jobs.file_changed(current, info, fingerprint=fingerprint):
        raise Problem(tr("アプリ本体が変更されています。先に「アプリ」から本体を確認してください。"))
    return current, info, fingerprint


def _document(path):
    request = Selection.capture(path)
    # Atomic saves are fine. A newly introduced symlink must not redirect a saved path.
    if request.files[0]["path"] != str(path):
        raise Problem(tr("ファイルの場所が変わりました。セットを編集して選び直してください。"))
    return request


def save(jobs, name, pairs, previous=None):
    name = label(name)
    _check_size(pairs)
    paths = set()
    targets = {}
    entries = []
    for path, app in pairs:
        path = str(path)
        _document(path)
        if path in paths:
            raise Problem(tr("同じファイルが複数あります。1 件だけ残してください。"))
        paths.add(path)
        if app["id"] not in targets:
            targets[app["id"]] = _checked_app(jobs, app)
        current, info, fingerprint = targets[app["id"]]
        entries.append(Entry(path, current["id"], current["name"], info.path, fingerprint))

    key = previous.id if previous else identifier()
    revision = previous.revision + 1 if previous else 1
    with jobs.store.transaction(write=True) as db:
        if db.execute("SELECT 1 FROM file_sets WHERE name=? AND id<>?", (name, key)).fetchone():
            raise Problem(tr("同じ名前のセットがあります。別の名前を入力してください。"))
        if previous:
            _check_revision(db, previous)
            db.execute("DELETE FROM file_sets WHERE id=?", (key,))
        db.execute("INSERT INTO file_sets VALUES (?,?,?)", (key, name, revision))
        db.executemany("INSERT INTO file_set_entries VALUES (?,?,?,?,?,?)", [
            (key, item.path, item.app_id, item.app_name, item.app_path, item.fingerprint)
            for item in entries
        ])
    return FileSet(key, name, revision, tuple(entries))


def open_all(jobs, group):
    """Check every pair first. Each job retains its own environment and log."""
    _check_size(group.entries)
    store = jobs.store
    apps = {app["id"]: app for app in jobs.apps.list()}
    targets = {}
    pending = []
    for entry in group.entries:
        app = apps.get(entry.app_id)
        if not app or app["path"] != entry.app_path:
            raise Problem(tr("「{0}」が見つかりません。セットを編集してアプリを選び直してください。", entry.app_name))
        if app["id"] not in targets:
            targets[app["id"]] = _checked_app(jobs, app)
        current, info, fingerprint = targets[app["id"]]
        if fingerprint != entry.fingerprint:
            raise Problem(tr("「{0}」が変更されました。アプリ本体を確認し、セットを保存し直してください。", entry.app_name))
        env = store.get("environments", current["environment"])
        pending.append((env, current, info, fingerprint, _document(entry.path)))

    with store.transaction() as db:
        _check_revision(db, group)
    keys = []
    for env, app, info, fingerprint, request in pending:
        try:
            request.checked_paths()
            keys.append(jobs.submit(env, info, app=app, game=app["game"],
                                    expected_digest=fingerprint, files=request))
        except (OSError, Problem) as exc:
            name = Path(request.files[0]["path"]).name
            raise Problem(tr("「{0}」で中断しました。起動を依頼したファイルは {1} 件です。\n{2}", name, len(keys), exc)) from exc
    return keys
