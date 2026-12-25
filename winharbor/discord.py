"""Install Discord's signed Windows client without changing the shared Windows environment."""

import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import components, discord_updates, wine_mono
from .apps import Applications
from .common import (
    FileInfo,
    Problem,
    digest,
    file_identity,
    inspect_file,
    locked,
    unprivileged,
)
from .diagnostics import DISCORD_SETUP
from .environments import Environments, available_name, create_record
from .jobs import Jobs
from .locations import profile_path
from .pe_resources import description


@dataclass(frozen=True)
class Release:
    version: str
    installer: str
    program: str
    archive: str
    updater: str

    def verify(self, folder):
        if folder.name != "app-" + self.version:
            raise Problem("確認したセットアップと Discord 本体の版が一致しません。")
        components.verify_file(folder / "Discord.exe", self.program)
        components.verify_file(folder / "resources/app.asar", self.archive)
        components.verify_file(folder / "updater.node", self.updater)


# Official x64 releases verified against Discord Inc.'s Authenticode signature.
# Other releases require live certificate checks on both setup and client.
RELEASES = (
    Release("1.0.9273",
            "c3cc0f95105efd8698425d7d92ced95d7ae0a1d9a55ce443d36fb9d776e1afe0",
            "1b25f2fd635a6225b54af55b1702f6c30fca12528b1565fde897c3b69760ccf3",
            "4c1a333c1e22b89e75691a1bf94a7fa1940573142e4758d232515d3c64964cb5",
            "5d5ccea7402c206a71d3dbf94bed41c65d25131eef8479dc106f1ce127321bc5"),
    Release("1.0.9274",
            "8cd197b8fdc0620dbf7aa15484bdd68f63536bce7ce6e290e301742de47bcb1e",
            "b8898c405050172729c18eb018594a9776e315fb2f829959cc407248f5c8c15d",
            "f96aafcc4c42b69ab0eed5d27c997817154661e5be9c6e7e31ac069559e48167",
            "f5929d08cb09dae57096c025b7b9233a2baba490165970edd09e56d0e7b4e8e3"),
)
VERSION_FOLDER = re.compile(r"app-(\d+\.\d+\.\d+)")
PHOENIX_FOLDER = re.compile(r"phoenix-[0-9]+\.[0-9]+\.[0-9]+")
WINDOW_KEY = r"Software\Wine\AppDefaults\Discord.exe\X11 Driver"
PREFERENCE = "discord-environment"


def directory(prefix):
    return profile_path(prefix) / "AppData/Local/Discord"


def is_client(prefix, path):
    """Path hint only. Never use a name or a version to authorize execution or stop."""
    path = Path(path)
    return (path.name == "Discord.exe" and VERSION_FOLDER.fullmatch(path.parent.name) is not None
            and path.parent.parent == directory(prefix))


def clients(prefix, *, include_phoenix=False):
    """Limit discovery to the versioned client, excluding both updaters."""
    root = directory(prefix)
    if not root.is_dir() or root.resolve() != root:
        return
    for index, folder in enumerate(root.iterdir()):
        if index >= 512:
            raise Problem("Discord のフォルダーに多数のファイルがあります。インストール先を確認してください。")
        if folder.is_symlink():
            continue
        if not VERSION_FOLDER.fullmatch(folder.name) and not (
                include_phoenix and PHOENIX_FOLDER.fullmatch(folder.name)):
            continue
        path = folder / "Discord.exe"
        if path.is_file() and path.resolve() == path:
            yield path


def discover_clients(prefix):
    # Phoenix has its own executable. Offer it for explicit registration,
    # never substitute it for a previously approved desktop shortcut.
    yield from clients(prefix, include_phoenix=True)


def prepare_window(store, session, info, output):
    """Let Electron draw its own caption before Wine calculates the client area."""
    prefix = session.prefix
    if not is_client(prefix, info.path):
        return
    with store.transaction() as db:
        if store.preference(db, PREFERENCE) != prefix.name:
            return
    # Respect explicit settings (including Decorated=Y) and avoid starting
    # reg.exe on every launch. Do not force replacement of a live value.
    section = "[" + WINDOW_KEY.replace("\\", "\\\\").casefold() + "]"
    match = False
    with (prefix / "user.reg").open(encoding="utf-8", errors="replace") as source:
        for line in source:
            if line.startswith("["):
                match = line.casefold().startswith(section)
            elif match and line.casefold().startswith('"decorated"='):
                return
    command = session._helper("reg", "add", "HKCU\\" + WINDOW_KEY, "/v", "Decorated", "/d", "N")
    try:
        session._setup(command, output)
    except Problem as exc:
        print(f"[WinHarbor] Discord のタイトルバー設定を変更できませんでした: {exc}", flush=True)


