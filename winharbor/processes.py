"""Target one launch, even when Wine's initial Linux PID belongs to start.exe."""

import os
import select
import signal
import stat
import subprocess
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

from .common import (
    FileInfo,
    Problem,
    checked_id,
    digest,
    file_identity,
    inspect_file,
    pe_arch,
    unprivileged,
)

LOADERS = {"wine", "wine64", "wine-preloader", "wine64-preloader"}


def launch_tag(key, info):
    # The marker follows Windows child processes, including services. A marker
    # alone is not proof of identity. Only the original image may be stopped.
    return checked_id(key) + ":" + ":".join(map(str, info.identity))


def _image_id(info):
    device, inode = info.identity[:2]
    return f"{os.major(device):02x}:{os.minor(device):02x} {inode}".encode()


def _images(prefix, info, loader):
    yield _image_id(info)
    # Wine can map a runtime's own PE instead of the copy in system32, and
    # redirect that request to syswow64. Accept only known desktop utilities
    # whose runtime image matches the corresponding prefix file byte for byte.
    path = Path(info.path)
    system = prefix / "drive_c/windows"
    utilities = {"notepad.exe", "winefile.exe", "taskmgr.exe", "control.exe", "uninstaller.exe"}
    if (path.name not in utilities or path.parent not in (system, system / "system32", system / "syswow64")
            or not info.wine_builtin):
        return
    for arch, folder in (("i386", "syswow64"), ("x86_64", "system32"), ("i386", "system32")):
        root = loader.parent.parent
        if loader.parent == Path("/usr/lib/wine"):
            root = root / (arch + "-linux-gnu") / "wine"
        candidate = root / (arch + "-windows") / path.name
        local = system / folder / path.name
        if not candidate.is_file() or not local.is_file():
            continue
        try:
            source, copy = inspect_file(candidate), inspect_file(local)
            if (source.path == str(candidate) and copy.path == str(local)
                    and source.identity[2] == copy.identity[2] <= 16 * 1024 * 1024
                    and digest(source) == digest(copy)):
                yield _image_id(source)
        except (Problem, OSError):
            continue


def document_host(job, prefix):
    """Office suites with the same launcher layout share one document host."""
    path = Path(job["path"])
    if path.name.casefold() not in {"soffice.exe", "swriter.exe", "scalc.exe", "sdraw.exe",
                                    "simpress.exe", "smath.exe", "sbase.exe"}:
        return
    # Match the layout, not a particular suite's name or version. Fail
    # closed if the host vanishes, is replaced or cannot be identified.
    roots = (prefix / "drive_c/Program Files", prefix / "drive_c/Program Files (x86)")
    if path.parent.name.casefold() == "program" and path.parent.parent.parent in roots:
        return path.with_name("soffice.bin")


def _host_image(path, launcher):
    # The association is for window messages only. Do not make .bin a
    # launchable extension and never send signals to this shared process.
    if path.resolve(strict=True) != path or not path.is_file():
        raise Problem("文書を開いたプログラムの場所を確認できません。")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or pe_arch(stream, stream.read(512), info.st_size) != launcher.arch:
            raise Problem("文書を開いたプログラムの種類を確認できません。")
        return FileInfo(str(path), "bin", launcher.arch, file_identity(info))


def _maps_image(process, images):
    # Wine may relocate all executable sections into anonymous memory. The
    # file-backed PE header at offset zero still identifies the original image.
    headers = set()
    with (process / "maps").open("rb") as mappings:
        for line in mappings:
            if not line.rstrip().lower().endswith((b".exe", b"/soffice.bin")):
                continue
            parts = line.split(None, 5)
            if len(parts) == 6 and parts[2].strip(b"0") == b"" and parts[1].startswith(b"r"):
                headers.add(b" ".join(parts[3:5]))
    return len(headers) == 1 and headers.pop() in images


