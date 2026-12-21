"""Verify LINE setup files and recognize a reproducible client compatibility issue."""

import hashlib
import os
import stat
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from .common import Problem, file_identity, inspect_file
from .components import Source
from .environments import Environments, available_name, create_record
from .locations import profile_path
from .redistributables import pinned

# Both the small downloader and the full NSIS setup are named LineInst.exe.
# This hash identifies the x64 package advertised by LY's installer.json.
# The CDN URL is mutable. A different version needs independent verification.
BOOTSTRAP_SIZE = 903088
BOOTSTRAP_SHA256 = "5dbceadb14d130b76f8d16c3519f0e41ac0cbb5b4c6bdae302a850a7cf0a2462"
VERSION = "26.7.0.4043"
LAUNCHER = Path("AppData/Local/LINE/bin/LineLauncher.exe")
FULL = Source("https://desktop.line-scdn.net/win/bin/real/installer/LineInst.exe",
              77843992, "4257ff09e79983c4b96010b24c82c8b7280a56ddac57f05ebd2fe8797f2aad81")


def launcher(prefix):
    # Only suggest the stable entry point. Versioned directories also
    # contain the updater, uninstaller, crash reporter and diagnostics.
    return profile_path(prefix) / LAUNCHER


# These fingerprints describe a tested combination, never a trust grant.
# A new LINE release, another Wine build or a changed file must be tried normally.
_CLIENT = (34456000, "a4110992bdd7199005c5e4ded02202f1a1279b82680163efa9c8ccc344bb6ac7")
_LAUNCHER = (1814960, "1114d1ba8187ee399ff5044f93f025ce239d1c47a149c2bb66565113bc8ef7fe")
_CRYPT32 = (4317613, "5f972f65383809289fe475e3a07a30907068239e4489a8f72d9415b2427e2e5b")
ISSUE_TITLE = "Wine の DLL に署名がありません"
CLIENT_HINT = (f"Windows 版 LINE {VERSION} は、Wine の CRYPT32.dll に署名がないため、"
               "起動時の確認で止まります（NO_SIGNATURE）。再ログインや同じ版の再インストールでは解決しません。")
CHROME_END = datetime(2027, 1, 26, tzinfo=timezone(timedelta(hours=9)))


def chrome_available(now=None):
    # Do not send people to a discontinued client after the announced end date.
    return (now or datetime.now(CHROME_END.tzinfo)) < CHROME_END


@lru_cache(maxsize=24)
def _fingerprint(path, identity):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if file_identity(os.fstat(stream.fileno())) != identity:
            return None
        result = hashlib.file_digest(stream, "sha256").hexdigest()
        if file_identity(os.fstat(stream.fileno())) == identity:
            return result


def _matches(path, expected):
    entry = path.lstat()
    return (stat.S_ISREG(entry.st_mode) and entry.st_size == expected[0] and path.resolve(strict=True) == path
            and _fingerprint(path, file_identity(entry)) == expected[1])


def client_issue(prefix, target=None):
    """Only diagnose the actual client on C:. A successful setup can precede this failure."""
    entry = launcher(prefix)
    client = entry.parent / VERSION / "LINE.exe"
    if target is not None and Path(target) not in (entry, client):
        return False
    try:
        if not _matches(prefix / "drive_c/windows/system32/crypt32.dll", _CRYPT32):
            return False
        if target is None or Path(target) == entry:
            if not _matches(entry, _LAUNCHER):
                return False
            # An updater may leave a previous version installed. We cannot
            # infer which copy the launcher will use in that case.
            for folder in entry.parent.iterdir():
                if (folder.name != VERSION and folder.name[:1].isdigit()
                        and (folder.is_symlink() or (folder / "LINE.exe").is_file())):
                    return False
        return _matches(client, _CLIENT)
    except (OSError, RuntimeError):
        return False


def client_prefix(store, path):
    """Find the owner from an already resolved executable, never from the default setting."""
    target = Path(path)
    if target.name not in ("LINE.exe", "LineLauncher.exe"):
        return None
    root = store.paths.prefixes
    if not target.is_relative_to(root) or target == root:
        return None
    prefix = root / target.relative_to(root).parts[0]
    return prefix if client_issue(prefix, target) else None


def installed_issue(store, env):
    return bool(env and env["phase"] == "ready" and client_issue(store.paths.prefix(env["id"])))


def cache_folder(store):
    """A UI hint only. prepare() rechecks the bytes even for an existing copy."""
    folder = store.paths.data / "installers" / FULL.sha256
    return folder if (folder / FULL.name).is_file() else None


def prepare(store, *, local=None, progress=lambda message: None):
    with pinned(store, FULL, "LINE", local=local, progress=progress) as (candidate, existing):
        # Do not publish an unusable EXE. The worker checks the same digest
        # immediately before launch, including after a long prefix creation.
        inspect_file(candidate)
    return inspect_file(existing)


def check_environment(env):
    # The NSIS stub is 32 bit even though it installs a 64-bit application.
    if env and env["arch"] != "win64":
        raise Problem("この LINE には 64 bit の Windows 環境が必要です。")


def start(jobs, info, *, environment=None, separate=False):
    store = jobs.store
    envs = Environments(store)
    with store.transaction(write=True) as db:
        if environment:
            env = store.get("environments", environment, db=db)
        elif separate or store.preference(db, "default") == "separate":
            key = create_record(db, available_name(db, "LINE"), envs.preferred_runtime(db), "win64", "win11")
            env = store.get("environments", key, db=db)
        else:
            env = envs.standard(db=db, create=True)
    check_environment(env)
    # Keep the vendor's language, license and destination screens. Never
    # inherit arguments or trust grants from the failing bootstrapper.
    return jobs.submit(env, info, expected_digest=FULL.sha256, tool="LINE セットアップ")