def first_run(store, prefix, info):
    # Squirrel normally adds this flag itself. A silent installation defers
    # the first launch to us. Discord moves its own installer.db to the root
    # on that launch. Never create or edit the updater's database ourselves.
    path = Path(info.path)
    if not is_client(prefix, path):
        return False
    with store.transaction() as db:
        if store.preference(db, PREFERENCE) != prefix.name:
            return False
    source = path.parent / "installer.db"
    return (source.is_file() and source.resolve() == source
            and not os.path.lexists(path.parent.parent / "installer.db"))


def _managed(db):
    return db.execute("SELECT id FROM environments WHERE archived=0 AND id="
                      "(SELECT value FROM preferences WHERE key=?)", (PREFERENCE,)).fetchone()


def registered(store):
    with store.transaction() as db:
        current = _managed(db)
        if current:
            prefix = store.paths.prefix(current[0])
            for row in db.execute("SELECT id,path FROM apps WHERE environment=?", (current[0],)):
                if is_client(prefix, row["path"]) and Path(row["path"]).is_file():
                    return store.get("apps", row["id"], db=db)
    return None


@dataclass(frozen=True)
class Plan:
    source: FileInfo
    sha256: str
    runtime: str | None
    downloads: tuple[str, ...]
    release: Release | None


def plan(store, info):
    unprivileged()
    if info.kind != "exe" or not DISCORD_SETUP.fullmatch(Path(info.path).stem):
        raise Problem("Discord 公式の Windows 版 DiscordSetup.exe を選んでください。")
    if info.identity[2] > 512 * 1024**2:
        raise Problem("このサイズの Discord セットアップには対応していません。")
    sha = digest(info)
    downloads = []
    release = next((item for item in RELEASES if item.installer == sha), None)
    if not release:
        if description(info.path) != "Discord - https://discord.com/":
            raise Problem("Discord 公式のセットアップを確認できません。ファイル名だけでは判定できません。")
        if not components.installed(store, "signatures"):
            downloads.append("signatures")
    envs = Environments(store)
    with store.transaction() as db:
        current = _managed(db)
        runtime = (store.get("environments", current[0], db=db)["runtime"]
                   if current else envs.preferred_runtime(db))
    try:
        ready = envs.wine({"runtime": runtime}).version == "11.0"
    except (OSError, Problem):
        if current:
            raise
        ready = False
    if not ready:
        if current:
            raise Problem("Discord 専用の環境で Wine 11.0 を確認できません。ランタイムを確認してください。")
        runtime = None
        if not components.installed(store, "wine"):
            downloads.append("wine")
    for key in downloads:
        components.check_platform(key)
    return Plan(info, sha, runtime, tuple(downloads), release)


def _verify_publisher(store, path):
    ca = components.system_ca_bundle()
    signer = components.authenticode(store, path, ca, ca, msix=False)
    if not signer.startswith("CN=Discord Inc.,O=Discord Inc.,"):
        raise Problem("Discord Inc. の署名を確認できないため、中止しました。")


def _environment(store, runtime):
    # Reserve by ID, not name. Never adopt a user's similarly named prefix.
    with store.transaction(write=True) as db:
        current = _managed(db)
        if current:
            key = current[0]
        else:
            key = create_record(db, available_name(db, "Discord"), runtime, "win64", "win11")
            store.set_preference(db, PREFERENCE, key)
        env = store.get("environments", key, db=db)
        if env["runtime"] != runtime or env["arch"] != "win64":
            raise Problem("専用の環境が変更されました。もう一度開いてください。")
        return env


def _wait(jobs, key):
    result = jobs.wait(key, mode="session", timeout=600)
    if result["phase"] != "done" or result["code"] != 0:
        raise Problem(result["error"] or "インストールが完了しませんでした。実行状況でログを確認してください。")


def _prepare(store, env, jobs, local, progress):
    item = wine_mono.select(store, env)
    if item != wine_mono.release("11.0"):
        raise Problem("Windows 版 Discord の準備には Wine 11.0 が必要です。")
    envs = Environments(store)
    with envs.maintenance(env["id"]) as (current, prefix):
        if prefix and wine_mono.installed(prefix, item):
            return
        if prefix is None:
            # Let Squirrel write its Windows shortcut inside the private
            # prefix, even if the Linux desktop already has Discord.lnk.
            prefix = envs.prefix(current, create=True)
            (profile_path(prefix) / "Desktop").mkdir(mode=0o700, parents=True)
    info = wine_mono.prepare(store, env, item, local=local, progress=progress)
    progress("Discord が使う部品を追加中…")
    _wait(jobs, wine_mono.start(jobs, env, item, info))


