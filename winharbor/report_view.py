"""Prepare a support request locally, then let the user choose where to send it."""

from datetime import datetime
from pathlib import Path

from . import reports
from .common import Problem
from .widgets import (
    Form,
    Gdk,
    Gio,
    GLib,
    Gtk,
    box,
    button,
    choice,
    choose_file,
    scroll,
    text,
)
from .workspace import task


def editor(height):
    field = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=10, right_margin=10,
                         top_margin=8, bottom_margin=8)
    area = scroll(field)
    area.set_min_content_height(height)
    area.add_css_class("card")
    return area, field.get_buffer()


def show(app, parent, job=None):
    form = Form(app, parent, "問題を報告", width=580, height=650)
    field, description = editor(92)
    view, log = editor(130)
    view.set_visible(False)
    options = {None: "添付しない"}
    for item in ([job] if job else app.jobs.list(limit=20)):
        when = datetime.fromtimestamp(item["started"]).strftime("%m/%d %H:%M")
        options[item["id"]] = f'{when}　{item["title"]}'
    selector, current = choice("実行ログ", options)

    def load(*_):
        key = current()
        log.set_text("")
        view.set_visible(False)
        if key:
            def ready(value):
                log.set_text(value)
                view.set_visible(True)
            task(app, form, "ログを読み込み中…", lambda _: reports.redact(app.jobs.log(key)), ready)

    selector.connect("notify::selected", load)
    photos = box(gap=6)
    images = {}

    def added(items):
        reports.check_images(list(images.values()) + [data for _, data in items])
        for name, data in items:
            picture = Gtk.Picture.new_for_paintable(Gdk.Texture.new_from_bytes(GLib.Bytes.new(data)))
            picture.set_size_request(90, 50)
            line = box(picture, text(name, hexpand=True), horizontal=True)
            images[line] = data
            line.append(button("外す", lambda line=line: remove(line), style="flat"))
            photos.append(line)

    def remove(line):
        images.pop(line)
        photos.remove(line)

    def attach(paths):
        if len(paths) + len(images) > reports.MAX_IMAGES:
            raise Problem("画像は 5 枚までです。")
        task(app, form, "画像を確認中…", lambda _: [(Path(p).name, reports.photo(p)) for p in paths], added)

    form.append(text("どんな問題が起きましたか？", "heading"),
                text("使ったアプリ、直前の操作、起きたことを教えてください。"), field,
                selector, view, photos,
                button("画像を追加", lambda: choose_file(form, attach, programs=False, multiple=True,
                                                   title="スクリーンショットや写真を選択"), "list-add-symbolic"),
                text("ログは編集できます。名前やパスワードなどが残っていないか、画像も含めて確認してください。"
                     "作成したファイルは自動送信されません。", "dim-label"))

    def saved(result):
        path, body = result
        form.header.remove(form.submit_button)
        form.submit_button = None
        form.dismiss.set_label("閉じる")
        app.clear(form.content_box)

        def open_issue():
            form.get_clipboard().set(body)
            Gtk.UriLauncher.new(reports.ISSUES).launch(form, None, None)

        launcher = Gtk.FileLauncher.new(Gio.File.new_for_path(str(path)))
        form.append(text("報告ファイルを保存しました", "title-3"), text(str(path), selectable=True),
                    button("保存先を開く", lambda: launcher.open_containing_folder(form, None, None)),
                    text("GitHub でタイトルを入力し、コピーした説明を貼り付けてください。"
                         "画像やログを共有する場合は、保存した ZIP を本文にドラッグ＆ドロップしてから送信します。"),
                    button("説明をコピーして GitHub を開く", open_issue, style="suggested-action"),
                    text("投稿にはリポジトリへのアクセス権が必要です。", "dim-label"))

    def create():
        folder = app.store.paths.logs.parent / "reports"
        result = reports.save(folder, description.props.text, log.props.text, list(images.values()))
        saved(result)

    form.submit("報告ファイルを作成", create)
    form.present()
    if job:
        selector.set_selected(1)
    return form
