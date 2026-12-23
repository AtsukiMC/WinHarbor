"""The shared Windows workspace and explicit user-level component setup."""

from . import components, desktop, games, pc
from .common import Problem
from .environments import WINDOWS
from .i18n import tr
from .jobs import TOOLS
from .widgets import (
    GLib,
    alert,
    button,
    choice,
    details,
    file_entry,
    listing,
    row,
    text,
    toggle,
)
from .wine import system_available

NOTES = {
    "noto": tr("日本語が「□」と表示されるときに使います。Linux のフォント設定は変更しません。"),
    "fonts": tr("日本語が「□」と表示されるときに、ゴシック体と明朝体を追加します。WinHarbor 内だけで使います。"),
    "wine": tr("{0} が配布する Wine です。64 bit 環境で 32 bit アプリも起動できます。", components.wine_provider()),
    "signatures": tr("MSIX / AppX や依存ソフトの署名と内容を調べます。証明書が失効していないかオンラインで確認します。"),
    "directx": tr("DirectX 8～12 を Vulkan で描画します。Wine 11 以上と Vulkan 対応の GPU が必要です。"),
    "ucrt": tr("DaVinci Resolve の動画再生に必要なファイルです。"),
    "vulkan": tr("Ubuntu 公式の vulkaninfo を使います。GPU のドライバーや OS の設定は変更しません。"),
    "steam": tr("Valve 公式の Linux 版ランチャーです。") + games.STEAM_FIRST_RUN,
    "tpm": tr("仮想 PC で Windows 11 を使うときに必要です。パソコン本体の TPM は変更しません。"),
}
TOOL_ICONS = {
    "desktop": "video-display-symbolic", "files": "folder-open-symbolic",
    "notepad": "text-x-generic-symbolic", "tasks": "view-list-symbolic",
    "controllers": "input-gaming-symbolic",
    "control": "preferences-system-symbolic", "uninstall": "edit-delete-symbolic",
}


def amount(key):
    return f"{components.CATALOG[key].size / 1_000_000:.1f} MB"


def available(key):
    try:
        components.check_platform(key)
        return True
    except (OSError, Problem):
        return False


def wine_help():
    reason = ""
    try:
        components.check_platform("wine")
    except Problem as exc:
        reason = str(exc)
    except OSError:
        reason = tr("OS の情報を確認できません。")
    return (reason or tr("このパソコンでは自動で準備できません。")) + tr("Wine と wineserver を手動で導入する方法もあります。")


def task(app, form, message, compute, done):
    """Complete atomic work even if the dialog closes. Never launch afterward in that case."""
    form.busy(message)
    last = None

    def progress(value):
        nonlocal last
        if value != last:
            last = value
            GLib.idle_add(update, value)

    def update(value):
        if form.get_visible():
            form.busy(value)
        return GLib.SOURCE_REMOVE

    def failed(exc):
        if form.get_visible():
            form.failure(exc)
        else:
            app.notify(str(exc))
        app.refresh()

    def complete(result):
        if form.get_visible():
            form.busy("")
            form.invoke(lambda: done(result))
        else:
            app.refresh()

    app.background(lambda: compute(progress), complete, failed=failed)


