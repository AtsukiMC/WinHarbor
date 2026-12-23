"""Create, repair and open reusable groups of documents from the sidebar."""

from collections import Counter
from pathlib import Path

from . import file_sets
from .common import Problem
from .documents import Selection
from .i18n import tr
from .jobs import launch_failed
from .widgets import (
    GLib,
    alert,
    box,
    button,
    choice,
    choose_file,
    entry,
    error,
    listing,
    placeholder,
    report_errors,
    row,
    text,
)
from .workspace import task


class FileSetView:
    def __init__(self, app, show_activity):
        self.app = app
        self.show_activity = show_activity
        self.opening = set()

    def page(self):
        groups = file_sets.saved_sets(self.app.store)
        if not groups:
            self.app.body.append(placeholder(
                tr("よく使うファイルをまとめて開く"),
                tr("ファイルごとに Windows アプリを選んで保存すると、次からは 1 回のクリックですべて開けます。"),
                "folder-documents-symbolic",
            ))
            return
        for group in groups:
            self.app.body.append(self.card(group))

    def card(self, group):
        title = text(group.name, "title-3", hexpand=True)
        launch = button(tr("まとめて開く"), self.app.guard(lambda: self.open(group)),
                        "document-open-symbolic", style="suggested-action")
        launch.set_sensitive(group.id not in self.opening)
        edit = button(tr("編集"), self.app.guard(lambda: self.edit(group)), "document-edit-symbolic", compact=True)
        delete = button(tr("削除"), self.app.guard(lambda: self.confirm_remove(group)), "user-trash-symbolic", compact=True)
        controls = box(launch, edit, delete, horizontal=True, gap=6)
        heading = box(title, controls, horizontal=not self.app.split.get_collapsed(), gap=8)
        files = listing()
        for item in group.entries:
            file = row(Path(item.path).name, item.app_name)
            file.set_tooltip_text(item.path + "\n" + item.app_path)
            self.app.program_icon(file, item.app_path)
            files.append(file)
        return box(heading, files, gap=10)

    def open(self, group):
        if group.id in self.opening:
            return
        self.opening.add(group.id)
        self.app.refresh()

        def failed(exc):
            self.opening.discard(group.id)
            self.app.refresh()
            error(self.app.window, exc)

        def check_started(pending):
            if not self.app.window.get_visible():
                return GLib.SOURCE_REMOVE
            with report_errors(failed):
                for key in tuple(pending):
                    job = self.app.jobs.get(key)
                    if launch_failed(job) or job["error"]:
                        self.app.notify(tr("「{0}」を起動できませんでした。", job["title"]),
                                        action=tr("ログを表示"), callback=lambda record=job: self.app.dialogs.log(record))
                        return GLib.SOURCE_REMOVE
                    if job["pid"] or job["ended"]:
                        pending.remove(key)
                return bool(pending)
            return GLib.SOURCE_REMOVE

        def started(keys):
            self.opening.discard(group.id)
            self.app.refresh()
            self.app.notify(tr("{0} 件のファイルを開いています", len(keys)),
                            action=tr("実行状況"), callback=self.show_activity)
            GLib.timeout_add_seconds(1, check_started, set(keys))

        self.app.background(lambda: file_sets.open_all(self.app.jobs, group), started, failed=failed)

    def confirm_remove(self, group):
        def remove():
            file_sets.remove(self.app.store, group)
            self.app.refresh()

        alert(self.app.window, tr("「{0}」を削除しますか？", group.name),
              tr("セットだけを削除します。ファイルとアプリは残ります。"),
              confirm=tr("削除"), action=self.app.guard(remove))

    def edit(self, group=None):
        apps = {app["id"]: app for app in self.app.apps.list() if not self.app.is_installer(app)}
        if not apps:
            alert(self.app.window, tr("先にアプリを追加してください"),
                  tr("セットに使う Windows アプリを「アプリ」に追加してください。"),
                  confirm=tr("アプリを追加"), action=self.app.guard(self.app.pick_program), destructive=False)
            return
        form = self.app.dialogs.form(tr("セットを編集") if group else tr("セットを作成"), width=540, height=580)
        name = entry(tr("セット名"), group.name if group else "")
        files = box(gap=10)
        selected = {}
        labels = {None: tr("アプリを選択")}
        counts = Counter(app["name"] for app in apps.values())
        for key, app in apps.items():
            labels[key] = app["name"] if counts[app["name"]] == 1 else f'{app["name"]} · {app["path"]}'

        def add(path, app_id=None):
            def remove():
                files.remove(pair)
                del selected[path]

            discard = button(tr("セットから外す"), remove, "list-remove-symbolic", compact=True)
            location = row(Path(path).name, str(Path(path).parent))
            location.add_suffix(discard)
            picker, read = choice(tr("開くアプリ"), labels, app_id)
            pair = listing(location, picker)
            files.append(pair)
            selected[path] = read

        def add_files(paths):
            request = Selection.capture(paths)
            if len(selected) + len(paths) > file_sets.MAX_FILES:
                raise Problem(tr("セットには 1～{0} 件のファイルを追加してください。", file_sets.MAX_FILES))
            local = request.checked_paths()
            if len(set(local)) != len(local) or any(path in selected for path in local):
                raise Problem(tr("同じファイルが複数あります。1 件だけ残してください。"))
            for path in local:
                add(path)

        def pick():
            choose_file(form, add_files, programs=False, multiple=True, title=tr("ファイルを追加"))

        def save():
            title = name.get_text()
            pairs = []
            for path, read in selected.items():
                app = apps.get(read())
                if not app:
                    raise Problem(tr("「{0}」を開くアプリを選んでください。", Path(path).name))
                pairs.append((path, app))
            task(self.app, form, tr("アプリを確認中…"),
                 lambda _: file_sets.save(self.app.jobs, title, pairs, group),
                 lambda _: self.app.dialogs.saved(form, tr("セットを保存しました")))

        if group:
            for item in group.entries:
                app = apps.get(item.app_id)
                add(item.path, item.app_id if app and app["path"] == item.app_path else None)
        form.append(listing(name), text(tr("ファイルごとに開くアプリを選びます。既定のアプリは変わりません。")),
                    files, button(tr("ファイルを追加"), pick, "list-add-symbolic"))
        form.submit(tr("保存"), save)
        form.present()
        name.grab_focus()
