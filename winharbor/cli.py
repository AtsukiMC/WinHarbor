"""Small CLI. GTK is loaded only by the GUI and interactive desktop entry."""

import argparse
import json
import os
import platform
import shlex
import sqlite3
import subprocess
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from . import (
    VERSION,
    components,
    diagnostics,
    discord,
    documents,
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
    digest,
    inspect_file,
    label,
    parse_arguments,
    unprivileged,
)
from .environments import Environments
from .jobs import TOOLS, WARNING, Jobs, phase_label, supervise
from .store import Store
from .xbox import Xbox


def _commands(parser):
    actions = parser.add_subparsers(dest="action", required=True)

    def make(action, help_text, key=False):
        cmd = actions.add_parser(action, help=help_text, description=help_text)
        if key:
            cmd.add_argument("key", help="名前または ID")
        return cmd
    return make


def _pc_options(command):
    command.add_argument("--iso", help="Windows 11 のインストール ISO")
    command.add_argument("--memory", type=int, choices=pc.MEMORY, default=8, help="メモリ（GiB）")
    command.add_argument("--online", action="store_true", help="仮想 PC から外部への接続を許可（NAT）")


def _menu_options(p):
    p.add_argument("--menu", action="store_true", help="Linux のアプリメニューにも追加")
    p.add_argument("--documents", choices=(*documents.TYPES, *documents.EXACT_TYPES),
                   metavar="種類", action="append",
                   help="右クリックの候補に追加する種類（.txt、.png、text、image など）。繰り返し指定可")


def _file_options(p, *, edit=False):
    location = p.add_mutually_exclusive_group()
    location.add_argument("-e", "--env", help="実行環境名または ID")
    if not edit:
        location.add_argument("--separate", action="store_true", help="このアプリ専用の環境を作成")
    p.add_argument("--name", help="アプリの表示名")
    p.add_argument("--game", action=argparse.BooleanOptionalAction, default=None, help="ゲーム用 DirectX を保存")
    p.add_argument("--cwd", help="作業フォルダー。空文字で既定値に戻す")
    p.add_argument("--args", type=parse_arguments, help='保存する引数の JSON 配列。例 \'["-a","文書 1"]\'')
    p.add_argument("--share-folder", action=argparse.BooleanOptionalAction, default=None,
                   help="同じフォルダー以下の未登録アプリにもこの環境を使う")
    if edit:
        p.add_argument("--path", help="変更後の実行ファイル")
        p.add_argument("--trust", action=argparse.BooleanOptionalAction, default=None,
                       help="このファイルに限りデスクトップからの確認を省略（SHA-256 で照合）")
    else:
        p.add_argument("path", help="ローカルの .exe / .msi")
        _menu_options(p)


def _wait_options(p):
    group = p.add_mutually_exclusive_group()
    group.add_argument("--detach", action="store_true", help="起動を確認したら戻る")
    group.add_argument("--wait-env", action="store_true", help="同じ環境の全プロセスが終了するまで待つ")
    return group


