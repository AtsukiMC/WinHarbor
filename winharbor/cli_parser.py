"""Define command arguments by feature without importing GTK."""

import argparse

from . import (
    VERSION,
    components,
    documents,
    pc,
    redistributables,
)
from .common import (
    parse_arguments,
)
from .i18n import tr
from .jobs import TOOLS


def _commands(parser):
    actions = parser.add_subparsers(dest="action", required=True)

    def make(action, help_text, key=False, key_help=None):
        cmd = actions.add_parser(action, help=help_text, description=help_text)
        if key:
            cmd.add_argument("key", help=key_help or tr("名前または ID"))
        return cmd
    return make


def _pc_options(command):
    command.add_argument("--iso", help=tr("Windows 11 のインストール ISO"))
    command.add_argument("--memory", type=int, choices=pc.MEMORY, default=8, help=tr("メモリ（GiB）"))
    command.add_argument("--online", action="store_true", help=tr("仮想 PC から外部への接続を許可（NAT）"))


def _menu_options(p):
    p.add_argument("--menu", action="store_true", help=tr("Linux のアプリメニューにも追加"))
    p.add_argument("--documents", choices=(*documents.TYPES, *documents.EXACT_TYPES),
                   metavar=tr("種類"), action="append",
                   help=tr("右クリックの候補に追加する種類（.txt、.png、text、image など）。繰り返し指定可"))


def _file_options(p, *, edit=False):
    location = p.add_mutually_exclusive_group()
    location.add_argument("-e", "--env", help=tr("実行環境名または ID"))
    if not edit:
        location.add_argument("--separate", action="store_true", help=tr("このアプリ専用の環境を作成"))
    p.add_argument("--name", help=tr("アプリの表示名"))
    p.add_argument("--game", action=argparse.BooleanOptionalAction, default=None, help=tr("ゲーム用 DirectX を保存"))
    p.add_argument("--cwd", help=tr("作業フォルダー。空文字で既定値に戻す"))
    p.add_argument("--args", type=parse_arguments, help=tr('保存する引数の JSON 配列。例 \'["-a","文書 1"]\''))
    p.add_argument("--app-controls", action=argparse.BooleanOptionalAction, default=None,
                   help=tr("アプリ独自のタイトルバーを優先（X11）"))
    p.add_argument("--share-folder", action=argparse.BooleanOptionalAction, default=None,
                   help=tr("同じフォルダー以下の未登録アプリにもこの環境を使う"))
    if edit:
        p.add_argument("--path", help=tr("変更後の実行ファイル"))
        p.add_argument("--trust", action=argparse.BooleanOptionalAction, default=None,
                       help=tr("このファイルに限りデスクトップからの確認を省略（SHA-256 で照合）"))
    else:
        p.add_argument("path", help=tr("ローカルの .exe / .msi"))
        _menu_options(p)


def _wait_options(p):
    group = p.add_mutually_exclusive_group()
    group.add_argument("--detach", action="store_true", help=tr("起動を確認したら戻る"))
    group.add_argument("--wait-env", action="store_true", help=tr("同じ環境の全プロセスが終了するまで待つ"))
    return group


