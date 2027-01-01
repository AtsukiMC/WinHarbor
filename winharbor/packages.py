"""Signed, full-trust Win32 payloads. No Windows package registration or UWP emulation."""

import base64
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import tempfile
import zipfile
import zlib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET

from . import components, protocols
from .apps import Applications
from .common import (
    Problem,
    _resolve,
    file_identity,
    inspect_file,
    label,
    private_dir,
    unprivileged,
)
from .environments import Environments
from .i18n import tr
from .jobs import Jobs

SUFFIXES = (".msix", ".appx", ".msixbundle", ".appxbundle")
PACKAGE_FOLDER = "WinHarbor Packages"
CLAUDE_MSIX = components.Source(
    "https://downloads.claude.ai/releases/win32/x64/19.9903.1/Claude-f254c3e77c997354f53c20415f7be138de1bcb8e.msix",
    334124432, "1c26aae7be4d923febf435c3cac2a4840eb3f76b621c547444b3496b945de6f1")
MAX_SIZE = 8 * 1024**3
MAX_ENTRIES = 24000
MAX_DEPTH = 40
MANIFEST = "AppxManifest.xml"
BLOCKS = "AppxBlockMap.xml"
SIGNATURE = "AppxSignature.p7x"
FOUNDATION = "{http://schemas.microsoft.com/appx/manifest/foundation/windows10}"
UAP3 = "{http://schemas.microsoft.com/appx/manifest/uap/windows10/3}"
BLOCK_NS = "{http://schemas.microsoft.com/appx/2010/blockmap}"
METADATA = {BLOCKS, SIGNATURE, "[Content_Types].xml", "[Content_Types].old", "AppxMetadata/CodeIntegrity.cat"}
UNSUPPORTED = tr("このパッケージには単独で動く Win32 アプリがありません。"
                 "UWP、Microsoft Store、Xbox ゲームの登録には Windows が必要です。")


@dataclass(frozen=True)
class Package:
    path: str
    identity: tuple
    name: str
    version: str
    arch: str
    executables: tuple[str, ...]
    expanded: int
    services: bool
    links: tuple[tuple[str, bool], ...] = ()

    @property
    def claude(self):
        return self.name == "Claude" and self.executables[0].casefold() == "app/claude.exe"


def _full_trust(app):
    behavior = app.get("{http://schemas.microsoft.com/appx/manifest/uap/windows10/10}RuntimeBehavior")
    return app.get("EntryPoint") == "Windows.FullTrustApplication" or behavior in ("win32App", "packagedClassicApp")


def _protocols(root, executable):
    """Accept only direct full-trust activations of the selected Win32 EXE."""
    links = {}
    applications = root.findall(f"./{FOUNDATION}Applications/{FOUNDATION}Application")
    selected = [app for app in applications
                if app.get("Executable", "").replace("\\", "/").casefold() == executable.casefold()]
    if len(selected) != 1 or not _full_trust(selected[0]):
        return ()
    for app in applications:
        for extension in app.findall(f"./{FOUNDATION}Extensions/{UAP3}Extension"):
            if extension.get("Category") != "windows.protocol":
                continue
            for protocol in extension.findall(UAP3 + "Protocol"):
                name = protocol.get("Name", "").lower()
                if not protocols.app_scheme(name):
                    continue
                # Never interpret arbitrary activation commands, delegate to
                # another EXE, or choose between conflicting declarations.
                args = protocol.get("Parameters")
                if (name in links or app is not selected[0] or len(extension) != 1
                        or set(extension.attrib) != {"Category"}
                        or set(protocol.attrib) != {"Name", "Parameters"}
                        or args not in ('"%1"', '-- "%1"')):
                    links[name] = None
                else:
                    links[name] = args.startswith("--")
    return tuple((name, separator) for name, separator in links.items() if separator is not None)


