"""Build a local, reviewable report. Never upload files or query GitHub."""

import os
import re
import stat
import tempfile
import zipfile
from pathlib import Path

from . import VERSION
from .common import Problem, private_dir

ISSUES = "https://github.com/AtsukiMC/WinHarbor/issues/new"
MAX_IMAGES = 5
MAX_BYTES = 10 * 1024 * 1024


def redact(log):
    """Best effort only. The sender can edit the exact text before saving."""
    log = log[-64000:].replace(str(Path.home()), "~")
    log = re.sub(r"(?i)([a-z][a-z0-9+.-]*://)[^\s]+", r"\1[非表示]", log)
    log = re.sub(r"(?im)^.*(?:authorization|cookie|password|passwd|secret|token|api[_-]?key|bearer\s).*$",
                 "[認証情報を含む行を省略]", log)
    log = re.sub(r"(?i)([a-z]:[\\/]users[\\/]|/home/)[^\\/\s]+", r"\1[ユーザー]", log)
    return re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[メール]", log)


def photo(path):
    """Take a bounded snapshot so replacing a selected file can't change the report."""
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, GLib

    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise Problem("画像ファイルを選択してください。")
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise Problem("画像は 1 枚 10 MB までです。")
    if not data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
        raise Problem("PNG または JPEG の画像を選択してください。")
    try:
        loader = GdkPixbuf.PixbufLoader.new_with_type("png" if data.startswith(b"\x89") else "jpeg")
        loader.connect("size-prepared", lambda obj, w, h: obj.set_size(
            max(1, w * 2560 // max(w, h)), max(1, h * 2560 // max(w, h))) if max(w, h) > 2560 else None)
        loader.write(data)
        loader.close()
        pixels = loader.get_pixbuf().apply_embedded_orientation()
        # Re-encode pixels without filenames, EXIF coordinates or comments.
        encoded = bytes(pixels.save_to_bufferv("png", [], [])[1])
    except GLib.Error as exc:
        raise Problem("この画像を読み込めません。別の画像を選択してください。") from exc
    if len(encoded) > MAX_BYTES:
        raise Problem("画像が大きすぎます。必要な部分を切り取ってください。")
    return encoded


def save(folder, description, log, images):
    if not description.strip():
        raise Problem("何が起きたかを入力してください。")
    if len(images) > MAX_IMAGES or sum(map(len, images)) > 20 * 1024 * 1024:
        raise Problem("画像は 5 枚、合計 20 MB までです。")
    if len(log) > 100000 or len(description) > 20000:
        raise Problem("説明は 2 万文字、ログは 10 万文字以内にしてください。")
    body = f"WinHarbor {VERSION}\n\n{description.strip()}\n"
    with tempfile.NamedTemporaryFile(dir=private_dir(folder), prefix="WinHarbor-", suffix=".zip",
                                     delete=False) as out:
        try:
            with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("report.txt", body)
                if log.strip():
                    archive.writestr("log.txt", log)
                for n, data in enumerate(images, 1):
                    archive.writestr(f"image-{n}.png", data)
        except Exception:
            Path(out.name).unlink()
            raise
    return Path(out.name), body
