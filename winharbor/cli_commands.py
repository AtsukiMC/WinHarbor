"""Execute parsed commands with the same application, runtime and job services as the GUI."""

import shlex
import sys
from dataclasses import asdict
from pathlib import Path

from . import (
    components,
    diagnostics,
    discord,
    game_scan,
    games,
    graphics,
    line_setup,
    packages,
    pc,
    redistributables,
    steam_runtime,
    wine_mono,
)
from .apps import Applications
from .common import (
    Problem,
    checked_id,
    inspect_file,
    label,
)
from .environments import Environments
from .i18n import tr
from .jobs import WARNING, Jobs, phase_label
from .xbox import Xbox


def _line_command(env, separate=False):
    if separate or (env and env["arch"] != "win64"):
        return "winharbor package line --separate"
    return "winharbor package line" + (f' -e {checked_id(env["id"])}' if env else "")


def _links(opts, store):
    group = opts.group
    action = getattr(opts, "action", None)
    key = getattr(opts, "key", None)
    if group == "links":
        from . import browser, desktop
        if action == "status":
            browser.recover(store, opts.scheme)
            return dict(desktop.routing_status(store, opts.scheme), name=opts.scheme)
        if action == "disable":
            if opts.scheme == "claude":
                desktop.set_claude_links(store, False)
            else:
                desktop.save_rule(store, opts.scheme, None)
            return {"name": opts.scheme, "phase": tr("連携を解除しました")}
        app = store.get("apps", key)
        if action == "list":
            browser.recover(store)
            rules = desktop.browser_rules(store)
            return [{"name": name, "phase": tr("自動") if rules.get(name, {}).get("app") == app["id"] else tr("未設定")}
                    for name in browser.candidates(store, app)]
        browser.allow(store, app, opts.scheme)
        return {"name": opts.scheme, "phase": tr("起動中のみ連携します")}
    if group == "claude-links":
        from .desktop import routing_status, set_claude_links
        if action == "auto":
            from .browser import allow
            env = store.get("environments", opts.env) if opts.env else None
            targets = [a for a in packages.registered_claude(store) if not env or a["environment"] == env["id"]]
            if len(targets) != 1:
                raise Problem(tr("Windows 版 Claude を登録し、複数ある場合は --env で指定してください。"))
            allow(store, store.get("apps", targets[0]["id"]), "claude")
        elif action == "status":
            from .browser import recover
            recover(store, "claude")
        else:
            set_claude_links(store, action == "enable")
        return dict(routing_status(store, "claude"), name=tr("Windows 版 Claude のログイン"))
    raise Problem(tr("不明なコマンドです。--help を確認してください。"))


def _pc(opts, store, progress):
    action = getattr(opts, "action", None)
    machine = pc.Machine(store)
    if action == "send":
        return machine.send(opts.path, progress=progress)
    if action == "start":
        return machine.start(iso=opts.iso, file=opts.file, memory=opts.memory, online=opts.online, progress=progress)
    return {"status": machine.status, "powerdown": machine.powerdown, "logs": machine.log}[action]()