def _resource_hash(directory, name, info):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
        before = file_identity(os.fstat(stream.fileno()))
        if before != file_identity(info):
            raise Problem(tr("署名済みアプリのファイルが変更されています。"))
        digest = hashlib.file_digest(stream, "sha256").digest()
        if file_identity(os.fstat(stream.fileno())) != before:
            raise Problem(tr("署名済みアプリのファイルが変更されています。"))
        return digest


def payload_hash(folder):
    """Bind return links to the EXE, its libraries and all adjacent resources."""
    reason = tr("署名済みアプリのファイルが変更されています。")
    hashes = {}
    size = count = 0

    def visit(name, parent=None, relative="", depth=1):
        nonlocal size, count
        directory = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=parent)
        try:
            before = file_identity(os.fstat(directory))
            with os.scandir(directory) as entries:
                for entry in entries:
                    count += 1
                    # Include implicit directories in the bound, even empty ones.
                    if depth > MAX_DEPTH or count > MAX_ENTRIES * MAX_DEPTH:
                        raise Problem(reason)
                    path = relative + entry.name
                    info = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode):
                        visit(entry.name, directory, path + "/", depth + 1)
                        continue
                    size += info.st_size
                    if not stat.S_ISREG(info.st_mode) or len(hashes) >= MAX_ENTRIES or size > MAX_SIZE:
                        raise Problem(reason)
                    hashes[path] = _resource_hash(directory, entry.name, info)
            if file_identity(os.fstat(directory)) != before:
                raise Problem(reason)
        finally:
            os.close(directory)

    visit(folder)
    value = hashlib.sha256()
    for name, digest in sorted(hashes.items()):
        value.update(name.encode() + b"\0" + digest)
    return value.hexdigest()


@dataclass(frozen=True)
class PackageLinks:
    folder: Path
    options: dict[str, bool]
    fingerprint: str

    def verify(self):
        if payload_hash(self.folder) != self.fingerprint:
            raise Problem(tr("アプリのファイルが署名済みの内容と異なるため、ログインを中止しました。"))
        return self.fingerprint


def installed_links(store, app):
    """Only a verified import can supply protocol hints. Never read a loose manifest."""
    base = store.paths.prefix(app["environment"]) / "drive_c" / PACKAGE_FOLDER
    exe = Path(app["path"])
    if not exe.is_relative_to(base) or not exe.is_file() or exe.resolve() != exe:
        return None
    parts = exe.relative_to(base).parts
    if len(parts) < 2 or not re.fullmatch("[0-9a-f]{64}", parts[0]):
        return None
    with store.transaction() as db:
        raw = store.preference(db, "msix-links:" + parts[0])
    if not raw:
        return None
    try:
        metadata = json.loads(raw)
        if metadata["exe"] != "/".join(parts[1:]):
            return None
        links = metadata["links"]
        if (not isinstance(links, dict) or not links
                or not all(protocols.app_scheme(key) and type(value) is bool for key, value in links.items())
                or not re.fullmatch("[0-9a-f]{64}", metadata["hash"])):
            raise ValueError
        return PackageLinks(base / parts[0], links, metadata["hash"])
    except (KeyError, TypeError, ValueError) as exc:
        raise Problem(tr("アプリのリンク情報を確認できません。元のパッケージを再度追加してください。")) from exc


def _member(name):
    # ZIP names are URL encoded. Validate after decoding and reject ambiguous
    # Windows paths, even if the host filesystem would accept them.
    if (not name or len(name) > 1024 or not name.replace("　", " ").isprintable()
            or any(c in name for c in '<>:"\\|?*')):
        raise Problem(tr("パッケージ内のファイル名に使用できない文字があります。"))
    parts = name.split("/")
    if len(parts) > MAX_DEPTH or any(not p or p.endswith((".", " ")) or
                              re.fullmatch(r"(?i)(con|aux|prn|nul|com\d|lpt\d)(\..*)?", p) for p in parts):
        raise Problem(tr("パッケージ内のファイルパスが不正です。"))
    return name