def parser():
    root = argparse.ArgumentParser(prog="winharbor", description="Windows アプリと実行環境を管理します。",
                                   epilog="open / run / deps install では -- の後に Windows 側の引数を指定できます。")
    root.add_argument("--version", action="version", version="WinHarbor " + VERSION)
    root.add_argument("--json", action="store_true", help="結果を JSON で出力")
    commands = root.add_subparsers(dest="group")
    gui = commands.add_parser("gui", help="管理画面を開く")
    gui.add_argument("--show", choices=("open", "games", "folders", "activity"),
                     help="ファイル選択、ゲーム、フォルダー、実行状況を直接表示")
    installer = commands.add_parser("install", help="自分のアカウントにインストール")
    installer.add_argument("--open-with", action=argparse.BooleanOptionalAction, default=None,
                           help="EXE・MSI・MSIX・AppX の候補に追加。既定が未指定の場合は OS の自動選択が変わることがあります")
    installer.add_argument("--quick-open", action=argparse.BooleanOptionalAction, default=None,
                           help="--open-with で選んだ EXE / MSI をすぐに起動。--no-quick-open で確認画面を使用")
    installer.add_argument("--zip", action=argparse.BooleanOptionalAction, default=None,
                           help="--open-with に ZIP も追加。必ず内容を確認してから展開")
    installer.add_argument("--text-files", action=argparse.BooleanOptionalAction, default=None,
                           help="--open-with にテキストと Markdown も追加。毎回 Windows アプリを選択")
    installer.add_argument("--choose-files", action=argparse.BooleanOptionalAction, default=None,
                           help="「Windows アプリで開く」を追加。文書や画像から使うアプリを毎回選べます")
    chooser = commands.add_parser("open-with", help="ファイルを開く Windows アプリを選択")
    chooser.add_argument("files", nargs="*", help="ローカルの文書、画像など。省略時はファイルを選択")
    commands.add_parser("uninstall", help="本体とメニュー登録を削除。環境やログは保持")
    links = commands.add_parser("claude-links", help="ブラウザーから Windows 版 Claude に戻る設定")
    links.add_argument("action", choices=("status", "auto", "enable", "disable"), nargs="?", default="status",
                       help="auto は Windows 版の実行中だけ連携。enable は常時受け付け、disable で解除")
    links.add_argument("-e", "--env", help="auto で使う Windows 環境")
    browser = _commands(commands.add_parser("links", help="ブラウザーから Windows アプリに戻る設定"))
    browser("list", "アプリに登録されたリンクを確認", True)
    browser("status", "ブラウザーの現在の戻り先を確認").add_argument("scheme")
    browser("enable", "アプリの起動中だけリンクを受け取る", True).add_argument("scheme")
    browser("disable", "指定した種類のリンクの連携を解除").add_argument("scheme")
    desktop = commands.add_parser("desktop", help="ファイルマネージャーから開く")
    desktop.add_argument("--quick", action="store_true", help=argparse.SUPPRESS)
    desktop.add_argument("--document", nargs="*", help=argparse.SUPPRESS)
    source = desktop.add_mutually_exclusive_group()
    source.add_argument("path", nargs="?")
    source.add_argument("--app", help="メニューから登録済みアプリの ID で開く")
    portable = _commands(commands.add_parser("portable", help="ZIP で配布された Windows アプリを追加"))
    portable("info", "アプリの候補と展開サイズを表示").add_argument("path")
    add = portable("add", "ZIP を展開して登録。アプリは起動しない")
    add.add_argument("path")
    add.add_argument("--exe", help="ZIP 内の EXE の相対パス。候補が複数ある場合は必須")
    add.add_argument("--name", help="表示名")
    add.add_argument("--game", action="store_true", help="ゲームに追加し、起動時にゲーム用 DirectX を使用")
    _menu_options(add)
    place = add.add_mutually_exclusive_group()
    place.add_argument("-e", "--env", help="使用する実行環境")
    place.add_argument("--separate", action="store_true", help="専用の環境を新規作成")
    op = commands.add_parser("open", help="ローカルの EXE / MSI / ZIP / 署名付き Win32 MSIX を開く")
    op.add_argument("path")
    op.add_argument("--exe", help="ZIP 内の EXE の相対パス。候補が複数ある場合は必須")
    target = op.add_mutually_exclusive_group()
    target.add_argument("-e", "--env", help="使用する実行環境")
    target.add_argument("--separate", action="store_true", help="未登録のアプリ専用の環境を作成")
    _wait_options(op)
    run = commands.add_parser("run", help="登録済みのアプリを起動")
    run.add_argument("key")
    run.add_argument("--file", action="append", default=[], metavar="PATH",
                     help="Linux のファイルかフォルダーを Windows のパスで渡す（複数指定可）")
    folders = _commands(commands.add_parser("folders", help="Linux と Windows のファイルを開く場所"))
    for name, help_text in (("list", "両方から開けるフォルダーを表示"), ("path", "Windows でのパスを調べる"),
                            ("locate", "Windows のパスに対応する Linux の場所を調べる"),
                            ("pin", "Linux のフォルダーを Windows にも表示"), ("unpin", "追加したドライブの表示を解除"),
                            ("connect", "ホームを H ドライブに表示"), ("disconnect", "H ドライブの表示を解除")):
        folder = folders(name, help_text)
        hint = {"locate": "指定するとその保存先だけを検索", "path": "省略すると保存先に合わせて変換"}
        folder.add_argument("-e", "--env", help=hint.get(name, "省略すると標準の実行環境"))
        if name in ("path", "locate", "pin"):
            folder.add_argument("path")
        elif name == "unpin":
            folder.add_argument("drive", help="一覧に表示されるドライブ名（例 P:）")
    _wait_options(run)
    for launch in (op, run):
        launch.add_argument("--original", action="store_true", help="互換性の案内を省いて選択したファイルを Wine で実行")
        launch.add_argument("--game", action=argparse.BooleanOptionalAction, default=None,
                            help="今回だけゲーム用 DirectX の有無を指定")
    env = _commands(commands.add_parser("env", help="実行環境の管理"))
    env("list", "実行環境の一覧").add_argument("--deleted", action="store_true")
    default = env("default", "標準の環境を表示または選択")
    choice = default.add_mutually_exclusive_group()
    choice.add_argument("key", nargs="?", help="標準にする既存の 64 bit 環境")
    choice.add_argument("--auto", action="store_true", help="次回に新しい標準環境を作成")
    choice.add_argument("--separate", action="store_true", help="新規登録をアプリごとに分ける")
    env("prepare", "標準の Windows 環境を用意する").add_argument("--runtime", help="作成時の Wine")
    tool = env("tool", "環境のデスクトップや標準ツールを開く")
    tool.add_argument("key", choices=tuple(TOOLS))
    tool.add_argument("-e", "--env", help="省略すると標準環境")
    _wait_options(tool)
    create = env("create", "実行環境を作成。初回起動時に初期化", True)
    create.add_argument("--runtime", default="system")
    create.add_argument("--arch", choices=("win64", "win32"), default="win64")
    create.add_argument("--windows", choices=("win10", "win11"), default="win10")
    env("init", "実行環境を初期化または再試行", True)
    from .fonts import RENDERING, SCALES
    fonts = env("fonts", "文字の大きさと描画を確認・調整", True)
    fonts.add_argument("--scale", type=int, choices=SCALES, help="表示倍率（％）")
    fonts.add_argument("--render", choices=tuple(RENDERING), help="auto は Linux に従う、lcd は RGB、gray はグレー")
    fonts.add_argument("--repair", action="store_true", help="未登録の日本語の代替書体を補う")
    fonts.add_argument("--reset", action="store_true", help="WinHarbor で変更した表示倍率と描画方法を元に戻す")
    env("path", "環境の保存先を表示", True)
    edit = env("edit", "実行環境を変更", True)
    edit.add_argument("--name")
    edit.add_argument("--runtime", help="未初期化時のみ変更可能")
    edit.add_argument("--windows", choices=("win10", "win11"))
    edit.add_argument("--accept-update", action="store_true", help="Wine の更新を承認。事前にバックアップしてください")
    env("delete", "実行環境と登録を削除済みに移す（復元可能）", True)
    env("restore", "削除済みの実行環境を復元", True)
    env("purge", "削除済みの実行環境の全データを完全に削除", True).add_argument(
        "--confirm-id", required=True, help="完全削除する環境の ID を入力")
    env("stop", "環境内の全プロセスを強制停止。未保存のデータは失われます", True).add_argument(
        "--yes", required=True, action="store_true")
    runtime = _commands(commands.add_parser("runtime", help="Wine の登録と確認"))
    runtime("list", "利用可能な Wine を確認")
    add = runtime("add", "信頼する Wine を登録（版の確認のため実行します）", True)
    add.add_argument("loader")
    add.add_argument("--server", default="", help="wineserver の絶対パス")
    runtime("remove", "ランタイムの登録だけを削除", True)
    comp = _commands(commands.add_parser("component", help="追加機能をユーザー領域に導入"))
    comp("list", "追加機能と導入状態")
    fetch = comp("install", "指定した配布物を取得し SHA-256 を検査して展開")
    fetch.add_argument("key", choices=tuple(components.CATALOG))
    fetch.add_argument("--from-dir", help="通信せず、指定フォルダーの配布物を検査して使用")
    pkg = _commands(commands.add_parser("package", help="Windows アプリの確認と導入"))
    pkg("info", "パッケージ情報を読む（未検証、実行なし）").add_argument("path")
    add_package = pkg("import", "署名と中身を検証して Win32 アプリを登録する")
    add_package.add_argument("path")
    add_package.add_argument("-e", "--env", help="導入先の環境名または ID")
    line = pkg("line", "Windows 版 LINE の公式セットアップを取得・検証して開く")
    location = line.add_mutually_exclusive_group()
    location.add_argument("-e", "--env", help="導入先の環境名または ID")
    location.add_argument("--separate", action="store_true", help="LINE 専用の環境を新しく作成")
    line.add_argument("--reinstall", action="store_true", help="同じ版がある場合もセットアップを開く")
    line.add_argument("--from-dir", help="本体入りの LineInst.exe があるフォルダー")
    _wait_options(line).add_argument("--verify-only", action="store_true", help="取得・検証だけを行い、実行しない")
    client = pkg("discord", "Windows 版 Discord を専用の環境に追加（Wine 11 と Wine Mono を必要に応じて取得）")
    client.add_argument("path", help="公式の DiscordSetup.exe")
    client.add_argument("--from-dir", help="Wine や Wine Mono などの配布ファイルがあるフォルダー")
    client.add_argument("--with-updates", action="store_true", help="Discord 公式の初回更新ファイルを準備（約 158 MB）")
    pkg("claude", "Windows 版 Claude 19.9903.1 を取得・照合して登録する").add_argument("-e", "--env")
    pkg("restore-claude", "保存済みの Windows 版 Claude を照合して再登録する").add_argument("-e", "--env")
    game = _commands(commands.add_parser("games", help="Windows のゲーム、Steam、Xbox PC アプリ"))
    game("list", "登録したゲームと Steam・Heroic のインストール済みゲーム")
    game("scan", "指定フォルダーでゲームの候補を探す。起動や登録はしません").add_argument("folder")
    game("check-steam", "Steam の起動に必要な機能を確認（Steam 本体は起動しません）")
    game("install-steam", "Flathub から Steam と必要な部品をこのアカウントに追加")
    gpu = game("gpu", "ゲーム用 DirectX の GPU 一覧と設定").add_mutually_exclusive_group()
    gpu.add_argument("--use", help="Vulkan に表示された GPU 名")
    gpu.add_argument("--auto", action="store_true", help="自動選択に戻す")
    game("steam", "Steam または指定した App ID のゲームを開く").add_argument("target", nargs="?")
    game("file", "EXE からゲームを特定し、管理元の Steam または Heroic で起動").add_argument("path")
    xbox = game("xbox", "この PC の Windows で Xbox を開く準備をする。初回は ISO を指定")
    _pc_options(xbox)
    target = xbox.add_mutually_exclusive_group()
    target.add_argument("target", nargs="?", help="Xbox または Microsoft Store の商品ページ")
    target.add_argument("--installed", metavar="NAME", help="Windows に導入済みのゲームをスタートメニューの名前で指定")
    game("xbox-cloud", "指定した Xbox Cloud Gaming のゲームページを開く").add_argument("target")
    shortcut = game("add", "ゲームを登録", True)
    target = shortcut.add_mutually_exclusive_group(required=True)
    target.add_argument("target", nargs="?", help="Steam App ID、Steam・Xbox・Microsoft Store の商品 URL、またはクラウド用 URL")
    target.add_argument("--installed", action="store_true", help="Windows のスタートメニューにある名前で登録")
    game("remove", "ゲームの登録だけを解除", True)
    game("run", "ゲームの起動を依頼", True)
    machine = _commands(commands.add_parser("pc", help="任意の Windows 仮想 PC（QEMU/KVM）"))
    machine("status", "仮想 PC の状態と不足しているもの")
    machine("powerdown", "仮想 PC の電源ボタンを押す")
    machine("logs", "仮想 PC の起動ログを表示")
    machine("send", "起動中の Windows に読み取り専用 CD でファイルを渡す").add_argument("path")
    boot = machine("start", "仮想 PC を起動。初回は ISO を指定")
    _pc_options(boot)
    boot.add_argument("--file", help="Windows に渡す EXE、MSI、MSIX、AppX")
    app = _commands(commands.add_parser("app", help="アプリの管理"))
    app("list", "登録済みのアプリ")
    _file_options(app("add", "ファイルを登録する"))
    _file_options(app("edit", "アプリの設定を変更する", True), edit=True)
    app("remove", "アプリの登録だけを解除", True)
    shortcut = app("shortcut", "Linux のアプリメニューに追加", True)
    menu = shortcut.add_mutually_exclusive_group()
    menu.add_argument("--remove", action="store_true", help="メニューから外す")
    menu.add_argument("--documents", choices=(*documents.OPTIONS, *documents.EXACT_TYPES),
                      metavar="種類", action="append",
                      help="右クリックの候補に追加する種類（.txt、.png、text、image など）。繰り返し指定可。none は全解除")
    shortcut.add_argument("--multiple", action=argparse.BooleanOptionalAction, default=None,
                          help="複数の文書を一度に渡す。--no-multiple で一つずつ開く")
    discover = app("discover", "インストール済みのアプリを検索")
    discover.add_argument("key", nargs="?", help="実行環境の名前または ID（省略時はすべて）")
    discover.add_argument("--menu", action="store_true", help="アプリ画面に自動表示する候補のみ")
    deps = _commands(commands.add_parser("deps", help="環境ごとの依存ソフトウェア"))
    deps("list", "導入履歴と Windows の登録情報", True)
    deps("catalog", "選択できる Microsoft の依存ソフトと検証情報を表示")
    setup = deps("setup", "Microsoft 公式の依存ソフトを取得・検証してセットアップを開く", True)
    setup.add_argument("product", choices=redistributables.CATALOG)
    setup.add_argument("--from-dir", help="EXE・検証用証明書・署名検証ツールの配布ファイルがあるフォルダー")
    _wait_options(setup).add_argument("--verify-only", action="store_true",
                                      help="インストーラーを取得・検証して保存。実行はしない")
    mono = deps("mono", "この環境に合う Wine Mono を追加（.NET Framework 用）", True)
    mono.add_argument("--from-dir", help="Wine Mono の配布 MSI があるフォルダー")
    mono.add_argument("--verify-only", action="store_true", help="MSI を取得・検証して保存。実行はしない")
    _wait_options(mono)
    mono.set_defaults(wait_env=True)  # Wait for registry verification unless explicitly detached.
    install = deps("install", "信頼できるローカルのインストーラーで依存ソフトを導入", True)
    install.add_argument("path")
    install.add_argument("--name", required=True)
    _wait_options(install)
    stop = commands.add_parser("stop", help="選んだアプリだけに終了を依頼")
    stop.add_argument("key", help="status に表示される実行 ID")
    stop.add_argument("--force", action="store_true", help="この起動だけを強制停止。未保存の作業は失われます")
    stop.add_argument("--yes", action="store_true", help="強制停止に同意")
    status = commands.add_parser("status", help="実行中の処理と終了待ちを表示")
    status.add_argument("--all", action="store_true", help="最近終了した処理も表示")
    status.add_argument("-e", "--env")
    logs = commands.add_parser("logs", help="ログを表示。ID 省略時は最新のログ")
    logs.add_argument("key", nargs="?")
    explain = commands.add_parser("diagnose", help="最近の実行で確認した問題と対処法を表示")
    explain.add_argument("key", nargs="?")
    return root


