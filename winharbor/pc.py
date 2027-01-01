"""One optional, local QEMU/KVM PC for software that needs the Windows OS.

Only regular, private files are writable by the guest. The display and QMP
monitor are local. There are no host drive, USB, shared folder or port forwards.
"""

import json
import os
import platform
import shutil
import socket
import stat
import subprocess
import tempfile
import threading
import time
import uuid
from contextlib import ExitStack, contextmanager
from pathlib import Path

from . import components
from .common import (
    Problem,
    file_identity,
    inspect_file,
    locked,
    private_dir,
    unprivileged,
)
from .i18n import join_messages, mark, tr, translate_marked
from .wine import _host
from .xbox import Xbox

QEMU = Path("/usr/bin/qemu-system-x86_64")
CODE = Path("/usr/share/OVMF/OVMF_CODE_4M.ms.fd")
VARS = Path("/usr/share/OVMF/OVMF_VARS_4M.ms.fd")
SWTPM = Path("/usr/bin/swtpm")
ISO_TOOL = Path("/usr/bin/xorriso")
DISK_SIZE = 128 * 1024**3
MEMORY = (4, 8, 12, 16)
TRAY = "winharbor-files"
_RUNNING = mark("実行中")
SETUP_HINT = mark("Windows のエクスプローラーで「WINHARBOR」の「Setup」を開いてください。")
LIMITS = tr("仮想 PC はゲーム向けの 3D 描画に対応しません。"
            "ゲームやアンチチートが仮想 PC をサポートしない場合があります。")


def missing(store):
    result = []
    if platform.machine() not in ("x86_64", "amd64"):
        result.append("x86_64 CPU")
    if not os.access("/dev/kvm", os.R_OK | os.W_OK):
        result.append(tr("KVM の利用権限"))
    if not os.access(QEMU, os.X_OK):
        result.append("qemu-system-x86 / qemu-system-gui")
    if not CODE.is_file() or not VARS.is_file():
        result.append(tr("OVMF（Microsoft 鍵入りの 4M 版）"))
    if not os.access(SWTPM, os.X_OK) and not components.installed(store, "tpm"):
        result.append("swtpm")
    return result


def _regular(path):
    st = path.lstat()
    if st.st_uid != os.getuid() or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise Problem(tr("安全な仮想 PC のファイルを確認できません: {0}", path.name))
    return st


def _initialize(directory):
    """Publish disk, UEFI variables and TPM state together, only on first creation."""
    if os.path.lexists(directory):
        raise Problem(tr("仮想 PC の保存先は既に存在します。"))
    if shutil.disk_usage(directory.parent).free < 64 * 1024**3:
        raise Problem(tr("Windows 用に少なくとも 64 GiB の空き容量を確保してください。"))
    with tempfile.TemporaryDirectory(dir=directory.parent, prefix=".pc-") as tmp:
        stage = Path(tmp) / "pc"
        private_dir(stage)
        private_dir(stage / "tpm")
        with (stage / "system.raw").open("xb") as file:
            file.truncate(DISK_SIZE)
        shutil.copyfile(VARS, stage / "uefi.fd")
        (stage / "id").write_text(str(uuid.uuid4()), encoding="ascii")
        stage.rename(directory)


def _validate(directory):
    if directory.resolve() != directory or not directory.is_dir():
        raise Problem(tr("仮想 PC の保存先が移動または置換されています。"))
    private_dir(directory)
    if _regular(directory / "system.raw").st_size != DISK_SIZE or (
            _regular(directory / "uefi.fd").st_size != VARS.stat().st_size):
        raise Problem(tr("仮想ディスクか UEFI のサイズが変わりました。上書きせずに中止しました。"))
    if _regular(directory / "id").st_size != 36:
        raise Problem(tr("仮想 PC の識別情報が壊れています。"))
    if not (directory / "tpm").is_dir():
        raise Problem(tr("仮想 TPM の状態が見つかりません。バックアップを確認してください。"))
    for item in private_dir(directory / "tpm").iterdir():
        _regular(item)
    try:
        return str(uuid.UUID((directory / "id").read_text(encoding="ascii")))
    except ValueError as exc:
        raise Problem(tr("仮想 PC の識別情報が壊れています。")) from exc