def _desktop(commands):
    group = commands.add_parser("file-set", help=tr("保存したファイルセットを開く"))
    group.add_argument("key")
    gui = commands.add_parser("gui", help=tr("管理画面を開く"))
    gui.add_argument("--show", choices=("open", "games", "folders", "activity"),
                     help=tr("ファイル選択、ゲーム、フォルダー、実行状況を直接表示"))
    installer = commands.add_parser("install", help=tr("自分のアカウントにインストール"))
    installer.add_argument("--open-with", action=argparse.BooleanOptionalAction, default=None,
                           help=tr("EXE・MSI・MSIX・AppX の候補に追加。既定が未指定の場合は OS の自動選択が変わることがあります"))
    installer.add_argument("--quick-open", action=argparse.BooleanOptionalAction, default=None,
                           help=tr("--open-with で選んだ EXE / MSI をすぐに起動。--no-quick-open で確認画面を使用"))
    installer.add_argument("--zip", action=argparse.BooleanOptionalAction, default=None,
                           help=tr("--open-with に ZIP も追加。必ず内容を確認してから展開"))
    installer.add_argument("--text-files", action=argparse.BooleanOptionalAction, default=None,
                           help=tr("--open-with にテキストと Markdown も追加。毎回 Windows アプリを選択"))
    installer.add_argument("--choose-files", action=argparse.BooleanOptionalAction, default=None,
                           help=tr("「Windows アプリで開く」を追加。文書や画像から使うアプリを毎回選べます"))
    chooser = commands.add_parser("open-with", help=tr("ファイルを開く Windows アプリを選択"))
    chooser.add_argument("files", nargs="*", help=tr("ローカルの文書、画像など。省略時はファイルを選択"))
    commands.add_parser("uninstall", help=tr("本体とメニュー登録を削除。環境やログは保持"))
    links = commands.add_parser("claude-links", help=tr("ブラウザーから Windows 版 Claude に戻る設定"))
    links.add_argument("action", choices=("status", "auto", "enable", "disable"), nargs="?", default="status",
                       help=tr("auto は Windows 版の実行中だけ連携。enable は常時受け付け、disable で解除"))
    links.add_argument("-e", "--env", help=tr("auto で使う Windows 環境"))
    browser = _commands(commands.add_parser("links", help=tr("ブラウザーから Windows アプリに戻る設定")))
    browser("list", tr("アプリに登録されたリンクを確認"), True)
    browser("status", tr("ブラウザーの現在の戻り先を確認")).add_argument("scheme")
    browser("enable", tr("アプリの起動中だけリンクを受け取る"), True).add_argument("scheme")
    browser("disable", tr("指定した種類のリンクの連携を解除")).add_argument("scheme")
    desktop = commands.add_parser("desktop", help=tr("ファイルマネージャーから開く"))
    desktop.add_argument("--quick", action="store_true", help=argparse.SUPPRESS)
    desktop.add_argument("--document", nargs="*", help=argparse.SUPPRESS)
    source = desktop.add_mutually_exclusive_group()
    source.add_argument("path", nargs="?")
    source.add_argument("--app", help=tr("メニューから登録済みアプリの ID で開く"))


def _launch(commands):
    portable = _commands(commands.add_parser("portable", help=tr("ZIP で配布された Windows アプリを追加")))
    portable("info", tr("アプリの候補と展開サイズを表示")).add_argument("path")
    add = portable("add", tr("ZIP を展開して登録。アプリは起動しない"))
    add.add_argument("path")
    add.add_argument("--exe", help=tr("ZIP 内の EXE の相対パス。候補が複数ある場合は必須"))
    add.add_argument("--name", help=tr("表示名"))
    add.add_argument("--game", action="store_true", help=tr("ゲームに追加し、起動時にゲーム用 DirectX を使用"))
    _menu_options(add)
    place = add.add_mutually_exclusive_group()
    place.add_argument("-e", "--env", help=tr("使用する実行環境"))
    place.add_argument("--separate", action="store_true", help=tr("専用の環境を新規作成"))
    op = commands.add_parser("open", help=tr("ローカルの EXE / MSI / ZIP / 署名付き Win32 MSIX を開く"))
    op.add_argument("path")
    op.add_argument("--exe", help=tr("ZIP 内の EXE の相対パス。候補が複数ある場合は必須"))
    target = op.add_mutually_exclusive_group()
    target.add_argument("-e", "--env", help=tr("使用する実行環境"))
    target.add_argument("--separate", action="store_true", help=tr("未登録のアプリ専用の環境を作成"))
    _wait_options(op)
    run = commands.add_parser("run", help=tr("登録済みのアプリを起動"))
    run.add_argument("key")
    run.add_argument("--file", action="append", default=[], metavar="PATH",
                     help=tr("Linux のファイルかフォルダーを Windows のパスで渡す（複数指定可）"))
    folders = _commands(commands.add_parser("folders", help=tr("Linux と Windows のファイルを開く場所")))
    for name, help_text in (("list", tr("両方から開けるフォルダーを表示")), ("path", tr("Windows でのパスを調べる")),
                            ("locate", tr("Windows のパスに対応する Linux の場所を調べる")),
                            ("pin", tr("Linux のフォルダーを Windows にも表示")), ("unpin", tr("追加したドライブの表示を解除")),
                            ("connect", tr("ホームを H ドライブに表示")), ("disconnect", tr("H ドライブの表示を解除"))):
        folder = folders(name, help_text)
        hint = {"locate": tr("指定するとその保存先だけを検索"), "path": tr("省略すると保存先に合わせて変換")}
        folder.add_argument("-e", "--env", help=hint.get(name, tr("省略すると標準の実行環境")))
        if name in ("path", "locate", "pin"):
            folder.add_argument("path")
        elif name == "unpin":
            folder.add_argument("drive", help=tr("一覧に表示されるドライブ名（例 P:）"))
    _wait_options(run)
    for launch in (op, run):
        launch.add_argument("--original", action="store_true", help=tr("互換性の案内を省いて選択したファイルを Wine で実行"))
        launch.add_argument("--game", action=argparse.BooleanOptionalAction, default=None,
                            help=tr("今回だけゲーム用 DirectX の有無を指定"))


