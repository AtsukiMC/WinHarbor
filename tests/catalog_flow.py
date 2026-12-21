"""A fresh desktop with four real downloads, no prior shortcuts and no network."""

import hashlib
import os
import shutil
import sys
import time
from pathlib import Path

HOME = Path.home()
assert HOME == Path("/tmp/winharbor-qa.offline/home") and os.getuid()
assert {s.partition(":")[0].strip() for s in Path("/proc/net/dev").read_text().splitlines() if ":" in s} <= {"lo"}
DOWNLOADS = HOME / "ダウンロード"
DOWNLOADS.mkdir()
(HOME / ".config").mkdir(exist_ok=True)
(HOME / ".config/user-dirs.dirs").write_text('XDG_DOWNLOAD_DIR="$HOME/ダウンロード"\n')

sys.path.insert(0, str(Path(__file__).resolve().parent))
import editor_flow
import readers_flow
from desktop_session import desktop, desktop_open
from gtk_flow import (
    Adw,
    Gtk,
    app,
    check,
    children,
    cli,
    click,
    dialog,
    first,
    main,
    page,
    shot,
    wait,
)

from winharbor import desktop as menus

_, EDITOR, EDITOR_SHA256 = next(item for item in editor_flow.ARCHIVES if item[0] == "x64")
ARCHIVES = (("txt", EDITOR, "notepad++.exe", EDITOR_SHA256), *readers_flow.APPS)
TITLES = {"txt": "Notepad++", "pdf": "SumatraPDF", "png": "qView", "mp4": "VLC"}
GROUPS = {"txt": "text", "pdf": "pdf", "png": "image", "mp4": "video"}


def prepare():
    for _, filename, _, checksum in ARCHIVES:
        source = Path("/inputs") / filename
        with source.open("rb") as data:
            assert hashlib.file_digest(data, "sha256").hexdigest() == checksum
        shutil.copyfile(source, DOWNLOADS / filename)
    files = readers_flow.fixtures()
    files["txt"] = HOME / "日本語の 資料 & 100%.txt"
    files["txt"].write_text("下書き　123 ", encoding="utf-8-sig")
    return files


def add_only(path, filename, member, title):
    app.open_selection(path)
    chooser = dialog()
    yield from wait(lambda: not chooser.busy_box.get_visible() and not chooser.status.get_visible())
    offered = [row for row in children(chooser) if isinstance(row, Adw.ActionRow)
               and row.get_tooltip_text() == str(DOWNLOADS / filename)]
    selected, = offered
    assert selected.get_title() == title
    assert sum(w.get_label() == "追加…" for w in children(chooser) if isinstance(w, Gtk.Button)) == 1
    click(selected, "追加…")
    review = dialog()
    yield from wait(lambda: review.submit_button is not None)
    assert review.member == member and review.pending.checked_paths() == [str(path)]
    switch = first(review, Adw.SwitchRow, "「別のアプリケーションで開く」に追加")
    assert not switch.get_active()
    switch.set_active(True)
    # When a document is pending, saving without opening is an advanced choice.
    advanced = next(w for w in children(review) if isinstance(w, Gtk.Expander) and w.get_label() == "詳細設定")
    assert not advanced.get_expanded() and not review.add_only.get_mapped()
    advanced.set_expanded(True)
    yield from wait(review.add_only.get_mapped)
    assert review.add_only.is_ancestor(advanced)
    click(review, "追加のみ")
    yield from wait(lambda: not review.get_visible() or review.message.get_visible(), 120)
    assert not review.message.get_visible(), review.message.get_text()


def register(files, handlers):
    page("アプリ")
    yield from wait(lambda: not app.scanning and len(app.downloads) == len(files))
    check("All four downloads offered before registration, with no active environment",
          {item.product.title for item in app.downloads} == set(TITLES.values())
          and not cli("env", "list") and not cli("app", "list"))
    editor_flow.x11("mousemove", "1080", "720")
    yield 350
    shot("catalog")
    for ext, filename, member, checksum in ARCHIVES:
        path = files[ext]
        yield from add_only(path, filename, member, TITLES[ext])
        new, = [a for a in cli("app", "list") if a["id"] not in handlers.values()]
        assert Path(new["path"]).as_posix().endswith("/" + checksum[:24] + "/" + member)
        assert new["environment"] == cli("env", "default")["id"] and not new["trusted"]
        assert menus.document_settings(app.store, new["id"], verify=True) == (GROUPS[ext], False)
        handlers[ext] = new["id"]
        check(f"Only {TITLES[ext]} matched .{ext}, registered without launching or granting trust",
              all(job["kind"] == "init" for job in cli("status", "--all")))
        yield from wait(lambda: not app.scanning and len(app.downloads) == len(files) - len(handlers))
        (DOWNLOADS / filename).unlink()  # Private test copy only.
    yield 2500
    shot("registered")
    app.window.set_visible(False)


def verify_editor(job, path):
    xid = editor_flow.wait(editor_flow.window)[-1]
    time.sleep(1.2)
    title = editor_flow.x11("getwindowname", xid)
    assert path.name in title and "Notepad++" in title
    before = path.read_bytes()
    editor_flow.x11("windowfocus", "--sync", xid, "key", "ctrl+End")
    editor_flow.x11("type", "--delay", "45", "Linux")
    editor_flow.x11("key", "ctrl+s")
    editor_flow.wait(lambda: path.read_bytes() == before + b"Linux", 10)
    cli("stop", job["id"])
    editor_flow.wait(lambda: not editor_flow.window() and not cli("status"))
    result = next(item for item in cli("status", "--all") if item["id"] == job["id"])
    check("Notepad++ saved the original Linux document using the GTK-created shortcut",
          result["phase"] == "done" and result["code"] == 0 and path.read_bytes() == before + b"Linux")


def exercise():
    files, handlers = prepare(), {}
    config = HOME / ".config/mimeapps.list"
    prior = "[Default Applications]\n" + "".join(
        f"{mime}=fixture.reader.desktop;\n" for mime in ("text/plain", "application/pdf", "image/png", "video/mp4"))
    config.write_text(prior)
    assert main(lambda: register(files, handlers)) == 0 and len(handlers) == len(files)
    assert config.read_text() == prior
    with desktop():
        for ext, _, member, _ in ARCHIVES:
            path = files[ext]
            original = path.read_bytes()
            # The fixture explicitly approves the EXE in this offline account.
            # Do not recreate any of the shortcuts registered in the GUI.
            job = desktop_open(cli, handlers[ext], path)
            if ext == "txt":
                verify_editor(job, path)
                continue
            if ext == "mp4":
                readers_flow.privacy(job)
            readers_flow.verify_rendering(job, path, member, original)
    check("One shared C drive, no ZIP dependency and no change to explicit defaults",
          len(cli("env", "list")) == 1 and not any(DOWNLOADS.iterdir()) and config.read_text() == prior)


if __name__ == "__main__":
    exercise()