def _index(archive):
    names = {}
    size = 0
    for item in archive.infolist():
        if item.orig_filename != item.filename or item.flag_bits & 1:
            raise Problem(tr("暗号化または不正なファイル名を含むパッケージです。"))
        name = unquote(item.filename, errors="strict")
        if item.is_dir():
            name = name[:-1]
        name = _member(name)
        key = name.casefold()
        mode = stat.S_IFMT(item.external_attr >> 16)
        if mode not in (0, stat.S_IFREG, stat.S_IFDIR) or key in names:
            raise Problem(tr("パッケージにリンク、特殊ファイル、または名前の重複があります。"))
        if item.compress_type not in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED):
            raise Problem(tr("このパッケージの圧縮形式は未対応です。"))
        size += item.file_size
        if size > MAX_SIZE:
            raise Problem(tr("展開サイズが上限の 8 GiB を超えています。"))
        names[key] = (name, item)
    return {name: item for name, item in names.values() if not item.is_dir()}


@contextmanager
def _archive(file):
    # App packagers can emit ZIP64 records even for a small archive. Check
    # both directories before allocating ZipInfo objects, including offsets.
    file.seek(0, 2)
    size = file.tell()
    if size < 22 or size > 4_294_967_295:
        raise Problem(tr("4 GiB 未満の単一の MSIX / AppX を指定してください。"))
    file.seek(-22, 2)
    magic, disk, start, n, total, length, pos, note = struct.unpack("<4s4H2IH", file.read(22))
    if magic != b"PK\x05\x06" or disk or start or n != total or note:
        raise Problem(tr("単一の MSIX / AppX パッケージを選択してください。"))
    end = size - 22
    if size >= 98:
        file.seek(-42, 2)
        marker, volume, offset, volumes = struct.unpack("<4sIQI", file.read(20))
        if marker == b"PK\x06\x07":
            end = size - 98
            file.seek(end)
            tag, data_len, _, _, disk, start, n64, total64, length64, pos64 = struct.unpack(
                "<4sQHHIIQQQQ", file.read(56))
            if (volume or volumes != 1 or offset != end or tag != b"PK\x06\x06" or data_len != 44
                    or disk or start or n64 != total64 or total not in (65535, total64)
                    or length not in (0xffffffff, length64) or pos not in (0xffffffff, pos64)):
                raise Problem(tr("ZIP64 の目録に矛盾があります。"))
            total, length, pos = total64, length64, pos64
    if total > MAX_ENTRIES or length > 8 * 1024**2 or length + pos != end:
        raise Problem(tr("パッケージの目録が破損しているか、対応上限を超えています。"))
    try:
        with zipfile.ZipFile(file) as archive:
            if len(archive.infolist()) != total or archive.start_dir != pos:
                raise Problem(tr("パッケージの目録が一致しません。"))
            yield archive, _index(archive)
    except (zipfile.BadZipFile, UnicodeError, ET.ParseError, EOFError, zlib.error, NotImplementedError) as exc:
        raise Problem(tr("パッケージの形式または内容が不正です（{0}）。", exc)) from exc


def _xml(archive, index, name, limit):
    item = index.get(name)
    if not item or not 0 < item.file_size <= limit:
        raise Problem(tr("{0} がないか、サイズが不正です。", name))
    raw = archive.read(item)
    if b"\0" in raw or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise Problem(tr("外部定義やエンティティを含まない UTF-8 の XML が必要です。"))
    return ET.fromstring(raw.decode("utf-8-sig"))