def _environments(commands):
    env = _commands(commands.add_parser("env", help=tr("実行環境の管理")))
    env("list", tr("実行環境の一覧")).add_argument("--deleted", action="store_true")
    default = env("default", tr("標準の環境を表示または選択"))
    choice = default.add_mutually_exclusive_group()
    choice.add_argument("key", nargs="?", help=tr("標準にする既存の 64 bit 環境"))
    choice.add_argument("--auto", action="store_true", help=tr("次回に新しい標準環境を作成"))
    choice.add_argument("--separate", action="store_true", help=tr("新規登録をアプリごとに分ける"))
    env("prepare", tr("標準の Windows 環境を用意する")).add_argument("--runtime", help=tr("作成時の Wine"))
    tool = env("tool", tr("環境のデスクトップや標準ツールを開く"))
    tool.add_argument("key", choices=tuple(TOOLS))
    tool.add_argument("-e", "--env", help=tr("省略すると標準環境"))
    _wait_options(tool)
    create = env("create", tr("実行環境を作成。初回起動時に初期化"), True)
    create.add_argument("--runtime", default="system")
    create.add_argument("--arch", choices=("win64", "win32"), default="win64")
    create.add_argument("--windows", choices=("win10", "win11"), default="win10")
    env("init", tr("実行環境を初期化または再試行"), True)
    from .fonts import RENDERING, SCALES
    fonts = env("fonts", tr("文字の大きさと描画を確認・調整"), True)
    fonts.add_argument("--scale", type=int, choices=SCALES, help=tr("表示倍率（％）"))
    fonts.add_argument("--render", choices=tuple(RENDERING), help=tr("auto は Linux に従う、lcd は RGB、gray はグレー"))
    fonts.add_argument("--repair", action="store_true", help=tr("未登録の日本語の代替書体を補う"))
    fonts.add_argument("--reset", action="store_true", help=tr("WinHarbor で変更した表示倍率と描画方法を元に戻す"))
    env("path", tr("環境の保存先を表示"), True)
    edit = env("edit", tr("実行環境を変更"), True)
    edit.add_argument("--name")
    edit.add_argument("--runtime", help=tr("未初期化時のみ変更可能"))
    edit.add_argument("--windows", choices=("win10", "win11"))
    edit.add_argument("--accept-update", action="store_true", help=tr("Wine の更新を承認。事前にバックアップしてください"))
    env("delete", tr("実行環境と登録を削除済みに移す（復元可能）"), True)
    env("restore", tr("削除済みの実行環境を復元"), True)
    env("purge", tr("削除済みの実行環境の全データを完全に削除"), True).add_argument(
        "--confirm-id", required=True, help=tr("完全削除する環境の ID を入力"))
    env("stop", tr("環境内の全プロセスを強制停止。未保存のデータは失われます"), True).add_argument(
        "--yes", required=True, action="store_true")
    runtime = _commands(commands.add_parser("runtime", help=tr("Wine の登録と確認")))
    runtime("list", tr("利用可能な Wine を確認"))
    add = runtime("add", tr("信頼する Wine を登録（版の確認のため実行します）"), True)
    add.add_argument("loader")
    add.add_argument("--server", default="", help=tr("wineserver の絶対パス"))
    runtime("remove", tr("ランタイムの登録だけを削除"), True)
    comp = _commands(commands.add_parser("component", help=tr("追加機能をユーザー領域に導入")))
    comp("list", tr("追加機能と導入状態"))
    fetch = comp("install", tr("指定した配布物を取得し SHA-256 を検査して展開"))
    fetch.add_argument("key", choices=tuple(components.CATALOG))
    fetch.add_argument("--from-dir", help=tr("通信せず、指定フォルダーの配布物を検査して使用"))