@contextmanager
def _medium(value, *, iso=False):
    path = Path(value).expanduser().resolve(strict=True)
    if iso and path.suffix.lower() != ".iso":
        raise Problem(tr("Windows 11 のインストール ISO を選択してください。"))
    if not path.is_file():
        raise Problem(tr("通常のローカルファイルを選択してください。"))
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
        st = os.fstat(stream.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_size < 1 or st.st_size > 16 * 1024**3:
            raise Problem(tr("16 GiB 以下の通常ファイルを選択してください。"))
        if iso:
            stream.seek(32768)
            header = stream.read(32768)
            if not any(header[i + 1:i + 6] in (b"CD001", b"NSR02", b"NSR03") for i in range(0, len(header), 2048)):
                raise Problem(tr("ISO 9660 / UDF のディスクイメージを確認できません。"))
            stream.seek(0)
        yield stream


@contextmanager
def _source(filename):
    """Keep a single inspected inode open until xorriso finishes reading it."""
    path = Path(filename).expanduser().resolve(strict=True)
    suffix = path.suffix.lower()
    expected = None
    if suffix in (".exe", ".msi"):
        expected = inspect_file(path).identity
    elif suffix not in (".msix", ".msixbundle", ".appx", ".appxbundle"):
        raise Problem(tr("EXE、MSI、MSIX、AppX またはそのバンドルを選択してください。"))
    with _medium(path) as source:
        before = file_identity(os.fstat(source.fileno()))
        if expected and expected != before:
            raise Problem(tr("選択したファイルが変更されました。"))
        yield source.fileno(), suffix, before[2]
        if before != file_identity(os.fstat(source.fileno())):
            raise Problem(tr("コピー中にファイルが変更されました。"))


@contextmanager
def _handoff(directory, filename=None, *, xbox=None):
    """Build one read-only CD. No host folders, guest autorun or variable commands."""
    if bool(filename) == bool(xbox) or (xbox is not None and not isinstance(xbox, Xbox)):
        raise Problem(tr("Windows に渡すファイルを 1 つ選んでください。"))
    with tempfile.TemporaryDirectory(dir=directory, prefix="cd-") as tmp:
        with ExitStack() as inputs:
            descriptors = ()
            if xbox:
                files = xbox.disc_files()
                for name, data in files.items():
                    (Path(tmp) / name).write_bytes(data)
                grafts = [f"{name}={name}" for name in files]
            else:
                fd, suffix, size = inputs.enter_context(_source(filename))
                if shutil.disk_usage(directory).free < size + 64 * 1024**2:
                    raise Problem(tr("一時ディスク用の空き容量がありません。"))
                # Follow just this inherited FD, never a user-supplied graft path.
                descriptors = (fd,)
                grafts = [f"Setup{suffix}=/proc/self/fd/{fd}"]
            if not os.access(ISO_TOOL, os.X_OK):
                raise Problem(tr("ファイルの受け渡しには xorriso が必要です。"))
            try:
                subprocess.run([ISO_TOOL, "-no_rc", "-as", "mkisofs", "-quiet", "-iso-level", "3", "-J", "-f",
                                "-V", "WINHARBOR", "-o", "data.iso", "-graft-points", *grafts],
                               cwd=tmp, timeout=240, check=True, pass_fds=descriptors,
                               env={"PATH": "/usr/bin:/bin", "HOME": tmp}, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            except subprocess.SubprocessError as exc:
                raise Problem(tr("読み取り専用の受け渡しディスクを作成できませんでした。")) from exc
        yield Path(tmp) / "data.iso"


def _monitor(directory, action, *, arguments=None, timeout=1.5):
    """Use a private Unix socket, including when XDG_DATA_HOME exceeds sun_path."""
    deadline = time.monotonic() + timeout
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(timeout)
        folder = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            endpoint = os.stat("control.sock", dir_fd=folder, follow_symlinks=False)
            if not stat.S_ISSOCK(endpoint.st_mode) or endpoint.st_uid != os.getuid():
                raise Problem(tr("仮想 PC の制御ソケットを確認できません。"))
            client.connect(f"/proc/self/fd/{folder}/control.sock")
        finally:
            os.close(folder)
        with client.makefile("rb") as source:
            greeting = json.loads(source.readline(65536))
            if not isinstance(greeting, dict) or "QMP" not in greeting:
                raise Problem(tr("仮想 PC の制御接続を確認できません。"))
            for command in ("qmp_capabilities", action):
                request = {"execute": command}
                if command == action and arguments:
                    request["arguments"] = arguments
                client.sendall(json.dumps(request).encode() + b"\r\n")
                while True:
                    if time.monotonic() > deadline:
                        raise Problem(tr("仮想 PC の応答がありません。"))
                    reply = json.loads(source.readline(65536))
                    if not isinstance(reply, dict) or "error" in reply:
                        raise Problem(tr("仮想 PC が要求を受け付けませんでした。"))
                    if "return" in reply:
                        break
            result = reply["return"]
            if action == "query-status" and (not isinstance(result, dict) or not isinstance(result.get("running"), bool)):
                raise Problem(tr("仮想 PC から予期しない応答がありました。"))
            return result


def _tpm(store):
    env = {"PATH": "/usr/bin:/bin"}
    program = SWTPM
    if not os.access(SWTPM, os.X_OK):
        base = components.directory(store, "tpm")
        components.validate(base, "tpm")
        libs = base / "usr/lib/x86_64-linux-gnu"
        env["LD_LIBRARY_PATH"] = f"{libs}:{libs}/swtpm"
        program = components.entry(store, "tpm")
    return ([str(program), "socket", "--tpmstate", "dir=tpm,mode=0600", "--tpm2", "--terminate",
             "--ctrl", "type=unixio,path=tpm.sock,mode=0600"], env)


def _command(identity, memory, online, setup, transfer):
    """Only numeric descriptors and fixed paths enter QEMU's option grammar."""
    argv = [str(QEMU), "-no-user-config", "-nodefaults", "-name", "WinHarbor Windows", "-uuid", identity,
            "-machine", "q35,accel=kvm,smm=on", "-global", "driver=cfi.pflash01,property=secure,value=on",
            "-cpu", "host", "-smp", "4,sockets=1,cores=4,threads=1", "-m", f"{memory}G", "-rtc", "base=localtime",
            "-drive", f"if=pflash,unit=0,format=raw,readonly=on,file={CODE}",
            "-drive", "if=pflash,unit=1,format=raw,file=uefi.fd",
            "-drive", "file=system.raw,format=raw,if=none,id=disk", "-device", "ide-hd,drive=disk,bus=ide.0",
            "-chardev", "socket,id=chrtpm,path=tpm.sock", "-tpmdev", "emulator,id=tpmd,chardev=chrtpm",
            "-device", "tpm-tis,tpmdev=tpmd", "-device", "VGA", "-device", "qemu-xhci", "-device", "usb-tablet",
            "-display", "gtk,window-close=off", "-qmp", "unix:control.sock,server=on,wait=off",
            "-sandbox", "on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny",
            "-boot", "menu=on,once=d" if setup is not None else "menu=on,order=c"]
    if online:
        # Use a stable, locally administered address for this guest only.
        mac = "52:54:00:" + uuid.UUID(identity).bytes[-3:].hex(":")
        argv.extend(("-nic", f"user,model=e1000e,mac={mac},ipv6=off"))
    else:
        argv.extend(("-nic", "none"))
    audio = Path(os.environ.get("XDG_RUNTIME_DIR", "/nonexistent")) / "pulse/native"
    if audio.is_socket():
        argv.extend(("-audiodev", "pa,id=sound", "-device", "intel-hda", "-device", "hda-output,audiodev=sound"))
    if setup is not None:
        argv.extend(("-drive", f"file=/proc/self/fd/{setup},format=raw,if=none,id=cd1,media=cdrom,readonly=on",
                     "-device", "ide-cd,drive=cd1,bus=ide.1"))
    # Leave an empty, separately addressable tray even when booting from disk.
    device = f"ide-cd,id={TRAY},bus=ide.2"
    if transfer is not None:
        argv.extend(("-drive", f"file=/proc/self/fd/{transfer},format=raw,if=none,id=cd2,media=cdrom,readonly=on"))
        device += ",drive=cd2"
    argv.extend(("-device", device))
    return argv


def _wait_ready(proc, ready, name):
    deadline = time.monotonic() + 20
    while proc.poll() is None and time.monotonic() < deadline:
        try:
            if ready():
                return
        except (OSError, ValueError):
            pass  # A listener may still be starting.
        time.sleep(0.1)
    raise Problem(tr("{0} を起動できませんでした。仮想 PC のログを確認してください。", name))


def _stop_startup(process):
    # Only for the children of this failed startup, never for an existing guest.
    if process and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=4)


class Machine:
    def __init__(self, store):
        self.store = store
        self.directory = store.paths.data / "windows-pc"
        self.lock = store.paths.locks / "windows-pc.lock"
        self.logfile = store.paths.logs / "windows-pc.log"

    def _state(self):
        # QEMU closes unreferenced descriptors. Check its monitor independently
        # of the startup lock and distinguish a stale socket from a busy guest.
        if not (self.directory / "control.sock").is_socket():
            return None
        try:
            status = _monitor(self.directory, "query-status", timeout=0.8)
            return _RUNNING if status.get("running") else mark("一時停止中")
        except (FileNotFoundError, ConnectionRefusedError):
            return None
        except (OSError, ValueError, Problem):
            return mark("制御接続を確認中")

    def status(self):
        installed = os.path.lexists(self.directory)
        state = self._state()
        if state is None:
            try:
                with locked(self.lock):
                    pass
            except BlockingIOError:
                state = mark("起動中または使用中")
        needs = missing(self.store)
        phase = translate_marked(state) if state else tr("停止中") if installed else tr("未作成")
        return {"name": tr("Windows 仮想 PC"), "phase": phase,
                "running": bool(state), "created": installed,
                "path": str(self.directory), "missing": needs,
                "message": tr("不足しているもの  ") + tr("、").join(needs) if needs else ""}

    def powerdown(self):
        unprivileged()
        if not self.status()["running"]:
            raise Problem(tr("仮想 PC は起動していません。"))
        _monitor(self.directory, "system_powerdown")
        return {"phase": tr("電源ボタンの操作を送信しました。Windows の終了を確認してください。")}

    def log(self):
        if not self.logfile.exists():
            raise Problem(tr("仮想 PC のログはまだありません。"))
        _regular(self.logfile)
        with self.logfile.open("rb") as handle:
            handle.seek(max(0, os.fstat(handle.fileno()).st_size - 65536))
            return handle.read(65536).decode("utf-8", errors="replace")

    def _tray(self):
        blocks = _monitor(self.directory, "query-block")
        if isinstance(blocks, list):
            for block in blocks:
                if isinstance(block, dict) and block.get("qdev") == TRAY and block.get("removable"):
                    return block
        raise Problem(tr("受け渡し用ドライブがありません。仮想 PC を終了してから開き直してください。"))

    def send(self, file=None, *, xbox=None, progress=lambda message: None):
        """Attach to our empty SATA tray. Never eject an in-use CD or touch the OS installer."""
        unprivileged()
        if self.directory.resolve() != self.directory or self._state() != _RUNNING:
            raise Problem(tr("先に Windows 仮想 PC を起動してください。"))
        with locked(self.store.paths.locks / "windows-cd.lock"):
            tray = self._tray()
            if tray.get("locked") or ("inserted" in tray and not tray.get("tray_open")):
                raise Problem(tr("Windows で「WINHARBOR」を右クリックして「取り出し」を選んでください。"))
            progress(tr("読み取り専用ディスクを作成中…"))
            with _handoff(self.directory, file, xbox=xbox) as image, _medium(image, iso=True):
                # QEMU's cwd is this private PC directory. It keeps its own
                # descriptor after the temporary name has been removed.
                relative = str(image.relative_to(self.directory))
                options = {"id": TRAY, "filename": relative, "format": "raw", "read-only-mode": "read-only"}
                _monitor(self.directory, "blockdev-change-medium", arguments=options, timeout=10)
                inserted = self._tray().get("inserted", {})
                if not inserted.get("ro") or inserted.get("file") != relative:
                    raise Problem(tr("Windows へのディスクの受け渡しを確認できませんでした。"))
        return {"phase": xbox.hint if xbox else translate_marked(SETUP_HINT), "attached": True}

    def xbox(self, request, *, iso=None, memory=8, online=False, progress=lambda message: None):
        """The guest owns installation and sign-in. Never use a web fallback."""
        if self.status()["running"]:
            if iso or online:
                raise Problem(tr("起動中の仮想 PC の接続やインストール用ディスクは変更できません。"))
            return self.send(xbox=request, progress=progress)
        return self.start(iso=iso, memory=memory, online=online, xbox=request, progress=progress)

    def start(self, *, iso=None, file=None, memory=8, online=False, xbox=None, progress=lambda message: None):
        unprivileged()
        if memory not in MEMORY:
            raise Problem(tr("メモリは 4、8、12、16 GiB から選択してください。"))
        needs = missing(self.store)
        if needs:
            raise Problem(join_messages(tr("仮想 PC の起動に必要です  "), tr("、"), needs))
        if not os.getenv("DISPLAY") and not os.getenv("WAYLAND_DISPLAY"):
            raise Problem(tr("仮想 PC にはデスクトップが必要です。"))
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:") and int(line.split()[1]) < (memory + 2) * 1024**2:
                raise Problem(tr("利用可能なメモリが不足しています。割り当てを減らしてください。"))
        with ExitStack() as resources:
            try:
                lock = resources.enter_context(locked(self.lock))
            except BlockingIOError as exc:
                raise Problem(tr("仮想 PC は既に起動中です。")) from exc
            if self._state():
                raise Problem(tr("仮想 PC は既に起動中です。"))
            tpm_cmd, tpm_env = _tpm(self.store)
            media = resources.enter_context(_medium(iso, iso=True)).fileno() if iso else None
            create = not os.path.lexists(self.directory)
            if create and not iso:
                raise Problem(tr("初回は Windows 11 のインストール ISO を指定してください。"))
            transfer = None
            if file or xbox:
                progress(tr("読み取り専用ディスクを作成中…"))
                image = resources.enter_context(_handoff(self.store.paths.data, file, xbox=xbox))
                transfer = resources.enter_context(_medium(image, iso=True)).fileno()
            if create:
                progress(tr("仮想ディスクを作成中…"))
                _initialize(self.directory)
            identity = _validate(self.directory)
            for name in ("tpm.sock", "control.sock"):
                path = self.directory / name
                if os.path.lexists(path) and not stat.S_ISSOCK(path.lstat().st_mode):
                    raise Problem(tr("仮想 PC の保存先に予期しないファイルがあります: {0}", name))
            # Validate the opened inode before truncation, even if the filename
            # changed between the status check and this launch.
            descriptor = os.open(self.logfile, os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CREAT, 0o600)
            log = resources.enter_context(os.fdopen(descriptor, "wb"))
            status = os.fstat(descriptor)
            if not stat.S_ISREG(status.st_mode) or status.st_uid != os.getuid() or status.st_nlink != 1:
                raise Problem(tr("仮想 PC のログファイルが置き換えられています。"))
            log.truncate(0)
            vm = tpm = None
            try:
                progress(tr("仮想 TPM を起動中…"))
                tpm = subprocess.Popen(tpm_cmd, cwd=self.directory, env=tpm_env, stdin=subprocess.DEVNULL,
                                       stdout=log, stderr=log, start_new_session=True, pass_fds=(lock,))
                _wait_ready(tpm, (self.directory / "tpm.sock").is_socket, tr("仮想 TPM"))
                progress(tr("仮想 PC を起動中…"))
                env = _host()
                env.pop("WINEDLLOVERRIDES")
                env.pop("WINEDEBUG")
                env["PATH"] = "/usr/bin:/bin"
                vm = subprocess.Popen(_command(identity, memory, online, media, transfer),
                                      cwd=self.directory, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                      start_new_session=True, pass_fds=tuple(fd for fd in (media, transfer)
                                                                         if fd is not None))
                _wait_ready(vm, lambda: _monitor(self.directory, "query-status").get("running"), tr("仮想 PC"))
            except BaseException:
                _stop_startup(vm)
                _stop_startup(tpm)
                raise
            for child in (tpm, vm):
                threading.Thread(target=child.wait, daemon=True).start()
            phase = tr("仮想 PC を起動しました。")
            if xbox or file:
                phase += xbox.hint if xbox else translate_marked(SETUP_HINT)
            return {"phase": phase, "pid": vm.pid, "path": str(self.directory),
                    "online": online, "attached": transfer is not None}