def _launch(opts, store, extra, envs, apps, jobs, watch, progress):
    group = opts.group
    action = getattr(opts, "action", None)
    key = getattr(opts, "key", None)
    if (group, action) == ("package", "line"):
        if not opts.verify_only:
            print(WARNING, file=sys.stderr)
            target = store.get("environments", opts.env) if opts.env else envs.standard()
            if not opts.separate:
                line_setup.check_environment(target)
                if not opts.reinstall and line_setup.installed_issue(store, target):
                    raise Problem(tr("{0}\n再インストールする場合は --reinstall を指定してください。", line_setup.CLIENT_HINT))
        info = line_setup.prepare(store, local=opts.from_dir, progress=progress)
        if opts.verify_only:
            return {"name": "LINE", "version": line_setup.VERSION, "path": info.path, "sha256": line_setup.FULL.sha256}
        return watch(line_setup.start(jobs, info, environment=opts.env, separate=opts.separate))
    if (group, action) == ("package", "discord"):
        print(WARNING, file=sys.stderr)
        plan = discord.plan(store, inspect_file(opts.path))
        return discord.install(store, plan, local=opts.from_dir, with_updates=opts.with_updates, progress=progress)
    if (group, action) == ("package", "claude"):
        return packages.install_claude(store, environment=opts.env, progress=progress)
    if (group, action) == ("package", "restore-claude"):
        from .claude_links import restore
        return restore(store, opts.env)
    record = store.get("apps", key) if group == "run" else None
    if group == "portable" or group == "open" and Path(opts.path).suffix.casefold() == ".zip":
        from . import archives, portable
        archive = archives.preview(opts.path)
        if action == "info":
            return archive.details()
        record = portable.add(store, archive, member=opts.exe, environment=opts.env, separate=opts.separate,
                              name=getattr(opts, "name", None), game=group == "portable" and opts.game,
                              menu=getattr(opts, "menu", False),
                              file_types=",".join(getattr(opts, "documents", None) or ()) or None, progress=progress)
        if group == "portable":
            return record
    elif group == "open" and opts.exe is not None:
        raise Problem(tr("--exe は ZIP の中の実行ファイルを選ぶときに使います。"))
    if group == "package" or (group == "open" and Path(opts.path).suffix.lower() in packages.SUFFIXES):
        package = packages.preview(opts.path)
        if action == "info":
            return {**asdict(package), "verified": False}
        if getattr(opts, "separate", False):
            raise Problem(tr("MSIX には事前に作成した環境を -e で指定してください。"))
        added = packages.import_package(store, package, environment=opts.env, progress=progress)
        if group == "package":
            return added
        return watch(jobs.run(store.get("apps", added["id"]), extra, game=opts.game))
    if group in ("open", "run"):
        info = inspect_file(record["path"] if record else opts.path)
        if (not opts.original and not getattr(opts, "separate", False)
                and diagnostics.line_issue(apps, info, environment=getattr(opts, "env", None))):
            raise Problem(tr("{0}\n選択したファイルを試す場合は --original を指定してください。", line_setup.CLIENT_HINT))
        kind = None if opts.original else diagnostics.kind(info)
        if kind == "xbox-game":
            raise Problem(tr("Xbox のゲーム用フォルダーまたは起動ツールです。ゲーム サービスが必要な版は Wine では起動できません。"
                          "winharbor games list でほかの配布元の版を探せます。"
                          "元のファイルを Wine で開く場合は --original を指定してください。"))
        if kind == "xbox":
            raise Problem(tr("Xbox PC アプリには Windows が必要です。winharbor games xbox を使うか、"
                          "Windows を起動して winharbor pc send でセットアップを渡してください。"
                          "元のファイルを Wine で開く場合は --original を指定してください。"))
        if kind == "line":
            target, _ = apps.suggest(info, getattr(opts, "env", None))
            command = _line_command(target, getattr(opts, "separate", False))
            raise Problem(tr("LINE の小型セットアップは Wine で終了することがあります。{0} で公式の本体入りセットアップを開けます。元のファイルを開くには --original を指定してください。", command))
        if kind == "discord":
            if existing := discord.registered(store):
                raise Problem(tr("追加済みです。Windows 版 Discord は winharbor run {0} で開けます。元のセットアップを実行するには --original を指定してください。", existing['id']))
            raise Problem(tr("Windows 版 Discord は winharbor package discord {0} で追加できます。元のセットアップを実行するには --original を指定してください。", shlex.quote(info.path)))
        if kind == "claude":
            existing = next(packages.registered_claude(store), None)
            if existing:
                raise Problem(tr("Claude は「{0}」に登録済みです。本体を起動するには winharbor run {1} を使用してください。元のセットアップを実行するには --original を指定してください。", existing['env_name'], existing['id']))
            cached = jobs.cached_claude(info.path)
            action = f"package import {shlex.quote(str(cached))}" if cached else "package claude"
            raise Problem(tr("{0}\n署名検証を準備して winharbor {1} を使用できます。元のセットアップを実行するには --original を指定してください。", diagnostics.CLAUDE_HINT, action))
        if record:
            return watch(jobs.run(record, extra, expected=info, game=opts.game, files=getattr(opts, "file", ())))
        return watch(jobs.open(info, environment=opts.env, extra=extra, fresh=opts.separate, game=opts.game))
    raise Problem(tr("不明なコマンドです。--help を確認してください。"))


def _folders(opts, store, envs):
    action = getattr(opts, "action", None)
    from .locations import Folders
    folders = Folders(envs)
    if action == "list":
        return folders.places(opts.env)["items"]
    if action == "path":
        return folders.convert(opts.env, opts.path)
    if action == "locate":
        return folders.locate(opts.env, opts.path)
    if action == "pin":
        from .drives import selection
        return folders.pin(opts.env, selection(store, opts.path))
    if action == "unpin":
        return folders.unpin(opts.env, opts.drive)
    return folders.home_drive(opts.env, connect=action == "connect")


