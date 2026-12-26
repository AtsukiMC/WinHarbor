"""Wine adapter. The rest of the program never builds a Wine command line."""

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from .common import Problem, inspect_file, unprivileged
from .i18n import tr
from .locations import checked_path


def _executable(value):
    path = Path(value).expanduser()
    if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
        raise Problem(tr("実行できる絶対パスを指定してください: {0}", value))
    return str(path)


def _search_path():
    return os.pathsep.join(p for p in os.get_exec_path() if os.path.isabs(p))


def _system_binaries():
    path = _search_path()
    return shutil.which("wine", path=path), shutil.which("wineserver", path=path)


def system_available() -> bool:
    """Check both system executables without starting either one on the GTK thread."""
    return all(path and Path(path).is_file() for path in _system_binaries())


def prepare_window(session, exe, name, output, *, section=None):
    """Set a missing per-app X11 default. Return whether the value is N."""
    from .registry import user_values

    key = rf"Software\Wine\AppDefaults\{exe}\X11 Driver"
    try:
        if section is None:
            section = user_values(session.prefix, key)[key]
        if name.casefold() in section:
            return section[name.casefold()].casefold() == '"n"'
        # Wine may not have flushed an existing value to disk yet. Without /f,
        # reg.exe refuses to overwrite it when its standard input is closed.
        command = session._helper("reg", "add", "HKCU\\" + key, "/v", name, "/d", "N")
        session._setup(command, output)
    except (OSError, Problem) as exc:
        print(f"[WinHarbor] {exe} のウィンドウ設定を変更できませんでした ({name}): {exc}", flush=True)
        return False
    return True


def _host():
    # Do not forward developer tokens or a parent launcher's Wine overrides.
    keep = {
        "HOME", "USER", "LOGNAME", "LANG", "LANGUAGE", "TZ", "DISPLAY", "WAYLAND_DISPLAY",
        "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR", "XDG_SESSION_TYPE",
        "XDG_DATA_DIRS", "XDG_CONFIG_DIRS", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
        "XDG_CACHE_HOME", "XDG_STATE_HOME", "XDG_CURRENT_DESKTOP", "DESKTOP_STARTUP_ID",
        "XDG_ACTIVATION_TOKEN", "PULSE_SERVER", "PIPEWIRE_REMOTE", "XMODIFIERS",
        "GTK_IM_MODULE", "QT_IM_MODULE", "GDK_SCALE", "GDK_DPI_SCALE", "DRI_PRIME",
        "__NV_PRIME_RENDER_OFFLOAD", "__GLX_VENDOR_LIBRARY_NAME", "TMPDIR", "TERM",
    }
    env = {k: v for k, v in os.environ.items() if k in keep or k.startswith("LC_")}
    env["PATH"] = _search_path()
    env["WINEDEBUG"] = "fixme-all"
    env["WINEDLLOVERRIDES"] = "winemenubuilder.exe="
    return env


def _probe(binary, pattern):
    unprivileged()
    try:
        result = subprocess.run([binary, "--version"], env=_host(), cwd="/",
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=8, check=False)
    except subprocess.TimeoutExpired as exc:
        raise Problem(tr("バージョンの確認がタイムアウトしました: {0}", binary)) from exc
    value = result.stdout.decode(errors="replace").strip()
    match = re.search(pattern, value, flags=re.IGNORECASE | re.MULTILINE)
    if result.returncode or not match:
        raise Problem(tr("Wine の確認に失敗しました: {0}（終了値 {1}） {2}", binary, result.returncode, value[:240]))
    return match.group(1)


