"""One confirmation flow for the file picker, drag and drop and Linux file managers."""

from pathlib import Path

from . import components, desktop, file_support, graphics
from .common import Problem, digest, inspect_file
from .document_view import (
    MenuChoice,
    choose_again,
    pending_label,
    program_heading,
    remember_choice,
)
from .i18n import tr
from .jobs import WARNING
from .widgets import (
    Form,
    box,
    button,
    choice,
    details,
    listing,
    text,
    toggle,
)
from .wine import system_available
from .workspace import amount, available, task, wine_help


def game_switch(store, enabled):
    detail = tr("Wine 11 以上の 64 bit 環境が必要です。")
    if not components.installed(store, "directx"):
        detail += tr("追加で {0} を取得します。", amount('directx'))
    return toggle(tr("ゲーム用 DirectX"), enabled, detail)


def prepare_graphics(app, target, progress):
    """Check the selected runtime before downloading or changing a game registration."""
    if target in ("auto", "separate"):
        with app.store.transaction() as db:
            runtime = app.envs.preferred_runtime(db)
        env = {"runtime": runtime, "arch": "win64"}
    else:
        env = app.store.get("environments", target)
    graphics.check_runtime(env, app.envs.wine(env))
    if not components.installed(app.store, "directx"):
        components.install(app.store, "directx", progress=progress)


class LaunchSettings:
    """Shared by the local executable and portable ZIP confirmation screens."""

    def __init__(self, app, env, *, game, info=None, registered=None):
        self.app = app
        self.info = info
        self.registered = registered
        selector, self.target = self._environment(env, game)
        self.directx = game_switch(app.store, game or bool(registered and registered["game"]))
        self.needs_directx = not components.installed(app.store, "directx")
        self.cached_wine = components.installed(app.store, "wine")
        self.local_wine = components.registered_wine(app.store)
        self.has_wine = self.local_wine or system_available()
        self.wine = self._wine_option(game)
        self.preparation = text("")
        self.downloads = text("", "accent", selectable=True, can_focus=False)
        self.notice = box(self.downloads, self.preparation, text(WARNING, "caption"), gap=6)
        choices = listing(selector)
        if not info or info.kind == "exe" or game:
            choices.append(self.directx)
        if self.wine:
            choices.append(self.wine)
            self.wine.connect("notify::active", self._update_summary)
        selector.connect("notify::selected", self._update_summary)
        self.directx.connect("notify::active", self._toggle_directx)
        self._update_summary()
        self.widget = choices

    def prepare(self, *, run):
        """Capture choices on the UI thread, then fetch components on the worker."""
        app, target = self.app, self.target()
        game, wine = self.directx.get_active(), self.needs_wine()
        if (run and target in ("auto", "separate") and not wine
                and not components.registered_wine(app.store) and not system_available()):
            raise Problem(self._wine_help())

        def install(progress):
            if game:
                components.check_platform("directx")
            if wine:
                components.install(app.store, "wine", progress=progress, require_existing=self.cached_wine)
            if game:
                prepare_graphics(app, target, progress)

        return target, game, install if game or wine else None

    def _environment(self, env, game):
        default = self.app.envs.defaults()
        current = env["id"] if env else default["mode"]
        path = Path(self.info.path) if self.info else None
        managed = path and path.is_relative_to(self.app.store.paths.prefixes)
        # An existing registration, C: drive or opted-in software directory
        # takes priority over the suggestion to give a new game a newer Wine.
        if (game and not self.registered and not managed and env and env["version"]
                and current == default.get("id") and not graphics.supports_directx(env["arch"], env["version"])
                and available("wine")):
            shared = path and any(a["folder"] and path.is_relative_to(a["folder"]) for a in self.app.apps.list())
            if not shared:
                current = "separate"
        options = {"auto": tr("Windows（初回に自動作成）")} if default["mode"] == "auto" else {}
        for item in self.app.envs.list():
            suffix = tr(" ・ 標準") if item["id"] == default.get("id") else ""
            options[item["id"]] = item["name"] + suffix
        options["separate"] = tr("専用の環境を新しく作成")
        selector, selected = choice(tr("実行環境"), options, current)
        selector.set_sensitive(not self.registered and not managed)
        return selector, selected

    def _wine_option(self, game):
        if self.local_wine or not available("wine"):
            return None
        detail = (tr("保存済みの Wine 11 をそのまま使います。") if self.cached_wine else
                  tr("{0} から {1} を取得し、今後作る環境で使用します。", components.wine_provider(), amount('wine')))
        return toggle(tr("新しい環境で Wine 11 を使用"), game or not self.has_wine, detail)

    def _toggle_directx(self, *_):
        if self.wine and self.directx.get_active():
            self.wine.set_active(True)
        self._update_summary()

    def needs_wine(self):
        return bool(self.wine and self.target() in ("auto", "separate") and self.wine.get_active())

    def _wine_help(self):
        if self.wine:
            return tr("起動には Wine が必要です。「詳細設定」で Wine 11 の使用をオンにしてください。")
        return wine_help()

    def _update_summary(self, *_):
        target = self.target()
        message = {
            "auto": tr("初回の準備には数分かかることがあります。"),
            "separate": tr("ほかのアプリの設定を変えず、このアプリ専用の環境を作ります。"),
        }.get(target, "")
        creating_environment = target in ("auto", "separate")
        if self.wine:
            self.wine.set_visible(creating_environment)
        if creating_environment and not self.has_wine and not self.needs_wine():
            message = self._wine_help()
            self.preparation.add_css_class("warning")
        else:
            self.preparation.remove_css_class("warning")
        self.preparation.set_label(message)
        self.preparation.set_visible(bool(message))
        parts = []
        if self.needs_wine() and not self.cached_wine:
            parts.append(tr("{0} の Wine 11（{1}）", components.wine_provider(), amount('wine')))
        if self.needs_directx and self.directx.get_active():
            parts.append(tr("ゲーム用 DirectX（{0}）", amount('directx')))
        notice = tr("{0}をダウンロードします。", tr("と").join(parts)) if parts else ""
        if self.needs_wine() and self.cached_wine:
            notice += (" " if notice else "") + tr("保存済みの Wine 11 を使います。")
        self.downloads.set_label(notice)
        self.downloads.set_visible(bool(notice))