def _describe(path, identity, archive, index):
    if "AppxMetadata/AppxBundleManifest.xml" in index:
        raise Problem(tr("複数パッケージのバンドルは未対応です。単体の x64 / x86 MSIX または EXE を選んでください。"))
    root = _xml(archive, index, MANIFEST, 1024**2)
    if root.tag != FOUNDATION + "Package":
        raise Problem(UNSUPPORTED)
    identity_node = root.find("./{*}Identity")
    if identity_node is None:
        raise Problem(tr("パッケージの識別情報がありません。"))
    name = label(identity_node.get("Name", ""))
    version = identity_node.get("Version", "")
    if not re.fullmatch(r"[0-9]{1,5}(\.[0-9]{1,5}){3}", version):
        raise Problem(tr("パッケージのバージョンが不正です。"))
    arch = identity_node.get("ProcessorArchitecture", "neutral")
    if arch not in ("x86", "x64", "neutral"):
        raise Problem(tr("この CPU 用パッケージは未対応です。x64 / x86 版を使用してください。"))
    files = {k.casefold(): k for k in index}
    choices = []
    for app in root.findall("./{*}Applications/{*}Application"):
        if not _full_trust(app):
            continue
        exe = _member(app.get("Executable", "").replace("\\", "/")).casefold()
        if exe.endswith(".exe") and exe in files and files[exe] not in choices:
            choices.append(files[exe])
    if not choices:
        raise Problem(UNSUPPORTED)
    if SIGNATURE not in index or not 0 < index[SIGNATURE].file_size <= 4 * 1024**2:
        raise Problem(tr("MSIX 署名がないか不正です。署名済みの配布物を入手してください。"))
    services = any(el.get("Name") in ("localSystemServices", "packagedServices")
                   for el in root.findall("./{*}Capabilities/{*}Capability"))
    return Package(str(path), identity, name, version, arch, tuple(choices),
                   sum(i.file_size for i in index.values()), services, _protocols(root, choices[0]))


@contextmanager
def _source(filename, expected=None):
    path = _resolve(filename)
    if path.suffix.lower() not in SUFFIXES or not path.is_file():
        raise Problem(tr("ローカルの MSIX / AppX を選択してください。"))
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file:
        status = os.fstat(file.fileno())
        if not stat.S_ISREG(status.st_mode) or (expected and expected != file_identity(status)):
            raise Problem(tr("パッケージが変更されました。もう一度選択してください。"))
        yield file, file_identity(status)
        if file_identity(status) != file_identity(os.fstat(file.fileno())):
            raise Problem(tr("読み込み中にパッケージが変更されました。"))


def preview(filename):
    """Display hints only. Never use manifest text to choose a Linux command."""
    with _source(filename) as (file, identity), _archive(file) as (archive, index):
        return _describe(Path(filename).expanduser().resolve(), identity, archive, index)


def claude_executable(store, environment):
    """Return the single executable covered by the pinned Windows release."""
    return (store.paths.prefixes / environment / "drive_c" / PACKAGE_FOLDER
            / CLAUDE_MSIX.sha256 / "app" / "claude.exe")


def is_claude(store, app):
    """Recognise an app for the UI. Only the link handler verifies the installed payload."""
    return app["path"] == str(claude_executable(store, app["environment"]))


def registered_claude(store):
    """Find an existing registration of this build. This is never a trust decision."""
    for app in Applications(store).list():
        target = claude_executable(store, app["environment"])
        if app["path"] == str(target) and target.is_file() and target.resolve() == target:
            yield app


def local_claude(store):
    """Offer recovery only. The entire signed app tree is checked before registration."""
    known = {app["environment"] for app in registered_claude(store)}
    for env in Environments(store).list():
        if env["id"] in known or env["phase"] != "ready":
            continue
        path = claude_executable(store, env["id"])
        if path.is_file() and path.resolve() == path:
            yield env


def _verify(store, snapshot):
    ca = components.system_ca_bundle()
    return components.authenticode(store, snapshot, ca, ca, msix=True)