class Workspace:
    def __init__(self, app):
        self.app = app
        self.store = app.store
        self.envs = app.envs
        self.dialogs = app.dialogs

    def summary(self):
        default = self.envs.defaults()
        name = default["name"]
        if default["mode"] == "shared":
            version = default["version"].partition(" | ")[0]
            subtitle = tr("{0} 互換  ·  32 / 64 bit", WINDOWS[default['windows']])
            if version:
                subtitle += f"  ·  Wine {version}"
            if default["phase"] == "ready":
                primary = button(tr("ツール"), self.app.guard(lambda: self.tools(default)))
            else:
                primary = button(tr("準備"), self.app.guard(self.prepare))
        elif default["mode"] == "separate":
            subtitle = tr("新しいアプリごとに専用の環境を作ります")
            primary = button(tr("変更"), self.app.guard(self.select))
            return listing(row(name, subtitle, image="drive-harddisk-symbolic", controls=(primary,)))
        else:
            name = tr("Windows 環境を準備")
            subtitle = tr("アプリやゲームで使う共通の C ドライブを作成します")
            primary = button(tr("準備"), self.app.guard(self.prepare))
        options = button(tr("標準環境を変更"), self.app.guard(self.select), "preferences-system-symbolic", compact=True)
        return listing(row(name, subtitle, image="video-display-symbolic", size=28, controls=(primary, options)))

    def select(self):
        form = self.dialogs.form(tr("標準の実行環境"), height=330)
        default = self.envs.defaults()
        options = {e["id"]: e["name"] for e in self.envs.list() if e["arch"] == "win64"}
        options.update(auto=tr("次回、新しい Windows 環境を作成"), separate=tr("アプリごとに分ける"))
        field, selected = choice(tr("新しいアプリで使う環境"), options, default.get("id", default["mode"]))
        form.append(listing(field), text(tr("登録済みのアプリや専用フォルダーの設定は変わりません。"
                                         "標準にできるのは 64 bit の環境だけです。"), "dim-label"))

        def save():
            value = selected()
            self.envs.set_default(value if value not in ("auto", "separate") else None, separate=value == "separate")
            self.dialogs.saved(form, tr("標準環境の設定を保存しました"))
            self.app.refresh_wine()
        form.submit(tr("保存"), save)
        form.present()

    def prepare(self):
        default = self.envs.defaults()
        if default["mode"] == "separate":
            self.select()
            return
        form = self.dialogs.form(tr("Windows 環境の準備"), height=535, width=545)
        form.append(text(tr("共通の C ドライブを作成"), "title-2"),
                    text(tr("アプリと更新ツールが同じ C ドライブと設定を使います。"
                         "Windows 本体や Windows のライセンスは不要です。")))
        controls = listing()
        options = {}
        if default["mode"] == "auto":
            runtimes = self.dialogs.runtime_options()
            recommended = components.registered_wine(self.store)
            cached = components.installed(self.store, "wine")
            if not recommended and available("wine"):
                recommended = "install"
                note = tr("再登録") if cached else amount("wine")
                runtimes = {"install": f"Wine 11.0（{components.wine_provider()}、{note}）", **runtimes}
            elif not recommended and not system_available():
                form.append(text(wine_help(), "warning"))
            field, rt = choice(tr("Windows 11 互換"), runtimes, recommended)
            field.set_use_subtitle(True)
            controls.append(field)
        else:
            rt = lambda: default["runtime"]
            controls.append(row(default["name"], tr("保存済みの設定を使います")))
        for key, title, detail in (
            ("signatures", tr("署名付きの MSIX を開く"), tr("証明書が失効していないかオンラインで確認します。")),
            ("directx", tr("ゲーム用 DirectX を追加"), tr("Wine 11 以上と Vulkan 対応 GPU が必要です。")),
        ):
            if not components.installed(self.store, key) and available(key):
                options[key] = toggle(f"{title}（{amount(key)}）", key == "signatures", detail)
                controls.append(options[key])
        form.append(controls, text(tr("ダウンロードしたファイルを SHA-256 で確認し、"
                                   "このアカウントに保存します。初回は数分かかることがあります。"), "dim-label"))

        def prepare():
            runtime = rt()
            if default["mode"] == "auto" and runtime == "system" and not system_available():
                if available("wine"):
                    raise Problem(tr("Wine が見つかりません。Wine 11.0 を選択してください。"))
                raise Problem(wine_help())
            extras = [key for key, switch in options.items() if switch.get_active()]

            def work(progress):
                key = runtime
                if runtime == "install":
                    components.install(self.store, "wine", progress=progress, require_existing=cached)
                    key = components.register_wine(self.store)["id"]
                for extra in extras:
                    components.install(self.store, extra, progress=progress)
                env = self.envs.standard(create=True, runtime=key)
                return self.app.jobs.submit(env)

            def started(job):
                self.app.refresh_wine()
                self.dialogs.watch(form, job)
            task(self.app, form, tr("環境を確認中…"), work, started)
        form.submit(tr("準備する"), prepare)
        form.present()

    def tools(self, env):
        form = self.dialogs.form(tr("Windows ツール"), width=510, height=650)
        form.append(text(env["name"], "title-2"), text(tr("この環境のアプリと同じ C ドライブを使います。"), "dim-label"))
        controls = listing()

        def launch(name):
            task(self.app, form, tr("起動の準備中…"), lambda _: self.app.jobs.tool(name, env["id"]),
                 lambda key: self.dialogs.watch(form, key))

        for name in ("desktop", "files", "notepad", "tasks", "controllers", "control", "uninstall"):
            run = button(tr("開く"), lambda n=name: form.invoke(lambda: launch(n)), "go-next-symbolic",
                         compact=True, style="flat")
            controls.append(row(TOOLS[name][0], image=TOOL_ICONS[name], controls=(run,)))

        def show_env():
            self.dialogs.manage(self.store.get("environments", env["id"]))
            form.close()

        def show_dependencies():
            self.dialogs.dependencies(self.store.get("environments", env["id"]))
            form.close()

        form.append(controls, button(tr("依存ソフトと導入履歴"), lambda: form.invoke(show_dependencies)),
                    button(tr("実行環境の管理"), lambda: form.invoke(show_env)))
        form.present()

    def japanese_fonts(self, form, current):
        if current["noto"]:
            return listing(row(tr("日本語フォント"), tr("WinHarbor に Noto CJK を追加済みです。")))
        if current["system_noto"]:
            return listing(row(tr("日本語フォント"), tr("Linux の Noto CJK を利用できます。")))
        if not available("noto"):
            return listing(row(tr("日本語フォント"), tr("文字が「□」と表示される場合は Linux に Noto CJK を追加してください。")))

        def added(_):
            view.remove(offer)
            view.append(row(tr("日本語フォント"), tr("Noto CJK を追加しました。アプリを開き直してください。")))

        def install():
            task(self.app, form, tr("フォントを追加中…"),
                 lambda progress: components.install(self.store, "noto", progress=progress), added)

        def confirm():
            alert(form, tr("日本語フォントを追加しますか？"),
                  tr("Ubuntu の配布元から Noto CJK（{0}）を取得し、WinHarbor 内だけで使います。すでに開いている Windows アプリは開き直してください。", amount('noto')),
                  confirm=tr("追加"), action=install, destructive=False)

        title = tr("日本語が「□」と表示される場合") if current["system_noto"] is False else tr("日本語フォントを確認できません")
        offer = row(title, tr("Noto CJK を追加（{0}）", amount('noto')), controls=(button(tr("追加…"), confirm),))
        view = listing(offer)
        return view

    def display_options(self, env=None):
        from . import fonts
        ready = {item["id"]: item["name"] for item in self.envs.list() if item["phase"] == "ready"}
        if not ready:
            self.prepare()
            return
        key = (env or self.envs.defaults()).get("id")
        if key not in ready:
            key = next(iter(ready))
        form = self.dialogs.form(tr("文字と表示"), height=515, width=525)

        def build(current):
            if len(ready) > 1:
                target, selected = choice(tr("実行環境"), ready, key)

                def switch(*_):
                    form.close()
                    self.app.guard(lambda: self.display_options({"id": selected()}))()

                target.connect("notify::selected", switch)
                form.append(listing(target))
            sizes = {s: f"{s}%" for s in fonts.SCALES}
            sizes.setdefault(current["scale"], tr("{0}%（現在の設定）", current['scale']))
            scale, percent = choice(tr("表示サイズ"), sizes, current["scale"])
            style, render = choice(tr("文字の輪郭"), fonts.RENDERING, current["render"])
            form.append(listing(scale, style), text(
                tr("この環境のアプリをすべて閉じてから変更してください。設定は次回の起動時に反映されます。"
                "独自の方法で文字を表示するアプリでは、見た目が変わらないことがあります。"), "dim-label"))
            if current["missing"]:
                repair = toggle(tr("日本語の代替フォントを設定"), True,
                                tr("未設定の項目だけを補います。表示サイズを戻してもこの設定は残ります。"))
                form.append(listing(repair))
            else:
                repair = None
            form.append(self.japanese_fonts(form, current))

            def save(reset=False):
                values = {"reset": True} if reset else {
                    "render": render(), "scale": percent() if percent() != current["scale"] else None,
                    "repair": bool(repair and repair.get_active())}
                task(self.app, form, tr("表示を変更中…"), lambda _: fonts.change(self.envs, key, **values),
                     lambda _: self.dialogs.saved(form, tr("文字と表示の設定を保存しました。")))

            form.append(button(tr("サイズと輪郭を元に戻す"), lambda: form.invoke(lambda: save(True))))
            form.submit(tr("保存"), save)

        form.present()
        task(self.app, form, tr("表示設定を確認中…"), lambda _: fonts.describe(self.envs, key), build)

    def component(self, key, *, after=None):
        item = components.CATALOG[key]
        form = self.dialogs.form(tr("追加機能の準備"), height=410)
        installed = components.installed(self.store, key)
        message = tr("導入済みのファイルを確認します。") if installed else (
            tr("配布元から {0} を取得し、SHA-256 を照合してユーザー領域に展開します。", amount(key)))
        form.append(text(item.title, "title-2"), text(NOTES[key]), text(message, "dim-label"),
                    text(str(components.directory(self.store, key)), "caption", "dim-label", selectable=True))

        def done(_):
            if self.app.window:
                self.app.refresh_wine()
            self.dialogs.saved(form, tr("{0} を確認しました", item.title))
            if after:
                after()

        def start():
            task(self.app, form, tr("確認中…"), lambda progress: components.install(
                self.store, key, progress=progress, require_existing=installed), done)
        form.submit(tr("確認") if installed else tr("準備する"), start)
        form.present()

    def component_rows(self):
        view = listing()
        for item in components.describe(self.store):
            key = item["id"]
            # The display dialog checks Linux's installed fonts before offering Noto.
            if key == "noto" and not item["installed"]:
                continue
            if key == "steam":
                client = next(iter(games.steam_clients(self.store)), None)
                sources = {"flatpak": tr("Flatpak 版"), "system": tr("システムの Steam"),
                           "winharbor": tr("WinHarbor 版ランチャー"), "snap": tr("Snap 版")}
                detail = sources.get(client, tr("この PC で使える起動方法を確認します"))
                control = button(tr("開く") if client else tr("準備"), self.app.guard(lambda: self.app.library.launch("steam")))
                view.append(row(item["name"], detail, controls=(control,)))
                continue
            if key in ("vulkan", "ucrt", "tpm", "fonts") and not item["installed"] and not available(key):
                continue
            title = tr("確認") if item["installed"] else tr("準備")
            detail = item["phase"] if item["installed"] else tr("未導入  ·  {0}", amount(key))
            if key == "wine" and item["installed"] and not components.registered_wine(self.store):
                title, detail = tr("再登録"), tr("ファイルあり  ·  未登録")
            control = button(title, self.app.guard(lambda k=key: self.component(k)))
            view.append(row(item["name"], detail, controls=(control,)))
        return view

    def pc_row(self):
        control = button(tr("開く"), self.app.guard(self.machine))
        return row(tr("Windows 仮想 PC"), tr("Windows 本体が必要なアプリ向け  ·  ISO とライセンスが必要です"),
                   image="computer-symbolic", controls=(control,))

    def file_manager(self, enabled):
        from .preferences import chooser_switch

        form = self.dialogs.form(tr("ファイルマネージャーとの連携"), height=640, width=510)
        registered = enabled or desktop.chooser_enabled(self.store)
        chooser = chooser_switch(desktop.chooser_enabled(self.store) or not registered)
        programs = toggle(tr("EXE と MSI を WinHarbor で開く"), enabled or not registered,
                          tr("EXE や MSI を右クリックすると、候補に WinHarbor が表示されます。"))
        quick = desktop.quick_open(self.store) if enabled else False
        mode = toggle(tr("選んだらすぐに起動"), quick, tr("オフにすると、開く前にファイルを確認できます。"))
        archives = toggle(tr("ZIP を開く候補にも追加"), desktop.archive_open(self.store),
                          tr("ZIP の中身を確認してからアプリを追加できます。"))
        text_files = toggle(tr("テキストを開く候補にも追加"), desktop.text_open(self.store),
                            tr("テキスト（.txt）や Markdown の候補に「WinHarbor」も表示します。"))
        options = listing(mode, archives, text_files)
        options.set_sensitive(programs.get_active())
        programs.connect("notify::active", lambda *_: options.set_sensitive(programs.get_active()))
        form.append(listing(chooser), listing(programs), options,
                    text(tr("Windows アプリは PC 内のファイルにアクセスできます。信頼できるファイルだけを開いてください。")),
                    text(tr("既定のアプリはファイルのプロパティから設定できます。"
                         "既定のアプリを指定していない場合、候補の追加や削除で開くアプリが変わることがあります。"), "dim-label"))

        def finished(warning):
            self.dialogs.saved(form, tr("ファイルマネージャーの候補を更新しました"))
            if warning:
                alert(self.app.window, tr("候補の更新について"), warning)

        def apply(*, remove=False):
            show = not remove and programs.get_active()
            direct = show and mode.get_active()
            include_zip = show and archives.get_active()
            include_text = show and text_files.get_active()
            include_chooser = not remove and chooser.get_active()
            task(self.app, form, tr("候補を更新中…"),
                 lambda _: desktop.set_advertisement(self.store, show, quick=direct, archives=include_zip,
                                                     text_files=include_text, choose_files=include_chooser), finished)

        if registered:
            form.append(button(tr("候補から外す"), lambda: form.invoke(lambda: apply(remove=True)), style="flat"))
        form.submit(tr("保存") if registered else tr("候補に追加"), apply)
        form.present()

    def machine(self, filename="", *, xbox=None):
        machine = pc.Machine(self.store)
        title = tr("Windows 仮想 PC")
        if xbox:
            title = "Microsoft Store" if xbox.product else tr("Xbox PC アプリ")
            if xbox.title:
                title = tr("Windows で開く")
        form = self.dialogs.form(title, width=555, height=610)
        form.present()

        def show(state):
            if xbox and xbox.title:
                form.append(text(xbox.title, "title-3"),
                            text(tr("仮想 PC の Windows でゲームを開きます。Xbox や Microsoft Store からインストールし、"
                                 "スタートメニューに同じ名前で登録されているゲームが対象です。")))
            elif xbox and xbox.product:
                form.append(text(tr("Windows でゲームを確認"), "title-3"),
                            text(tr("商品 ID  ") + xbox.product, "dim-label", selectable=True),
                            text(tr("選んだ商品のページを Windows の Microsoft Store で開きます。"
                                 "購入やインストールは自動で行いません。")))
            elif xbox:
                form.append(text(tr("仮想 PC の Windows で Xbox を使う"), "title-3"),
                            text(tr("ゲームは Windows にインストールします。Xbox へのサインインや"
                                 "ゲームのダウンロードにはインターネット接続が必要です。")))
            else:
                form.append(text(state["phase"], "title-2"))
            if state["running"]:
                self._pc_running(form, machine, filename, xbox)
            else:
                self._pc_setup(form, state, machine, filename, xbox)
            if machine.logfile.exists():
                form.append(button(tr("仮想 PC のログ"), lambda: form.invoke(lambda: self.pc_log(form, machine))))
            if not xbox:
                form.append(text(state["path"], "caption", "dim-label", selectable=True))

        task(self.app, form, tr("Windows を確認中…"), lambda _: machine.status(), show)

    def _pc_ready(self, form, result):
        if not result["attached"]:
            self.dialogs.saved(form, result["phase"])
            return
        # A file-manager launch may not have a main window to show a toast in.
        self.app.clear(form.content_box)
        form.submit_button.set_visible(False)
        form.dismiss.set_label(tr("閉じる"))
        form.append(text(tr("Windows にディスクを渡しました"), "title-3"),
                    text(result["phase"], selectable=True),
                    text(tr("次のファイルを渡すときは、Windows で「WINHARBOR」を右クリックし、"
                         "「取り出し」を選んでください。"), "dim-label"))

    def _pc_running(self, form, machine, filename, xbox):
        file = file_entry(form, tr("Windows に渡すファイル"), filename, programs=False)
        if not xbox:
            form.append(listing(file))
        form.append(text(xbox.hint if xbox else pc.SETUP_HINT),
                    text(tr("読み取り専用の CD を追加します。Windows 側で開くまで実行されません。"), "dim-label"))

        def send():
            path = None if xbox else file.get_text()
            if not xbox and not path:
                raise Problem(tr("Windows に渡すファイルを選択してください。"))
            task(self.app, form, tr("ディスクを準備中…"),
                 lambda progress: machine.send(path, xbox=xbox, progress=progress),
                 lambda result: self._pc_ready(form, result))

        form.submit(tr("Windows に渡す"), send)
        if xbox or filename:
            return

        def power():
            task(self.app, form, tr("電源操作を送信中…"), lambda _: machine.powerdown(),
                 lambda result: self.dialogs.saved(form, result["phase"]))

        form.append(button(tr("電源ボタンを押す"), lambda: alert(
            form, tr("仮想 PC の電源ボタンを押しますか？"), tr("Windows 側で終了の確認が必要な場合があります。"),
            confirm=tr("電源操作を送信"), action=power)))

    def _pc_setup(self, form, state, machine, filename, xbox):
        first = not state["created"]
        if first:
            form.append(text(tr("最初に Windows 11 をインストールしてください。"
                             "インストール用の ISO ファイルとライセンスが必要です。")))
        form.append(text(pc.LIMITS, "dim-label"))
        missing = list(state["missing"])
        install = "swtpm" in missing and available("tpm")
        if install:
            missing.remove("swtpm")
        if missing:
            form.append(text(tr("不足しているもの  ") + tr("、").join(missing), "warning"))
            return
        if install:
            form.append(text(tr("起動時に Ubuntu 公式の仮想 TPM を取得します（{0}）。", amount("tpm"))))
        iso = file_entry(form, tr("Windows 11 の ISO"), programs=False)
        file = file_entry(form, tr("Windows に渡すファイル（任意）"), filename, programs=False)
        memory, selected = choice(tr("メモリ"), {n: f"{n} GiB" for n in pc.MEMORY}, 8)
        network = toggle(tr("ネットワーク接続を許可"), False, tr("Windows から LAN やインターネットに接続できます。"))
        if first:
            form.append(listing(iso), button(tr("Microsoft の ISO 配布ページ"), lambda: task(
                self.app, form, tr("開いています…"), lambda _: games.site("windows"), lambda _: None)))
        form.append(listing(network) if xbox else listing(file, network))
        if xbox or filename:
            form.append(text(xbox.hint if xbox else pc.SETUP_HINT, "dim-label"))
        hardware = text(tr("QEMU/KVM  ·  4 CPU  ·  最大 128 GiB の可変容量ディスク  ·  TPM 2.0"), "caption", "dim-label")
        form.append(details(listing(memory) if first else listing(memory, iso), hardware, title=tr("起動設定")))

        def start():
            options = {"iso": iso.get_text(), "file": None if xbox else file.get_text(), "xbox": xbox,
                       "memory": selected(), "online": network.get_active()}
            if first and not options["iso"]:
                raise Problem(tr("初回は Windows 11 のインストール ISO を選択してください。"))

            def work(progress):
                if install:
                    components.install(self.store, "tpm", progress=progress)
                return machine.start(**options, progress=progress)

            task(self.app, form, tr("Windows を準備中…"), work, lambda result: self._pc_ready(form, result))
        form.submit(tr("作成して起動") if first else tr("Windows を起動"), start)

    def pc_log(self, parent, machine):
        from .widgets import Form
        form = Form(self.app, parent, tr("仮想 PC の起動ログ"), width=660, height=460)
        form.append(text(machine.log() or tr("ログはまだありません。"), "monospace", selectable=True))
        form.present()