class FilePrompt(Form):
    def __init__(self, app, info, *, game, installer, changed=False, pending=None):
        env, registered = app.apps.suggest(info)
        if registered and pending and not installer:
            raise Problem(tr("アプリの登録が変わりました。もう一度選んでください。"))
        offer_menu = not registered and not installer and desktop.installed(app.store)
        group = pending.groups if pending else file_support.recommendation(info.path, app.type_hints)
        manual = bool(pending and pending.precise)
        height = 335 if installer else 410 + (75 if offer_menu else 0) + (80 if group and offer_menu else 0)
        if pending:
            height += 95
        super().__init__(app, app.window, tr("Windows アプリを開く"), height=height)
        self.app = app
        self.info = info
        self.registered = registered
        self.installer = installer
        self.pending = pending

        self.append(program_heading(app, Path(info.path).name, info.path))
        if changed:
            self.append(text(tr("ファイルの内容が変わりました。開く前に配布元を確認してください。"), "warning"))
        if pending:
            self.append(pending_label(pending, installer=installer))
        elif installer:
            target = tr("ゲーム") if game else tr("アプリ")
            self.append(text(tr("インストール後に{0}本体を選んで一覧に追加できます。", target)))
        elif not registered:
            self.append(text(tr("次回も使うので、このファイルは元の場所に残してください。")))

        self.options = LaunchSettings(app, env, game=game, info=info, registered=registered)
        self.append(self.options.notice)
        self.menu = MenuChoice(group, precise=manual) if offer_menu else None
        self.trust = (remember_choice() if manual and not installer else
                      toggle(tr("次回からこのファイルの確認を省略"), False, tr("ファイルの内容が変わると再確認します。")))
        if self.menu and manual:
            self.append(self.menu.widget)
        if not installer:
            self.append(listing(self.trust))
        if self.menu and not manual:
            self.append(self.menu.widget)
        more = [self.options.widget, text(info.detail, "dim-label", "caption")]
        if installer:
            # A one-off setup rarely needs permission to run again without confirmation.
            self.trust.set_subtitle(tr("このインストーラーの内容が変わると、もう一度確認します。"))
            more.append(listing(self.trust))
        if registered:
            more.append(text(tr("登録済み  ·  {0}", registered['name']), "dim-label"))
        elif app.window and not (game and info.kind == "msi"):
            add = button(tr("登録のみ"), lambda: self.invoke(lambda: self._confirm(run=False)))
            more.append(add)
        more.append(app.installers.pc_button(self, info.path))
        self.append(details(*more))
        if manual:
            self.append(choose_again(app, self, pending))
        title = tr("インストール") if installer else tr("追加して開く") if pending else tr("起動")
        self.submit(title, lambda: self._confirm(run=True))
        if manual and not installer:
            self.submit_button.set_label(tr("開く"))
            if self.menu:
                self.menu.files.connect("notify::active", self._registration_label)

    def _registration_label(self, control, _):
        self.submit_button.set_label(tr("追加して開く") if control.get_active() else tr("開く"))

    def _confirm(self, *, run):
        # Snapshot all widget values before moving work off the GTK thread.
        target, game, install = self.options.prepare(run=run)
        remember = self.trust.get_active()
        menu, file_types = self.menu.values() if self.menu else (False, None)
        app, info = self.app, self.info

        def prepare(progress):
            # Avoid a component download or a large hash for a stale selection.
            self._check_files(run)
            if install:
                install(progress)
            return digest(info) if remember else ""

        def save(fingerprint):
            self._save(target, fingerprint, game=game, run=run, menu=menu, file_types=file_types)

        if remember or install:
            task(app, self, tr("ファイルを確認中…"), prepare, save)
        else:
            save("")

    def _check_files(self, run):
        if self.info != inspect_file(self.info.path):
            raise Problem(tr("ファイルが変更されました。もう一度選択してください。"))
        if self.pending and run:
            self.pending.checked_paths()

    def _save(self, target, fingerprint, *, game, run, menu, file_types):
        self._check_files(run)
        info = self.info
        # msiexec remains a regular installer. Its resulting EXE can be a game.
        directx = game and info.kind == "exe"
        apps = self.app.apps
        if self.registered:
            record = apps.confirm(self.registered, info, game=directx, fingerprint=fingerprint)
        else:
            key = None if target in ("auto", "separate") else target
            record = apps.add(info, key, fresh=target == "separate",
                              trusted=fingerprint, game=directx, menu=menu, file_types=file_types)
        if run:
            self.app.dialogs.launch_record(self, record, info, installer=self.installer, game=game,
                                           desktop=True, pending=self.pending)
        else:
            self.app.dialogs.saved(self, tr("アプリを登録しました"))