def _environments(opts, store, envs, jobs, watch):
    group = opts.group
    action = getattr(opts, "action", None)
    key = getattr(opts, "key", None)
    if group == "env":
        if action == "list":
            return envs.list(archived=opts.deleted)
        if action == "default":
            if key or opts.separate or opts.auto:
                return envs.set_default(key, separate=opts.separate)
            return envs.defaults()
        if action == "prepare":
            return watch(jobs.submit(envs.standard(create=True, runtime=opts.runtime)))
        if action == "tool":
            return watch(jobs.tool(key, opts.env))
        if action == "create":
            return envs.create(key, opts.runtime, opts.arch, opts.windows)
        if action == "path":
            return str(store.paths.prefix(store.get("environments", key)["id"]))
        if action == "fonts":
            from . import fonts
            if opts.scale or opts.render or opts.reset or opts.repair:
                return fonts.change(envs, key, scale=opts.scale, render=opts.render, repair=opts.repair, reset=opts.reset)
            return fonts.describe(envs, key)
        if action == "init":
            return watch(jobs.submit(store.get("environments", key)))
        if action == "edit":
            return envs.configure(key, name=opts.name, windows=opts.windows, runtime=opts.runtime,
                                  accept_update=opts.accept_update)
        if action in ("delete", "restore"):
            return envs.archive(key, restore=action == "restore")
        if action == "purge":
            return envs.purge(key, opts.confirm_id)
        if action == "stop":
            return envs.stop(key)
    if group == "runtime":
        if action == "list":
            return envs.runtimes(probe=True)
        if action == "add":
            return envs.register(key, opts.loader, opts.server)
        return envs.unregister(key)
    if group == "component":
        if action == "list":
            return components.describe(store)
        return components.install(store, key, local=opts.from_dir,
                                  progress=lambda msg: print(msg, file=sys.stderr) if not opts.json else None)
    raise Problem(tr("不明なコマンドです。--help を確認してください。"))


def _games(opts, store, jobs, progress):
    action = getattr(opts, "action", None)
    key = getattr(opts, "key", None)
    if action == "xbox":
        request = Xbox(title=label(opts.installed)) if opts.installed is not None else Xbox.request(opts.target)
        return pc.Machine(store).xbox(request, iso=opts.iso, memory=opts.memory,
                                      online=opts.online, progress=progress)
    if action == "xbox-cloud":
        return games.launch(store, "xbox", games.xbox_url(opts.target))
    if action == "scan":
        return game_scan.scan(opts.folder)
    if action == "list":
        return games.library(store)
    if action == "install-steam":
        return steam_runtime.install(store, progress)
    if action == "check-steam":
        client, _ = games.steam_command(store)
        return {"name": f"Steam ({client})", "client": client,
                "phase": tr("起動前の確認に成功しました") if client in ("flatpak", "winharbor") else tr("導入済み")}
    if action == "gpu":
        return graphics.gpu(store, select="" if opts.auto else opts.use)
    if action == "add":
        return games.bookmark(store, key, opts.target, installed=opts.installed)
    if action == "remove":
        return games.forget(store, key)
    if action == "run":
        if any(game["id"] == key for game in games.local_games(store)):
            print(WARNING, file=sys.stderr)
            return jobs.wait(jobs.run(store.get("apps", key)), mode="started")
        return games.run_saved(store, key)
    if action == "file":
        game = games.game_for_file(store, inspect_file(opts.path))
        if not game:
            raise Problem(tr("Steam または Heroic のインストール済みゲームを特定できません。"))
        return games.launch(store, game["platform"], game["target"], client=game["client"])
    return games.launch(store, action, opts.target)


def _applications(opts, store, apps):
    action = getattr(opts, "action", None)
    key = getattr(opts, "key", None)
    if action == "list":
        return apps.list()
    if action == "add":
        return apps.add(inspect_file(opts.path), opts.env, name=opts.name, cwd=opts.cwd,
                        args=opts.args if opts.args is not None else (), share=opts.share_folder,
                        fresh=opts.separate, game=opts.game, menu=opts.menu, app_controls=opts.app_controls,
                        file_types=",".join(opts.documents) if opts.documents else None)
    if action == "edit":
        return apps.edit(key, name=opts.name, environment=opts.env, path=opts.path, cwd=opts.cwd,
                         args=opts.args, share=opts.share_folder, trust=opts.trust, game=opts.game,
                         app_controls=opts.app_controls)
    if action == "discover":
        env = store.get("environments", key) if key else None
        return apps.discover(env, menu_only=opts.menu, warn=lambda message: print(message, file=sys.stderr))
    if action == "shortcut":
        selected = ",".join(opts.documents) if opts.documents else None
        return apps.shortcut(key, remove=opts.remove, documents=selected, multiple=opts.multiple)
    return apps.remove(key)


