"""Opt-in updates from the official GitHub release, always installed per user."""

import hashlib
import json
import os
import platform
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import VERSION, desktop
from .common import Problem, unprivileged

REPOSITORY = "AtsukiMC/WinHarbor"
GH = "/usr/bin/gh"
MAX_SIZE = 16 * 1024 * 1024
ACCESS = "GitHub の更新を確認できません。接続と、GitHub CLI でログインしたアカウントの閲覧権限を確認してください。"


@dataclass(frozen=True)
class Release:
    version: str
    asset_id: int
    size: int
    sha256: str


def _version(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}", value):
        raise Problem("更新のバージョン番号を確認できません。")
    return tuple(map(int, value.split(".")))


def select(metadata):
    if not isinstance(metadata, dict) or metadata.get("draft") is not False or metadata.get("prerelease") is not False:
        raise Problem("正式版のリリース情報を確認できません。")
    tag = metadata.get("tag_name")
    if not isinstance(tag, str) or not tag.startswith("v"):
        raise Problem("更新のタグを確認できません。")
    version = tag[1:]
    if _version(version) <= _version(VERSION):
        return None
    name = f"WinHarbor-{version}-linux-{platform.machine()}"
    assets = metadata.get("assets")
    matches = [a for a in assets if isinstance(a, dict) and a.get("name") == name] if isinstance(assets, list) else []
    if len(matches) != 1:
        raise Problem("この PC に対応する更新ファイルが見つかりません。")
    asset, = matches
    key, size, digest = asset.get("id"), asset.get("size"), asset.get("digest")
    if (asset.get("state") != "uploaded" or type(key) is not int or key <= 0
            or type(size) is not int or not 0 < size <= MAX_SIZE or not isinstance(digest, str)
            or not re.fullmatch(r"sha256:[a-f0-9]{64}", digest)):
        raise Problem("更新ファイルの検証情報が不完全です。")
    return Release(version, key, size, digest[7:])


def _github(endpoint, *, limit, binary=False):
    # gh owns the credentials. Do not pass them to the UI or use a release-provided URL.
    accept = "application/octet-stream" if binary else "application/vnd.github+json"
    command = [GH, "api", "--hostname", "github.com", f"repos/{REPOSITORY}/releases/{endpoint}",
               "-H", "Accept: " + accept]
    env = {k: os.environ[k] for k in ("HOME", "XDG_CONFIG_HOME", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR",
                                    "HTTPS_PROXY", "NO_PROXY") if k in os.environ}
    env.update(PATH="/usr/bin:/bin", GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1")
    try:
        with tempfile.TemporaryFile() as output:
            subprocess.run(command, env=env, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
                           cwd=Path.home(), timeout=90 if binary else 20, check=True)
            output.seek(0)
            data = output.read(limit + 1)
    except FileNotFoundError as exc:
        raise Problem("非公開版の更新には GitHub CLI が必要です。gh auth login でログインしてください。") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise Problem(ACCESS) from exc
    if len(data) > limit:
        raise Problem("更新ファイルのサイズが上限を超えています。")
    return data


def latest():
    unprivileged()
    try:
        return select(json.loads(_github("latest", limit=1024 * 1024)))
    except (ValueError, RecursionError) as exc:
        raise Problem("GitHub の応答を読み取れませんでした。") from exc


def apply(release, jobs):
    unprivileged()
    if jobs.list(active=True):
        raise Problem("WinHarbor から起動したアプリを閉じてから更新してください。")
    program = desktop.destinations()["program"]
    original = program.read_bytes() if program.is_file() else None
    if latest() != release:
        raise Problem("配布内容が変わりました。もう一度更新を確認してください。")
    data = _github(f"assets/{release.asset_id}", limit=release.size, binary=True)
    if len(data) != release.size or hashlib.sha256(data).hexdigest() != release.sha256:
        raise Problem("更新ファイルが GitHub の検証情報と一致しないため中止しました。")
    with tempfile.TemporaryDirectory(prefix="winharbor-update-") as folder:
        path = Path(folder) / "winharbor"
        path.write_bytes(data)
        command = ["/usr/bin/python3", "-I", str(path)]
        try:
            version = subprocess.check_output([*command, "--version"], timeout=10, stderr=subprocess.DEVNULL)
            if version.strip() != f"WinHarbor {release.version}".encode():
                raise Problem("更新ファイルのバージョンが一致しません。")
            if jobs.list(active=True) or (program.read_bytes() if program.is_file() else None) != original:
                raise Problem("使用状況が変わりました。アプリを閉じて更新をやり直してください。")
            # Reuse the receipt checks, association preservation and rollback of install.
            subprocess.run([*command, "install"], check=True, capture_output=True, timeout=90)
        except (OSError, subprocess.SubprocessError) as exc:
            raise Problem("更新を完了できませんでした。起動中のアプリとブラウザー連携を確認してください。") from exc