def before_setup(session, output):
    """Run inside the worker's exclusive prefix lease, immediately before Setup."""
    session.wait_server(timeout=1)
    root = directory(session.prefix)
    if root.resolve() != root or os.path.lexists(root):
        raise Problem("Discord のファイルが残っています。上書きせずに中止しました。")
    profile = profile_path(session.prefix)
    # The publisher directory is spelled "Discord Inc." on Windows.
    # Win32 trims the trailing dot, while Mono can fail to create it.
    menu = profile / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Discord Inc"
    desktop = profile / "Desktop"
    for folder in (desktop, menu):
        if folder.resolve() != folder or os.path.lexists(folder / "Discord.lnk"):
            raise Problem("既存のショートカットを保護するため、中止しました。")
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    session.prepare_squirrel(output)


def _client(store, prefix, setup):
    root = directory(prefix)
    if root.resolve() != root or not root.is_dir():
        raise Problem("Discord のインストール先が見つかりません。実行状況でログを確認してください。")
    candidates = list(clients(prefix))
    if len(candidates) != 1:
        raise Problem("Discord の本体を特定できません。インストール先を確認してください。")
    folder = candidates[0].parent
    if setup.release:
        setup.release.verify(folder)
    else:
        for name in ("resources/app.asar", "updater.node"):
            path = folder / name
            if not path.is_file() or path.resolve() != path:
                raise Problem("Discord の構成ファイルが不足しているか、リンクに変わりました。")
        _verify_publisher(store, folder / "Discord.exe")
    info = inspect_file(folder / "Discord.exe")
    if info.arch != "x64":
        raise Problem("Windows 版 Discord の 64 bit 用インストーラーを選んでください。")
    return info


def _snapshot(store, setup, snapshot, local, progress):
    # Keep the installer away from adjacent DLLs in Downloads. The worker
    # rechecks both file identity and digest before executing this copy.
    progress("セットアップを確認中…")
    source = setup.source
    if inspect_file(source.path) != source:
        raise Problem("ファイルが変更されました。もう一度開いてください。")
    fd = os.open(source.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as src, snapshot.open("xb") as dest:
        if file_identity(os.fstat(fd)) != source.identity:
            raise Problem("セットアップが変更されました。もう一度開いてください。")
        remaining = source.identity[2]
        while remaining and (data := src.read(min(remaining, 1024 * 1024))):
            dest.write(data)
            remaining -= len(data)
    components.verify_file(snapshot, setup.sha256)
    if "signatures" in setup.downloads:
        components.install(store, "signatures", local=local, progress=progress)
    if not setup.release:
        progress("Discord Inc. の署名を確認中…")
        _verify_publisher(store, snapshot)


def _install(store, setup, folder, local, progress, with_updates):
    snapshot = folder / "DiscordSetup.exe"
    if with_updates and not setup.release:
        raise Problem("この版の初回更新には未対応です。通常の追加をお試しください。")
    _snapshot(store, setup, snapshot, local, progress)
    updates = discord_updates.stage(folder, setup.release.version, local, progress) if with_updates else []
    if "wine" in setup.downloads:
        components.install(store, "wine", local=local, progress=progress)
    runtime = setup.runtime or components.register_wine(store)["id"]
    env = _environment(store, runtime)
    jobs = Jobs(store)
    _prepare(store, env, jobs, local, progress)
    # Registration can be removed without deleting the Windows installation.
    # Recover only a known build after its successful, recorded installation.
    root = directory(store.paths.prefix(env["id"]))
    recovery = (setup.release and os.path.lexists(root) and store.query(
        "SELECT 1 FROM jobs WHERE environment=? AND kind='exe' AND fingerprint=? "
        "AND phase='done' AND code=0 LIMIT 1", env["id"], setup.sha256))
    if not recovery:
        progress("Windows 版 Discord をインストール中…")
        _wait(jobs, jobs.submit(env, inspect_file(snapshot), extra=["--silent"], discord_setup=True,
                                expected_digest=setup.sha256))
    progress("Discord 本体を確認中…")
    with Environments(store).maintenance(env["id"]) as (_, prefix):
        client = _client(store, prefix, setup)
        if updates and not (root / "installer.db").exists():
            discord_updates.publish(folder, root, updates)
        return Applications(store).add(client, env["id"], name="Discord", args=["--disable-gpu"])


def install(store, setup, *, local=None, with_updates=False, progress=lambda message: None):
    unprivileged()
    try:
        with locked(store.paths.locks / "discord-setup.lock"):
            if registered(store):
                raise Problem("Windows 版 Discord は追加済みです。アプリ一覧から起動してください。")
            with tempfile.TemporaryDirectory(dir=store.paths.data) as folder:
                return _install(store, setup, Path(folder), local, progress, with_updates)
    except BlockingIOError as exc:
        raise Problem("別の画面で Discord を準備中です。完了までお待ちください。") from exc
