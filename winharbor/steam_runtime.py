"""Steam Runtime preflight and opt-in installation of the user Flatpak.

Ubuntu can grant user namespaces to packaged launchers but refuse the same
operation from a relocated script. Test the actual launch context. Never
change kernel policy, ask for root or run a game as a probe.
"""

import base64
import hashlib
import os
import platform
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.request import build_opener

from .common import Problem, locked, unprivileged, xdg
from .components import SecureRedirect
from .wine import _host

FLATPAK = "/usr/bin/flatpak"
STEAM_ID = "com.valvesoftware.Steam"
FLATHUB = "https://dl.flathub.org/repo/"
REMOTE = "winharbor-steam"
# SHA-256 of the binary public key in Flathub's official .flatpakrepo.
# The signed OSTree commits, including the runtime, are verified by Flatpak.
KEY_SHA256 = "8bdc20abc4e19c0796460beb5bfe0e7aa4138716999e19c6f2dbdd78cc41aeaa"


class NeedsFlatpak(Problem):
    """Offer installation only when the relocated Steam client cannot work."""


def _env():
    env = _host()
    env.pop("WINEDEBUG")
    env.pop("WINEDLLOVERRIDES")
    env.update(PATH="/usr/bin:/bin", LC_ALL="C")
    return env


def _run(argv, *, timeout):
    unprivileged()
    return subprocess.run(argv, env=_env(), cwd=Path.home(), stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=timeout, check=False)


def require_namespaces():
    """Check uid mapping too. The sysctl and unshare alone can give false positives."""
    try:
        result = _run(["/usr/bin/bwrap", "--ro-bind", "/", "/", "--", "/usr/bin/true"], timeout=6)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise NeedsFlatpak("Steam の実行環境を確認できません。Flatpak 版 Steam をお試しください。") from exc
    if result.returncode:
        raise NeedsFlatpak("この PC では現在の Steam がゲーム用のプロセスを作れません。"
                           "「ゲーム」で Flatpak 版 Steam を追加してください。")


def flatpak_command(app_id=STEAM_ID):
    if not os.access(FLATPAK, os.X_OK):
        return None
    for scope, root in (("--user", xdg("XDG_DATA_HOME", ".local/share") / "flatpak"),
                        ("--system", Path("/var/lib/flatpak"))):
        if (root / "app" / app_id / "current/active").is_dir():
            return [FLATPAK, "run", scope, app_id]
    return None


def check_flatpak(command):
    # A successful 'flatpak run true' is insufficient. Proton needs the
    # desktop portal to be able to create a second sandbox for the game.
    probe = [*command[:-1], "--unshare=network", "--nofilesystem=host", "--nosocket=x11",
             "--nosocket=wayland", "--command=/usr/bin/flatpak-spawn", STEAM_ID,
             "--sandbox", "--no-network", "/usr/bin/true"]
    try:
        result = _run(probe, timeout=18)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Problem("Steam の起動確認に失敗しました。デスクトップにログインしてお試しください。") from exc
    if result.returncode:
        if b"not installed" in result.stderr:
            raise Problem("Steam または必要な部品が見つかりません。ソフトウェア管理で Steam を更新してください。")
        raise Problem("Flatpak からゲーム用のプロセスを作れません。ログインし直して、"
                      "Flatpak とデスクトップのポータルが動作しているか確認してください。")


def _flathub_key():
    """Do not import repository options or trust a replacement signing key."""
    try:
        with build_opener(SecureRedirect()).open(FLATHUB + "flathub.flatpakrepo", timeout=20) as stream:
            record = stream.read(65537)
        keys = re.findall(rb"(?m)^GPGKey=(\S+)\s*$", record)
        key = base64.b64decode(keys[0], validate=True) if len(keys) == 1 and len(record) <= 65536 else b""
    except (OSError, ValueError) as exc:
        raise Problem("Flathub の署名鍵を取得できません。通信を確認してください。") from exc
    if hashlib.sha256(key).hexdigest() != KEY_SHA256:
        raise Problem("Flathub の署名鍵が一致しません。Steam の追加を中止しました。")
    return key


def _flatpak(*args, timeout=30):
    try:
        result = _run([FLATPAK, *args], timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Problem("Flatpak の処理を完了できませんでした。ネットワークと空き容量を確認してください。") from exc
    if result.returncode:
        message = "Flatpak で Steam を追加できませんでした。"
        if b"space" in result.stderr.lower():
            message += "ディスクの空き容量を確認してください。"
        elif any(word in result.stderr.lower() for word in (b"signature", b"gpg", b"public key")):
            message += "配布元の署名を確認できません。"
        else:
            message += "通信と Flathub の設定を確認してください。"
        raise Problem(message)
    return result.stdout.decode("utf-8", errors="replace")


def _remote():
    entries = _flatpak("remotes", "--user", "--show-disabled", "--columns=name,url,options")
    names = {}
    for line in entries.splitlines():
        fields = line.split("\t")
        if len(fields) >= 2:
            flags = {item.strip() for item in fields[2].split(",")} if len(fields) > 2 else set()
            names[fields[0]] = fields[1].rstrip("/"), flags
    for name in ("flathub", REMOTE):
        if name in names:
            url, flags = names[name]
            if url == FLATHUB.rstrip("/") and not flags.intersection({"disabled", "no-gpg-verify"}):
                return name
    if REMOTE in names:
        raise Problem("同じ名前の配布元が既にあります。既存の設定を保護するため追加を中止しました。")
    # Flatpak 1.14 can consume stdin before GPGME reads --gpg-import=-.
    with tempfile.NamedTemporaryFile(suffix=".gpg") as key:
        key.write(_flathub_key())
        key.flush()
        _flatpak("remote-add", "--user", "--no-enumerate", "--gpg-import=" + key.name,
                 REMOTE, FLATHUB, timeout=90)
    return REMOTE


def install(store, progress):
    """Only called by an explicit installation request. Never start the client here."""
    unprivileged()
    if platform.machine() != "x86_64" or not os.access(FLATPAK, os.X_OK):
        raise Problem("この方法には x86_64 版 Linux と Flatpak が必要です。"
                      "ソフトウェア管理から Steam for Linux をインストールすることもできます。")
    try:
        with locked(store.paths.data / "steam-flatpak.lock"):
            command = flatpak_command()
            if not command:
                progress("Steam の配布元を確認中…")
                remote = _remote()
                progress("Steam とゲームに必要な部品を追加中… 数分かかることがあります。")
                _flatpak("install", "--user", "--assumeyes", "--noninteractive", remote,
                         f"app/{STEAM_ID}/x86_64/stable", timeout=1800)
                command = flatpak_command()
                if not command:
                    raise Problem("追加した Steam を確認できませんでした。")
            progress("Steam でゲームを起動する準備ができたか確認中…")
            check_flatpak(command)
            return {"name": "Steam (Flatpak)", "phase": "起動前の確認に成功しました"}
    except BlockingIOError as exc:
        raise Problem("ほかの画面で Steam を準備しています。しばらくお待ちください。") from exc
