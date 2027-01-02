"""Offline prefix snapshots. Restoring always creates an independent environment."""

import json
import os
import shutil
import stat
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path

from . import drives, locations
from .common import Problem, checked_id, identifier, private_dir
from .environments import available_name, check_purge_mounts, create_record
from .i18n import tr


def _root(envs):
    return private_dir(envs.paths.data / "restore-points")


def _copy(source, destination):
    check_purge_mounts(source)
    # Wine prefixes contain links to the user's home and to /. Do not walk
    # through them, include linked documents, or open pipes and devices.
    def regular(src, dst):
        if not stat.S_ISREG(os.lstat(src).st_mode):
            raise Problem(tr("通常のファイル以外があるためコピーできません。{0}", src))
        return shutil.copy2(src, dst, follow_symlinks=False)

    shutil.copytree(source, destination, symlinks=True, copy_function=regular)
    for base, directories, files in os.walk(destination):
        for name in directories + files:
            path = Path(base) / name
            if path.is_symlink():
                target = path.readlink()
                if target.is_relative_to(source):
                    path.unlink()
                    path.symlink_to(os.path.relpath(destination / target.relative_to(source), path.parent))


def _verify(envs, tree, arch):
    for name in ("drive_c/windows/system32", "dosdevices", "user.reg", "system.reg"):
        if (tree / name).resolve() != tree / name:
            raise Problem(tr("復元ポイントの保存先が変更されています。"))
    envs.verify(tree, arch)


def snapshot(envs, key):
    point = identifier()
    with envs.maintenance(key) as (env, source):
        if not source or env["phase"] != "ready":
            raise Problem(tr("初期化した環境を選んでください。"))
        with tempfile.TemporaryDirectory(dir=_root(envs)) as temp:
            base = Path(temp)
            tree = base / "prefix"
            _copy(source, tree)
            _verify(envs, tree, env["arch"])
            metadata = {k: env[k] for k in ("name", "runtime", "version", "windows", "arch")}
            # Do not reconnect user-selected shares without their ownership
            # records in the destination environment.
            letters = [item["letter"] for item in drives.entries(envs.store, source) if item["managed"]]
            if locations._owned(envs.store, key, source / "dosdevices/h:"):
                letters.append("H")
            for letter in letters:
                mount = tree / "dosdevices" / (letter.lower() + ":")
                if mount.is_symlink():
                    mount.unlink()
            runtime = envs.store.get("runtimes", env["runtime"])
            metadata["loader"], metadata["server"] = runtime["loader"], runtime["server"]
            metadata.update(created=datetime.now().isoformat(timespec="seconds"), point=point,
                            inode=tree.stat().st_ino, device=tree.stat().st_dev)
            (base / "manifest.json").write_text(json.dumps(metadata), encoding="utf-8")
            base.rename(base.parent / point)
    return metadata


def _read(envs, point):
    base = _root(envs) / checked_id(point)
    manifest = base / "manifest.json"
    tree = base / "prefix"
    if (manifest.resolve() != manifest or not manifest.is_file() or manifest.stat().st_size > 65536
            or not tree.is_dir() or tree.resolve() != tree):
        raise Problem(tr("復元ポイントの保存先が変更されています。"))
    try:
        env = json.loads(manifest.read_bytes())
        if not isinstance(env, dict) or not all(isinstance(env.get(k), str) for k in
                ("name", "runtime", "version", "windows", "arch", "created", "loader", "server")):
            raise ValueError
        if env["point"] != point or (tree.stat().st_dev, tree.stat().st_ino) != (env["device"], env["inode"]):
            raise ValueError
        return tree, env
    except (KeyError, ValueError) as exc:
        raise Problem(tr("復元ポイントの情報を読み取れません。")) from exc