def _matches(process, prefix, tag, images):
    # Do not inspect unrelated process environments or rely on executable names
    # alone. /proc/pid/comm is mutable and may be truncated for long names.
    if process.stat().st_uid != os.getuid() or (process / "exe").readlink().name not in LOADERS:
        return False
    if not _maps_image(process, images):
        return False
    variables = (process / "environ").read_bytes().split(b"\0")
    return (b"WINHARBOR_JOB=" + tag.encode() in variables
            and b"WINEPREFIX=" + os.fsencode(prefix) in variables)


def _targets(stack, prefix, tag, info):
    targets = {}
    by_loader = {}
    for proc in Path("/proc").iterdir():
        if not proc.name.isdecimal():
            continue
        pid = int(proc.name)
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            loader = (proc / "exe").readlink()
            if loader.name not in LOADERS:
                continue
            if loader not in by_loader:
                by_loader[loader] = set(_images(prefix, info, loader))
            # Acquire the stable kernel handle *before* verifying the image.
            fd = os.pidfd_open(pid)
            try:
                if _matches(proc, prefix, tag, by_loader[loader]):
                    targets[pid] = fd
                    stack.callback(os.close, fd)
                    fd = None
            finally:
                if fd is not None:
                    os.close(fd)
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
    return targets


def _exited(poller, timeout):
    for fd, events in poller.poll(timeout):
        if not events & (select.POLLIN | select.POLLHUP):
            raise Problem("アプリの終了を確認できません。")
        poller.unregister(fd)
        yield fd


def successors(prefix, key, info):
    """Follow self-relaunches without polling /proc or waiting on unrelated helpers."""
    if not hasattr(os, "pidfd_open"):
        return
    tag = launch_tag(key, info)
    # Once a group has exited, check for the next generation it spawned.
    while True:
        with ExitStack() as stack:
            targets = _targets(stack, prefix, tag, info)
            if not targets:
                return
            # A renderer may exit before the first observation. Publish one
            # live PID at a time, then sleep until a kernel exit notification.
            live = {fd: pid for pid, fd in targets.items()}
            poller = select.poll()
            for fd in live:
                poller.register(fd, select.POLLIN)
            current = None
            while live:
                for fd in _exited(poller, 0 if current is None else None):
                    del live[fd]
                if live and current not in live:
                    current = next(iter(live))
                    yield live[current]


class PendingDialog(Problem):
    """The app owns an unanswered dialog. No close message was sent."""


def _window_request(action, pids):
    # Run Xlib outside the main thread/process. No X connection is needed for
    # headless apps, which can still be stopped with explicit confirmation.
    entry = Path(__file__).absolute().parents[1]
    if entry.is_dir():
        entry = entry / "dist/winharbor"
    if not os.environ.get("DISPLAY") or not entry.is_file():
        return False
    try:
        result = subprocess.run([entry, action], input=" ".join(map(str, pids)),
                                text=True, cwd="/", timeout=4, check=False)
    except subprocess.TimeoutExpired:
        return False
    if action == "_close-document" and result.returncode == 4:
        raise Problem("複数の文書を開いています。閉じたい文書をアプリの画面で選んでください。")
    if action in ("_close-windows", "_close-document") and result.returncode == 3:
        raise PendingDialog("アプリの確認画面を閉じてから、もう一度停止してください。")
    return result.returncode == 0


@contextmanager
def _identified(job, prefix, host=None):
    unprivileged()
    if not hasattr(os, "pidfd_open") or not hasattr(signal, "pidfd_send_signal"):
        raise Problem("この Linux ではアプリを個別に停止できません。ウィンドウから終了してください。")
    info = inspect_file(job["path"])
    if info.path != job["path"] or info.kind != "exe":
        raise Problem("起動した実行ファイルを確認できません。")
    tag = launch_tag(job["id"], info)
    with ExitStack() as stack:
        targets = _targets(stack, prefix, tag, info)
        if not targets:
            raise Problem("この起動に対応するアプリを特定できません。終了済みか、更新前の起動かもしれません。"
                          "アプリのウィンドウから終了してください。")
        if host is not None:
            # Verify both images under the original launch tag. A prefix or
            # process name alone cannot distinguish two sessions.
            targets = _targets(stack, prefix, tag, _host_image(host, info))
            if len(targets) != 1:
                raise Problem("文書を開いているプロセスを一つに特定できません。")
        yield targets


