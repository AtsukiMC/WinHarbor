"""Build a local, reviewable report. Never upload files or query GitHub."""

import os
import re
import stat
import tempfile
import zipfile
from pathlib import Path

from . import VERSION
from .common import Problem, private_dir

REPOSITORY = "https://github.com/AtsukiMC/WinHarbor"
ISSUES = REPOSITORY + "/issues/new?template=bug.yml"
INBOX = REPOSITORY + "/issues?q=is%3Aissue+is%3Aopen+label%3Abug"
SECURITY = REPOSITORY + "/security/advisories/new"
MAX_IMAGES = 5
MAX_BYTES = 10 * 1024 * 1024
MAX_TOTAL_BYTES = 20 * 1024 * 1024
MAX_LOG_CHARS = 64_000


def _tail(log):
    # A partial first line can contain a credential without its identifying key.
    if len(log) <= MAX_LOG_CHARS:
        return log
    marker = "[古いログを省略]\n"
    start = log.find("\n", len(log) - MAX_LOG_CHARS + len(marker) - 1)
    return marker + log[start + 1:] if start >= 0 else marker


def redact(log):
    """Best effort only. The sender can edit the exact text before saving."""
    # Strip terminal escapes before looking for keys split by colour sequences.
    log = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", _tail(log))
    log = log.replace(str(Path.home()) + "/", "~/")
    # Avoid retrying a long URL scheme or mail address at every character.
    log = re.sub(r"://\S+", "://[非表示]", log)
    log = re.sub(r"(?im)^.*(?:authorization|cookie|password|passwd|secret|token|api[_-]?key|bearer\s"
                 r"|(?:auth|login|device)[_-]?code|[?&#]code=|session[_-]?id|\bgithub_pat_|\bgh[pousr]_"
                 r"|\b(?:session|key|sig|credential|otp)\s*[:=]|\bsk-[\w-]{12,}"
                 r"|\beyJ[\w-]+\.[\w-]+\.[\w-]+).*$",
                 "[認証情報を含む行を省略]", log)
    log = re.sub(r"(?i)([a-z]:[\\/]users[\\/]|/home/)[^\\/\r\n]+", r"\1[ユーザー]", log)
    log = re.sub(r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[メール]", log)
    # Mask the home directory itself without exposing a longer, similarly named account.
    return _tail(log.replace(str(Path.home()), "~"))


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
        pixels = loader.get_pixbuf()
        if pixels is None:
            raise Problem("画像を読み込めません。別の画像を選んでください。")
        pixels = pixels.apply_embedded_orientation()
        # Re-encode pixels without filenames, EXIF coordinates or comments.
        encoded = bytes(pixels.save_to_bufferv("png", [], [])[1])
    except GLib.Error as exc:
        raise Problem("この画像を読み込めません。別の画像を選択してください。") from exc
    if len(encoded) > MAX_BYTES:
        raise Problem("画像が大きすぎます。必要な部分を切り取ってください。")
    return encoded


def check_images(images):
    if any(len(data) > MAX_BYTES for data in images):
        raise Problem("画像は 1 枚 10 MB までです。")
    if len(images) > MAX_IMAGES or sum(map(len, images)) > MAX_TOTAL_BYTES:
        raise Problem("画像は 5 枚、合計 20 MB までです。")


def save(folder, description, log, images):
    if not description.strip():
        raise Problem("何が起きたかを入力してください。")
    check_images(images)
    if len(log) > 100_000 or len(description) > 20_000:
        raise Problem("説明は 2 万文字、ログは 10 万文字以内にしてください。")
    body = f"WinHarbor {VERSION}\n\n{description.strip()}\n"
    path = None
    try:
        with tempfile.NamedTemporaryFile(dir=private_dir(folder), prefix="WinHarbor-", suffix=".zip",
                                         delete=False) as out:
            path = Path(out.name)
            with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("report.txt", body)
                if log.strip():
                    archive.writestr("log.txt", log)
                for n, data in enumerate(images, 1):
                    archive.writestr(f"image-{n}.png", data, compress_type=zipfile.ZIP_STORED)
    except Exception:
        # Buffered writes can fail on close even after ZipFile has succeeded.
        if path is not None:
            path.unlink(missing_ok=True)
        raise
    return path, body