def restore(envs, point):
    tree, env = _read(envs, point)
    _verify(envs, tree, env["arch"])
    with tempfile.TemporaryDirectory(dir=envs.paths.prefixes) as temp:
        staged = Path(temp) / "prefix"
        _copy(tree, staged)
        _verify(envs, staged, env["arch"])
        identity = staged.stat()
        with envs.store.transaction(write=True) as db:
            name = available_name(db, tr("{0} の復元", env["name"][:90]))
            runtime = db.execute(
                "SELECT id FROM runtimes WHERE loader=? AND server=? ORDER BY id=? DESC LIMIT 1",
                (env["loader"], env["server"], env["runtime"])).fetchone()
            if not runtime:
                raise Problem(tr("保存時の Wine が見つかりません。「ランタイム」で同じ Wine を登録してください。"))
            key = create_record(db, name, runtime[0], env["arch"], env["windows"])
            path = envs.paths.prefix(key)
            if os.path.lexists(path):
                raise Problem(tr("復元先が既に存在します。"))
            db.execute("UPDATE environments SET phase='ready', version=?, device=?, inode=? WHERE id=?",
                       (env["version"], identity.st_dev, identity.st_ino, key))
            staged.rename(path)
    return envs.store.get("environments", key)


def _subtitles(points):
    """Build display subtitles that distinguish snapshots sharing a name and timestamp."""
    counts = Counter((item["name"], item["created"]) for item in points)
    subtitles = {}
    for key, count in counts.items():
        group = [item for item in points if (item["name"], item["created"]) == key]
        if count == 1:
            item = group[0]
            subtitles[item["point"]] = item["created"].replace("T", " ")
            continue
        length = 8
        while length < len(group[0]["point"]) and len({item["point"][:length] for item in group}) < len(group):
            length += 1
        for item in group:
            timestamp = item["created"].replace("T", " ")
            subtitles[item["point"]] = f"{timestamp} · ID {item['point'][:length]}"
    return subtitles


def show(app):
    from .widgets import alert, button, listing, row, text
    from .workspace import task

    form = app.dialogs.form(tr("復元ポイント"), width=565, height=550)
    form.append(text(tr("インストールや更新の前に、すべての Windows アプリを閉じて環境を保存します。"
                        "C ドライブと設定をコピーするため、同じだけの空き容量が必要です。"
                        "Linux 側の文書、リンク先、WinHarbor の登録情報は含みません。")))
    form.append(text(tr("環境を保存"), "heading"))
    ready = [e for e in app.envs.list() if e["phase"] == "ready"]
    if not ready:
        form.append(text(tr("初期化済みの環境はありません。")))

    def create(key):
        def saved(_):
            form.close()
            show(app)

        task(app, form, tr("環境をコピー中…"), lambda _: snapshot(app.envs, key), saved)

    for env in ready:
        save = button(tr("保存"), lambda key=env["id"]: form.invoke(lambda: create(key)))
        form.append(listing(row(env["name"], controls=(save,))))

    def confirm(item, subtitle):
        def restored(new):
            app.dialogs.saved(form, tr("「{0}」に復元しました。", new["name"]))
            app.dialogs.discover(new)

        alert(form, tr("新しい環境に復元しますか？"),
              tr("復元元: {0} ({1})\n現在の環境は残ります。復元後に、使うアプリを選んでください。",
                 item["name"], subtitle),
              confirm=tr("復元"), destructive=False, action=lambda: task(
                  app, form, tr("復元中…"), lambda _: restore(app.envs, item["point"]), restored))

    form.append(text(tr("保存した環境"), "heading"))
    points = []
    for folder in _root(app.envs).iterdir():
        if len(folder.name) != 32:
            continue
        try:
            points.append(_read(app.envs, folder.name)[1])
        except (Problem, OSError) as exc:
            form.append(text(str(exc), "warning"))
    if not points:
        form.append(text(tr("復元ポイントはまだありません。")))
    subtitles = _subtitles(points)
    for item in sorted(points, key=lambda p: (p["created"], p["point"]), reverse=True):
        subtitle = subtitles[item["point"]]
        action = button(tr("復元"), lambda value=item, label=subtitle: form.invoke(lambda: confirm(value, label)))
        entry_row = row(item["name"], subtitle, controls=(action,))
        entry_row.set_tooltip_text(f"{item['name']} · {subtitle}\nID: {item['point']}")
        form.append(listing(entry_row))
    form.append(text(str(_root(app.envs)), "dim-label", selectable=True))
    form.present()