def _line_command(env, separate=False):
    if separate or (env and env["arch"] != "win64"):
        return "winharbor package line --separate"
    return "winharbor package line" + (f' -e {checked_id(env["id"])}' if env else "")


def _dispatch(opts, store, extra):
    envs, apps, jobs = Environments(store), Applications(store), Jobs(store)
    group, action = opts.group, getattr(opts, "action", None)
    key = getattr(opts, "key", None)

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
        raise Problem("追加引数は open / run / deps install でのみ指定できます。")
    if group in ("open", "run") or group == "deps" and action in ("install", "setup", "mono"):
        print(WARNING, file=sys.stderr)
    def progress(message):
        if not opts.json:
            print(message, file=sys.stderr)

    if (group, action) == ("package", "line"):
        if not opts.verify_only:
            print(WARNING, file=sys.stderr)
            target = store.get("environments", opts.env) if opts.env else envs.standard()
            if not opts.separate:
                line_setup.check_environment(target)
                if not opts.reinstall and line_setup.installed_issue(store, target):
                    raise Problem(f"{line_setup.CLIENT_HINT}\n再インストールする場合は --reinstall を指定してください。")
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
            return {"name": opts.scheme, "phase": "連携を解除しました"}
        app = store.get("apps", key)
        if action == "list":
            browser.recover(store)
            rules = desktop.browser_rules(store)
            return [{"name": name, "phase": "自動" if rules.get(name, {}).get("app") == app["id"] else "未設定"}
                    for name in browser.candidates(store, app)]
        browser.allow(store, app, opts.scheme)
        return {"name": opts.scheme, "phase": "起動中のみ連携します"}
    if group == "claude-links":
        from .desktop import routing_status, set_claude_links
        if action == "auto":
            from .browser import allow
            env = store.get("environments", opts.env) if opts.env else None
            targets = [a for a in packages.registered_claude(store) if not env or a["environment"] == env["id"]]
            if len(targets) != 1:
                raise Problem("Windows 版 Claude を登録し、複数ある場合は --env で指定してください。")
            allow(store, store.get("apps", targets[0]["id"]), "claude")
        elif action == "status":
            from .browser import recover
            recover(store, "claude")
        else:
            set_claude_links(store, action == "enable")
        return dict(routing_status(store, "claude"), name="Windows 版 Claude のログイン")
    if group == "pc":
        machine = pc.Machine(store)
        if action == "send":
            return machine.send(opts.path, progress=progress)
        if action == "start":
            return machine.start(iso=opts.iso, file=opts.file, memory=opts.memory, online=opts.online, progress=progress)
        return {"status": machine.status, "powerdown": machine.powerdown, "logs": machine.log}[action]()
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
        raise Problem("--exe は ZIP の中の実行ファイルを選ぶときに使います。")
    if group == "package" or (group == "open" and Path(opts.path).suffix.lower() in packages.SUFFIXES):
        package = packages.preview(opts.path)
        if action == "info":
            return {**asdict(package), "verified": False}
        if getattr(opts, "separate", False):
            raise Problem("MSIX には事前に作成した環境を -e で指定してください。")
        added = packages.import_package(store, package, environment=opts.env, progress=progress)
        if group == "package":
            return added
        return watch(jobs.run(store.get("apps", added["id"]), extra, game=opts.game))
    if group in ("open", "run"):
        info = inspect_file(record["path"] if record else opts.path)
        if (not opts.original and not getattr(opts, "separate", False)
                and diagnostics.line_issue(apps, info, environment=getattr(opts, "env", None))):
            raise Problem(f"{line_setup.CLIENT_HINT}\n選択したファイルを試す場合は --original を指定してください。")
        kind = None if opts.original else diagnostics.kind(info)
        if kind == "xbox-game":
            raise Problem("Xbox のゲーム用フォルダーまたは起動ツールです。ゲーム サービスが必要な版は Wine では起動できません。"
                          "winharbor games list でほかの配布元の版を探せます。"
                          "元のファイルを Wine で開く場合は --original を指定してください。")
        if kind == "xbox":
            raise Problem("Xbox PC アプリには Windows が必要です。winharbor games xbox を使うか、"
                          "Windows を起動して winharbor pc send でセットアップを渡してください。"
                          "元のファイルを Wine で開く場合は --original を指定してください。")
        if kind == "line":
            target, _ = apps.suggest(info, getattr(opts, "env", None))
            command = _line_command(target, getattr(opts, "separate", False))
            raise Problem("LINE の小型セットアップは Wine で終了することがあります。"
                          f"{command} で公式の本体入りセットアップを開けます。"
                          "元のファイルを開くには --original を指定してください。")
        if kind == "discord":
            if existing := discord.registered(store):
                raise Problem(f'追加済みです。Windows 版 Discord は winharbor run {existing["id"]} で開けます。'
                              "元のセットアップを実行するには --original を指定してください。")
            raise Problem(f"Windows 版 Discord は winharbor package discord {shlex.quote(info.path)} で追加できます。"
                          "元のセットアップを実行するには --original を指定してください。")
        if kind == "claude":
            existing = next(packages.registered_claude(store), None)
            if existing:
                raise Problem(f'Claude は「{existing["env_name"]}」に登録済みです。'
                              f'本体を起動するには winharbor run {existing["id"]} を使用してください。'
                              "元のセットアップを実行するには --original を指定してください。")
            cached = jobs.cached_claude(info.path)
            action = f"package import {shlex.quote(str(cached))}" if cached else "package claude"
            raise Problem(f"{diagnostics.CLAUDE_HINT}\n署名検証を準備して winharbor {action} を使用できます。"
                          "元のセットアップを実行するには --original を指定してください。")
        if record:
            return watch(jobs.run(record, extra, expected=info, game=opts.game, files=getattr(opts, "file", ())))
        return watch(jobs.open(info, environment=opts.env, extra=extra, fresh=opts.separate, game=opts.game))
    if group == "folders":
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
    if group == "games":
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
                    "phase": "起動前の確認に成功しました" if client in ("flatpak", "winharbor") else "導入済み"}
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
                raise Problem("Steam または Heroic のインストール済みゲームを特定できません。")
            return games.launch(store, game["platform"], game["target"], client=game["client"])
        return games.launch(store, action, opts.target)
    if group == "app":
        if action == "list":
            return apps.list()
        if action == "add":
            return apps.add(inspect_file(opts.path), opts.env, name=opts.name, cwd=opts.cwd,
                            args=opts.args if opts.args is not None else (), share=opts.share_folder,
                            fresh=opts.separate, game=opts.game, menu=opts.menu,
                            file_types=",".join(opts.documents) if opts.documents else None)
        if action == "edit":
            return apps.edit(key, name=opts.name, environment=opts.env, path=opts.path, cwd=opts.cwd,
                             args=opts.args, share=opts.share_folder, trust=opts.trust, game=opts.game)
        if action == "discover":
            env = store.get("environments", key) if key else None
            return apps.discover(env, menu_only=opts.menu, warn=lambda message: print(message, file=sys.stderr))
        if action == "shortcut":
            selected = ",".join(opts.documents) if opts.documents else None
            return apps.shortcut(key, remove=opts.remove, documents=selected, multiple=opts.multiple)
        return apps.remove(key)
    if group == "deps":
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
                return {"name": item.title, "phase": "SHA-256 検証済み（未実行）", "path": info.path,
                        "sha256": item.source.sha256}
            return watch(wine_mono.start(jobs, env, item, info))
        if action == "setup":
            info = redistributables.prepare(store, env, opts.product, local=opts.from_dir, progress=progress)
            if opts.verify_only:
                product = redistributables.CATALOG[opts.product]
                return {"name": product.title, "phase": "署名検証済み（未実行）", "path": info.path,
                        "sha256": product.source.sha256}
            return watch(redistributables.start(jobs, env, opts.product, info))
        info = inspect_file(opts.path)
        apps.suggest(info, env["id"])  # Enforce ownership of paths inside managed C: drives.
        return watch(jobs.submit(env, info, dependency=opts.name, extra=extra))
    if group == "stop":
        if opts.force != opts.yes:
            raise Problem("強制停止には --force と --yes の両方が必要です。保存していない作業は失われます。")
        if not jobs.stop(key, force=opts.force):
            raise Problem("閉じられるウィンドウがありません。アプリ内から終了してください。")
        return {"id": key, "message": "強制停止を要求しました。" if opts.force else "終了を依頼しました。"}
    if group == "status":
        env_id = store.get("environments", opts.env)["id"] if opts.env else None
        return jobs.list(active=not opts.all, environment=env_id)
    if group in ("logs", "diagnose"):
        if not key:
            latest = jobs.list(limit=1)
            if not latest:
                raise Problem("まだログがありません。")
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
    raise Problem("不明なコマンドです。--help を確認してください。")


