"""Installer choices, signed Win32 package import and post-installation actions."""

import os
import time
from pathlib import Path

from . import (
    components,
    desktop,
    diagnostics,
    discord,
    discord_updates,
    file_support,
    games,
    line_setup,
    packages,
    start_menu,
)
from .apps import Program, compatible, discovered_name, setup_matches
from .common import Problem, inspect_file
from .document_view import MenuChoice
from .i18n import tr
from .jobs import WARNING
from .widgets import (
    Adw,
    GLib,
    box,
    button,
    choice,
    choose_file,
    details,
    listing,
    report_errors,
    row,
    text,
    toggle,
)
from .wine import system_available
from .workspace import amount, available, task, wine_help
from .xbox import Xbox


class Installers:
    def __init__(self, app):
        self.app = app
        self.store = app.store
        self.dialogs = app.dialogs

    def offer(self, info, kind):
        """An installer hint is never authority to run code or fetch a URL."""
        if kind == "line":
            env, _ = self.app.apps.suggest(info)
            self.line_setup(env, original=info)
            return
        if kind == "discord":
            self.discord_setup(info)
            return
        if kind == "xbox-game":
            self.app.library.store_game(info)
            return
        form = self.dialogs.form(tr("インストール方法"), height=385, width=525)
        form.append(text(Path(info.path).name, "title-2"))

        def move(callback):
            callback()
            form.close()

        def site(key):
            task(self.app, form, tr("開いています…"), lambda _: games.site(key), lambda _: form.close())

        def action(title, detail, callback):
            return row(title, detail, controls=(button(
                tr("選択"), lambda: form.invoke(callback), "go-next-symbolic", compact=True, style="flat"),))

        options, alternatives = listing(), listing()
        if kind == "claude":
            existing = list(packages.registered_claude(self.store))
            local = list(packages.local_claude(self.store))
            cached = self.app.jobs.cached_claude(info.path)
            if existing:
                form.append(text(tr("Windows 版 Claude は追加済みです。もう一度インストールする必要はありません。")))
            elif local:
                form.append(text(tr("Windows 版 Claude が残っています。内容を照合して一覧に戻せます。")))
            elif cached:
                form.append(text(tr("ダウンロード済みの Claude が見つかりました。署名と内容を確認して追加できます。")))
            else:
                form.append(text(tr("公式の Windows 版を直接取得して署名を確認します。"
                                 "セットアップで署名エラーが出た場合も試せます。")))
            for app in existing:
                options.append(action(tr("登録済みの Windows 版を開く"), f'{app["name"]}  ·  {app["env_name"]}',
                                      lambda item=app: move(lambda: self.open_claude(item))))
            for env in local:
                options.append(action(tr("Windows 版を一覧に戻して開く"), env["name"],
                                      lambda key=env["id"]: self.restore_claude(form, key)))
            if cached:
                target = alternatives if existing or local else options
                target.append(action(tr("保存済みの Windows 版を使う"), tr("ファイルの再ダウンロードは不要です"),
                                     lambda: move(lambda: self.package(cached, claude=True))))
            target = alternatives if existing or cached or local else options
            target.append(action(tr("Windows 版を取得"), "Claude 19.9903.1  ·  334.1 MB",
                                 lambda: move(lambda: self.package(None, claude=True))))
            native = os.access(games.CLAUDE, os.X_OK)
            alternatives.append(action(tr("Linux 版を開く") if native else tr("Linux 版の配布ページ"),
                                       "Claude Desktop" if native else "claude.com",
                                       lambda: site("claude-native" if native else "claude")))
            alternatives.append(action(tr("ブラウザーで使う"), "claude.ai", lambda: site("claude-web")))
        elif kind == "steam":
            form.append(text(tr("Windows 用ゲームは Linux 版 Steam の Proton で動作するものがあります。"
                             "対応状況はゲームごとに異なります。")))
            clients = games.steam_clients(self.store)
            if clients:
                detail = games.STEAM_FIRST_RUN if games.steam_first_run(clients) else tr("Linux 版")
                options.append(action(tr("Steam を開く"), detail, lambda: move(lambda: self.app.library.launch("steam"))))
            else:
                options.append(action(tr("Steam を準備"), tr("この PC で使える Linux 版を確認"),
                                      lambda: move(lambda: self.app.library.launch("steam"))))
            options.append(action(tr("Steam の配布ページ"), "store.steampowered.com", lambda: site("steam")))
        elif kind == "xbox":
            form.append(text(tr("単体のゲームや Steam 版は Windows を用意せずに遊べる場合があります。"
                             "Xbox PC アプリや Game Pass の認証には Windows が必要です。")))
            options.append(action(tr("この PC のゲームを探す"), tr("単体のゲーム、Steam、Heroic"),
                                  lambda: move(self.app.library.find_local)))
            options.append(action(tr("このファイルを Windows に渡す"), tr("読み取り専用の CD にコピー"),
                                  lambda: move(lambda: self.app.workspace.machine(info.path))))
            options.append(action(tr("Xbox を Windows で開く"), tr("未導入なら Microsoft Store を開きます"),
                                  lambda: move(lambda: self.app.workspace.machine(xbox=Xbox()))))
            alternatives.append(action(tr("Xbox PC アプリの要件"), "xbox.com", lambda: site("xbox-pc")))
        else:
            form.append(text(tr("MSIX を使う可能性があります。署名付きの Win32 パッケージがあれば直接確認できます。"
                             "Store や UWP の登録には Windows が必要です。")))
            options.append(action(tr("別のファイルを開く"), "MSIX / AppX / EXE / MSI", lambda: choose_file(
                form, lambda path: move(lambda: self.dialogs.open_path(path)), packages=True)))
        original = button(tr("元のセットアップを Wine で開く"), lambda: form.invoke(
            lambda: move(lambda: self.dialogs.open_file(info, installer=True))))
        alternatives.set_visible(alternatives.get_first_child() is not None)
        pc = [] if kind == "xbox" else [self.pc_button(form, info.path)]
        form.append(options, details(alternatives, original, *pc, title=tr("ほかの方法")))
        form.present()

    def line_problem(self, retry=None, *, action=None):
        action = action or tr("Windows 版をそのまま試す")
        form = self.dialogs.form(tr("Windows 版 LINE"), width=485, height=435)
        form.append(text(tr("LINE の安全性チェックで停止します"), "title-2"),
                    text(tr("ログインをやり直しても、同じ版を入れ直しても解決しません。"
                         "Windows の機能を提供する Wine 側のファイルに署名がないためです。")))

        def site(key):
            task(self.app, form, tr("開いています…"), lambda _: games.site(key), lambda _: form.busy(""))

        if line_setup.chrome_available():
            form.append(text(tr("Chrome 版は 2027 年 1 月 26 日に提供終了予定です。"
                             "それまでは Chrome ウェブストアで公式の拡張機能を確認できます。")),
                        button(tr("Chrome 版の配布ページを開く"), lambda: form.invoke(lambda: site("line-chrome")),
                               "web-browser-symbolic"))
        form.append(button(tr("LINE 公式の対応状況を見る"), lambda: form.invoke(lambda: site("line-help")),
                           "help-browser-symbolic", style="flat"))
        extra = [text(line_setup.CLIENT_HINT, "dim-label", selectable=True, can_focus=False)]
        if retry:
            def proceed():
                retry()
                form.close()
            extra.append(button(action, lambda: form.invoke(proceed)))
        form.append(details(*extra, title=tr("技術情報とほかの操作") if retry else tr("技術情報")))
        form.present()

    def line_setup(self, env, *, original=None):
        form = self.dialogs.form(tr("Windows 版 LINE"), height=405, width=480)
        cached = line_setup.cache_folder(self.store)
        source = (tr("保存済みのファイルをもう一度確認します。") if cached else
                  tr("LINE 公式から本体入りのセットアップ（{0:.1f} MB）を取得します。", line_setup.FULL.size / 1000000.0))
        form.append(text(tr("LINE のセットアップ"), "title-2"), text(source),
                    text(tr("LINE の画面で言語を選び、利用規約をご確認ください。")),
                    text(tr("この版（{0}）は WinHarbor で用意した Wine 11 で、インストール後に署名の確認で止まります。", line_setup.VERSION), "warning"))
        options = {item["id"]: item["name"] for item in self.app.envs.list() if item["arch"] == "win64"}
        if self.app.envs.defaults()["mode"] == "auto":
            options["auto"] = tr("Windows（新規）")
        options["separate"] = tr("LINE 用の環境を新しく作成")
        current = "auto" if not env and "auto" in options else "separate"
        if env and env["id"] in options:
            current = env["id"]
        field, selected = choice(tr("インストール先"), options, current)
        form.append(details(listing(field), title=tr("インストール先を変更")))
        needs_wine = not components.registered_wine(self.store) and not system_available()
        cached_wine = components.installed(self.store, "wine")
        if needs_wine:
            message = (tr("保存済みの Wine 11 を確認して再登録します。") if cached_wine else
                       tr("新しい環境用に {0} の Wine 11（{1}）も取得します。", components.wine_provider(), amount('wine')))
            notice = text(message if available("wine") else wine_help())
            def update(*_):
                notice.set_visible(selected() in ("auto", "separate"))
            field.connect("notify::selected", update)
            update()
            form.append(notice)
        form.append(text(WARNING, "caption", "dim-label"))
        if original:
            def other():
                self.dialogs.open_file(original, installer=True)
                form.close()
            form.append(details(text(original.path, "caption", selectable=True),
                                button(tr("元のファイルを開く"), lambda: form.invoke(other)), title=tr("ほかの方法")))

        def install():
            target = selected()
            environment = None if target in ("auto", "separate") else target
            if needs_wine and not environment:
                components.check_platform("wine")
            form.dismiss.set_label(tr("閉じる"))

            def prepare(progress):
                # If the cached copy disappears, do not turn "open" into an
                # unannounced network download. Ask the user to reopen the offer.
                info = line_setup.prepare(self.store, local=cached, progress=progress)
                if needs_wine and not environment:
                    components.install(self.store, "wine", progress=progress, require_existing=cached_wine)
                return info

            def launch(info):
                job = line_setup.start(self.app.jobs, info, environment=environment, separate=target == "separate")
                self.dialogs.watch(form, job, installer=True)

            task(self.app, form, tr("準備中…"), prepare, launch)

        form.submit(tr("セットアップを開く") if cached else tr("取得して開く"), install)
        form.present()

    def discord_setup(self, info):
        form = self.dialogs.form(tr("Windows 版 Discord"), width=530, height=478)
        existing = discord.registered(self.store)
        if existing:
            form.append(text(tr("Discord は追加済みです"), "title-2"),
                        text(tr("再インストールせずに、アプリ一覧の Discord を開けます。")))

            def launch():
                self.dialogs.run_app(existing)
                form.close()

            form.submit(tr("Discord を開く"), launch)
            form.present()
            return

        def original():
            self.dialogs.open_file(info, installer=True)
            form.close()

        form.append(text(tr("Discord を追加"), "title-2"),
                    text(tr("ほかのアプリに影響しないよう、Discord 専用の環境を作ります。"
                         "初めて開くときは Discord の更新に数分かかることがあります。")))
        more = details(text(info.path, "caption", selectable=True),
                       button(tr("元のセットアップを Wine で開く"), lambda: form.invoke(original)), title=tr("ほかの方法"))
        form.append(more)
        form.present()

        def launch(record):
            self.app.refresh()
            self.app.clear(form.content_box)
            form.header.remove(form.submit_button)
            form.submit_button = None
            form.append(text(tr("Discord を追加しました"), "title-2"))
            self.dialogs.launch_record(form, record, inspect_file(record["path"]))

        def confirm(plan):
            form.content_box.remove(more)
            downloads = [f"{components.CATALOG[key].title}（{amount(key)}）" for key in plan.downloads]
            downloads.append("Wine Mono（85.5 MB）")
            message = tr("確認済みの Discord {0} と一致しました。", plan.release.version) if plan.release else (
                tr("動作未確認の版です。通信して Discord Inc. の署名を確認します。"))
            form.append(text(message))
            updates = None
            if plan.release and plan.release.version in discord_updates.CATALOG:
                updates = toggle(tr("初回更新をまとめて準備する"), True, discord_updates.description(plan.release.version))
                form.append(listing(updates))
            form.append(text(tr("必要に応じて {0} を取得します。", tr("、").join(downloads))),
                        text(WARNING, "caption", "dim-label"), more)

            def add():
                form.dismiss.set_label(tr("閉じる"))
                prepare = updates is not None and updates.get_active()
                task(self.app, form, tr("確認中…"), lambda report: discord.install(
                    self.store, plan, with_updates=prepare, progress=report), launch)

            form.submit(tr("追加して開く"), add)

        task(self.app, form, tr("ファイルを確認中…"), lambda _: discord.plan(self.store, info), confirm)

    def open_claude(self, app):
        state = desktop.claude_links(self.store)
        if state["automatic"] and state["enabled"] and state["app"] == app["id"]:
            self.dialogs.run_app(app)
        else:
            self.dialogs.open_file(inspect_file(app["path"]))

    def restore_claude(self, form, env):
        from .claude_links import restore

        def ready(app):
            self.app.refresh()
            self.dialogs.run_app(app)
            form.close()
        task(self.app, form, tr("Windows 版 Claude を確認中…"), lambda _: restore(self.store, env), ready)

    def pc_button(self, form, path):
        def show():
            self.app.workspace.machine(path)
            form.close()
        return button(tr("Windows 仮想 PC に渡す…"), lambda: form.invoke(show), style="flat")

    def package(self, path, *, claude=False):
        if path is not None and Path(path).suffix.lower() in (".appxbundle", ".msixbundle"):
            form = self.dialogs.form(tr("Windows パッケージ"), height=360, width=500)
            form.append(text(Path(path).name, "title-2", selectable=True),
                        text(tr("複数のパッケージをまとめたバンドルは、Windows 上でインストールしてください。"
                             "仮想 PC に渡す場合は、Windows 側で配布元と署名を確認してから開いてください。")),
                        self.pc_button(form, str(path)))
            form.present()
            return
        form = self.dialogs.form(tr("Windows アプリを追加"), height=505, width=525)
        form.present()
        if path is None:
            form.invoke(lambda: self._confirm(form, None))
            return
        handoff = self.pc_button(form, str(path))
        form.append(handoff)

        def previewed(package):
            if claude and not package.claude:
                raise Problem(tr("保存済みのパッケージが Claude と一致しません。"))
            form.content_box.remove(handoff)
            self._confirm(form, package)
            form.append(handoff)

        task(self.app, form, tr("パッケージの種類を確認中…"), lambda _: packages.preview(path), previewed)

    def _confirm(self, form, package):
        download = package is None
        claude = download or package.claude
        if download:
            form.append(text("Claude for Windows", "title-2"),
                        text(tr("19.9903.1  ·  x64  ·  downloads.claude.ai から 334.1 MB を取得します。")))
        else:
            form.append(text(package.name, "title-2", selectable=True),
                        text(tr("{0}  ·  {1}  ·  署名は追加時に検証します", package.version, package.arch)),
                        text(package.path, "caption", "dim-label", selectable=True))
        defaults = self.app.envs.defaults()
        options = {}
        if defaults["mode"] == "auto":
            options["auto"] = tr("Windows（新規）")
        for env in self.app.envs.list():
            if env["arch"] == "win64" or not (download or package.arch == "x64"):
                options[env["id"]] = env["name"] + (tr("  ·  標準") if env["id"] == defaults.get("id") else "")
        if not options:
            raise Problem(tr("実行環境の画面で 64 bit の環境を作成してから選択してください。"))
        field, selected = choice(tr("追加先"), options, defaults.get("id"))
        controls = listing(field)
        use_wine = None
        cached_wine = components.installed(self.store, "wine")
        if "auto" in options and available("wine") and not components.registered_wine(self.store):
            use_wine = toggle(tr("新しい環境に Wine 11 を使う"), True,
                              tr("保存済みの Wine 11 を確認して再登録します。") if cached_wine else
                              tr("{0} から Wine 11 を取得します（{1}）。", components.wine_provider(), amount('wine')))
            field.connect("notify::selected", lambda *_: use_wine.set_visible(selected() == "auto"))
            controls.append(use_wine)
        needs_signatures = not components.installed(self.store, "signatures")
        downloads = text("", "accent")

        def update_downloads(*_):
            parts = []
            if needs_signatures:
                parts.append(tr("署名の確認用に osslsigncode（{0}）", amount('signatures')))
            wine = use_wine and selected() == "auto" and use_wine.get_active()
            if wine and not cached_wine:
                parts.append(tr("アプリの起動用に {0} の Wine 11（{1}）", components.wine_provider(), amount('wine')))
            notice = tr("{0}を取得します。", tr("、").join(parts)) if parts else ""
            if wine and cached_wine:
                notice += tr("保存済みの Wine 11 を再登録します。")
            downloads.set_label(notice)
            downloads.set_visible(bool(notice))

        if use_wine:
            use_wine.connect("notify::active", update_downloads)
            field.connect("notify::selected", update_downloads)
        update_downloads()
        form.append(downloads, text(tr("署名と内容を確認してからアプリ一覧に追加します。"
                                    "証明書が有効か確認するために通信します。")))
        if claude or package.services:
            note = (tr("Cowork や自動更新など、Windows サービスが必要な機能は利用できない場合があります。")
                    if claude else tr("Windows サービスは登録されません。"))
            form.append(text(note, "dim-label"))
        form.append(text(WARNING, "caption", "dim-label"), details(controls))

        def add():
            target = selected()
            with_wine = target == "auto" and use_wine and use_wine.get_active()
            if target == "auto" and not with_wine and not system_available() and not components.registered_wine(self.store):
                raise Problem(tr("詳細設定で Wine 11 の使用をオンにしてください。") if use_wine else wine_help())

            def work(progress):
                if needs_signatures:
                    components.install(self.store, "signatures", progress=progress)
                if with_wine:
                    components.install(self.store, "wine", progress=progress, require_existing=cached_wine)
                env = None if target == "auto" else target
                if download:
                    return packages.install_claude(self.store, environment=env, progress=progress)
                return packages.import_package(self.store, package, environment=env, progress=progress)
            task(self.app, form, tr("準備中…"), work, lambda result: self._installed(form, result))
        form.submit(tr("取得して追加") if download else tr("検証して追加"), add)

    def _installed(self, form, result):
        self.app.clear(form.content_box)
        form.header.remove(form.submit_button)
        summary = tr("追加しました") if result["added"] else tr("登録済みの内容と一致しました")
        form.append(text(tr("{0} を{1}", result['name'], summary) if result["added"] else summary, "title-2"),
                    text(tr("署名と内容を確認しました  ·  {0}", result['version'])))
        app = self.store.get("apps", result["id"])
        if packages.is_claude(self.store, app):
            links = button(tr("ログイン設定"), lambda: form.invoke(lambda: self.app.preferences.claude(form, app)))
            form.append(listing(row(tr("Claude のログイン"), tr("ブラウザーから Windows 版に戻る"), controls=(links,))))
        form.append(text(WARNING, "dim-label"),
                    details(text(tr("署名者"), "heading"), text(result["publisher"], selectable=True),
                            text("SHA-256", "heading"), text(result["sha256"], selectable=True),
                            text(tr("起動先"), "heading"), text(result["path"], selectable=True), title=tr("確認した内容")))
        info = inspect_file(app["path"])
        form.submit(tr("起動"), lambda: self.dialogs.launch_record(form, app, info))
        form.dismiss.set_label(tr("閉じる"))
        self.app.refresh()
        if self.app.window:
            self.app.refresh_wine()

    def finished(self, form, job, *, game, pending=None):
        # A bootstrapper can exit successfully before its installer. Only show
        # candidates here. The user's choice is what authorizes the next step.
        self.app.clear(form.content_box)
        form.busy("")
        if form.submit_button:
            form.submit_button.set_visible(False)
        subject = tr("ゲーム") if game else tr("アプリ")
        title = tr("ファイルを開くアプリを選択") if pending else tr("起動する{0}を選択", subject)
        form.set_title(title)
        form.header.set_title_widget(Adw.WindowTitle(title=title))
        form.dismiss.set_label(tr("閉じる"))
        if pending:
            form.append(text(job["title"], "title-2"))
        candidates = box(gap=10)
        form.append(candidates)
        if action := self.recovery(form, job):
            form.append(action)
        env = self.store.get("environments", job["environment"])

        def discover():
            self.dialogs.discover(env, pending=pending)
            form.close()

        def browse():
            self._choose_program(form, env, game=game, pending=pending)

        def search(_):
            found = self.app.apps.recent_programs(env, job["started"])
            warnings = []
            hints = file_support.hints(self.store, [info.path for info in found], warnings)
            programs = [Program(info, discovered_name(info), env["id"], env["name"]) for info in found]
            if pending:
                preferred = [item for item in programs if file_support.matches(
                    item.path, pending.extensions, hints, infer=not pending.precise)]
            else:
                preferred = setup_matches(job["title"], programs)
                if not preferred:
                    preferred = [item for item in programs if file_support.recommendation(item.path, hints)]
            paths = {item.path for item in preferred}
            others = [item for item in programs if item.path not in paths]
            if not preferred:
                preferred, others = others, []
            return preferred, others, hints, warnings

        def display(result, initial):
            primary, others, hints, warnings = result
            self.app.clear(candidates)
            for message in warnings:
                candidates.append(text(message, "warning"))
            tools.set_expanded(not primary or bool(pending))
            height = 450 if pending or not primary else 315
            form.set_default_size(620, height + 76 * min(len(primary), 3))
            if primary:
                if pending:
                    candidates.append(text(tr("新しいアプリの候補"), "heading"))
                    candidates.append(text(tr("「{0}」を開くアプリを選んでください。", pending.title)))
                else:
                    heading = tr("「{0}」を起動しますか？", primary[0].name) if len(primary) == 1 else tr("使いたい{0}を選んでください", subject)
                    candidates.append(text(heading, "title-2"))
                    add_label = tr("ゲームに追加") if game else tr("一覧に追加")
                    candidates.append(text(tr("起動すると、次回から一覧で開けます。今は開かない場合は「{0}」を選んでください。", add_label)))
                menu = None
                if not pending and desktop.installed(self.store):
                    group = file_support.recommendation(primary[0].path, hints) if len(primary) == 1 and not others else None
                    menu = MenuChoice(group, menu_title=tr("選んだアプリを Linux のメニューにも追加"))
                root = self.store.paths.prefix(env["id"]) / "drive_c"

                def make_row(item):
                    path = "C:\\" + str(Path(item.path).relative_to(root)).replace("/", "\\")
                    controls = self.dialogs.program_controls(form, item, game=game, after_setup=True,
                                                            menu=menu, pending=pending)
                    option = row(item.name, path, controls=controls)
                    self.app.program_icon(option, item.path)
                    return option

                self._program_list(candidates, primary, make_row)
                if others:
                    extra = box(gap=8)
                    self._program_list(extra, others, make_row)
                    candidates.append(details(extra, title=tr("その他の候補（{0}件）", len(others))))
                if menu:
                    candidates.append(menu.widget)
                if job["phase"] == "draining" and initial:
                    candidates.append(text(tr("セットアップが続いている場合は、終了後にもう一度探してください。"), "dim-label"))
            else:
                empty = text(tr("{0}本体はまだ見つかりません。", subject), "heading")
                candidates.append(empty)
                if pending:
                    candidates.append(text(tr("「{0}」はまだアプリに渡していません。", pending.title)))
                candidates.append(text(tr("セットアップ画面が開いている場合は、最後まで進めてから「もう一度探す」を押してください。")))
                candidates.append(text(tr("インストール先が分かる場合は、C ドライブから本体の .exe ファイルを選べます。"), "dim-label"))
                if initial and job["phase"] == "draining":
                    self._search_after_exit(form, job["id"], empty, refresh, game=game, pending=pending)

        def refresh(*, initial=False):
            task(self.app, form, tr("新しいアプリを探しています…"), search, lambda result: display(result, initial))

        all_apps = button(tr("以前に入れたアプリも探す"), lambda: form.invoke(discover), "edit-find-symbolic", style="flat")
        tools = details(
            button(tr("もう一度探す"), lambda: form.invoke(refresh), "view-refresh-symbolic"),
            button(tr("{0}本体を選ぶ…", subject), lambda: form.invoke(browse), "folder-open-symbolic"),
            box(all_apps, button(tr("ログを表示"), lambda: self.dialogs.log(job, parent=form), style="flat"),
                horizontal=True),
            title=tr("目的の{0}が見つからないとき", subject),
        )
        form.append(tools)
        self.app.refresh()
        refresh(initial=True)

    @staticmethod
    def _program_list(parent, programs, make_row):
        # Keep icon loading bounded, including when a package installs many utilities.
        view = listing()
        parent.append(view)
        shown = 0

        def append_page():
            nonlocal shown
            for item in programs[shown:shown + 8]:
                view.append(make_row(item))
                shown += 1
            more.set_visible(shown < len(programs))
            more.set_label(tr("さらに表示（残り{0}件）", len(programs) - shown))

        more = button(tr("さらに表示"), append_page)
        parent.append(more)
        append_page()

    def _search_after_exit(self, form, key, empty, refresh, *, game, pending):
        # Another open application may keep the shared drive active. Poll only
        # the job record and stop once the user has retried or left this screen.
        deadline = time.monotonic() + 300

        def check_exit():
            if (form.get_visible() and empty.get_parent() and not form.spinner.get_spinning()
                    and not form.message.get_visible() and time.monotonic() < deadline):
                with report_errors(form.failure):
                    current = self.app.jobs.get(key)
                    if current["ended"] is None:
                        return GLib.SOURCE_CONTINUE
                    if current["phase"] == "done":
                        refresh()
                    elif current["phase"] in ("failed", "lost"):
                        self.dialogs._launch_problem(form, current, installer=True, game=game,
                                                     pending=pending, review=None)
            return GLib.SOURCE_REMOVE

        GLib.timeout_add(1500, check_exit)

    def _choose_program(self, form, env, *, game, pending):
        """Review a manually located EXE in the same drive, including custom install folders."""
        prefix = self.app.envs.prefix(env)
        if not prefix:
            raise Problem(tr("インストール先が見つかりません。"))
        drive = prefix / "drive_c"

        def review(path):
            if not form.get_visible():
                return
            if pending:
                pending.checked_paths()
            target = Path(path)
            if not target.is_relative_to(drive) or target.resolve() != target:
                raise Problem(tr("セットアップと同じ C ドライブにあるアプリ本体を選んでください。"))
            info = inspect_file(target)
            if (info.path != str(target) or info.wine_builtin or start_menu.auxiliary(target.stem)
                    or diagnostics.kind(info) != "exe"):
                raise Problem(tr("セットアップや更新用のファイルは使えません。アプリ本体の .exe ファイルを選んでください。"))
            compatible(env, info)
            if pending:
                self.dialogs.review_document(info, pending)
            else:
                self.dialogs.open_file(info, game=game)
            form.close()

        choose_file(form, lambda path: form.invoke(lambda: review(path)),
                    initial_folder=drive, title=tr("Windows アプリを選ぶ"))

    def recovery(self, form, job, message=""):
        if message == line_setup.CLIENT_HINT:
            def explain():
                self.line_problem()
                form.close()
            return button(tr("LINE の対応状況を見る"), lambda: form.invoke(explain))
        if message == diagnostics.LINE_HINT:
            def retry():
                env = self.store.get("environments", job["environment"])
                self.line_setup(env)
                form.close()
            return button(tr("LINE のセットアップを開く"), lambda: form.invoke(retry))
        if not job["path"] or not diagnostics.INSTALLER.search(Path(job["path"]).stem):
            return
        cached = self.app.jobs.cached_claude(job["path"])
        if cached:
            def recover():
                self.package(cached, claude=True)
                form.close()
            return button(tr("取得済みの Claude を検証"), lambda: form.invoke(recover))