@dataclass(frozen=True)
class Wine:
    loader: str
    server: str
    version: str

    @classmethod
    def detect(cls, runtime):
        loader, server = runtime["loader"], runtime["server"]
        if runtime["id"] == "system":
            loader, server = _system_binaries()
            if not loader or not server:
                raise Problem(tr("Wine または wineserver が見つかりません。Wine を導入するか、"
                              "「ランタイム」で使用する Wine を登録してください。"))
        loader, server = _executable(loader), _executable(server)
        version = _probe(loader, r"^wine-([0-9]+(?:\.[0-9]+)+)")
        server_version = _probe(server, r"^wine(?:server)?[ -]([0-9]+(?:\.[0-9]+)+)")
        if server_version != version:
            raise Problem(tr("Wine {0} と wineserver {1} の版が一致しません。", version, server_version))
        return cls(loader, server, version)

    @property
    def signature(self):
        return f"{self.version} | {Path(self.loader).resolve()} | {Path(self.server).resolve()}"

    def session(self, prefix, arch):
        unprivileged()
        env = _host()
        if self.version == "11.0" and env.get("DISPLAY"):
            # Before Wine a33000a6, Explorer can buffer XSetSelectionOwner
            # indefinitely. Limit X11 synchronization to that process. Keep
            # application rendering asynchronous and clipboard tracing off.
            env["WINEDEBUG"] += ",explorer.exe:trace+synchronous"
        env.update(WINEPREFIX=str(prefix), WINEARCH=arch, WINESERVER=self.server)
        return WineSession(self, prefix, env)


