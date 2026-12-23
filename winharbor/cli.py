"""Small CLI. GTK is loaded only by the GUI and interactive desktop entry."""

import json
import os
import platform
import sqlite3
import subprocess
import sys
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

from . import (
    diagnostics,
    documents,
)
from .cli_commands import dispatch
from .cli_parser import parser
from .common import (
    Problem,
    checked_id,
    digest,
    inspect_file,
    unprivileged,
)
from .i18n import source_messages, tr
from .jobs import Jobs, phase_label, supervise
from .store import Store


def _format(row):
    if "started" in row:
        when = datetime.fromtimestamp(row["started"]).strftime("%m/%d %H:%M")
        status = phase_label(row)
        code = "" if row["code"] is None else f'  exit={row["code"]}'
        return f'{row["id"]}  {when}  {row["env_name"]}  {row["title"]}  {status}{code}  {row["error"]}'.strip()
    if "render" in row and "scale" in row:
        from .fonts import RENDERING
        return tr("{0}  {1}%  {2}  未登録の代替書体 {3} 件", row['name'], row['scale'], RENDERING[row['render']], row['missing'])
    if "shared" in row and "windows" in row:
        label = row["windows"] if row.get("available", True) else tr("{0}:（利用できません）", row['letter'])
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
        packages = tr("PyGObject、GTK 4.10 以上、libadwaita 1.4 以上")
    message = (tr("WinHarbor の画面を表示できません。Linux のソフトウェア管理画面で次のパッケージを"
               "インストールまたは更新し、もう一度開いてください。\n\n") + packages)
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
            raise Problem(tr("文書を開くアプリを指定してください。"))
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
                            raise Problem(tr("インストーラーには文書を渡せません。"))
                        document = (registered, selection)
                info = inspect_file(opts.path)
                _, record = jobs.apps.suggest(info)
                if opts.app and (not record or record["id"] != opts.app):
                    raise Problem(tr("メニューの登録とアプリが一致しません。アプリ設定を確認してください。"))
                if document and document[0] != record:
                    raise Problem(tr("アプリの登録内容が変わりました。もう一度選択してください。"))
                if opts.app and not document and not diagnostics.is_installer(record) and jobs.present_existing(record):
                    return 0
                if (record and record["trusted"] and record["trusted"] == digest(info)
                        and diagnostics.kind(info) not in diagnostics.ASSISTED
                        and not diagnostics.line_issue(jobs.apps, info)):
                    files = document[1].checked_paths() if document else []
                    job = jobs.wait(jobs.run(record, expected=info, desktop=True, files=files), mode="started")
                    if not job["error"] and not job["code"]:
                        return 0
                    raise Problem(job["error"] or tr("終了値 {0}", job['code']))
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
        # Scripts rely on the original Japanese phase and name fields. Preserve
        # them at the source so user-provided names and paths remain untouched.
        as_json = opts.json or (opts.group == "deps" and opts.action == "list")
        with source_messages() if as_json else nullcontext():
            if opts.group in ("install", "uninstall"):
                from .desktop import install
                result = install(remove=opts.group == "uninstall", advertise=getattr(opts, "open_with", None),
                                 quick=getattr(opts, "quick_open", None), archives=getattr(opts, "zip", None),
                                 text_files=getattr(opts, "text_files", None), choose_files=getattr(opts, "choose_files", None))
            else:
                result = dispatch(opts, Store(), extra)
        if as_json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif opts.group == "games" and opts.action == "list":
            print("Steam  " + (", ".join(result["clients"]) or tr("未導入")))
            for row in result["local"] + result["saved"] + result["installed"] + result["heroic"]:
                print(_format(row))
            for detail in result["errors"]:
                print(detail, file=sys.stderr)
        elif opts.group == "games" and opts.action == "scan":
            for row in result["candidates"]:
                print(_format(row), row["detail"])
            if not result["candidates"]:
                print(tr("ゲームの候補はありません。"))
            for detail in result["notes"]:
                print(detail, file=sys.stderr)
        elif opts.group == "games" and opts.action == "gpu":
            print(tr("ゲーム用 DirectX  ") + result["name"])
            for item in result["devices"]:
                print(f'{item["name"]}  ·  Vulkan {item["version"]}  ·  {item["driver"]}')
            if result["message"]:
                print(result["message"], file=sys.stderr)
        elif opts.group == "portable" and opts.action == "info":
            print(tr("{0}  ·  展開後 {1:,} バイト", result['name'], result['expanded']))
            for candidate in result["executables"]:
                print(f'{candidate["arch"]}  {candidate["path"]}')
            if not result["executables"]:
                print(tr("対応するアプリの本体が見つかりません。"))
        elif opts.group == "package" and opts.action == "info":
            print(_format(result) + tr("  （署名未検証）"))
            print("\n".join(result["executables"]))
        elif isinstance(result, list):
            print("\n".join(_format(r) for r in result) if result else tr("該当する項目はありません。"))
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
        print(tr("待機を中断しました。起動済みのアプリは実行を続けます。"), file=sys.stderr)
        return 130
