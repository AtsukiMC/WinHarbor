"""Inspect and install dependencies in one Windows environment."""

from . import components, redistributables, wine_mono
from .common import Problem, inspect_file
from .i18n import tr
from .inventory import inventory
from .jobs import PHASES, WARNING
from .widgets import Form, button, choice, choose_file, entry, listing, row, text
from .workspace import amount, task


class DependencyView:
    """Keep the selected environment across the inventory and all installer dialogs."""

    def __init__(self, dialogs, env):
        self.dialogs = dialogs
        self.app = dialogs.app
        self.store = self.app.store
        self.jobs = self.app.jobs
        self.env = env

    def show(self):
        form = self.dialogs.form(tr("依存ソフトと導入履歴"), width=620, height=570)
        form.append(text(self.env["name"], "title-3"),
                    text(tr("アプリに必要なランタイムを同じ環境にインストールします。"
                         "変更の反映にはアプリの再起動が必要な場合があります。")))

        def choose_installer():
            choose_file(form, lambda path: self._local(form, inspect_file(path)))

        form.append(
            button(tr("Visual C++・.NET を取得"), lambda: form.invoke(lambda: self._microsoft(form)),
                   "folder-download-symbolic"),
            button(tr("Wine Mono を追加"), lambda: form.invoke(lambda: self.mono(form)),
                   "folder-download-symbolic"),
            button(tr("インストーラーを選択"), choose_installer, "folder-open-symbolic"),
        )
        form.busy(tr("登録情報を確認中…"))

        def display(result):
            form.busy("")
            form.append(text(tr("Windows に登録された製品"), "heading"))
            products = result["registered"]
            if products:
                registered = listing()
                for product in products:
                    details = (product.get("DisplayVersion"), product.get("Publisher"))
                    registered.append(row(product["DisplayName"], "  ".join(filter(None, details))))
                form.append(registered)
            else:
                form.append(text(tr("製品の登録はありません。"), "dim-label"))
            form.append(text(tr("インストーラーの実行履歴"), "heading"))
            if result["history"]:
                view = listing()
                for job in result["history"]:
                    control = button(tr("ログ"), lambda j=job: self.dialogs.log(j, parent=form))
                    view.append(row(job["title"], PHASES[job["phase"]], controls=(control,)))
                form.append(view)
            else:
                form.append(text(tr("まだ実行していません。"), "dim-label"))

        form.present()
        self.app.background(lambda: inventory(self.store, self.env), display, failed=form.failure)

    def mono(self, previous, *, keep_previous=False):
        """Keep the launch error visible underneath when offering Mono as a recovery step."""
        parent = previous if keep_previous else self.app.window
        form = Form(self.app, parent, tr("Wine Mono を追加"), width=510, height=390)
        form.append(text(self.env["name"], "title-3"),
                    text(tr(".NET Framework 用アプリの一部を動かせます。新しい .NET や Xbox アプリには使えません。")),
                    text(tr("この環境のアプリをすべて閉じてください。ほかの環境には追加しません。")))

        def ready(item):
            form.append(text(tr("WineHQ から {0}（{1:.1f} MB）を取得し、ファイルを検証してインストールします。",
                                item.title, item.source.size / 1_000_000)),
                        text(item.source.url, "caption", "dim-label", selectable=True))

            def begin():
                task(self.app, form, tr("取得中…"),
                     lambda progress: wine_mono.prepare(self.store, self.env, item, progress=progress),
                     lambda info: self._install_mono(form, item, info))

            form.submit(tr("追加"), begin)

        form.present()
        if not keep_previous:
            previous.close()
        task(self.app, form, tr("対応バージョンを確認中…"), lambda _: wine_mono.select(self.store, self.env), ready)

    def _install_mono(self, form, item, info):
        key = wine_mono.start(self.jobs, self.env, item, info)
        form.dismiss.set_label(tr("閉じる"))

        def wait(progress):
            result = self.jobs.wait(key, mode="session", timeout=300,
                                    progress=lambda row: progress(PHASES[row["phase"]]))
            if result["phase"] != "done":
                raise Problem(result["error"] or tr("導入を中断しました。履歴のログを確認してください。"))

        def finished(_):
            self.app.refresh()
            form.submit_button.set_visible(False)
            form.message.set_label(tr("追加しました。もう一度アプリを開いてください。"))
            form.message.remove_css_class("error")
            form.message.set_visible(True)

        task(self.app, form, tr("インストール中…"), wait, finished)

    def _microsoft(self, previous):
        form = self.dialogs.form(tr("Microsoft の依存ソフト"), height=485, width=545)
        choices = {key: item.title for key, item in redistributables.CATALOG.items()
                   if redistributables.valid_for(item, self.env)}
        field, selected = choice(tr("種類とアーキテクチャ"), choices)
        field.set_use_subtitle(True)
        detail = text("", "dim-label")

        def describe(*_):
            item = redistributables.CATALOG[selected()]
            size = item.source.size / 1_000_000
            note = (tr("新しい .NET Desktop Runtime は旧版や .NET Framework の代わりにはなりません。")
                    if item.product == redistributables.NET_NAME else
                    tr("Visual C++ 2017～2026 の v14 が必要な場合に使います。"))
            detail.set_label(f"{note}\n{item.source.name}  ·  {size:.1f} MB")

        field.connect("notify::selected", describe)
        describe()
        form.append(text(self.env["name"], "title-3"), listing(field), detail,
                    text(tr("アプリのビット数に合わせて選んでください。32 bit は x86、64 bit は x64 です。")))
        if not components.installed(self.store, "signatures"):
            form.append(text(tr("署名検証ツールも取得します（{0}）。", amount('signatures'))))
        form.append(text(tr("Microsoft からファイルと検証用の証明書を取得し、署名と失効情報を確認します。"
                         "インストールは配布元の画面で進めてください。")), text(WARNING, "dim-label", "caption"))

        def begin():
            key = selected()
            task(self.app, form, tr("準備中…"),
                 lambda progress: redistributables.prepare(self.store, self.env, key, progress=progress),
                 lambda info: self.dialogs.watch(form, redistributables.start(self.jobs, self.env, key, info)))

        form.submit(tr("検証して開く"), begin)
        form.present()
        previous.close()

    def _local(self, previous, info):
        self.app.apps.suggest(info, self.env["id"])
        form = self.dialogs.form(tr("依存ソフトを導入"), height=400)
        name = entry(tr("履歴の表示名"), info.title)
        form.append(text(self.env["name"], "title-3"), text(info.path, selectable=True), listing(name), text(WARNING))

        def begin():
            job = self.jobs.submit(self.env, info, dependency=name.get_text())
            self.dialogs.watch(form, job)

        form.submit(tr("導入"), begin)
        form.present()
        previous.close()