def _packages(commands):
    pkg = _commands(commands.add_parser("package", help=tr("Windows アプリの確認と導入")))
    pkg("info", tr("パッケージ情報を読む（未検証、実行なし）")).add_argument("path")
    add_package = pkg("import", tr("署名と中身を検証して Win32 アプリを登録する"))
    add_package.add_argument("path")
    add_package.add_argument("-e", "--env", help=tr("導入先の環境名または ID"))
    line = pkg("line", tr("Windows 版 LINE の公式セットアップを取得・検証して開く"))
    location = line.add_mutually_exclusive_group()
    location.add_argument("-e", "--env", help=tr("導入先の環境名または ID"))
    location.add_argument("--separate", action="store_true", help=tr("LINE 専用の環境を新しく作成"))
    line.add_argument("--reinstall", action="store_true", help=tr("同じ版がある場合もセットアップを開く"))
    line.add_argument("--from-dir", help=tr("本体入りの LineInst.exe があるフォルダー"))
    _wait_options(line).add_argument("--verify-only", action="store_true", help=tr("取得・検証だけを行い、実行しない"))
    client = pkg("discord", tr("Windows 版 Discord を専用の環境に追加（Wine 11 と Wine Mono を必要に応じて取得）"))
    client.add_argument("path", help=tr("公式の DiscordSetup.exe"))
    client.add_argument("--from-dir", help=tr("Wine や Wine Mono などの配布ファイルがあるフォルダー"))
    client.add_argument("--with-updates", action="store_true", help=tr("Discord 公式の初回更新ファイルを準備（約 158 MB）"))
    pkg("claude", tr("Windows 版 Claude 19.9903.1 を取得・照合して登録する")).add_argument("-e", "--env")
    pkg("restore-claude", tr("保存済みの Windows 版 Claude を照合して再登録する")).add_argument("-e", "--env")


def _games(commands):
    game = _commands(commands.add_parser("games", help=tr("Windows のゲーム、Steam、Xbox PC アプリ")))
    game("list", tr("登録したゲームと Steam・Heroic のインストール済みゲーム"))
    game("scan", tr("指定フォルダーでゲームの候補を探す。起動や登録はしません")).add_argument("folder")
    game("check-steam", tr("Steam の起動に必要な機能を確認（Steam 本体は起動しません）"))
    game("install-steam", tr("Flathub から Steam と必要な部品をこのアカウントに追加"))
    gpu = game("gpu", tr("ゲーム用 DirectX の GPU 一覧と設定")).add_mutually_exclusive_group()
    gpu.add_argument("--use", help=tr("Vulkan に表示された GPU 名"))
    gpu.add_argument("--auto", action="store_true", help=tr("自動選択に戻す"))
    game("steam", tr("Steam または指定した App ID のゲームを開く")).add_argument("target", nargs="?")
    game("file", tr("EXE からゲームを特定し、管理元の Steam または Heroic で起動")).add_argument("path")
    xbox = game("xbox", tr("この PC の Windows で Xbox を開く準備をする。初回は ISO を指定"))
    _pc_options(xbox)
    target = xbox.add_mutually_exclusive_group()
    target.add_argument("target", nargs="?", help=tr("Xbox または Microsoft Store の商品ページ"))
    target.add_argument("--installed", metavar="NAME", help=tr("Windows に導入済みのゲームをスタートメニューの名前で指定"))
    game("xbox-cloud", tr("指定した Xbox Cloud Gaming のゲームページを開く")).add_argument("target")
    shortcut = game("add", tr("ゲームを登録"), True, key_help=tr("ゲームの表示名"))
    target = shortcut.add_mutually_exclusive_group(required=True)
    target.add_argument("target", nargs="?", help=tr("Steam App ID、Steam・Xbox・Microsoft Store の商品 URL、またはクラウド用 URL"))
    target.add_argument("--installed", action="store_true", help=tr("Windows のスタートメニューにある名前で登録"))
    game("remove", tr("ゲームの登録だけを解除"), True, key_help=tr("登録 ID（games list で確認）"))
    game("run", tr("ゲームの起動を依頼"), True, key_help=tr("ゲーム ID（games list で確認）"))
    machine = _commands(commands.add_parser("pc", help=tr("任意の Windows 仮想 PC（QEMU/KVM）")))
    machine("status", tr("仮想 PC の状態と不足しているもの"))
    machine("powerdown", tr("仮想 PC の電源ボタンを押す"))
    machine("logs", tr("仮想 PC の起動ログを表示"))
    machine("send", tr("起動中の Windows に読み取り専用 CD でファイルを渡す")).add_argument("path")
    boot = machine("start", tr("仮想 PC を起動。初回は ISO を指定"))
    _pc_options(boot)
    boot.add_argument("--file", help=tr("Windows に渡す EXE、MSI、MSIX、AppX"))


