"""Prepare immutable public downloads. Only Discord installs or activates updates."""

import os
from pathlib import Path

from .common import Problem
from .components import Source, fetch, verify_file

# Discord served both builds during the same rollout. The selected installer
# stays unchanged. Its updater chooses the release, verifies it and installs it.
BASE = "https://stable.dl2.discordapp.net/distro/app/stable/win/x64"
CATALOG = {
    "1.0.9273": {
        "host": (121553800, "f0f26b0edf51a0d3f38b7401c4f102df06e145b2160458123abe2d22d5496285"),
        "discord_desktop_core": (482253, "65279354d5f0fd817974ee5a06fdcc8c9c29c957dffe573575f6c17ae1189575"),
        "discord_erlpack": (209523, "7af24fcdbbc628d1697d55f6849c29e4e2dfee488b7171d5fffd3f2dd1b891d7"),
        "discord_notifications": (20303, "ed2367e32cc9130b5fc76265b0bd563d02a44e8c59183a27b134f7348320f7c4"),
        "discord_spellcheck": (1509543, "2979da672fecb60f111fe4be7cd0a5824af2a3e2eb7dd83a5080adea8fed7cac"),
        "discord_utils": (1298848, "aa97bae3fd9a0d05992b49a6e7246ef43b9ccf156bf1a8f378753d0c10af213b"),
        "discord_voice": (14566575, "4c46bb420d358d32a6d5c2186cf1ffd934ed8942d3e6c53e225da18c90420407"),
    },
    "1.0.9274": {
        "host": (121559032, "be22ff36e3c4da3c4b281442de9ef4dc0e39091e19b54d871127faf7da90eaa0"),
        "discord_desktop_core": (482694, "ded1174ae975cbc80e6988979447095a61c22b3e167280c1b2da85a1a37d3d73"),
        "discord_erlpack": (209719, "46787b5851ee17943a357aeaef4bfd2932fc347a0cf51d22440f4feb66156779"),
        "discord_notifications": (20303, "ed2367e32cc9130b5fc76265b0bd563d02a44e8c59183a27b134f7348320f7c4"),
        "discord_spellcheck": (1509689, "cc86830421d9d21db9708a2b406a09b171266ffb96215db0589467aee4714e04"),
        "discord_utils": (1299511, "7fa9dac72fc762070db3b8be1b2c6f10271fa032a580251c5d9e452e7dddcd53"),
        "discord_voice": (14567657, "6cd7b9fdcd6a2bab5bd8b0f72dadfb81a2697a45ef4e0db358e427aa24c5e94c"),
    },
}


def downloads(version):
    if version not in CATALOG:
        raise Problem("この版の初回更新には未対応です。通常の追加をお試しください。")
    seen = set()
    for build, files in CATALOG.items():
        for name, (size, sha) in files.items():
            if sha in seen or (name == "host" and build == version):
                continue
            seen.add(sha)
            path = build if name == "host" else f"{build}/{name}/1"
            yield path, Source(f"{BASE}/{path}/full.distro", size, sha)


def description(version):
    size = sum(source.size for _, source in downloads(version))
    return (f"Discord 公式から更新用のファイルを取得します（{size / 1e6:.1f} MB）。"
            "どの更新を使うかは Discord が決めます。")


def stage(folder, version, local, progress):
    # Finish every download before touching the prefix. Only literal catalog
    # paths are allowed, never URLs from user input, the registry or app logs.
    files = list(downloads(version))
    total = sum(source.size for _, source in files)
    received = 0

    def report(size):
        progress(f"初回更新のファイルを準備中… {100 * (received + size) // total}%")

    for path, source in files:
        origin = Path(local) / path if local else None
        try:
            fetch(source, folder / source.sha256, report, origin)
        except Problem as exc:
            raise Problem(f"Discord の初回更新を準備できませんでした（{path}）。"
                          f"初回更新の準備をオフにして追加することもできます。\n{exc}") from exc
        received += source.size
    return [source.sha256 for _, source in files]


def publish(folder, root, digests):
    # Names are the official content digests. Do not overwrite an existing
    # object, touch incoming downloads or change the installer's database.
    cache = root / "download-app"
    if cache.resolve() != cache:
        raise Problem("Discord の更新先がリンクに変わりました。")
    cache.mkdir(mode=0o700, exist_ok=True)
    for sha in digests:
        target = cache / sha
        if os.path.lexists(target):
            verify_file(target, sha)
        else:
            source = folder / sha
            verify_file(source, sha)
            os.link(source, target, follow_symlinks=False)
            source.unlink()