def _extract(file, package, destination, progress):
    """Verify the uncompressed blocks as well as the signed archive structure."""
    with _archive(file) as (archive, index):
        if _describe(package.path, package.identity, archive, index) != package:
            raise Problem(tr("確認時と異なるパッケージです。"))
        mapping = _xml(archive, index, BLOCKS, 16 * 1024**2)
        if (mapping.tag != BLOCK_NS + "BlockMap" or
                mapping.get("HashMethod") != "http://www.w3.org/2001/04/xmlenc#sha256"):
            raise Problem(tr("SHA-256 のブロック一覧が必要です。"))
        remaining = set(index) - METADATA
        unpacked, percent = 0, -1
        for item in mapping.findall(BLOCK_NS + "File"):
            name = _member(item.get("Name", "").replace("\\", "/"))
            if name not in remaining or str(index[name].file_size) != item.get("Size"):
                raise Problem(tr("ブロック一覧とファイル名またはサイズが一致しません。"))
            remaining.remove(name)
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with archive.open(index[name]) as source, target.open("xb") as out:
                for block in item.findall(BLOCK_NS + "Block"):
                    data = source.read(65536)
                    value = base64.b64encode(hashlib.sha256(data).digest()).decode("ascii")
                    if not data or value != block.get("Hash"):
                        raise Problem(tr("展開したファイルの SHA-256 が一致しません: {0}", name))
                    out.write(data)
                    unpacked += len(data)
                    current = unpacked * 100 // package.expanded
                    if current > percent:
                        percent = current
                        progress(tr("内容を照合して展開中… {0}%", percent))
                if source.read(1) or out.tell() != index[name].file_size:
                    raise Problem(tr("ブロックの数が一致しません。"))
        if remaining:
            raise Problem(tr("ブロック一覧にないファイルがあります。"))


def _snapshot(package, snapshot):
    sha = hashlib.sha256()
    with _source(package.path, package.identity) as (source, _), snapshot.open("xb") as out:
        while data := source.read(1024 * 1024):
            if out.tell() + len(data) > package.identity[2]:
                raise Problem(tr("パッケージのサイズが変わりました。"))
            sha.update(data)
            out.write(data)
        if out.tell() != package.identity[2]:
            raise Problem(tr("パッケージのサイズが変わりました。"))
    return sha.hexdigest()


def _matches(stage, existing):
    """Do not launch a previously unpacked, edited payload as a freshly verified one."""
    if existing.is_symlink() or not existing.is_dir():
        return False
    expected = set(stage.iterdir())
    with os.scandir(existing) as entries:
        for item in entries:
            source = stage / item.name
            if source not in expected or item.is_symlink():
                return False
            expected.remove(source)
            if source.is_dir():
                if not _matches(source, Path(item.path)):
                    return False
                continue
            if not item.is_file(follow_symlinks=False):
                return False
            fd = os.open(item.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as old, source.open("rb") as new:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode) or st.st_size != source.stat().st_size:
                    return False
                while chunk := new.read(1024 * 1024):
                    if old.read(len(chunk)) != chunk:
                        return False
    return not expected


def _publish(store, env, stage, relative, sha, name, args):
    environments = Environments(store)
    apps = Applications(store)
    try:
        with environments.gate(env["id"]), environments.lease(env["id"], shared=True):
            env = store.get("environments", env["id"])
            prefix = environments.prefix(env)
            if not prefix or env["phase"] != "ready":
                raise Problem(tr("使用する環境が変更されました。もう一度やり直してください。"))
            base = private_dir(prefix / "drive_c" / PACKAGE_FOLDER)
            dest = base / sha
            path = dest / relative
            if os.path.lexists(dest):
                # Never replace a payload or silently adopt a new executable.
                known = store.query("SELECT * FROM apps WHERE environment=? AND path=?", env["id"], str(path))
                if path.resolve() != path or not _matches(stage, dest):
                    raise Problem(tr("展開済みのファイルと署名済みの内容が一致しません。既存のファイルを保護して中止しました。"))
                if known:
                    return store.get("apps", known[0]["id"]), False
                return apps.add(inspect_file(path), env["id"], name=name, args=args), True
            stage.rename(dest)
            try:
                return apps.add(inspect_file(path), env["id"], name=name, args=args), True
            except Exception:
                # The caller owns this new staging directory. Leave other versions intact.
                if dest.is_dir() and not dest.is_symlink():
                    dest.rename(stage)
                raise
    except BlockingIOError as exc:
        raise Problem(tr("実行環境を準備しています。しばらくしてからやり直してください。")) from exc


