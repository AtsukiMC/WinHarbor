"""Opt-in desktop integrations. Showing a page never changes the user's defaults."""

from pathlib import Path

from . import (
    VERSION,
    browser,
    desktop,
    downloads,
    i18n,
    log_storage,
    packages,
    report_view,
    updates,
)
from .common import Problem
from .i18n import tr
from .widgets import (
    Form,
    GLib,
    Gtk,
    alert,
    box,
    button,
    choice,
    listing,
    row,
    text,
    toggle,
)
from .workspace import task


def chooser_switch(active):
    return toggle(tr("「Windows アプリで開く」を追加"), active,
                  tr("文書や画像を右クリックして、未登録のアプリ（.exe）も選べます。"))


class Preferences:
    def __init__(self, app):
        self.app = app
        self.store = app.store

    def integrations(self, body):
        body.append(text(tr("Linux との連携"), "heading"))
        items = listing()
        enabled = desktop.advertisement(self.store)
        if enabled is None:
            if Path(__file__).absolute().parents[1].is_file():
                install = button(tr("追加"), self.app.guard(self.install))
                items.append(row(tr("メニューに WinHarbor を追加"), tr("アプリメニューから直接開けます"),
                                 image="view-grid-symbolic", controls=(install,)))
            else:
                items.append(row(tr("開発用の起動"), tr("デスクトップ連携にはビルド済みの WinHarbor が必要です")))
        else:
            subtitle = tr("右クリックで WinHarbor を選べるようにします")
            if enabled:
                subtitle = tr("選んだ EXE・MSI をすぐに起動") if desktop.quick_open(self.store) else tr("起動前にファイルを確認")
                if desktop.archive_open(self.store):
                    subtitle += tr("  ·  ZIP は中身を確認")
                if desktop.text_open(self.store):
                    subtitle += tr("  ·  テキストはアプリを選択")
            if desktop.chooser_enabled(self.store):
                subtitle = (subtitle + "  ·  " if enabled else "") + tr("Windows アプリで開く")
            change = button(tr("設定"), self.app.guard(lambda: self.app.workspace.file_manager(enabled)))
            items.append(row(tr("ファイルマネージャー"), subtitle, image="folder-open-symbolic", controls=(change,)))
            state = desktop.claude_links(self.store)
            if state["configured"] or next(packages.registered_claude(self.store), None):
                items.append(self._login_row(state))
            for scheme, rule in desktop.browser_rules(self.store).items():
                if scheme != "claude":
                    items.append(self._link_row(scheme, rule))
        suggestions = toggle(tr("ダウンロードしたアプリを表示"), downloads.enabled(self.store),
                             tr("ダウンロードフォルダーから対応する EXE と ZIP を探します。自動では追加しません。"))

        def change_suggestions(control, _):
            def update():
                downloads.set_enabled(self.store, control.get_active())
                self.app.downloads = []
                self.app.menu_revision += 1
            self.app.guard(update)()
            active = downloads.enabled(self.store)
            if control.get_active() != active:
                control.set_active(active)

        suggestions.connect("notify::active", change_suggestions)
        items.append(suggestions)
        body.append(items)

    def install(self, *, parent=None, after=None):
        form = Form(self.app, parent or self.app.window, tr("WinHarbor を追加"), height=555)
        advertise = toggle(tr("ファイルを開く候補に追加"), True, tr("EXE や MSI を右クリックして WinHarbor を選べます。"))
        quick = toggle(tr("選んだらすぐに起動"), False, tr("オンにすると EXE や MSI の起動前に確認しません。"))
        archives = toggle(tr("ZIP を開く候補にも追加"), False, tr("ZIP の中身を確認してからアプリを追加できます。"))
        chooser = chooser_switch(True)
        options = listing(quick, chooser, archives)
        advertise.connect("notify::active", lambda *_: options.set_sensitive(advertise.get_active()))
        form.append(text(tr("このアカウントのアプリメニューに WinHarbor を追加します。")),
                    listing(advertise), options,
                    text(tr("信頼できるファイルだけを開いてください。Windows アプリは PC 内のファイルにアクセスできます。"
                         "既定のアプリを指定していない場合、ファイルを開くアプリが変わることがあります。"), "dim-label"))

        def confirm():
            choice = True if advertise.get_active() else None
            include_zip = True if choice and archives.get_active() else None
            direct = quick.get_active() if choice else None
            documents = chooser.get_active() if choice else None
            task(self.app, form, tr("追加中…"), lambda _: desktop.install(
                advertise=choice, quick=direct, archives=include_zip, choose_files=documents), done)

        def done(result):
            self.app.dialogs.saved(form, tr("アプリメニューに追加しました"))
            if result["error"]:
                alert(parent or self.app.window, tr("登録について"), result["error"])
            elif after:
                after()

        form.submit(tr("追加"), confirm)
        form.present()

    def about(self):
        info = box(text("WinHarbor " + VERSION, "dim-label", "caption", hexpand=True), horizontal=True)
        info.append(button(tr("更新を確認"), self.app.guard(self.check_updates)))
        report = button(tr("問題を報告"), self.app.guard(lambda: report_view.show(self.app, self.app.window)),
                        "dialog-warning-symbolic")
        if desktop.advertisement(self.store) is not None:
            remove = tr("登録を解除") if desktop.system_integration(self.store) else tr("アンインストール")
            info.append(button(remove, self.app.guard(self.uninstall), style="flat"))
        logs = button(tr("ログの管理"), self.app.guard(self.manage_logs))
        language, selected = choice(tr("表示言語"), {
            "auto": tr("システムに合わせる"), "ja": "日本語", "en": "English",
        }, i18n.preference())

        def change_language(control, _):
            i18n.save_language(selected())
            control.set_subtitle(tr("WinHarbor を開き直すと言語が変わります。"))

        language.connect("notify::selected", self.app.guard(change_language))
        return box(listing(language), report, logs, info)

    def manage_logs(self):
        form = Form(self.app, self.app.window, tr("ログの管理"), width=480, height=380)
        form.dismiss.set_label(tr("閉じる"))

        def loaded(data):
            size, count, days = data
            period, selected = choice(tr("ログの保存期間"), {
                0: tr("自動で削除しない"), 7: tr("7 日間"), 30: tr("30 日間"), 90: tr("90 日間"),
            }, days)

            def apply(clear=False):
                value = selected()
                if not clear and not value:
                    log_storage.configure(self.store, 0)
                    form.close()
                    return

                def accept():
                    def remove(_):
                        if clear:
                            log_storage.clear(self.store)
                        else:
                            log_storage.configure(self.store, value)
                    task(self.app, form, tr("削除中…"), remove, lambda _: form.close())

                message = (tr("終了したアプリのログをすべて削除します。") if clear else
                           tr("終了から {0} 日を過ぎたログを今すぐ削除し、今後も自動で削除します。", value))
                alert(form, tr("ログを削除しますか？"), message, confirm=tr("削除"), action=accept)

            form.append(text(tr("終了したアプリのログ　{0} 件　{1:.1f} MiB", count, size / 1048576), "heading"),
                        text(tr("実行中のログ、起動履歴、アプリのデータは残ります。")),
                        listing(period), button(tr("ログを今すぐ削除"), lambda: apply(True)))
            form.submit(tr("保存"), apply)

        form.present()
        task(self.app, form, tr("ログを確認中…"), lambda _: log_storage.usage(self.store), loaded)

    def check_updates(self):
        form = Form(self.app, self.app.window, tr("WinHarbor の更新"), width=450, height=440)
        form.dismiss.set_label(tr("閉じる"))
        form.append(text(tr("現在のバージョン　{0}", VERSION), "heading"))

        source = updates.install_source()
        form.append(text({"system": tr("システムのパッケージ"), "user": tr("ユーザー用インストール"),
                          "portable": tr("ポータブル版")}[source], "dim-label"))
        if source == "system":
            form.append(text(tr("システム版は配布ページからパッケージを入手して更新できます。")),
                        button(tr("配布ページを開く"), lambda: report_view.open_page(
                            form, "https://github.com/AtsukiMC/WinHarbor/releases/latest")))

        def finished(_):
            form.submit_button.set_visible(False)
            form.dismiss.set_label(tr("WinHarbor を終了"))
            form.append(text(tr("更新が完了しました。WinHarbor を終了し、アプリメニューから開き直してください。")))
            form.connect("close-request", lambda *_: self.app.quit())

        def ready(release):
            if not release:
                form.append(text(tr("利用できる更新はありません。")))
                return
            form.append(text(tr("バージョン {0} に更新できます。", release.version)))
            if source == "system":
                # Do not shadow a distro package with a second installation.
                return
            form.append(text(tr("このアカウントだけを更新します。作業を保存し、Windows アプリを閉じてください。"
                             "設定は引き継がれます。システムのパッケージは変更しません。")))

            def install():
                form.set_deletable(False)
                form.dismiss.set_sensitive(False)

                def restore(*_):
                    if not form.spinner.get_spinning():
                        form.set_deletable(True)
                        form.dismiss.set_sensitive(True)

                form.spinner.connect("notify::spinning", restore)
                task(self.app, form, tr("更新を取得して確認中…"), lambda _: updates.apply(release, self.app.jobs), finished)

            form.submit(tr("更新する"), install)

        form.append(Gtk.LinkButton.new_with_label(
            f"https://github.com/{updates.REPOSITORY}/releases/latest", tr("ブラウザーで配布ページを開く")))
        form.present()
        task(self.app, form, tr("GitHub で更新を確認中…"), lambda _: updates.latest(), ready)

    def uninstall(self):
        def remove():
            if self.app.jobs.list(active=True):
                raise Problem(tr("先に WinHarbor から起動したアプリを閉じてください。"))
            self.app.window.set_sensitive(False)

            def failed(exc):
                self.app.window.set_sensitive(True)
                alert(self.app.window, tr("アンインストールできませんでした"), str(exc))

            def done(result):
                if result["error"]:
                    self.app.window.set_sensitive(True)
                    confirmation = alert(self.app.window, tr("アンインストールしました"), result["error"])
                    confirmation.connect("response", lambda *_: self.app.quit())
                else:
                    self.app.quit()

            self.app.background(lambda: desktop.install(remove=True), done, failed=failed)

        if desktop.system_integration(self.store):
            alert(self.app.window, tr("登録を解除しますか？"),
                  tr("このアカウントのメニューとブラウザーの連携を解除します。システム版とアプリのデータは残ります。"),
                  confirm=tr("登録を解除"), action=self.app.guard(remove))
            return
        alert(self.app.window, tr("WinHarbor をアンインストールしますか？"),
              tr("このアカウントから WinHarbor 本体とメニューの登録を削除し、ブラウザーとの連携を解除します。"
              "追加した Windows アプリ、保存したファイル、設定、ログは残ります。"),
              confirm=tr("削除する"), action=self.app.guard(remove))

    def _login_row(self, state):
        if state["enabled"]:
            subtitle = tr("ログイン後は起動中の Windows 版に戻ります")
        elif state["configured"]:
            subtitle = tr("ログイン後に開くアプリが変わりました。設定を確認してください")
        else:
            subtitle = tr("ログイン後に Windows 版に戻るように設定できます")
        change = button(tr("ログイン設定"), self.app.guard(self.claude))
        item = row(tr("Claude のログイン"), subtitle, image="web-browser-symbolic", controls=(change,))
        item.set_subtitle_lines(0)
        return item

    def claude_hint(self, body):
        """Offer the fix next to existing registrations, including already running copies."""
        try:
            state = desktop.claude_links(self.store)
            if state["enabled"]:
                return
            if state["installed"]:
                body.append(listing(self._login_row(state)))
            elif Path(__file__).absolute().parents[1].is_file():
                action = button(tr("追加"), self.app.guard(self.install))
                body.append(listing(row(tr("Claude のログイン"), tr("WinHarbor をメニューに追加すると設定できます"),
                                        controls=(action,))))
        except (Problem, OSError, ValueError) as exc:
            body.append(text(str(exc), "error", selectable=True))

    def _link_row(self, scheme, rule):
        apps = self.store.query("SELECT name FROM apps WHERE id=?", rule["app"])
        title = apps[0]["name"] if apps else tr("登録を解除したアプリ")
        control = button(tr("ログイン設定"), self.app.guard(lambda: self.configure_link(scheme)))
        return row(title, tr("{0}://  ·  起動中だけ連携", scheme), controls=(control,))

    @staticmethod
    def _explanation(scheme):
        return (tr("Windows 版の起動中だけ、ログイン用リンク（{0}://）を Windows 版で開きます。ブラウザーに保存されたアプリの選択も一時的に切り替えます。通常のリンクはこれまでどおり開きます。Windows 版を終了すると設定が元に戻ります。", scheme))

    def before_launch(self, form, app, launch):
        """Keep unrelated launches click-free. Ask once for an app-specific handoff."""
        def offer(schemes):
            if not schemes:
                launch()
                return
            if form.submit_button:
                form.header.remove(form.submit_button)
            self.app.clear(form.content_box)
            form.set_default_size(510, 405)
            form.append(text(tr("ログイン後に {0} に戻りますか？", app["name"]), "title-3"))
            selector, selected = choice(tr("リンクの種類"), {key: key + "://" for key in schemes})
            if len(schemes) > 1:
                form.append(listing(selector))
            detail = text(self._explanation(selected()))
            selector.connect("notify::selected", lambda *_: detail.set_label(self._explanation(selected())))

            def skip():
                browser.decline(self.store, app)
                launch()

            def accept():
                scheme = selected()
                task(self.app, form, tr("アプリを確認中…"), lambda _: browser.allow(self.store, app, scheme),
                     lambda _: launch())

            form.append(detail, text(tr("後からアプリ設定で変更できます。"), "dim-label"),
                        button(tr("連携せずに起動"), lambda: form.invoke(skip)))
            form.submit(tr("連携して起動"), accept)

        task(self.app, form, tr("起動の準備中…"), lambda _: browser.suggestions(self.store, app), offer)

    def add_link_options(self, form, app):
        def show(names):
            if not form.get_visible() or not names:
                return
            rows = listing()
            for scheme in names:
                settings = button(tr("ログイン設定"), lambda key=scheme: form.invoke(
                    lambda: self.configure_link(key, app, form)))
                rows.append(row(tr("ブラウザーから戻る"), scheme + "://", controls=(settings,)))
            form.append(rows)
        self.app.background(lambda: browser.candidates(self.store, app), show,
                            failed=lambda exc: form.failure(exc) if form.get_visible() else None)

    def claude(self, parent=None, app=None):
        self.configure_link("claude", app, parent)

    def configure_link(self, scheme, app=None, parent=None):
        state = desktop.link_state(self.store, scheme)
        if not state["installed"]:
            if not Path(__file__).absolute().parents[1].is_file():
                raise Problem(tr("ログイン設定にはビルド済みの WinHarbor が必要です。"))
            self.install(parent=parent, after=lambda: self.configure_link(scheme, app, parent))
            return
        title = tr("Claude のログイン") if scheme == "claude" else tr("ブラウザーから戻る")
        form = Form(self.app, parent or self.app.window, title, width=510, height=370)
        enable = not state["configured"]
        if enable:
            if not app and scheme == "claude":
                targets = list(packages.registered_claude(self.store))
                if len(targets) != 1:
                    raise Problem(tr("Windows 版 Claude の「アプリ設定」から「ログイン設定」を開いてください。"))
                app = targets[0]
            form.append(text(tr("ログイン後に {0} に戻る", app["name"]), "title-3"),
                        text(self._explanation(scheme)),
                        text(tr("連携はいつでも解除できます。"), "dim-label"))
        else:
            status = text(tr("戻り先を確認中…"), "title-3")
            note = text("", visible=False)
            form.append(status, note,
                        text(self._explanation(scheme) if state["automatic"] else
                             tr("現在は WinHarbor が常にリンクを受け取ります。解除してから再設定すると、"
                             "Windows 版の起動中だけ連携できます。")),
                        text(tr("連携後に既定のアプリを変更した場合、解除してもその設定は残ります。"), "dim-label"))

            def checked(message):
                title, _, detail = message.partition("。")
                status.set_label(title)
                note.set_label(detail)
                note.set_visible(bool(detail))
                refresh.set_sensitive(True)

            revision = None

            def check():
                nonlocal revision
                revision = desktop.receipt_revision(self.store)
                refresh.set_sensitive(False)
                status.set_label(tr("戻り先を確認中…"))
                note.set_visible(False)
                self.app.background(lambda: desktop.routing_status(self.store, scheme),
                                    lambda result: checked(result["phase"]), failed=lambda exc: checked(str(exc)))

            def follow_handoff():
                if not form.get_visible():
                    return GLib.SOURCE_REMOVE
                # No xdg-mime or D-Bus polling. Recheck only after a receipt update.
                if refresh.get_sensitive() and revision != desktop.receipt_revision(self.store):
                    check()
                return GLib.SOURCE_CONTINUE

            refresh = button(tr("もう一度確認"), check, "view-refresh-symbolic")
            form.append(refresh)
            check()
            GLib.timeout_add(1100, follow_handoff)

        def done(_):
            self.app.refresh()
            if not enable:
                self.app.dialogs.saved(form, tr("ブラウザーとの連携を解除しました"))
                return
            self.app.clear(form.content_box)
            form.submit_button.set_visible(False)
            form.dismiss.set_label(tr("閉じる"))
            form.append(text(tr("設定しました"), "title-2"),
                        text(tr("Windows 版でログインを始め、完了するまでアプリを開いたままにしてください。"
                             "ブラウザーに確認画面が出たら、WinHarbor で開くことを許可してください。")))

        def update(_):
            if enable:
                browser.allow(self.store, app, scheme)
            elif scheme == "claude":
                desktop.set_claude_links(self.store, False)
            else:
                desktop.save_rule(self.store, scheme, None)

        form.submit(tr("設定する") if enable else tr("解除する"),
                    lambda: task(self.app, form, tr("設定を更新中…"), update, done))
        form.present()
