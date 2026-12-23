"""Keep drafts local until the user chooses what and where to publish."""

import logging
from datetime import datetime
from pathlib import Path
from threading import Event

from . import reports
from .common import Problem
from .inbox import Inbox, Login, unread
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


def open_page(form, url):
    # Never put the description, log, or a local path in the browser history.
    def finished(launcher, result):
        try:
            launcher.launch_finish(result)
        except GLib.Error:
            form.failure(Problem(f"ブラウザーで次のページを開いてください。\n{url}"))

    Gtk.UriLauncher.new(url).launch(form, None, finished)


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
                if key == current():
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

    form.append(button("セキュリティの問題を非公開で報告", lambda: open_page(form, reports.SECURITY), style="flat"),
                text("どんな問題が起きましたか？", "heading"),
                text("使ったアプリ、直前の操作、起きたことを教えてください。"), field,
                selector, view, photos,
                button("画像を追加", lambda: choose_file(form, attach, programs=False, multiple=True,
                                                   title="スクリーンショットや写真を選択"), "list-add-symbolic"),
                text("ここでは ZIP をこの PC に保存します。ログは編集できます。画像やログに個人情報が残っていないか確認してください。"
                     "GitHub に投稿すると、内容は誰でも読めます。", "dim-label"))

    if Inbox(app.store.paths.logs.parent).origin:
        form.content_box.insert_child_after(
            button("公式サイトに報告する…", lambda: online(app, form, description.props.text)), field)

    def saved(result):
        path, body = result
        form.header.remove(form.submit_button)
        form.submit_button = None
        form.dismiss.set_label("閉じる")
        app.clear(form.content_box)

        def open_issue():
            form.get_clipboard().set(body)
            open_page(form, reports.ISSUES)

        launcher = Gtk.FileLauncher.new(Gio.File.new_for_path(str(path)))

        def folder_opened(source, result):
            form.invoke(lambda: source.open_containing_folder_finish(result))

        preview = scroll(text(body.strip(), selectable=True))
        preview.set_vexpand(False)
        preview.set_min_content_height(82)
        form.append(text("この PC に保存しました。まだ送信していません", "title-3"),
                    text("GitHub にログインして、タイトルを入力します。コピーした説明は「起きたこと」に貼り付けてください。"),
                    preview,
                    button("説明をコピーして GitHub を開く", lambda: form.invoke(open_issue), style="suggested-action"),
                    text("ログや画像を送る場合は、下の ZIP の中身を確認してから添付してください。"
                         "添付するとすぐにアップロードされ、誰でも閲覧できます。"),
                    text(str(path), "dim-label", selectable=True),
                    button("保存先を開く", lambda: launcher.open_containing_folder(form, None, folder_opened)),
                    text("最後に GitHub で「Create」を押すと、報告が公開されます。"),
                    button("報告済みの不具合を見る", lambda: open_page(form, reports.INBOX), style="flat"))

    def create():
        folder = app.store.paths.logs.parent / "reports"
        # Snapshot GTK values on the main thread. Compression and disk I/O can take time.
        body = description.props.text
        if not body.strip():
            raise Problem("何が起きたかを入力してください。")
        preview = log.props.text if current() and view.get_visible() else ""
        attachments = list(images.values())
        task(app, form, "報告ファイルを保存中…",
             lambda _: reports.save(folder, body, preview, attachments), saved)

    form.submit("報告ファイルを作成", create)
    form.present()
    if job:
        selector.set_selected(1)
    return form


def online(app, parent, description=None):
    """Review a separate public draft. No file paths, logs or photos enter this flow."""
    client = Inbox(app.store.paths.logs.parent)
    form = Form(app, parent, "報告と通知", width=530, height=510)
    if not client.origin:
        form.append(text("この版では公式サイトへの送信はまだ利用できません。「問題を報告」から GitHub に投稿できます。"))
        form.present()
        return

    def refresh():
        task(app, form, "報告を確認中…", lambda _: client.mine(), render)

    def sign_in():
        def ready(data):
            if not data["configured"]:
                raise Problem("このサイトでは GitHub ログインの準備ができていません。")
            flow = Login(client.origin)
            cancelled = Event()
            form.connect("hide", lambda *_: cancelled.set())
            open_page(form, flow.url)
            task(app, form, "ブラウザーで GitHub にログインしてください。",
                 lambda _: client.sign_in(flow, cancelled), lambda _: refresh())

        task(app, form, "接続中…", lambda _: client.request("ready"), ready)

    def render(account):
        app.clear(form.content_box)
        if not account:
            form.append(text("GitHub でログインすると、公式サイトに不具合を報告できます。"
                             "解決したときは WinHarbor でお知らせします。"),
                        button("GitHub でログイン", lambda: form.invoke(sign_in), style="suggested-action"))
            return
        token = client.token()
        form.append(box(text("@" + account["login"], hexpand=True),
                        button("ログアウト", lambda: task(app, form, "ログアウト中…",
                                                     lambda _: client.sign_out(), lambda _: refresh())),
                        horizontal=True))
        if description is not None:
            title = Gtk.Entry(placeholder_text="例：ファイルを保存すると画面が閉じる", max_length=100)
            area, body = editor(140)
            body.set_text(description)

            def publish():
                data = {"title": title.get_text().strip(), "body": body.props.text.strip()}
                if not data["title"] or not data["body"] or len(data["body"]) > 2000:
                    raise Problem("件名と本文を入力してください。本文は 2,000 文字までです。")
                task(app, form, "送信中…", lambda _: client.request("issues", data, token=token), sent)

            def sent(result):
                app.clear(form.content_box)
                form.append(text(f"報告 #{result['id']} を公開しました。", "title-3"),
                            text("解決すると「設定」の「報告と通知」に届きます。"),
                            button("公式サイトを見る", lambda: open_page(form, client.origin + "/#known-issues")))

            form.append(text("公式サイトに公開する内容", "heading"), title, area,
                        text("件名と本文は誰でも読めます。個人情報やセキュリティの問題は書かないでください。"
                             "ログ、画像、アカウント名は公開されません。"),
                        button("件名と本文を公開する", lambda: form.invoke(publish), style="suggested-action"))
        else:
            items = account["items"]
            form.append(text("自分の報告" if items else "まだ報告はありません。", "heading"),
                        button("最新の状態を確認", refresh))
            for item in items:
                label = "未解決" if not item["resolved"] else ("解決済み" if item["seen"] else "解決済み・新着")
                form.append(text(f"{label}　#{item['id']}　{item['title']}"))
            ids = unread(items)
            if ids:
                task(app, form, "既読にしています…",
                     lambda _: client.request("seen", {"ids": ids}, token=token), lambda _: None)

    form.append(button("再読み込み", refresh))
    form.present()
    refresh()


def watch(app):
    client = Inbox(app.store.paths.logs.parent)
    if not client.origin:
        return
    announced = set()

    def received(account):
        if not account or not app.window:
            return
        ids = set(unread(account["items"]))
        if ids - announced:
            app.notify(f"報告した不具合が {len(ids)} 件解決しました。", action="確認する",
                       callback=lambda: online(app, app.window))
        announced.update(ids)

    def check():
        if not app.window or not app.window.get_visible():
            return GLib.SOURCE_REMOVE
        if client.path.exists():
            app.background(client.mine, received, failed=lambda exc: logging.getLogger(__name__).info("報告の確認を延期: %s", exc))
        return GLib.SOURCE_CONTINUE

    check()
    GLib.timeout_add_seconds(300, check)
