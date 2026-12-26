"""Local, non-executing installer hints and error explanations for both front ends."""

import os
import re
import stat
from pathlib import Path

from . import line_setup
from .common import Problem, digest, file_identity
from .pe_resources import description

MSIX_HINT = ("Wine で MSIX の署名を確認できませんでした（0x800B0003）。"
             "ダウンロード済みの署名付き Win32 パッケージは WinHarbor で直接検証できます。")
CLAUDE_HINT = ("このセットアップは MSIX を取得して Windows に登録します。Wine で署名形式を"
               "確認できない場合は、取得済みの MSIX を直接検証するか Linux 版を開いてください。")
MONO_HINT = ("このアプリで使う Wine Mono が見つかりません。「依存ソフトと導入履歴」から同じ環境に追加できます。"
             "対応するのは .NET Framework 用アプリの一部です。")
XBOX_INSTALLER = re.compile(r"xbox(?:pc)?[ _-]?(installer|setup|install)(?: ?\(\d+\))?", re.IGNORECASE)
DISCORD_SETUP = re.compile(r"discord[ _-]?setup(?: ?\(\d+\))?", re.IGNORECASE)
LINE_INSTALLER = re.compile(r"line[ _-]?inst(?:aller)?(?: ?\(\d+\))?", re.IGNORECASE)
LINE_HINT = ("LINE の軽量インストーラーは Wine のシステムファイルの署名を確認できず、"
             "途中で終了することがあります。公式の本体入り版をお試しください。")
ASSISTED = {"claude", "discord", "line", "steam", "xbox", "msix-installer", "xbox-game"}
INSTALLER = re.compile(r"(?i)(?:setup|installer|[-_ ]install)(?:[ ._\-()\d]|$)")


def resolve_program(path):
    return tuple(part.casefold() for part in Path(path).parts[-3:]) == (
        "blackmagic design", "davinci resolve", "resolve.exe")


def shutdown_hint(path, prefix, started):
    """Only apply a vendor's log format to the corresponding application."""
    return resolve_program(path) and resolve_closing(prefix, started)