def _applications(commands):
    app = _commands(commands.add_parser("app", help=tr("アプリの管理")))
    app("list", tr("登録済みのアプリ"))
    _file_options(app("add", tr("ファイルを登録する")))
    _file_options(app("edit", tr("アプリの設定を変更する"), True), edit=True)
    app("remove", tr("アプリの登録だけを解除"), True)
    shortcut = app("shortcut", tr("Linux のアプリメニューに追加"), True)
    menu = shortcut.add_mutually_exclusive_group()
    menu.add_argument("--remove", action="store_true", help=tr("メニューから外す"))
    menu.add_argument("--documents", choices=(*documents.OPTIONS, *documents.EXACT_TYPES),
                      metavar=tr("種類"), action="append",
                      help=tr("右クリックの候補に追加する種類（.txt、.png、text、image など）。繰り返し指定可。none は全解除"))
    shortcut.add_argument("--multiple", action=argparse.BooleanOptionalAction, default=None,
                          help=tr("複数の文書を一度に渡す。--no-multiple で一つずつ開く"))
    discover = app("discover", tr("インストール済みのアプリを検索"))
    discover.add_argument("key", nargs="?", help=tr("実行環境の名前または ID（省略時はすべて）"))
    discover.add_argument("--menu", action="store_true", help=tr("アプリ画面に自動表示する候補のみ"))


def _dependencies(commands):
    deps = _commands(commands.add_parser("deps", help=tr("環境ごとの依存ソフトウェア")))
    deps("list", tr("導入履歴と Windows の登録情報"), True)
    catalog = deps("catalog", tr("選択できる Microsoft の依存ソフトと検証情報を表示"))
    catalog.epilog = tr("配布元 URL、サイズ、SHA-256 の検証情報は winharbor --json deps catalog で確認できます。")
    setup = deps("setup", tr("Microsoft 公式の依存ソフトを取得・検証してセットアップを開く"), True)
    setup.add_argument("product", choices=redistributables.CATALOG)
    setup.add_argument("--from-dir", help=tr("EXE・検証用証明書・署名検証ツールの配布ファイルがあるフォルダー"))
    _wait_options(setup).add_argument("--verify-only", action="store_true",
                                      help=tr("インストーラーを取得・検証して保存。実行はしない"))
    mono = deps("mono", tr("この環境に合う Wine Mono を追加（.NET Framework 用）"), True)
    mono.add_argument("--from-dir", help=tr("Wine Mono の配布 MSI があるフォルダー"))
    mono.add_argument("--verify-only", action="store_true", help=tr("MSI を取得・検証して保存。実行はしない"))
    _wait_options(mono)
    mono.set_defaults(wait_env=True)  # Wait for registry verification unless explicitly detached.
    install = deps("install", tr("信頼できるローカルのインストーラーで依存ソフトを導入"), True)
    install.add_argument("path")
    install.add_argument("--name", required=True)
    _wait_options(install)


def _activity(commands):
    stop = commands.add_parser("stop", help=tr("選んだアプリだけに終了を依頼"))
    stop.add_argument("key", help=tr("status に表示される実行 ID"))
    stop.add_argument("--force", action="store_true", help=tr("この起動だけを強制停止。未保存の作業は失われます"))
    stop.add_argument("--yes", action="store_true", help=tr("強制停止に同意"))
    status = commands.add_parser("status", help=tr("実行中の処理と終了待ちを表示"))
    status.add_argument("--all", action="store_true", help=tr("最近終了した処理も表示"))
    status.add_argument("-e", "--env")
    logs = commands.add_parser("logs", help=tr("ログを表示。ID 省略時は最新のログ"))
    logs.add_argument("key", nargs="?")
    explain = commands.add_parser("diagnose", help=tr("最近の実行で確認した問題と対処法を表示"))
    explain.add_argument("key", nargs="?")


def parser():
    root = argparse.ArgumentParser(prog="winharbor", description=tr("Windows アプリと実行環境を管理します。"),
                                   epilog=tr("open / run / deps install では -- の後に Windows 側の引数を指定できます。"))
    root.add_argument("--version", action="version", version="WinHarbor " + VERSION)
    root.add_argument("--json", action="store_true", help=tr("結果を JSON で出力"))
    commands = root.add_subparsers(dest="group")
    _desktop(commands)
    _launch(commands)
    _environments(commands)
    _packages(commands)
    _games(commands)
    _applications(commands)
    _dependencies(commands)
    _activity(commands)
    return root