@dataclass
class WineSession:
    wine: Wine
    prefix: Path
    env: dict
    wrapper: tuple[str, ...] = ()
    short_game_paths: bool = False
    local_dlls: dict[Path, str] | None = None

    def _helper(self, name, *args):
        # Fully qualify Windows helpers so an installer directory cannot shadow them.
        return [self.wine.loader, "C:\\windows\\system32\\" + name + ".exe", *args]

    def initialize(self, windows, output, progress):
        fresh = not (self.prefix / "user.reg").exists()
        progress("initializing")
        # WineHQ builds can prompt to download Mono / Gecko during wineboot.
        # Defer optional components. Never disable them for application launches.
        boot_env = dict(self.env, WINEDLLOVERRIDES=self.env["WINEDLLOVERRIDES"] + ";mscoree,mshtml=")
        self._setup(self._helper("wineboot", "-i"), output, env=boot_env)
        progress("configuring")
        self._setup(self._helper("winecfg", "-v", windows), output)
        if fresh:
            from . import fonts
            fonts.initialize(self, output)
        detected = self._setup(self._helper("winecfg", "-v"), output, read=True)
        if windows not in detected.decode(errors="replace").splitlines():
            raise Problem(tr("この Wine では {0} を設定できませんでした。", windows))
        # Wine may not flush the registry files until this server has exited.
        self.wait_server(timeout=120)

    def _setup(self, command, output, *, read=False, env=None):
        try:
            # Some winecfg builds print the current version on stderr.
            result = subprocess.run(command, check=False, env=env or self.env, cwd=self.prefix,
                                    stdin=subprocess.DEVNULL, stderr=subprocess.STDOUT if read else output,
                                    stdout=subprocess.PIPE if read else output, timeout=180)
        except subprocess.TimeoutExpired as exc:
            raise Problem(tr("環境設定がタイムアウトしました: {0}", command[1])) from exc
        if read:
            os.write(output, result.stdout)
        if result.returncode:
            raise Problem(tr("環境設定に失敗しました: {0}（終了値 {1}）", command[1], result.returncode))
        return result.stdout

    def prepare_squirrel(self, output):
        # Older Squirrel installers assume Explorer has created TrayNotify.
        # Create only the key. Never replace the user's notification settings.
        key = r"HKCU\Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\TrayNotify"
        self._setup(self._helper("reg", "add", key), output)

    def wait_server(self, *, timeout=None):
        try:
            result = subprocess.run([self.wine.server, "-w"], check=False, env=self.env, cwd=self.prefix,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.PIPE, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise Problem(tr("この環境はまだ使用中です。アプリを閉じてからやり直してください。")) from exc
        if result.returncode:
            error = result.stderr.decode(errors="replace")[:300]
            raise Problem(tr("wineserver の終了を確認できません（{0}）: {1}", result.returncode, error))

    def stop(self):
        try:
            subprocess.run([self.wine.server, "-k"], env=self.env, cwd=self.prefix,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.PIPE, check=True, timeout=20)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            raise Problem(tr("この環境を停止できませんでした: {0}", exc)) from exc
        self.wait_server(timeout=20)

    def _dos_path(self, filename):
        path = Path(filename)
        if path.is_relative_to(self.prefix / "drive_c"):
            return "C:\\" + str(path.relative_to(self.prefix / "drive_c")).replace("/", "\\")
        if (self.prefix / "dosdevices" / "z:").resolve() == Path("/"):
            return "Z:" + filename.replace("/", "\\")
        return None

    def _winepath(self, mode, value):
        # Use the runtime's own helper, never an EXE from the game or prefix.
        loader = Path(self.wine.loader).resolve()
        helper = loader.parent.parent / "lib/wine/x86_64-windows/winepath.exe"
        if loader.parent.name != "bin" or not helper.is_file() or helper.resolve() != helper:
            raise ValueError(tr("この Wine では短いパス名を取得できません。"))
        result = subprocess.run([*self.wrapper, self.wine.loader, str(helper), mode, value],
                                env=self.env, cwd=self.prefix, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=20)
        return result.stdout.decode().rstrip("\r\n")

    def _game_path(self, info):
        # Some games turn their module directory into an ANSI string. Shorten
        # only through the last non-ASCII folder, preserving the original EXE name.
        if info.path.isascii():
            return info.path
        dos = self._dos_path(info.path)
        if not dos:
            return info.path
        target = PureWindowsPath(dos)
        directory = next((p for p in target.parents if not p.name.isascii()), None)
        if not directory:
            return info.path
        try:
            short = self._winepath("-s", str(directory))
            parent = PureWindowsPath(short)
            if (not short.isascii() or not short.isprintable() or parent.anchor != directory.anchor
                    or len(parent.parts) != len(directory.parts) or str(parent) != short
                    or any(part.endswith((".", " ")) or re.search(r'[:<>"|?*]', part) for part in parent.parts[1:])):
                raise ValueError(tr("短いパス名を確認できません。"))
            candidate = str(parent / target.relative_to(directory))
            resolved = self._winepath("-u", candidate)
            if not Path(resolved).is_absolute() or inspect_file(resolved) != info:
                raise ValueError(tr("短いパス名の参照先が一致しません。"))
        except (OSError, ValueError, Problem, subprocess.SubprocessError):
            print(tr("[WinHarbor] 短いパス名を確認できなかったため、元のパスで起動します。"), flush=True)
            candidate = info.path
        if inspect_file(info.path) != info:
            raise Problem(tr("パスの確認中にゲームが変更されました。もう一度選択してください。"))
        if candidate != info.path:
            print(tr("[WinHarbor] ゲームのフォルダーに Wine の短いパス名を使用します。"), flush=True)
        return candidate

    def command(self, info, args, *, pins=()):
        if info.kind == "msi":
            # A Windows path avoids confusing the leading slash with an MSI switch.
            try:
                target = checked_path(self.prefix, info.path, info.identity, pins)
            except Problem as exc:
                raise Problem(tr("MSI の場所を確認できません。追加したドライブや Z: の設定を確認してください。{0}", exc)) from exc
            return self._helper("msiexec", "/i", target, *args)
        if self.local_dlls:
            from .game_files import executable
            target = executable(self.prefix, info, self.local_dlls)
        else:
            target = self._game_path(info) if self.short_game_paths else info.path
        # Sakura 2.4.3 sends MessageBox prompts to stderr and returns 0
        # whenever it inherits a Windows error handle (even /dev/null).
        # start.exe creates the GUI process without inheriting those handles.
        # /d . keeps the requested cwd instead of defaulting to the EXE folder.
        if Path(info.path).name.casefold() == "sakura.exe":
            return self._helper("start", "/wait", "/d", ".", "/unix", str(target), *args)
        return [self.wine.loader, target, *args]

    def start(self, info, args, cwd, output, *, pins=()):
        return subprocess.Popen([*self.wrapper, *self.command(info, args, pins=pins)], env=self.env,
                                cwd=cwd or Path(info.path).parent,
                                stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT)