def present(job, prefix):
    with _identified(job, prefix, document_host(job, prefix)) as targets:
        return _window_request("_present-window", targets)


def hidden(job, prefix):
    with _identified(job, prefix, document_host(job, prefix)) as targets:
        return _window_request("_windows-hidden", targets)


def _browser_main(targets):
    # The launch is already verified. Chromium's thread name only selects
    # the shutdown order within that set, never a new signal target.
    if len(targets) < 2:
        return None
    primary = None
    for pid, fd in targets.items():
        try:
            name = Path(f"/proc/{pid}/comm").read_bytes().strip()
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
        if name == b"CrBrowserMain":
            if primary is not None:
                return None
            primary = fd
    return primary


def _remaining(handles, timeout):
    """Wait once for the group, never once per renderer."""
    pending = set(handles)
    poller = select.poll()
    for fd in pending:
        poller.register(fd, select.POLLIN)
    deadline = time.monotonic() + timeout
    while pending and (left := deadline - time.monotonic()) > 0:
        for fd in _exited(poller, max(1, int(left * 1000))):
            pending.remove(fd)
    return pending


def stop(job, prefix, *, force):
    host = document_host(job, prefix)
    if force and host:
        raise Problem(f"ほかの文書も同時に閉じるおそれがあります。{host.parent.parent.name} から終了してください。")
    with _identified(job, prefix, host) as targets:
        if host:
            if not _window_request("_close-document", targets):
                raise Problem("閉じる文書を確認できません。アプリの画面で閉じてください。")
            return True
        if not force:
            return _window_request("_close-windows", targets)
        sent = 0
        pending = targets.values()
        primary = _browser_main(targets)
        if primary is not None:
            # Chromium apps normally release their renderers once the main process
            # terminates. This is still a force stop, with explicit consent.
            try:
                signal.pidfd_send_signal(primary, signal.SIGTERM)
                sent += 1
            except ProcessLookupError:
                pass
            pending = _remaining(pending, timeout=1.0)
        for fd in pending:
            try:
                signal.pidfd_send_signal(fd, signal.SIGKILL)
                sent += 1
            except ProcessLookupError:
                continue
        if not sent:
            raise Problem("このアプリはすでに終了しています。")
    return True


@contextmanager
def program_windows(info, tag, *, native_frame=False):
    """An optional event-driven X11 helper follows the job until Wine exits."""
    import logging

    from .icons import window_pixels

    entry = Path(__file__).absolute().parents[1]
    if entry.is_dir():
        entry = entry / "dist/winharbor"
    helper = None
    try:
        if os.environ.get("DISPLAY") and entry.is_file():
            name = Path(info.path).name
            data = window_pixels(info.path)
            adjust = os.environ.get("WINHARBOR_DISABLE_ADAPTERS") != "1"
            if data or adjust:
                mode = "_program-windows" if native_frame else "_program-auto"
                if not adjust:
                    mode = "_program-icons"
                helper = subprocess.Popen([entry, mode, name, "WINHARBOR_JOB=" + tag],
                                          stdin=subprocess.PIPE, cwd="/")
                helper.stdin.write(data or bytes(64 * 64 * 4))
                helper.stdin.flush()
    except (OSError, ValueError, ImportError, Problem) as exc:
        logging.getLogger(__name__).warning("ウィンドウの表示を調整できませんでした: %s", exc)
    try:
        yield
    finally:
        if helper:
            try:
                helper.stdin.close()
            except BrokenPipeError:
                pass
            try:
                helper.wait(timeout=1)
            except subprocess.TimeoutExpired:
                helper.kill()
                helper.wait()