def _dependencies(opts, store, extra, apps, jobs, watch, progress):
    action = getattr(opts, "action", None)
    key = getattr(opts, "key", None)
    if action == "catalog":
        return redistributables.catalog()
    env = store.get("environments", key)
    if action == "list":
        from .inventory import inventory
        return inventory(store, env)
    if action == "mono":
        item = wine_mono.select(store, env)
        info = wine_mono.prepare(store, env, item, local=opts.from_dir, progress=progress)
        if opts.verify_only:
            return {"name": item.title, "phase": tr("SHA-256 検証済み（未実行）"), "path": info.path,
                    "sha256": item.source.sha256}
        return watch(wine_mono.start(jobs, env, item, info))
    if action == "setup":
        info = redistributables.prepare(store, env, opts.product, local=opts.from_dir, progress=progress)
        if opts.verify_only:
            product = redistributables.CATALOG[opts.product]
            return {"name": product.title, "phase": tr("署名検証済み（未実行）"), "path": info.path,
                    "sha256": product.source.sha256}
        return watch(redistributables.start(jobs, env, opts.product, info))
    info = inspect_file(opts.path)
    apps.suggest(info, env["id"])  # Enforce ownership of paths inside managed C: drives.
    return watch(jobs.submit(env, info, dependency=opts.name, extra=extra))


def _activity(opts, store, jobs):
    group = opts.group
    key = getattr(opts, "key", None)
    if group == "stop":
        if opts.force != opts.yes:
            raise Problem(tr("強制停止には --force と --yes の両方が必要です。保存していない作業は失われます。"))
        if not jobs.stop(key, force=opts.force):
            raise Problem(tr("閉じられるウィンドウがありません。アプリ内から終了してください。"))
        return {"id": key, "message": tr("強制停止を要求しました。") if opts.force else tr("終了を依頼しました。")}
    if group == "status":
        env_id = store.get("environments", opts.env)["id"] if opts.env else None
        return jobs.list(active=not opts.all, environment=env_id)
    if group in ("logs", "diagnose"):
        if not key:
            latest = jobs.list(limit=1)
            if not latest:
                raise Problem(tr("まだログがありません。"))
            key = latest[0]["id"]
        if group == "diagnose":
            report = jobs.report(key)
            report.pop("output")
            job = store.get("jobs", key)
            if report["message"] == diagnostics.LINE_HINT:
                targets = store.query("SELECT id,arch FROM environments WHERE id=? AND archived=0", job["environment"])
                if targets:
                    report["message"] += "  " + _line_command(targets[0])
            cached = jobs.cached_claude(job["path"])
            if cached:
                report["path"] = str(cached)
            return report
        return jobs.log(key)
    raise Problem(tr("不明なコマンドです。--help を確認してください。"))


def dispatch(opts, store, extra):
    envs, apps, jobs = Environments(store), Applications(store), Jobs(store)
    group, action = opts.group, getattr(opts, "action", None)

    def watch(job):
        mode = "started" if getattr(opts, "detach", False) else (
            "session" if getattr(opts, "wait_env", False) else "parent")

        def progress(row):
            if not opts.json:
                print(f'{row["title"]}  {phase_label(row)}', file=sys.stderr, flush=True)

        result = jobs.wait(job, mode=mode, progress=progress)
        # The parent can fail long before a shared wineserver becomes idle.
        # Return its diagnosis without changing how long the worker stays alive.
        if result["phase"] == "draining" and result["code"] and not result["error"]:
            result["error"] = jobs.report(job)["message"]
        return result

    if extra and group not in ("open", "run") and (group, action) != ("deps", "install"):
        raise Problem(tr("追加引数は open / run / deps install でのみ指定できます。"))
    if group in ("open", "run") or group == "deps" and action in ("install", "setup", "mono"):
        print(WARNING, file=sys.stderr)

    def progress(message):
        if not opts.json:
            print(message, file=sys.stderr)

    if group in ("links", "claude-links"):
        return _links(opts, store)
    if group == "pc":
        return _pc(opts, store, progress)
    if group in ("open", "run", "portable", "package"):
        return _launch(opts, store, extra, envs, apps, jobs, watch, progress)
    if group == "folders":
        return _folders(opts, store, envs)
    if group in ("env", "runtime", "component"):
        return _environments(opts, store, envs, jobs, watch)
    if group == "games":
        return _games(opts, store, jobs, progress)
    if group == "app":
        return _applications(opts, store, apps)
    if group == "deps":
        return _dependencies(opts, store, extra, apps, jobs, watch, progress)
    if group in ("stop", "status", "logs", "diagnose"):
        return _activity(opts, store, jobs)
    raise Problem(tr("不明なコマンドです。--help を確認してください。"))
