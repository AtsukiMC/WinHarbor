"""Workflows shared by the manager window and the file-manager entry point."""

import time
from datetime import datetime
from pathlib import Path

from . import (
    components,
    diagnostics,
    documents,
    file_support,
    games,
    heroic,
    line_setup,
    packages,
    report_view,
    resolve,
)
from .common import Problem, inspect_file, search_key
from .dependency_view import DependencyView
from .desktop import document_settings, in_menu, installed, quick_open
from .document_view import FileTypes, MenuChoice, choose_again, program_heading
from .environments import WINDOWS
from .file_prompt import FilePrompt, game_switch, prepare_graphics
from .i18n import tr
from .jobs import PHASES, phase_label
from .processes import PendingDialog, document_host
from .widgets import (
    Form,
    Gio,
    GLib,
    Gtk,
    LaunchOptions,
    alert,
    box,
    button,
    choice,
    choose_file,
    details,
    entry,
    file_entry,
    listing,
    report_errors,
    row,
    scroll,
    text,
    toggle,
)
from .wine import system_available
from .workspace import task

ARCH = {"win64": "64 bit", "win32": "32 bit"}


class Dialogs:
    def __init__(self, app):
        self.app = app
        self.store = app.store
        self.apps = app.apps
        self.jobs = app.jobs
        self.envs = app.envs
        self.close_requests = set()
        self.stop_prompts = {}

    def form(self, title, **size):
        return Form(self.app, self.app.window, title, **size)

    def saved(self, form, message):
        self.app.refresh()
        self.app.notify(message)
        form.close()

    def watch(self, form, key, *, installer=False, game=False, pending=None, review=None):
        """Show setup progress without waiting for other applications to terminate."""
        form.dismiss.set_label(tr("閉じる"))
        form.busy(tr("起動を待っています…"))
        self.app.refresh()
        first_pid = None

        def poll():
            nonlocal first_pid
            if not form.get_visible():
                return GLib.SOURCE_REMOVE
            with report_errors(form.failure):
                job = self.jobs.get(key)
                if job["phase"] in ("stopped", "app_stopped"):
                    self.saved(form, PHASES[job["phase"]])
                    return GLib.SOURCE_REMOVE
                if (job["phase"] in ("failed", "lost") or job["error"]
                        or (job["code"] and job["phase"] not in ("stopping", "app_stopping"))):
                    self._launch_problem(form, job, installer=installer, game=game, pending=pending, review=review)
                    return GLib.SOURCE_REMOVE
                form.busy(tr("終了を確認中…") if job["phase"] == "draining" else PHASES[job["phase"]])
                if installer:
                    if job["code"] is not None and job["phase"] != "running":
                        self.app.installers.finished(form, job, game=game, pending=pending)
                        return GLib.SOURCE_REMOVE
                    if job["pid"] is not None:
                        form.busy(tr("この画面を閉じてもインストールは続きます。"))
                    return GLib.SOURCE_CONTINUE
                if job["pid"] is not None and first_pid is None:
                    first_pid = time.monotonic()
                if job["ended"] is not None or (first_pid and time.monotonic() - first_pid >= 0.8):
                    msg = tr("環境を初期化しました") if job["kind"] == "init" else tr("{0} を起動しました", job['title'])
                    self.saved(form, msg)
                    return GLib.SOURCE_REMOVE
                return GLib.SOURCE_CONTINUE
            return GLib.SOURCE_REMOVE

        GLib.timeout_add(160, poll)

    def _launch_problem(self, form, job, *, installer, game, pending, review):
        """Keep the log available even when a child is still running or the monitor was lost."""
        if not self.app.window:
            self.app.error_code = 1
        self.app.refresh()
        form.busy("")
        form.message.set_visible(False)
        if form.submit_button:
            form.header.remove(form.submit_button)
            form.submit_button = None
        self.app.clear(form.content_box)
        form.set_default_size(510, 405)
        if review:
            form.append(program_heading(self.app, job["title"], job["path"]))
        else:
            form.append(text(job["title"], "title-2"))
        if pending:
            form.append(text(tr("「{0}」を開く", pending.title), "dim-label"))
        form.header.pack_end(button(tr("ログを表示"), lambda: self.log(job, parent=form)))
        form.append(button(tr("問題を報告"), lambda: report_view.show(self.app, form, job), style="flat"))
        state = text("", "heading")
        advice = text("", selectable=True)
        form.append(state, advice)
        if review:
            form.append(button(tr("ファイルの場所を開く"), lambda: form.invoke(
                lambda: self.app.folders.reveal_program(review[1])), "folder-open-symbolic"))

        def finished(item):
            if item["phase"] in ("stopped", "app_stopped"):
                self.app.error_code = 0
                self.saved(form, PHASES[item["phase"]])
                return
            if item["phase"] != "failed" or (item["pid"] is not None and item["code"] is None):
                state.set_label(tr("アプリの終了を確認できません"))
                advice.set_label(tr("アプリの画面や通知領域のアイコンを確認してください。"))
                return
            if installer:
                state.set_label(tr("セットアップ中に問題がありました"))
            elif item["kind"] in ("init", "dependency"):
                state.set_label(tr("準備を完了できませんでした"))
            else:
                state.set_label(tr("アプリが終了しました") if item["code"] is not None else tr("起動時に問題がありました"))
            message = item["error"]
            if not message or message.startswith("親プロセスの終了値"):
                message = tr("アプリのエラー表示を確認してください。起動時の記録は「ログを表示」で読めます。")
            elif message.startswith("終了値 255 だけでは"):
                message = message.partition("。")[2]
            if message == diagnostics.MONO_HINT:
                advice.set_label(tr("このアプリに必要な Wine Mono が見つかりません。"
                                 "「Wine Mono を追加」でインストール内容を確認してください。"))
            else:
                advice.set_label(message)
            self._recovery_actions(form, item, message, review, game, pending)

        if job["ended"] is not None:
            finished(job)
            return

        # An updater can continue after its launcher exits with an error. Never replay it.
        state.set_label(tr("アプリの一部で問題が起きました"))
        advice.set_label(tr("ほかの Windows アプリを開いている場合は、作業を保存して閉じてください。"
                         "処理が終わると、ここに次の操作が表示されます。"))

        def check_exit():
            if form.get_visible():
                with report_errors(form.failure):
                    current = self.jobs.get(job["id"])
                    if current["ended"] is None:
                        return GLib.SOURCE_CONTINUE
                    finished(current)
            return GLib.SOURCE_REMOVE

        GLib.timeout_add(800, check_exit)

    def _recovery_actions(self, form, job, message, review, game, pending):
        def add_mono():
            env = self.store.get("environments", job["environment"])
            DependencyView(self, env).mono(form, keep_previous=True)

        def reopen():
            self._review_again(form, job, review, game, pending)

        needs_mono = message == diagnostics.MONO_HINT
        action = None if needs_mono else self.app.installers.recovery(form, job, message)
        if needs_mono:
            form.append(button(tr("Wine Mono を追加"), lambda: form.invoke(add_mono), style="suggested-action"))
        elif action:
            # A known installer can have its own verified recovery flow.
            form.append(action)
        if review and not action:
            form.append(button(tr("開き直す…"), lambda: form.invoke(reopen), "view-refresh-symbolic",
                               style=None if needs_mono else "suggested-action"))
        if pending:
            form.append(choose_again(self.app, form, pending))

    def _review_again(self, form, job, review, game, pending):
        """Return to the normal confirmation screen, even if quick open is enabled."""
        record, info = review
        if not form.get_visible():
            return
        try:
            current = inspect_file(job["path"])
        except FileNotFoundError as exc:
            raise Problem(tr("アプリが見つかりません。移動した場合は、新しい場所から選び直してください。")) from exc
        if current != info or self.apps.suggest(info)[1] != record:
            raise Problem(tr("アプリが変更されました。ファイルを選び直してください。"))
        for active in self.jobs.list(active=True, environment=job["environment"]):
            if active["path"] != info.path or active["phase"] in ("draining", "app_stopped"):
                continue
            if active["phase"] == "running" and self._should_wait(active):
                self._offer_wait(form, active, lambda: self._review_again(form, job, review, game, pending))
                return
            raise Problem(tr("このアプリはすでに起動しています。終了してから開き直してください。"))
        latest = self.jobs.recent_failures().get((record["id"], info.path, job["environment"]))
        if not latest or latest[0] != job["id"]:
            raise Problem(tr("アプリの起動状況が変わりました。「実行状況」を確認してください。"))
        if pending:
            self.add_for_document(info.path, pending)
        else:
            self.open_path(info.path, game=game)
        self.app.error_code = 0
        form.close()

    def open_download(self, item, pending=None):
        """Selecting a download always leads to a review, regardless of quick-open preferences."""
        item.check()
        if pending:
            pending.checked_paths()
            # Unknown file types are never suggested automatically. An explicit
            # drop can still proceed to the ordinary confirmation screen.
            if item.product.types and not item.supports(pending):
                raise Problem(tr("このファイルの種類には別のアプリを選んでください。"))
        if item.member:
            from .portable_view import PortablePrompt
            PortablePrompt(self.app, item.path, download=item, pending=pending).review()
            return
        info = inspect_file(item.path)
        if info.path != str(item.path) or info.identity != item.identity:
            raise Problem(tr("ダウンロードしたファイルが変わりました。もう一度選んでください。"))
        kind = diagnostics.kind(info)
        if kind != ("setup" if item.installer else "exe") or self.apps.suggest(info)[1]:
            raise Problem(tr("一覧が変わりました。ダウンロードしたアプリを選び直してください。"))
        FilePrompt(self.app, info, game=False, installer=item.installer, pending=pending).present()

    def add_for_document(self, path, pending):
        """Carry the original selection through manual program or setup review."""
        pending.checked_paths()
        if Path(path).suffix.casefold() == ".zip":
            from .portable_view import PortablePrompt
            PortablePrompt(self.app, path, pending=pending).review()
            return
        info = inspect_file(path)
        kind = diagnostics.kind(info)
        if kind not in ("exe", "msi", "setup"):
            raise Problem(tr("先にインストールを済ませてから、文書を開くアプリ本体を選んでください。"))
        self.review_document(info, pending, installer=kind != "exe")

    def review_document(self, info, pending, *, installer=False):
        # Reuse the registered app's document checks even if the user found it
        # through a setup result. Never reset existing trust to bypass a change.
        if not installer and (record := self.apps.suggest(info)[1]):
            self.app.folders.open_document(record, pending)
            return
        FilePrompt(self.app, info, game=False, installer=installer, pending=pending).present()

    def open_path(self, path, *, game=False, quick=False):
        suffix = Path(path).suffix.lower()
        if suffix == ".zip":
            from .portable_view import PortablePrompt
            PortablePrompt(self.app, path, game=game).review()
            return
        if suffix in packages.SUFFIXES:
            self.app.installers.package(path)
            return
        if suffix not in (".exe", ".msi"):
            self.app.folders.choose_app(path, precise=suffix not in documents.GROUPS)
            return
        info = inspect_file(path)
        kind = diagnostics.kind(info)
        direct = quick and quick_open(self.store)
        if diagnostics.line_issue(self.apps, info):
            self.app.installers.line_problem(lambda: self.open_file(info, game=game,
                                                                    installer=kind in ("line", "setup")))
        elif kind in diagnostics.ASSISTED:
            self.app.installers.offer(info, kind)
        elif (games.steam_folder(info) or (kind == "exe" and heroic.has_library())) and not self.store.query(
                "SELECT id FROM apps WHERE path=?", info.path):
            self.app.library.open_managed(info, game=game, installer=kind == "setup", quick=direct)
        elif direct:
            self.quick_start(info, installer=kind in ("msi", "setup"))
        else:
            self.open_file(info, game=game, installer=kind in ("msi", "setup"))

    def quick_start(self, info, *, installer):
        """The file manager already selected the file. Prompt only when a decision remains."""
        env, record = self.apps.suggest(info)
        if not env and not system_available() and not components.registered_wine(self.store):
            self.open_file(info, installer=installer)
            return
        form = self.form(tr("アプリの起動"), height=225, width=450)
        form.append(box(self.app.program_image(info.path, 36), text(info.title, "title-3"), horizontal=True))
        form.present()
        if not record and env and Path(info.path) == packages.claude_executable(self.store, env["id"]):
            # Removing a registration leaves the verified package on C:. Recover
            # its recommended startup options just as the Setup route does.
            self.app.installers.restore_claude(form, env["id"])
            return

        def ready(changed):
            if changed:
                self.open_file(info, installer=installer, changed=True)
                form.close()
                return
            if inspect_file(info.path) != info:
                raise Problem(tr("確認中にファイルが変更されました。もう一度選択してください。"))
            app = record or self.apps.add(info, reuse=True)
            self.launch_record(form, app, info, installer=installer, game=bool(app["game"]), desktop=True)

        task(self.app, form, tr("ファイルを確認中…"), lambda _: self.jobs.file_changed(record, info), ready)

    def open_file(self, info, *, game=False, installer=False, changed=False):
        FilePrompt(self.app, info, game=game, installer=installer, changed=changed).present()

    def launch_record(self, form, record, info, *, installer=False, game=False, desktop=False, pending=None, retry_gpu=False):
        def launch():
            # A setup is never a document handler. Keep its selection in memory
            # until the user confirms an installed program in the result window.
            files = pending.checked_paths() if pending and not installer else ()
            job = self.jobs.run(record, expected=info, desktop=desktop, files=files)
            self.watch(form, job, installer=installer, game=game, pending=pending, review=(record, info))

        if not retry_gpu and not pending and not installer and diagnostics.resolve_program(info.path):
            prefix = self.store.paths.prefix(record["environment"])
            key = record["environment"]
            action = resolve.prompt(self.store, prefix, info)
            if action == "prepare":
                self.resolve_gpu(form, lambda: self.run_app(record, original=True, expected=info), key)
                return
            if action == "retry":
                self.resolve_gpu(form, lambda: self.run_app(record, original=True, expected=info))
                return
        if pending or installer or info.kind != "exe" or in_menu(self.store, record["id"]) is None:
            launch()
            return
        self.app.preferences.before_launch(form, record, launch)

    def resolve_gpu(self, form, retry, key=None):
        prompt = self.form("DaVinci Resolve", width=490, height=345)

        def windows():
            prompt.close()
            retry()

        if key:
            size = sum(components.CATALOG[k].size for k in resolve.COMPONENTS
                       if not components.installed(self.store, k))
            download = tr("Microsoft、Ubuntu、GitHub から最大 {0:.1f} MB ダウンロードします。", size / 1000000) if size else ""
            prompt.append(text(tr("映像処理に NVIDIA GPU を使う"), "title-3"),
                          text(tr("Windows 版 Resolve で CUDA を使えるようにします。") + download),
                          text(tr("映像の再生に Microsoft のランタイムと DXVK を使います。同じ Windows 環境に "
                               "nvapi64.dll を追加します。既存のファイルは上書きしません。")))

            def start():
                task(self.app, prompt, tr("GPU を準備中…"),
                     lambda progress: resolve.prepare(self.store, self.envs, key, progress),
                     lambda _: windows())

            prompt.append(button(tr("準備して起動"), lambda: prompt.invoke(start), style="suggested-action"),
                          button(tr("追加せずに起動"), lambda: prompt.invoke(windows)))
        else:
            prompt.append(text(tr("映像処理に使える GPU が見つかりませんでした"), "title-3"),
                          text(tr("GPU の一覧が空のまま設定を保存しても起動できません。"
                               "他の Windows アプリを閉じ、GPU ドライバーを確認してから再試行してください。")),
                          button(tr("もう一度起動"), lambda: prompt.invoke(windows)))
        prompt.present()
        form.close()

    def run_app(self, app, *, original=False, expected=None, pending=None):
        record = self.store.get("apps", app["id"])
        if any(app.get(key) != value for key, value in record.items()):
            raise Problem(tr("登録内容が変更されました。アプリを選び直してください。"))
        info = inspect_file(record["path"])
        if expected and info != expected:
            raise Problem(tr("アプリが変更されました。もう一度アプリを確認してください。"))
        if not original and diagnostics.line_issue(self.apps, info):
            self.app.installers.line_problem(lambda: self.run_app(app, original=True, expected=info))
            return
        kind = diagnostics.kind(info)
        if kind in diagnostics.ASSISTED:
            self.app.installers.offer(info, kind)
            return
        form = self.form(tr("アプリの起動"), height=240, width=450)
        form.append(box(self.app.program_image(info.path, 36), text(app["name"], "title-3"), horizontal=True))
        form.present()
        form.invoke(lambda: self.launch_record(form, record, info, installer=kind in ("setup", "msi"),
                                               game=bool(record["game"]), pending=pending, desktop=bool(pending),
                                               retry_gpu=original))

    def edit_app(self, app):
        form = self.form(tr("アプリ設定"), height=505, width=550)
        name = entry(tr("表示名"), app["name"])
        path = file_entry(form, tr("実行ファイル"), app["path"])
        env, selected = choice(tr("実行環境"), {e["id"]: e["name"] for e in self.envs.list()}, app["environment"])
        cwd = file_entry(form, tr("作業フォルダー（空欄ならファイルの場所）"), app["cwd"], folder=True)
        args = LaunchOptions(form, app["args"])
        share = toggle(tr("同じフォルダー以下のアプリと環境を共有"), bool(app["folder"]),
                       tr("未登録の補助アプリなどに適用します。アプリ専用フォルダーで使用してください。"))
        trust = toggle(tr("ファイルを開くときの確認を省略"), False,
                       tr("保存時に以前の許可が取り消されます。確認を省くには、もう一度オンにしてください。"))
        game = game_switch(self.store, bool(app["game"]))
        def update_game(*_):
            game.set_visible(Path(path.get_text()).suffix.lower() == ".exe")
        update_game()
        path.connect("changed", update_game)
        main = listing(name)
        current = in_menu(self.store, app["id"])
        menu = toggle(tr("Linux のアプリメニューに表示"), bool(current),
                      tr("起動前に確認するかどうかは「詳細設定」で変更できます。"))
        installer = self.app.is_installer(app)
        controls = toggle(tr("アプリ独自のタイトルバーを優先（X11）"), bool(app.get("app_controls")),
                          tr("タイトルバーが二重に表示される場合に使います。オフにしてアプリを開き直すと、自動判定に戻ります。"))
        controls.set_visible(not installer and app["arch"] != "msi")
        settings = document_settings(self.store, app["id"]) if current else ("none", False)
        if current is not None:
            main.append(menu)
            if not installer:
                types = FileTypes(self.app, form, settings)
                types.widget.set_visible(menu.get_active())
                menu.connect("notify::active", lambda *_: types.widget.set_visible(menu.get_active()))
                main.append(types.widget)
        form.append(main)
        if current is not None and app["arch"] != "msi":
            self.app.preferences.add_link_options(form, app)
        if not installer:
            def select_document():
                def open_selected(selected):
                    self.app.folders.open_document(app, selected)
                    form.close()
                choose_file(form, open_selected, programs=False, multiple=True)
            form.append(button(tr("このアプリでファイルを開く…"), lambda: form.invoke(select_document),
                               "document-open-symbolic"))
        form.append(button(tr("ファイルの場所を開く"), lambda: form.invoke(
            lambda: self.app.folders.reveal_program(inspect_file(app["path"]))), "folder-open-symbolic"))
        form.append(details(listing(path, env, cwd), listing(share, trust, game, controls), args.widget))
        remove = button(tr("アプリ登録を解除"), lambda: alert(
            form, tr("アプリの登録を解除しますか？"), tr("ファイルや実行環境は残ります。"), confirm=tr("登録解除"),
            action=self.app.guard(lambda: self._remove_app(form, app))))
        form.append(remove)

        def save():
            argv = args.read()
            values = {"name": name.get_text(), "path": path.get_text(), "environment": selected(),
                      "cwd": cwd.get_text(), "args": argv, "share": share.get_active(), "trust": trust.get_active(),
                      "game": game.get_visible() and game.get_active()}
            if (path.get_text(), selected()) == (app["path"], app["environment"]) and controls.get_visible():
                values["app_controls"] = controls.get_active()
            if current is not None and current != menu.get_active():
                values["menu"] = menu.get_active()
            if (current is not None and not installer and menu.get_active()
                    and (types.selection, types.multiple) != settings):
                values.update(menu=True, documents=types.selection, multiple=types.multiple)

            def edit(progress):
                if values["game"] and (not app["game"] or values["environment"] != app["environment"]):
                    prepare_graphics(self.app, values["environment"], progress)
                return self.apps.edit(app["id"], **values)
            task(self.app, form, tr("保存中…"), edit, lambda _: self.saved(form, tr("アプリ設定を保存しました")))
        form.submit(tr("保存"), save)
        form.present()

    def _remove_app(self, form, app):
        self.apps.remove(app["id"])
        self.saved(form, tr("登録を解除しました"))

    def runtime_options(self):
        return {r["id"]: tr("システム") if r["id"] == "system" else r["name"] for r in self.envs.runtimes()}

    def create_env(self):
        form = self.form(tr("実行環境を作成"), height=535)
        name = entry(tr("環境名"))
        runtime, rt = choice(tr("ランタイム"), self.runtime_options())
        arch, bits = choice(tr("アーキテクチャ"), ARCH)
        windows, win = choice(tr("互換性の設定"), WINDOWS)
        init = toggle(tr("すぐに初期化"), False, tr("オフの場合は最初の起動時に初期化します。"))
        form.append(listing(name, runtime, arch, windows, init),
                    text(tr("64 bit 環境でも、対応する Wine があれば 32 bit アプリを使えます。\n"
                         "初期化後はアーキテクチャとランタイムを変更できません。"), "dim-label"))

        def create():
            env = self.envs.create(name.get_text(), rt(), bits(), win())
            if init.get_active():
                self.watch(form, self.jobs.submit(env))
            else:
                self.saved(form, tr("実行環境を作成しました"))

        form.submit(tr("作成"), create)
        form.present()

    def manage(self, env):
        form = self.form(tr("実行環境の管理"), width=565, height=650)
        name = entry(tr("環境名"), env["name"])
        windows, win = choice(tr("互換性の設定"), WINDOWS, env["windows"])
        runtime, rt = choice(tr("ランタイム"), self.runtime_options(), env["runtime"])
        runtime.set_sensitive(env["inode"] is None)
        form.append(listing(name, windows, runtime), text(f'{ARCH[env["arch"]]}  ·  {env["id"]}',
                                                         "caption", "dim-label", selectable=True))
        if env["error"]:
            form.append(text(env["error"], "error", selectable=True))
        if env["version"]:
            form.append(text(tr("確認済みの Wine  ") + env["version"], "caption", "dim-label", selectable=True))
        accept = toggle(tr("Wine の更新を承認"), False, tr("Wine のバージョンや場所が変わったときに使います。先に環境をバックアップしてください。"))
        if env["inode"] is not None:
            form.append(listing(accept))
        form.append(text(tr("保存した設定は次の起動または初期化時に適用されます。"), "dim-label", "caption"))

        def save():
            values = {"name": name.get_text(), "windows": win(), "runtime": rt(), "accept_update": accept.get_active()}
            form.busy(tr("実行状況を確認中…"))
            self.app.background(lambda: self.envs.configure(env["id"], **values),
                                lambda _: self.saved(form, tr("環境設定を保存しました")), failed=form.failure)

        def open_drive():
            path = self.envs.prefix(env)
            if not path:
                raise Problem(tr("先に初期化してください。"))
            launcher = Gtk.FileLauncher.new(Gio.File.new_for_path(str(path / "drive_c")))
            launcher.launch(form, None, lambda widget, result: form.invoke(lambda: widget.launch_finish(result)))

        def move(callback):
            callback(env)
            form.close()

        form.submit(tr("保存"), save)
        if env["phase"] == "ready":
            form.append(button(tr("C ドライブを開く"), lambda: form.invoke(open_drive)),
                        button(tr("Windows ツール"), lambda: form.invoke(lambda: move(self.app.workspace.tools))),
                        button(tr("アプリを探す"), lambda: form.invoke(lambda: move(self.discover))))
        else:
            form.append(button(tr("保存済みの設定で初期化"), lambda: form.invoke(
                lambda: self.watch(form, self.jobs.submit(self.store.get("environments", env["id"]))))))
        form.append(button(tr("依存ソフトと導入履歴"), lambda: form.invoke(lambda: move(self.dependencies))))
        form.append(button(tr("実行環境を削除"), lambda: alert(
            form, tr("削除済みに移しますか？"), tr("{0} のアプリも一覧から隠れます。後から復元できます。", env['name']),
            confirm=tr("削除済みに移す"), action=lambda: self.archive(form, env))))
        form.present()

    def archive(self, form, env):
        form.busy(tr("実行状況を確認中…"))
        self.app.background(lambda: self.envs.archive(env["id"]),
                            lambda _: self.saved(form, tr("削除済みに移しました")), failed=form.failure)

    def restore(self, env):
        self.app.background(lambda: self.envs.archive(env["id"], restore=True), lambda _: self.app.refresh())

    def open_program(self, item, *, game=False, original=False, menu=False, file_types=None):
        """Use the same launch and browser integration as an existing registration."""
        if not original and line_setup.client_prefix(self.store, item.path):
            self.app.installers.line_problem(lambda: self.open_program(
                item, game=game, original=True, menu=menu, file_types=file_types))
            return
        record = self.apps.register(item, game=game, menu=menu, file_types=file_types)
        self.app.refresh()
        self.run_app(record, original=original, expected=item.info)

    def program_details(self, item):
        form = self.form(tr("アプリの詳細"), width=480, height=355)
        root = self.store.paths.prefix(item.environment) / "drive_c"
        path = "C:\\" + str(Path(item.path).relative_to(root)).replace("/", "\\")
        form.append(text(item.name, "title-2"), text(path, selectable=True, can_focus=False),
                    text(f"{item.info.detail}  ·  {item.env_name}", "dim-label"))
        menu = MenuChoice(file_support.recommendation(item.path, self.app.type_hints),
                          menu_title=tr("Linux のアプリメニューにも表示"))
        if installed(self.store):
            form.append(menu.widget)

        def save():
            enabled, types = menu.values()
            self.apps.register(item, menu=enabled, file_types=types)
            self.saved(form, tr("{0} を登録しました", item.name))

        def hide():
            self.apps.hide(item)
            self.saved(form, tr("一覧から隠しました。「インストール済みを探す」から登録できます。"))

        form.append(button(tr("ファイルの場所を開く"), lambda: form.invoke(
            lambda: self.app.folders.reveal_program(item.info)), "folder-open-symbolic"))
        form.append(button(tr("一覧から隠す"), lambda: form.invoke(hide), style="flat"))
        form.submit(tr("登録"), save)
        form.present()

    def program_controls(self, form, item, *, game=False, after_setup=False, menu=None, pending=None):
        if pending:
            def select():
                self.app.folders.open_document(item, pending)
                form.close()
            return (button(tr("選択"), lambda: form.invoke(select)),)

        def settings():
            if isinstance(menu, MenuChoice):
                enabled, group = menu.values()
                return {"menu": enabled, "file_types": group}
            return {"menu": bool(menu and menu.get_active())}

        def launch():
            self.open_program(item, game=game, **settings())
            form.close()

        def add():
            self.apps.register(item, game=game, **settings())
            location = tr("ゲーム") if game else tr("アプリ")
            self.saved(form, tr("{0} を{1}一覧に追加しました", item.name, location))

        blocked = line_setup.client_prefix(self.store, item.path)
        return (button(tr("原因を確認") if blocked else tr("起動"), lambda: form.invoke(launch),
                       style="suggested-action" if after_setup and not blocked else None),
                button(tr("ゲームに追加") if game else tr("一覧に追加"), lambda: form.invoke(add)))

    def discover(self, env=None, *, product="", pending=None):
        environments = [env] if env else [e for e in self.envs.list() if e["phase"] == "ready"]
        if not environments:
            raise Problem(tr("先にアプリをインストールしてから、もう一度検索してください。"))
        form = self.form(tr("アプリを探す"), width=650, height=555)
        options = {e["id"]: e["name"] for e in environments}
        selector, selected = choice(tr("実行環境"), {**options, "all": tr("すべて")}, "all")
        search_entry = Gtk.SearchEntry(placeholder_text=tr("名前やフォルダーで絞り込む"))
        search_entry.set_text(product)
        results = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        candidates = []
        warnings = []
        if pending:
            form.append(text(tr("「{0}」を開くアプリを選んでください。", pending.title), "heading"))
        else:
            form.append(text(tr("「起動」を押すと、次回からアプリ一覧で開けます。今は開かずに追加することもできます。")))
        form.append(search_entry)
        if len(options) > 1:
            form.append(details(listing(selector), title=tr("検索範囲を変更")))
        form.append(results)

        def filter_results(*_):
            if form.spinner.get_spinning():
                return
            key = selected()
            self.app.clear(results)
            for message in warnings:
                results.append(text(message, "warning"))
            if not candidates:
                if not warnings:
                    results.append(text(tr("未登録のアプリは見つかりませんでした。"), "dim-label"))
                return
            query = search_key(search_entry.get_text())
            matches = [(item, location) for item, location in candidates
                       if (key == "all" or key == item.environment)
                       and query in search_key(f"{item.name} {location} {item.env_name}")]
            if not matches:
                results.append(text(tr("一致する候補がありません。別の名前で検索してください。"), "dim-label"))
                return
            if len(matches) > 100:
                results.append(text(tr("{0} 件中、先頭の 100 件を表示しています。検索で絞り込めます。", len(matches))))
            group = None
            for item, location in matches[:100]:
                if group != item.info.wine_builtin:
                    group = item.info.wine_builtin
                    view = listing()
                    if group and not query and (not matches[0][0].info.wine_builtin or len(options) > 1):
                        results.append(details(view, title=tr("Wine 付属のツールを表示")))
                    else:
                        results.append(text(tr("Wine 付属の候補") if group else tr("アプリの候補"), "heading"))
                        results.append(view)
                detail = f"{item.info.detail}  ·  {location}"
                if len(options) > 1 and key == "all":
                    detail += f"  ·  {item.env_name}"
                controls = self.program_controls(form, item, pending=pending)
                view.append(row(item.name, detail, image="program.svg", controls=controls))

        def display(found):
            if not form.get_visible():
                return
            items, skipped = found
            warnings.extend(skipped)
            for item in items:
                root = self.store.paths.prefix(item.environment) / "drive_c"
                candidates.append((item, str(Path(item.path).relative_to(root))))
            form.busy("")
            filter_results()

        selector.connect("notify::selected", filter_results)
        search_entry.connect("search-changed", filter_results)
        form.present()
        form.busy(tr("アプリを探しています…"))
        self.app.background(lambda: self.apps.scan(environments), display, failed=form.failure)

    def dependencies(self, env):
        DependencyView(self, env).show()

    def add_runtime(self):
        form = self.form(tr("Wine を登録"), height=385)
        name = entry(tr("表示名"))
        path = file_entry(form, tr("wine の絶対パス"), programs=False)
        server = file_entry(form, tr("wineserver（省略時は同じフォルダー）"), programs=False)
        form.append(listing(name, path, server),
                    text(tr("バージョンの確認のため、指定した Linux プログラムを実行します。"
                         "信頼できる配布元のファイルだけを選んでください。")))

        def save():
            args = (name.get_text(), path.get_text(), server.get_text())
            form.busy(tr("Wine のバージョンを確認中…"))
            self.app.background(lambda: self.envs.register(*args),
                                lambda _: self.runtime_saved(form), failed=form.failure)
        form.submit(tr("確認して登録"), save)
        form.present()

    def runtime_saved(self, form):
        self.app.refresh_wine()
        form.close()

    def remove_runtime(self, runtime):
        def remove():
            self.envs.unregister(runtime["id"])
            self.app.refresh_wine()
        alert(self.app.window, tr("登録を解除しますか？"), runtime["name"] + tr(" のファイルは残ります。"),
              confirm=tr("登録解除"), action=self.app.guard(remove))

    def present_app(self, app, jobs):
        def present(job):
            if job["id"] in self.app.closing_jobs:
                self._offer_reopen(app, job)
                return

            def requested(sent):
                if not sent:
                    self._offer_reopen(app, job)

            self.app.background(lambda: self.jobs.present(job["id"]), requested)

        self._select_job(jobs, tr("表示するアプリを選択"), lambda _: tr("表示"), present)

    def _should_wait(self, job):
        # A hidden window is not proof of exit. In particular, relaunching
        # cannot succeed while a process holds an exclusive prefix lease.
        return (job["id"] in self.app.closing_jobs or job["id"] in self.close_requests
                or self.jobs.exclusive(job["environment"]))

    def _offer_wait(self, parent, job, reopen):
        """A closing application can still be flushing its files to disk."""
        form = Form(self.app, parent, tr("アプリの終了を待つ"), width=460, height=270)
        form.append(text(tr("「{0}」の処理が続いています。終了を最大75秒待ってから、もう一度開けます。", job["title"])))

        def wait():
            form.busy(PHASES["waiting_exit"])
            deadline = time.monotonic() + 75

            def poll():
                if not form.get_visible():
                    return GLib.SOURCE_REMOVE
                with report_errors(form.failure):
                    current = self.jobs.get(job["id"])
                    if current["ended"] is None:
                        if time.monotonic() < deadline:
                            return GLib.SOURCE_CONTINUE
                        raise Problem(tr("前のアプリがまだ終了していません。「実行状況」で確認してください。"))
                    if current["phase"] != "done":
                        raise Problem(tr("正常に終了しなかったため、開き直しを中止しました。"))
                    reopen()
                    form.close()
                return GLib.SOURCE_REMOVE

            GLib.timeout_add(500, poll)

        def stop():
            form.close()
            self._close_app(job)

        form.append(button(tr("終了後に開く"), lambda: form.invoke(wait), style="suggested-action"),
                    button(self.stop_label(job), self.app.guard(stop)))
        form.dismiss.set_label(tr("キャンセル"))
        form.present()

    def _offer_reopen(self, app, job):
        # A tray client owns its hidden windows. An explicit second launch
        # can restore them, but may also create a new instance.
        if job["path"] != app["path"] or job["environment"] != app["environment"]:
            raise Problem(tr("起動時の登録内容と異なります。通知領域も確認してください。"))

        info = inspect_file(job["path"])
        if self._should_wait(job):
            self._offer_wait(self.app.window, job, lambda: self.run_app(app, expected=info))
            return

        def reopen():
            if self.jobs.get(job["id"])["phase"] != "running":
                self.app.notify(tr("アプリはすでに終了しています。"))
                return
            self.close_requests.discard(job["id"])
            self.run_app(app, expected=info)

        message = tr("通知領域に残っていることがあります。もう一度開くと、"
                     "アプリによっては新しいウィンドウが開きます。")
        alert(self.app.window, tr("「{0}」の画面が見つかりません", app['name']), message,
              confirm=tr("もう一度開く"), action=self.app.guard(reopen), destructive=False)

    def stop_app(self, jobs):
        self._select_job(jobs, tr("停止するアプリを選択"), self.stop_label, self._close_app)

    def _select_job(self, jobs, title, label, action):
        if len(jobs) == 1:
            action(jobs[0])
            return
        form = self.form(title, height=320)

        def select(item):
            form.close()
            action(item)

        entries = listing()
        for job in jobs:
            started = datetime.fromtimestamp(job["started"]).strftime("%m/%d %H:%M:%S")
            choose = button(label(job), self.app.guard(lambda item=job: select(item)))
            entries.append(row(job["title"], tr("{0} に起動", started), controls=(choose,)))
        form.append(entries)
        form.present()

    def stop_label(self, job):
        return tr("強制停止…") if job["id"] in self.close_requests else tr("停止")

    def sync_stops(self, running):
        self.close_requests.intersection_update(running)
        # The app may have exited on its own while a confirmation was open.
        for key, prompt in list(self.stop_prompts.items()):
            if key not in running:
                prompt.close()

    def _close_app(self, job):
        key = job["id"]
        prefix = self.store.paths.prefix(job["environment"])
        shared = document_host(job, prefix) is not None

        def requested(sent):
            if shared:
                self.app.notify(tr("文書を閉じるよう依頼しました。保存を求められたら、アプリの画面で選んでください。"))
                return
            if not sent:
                self._confirm_stop(job)
                return
            self.close_requests.add(key)
            self.app.refresh()
            self.app.notify(tr("終了を依頼しました。保存を求められたら、アプリの画面で選んでください。"))
            GLib.timeout_add(1600, self._follow_up_close, job)

        def failed(exc):
            if isinstance(exc, PendingDialog) and shared:
                self.app.notify(str(exc))
            elif isinstance(exc, PendingDialog):
                self.app.notify(str(exc), action=tr("強制停止…"), callback=lambda: self._confirm_stop(job))
            else:
                alert(self.app.window, tr("アプリを停止できませんでした"), str(exc))

        if key in self.close_requests:
            self._confirm_stop(job)
        else:
            self.app.background(lambda: self.jobs.stop(key), requested, failed=failed)

    def _follow_up_close(self, job):
        # A timeout alone cannot distinguish a tray app from an unanswered
        # save prompt. Probe once, without activating or closing any window.
        def pending():
            return (job["id"] in self.close_requests and self.app.window.get_visible()
                    and not any(w != self.app.window and w.get_visible() for w in self.app.get_windows()))

        def checked(hidden):
            if hidden and pending():
                self.app.guard(lambda: self._confirm_stop(job, hidden=True))()

        if pending():
            self.app.background(lambda: self.jobs.hidden(job["id"]), checked)
        return GLib.SOURCE_REMOVE

    def _confirm_stop(self, job, *, hidden=False):
        key = job["id"]
        if key in self.stop_prompts:
            return
        if self.jobs.get(key)["phase"] != "running":
            self.app.notify(tr("アプリはすでに終了しています。"))
            return

        def reset(*_):
            self.stop_prompts.pop(key, None)
            self.close_requests.discard(key)
            self.app.refresh()

        def force():
            self.app.background(lambda: self.jobs.stop(key, force=True), lambda _: self.app.refresh())

        title = tr("「{0}」を強制停止しますか？", job['title'])
        message = tr("保存していない作業は失われます。同じ環境の別のアプリはそのまま使えます。")
        if hidden:
            title = tr("「{0}」はまだ実行中です", job["title"])
            message = tr("アプリが通知領域に残っているか、終了処理が続いています。"
                         "強制停止すると処理が中断され、保存していない作業は失われます。")
        prompt = alert(self.app.window, title, message, confirm=tr("強制停止"), action=force)
        self.stop_prompts[key] = prompt
        prompt.connect("response", reset)

    def stop(self, key, name):
        def confirmed():
            self.app.background(lambda: self.envs.stop(key), lambda _: self.app.refresh())
        alert(self.app.window, tr("全アプリを強制停止しますか？"),
              tr("「{0}」のアプリと関連する画面・処理がすべて終了します。\n保存していない作業は失われます。", name),
              confirm=tr("強制停止"), action=confirmed)

    def log(self, job, *, parent=None):
        form = Form(self.app, parent or self.app.window, tr("実行ログ"), width=740, height=565)
        content = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.CHAR,
                               left_margin=10, right_margin=10, top_margin=10, bottom_margin=10)
        frame = scroll(content)
        frame.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        frame.set_min_content_height(240)
        title = text(job["title"], "title-3", selectable=True)
        detail = text("", "dim-label", selectable=True)
        problem = text("", "warning", visible=False, selectable=True)
        actions = box()
        actions.set_visible(False)
        form.append(title, detail, text(job["id"], "caption", selectable=True), problem, actions)

        def open_dependencies():
            env = self.store.get("environments", job["environment"])
            if problem.get_label() == diagnostics.MONO_HINT:
                DependencyView(self, env).mono(form)
            else:
                self.dependencies(env)
                form.close()

        deps = button(tr("この環境の依存ソフトを確認"), lambda: form.invoke(open_dependencies))
        deps.set_visible(False)
        form.append(deps)
        form.append(frame)

        def update():
            item = self.jobs.get(job["id"])
            detail.set_label(f'{item["env_name"]}  ·  {phase_label(item)}')
            form.busy(tr("ログを読み込み中…"))

            def display(value):
                form.busy("")
                problem.set_label(value["message"])
                problem.set_visible(bool(value["message"]))
                # The parent may have exited since the log was opened.
                self.app.clear(actions)
                action = self.app.installers.recovery(form, item, value["message"])
                actions.set_visible(action is not None)
                if action:
                    actions.append(action)
                deps.set_label(tr("Wine Mono を追加") if value["message"] == diagnostics.MONO_HINT
                               else tr("この環境の依存ソフトを確認"))
                deps.set_visible(value["message"] != line_setup.CLIENT_HINT
                                 and any(tag in value["message"].casefold() for tag in ("dll", ".net", "visual c++")))
                content.get_buffer().set_text(value["output"] or tr("まだ出力がありません。"))
            self.app.background(lambda: self.jobs.report(job["id"]), display, failed=form.failure)
        form.header.pack_end(button(tr("問題を報告"), lambda: report_view.show(self.app, form, job)))
        form.header.pack_end(button(tr("再読込"), lambda: form.invoke(update)))
        form.present()
        form.invoke(update)
