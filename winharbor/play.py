"""One library for Windows game files, installed games and saved store links."""

import os
from pathlib import Path

from . import components, diagnostics, game_scan, games, graphics, steam_runtime
from .common import search_key
from .i18n import tr
from .widgets import (
    Gtk,
    alert,
    box,
    button,
    choice,
    choose_file,
    entry,
    file_entry,
    listing,
    row,
    text,
    toggle,
)
from .workspace import amount, available, task
from .xbox import Xbox


class GameLibrary:
    def __init__(self, app):
        self.app = app
        self.store = app.store
        self.search = None
        self.catalog = None
        self.revision = 0
        self.pending = False

    def launch(self, platform, target=None, client=None):
        if self.pending:
            return
        self.pending = True

        def request():
            if platform == "steam" and not games.steam_clients(self.store):
                if not available("steam"):
                    raise steam_runtime.NeedsFlatpak(tr("この PC では別の方法で Steam をインストールしてください。"))
                steam_runtime.require_namespaces()
                return None
            return games.launch(self.store, platform, target, client=client)

        def done(result):
            self.pending = False
            if result is None:
                self.app.workspace.component("steam", after=lambda: self.launch("steam", target))
            else:
                self.app.notify(result["phase"])

        def failed(exc):
            self.pending = False
            if isinstance(exc, steam_runtime.NeedsFlatpak):
                self._offer_flatpak(target)
                return
            from .widgets import error
            error(self.app.get_active_window(), exc)
        self.app.background(request, done, failed=failed)

    def _offer_flatpak(self, target):
        form = self.app.dialogs.form(tr("Steam を準備"), height=390)
        form.append(text(tr("Linux 版 Steam をインストール"), "title-3"),
                    text(tr("この PC では WinHarbor 付属のツールで Steam を起動できません。")))
        if os.access(steam_runtime.FLATPAK, os.X_OK):
            form.append(text(tr("Flatpak 版の Steam と必要なソフトをこのアカウントだけに追加します。"
                             "数 GB の空き容量が必要です。初回はログインやゲームの再ダウンロードが必要な場合があります。")),
                        text(tr("ゲームの保存場所は変わりません。配布元の Flathub が未登録なら追加します。"
                             "Steam は起動時の更新や不具合の報告のために通信することがあります。"), "dim-label"))

            def installed(_):
                self.app.refresh()
                self.launch("steam", target, "flatpak")
                form.close()

            def prepare():
                task(self.app, form, tr("Steam を準備中…"),
                     lambda progress: steam_runtime.install(self.store, progress), installed)
            form.submit(tr("追加して開く"), prepare)
        else:
            form.append(text(tr("Linux 版 Steam をインストールしてから、もう一度お試しください。")))
            form.submit(tr("配布ページを開く"), lambda: games.site("steam"))
        form.present()

    def page(self):
        if not self.search or self.search.get_parent() != self.app.body:
            self.app.clear(self.app.body)
            previous = self.search.get_text() if self.search else ""
            self.catalog = None
            self.header = box(gap=10)
            self.search = Gtk.SearchEntry(placeholder_text=tr("ゲームを検索"), visible=False)
            self.search.set_text(previous)
            self.search.connect("search-changed", self._display)
            self.results = box(gap=10)
            self.results.append(text(tr("ゲームを確認中…"), "dim-label"))
            for child in (self.header, self.search, self.results):
                self.app.body.append(child)
        self.launchers()
        self.revision += 1
        revision = self.revision

        def loaded(result):
            if revision != self.revision or not self.results.get_parent():
                return
            self.catalog = result
            self.active = self.app.running_apps() if result["local"] else {}
            self.failures = self.app.jobs.recent_failures() if result["local"] else {}
            self._display(self.search)

        self.app.background(lambda: games.library(self.store, full_apps=True), loaded)

    def resize(self):
        # Reuse the current results and the search entry, including any IME composition.
        self.launchers()
        self._display(self.search)

    def _action(self, title, symbol, callback):
        compact = self.app.split.get_collapsed()
        return button(title, self.app.guard(callback), symbol if compact else None, compact=compact)

    def launchers(self):
        self.app.clear(self.header)
        clients = games.steam_clients(self.store)
        ready = components.installed(self.store, "directx")
        steam = button(tr("開く") if clients else tr("準備"), self.app.guard(lambda: self.launch("steam")))
        xbox = button(tr("開く"), self.app.guard(lambda: self.app.workspace.machine(xbox=Xbox())))
        compact = self.app.split.get_collapsed()
        directx = self._action(tr("ファイルを選択"), "media-playback-start-symbolic", self.pick_game)
        folders = button(tr("フォルダーから探す"), self.app.guard(self.find_folder), "folder-open-symbolic", compact=compact)
        find = self._action(tr("PC 版を探す"), "edit-find-symbolic", self.find_local)
        steam_info = (tr("Linux 版 Steam を開きます。対応する Windows ゲームは Proton で遊べます。")
                      if clients else tr("この PC で使える Linux 版 Steam を確認します。"))
        if next(iter(clients), None) == "flatpak":
            steam_info = tr("Flatpak 版 Steam を開きます。対応する Windows ゲームは Proton で遊べます。")
        if games.steam_first_run(clients):
            steam_info = games.STEAM_FIRST_RUN
        dx_info = (tr("ゲーム用 DirectX は準備済みです。ゲームのファイルを選んでください。") if ready else
                   tr("初回にゲーム用 DirectX（{0}）をダウンロードできます。", amount('directx')))
        launchers = listing(
            row(tr("Windows のゲーム"), dx_info, image=None if compact else "video-display-symbolic",
                controls=(directx, folders)),
            row("Steam", steam_info, image=None if compact else "applications-games-symbolic", controls=(steam,)),
            row(tr("Xbox PC アプリ"), tr("起動には Windows が必要です。「PC 版を探す」でほかのストア版を確認できます。"),
                image=None if compact else "input-gaming-symbolic", controls=(find, xbox)))
        if compact:
            for item in launchers:
                item.set_subtitle_lines(5)
        self.header.append(launchers)
        self.header.append(text(tr("互換性の設定は Steam でゲームを右クリックし、「プロパティ」から変更できます。"), "dim-label", "caption"))

    def _display(self, search):
        if search is not self.search or self.catalog is None or not self.results.get_parent():
            return
        result = self.catalog
        local = result["local"]
        groups = ((tr("登録したゲーム"), result["saved"]), (tr("Steam にインストール済み"), result["installed"]),
                  (tr("Heroic にインストール済み"), result["heroic"]), (tr("Windows のゲーム"), local))
        body = self.results
        self.app.clear(body)
        for detail in result["errors"]:
            body.append(text(detail, "warning", selectable=True))
        search.set_visible(any(items for _, items in groups))
        if not search.get_visible():
            body.append(text(tr("ライブラリ"), "heading"))
            body.append(text(tr("Steam や Heroic でインストールしたゲームがここに表示されます。"
                             "PC にあるゲームは「ファイルを選択」から開けます。"), "dim-label"))
            return

        query = search_key(search.get_text())
        found = False
        for heading, items in groups:
            matches = [item for item in items if query in search_key(item["name"])]
            if not matches:
                continue
            found = True
            body.append(text(heading, "heading"))
            view = listing()
            for item in matches[:150]:
                if "platform" in item:
                    view.append(self._entry(item))
                else:
                    view.append(self.app.app_row(item, self.active, self.failures))
            body.append(view)
            if len(matches) > 150:
                body.append(text(tr("{0} 件のうち 150 件を表示しています。検索で絞り込めます。", len(matches)), "dim-label"))
        if not found:
            body.append(text(tr("ゲームが見つかりません。別の名前で検索してください。"), "dim-label"))

    def _entry(self, item):
        if item["platform"] == "heroic":
            start = button(tr("起動"), self.app.guard(lambda: self.launch("heroic", item["target"])))
            return row(item["name"], f'Heroic  ·  {item["store"]}', controls=(start,))
        steam = item["platform"] == "steam"
        product = None if steam else Xbox.from_saved(item["target"])
        if product:
            title = tr("Windows のスタートメニュー") if product.title else "Microsoft Store  ·  " + product.product
            run = self._action(tr("Windows で開く"), "media-playback-start-symbolic",
                               lambda: self.app.workspace.machine(xbox=product))
        else:
            title = f"Steam  ·  {item['target']}" if steam else "Xbox Cloud Gaming"
            action = (tr("起動") if item.get("path") else tr("Steam で開く")) if steam else tr("ブラウザーで開く")
            symbol = "media-playback-start-symbolic" if steam else "web-browser-symbolic"
            run = self._action(action, symbol,
                               lambda: self.launch(item["platform"], item["target"], item.get("client")))
        actions = [run]
        if product:
            actions.insert(0, self._action(tr("PC 版を探す"), "edit-find-symbolic", lambda: self.find_local(item["name"])))
        if len(item["id"]) == 32:
            def remove():
                games.forget(self.store, item["id"])
                self.app.refresh()
            actions.append(button(tr("登録を解除"), lambda: alert(
                self.app.window, tr("「{0}」を一覧から外しますか？", item['name']),
                tr("ゲーム本体やセーブデータは残ります。"), confirm=tr("登録解除"), action=self.app.guard(remove)),
                "list-remove-symbolic", compact=True))
        return row(item["name"], title, controls=actions)

    def pick_game(self):
        choose_file(self.app.window, lambda filename: self.app.dialogs.open_path(filename, game=True), archives=True)

    def store_game(self, info):
        form = self.app.dialogs.form(tr("ゲームを開く"), width=520, height=345)
        title = diagnostics.xbox_game_folder(info.path)

        def search():
            form.close()
            self.find_local(title)

        def original():
            self.app.dialogs.open_file(info)
            form.close()

        form.append(text(title or Path(info.path).name, "title-3"),
                    text(tr("Xbox 用のゲームフォルダーまたは起動ツールを選びました。"
                         "Gaming Services や Game Pass の認証が必要なゲームは、Linux だけでは起動できません。")),
                    text(tr("WinHarbor、Steam、Heroic で同じタイトルを探せます。")),
                    button(tr("選択した EXE を Wine で試す"), lambda: form.invoke(original)))
        form.submit(tr("PC 版を探す"), search)
        form.present()

    def find_local(self, name=""):
        """Search owned copies explicitly. A title match never implies a license."""
        form = self.app.dialogs.form(tr("この PC のゲームを探す"), width=590, height=520)
        search = Gtk.SearchEntry(placeholder_text=tr("インストール済みのゲームを検索"))
        search.set_text(name)
        results = box()
        form.append(text(tr("WinHarbor、Steam、Heroic にあるゲームを探します。"
                         "別のストアで遊ぶには、そのストアでの利用権が必要です。")),
                    search, results, button(tr("フォルダーから探す"), lambda: form.invoke(browse),
                                            "folder-open-symbolic"),
                    text(tr("Xbox PC アプリや Game Pass の認証を使うゲームは Windows で開いてください。"),
                         "dim-label", "caption"))

        def browse():
            form.close()
            self.find_folder()

        def launch(item):
            if "platform" in item:
                self.launch(item["platform"], item["target"], item["client"])
            else:
                self.app.dialogs.run_app(self.store.get("apps", item["id"]))
            form.close()

        def display(data):
            titles = data["local"] + data["installed"] + data["heroic"]
            titles.extend(item for item in data["saved"] if item.get("path"))
            for warning in data["errors"]:
                form.append(text(warning, "warning", selectable=True))

            def show(*_):
                self.app.clear(results)
                query = search_key(search.get_text())
                matches = [item for item in titles if query in search_key(item["name"])]
                if not matches:
                    hint = (tr("ゲームが見つかりません。別の名前で検索するか、「フォルダーから探す」を選んでください。")
                            if query else tr("ゲームが見つかりません。「フォルダーから探す」で保存先を選んでください。"))
                    results.append(text(hint, "dim-label"))
                    return
                view = listing()
                for item in matches[:80]:
                    source = item.get("store") or ("Steam" if item.get("platform") == "steam" else tr("Windows 版"))
                    run = button(tr("開く"), lambda game=item: form.invoke(lambda: launch(game)))
                    view.append(row(item["name"], source, controls=(run,)))
                results.append(view)
                if len(matches) > 80:
                    results.append(text(tr("先頭の 80 件を表示しています。ゲーム名で絞り込めます。"), "dim-label"))
            search.connect("search-changed", show)
            show()
            search.grab_focus()

        form.present()
        task(self.app, form, tr("ゲームを探しています…"), lambda _: games.library(self.store), display)

    def find_folder(self):
        form = self.app.dialogs.form(tr("ゲームを探す"), width=610, height=535)
        folder = file_entry(form, tr("ゲームのフォルダー"), folder=True)
        results = box()
        form.append(folder, text(tr("フォルダー内のゲームを探します。自動で起動や登録はしません。"),
                                 "dim-label", "caption"), results)
        folder.connect("changed", lambda *_: self.app.clear(results))

        def select(path):
            self.app.dialogs.open_path(path, game=True)
            form.close()

        def display(data):
            self.app.clear(results)
            for note in data["notes"]:
                results.append(text(note, "dim-label", selectable=True))
            if not data["candidates"]:
                results.append(text(tr("ゲーム本体が見つかりません。別のフォルダーを選ぶか、"
                                    "「ゲーム」に戻って「ファイルを選択」を押してください。")))
                return
            view = listing()
            for item in data["candidates"]:
                path = item["path"]
                detail = "  ·  ".join(filter(None, (item["arch"], item["detail"],
                                                    str(Path(path).relative_to(data["folder"])))))
                choose = button(tr("選択"), lambda file=path: form.invoke(lambda: select(file)))
                view.append(row(item["name"], detail, controls=(choose,)))
            results.append(view)

        def scan():
            directory = folder.get_text()
            self.app.clear(results)
            task(self.app, form, tr("ゲームを探しています…"), lambda _: game_scan.scan(directory), display)
        form.submit(tr("検索"), scan)
        form.present()

    def gpu(self):
        form = self.app.dialogs.form(tr("ゲーム用 DirectX の GPU"), height=480, width=540)
        form.append(text(tr("選んだ GPU は、次回から「ゲーム用 DirectX」がオンのアプリに適用されます。"
                         "通常のアプリや Steam、Linux の設定は変わりません。")))
        form.present()

        def show(state):
            devices = state["devices"]
            if state["message"]:
                form.append(text(state["message"], "warning"))
            if not devices and not components.installed(self.store, "vulkan") and available("vulkan"):
                def prepare():
                    self.app.workspace.component("vulkan", after=self.gpu)
                    form.close()
                form.append(button(tr("GPU の確認ツールを準備（{0}）", amount('vulkan')), lambda: form.invoke(prepare)))
            options = {"": tr("自動")}
            if devices:
                view = listing()
                for item in devices:
                    options[item["name"]] = item["name"]
                    view.append(row(item["name"], f'Vulkan {item["version"]}  ·  {item["driver"]}'))
                form.append(view, text(tr("DXVK 3 は Vulkan 1.4 相当の機能を推奨しています。"
                                       "動作は GPU とドライバー、ゲームによって異なります。"), "dim-label", "caption"))
            if not devices and not state["selected"]:
                return
            field, selected = choice(tr("使用する GPU"), options, state["selected"])
            field.set_use_subtitle(True)
            form.append(listing(field))

            def save():
                name = selected()
                task(self.app, form, tr("GPU を確認中…"), lambda _: graphics.gpu(self.store, select=name),
                     lambda _: self.app.dialogs.saved(form, tr("GPU の設定を保存しました")))
            form.submit(tr("保存"), save)
        task(self.app, form, tr("GPU を確認中…"), lambda _: graphics.gpu(self.store), show)

    def open_managed(self, info, *, game, installer, quick=False):
        form = self.app.dialogs.form(tr("ゲームの起動方法"), height=385)
        form.present()

        def direct():
            self.app.dialogs.open_file(info, game=game, installer=installer)
            form.close()

        def offer(match):
            if not match:
                if quick:
                    self.app.dialogs.quick_start(info, installer=installer)
                    form.close()
                else:
                    direct()
                return
            steam = match["platform"] == "steam"
            client = "Steam" if steam else "Heroic"
            if quick and steam:
                self.launch("steam", match["target"], match["client"])
                form.close()
                return
            form.append(text(match["name"], "title-2"), text(info.path, "caption", "dim-label", selectable=True),
                        text(tr("このゲームを {0} で開くと、起動設定を引き継げます。", client)),
                        text(f'Steam App ID  {match["target"]}' if steam else match["store"], "dim-label"),
                        button(tr("選択した EXE を Wine で開く"), lambda: form.invoke(direct)))

            def launch():
                self.launch(match["platform"], match["target"], match["client"])
                form.close()
            form.submit(tr("{0} で起動", client), launch)
        task(self.app, form, tr("ゲームを確認中…"), lambda _: games.game_for_file(self.store, info), offer)

    def add(self):
        form = self.app.dialogs.form(tr("ゲームを追加"), height=420)
        name = entry(tr("ゲーム名"))
        url = entry(tr("ゲームの URL または Steam App ID"))
        installed = toggle(tr("仮想 PC にインストール済み"), False, tr("Windows のスタートメニューから開く"))
        help_text = text("", "dim-label")

        def describe(*_):
            local = installed.get_active()
            url.set_visible(not local)
            name.set_title(tr("スタートメニューのゲーム名") if local else tr("ゲーム名"))
            help_text.set_label(
                tr("スタートメニューに表示されるゲーム名を入力してください。Xbox や Microsoft Store から入れた"
                "パッケージ形式のゲームが対象です。") if local else
                tr("Steam、Xbox、Microsoft Store の商品 URL を貼り付けてください。Steam は App ID も使えます。"
                "Xbox Cloud Gaming のリンクはブラウザーで開きます。"))

        installed.connect("notify::active", describe)
        describe()
        form.append(listing(name, url, installed), help_text)

        def local():
            form.close()
            self.pick_game()

        def save():
            target = None if installed.get_active() else url.get_text().strip()
            games.bookmark(self.store, name.get_text(), target, installed=installed.get_active())
            self.app.dialogs.saved(form, tr("ゲームを登録しました"))
        form.append(button(tr("パソコンにあるゲームを選ぶ"), local, "folder-open-symbolic"))
        form.submit(tr("追加"), save)
        form.present()