def _format(row):
    if "started" in row:
        when = datetime.fromtimestamp(row["started"]).strftime("%m/%d %H:%M")
        status = phase_label(row)
        code = "" if row["code"] is None else f'  exit={row["code"]}'
        return f'{row["id"]}  {when}  {row["env_name"]}  {row["title"]}  {status}{code}  {row["error"]}'.strip()
    if "render" in row and "scale" in row:
        from .fonts import RENDERING
        return f'{row["name"]}  {row["scale"]}%  {RENDERING[row["render"]]}  未登録の代替書体 {row["missing"]} 件'
    if "shared" in row and "windows" in row:
        label = row["windows"] if row.get("available", True) else f'{row["letter"]}:（利用できません）'
        return f'{row["name"]}  {row["path"]}  ↔  {label}'
    columns = ("id", "name", "env_name", "runtime_name", "arch", "windows", "phase",
               "version", "path", "prefix", "loader", "server", "platform", "target", "message", "error")
    return "  ".join(str(row[k]) for k in columns
                     if row.get(k) and not (k == "name" and row.get("id") == row[k]))


def _desktop_requirements():
    """Give people who launched the archive without a terminal a way forward."""
    try:
        host = platform.freedesktop_os_release()
    except OSError:
        host = {}
    systems = {host.get("ID"), *host.get("ID_LIKE", "").split()}
    if systems & {"debian", "ubuntu"}:
        packages = "python3-gi、gir1.2-gtk-4.0、gir1.2-adw-1"
    elif "fedora" in systems:
        packages = "python3-gobject、gobject-introspection、gtk4、libadwaita"
    elif "arch" in systems:
        packages = "python-gobject、gtk4、libadwaita"
    else:
        packages = "PyGObject、GTK 4.10 以上、libadwaita 1.4 以上"
    message = ("WinHarbor の画面を表示できません。Linux のソフトウェア管理画面で次のパッケージを"
               "インストールまたは更新し、もう一度開いてください。\n\n" + packages)
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        for tool, *args in (("/usr/bin/zenity", "--error", "--no-markup", "--title=WinHarbor", "--text", message),
                            ("/usr/bin/kdialog", "--title", "WinHarbor", "--error", message)):
            if os.access(tool, os.X_OK):
                try:
                    subprocess.Popen([tool, *args], stdin=subprocess.DEVNULL, start_new_session=True)
                    break
                except OSError:
                    continue
    return message