def resolve_closing(prefix, started):
    """A hint to wait for a lease, never proof that a process has exited."""
    from .locations import profile_path
    log = profile_path(prefix) / "AppData/Roaming/Blackmagic Design/DaVinci Resolve/Support/logs/ResolveDebug.txt"
    try:
        if log.resolve(strict=True) != log:
            return False
        with os.fdopen(os.open(log, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
                    or info.st_mtime < started):
                return False
            stream.seek(max(0, info.st_size - 65536))
            tail = stream.read(65536).rpartition(b"Running DaVinci Resolve v")[2]
        return any(line == b"Accepted close event on main window" or line.endswith(b"Main thread exited successfully")
                   for line in tail.splitlines())
    except (OSError, RuntimeError):
        return False


def resolve_gpu_failure(prefix):
    """Look only at the last GPU detection run, never a project's contents."""
    from .locations import profile_path
    log = profile_path(prefix) / "AppData/Roaming/Blackmagic Design/DaVinci Resolve/Support/logs/davinci_resolve.log"
    try:
        if log.resolve(strict=True) != log:
            return False
        with os.fdopen(os.open(log, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                return False
            stream.seek(max(0, info.st_size - 512 * 1024))
            tail = stream.read(512 * 1024).rpartition(b"Starting GPUDetect")[2]
        return b"No matched GPUs found" in tail and b"Failed to select a valid compute API" in tail
    except (OSError, RuntimeError):
        return False


def installer_file(path):
    if LINE_INSTALLER.fullmatch(Path(path).stem) or INSTALLER.search(Path(path).stem):
        return True
    return bool(INSTALLER.search(description(path)))


def installer_product(path):
    """A search suggestion only. Never derive an executable or arguments from it."""
    if LINE_INSTALLER.fullmatch(Path(path).stem):
        return "LINE"
    title = description(path)
    match = INSTALLER.search(title)
    return title[:match.start()].rstrip(" -_") if match else ""


def is_installer(app):
    return app["arch"] == "msi" or installer_file(app["path"])


def decode_log(data):
    # Wine helpers use the Windows console code page, while the worker and
    # many modern Windows apps write UTF-8 to the same output.
    try:
        value = data.decode("utf-8")
    except UnicodeDecodeError:
        def line(raw):
            for encoding in ("utf-8", "cp932"):
                try:
                    return raw.decode(encoding)
                except UnicodeDecodeError:
                    continue
            return raw.decode("utf-8", errors="replace")
        value = "\n".join(line(part) for part in data.split(b"\n"))
    value = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", value.replace("\r\n", "\n"))
    return "".join(ch if ch.isprintable() or ch in "\n\t" else "�" for ch in value)


def _sample(info):
    with os.fdopen(os.open(info.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file:
        status = os.fstat(file.fileno())
        if not stat.S_ISREG(status.st_mode) or file_identity(status) != info.identity:
            raise Problem("ファイルが変更されました。もう一度選択してください。")
        return file.read(12 * 1024 * 1024)


def xbox_game_folder(path):
    """Return only a search hint. A name match never grants a title or launches it."""
    for parent in Path(path).parents:
        if parent.name.casefold() == "content" and parent.parent.parent.name.casefold() == "xboxgames":
            return parent.parent.name
    return ""


def xbox_managed(path):
    file = Path(path)
    return bool(xbox_game_folder(file) or (
        file.name.casefold() == "gamelaunchhelper.exe" and (file.parent / "MicrosoftGame.config").is_file()
    ))


def kind(info):
    """These heuristics never authorize a launch, a download or a trusted path."""
    if info.kind != "exe":
        return info.kind
    name = Path(info.path).stem.casefold()
    if re.fullmatch(r"steam[ _-]?(setup|install)(?: ?\(\d+\))?", name):
        return "steam"
    if DISCORD_SETUP.fullmatch(name):
        return "discord"
    if LINE_INSTALLER.fullmatch(name):
        # The full interactive installer has the very same filename. It must
        # start normally, without opening the small installer's offer again.
        if info.identity[2] <= 4 * 1024**2 and description(info.path) == "LineInstaller":
            return "line"
        return "setup"
    if XBOX_INSTALLER.fullmatch(name):
        return "xbox"
    if xbox_managed(info.path):
        return "xbox-game"
    # Both the filename and PE description can identify a renamed setup.
    # Never scan an ordinary EXE just because its name includes a vendor.
    if not installer_file(info.path):
        return "exe"
    data = _sample(info)
    if b"ClaudeSetup.log" in data and b"api.anthropic.com/api/desktop" in data and b"--msix-path" in data:
        return "claude"
    if (b"Add-AppxPackage" in data or b"--msix-path" in data or
            b"AddPackageAsync" in data and b".msix" in data):
        return "msix-installer"
    return "setup"


def _temporary(folder, name):
    # Only the recognized installer's own Temp path in this prefix. Never
    # resolve a free-form path, URL or command supplied by a Windows log.
    if folder.resolve() != folder or not folder.is_dir():
        return None
    path = folder / name
    if path.is_symlink() or not path.is_file():
        return None
    st = path.lstat()
    if st.st_nlink != 1 or not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
        return None
    return path


def claude_download(prefix, output):
    """Correlate parent and elevated child by the unique downloaded filename."""
    if "=== Claude Setup " not in output or "Downloading MSIX to " not in output:
        return None, False
    match = re.search(r"(?im)Downloading MSIX to C:\\users\\([^\\/\n]{1,100})\\Temp\\(Claude-\d{1,20}\.msix)\s*$",
                      output)
    if not match or match[1] in (".", "..") or not match[1].isprintable():
        return None, False
    temp = prefix / "drive_c" / "users" / match[1] / "Temp"
    failed = False
    try:
        log = _temporary(temp, "ClaudeSetup.log")
        if log:
            with os.fdopen(os.open(log, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as file:
                st = os.fstat(file.fileno())
                if stat.S_ISREG(st.st_mode) and st.st_nlink == 1:
                    file.seek(max(0, st.st_size - 512 * 1024))
                    lines = file.read(512 * 1024).decode(errors="replace").splitlines()
                    for index, line in enumerate(lines[:-1]):
                        if ("Verifying Authenticode signature on " in line and line.endswith("\\" + match[2])
                                and "0x800b0003" in lines[index + 1].lower()):
                            failed = True
                            break
        return _temporary(temp, match[2]), failed
    except (OSError, RuntimeError):
        return None, failed


def failed_framework_install(output):
    """Wine's MSU installer may fail even though its parent reports success."""
    log = output.casefold()
    return ("wine mono is not installed" in log and "wusa:install_msu dry run failed" in log
            and "wusa:install_updates failed to install update" in log and "kb2934520" in log)


def line_issue(apps, info, *, environment=None):
    """Use a file's owner, not an unrelated installation with the same product name."""
    if line_setup.client_prefix(apps.store, info.path):
        return True
    if (info.kind == "exe" and LINE_INSTALLER.fullmatch(Path(info.path).stem)
            and info.identity[2] in (line_setup.BOOTSTRAP_SIZE, line_setup.FULL.size)):
        target, _ = apps.suggest(info, environment)
        if line_setup.installed_issue(apps.store, target):
            return digest(info) in (line_setup.BOOTSTRAP_SHA256, line_setup.FULL.sha256)
    return False


def line_failed(path, code, fingerprint=""):
    # Older workers did not keep a fingerprint on every run. This is a hint
    # for the log viewer only. It must never authorize execution.
    return (code == 255 and (not fingerprint or fingerprint == line_setup.BOOTSTRAP_SHA256)
            and Path(path).suffix.lower() == ".exe" and LINE_INSTALLER.fullmatch(Path(path).stem) is not None)


def explain(output, *, failed, prefix=None, path="", code=None, fingerprint=""):
    normalized = output.casefold()
    if prefix is not None:
        if ((fingerprint == line_setup.FULL.sha256 and code == 0 or line_failed(path, code, fingerprint))
                and line_setup.client_issue(prefix)):
            return line_setup.CLIENT_HINT
        if Path(path).name in ("LINE.exe", "LineLauncher.exe") and line_setup.client_issue(prefix, path):
            return line_setup.CLIENT_HINT
    if "0x800b0003" in normalized and ("msix" in normalized or "appx" in normalized):
        return MSIX_HINT
    if prefix is not None and claude_download(prefix, output)[1]:
        return MSIX_HINT
    if failed_framework_install(output):
        return MONO_HINT
    if not failed:
        return ""
    if XBOX_INSTALLER.fullmatch(Path(path).stem) or "xboxinstaller.app.." in normalized:
        return ("Xbox PC アプリは Microsoft Store とゲーム サービスを使うため、Windows が必要です。"
                "別途入手したゲームは「ゲーム」の「PC 版を探す」から開けます。")
    if "msix" in normalized and ("downloading msix" in normalized or "add-appxpackage" in normalized):
        return "MSIX を使うセットアップです。取得済みのファイルを直接開き、署名と対応形式を確認できます。"
    if "winetrust" in normalized or "signature verification failed" in normalized or "0x800b0109" in normalized:
        return "署名を確認できません。検証を無効にせず、配布元と証明書を確認してください。"
    if "open ebadf" in normalized and "node:" in normalized:
        return "Electron が出力先を開けません。Wine 11 の環境でアプリ本体の EXE を開いてください。"
    if "win_util.cc" in normalized and "0x7f" in normalized:
        return "この Windows API を使うには、新しい Wine が必要な場合があります。Wine 11 の環境を試してください。"
    if "bwrap:" in normalized:
        return ("アプリの起動に必要な bubblewrap が動作しませんでした。"
                "ログでアクセス権やユーザー名前空間に関するエラーを確認してください。")
    if "vkgetphysicaldevicesurfacecapabilities2khr" in normalized:
        return ("Vulkan の描画先を確認できませんでした。GPU ドライバーと、X11 または Xwayland で GLX が"
                "使えるかを確認してください。ゲーム用 DirectX をオフにして試すこともできます。")
    if any(t in normalized for t in ("vulkan driver", "vk_error_", "failed to create vulkan")):
        return "Vulkan の処理に失敗しました。GPU ドライバーとゲーム用 DirectX の設定を確認してください。"
    if "winegl_initopenglinfo" in normalized or "failed to load libegl" in normalized:
        return "OpenGL を初期化できませんでした。GPU ドライバーと OpenGL・EGL のライブラリを確認してください。"
    if "no adapters found" in normalized or "no suitable device" in normalized:
        return "アプリが使用できる機器を検出できませんでした。ログで対象の機器と必要なドライバーを確認してください。"
    if "wine32 is missing" in normalized or "wine32:i386" in normalized:
        return "32 bit アプリを実行するための Wine の部品が見つかりません。32 bit 対応の Wine を選んでください。"
    if "could not load kernel32.dll" in normalized:
        return "Wine が kernel32.dll を読み込めませんでした。使用中の Wine と実行環境の設定を確認してください。"
    if "nodrv_createwindow" in normalized:
        return "画面に接続できません。X11 または Xwayland のあるデスクトップで起動してください。"
    if "webview2" in normalized:
        return "WebView2 を必要とするアプリです。Wine では埋め込みブラウザーが動作しない場合があります。"
    if "wine mono is not installed" in normalized:
        return MONO_HINT
    if any(t in normalized for t in ("hostfxr.dll", "must install or update .net",
                                    "mscoree.dll", "0x80131700")):
        return ".NET が必要です。製品が指定する種類・版・ビット数を確認し、同じ環境に導入してください。"
    missing = re.search(r"(?i)import_dll Library ([\w.+-]{1,100}\.dll) .*?not found", output)
    if missing:
        dll = missing[1]
        if "ゲーム用 directx" in normalized and dll.lower().startswith(("d3d", "dxgi")):
            return (f"{dll} を読み込めません。ゲーム用 DirectX の追加前に起動したアプリがある場合は、"
                    "作業を保存してこの環境の全アプリを閉じ、再度起動してください。")
        if dll.lower().startswith(("vcruntime", "msvcp", "msvcr", "concrt")):
            return f"{dll} がありません。同じ環境に製品指定の Visual C++ 再頒布可能パッケージを導入してください。"
        return f"{dll} がありません。アプリの配布ファイル一式と、同じ環境に導入した依存ソフトを確認してください。"
    if "0xc000007b" in normalized or "status c000007b" in normalized:
        return "DLL または実行ファイルの形式が合いません。32 bit / 64 bit の組み合わせを確認してください。"
    if "0x80070070" in normalized or "no space left on device" in normalized:
        return "保存先の空き容量が不足しています。"
    if line_failed(path, code, fingerprint):
        return LINE_HINT
    if "no_signature" in normalized:
        return ("アプリがファイルの署名を確認できませんでした。Wine のシステムファイルを"
                "指定された場合は、アプリがこの環境に対応していない可能性があります。")
    if code == 255:
        message = "終了値 255 だけでは原因を特定できません。アプリに表示されたメッセージを確認してください。"
        if INSTALLER.search(Path(path).stem) and fingerprint != line_setup.FULL.sha256:
            message += "配布元が本体入りのインストーラーを提供している場合は、そちらも試せます。"
        return message
    return ""
