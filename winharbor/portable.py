"""Install a self-contained Windows application without running an installer."""

import os
import shutil
import tempfile
from pathlib import Path

from . import archives, diagnostics, documents
from .apps import Applications, compatible, discovered_name
from .common import Problem, inspect_file, label, private_dir, unprivileged
from .environments import Environments, available_name, create_record
from .jobs import Jobs
from .packages import _matches


def _environment(store, title, requested, separate):
    envs = Environments(store)
    if requested:
        return store.get("environments", requested)
    with store.transaction(write=True) as db:
        if not separate and store.preference(db, "default") != "separate":
            return envs.standard(db=db, create=True)
        name = available_name(db, title[:100])
        key = create_record(db, name, envs.preferred_runtime(db), "win64", "win11")
        return store.get("environments", key, db=db)


def _register(store, key, stage, checksum, candidate, title, game, menu, file_types):
    envs = Environments(store)
    try:
        with envs.gate(key), envs.lease(key, shared=True):
            env = store.get("environments", key)
            prefix = envs.prefix(env)
            if not prefix or env["phase"] != "ready":
                raise Problem("追加先が変更されました。もう一度開いてください。")
            base = private_dir(prefix / "drive_c" / "WinHarbor Apps")
            # Keep paths short for older Win32 APIs. A digest match alone never
            # grants trust: every file must still match before reusing a tree.
            dest = base / checksum[:24]
            path = dest / candidate.path
            existing = os.path.lexists(dest)
            if existing:
                if not _matches(stage, dest):
                    raise Problem("追加済みのアプリに変更があります。設定やファイルを保護するため、"
                                  "上書きしませんでした。アプリ一覧から開いてください。")
            else:
                stage.rename(dest)
            try:
                info = inspect_file(path)
                if info.path != str(path) or info.arch != candidate.arch:
                    raise Problem("追加するアプリの場所や内容が変わりました。")
                return Applications(store).add(info, key, name=title, reuse=True, game=game, menu=menu,
                                               file_types=file_types)
            except Exception:
                if not existing and dest.is_dir() and not dest.is_symlink():
                    dest.rename(stage)
                raise
    except BlockingIOError as exc:
        raise Problem("ほかのアプリを準備しています。少し待ってから追加してください。") from exc


def add(store, archive, *, member=None, environment=None, separate=False, name=None,
        game=False, menu=False, file_types=None, progress=lambda message: None):
    """Validate the complete payload before reserving an environment or registering an EXE."""
    unprivileged()
    if separate and environment:
        raise Problem("既存の環境と専用の環境は同時に指定できません。")
    candidate = archive.select(member)
    if file_types:
        documents.groups(file_types)
    if name is not None:
        name = label(name)
    if environment:
        compatible(store.get("environments", environment), candidate)
    if shutil.disk_usage(store.paths.data).free < archive.expanded + 64 * 1024**2:
        raise Problem("ZIP を展開するための空き容量が足りません。")
    with tempfile.TemporaryDirectory(dir=store.paths.data, prefix="portable-") as temp:
        stage = Path(temp) / "app"
        stage.mkdir(mode=0o700)
        progress("ZIP を確認中…")
        checksum = archives.extract(archive, stage, progress)
        info = inspect_file(stage / candidate.path)
        if info.arch != candidate.arch:
            raise Problem("選択したアプリの内容が変わりました。")
        if file_types and diagnostics.installer_file(info.path):
            raise Problem("インストーラーで文書を開く設定にはできません。アプリ本体を登録してください。")
        title = name or discovered_name(info)
        env = _environment(store, title, environment, separate)
        compatible(env, info)
        if env["phase"] != "ready":
            progress("Windows アプリを使う準備をしています…")
            jobs = Jobs(store)
            result = jobs.wait(jobs.submit(env), mode="session", timeout=600)
            if result["phase"] != "done":
                raise Problem(result["error"] or "実行環境を準備できませんでした。")
        progress("アプリを追加中…")
        return _register(store, env["id"], stage, checksum, candidate, title, game, menu, file_types)