def main(argv=None):
    os.umask(0o077)
    argv = list(sys.argv[1:] if argv is None else argv)
    # argparse includes invalid arguments in errors. Never expose a login URI.
    if argv[:1] == ["_claude-link"]:
        from .claude_links import receive
        return receive(argv[1:])
    if argv[:1] == ["_app-link"]:
        from .browser import receive
        return receive(argv[1:])
    extra = []
    if "--" in argv and (argv and argv[0] not in ("desktop", "open-with")):
        index = argv.index("--")
        argv, extra = argv[:index], argv[index + 1:]
    try:
        unprivileged()
        if len(argv) == 2 and argv[0] == "_worker":
            return supervise(argv[1])
        opts = parser().parse_args(argv)
        failure = None
        document = None
        if opts.group == "desktop" and opts.document and not opts.app:
            raise Problem("文書を開くアプリを指定してください。")
        if opts.group == "desktop" and (opts.app or opts.path and Path(opts.path).suffix.lower() in (".exe", ".msi")):
            try:
                jobs = Jobs(Store())
                if opts.app:
                    registered = jobs.store.get("apps", checked_id(opts.app))
                    opts.path = registered["path"]
                    if opts.document:
                        from .desktop import document_settings
                        group, multiple = document_settings(jobs.store, opts.app, verify=True)
                        selection = documents.Selection.authorized(group, opts.document, multiple=multiple)
                        if diagnostics.is_installer(registered):
                            raise Problem("インストーラーには文書を渡せません。")
                        document = (registered, selection)
                info = inspect_file(opts.path)
                _, record = jobs.apps.suggest(info)
                if opts.app and (not record or record["id"] != opts.app):
                    raise Problem("メニューの登録とアプリが一致しません。アプリ設定を確認してください。")
                if document and document[0] != record:
                    raise Problem("アプリの登録内容が変わりました。もう一度選択してください。")
                if opts.app and not document and not diagnostics.is_installer(record) and jobs.present_existing(record):
                    return 0
                if (record and record["trusted"] and record["trusted"] == digest(info)
                        and diagnostics.kind(info) not in diagnostics.ASSISTED
                        and not diagnostics.line_issue(jobs.apps, info)):
                    files = document[1].checked_paths() if document else []
                    job = jobs.wait(jobs.run(record, expected=info, desktop=True, files=files), mode="started")
                    if not job["error"] and not job["code"]:
                        return 0
                    raise Problem(job["error"] or f'終了値 {job["code"]}')
            except (Problem, OSError, sqlite3.Error, ValueError) as exc:
                # Surface errors from a file manager even without a terminal.
                failure = str(exc)
        if opts.group in (None, "gui", "desktop", "open-with"):
            try:
                from .ui import launch
            except (ImportError, ValueError) as exc:
                raise Problem(f"{_desktop_requirements()}\n{exc}") from exc
            return launch(getattr(opts, "path", None), failure=failure, quick=getattr(opts, "quick", False),
                          document=document, show=getattr(opts, "show", None) if opts.group == "gui" else None,
                          choose_files=opts.files if opts.group == "open-with" else None)
        if opts.group in ("install", "uninstall"):
            from .desktop import install
            result = install(remove=opts.group == "uninstall", advertise=getattr(opts, "open_with", None),
                             quick=getattr(opts, "quick_open", None), archives=getattr(opts, "zip", None),
                             text_files=getattr(opts, "text_files", None), choose_files=getattr(opts, "choose_files", None))
        else:
            result = _dispatch(opts, Store(), extra)
        if opts.json or opts.group == "deps" and opts.action == "list":
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif opts.group == "games" and opts.action == "list":
            print("Steam  " + (", ".join(result["clients"]) or "未導入"))
            for row in result["local"] + result["saved"] + result["installed"] + result["heroic"]:
                print(_format(row))
            for detail in result["errors"]:
                print(detail, file=sys.stderr)
        elif opts.group == "games" and opts.action == "scan":
            for row in result["candidates"]:
                print(_format(row), row["detail"])
            if not result["candidates"]:
                print("ゲームの候補はありません。")
            for detail in result["notes"]:
                print(detail, file=sys.stderr)
        elif opts.group == "games" and opts.action == "gpu":
            print("ゲーム用 DirectX  " + result["name"])
            for item in result["devices"]:
                print(f'{item["name"]}  ·  Vulkan {item["version"]}  ·  {item["driver"]}')
            if result["message"]:
                print(result["message"], file=sys.stderr)
        elif opts.group == "portable" and opts.action == "info":
            print(f'{result["name"]}  ·  展開後 {result["expanded"]:,} バイト')
            for candidate in result["executables"]:
                print(f'{candidate["arch"]}  {candidate["path"]}')
            if not result["executables"]:
                print("対応するアプリの本体が見つかりません。")
        elif opts.group == "package" and opts.action == "info":
            print(_format(result) + "  （署名未検証）")
            print("\n".join(result["executables"]))
        elif isinstance(result, list):
            print("\n".join(_format(r) for r in result) if result else "該当する項目はありません。")
        elif isinstance(result, dict):
            print(_format(result))
        elif result is not None:
            print(result)
        if isinstance(result, dict) and "started" in result:
            if (result["phase"] in ("failed", "lost") or result.get("error")) and not result["code"]:
                return 1
            return max(0, result["code"] or 0) if (result["code"] or 0) >= 0 else 1
        return 0
    except (Problem, OSError, sqlite3.Error, ValueError) as exc:
        print(f"WinHarbor: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("待機を中断しました。起動済みのアプリは実行を続けます。", file=sys.stderr)
        return 130
