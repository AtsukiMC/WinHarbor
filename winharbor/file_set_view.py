"""Create, repair and open reusable groups of documents from the sidebar."""

import time
from collections import Counter
from dataclasses import replace
from pathlib import Path

from . import desktop, file_sets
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
        self.retries = {}
        self.attempt = {}

    def by_id(self, key):
        for group in file_sets.saved_sets(self.app.store):
            if group.id == key:
                self.open(group)
                return
        raise Problem(tr("このセットは削除されています。新しいセットを選んでください。"))

    def shortcut(self, group):
        folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP)
        if not folder or not Path(folder).is_dir():
            raise Problem(tr("デスクトップのフォルダーが見つかりません。"))
        try:
            path = desktop.export_set(self.app.store, group, folder)
        except desktop.ShortcutExists as exc:
            if not exc.can_refresh:
                raise

            def refresh():
                updated = desktop.export_set(self.app.store, group, folder, replace=True)
                alert(self.app.window, tr("ショートカットを更新しました"),
                      tr("デスクトップの「{0}」を「{1}」に更新しました。", updated.name, group.name))

            alert(self.app.window, tr("ショートカットを更新しますか？"),
                  tr("既存のショートカット「{0}」(表示名: {1}) を新しい名前「{2}」に更新できます。",
                     exc.path.name, exc.existing_name, group.name),
                  confirm=tr("更新"), destructive=False, action=self.app.guard(refresh))
            return
        alert(self.app.window, tr("ショートカットを作成しました"),
              tr("デスクトップの「{0}」を右クリックし、必要に応じて起動を許可してください。", path.name))

    def _apps(self):
        return {app["id"]: app for app in self.app.apps.list() if not self.app.is_installer(app)}

    def page(self):
        groups = file_sets.saved_sets(self.app.store)
        if not groups:
            self.app.body.append(placeholder(
                tr("よく使うファイルをまとめて開く"),
                tr("ファイルごとに Windows アプリを選んで保存すると、次からは 1 回のクリックですべて開けます。"),
                "folder-documents-symbolic",
            ))
            return
        apps = self._apps()
        for group in groups:
            self.app.body.append(self.card(group, apps))

    def card(self, group, apps):
        title = text(group.name, "title-3", hexpand=True)
        launch = button(tr("まとめて開く"), self.app.guard(lambda: self.open(group)),
                        "document-open-symbolic", style="suggested-action")
        launch.set_sensitive(group.id not in self.opening)
        edit = button(tr("編集"), self.app.guard(lambda: self.edit(group)), "document-edit-symbolic", compact=True)
        delete = button(tr("削除"), self.app.guard(lambda: self.confirm_remove(group)), "user-trash-symbolic", compact=True)
        controls = box(launch, edit, horizontal=True, gap=6)
        if desktop.installed(self.app.store):
            controls.append(button(tr("デスクトップに追加"), self.app.guard(lambda: self.shortcut(group)),
                                   "user-desktop-symbolic", compact=True))
        controls.append(delete)
        heading = box(title, controls, horizontal=not self.app.split.get_collapsed(), gap=8)
        files = listing()
        for item in group.entries:
            app = apps.get(item.app_id)
            app_name = app["name"] if app and app["path"] == item.app_path else item.app_name
            file = row(Path(item.path).name, app_name)
            file.set_tooltip_text(item.path + "\n" + item.app_path)
            self.app.program_icon(file, item.app_path)
            files.append(file)
        result = box(heading, files, gap=10)
        retry = self.retries.get((group.id, group.revision))
        if retry:
            result.append(button(tr("開けなかった {0} 件を再試行", len(retry)),
                                 self.app.guard(lambda: self.open(group, retry)), "view-refresh-symbolic"))
        return result

    def review(self, group, entries, issues):
        form = self.app.dialogs.form(tr("ファイルとアプリを確認"), width=550, height=500)
        blocked = {issue.entry for issue in issues}
        remaining = tuple(item for item in entries if item not in blocked)
        changes = [issue for issue in issues if issue.changed]
        form.append(text(tr("まだファイルを開いていません。")), text(str(file_sets.ReviewRequired(issues)), selectable=True))

        def proceed(callback):
            form.close()
            callback()

        if changes:
            paths = dict.fromkeys((issue.entry.app_path, issue.changed) for issue in changes)
            for path, fingerprint in paths:
                form.append(text(f"{path}\nSHA-256  {fingerprint}", "dim-label", selectable=True))
            form.append(text(tr("信頼できる更新だけを許可してください。このセットだけに適用されます。")))

            def approve():
                task(self.app, form, tr("アプリを確認中…"),
                     lambda _: file_sets.approve_changes(self.app.jobs, group, changes),
                     lambda _: self.app.dialogs.saved(form, tr("更新を確認しました。セットを開き直してください。")))

            form.append(button(tr("表示した更新を許可"), self.app.guard(approve)))
        form.append(button(tr("セットを編集"), self.app.guard(lambda: proceed(lambda: self.edit(group)))))
        if remaining:
            form.submit(tr("開ける {0} 件だけ開く", len(remaining)), lambda: proceed(lambda: self.open(group, remaining)))

        form.present()

    def open(self, group, subset=None):
        if group.id in self.opening:
            return
        stamp = (group.id, group.revision)
        token = self.attempt[group.id] = object()
        selection = replace(group, entries=tuple(e for e in group.entries if subset is None or e in subset))
        self.opening.add(group.id)
        retry = self.retries[stamp] = set()
        self.app.refresh()

        def monitor(keys):
            pending = dict(zip(keys, selection.entries))
            deadlines = {}
            warned = set()

            def check_started():
                if not self.app.window.get_visible() or self.attempt.get(group.id) is not token:
                    return GLib.SOURCE_REMOVE
                with report_errors(lambda exc: error(self.app.window, exc)):
                    for key in tuple(pending):
                        job = self.app.jobs.get(key)
                        if launch_failed(job) or job["error"]:
                            ended = job["phase"] == "failed" and job["ended"] and (
                                job["pid"] is None or job["code"] is not None)
                            if ended:
                                retry.add(pending.pop(key))
                                self.app.refresh()
                            elif job["ended"] or time.monotonic() >= deadlines.setdefault(key, time.monotonic() + 15):
                                del pending[key]
                            if key not in warned:
                                warned.add(key)
                                message = (tr("「{0}」を起動できませんでした。", job["title"]) if ended
                                           else tr("「{0}」の起動中に問題がありました", job["title"]))
                                self.app.notify(message, action=tr("ログを表示"),
                                                callback=lambda record=job: self.app.dialogs.log(record))
                        elif job["ended"] or (job["pid"] and time.monotonic() > deadlines.setdefault(key, time.monotonic() + 15)):
                            del pending[key]
                    return bool(pending)
                return GLib.SOURCE_REMOVE

            if pending:
                GLib.timeout_add_seconds(1, check_started)

        def failed(exc):
            self.opening.discard(group.id)
            if isinstance(exc, file_sets.Interrupted):
                retry.update(selection.entries[len(exc.keys):])
                monitor(exc.keys)
            self.app.refresh()
            if isinstance(exc, file_sets.ReviewRequired):
                self.review(group, selection.entries, exc.issues)
            else:
                error(self.app.window, exc)

        def started(keys):
            self.opening.discard(group.id)
            with self.app.store.transaction(write=True) as db:
                self.app.store.set_preference(db, "recent-set", group.id)
            self.app.refresh()
            self.app.notify(tr("{0} 件のファイルを開いています", len(keys)),
                            action=tr("実行状況"), callback=self.show_activity)
            monitor(keys)

        self.app.background(lambda: file_sets.open_all(self.app.jobs, selection), started, failed=failed)

    def confirm_remove(self, group):
        def remove():
            file_sets.remove(self.app.store, group)
            self.app.refresh()

        alert(self.app.window, tr("「{0}」を削除しますか？", group.name),
              tr("セットだけを削除します。ファイルとアプリは残ります。"),
              confirm=tr("削除"), action=self.app.guard(remove))

    def edit(self, group=None):
        apps = self._apps()
        if not apps:
            alert(self.app.window, tr("先にアプリを追加してください"),
                  tr("セットに使う Windows アプリを「アプリ」に追加してください。"),
                  confirm=tr("アプリを追加"), action=self.app.guard(self.app.pick_program), destructive=False)
            return
        form = self.app.dialogs.form(tr("セットを編集") if group else tr("セットを作成"), width=540, height=580)
        name = entry(tr("セット名"), group.name if group else "")
        files = box(gap=10)
        # Key by the row, so changing its path preserves the order used by Save.
        selected = {}
        labels = {None: tr("アプリを選択")}
        counts = Counter(app["name"] for app in apps.values())
        for key, app in apps.items():
            labels[key] = app["name"] if counts[app["name"]] == 1 else f'{app["name"]} · {app["path"]}'

        def selected_paths():
            return {path for path, _ in selected.values()}

        def add(path, app_id=None):
            def remove():
                files.remove(pair)
                del selected[pair]

            discard = button(tr("セットから外す"), remove, "list-remove-symbolic", compact=True)
            location = row(Path(path).name, str(Path(path).parent))
            def relocate(value):
                target, = Selection.capture(value).checked_paths()
                if target in (path for item, (path, _) in selected.items() if item is not pair):
                    raise Problem(tr("同じファイルが複数あります。1 件だけ残してください。"))
                selected[pair] = target, read
                document = Path(target)
                location.set_title(document.name)
                location.set_subtitle(str(document.parent))
                location.set_tooltip_text(f"{document.name}\n{document.parent}")

            location.add_suffix(button(tr("ファイルを選び直す"), lambda: choose_file(
                form, relocate, programs=False, title=tr("ファイルを選び直す")), "folder-open-symbolic", compact=True))
            location.add_suffix(discard)
            picker, read = choice(tr("開くアプリ"), labels, app_id)
            pair = listing(location, picker)
            files.append(pair)
            selected[pair] = path, read

        def add_files(paths):
            request = Selection.capture(paths)
            if len(selected) + len(paths) > file_sets.MAX_FILES:
                raise Problem(tr("セットには 1～{0} 件のファイルを追加してください。", file_sets.MAX_FILES))
            local = request.checked_paths()
            if len(set(local)) != len(local) or selected_paths().intersection(local):
                raise Problem(tr("同じファイルが複数あります。1 件だけ残してください。"))
            for path in local:
                add(path)

        def pick():
            choose_file(form, add_files, programs=False, multiple=True, title=tr("ファイルを追加"))

        def save():
            title = name.get_text()
            pairs = []
            for path, read in selected.values():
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
