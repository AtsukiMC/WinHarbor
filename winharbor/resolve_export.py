"""Convert a completed Resolve MOV export without altering the source or overwriting files."""

import errno
import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

from .common import Problem, file_identity
from .i18n import tr


def _move_new(stage, target):
    # Linux can publish without overwriting even on drives without hard
    # links. Both paths are absolute and on the same filesystem.
    import ctypes

    rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if rename is not None:
        rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
        at_fdcwd, rename_noreplace = -100, 1
        if rename(at_fdcwd, os.fsencode(stage), at_fdcwd, os.fsencode(target), rename_noreplace) == 0:
            return
        code = ctypes.get_errno()
        if code not in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
            raise OSError(code, os.strerror(code), target)
    # Older kernels or filesystems may only provide atomic link creation.
    # The temporary directory owns the staging name until cleanup.
    os.link(stage, target)


def _publish(stage, source):
    for number in range(1, 1001):
        suffix = "" if number == 1 else f" ({number})"
        target = source.with_name(f"{source.stem}{suffix}.mp4")
        try:
            _move_new(stage, target)
        except FileExistsError:
            continue
        return target
    raise Problem(tr("同じ名前の MP4 が多すぎます。MOV の名前を変えてください。"))


def _encode(command, fd, stage, cancel, progress):
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors,
        pass_fds=(fd,), umask=0o077, env={"PATH": os.defpath, "LC_ALL": "C"},
    ) as process:
        try:
            while process.poll() is None:
                if cancel.wait(0.5):
                    return
                if stage.exists():
                    progress(tr("MP4 に変換中… {0} MB", stage.stat().st_size // 1_000_000))
        finally:
            if process.poll() is None:
                process.kill()
        if process.returncode:
            errors.seek(0)
            detail = errors.read(512).decode(errors="replace").strip()
            raise Problem(tr("変換できませんでした。書き出しが完了した MOV と空き容量を確認してください。") +
                          ("\n" + detail if detail else ""))


def convert(source, cancel, progress):
    """Run on a worker. Cancellation leaves no partial MP4 alongside the MOV."""
    if cancel.is_set():
        return None
    ffmpeg = shutil.which("ffmpeg", path=os.defpath)
    if not ffmpeg:
        raise Problem(tr("MP4 への変換には FFmpeg が必要です。Linux のパッケージ管理から導入してください。"))
    source = Path(source)
    if not source.is_absolute() or source.suffix.lower() != ".mov" or source.is_symlink() or not source.is_file():
        raise Problem(tr("Resolve で書き出した MOV ファイルを選んでください。"))
    with os.fdopen(os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        fd = stream.fileno()
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or not before.st_size:
            raise Problem(tr("Resolve で書き出した MOV ファイルを選んでください。"))
        if cancel.is_set():
            return None
        with tempfile.TemporaryDirectory(prefix=".winharbor-", dir=source.parent) as folder:
            stage = Path(folder) / "video.mp4"
            # Pin the open file, force the MOV demuxer and disallow external
            # tracks. A renamed playlist must not trigger network/file reads.
            command = [
                ffmpeg, "-nostdin", "-n", "-v", "error", "-xerror", "-abort_on", "empty_output_stream",
                "-protocol_whitelist", "file", "-f", "mov", "-enable_drefs", "0",
                "-threads", "4", "-i", f"/proc/self/fd/{fd}",
                "-map", "0:V:0", "-map", "0:a:0?", "-map_metadata", "-1", "-map_chapters", "-1",
                "-c:v", "libx264", "-threads", "4", "-preset", "fast", "-crf", "18",
                "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(stage),
            ]
            _encode(command, fd, stage, cancel, progress)
            if cancel.is_set():
                return None
            if file_identity(before) != file_identity(source.lstat()):
                raise Problem(tr("変換中に MOV が変更されました。書き出し完了後にもう一度お試しください。"))
            if not stage.is_file() or not stage.stat().st_size:
                raise Problem(tr("MP4 を作成できませんでした。"))
            return _publish(stage, source)
