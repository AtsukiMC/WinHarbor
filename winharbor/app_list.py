"""GTK rows for installed programs, Start Menu suggestions and downloads."""

from collections import Counter
from pathlib import Path
from threading import Event

from . import (
    diagnostics,
    diskmark,
    documents,
    file_support,
    line_setup,
    packages,
    resolve_export,
)
from .common import search_key
from .document_view import download_list, offer_shortcut
from .i18n import tr
from .jobs import PHASES
from .widgets import (
    Gtk,
    adaptive_status,
    box,
    button,
    choose_file,
    details,
    listing,
    placeholder,
    row,
    text,
)

APP_BATCH = 60


class AppList:
    def __init__(self, host, *, show_activity, log_icon):
        self.host = host
        self.show_activity = show_activity
        self.log_icon = log_icon
        self.installers_expanded = False

    def show_apps(self):
        host = self.host
        host.clear(host.app_rows)
        apps = host.library_rows
        total = len(apps) + len(host.menu_rows) + len(host.downloads)
        host.search_box.set_visible(bool(total) and (total > 1 or bool(host.filter)))
        layout = Gtk.Orientation.VERTICAL if host.split.get_collapsed() else Gtk.Orientation.HORIZONTAL
        host.app_tools.set_orientation(layout)
        host.app_tools.set_visible(host.search_box.get_visible() or host.find_apps.get_visible())
        host.open_files.set_visible(bool(total))
        host.primary.set_visible(bool(total))
        if host.menu_warnings:
            host.app_rows.append(text(tr("一部の場所を検索できませんでした。「インストール済みを探す」で詳細を確認できます。"),
                                      "warning"))
        if not total:
            self._welcome()
            return
        query = search_key(host.filter)
        matches = [app for app, terms in apps if query in terms]
        found = [item for item, terms in host.menu_rows if query in terms]
        recent = [item for item in host.downloads if query in search_key(f"{item.product.title} {item.path}")]
        if not matches and not found and not recent:
            self._no_matches()
            return
        running, failures = host.app_states
        programs, installers = [], []
        shown = matches[:host.visible_apps]
        for app in shown:
            key = app["id"]
            if key not in host.installer_rows:
                host.installer_rows[key] = host.is_installer(app)
            (installers if host.installer_rows[key] else programs).append(app)
        if any(packages.is_claude(host.store, app) for app in shown):
            host.preferences.claude_hint(host.app_rows)
        suggestions = found[:host.visible_apps - len(shown)]
        duplicates = Counter([app["name"] for app in matches] + [item.name for item in found])
        if programs or suggestions:
            view = listing()
            view.add_css_class("programs")
            for app in programs:
                view.append(self.app_row(app, running, failures, installer=False,
                                         duplicate=duplicates[app["name"]] > 1))
            for program in suggestions:
                view.append(self.menu_row(program, duplicate=duplicates[program.name] > 1))
            host.app_rows.append(view)
        if recent:
            host.app_rows.append(text(tr("ダウンロードから追加"), "heading", margin_top=6))
            host.app_rows.append(download_list(host.download_directory, recent, host.guard(host.dialogs.open_download),
                                                accept_drop=host.accept_document))
        if installers:
            collapsible = bool(programs or suggestions) and not query
            self._installers(installers, running, failures, collapsible=collapsible)
        remaining = len(matches) + len(found) - len(shown) - len(suggestions)
        if remaining:
            def more():
                host.visible_apps += APP_BATCH
                self.show_apps()

            host.app_rows.append(button(tr("さらに {0} 件を表示", min(remaining, APP_BATCH)), host.guard(more)))

    def _show_installers(self, group, _):
        self.installers_expanded = group.get_expanded()

    def shortcut_button(self, item, path):
        host = self.host
        group = file_support.recommendation(path, host.type_hints)
        if host.document_shortcuts is not None and group:
            return button(tr("開くファイルの種類…"), host.guard(lambda: offer_shortcut(host, item, group)),
                          "text-x-generic-symbolic", compact=host.split.get_collapsed(), style="flat")

    def menu_row(self, program, *, duplicate=False):
        host = self.host
        blocked = program.path in host.incompatible
        launch = button(tr("原因を確認") if blocked else tr("起動"), host.guard(lambda: host.dialogs.open_program(program)),
                        "dialog-warning-symbolic" if blocked else "media-playback-start-symbolic",
                        compact=host.split.get_collapsed())
        more = button(tr("アプリの詳細"), host.guard(lambda: host.dialogs.program_details(program)),
                      "view-more-symbolic", compact=True)
        subtitle = line_setup.ISSUE_TITLE if blocked else Path(program.path).name
        if duplicate:
            subtitle += f"  ・  {program.env_name}"
        controls = [launch]
        if not blocked and (shortcut := self.shortcut_button(program, program.path)):
            controls.append(shortcut)
        item = row(program.name, subtitle, controls=(*controls, more))
        host.program_icon(item, program.path)
        host.accept_document(item, program)
        item.set_tooltip_text(program.path if duplicate else None)
        return item

    def app_row(self, app, active, failures, *, installer=None, duplicate=False):
        host = self.host
        if installer is None:
            installer = host.is_installer(app)
        settings = button(tr("アプリ設定"), host.guard(lambda: host.dialogs.edit_app(app)),
                          "preferences-system-symbolic", compact=True)
        jobs, links = active.get(app["id"], ([], {}))
        running = bool(jobs)
        subtitle = ""
        if not running and not installer and (reason := host.unavailable_apps.get(app["path"])):
            if reason == "missing":
                message = tr("アプリ本体が見つかりません")
                action = button(tr("場所を選び直す"), host.guard(lambda: host.folders.locate_app(app)),
                                "folder-open-symbolic", compact=host.split.get_collapsed())
            else:
                message = tr("アプリの保存先にアクセスできません")
                action = button(tr("再確認"), host.refresh, "view-refresh-symbolic", compact=host.split.get_collapsed())
            if duplicate:
                message += f'  ・  {app["env_name"]}  ・  {Path(app["path"]).name}'
            item = row(app["name"], message, image="dialog-warning-symbolic", controls=(action, settings))
            item.set_tooltip_text(app["path"])
            return item
        if not running and app["path"] in host.incompatible:
            subtitle = line_setup.ISSUE_TITLE
            primary = button(tr("原因を確認"), host.guard(lambda: host.dialogs.run_app(app)),
                             "dialog-warning-symbolic", compact=host.split.get_collapsed())
            controls = [primary]
        elif not running:
            title = tr("インストール") if installer else tr("起動")
            primary = button(title, host.guard(lambda: host.dialogs.run_app(app)), "media-playback-start-symbolic",
                             compact=host.split.get_collapsed())
            controls = [primary]
        else:
            primary, controls, subtitle = self._running_controls(app, jobs, installer, settings)
        if links:
            subtitle += tr(" ・ ログイン用リンクをアプリに送りました") if any(links.values()) else tr(" ・ ブラウザー連携中")
        if running and (len(links) == 1 or packages.is_claude(host.store, app)):
            scheme = next(iter(links), "claude")
            controls.append(button(tr("ログイン設定"), host.guard(lambda: host.preferences.configure_link(scheme, app)),
                                   "web-browser-symbolic", compact=host.split.get_collapsed()))
        elif (not running and app["path"] not in host.incompatible
              and (failure := failures.get((app["id"], app["path"], app["environment"])))):
            if diskmark.possible_window_close(failure):
                subtitle = tr("前回の終了値 {0}", failure['code'])
                action, icon = tr("ログを表示"), self.log_icon
            else:
                subtitle = (tr("前回の実行でエラーが記録されました") if failure["code"]
                            else tr("前回の起動を確認できませんでした"))
                action, icon = tr("原因を確認"), "dialog-warning-symbolic"
            controls.append(button(action, host.guard(lambda: host.dialogs.log(host.jobs.get(failure["id"]))),
                                   icon, compact=host.split.get_collapsed()))
        if installer and not running:
            def find_program():
                env = host.store.get("environments", app["environment"])
                host.dialogs.discover(env, product=diagnostics.installer_product(app["path"]))
            controls.insert(0, button(tr("本体を探す"), host.guard(find_program), "edit-find-symbolic",
                                      compact=host.split.get_collapsed()))
        elif not running and not subtitle and host.document_shortcuts is not None:
            if group := host.document_shortcuts.get(app["id"]):
                labels = [documents.type_title(k) for k in documents.groups(group)]
                subtitle = tr("ファイルの種類  ・  ") + "、".join(labels[:2])
                if len(labels) > 2:
                    subtitle += tr(" ほか {0} 種類", len(labels) - 2)
            elif shortcut := self.shortcut_button(app, app["path"]):
                controls.append(shortcut)
        if duplicate:
            subtitle = "  ・  ".join(filter(None, (subtitle, app["env_name"])))
        if diagnostics.resolve_program(app["path"]):
            controls.append(button(tr("MP4 に変換"), host.guard(self._resolve_export),
                                   "video-x-generic-symbolic", compact=host.split.get_collapsed()))
        item = row(app["name"], subtitle, controls=(*controls, settings))
        if running:
            # Activating the row itself must never shut down the app.
            item.set_activatable_widget(primary)
        host.program_icon(item, app["path"])
        if not installer:
            host.accept_document(item, app)
        item.set_tooltip_text(app["path"] if duplicate else None)
        return item

    def _resolve_export(self):
        from .workspace import task

        form = self.host.dialogs.form(tr("MP4 に変換"), width=490, height=335)
        cancel = Event()
        form.connect("close-request", lambda *_: cancel.set())
        source = text("", "heading", selectable=True)

        def selected(path):
            if not cancel.is_set():
                source.set_label(path)
                form.submit_button.set_sensitive(bool(path))

        def choose():
            selected("")
            choose_file(form, selected, programs=False, title=tr("MOV ファイルを選ぶ"))

        def done(target):
            if target is None:
                return
            form.dismiss.set_label(tr("閉じる"))
            form.submit_button.set_visible(False)
            form.append(text(tr("MP4 を保存しました"), "heading"), text(str(target), selectable=True),
                        button(tr("保存先を開く"), self.host.guard(lambda: self.host.folders._reveal(target)),
                               "folder-open-symbolic"))
            prompt.set_visible(False)

        def start():
            path = source.get_label()
            if not path or cancel.is_set() or form.spinner.get_spinning():
                return
            task(self.host, form, tr("MP4 に変換中…"),
                 lambda progress: resolve_export.convert(path, cancel, progress), done)

        prompt = box(text(tr("Resolve のクイックエクスポートで「ProRes 422 HQ」を選び、書き出した MOV を指定してください。")),
                     button(tr("MOV ファイルを選ぶ"), choose, "folder-open-symbolic"), source,
                     text(tr("同じフォルダーに H.264 の MP4 を作成します。元の動画と既存のファイルは残ります。"),
                          "dim-label"))
        form.append(prompt)
        form.submit(tr("変換する"), start).set_sensitive(False)
        form.present()

    def _running_controls(self, app, jobs, installer, settings):
        host = self.host
        if any(job["phase"] == "waiting_exit" for job in jobs):
            # A closing process and its queued replacement are one action.
            # Do not offer another reopen or count them as two running apps.
            activity = button(tr("実行状況"), self.show_activity,
                              "content-loading-symbolic", compact=host.split.get_collapsed())
            return activity, [activity], PHASES["waiting_exit"]
        primary = settings
        stoppable = [job for job in jobs if job["kind"] == "exe" and job["phase"] == "running"]
        if stoppable:
            controls = [host.stop_button(stoppable)]
            closing = len(jobs) == 1 and jobs[0]["id"] in host.closing_jobs
            if not installer:
                primary = button(tr("開き直す…") if closing else tr("表示"),
                                 host.guard(lambda: host.dialogs.present_app(app, stoppable)),
                                 "view-refresh-symbolic" if closing else "focus-windows-symbolic",
                                 compact=host.split.get_collapsed())
                controls.insert(0, primary)
            subtitle = tr("実行中") if len(jobs) == 1 else tr("{0} 件を実行中", len(jobs))
            if closing:
                subtitle = tr("終了処理中")
            elif len(jobs) == 1 and jobs[0]["id"] in host.dialogs.close_requests:
                subtitle = tr("終了を依頼中")
        elif any(job["phase"] in ("running", "app_stopping", "stopping") for job in jobs):
            controls = []
            subtitle = tr("インストール中") if any(j["phase"] == "running" for j in jobs) else tr("停止処理中")
        else:
            primary = button(tr("実行状況"), self.show_activity,
                             "content-loading-symbolic", compact=host.split.get_collapsed())
            controls = [primary]
            subtitle = tr("インストールの準備中") if installer else tr("起動の準備中")
        return primary, controls, subtitle

    def _welcome(self):
        host = self.host
        host.filter = ""
        host.search_box.set_text("")
        start = placeholder(
            tr("Windows アプリを追加"),
            tr("ダウンロードしたファイルを選ぶと、起動やインストールに進めます。\n"
               ".exe、.msi、.zip をここにドロップしても開けます。"), "icon.svg")
        choose = button(tr("アプリを選ぶ"), host.guard(host.pick_program), "folder-open-symbolic",
                        style="suggested-action")
        choose.add_css_class("pill")
        open_files = button(tr("文書や画像を開く"), host.guard(host.pick_documents), style="flat")
        actions = box(choose, open_files, gap=6)
        actions.set_halign(Gtk.Align.CENTER)
        start.set_child(actions)
        host.app_rows.append(adaptive_status(start, title=tr("Windows アプリ"),
                                             description=tr(".exe、.msi、.zip を選べます。")))

    def _no_matches(self):
        host = self.host
        hint = (tr("一覧にないアプリは「インストール済みを探す」で検索できます。")
                if host.find_apps.get_visible() else tr("「アプリを追加」からダウンロードしたアプリを選べます。"))
        empty = placeholder(tr("見つかりません"), hint, "edit-find-symbolic")
        clear = button(tr("すべて表示"), lambda: host.search_box.set_text(""))
        clear.set_halign(Gtk.Align.CENTER)
        empty.set_child(clear)
        host.app_rows.append(adaptive_status(empty, title=tr("見つかりません")))

    def _installers(self, installers, running, failures, *, collapsible):
        host = self.host
        view = listing(*(self.app_row(item, running, failures, installer=True) for item in installers))
        view.add_css_class("programs")
        attention = any(item["id"] in running or (item["id"], item["path"], item["environment"]) in failures
                        for item in installers)
        if collapsible and not attention:
            group = details(view, title=tr("インストーラー（{0}）", len(installers)))
            group.set_expanded(self.installers_expanded)
            group.connect("notify::expanded", self._show_installers)
            host.app_rows.append(group)
        else:
            host.app_rows.append(text(tr("インストーラー"), "heading", margin_top=8))
            host.app_rows.append(view)