def import_package(store, package, *, environment=None, progress=lambda message: None):
    """Verify first, then make a new, version-specific copy on the selected C: drive."""
    unprivileged()
    if shutil.disk_usage(store.paths.data).free < package.identity[2] + package.expanded + 64 * 1024**2:
        raise Problem(tr("MSIX の検査と展開に必要な空き容量がありません。"))
    environments = Environments(store)
    env = store.get("environments", environment) if environment else environments.standard()
    if not env and environments.defaults()["mode"] == "separate":
        raise Problem(tr("導入先の環境を指定してください。"))
    if env and env["arch"] == "win32" and package.arch == "x64":
        raise Problem(tr("64 bit パッケージには win64 の環境が必要です。"))
    with tempfile.TemporaryDirectory(dir=store.paths.data, prefix="package-") as temp:
        snapshot = Path(temp) / "input.msix"
        stage = Path(temp) / "app"
        stage.mkdir(mode=0o700)
        progress(tr("パッケージを確認中…"))
        sha = _snapshot(package, snapshot)
        progress(tr("署名と証明書を検証中…"))
        signer = _verify(store, snapshot)
        if package.claude and not signer.startswith(r"CN=Anthropic\, PBC,O=Anthropic\, PBC,"):
            raise Problem(tr("Claude の署名者が Anthropic, PBC と一致しません。"))
        with snapshot.open("rb") as file:
            _extract(file, package, stage, progress)
        relative = package.executables[0]
        info = inspect_file(stage / relative)
        if package.arch not in ("neutral", info.arch):
            raise Problem(tr("実行ファイルとパッケージの CPU 形式が一致しません。"))
        if env is None:
            env = environments.standard(create=True)
        if env["arch"] == "win32" and info.arch == "x64":
            raise Problem(tr("64 bit アプリには win64 の環境が必要です。"))
        if env["phase"] != "ready":
            progress(tr("実行環境を初期化中…"))
            jobs = Jobs(store)
            result = jobs.wait(jobs.submit(env), mode="session", timeout=600)
            if result["phase"] != "done":
                raise Problem(result["error"] or tr("環境の初期化に失敗しました。"))
        progress(tr("アプリを登録中…"))
        # This is package metadata, not a login grant. Another import of the
        # same archive can reuse it only after validating the complete tree.
        fingerprint = payload_hash(stage) if package.links else None
        args = ["--disable-gpu"] if package.claude and sha == CLAUDE_MSIX.sha256 else []
        app, added = _publish(store, env, stage, relative, sha, package.name, args)
        if fingerprint:
            hints = {"exe": relative, "links": dict(package.links), "hash": fingerprint}
            with store.transaction(write=True) as db:
                store.set_preference(db, "msix-links:" + sha, json.dumps(hints))
    return {**app, "publisher": signer, "sha256": sha, "version": package.version, "added": added}


def install_claude(store, *, environment=None, progress=lambda message: None):
    """Opt-in download of the tested, hash-pinned x64 build. Verify Authenticode as well."""
    unprivileged()
    if not components.installed(store, "signatures"):
        raise Problem(tr("先に component install signatures で署名検証を準備してください。"))
    if shutil.disk_usage(store.paths.data).free < 2 * 1024**3:
        raise Problem(tr("Claude の取得と展開には 2 GiB 以上の空き容量が必要です。"))
    with tempfile.TemporaryDirectory(dir=store.paths.data) as tmp:
        path = Path(tmp) / CLAUDE_MSIX.name
        components.fetch(CLAUDE_MSIX, path, lambda n: progress(tr("Claude を取得中… {0}%", n * 100 // CLAUDE_MSIX.size)))
        package = preview(path)
        if not package.claude:
            raise Problem(tr("Claude のパッケージ情報が一致しません。"))
        return import_package(store, package, environment=environment, progress=progress)
