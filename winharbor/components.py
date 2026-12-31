"""Opt-in, hash-pinned user installations. Never run a package's system installer."""

import hashlib
import os
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import VERSION
from .common import Problem, locked, private_dir, unprivileged
from .i18n import mark, tr, translate_marked
from .wine import Wine


@dataclass(frozen=True)
class Source:
    url: str
    size: int
    sha256: str

    def request(self, method="GET"):
        # Use the same client identity for preflight checks and real downloads.
        return Request(self.url, method=method, headers={
            "User-Agent": f"WinHarbor/{VERSION} (+https://github.com/AtsukiMC/WinHarbor)",
        })

    @property
    def name(self):
        return self.url.rsplit("/", 1)[1]


@dataclass(frozen=True)
class Component:
    title: str
    directory: str
    entry: str
    sources: tuple[Source, ...]
    space_mb: int

    @property
    def display_title(self):
        return translate_marked(self.title)

    @property
    def size(self):
        return sum(f.size for f in self.sources)


_WINE = "https://dl.winehq.org/wine-builds/ubuntu/pool/main/w/wine/"
_RELEASE = "https://github.com/"
_POOL = "https://archive.ubuntu.com/ubuntu/pool/"
_UBUNTU = _POOL + "main/"
STEAM = "https://repo.steampowered.com/steam/"
IPA = "https://archive.ubuntu.com/ubuntu/pool/universe/f/fonts-ipafont/"
CUDA_HASH = "b8f55b5dd9540394821311ec6436bde56fba32021d3d3f821c65ac26483bf10a"
NVAPI_HASH = "28c82bc5333abc50aad879b0a935b9eb2f36df5795376103f9e9241afbc568f8"
WINEHQ = Component(mark("Wine 11.0（Ubuntu 24.04）"), "wine-11-noble", "opt/wine-stable/bin/wine", (
    Source(_WINE + "wine-stable_11.0.0.0~noble-1_amd64.deb", 2917734,
           "04e7b4b995262c734019099d93277d8f219f7d180ebb65b5ccb3df7f97be1078"),
    Source(_WINE + "wine-stable-amd64_11.0.0.0~noble-1_amd64.deb", 122823532,
           "6cb835e2171b5572b17f1c06729735c2c7e40178239d7fa6c29ef14bd9b40d16"),
    Source(_WINE + "wine-stable-i386_11.0.0.0~noble-1_i386.deb", 115573794,
           "b322b50f9e8bd59687840d9a7bad10d70b12ef9bdb873298e858ff93a6205e56"),
), 2050)
WOW64 = Component(mark("Wine 11.0（Kron4ek 版）"), "wine-11-kron4ek-wow64", "wine-11.0-amd64-wow64/bin/wine", (
    Source(_RELEASE + "Kron4ek/Wine-Builds/releases/download/11.0/wine-11.0-amd64-wow64.tar.xz",
           73144724, "39574efa1132c3ca0d5c77dd2eddbe4a49cca0d6cc2c290ff4924493a1c40314"),
), 950)


def _noble():
    try:
        host = platform.freedesktop_os_release()
    except OSError:
        return False
    return host.get("ID") == "ubuntu" and host.get("VERSION_ID") == "24.04"


def wine_package():
    # Freeze the choice for the lifetime of the process: the download must
    # match the provider and size shown to the user before confirmation.
    if _noble() and Path("/lib/ld-linux.so.2").is_file() and Path("/usr/bin/dpkg-deb").is_file():
        return WINEHQ
    return WOW64


def wine_provider():
    return "WineHQ" if CATALOG["wine"] is WINEHQ else "Kron4ek"


CATALOG = {
    "noto": Component(mark("日本語フォント（Noto CJK）"), "noto-cjk-20230817",
                      "usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", (
        Source(_UBUNTU + "f/fonts-noto-cjk/fonts-noto-cjk_20230817+repack1-3_all.deb", 61229778,
               "7d64b985f6fe128c99eae5610d5c047338e572bdcfb2bb09736be01b824a7f6c"),
    ), 200),
    "fonts": Component(mark("日本語フォント（IPA）"), "ipa-00303", "usr/share/fonts/opentype/ipafont-gothic/ipag.ttf", (
        Source(IPA + "fonts-ipafont-gothic_00303-21ubuntu1_all.deb", 3513360,
               "71e63f0f88cca672fbb24ed27873d799d8c37233f001aa0bbcdc2f303b1b98a2"),
        Source(IPA + "fonts-ipafont-mincho_00303-21ubuntu1_all.deb", 4723808,
               "2b7fb094cc527b0283d7cebc077a25e629a09133da3e71b5fd709d286e4c7b76"),
    ), 60),
    "wine": wine_package(),
    "signatures": Component(mark("署名検証（osslsigncode 2.16）"), "signatures-2.16",
                            "osslsigncode-2.16-linux-amd64/osslsigncode", (
        Source(_RELEASE + "mtrojnar/osslsigncode/releases/download/2.16/osslsigncode-2.16-linux-amd64.tar.gz",
               2335287, "109c711ac07fc2ce1e3756d6247d92bbf23e55c4aa809a4b34cca3c4f2913fc6"),
    ), 16),
    "steam": Component("Steam for Linux", "steam-1.0.0.87", "usr/lib/steam/bin_steam.sh", (
        Source(STEAM + "pool/steam/s/steam/steam-launcher_1.0.0.87_amd64.deb", 20379390,
               "765aba9a0ed339a50226ceb614fcc9879a991ba184098bc8de920efb12c714a4"),
    ), 80),
    "vulkan": Component(mark("GPU の確認（vulkaninfo）"), "vulkan-tools-noble", "usr/bin/vulkaninfo", (
        Source("https://archive.ubuntu.com/ubuntu/pool/universe/v/vulkan-tools/"
               "vulkan-tools_1.3.275.0+dfsg1-1_amd64.deb", 298102,
               "994e429b5a4550b46c5bd9a938af1f60c4aa4890e08f661603b9518a8df824d1"),
    ), 4),
    "ucrt": Component(mark("Resolve 用 Microsoft Universal C Runtime"), "resolve-ucrt-2019", "ucrtbase.dll", (
        Source(_POOL + "universe/c/cabextract/cabextract_1.11-2_amd64.deb", 24708,
               "69dc460096e894154eb3746baa65e8bcb1e09dc360d5f33288525abdad9ca5c2"),
        Source(_UBUNTU + "libm/libmspack/libmspack0t64_0.11-1.1ubuntu0.24.04.1_amd64.deb", 40156,
               "7006693754e8430369195fade53c566eb0a97abe5638f105f8b707c368e56d22"),
        Source("https://download.visualstudio.microsoft.com/download/pr/85d47aa9-69ae-4162-8300-e6b7e4bf3cf3/"
               "52B196BBE9016488C735E7B41805B651261FFA5D7AA86EB6A1D0095BE83687B2/VC_redist.x64.exe", 14882064,
               "52b196bbe9016488c735e7b41805b651261ffa5d7aa86eb6a1d0095be83687b2"),
    ), 60),
    "nvidia": Component(mark("DaVinci Resolve 用 NVIDIA 連携"), "nvidia-libs-1.0.5",
                        "nvidia-libs-v1.0.5/x64/nvcuda.dll", (
        Source(_RELEASE + "SveSop/nvidia-libs/releases/download/v1.0.5/nvidia-libs-v1.0.5.tar.xz",
               2548432, "17d4fdfc59bdad4e8425fbd75df1f2828b8e7d6f1ef6434881be47447f78f8de"),
    ), 30),
    "directx": Component(mark("DXVK 3.2.1 と VKD3D-Proton 3.2"), "dxvk-3.2.1-vkd3d-3.2",
                         "dxvk-3.2.1/x64/dxgi.dll", (
        Source(_RELEASE + "doitsujin/dxvk/releases/download/v3.2.1/dxvk-3.2.1.tar.gz", 18671440,
               "18798917339c189a6b310f7f72a52fb85bbffc3b2c947b7934b5d271e522405c"),
        Source(_RELEASE + "HansKristian-Work/vkd3d-proton/releases/download/v3.2/vkd3d-proton-3.2.tar.zst",
               5739576, "48c7bec7ce0846d045d97998a66a9d1a34bc7643ef6dae75a3cb81e810d08d9b"),
    ), 245),
    "tpm": Component(mark("仮想 TPM 2.0（Ubuntu 24.04）"), "swtpm-0.7.3-noble", "usr/bin/swtpm", (
        Source(_UBUNTU + "libt/libtpms/libtpms0_0.9.3-0ubuntu4.24.04.1_amd64.deb", 372570,
               "83bd2f4f57189d6d0b8f019252b95c3034fd41dd00b9f2dddb67321537b4ed55"),
        Source(_UBUNTU + "s/swtpm/swtpm_0.7.3-0ubuntu5.24.04.1_amd64.deb", 53144,
               "cd1164c8ab70080ca4e93095ee1bdcdc94c8297eed29caf098ca2afd0fbbb540"),
    ), 8),
}
SIGNER_HASH = "2dd4ac559876898ccd4c493c6d35e88a4d202e233e10f405bca65a5d7e067511"
STEAM_SCRIPT_HASH = "98e391905f8f00c294f63c3581477af7053b064dede46c70795d7e2f6ffa6b49"
STEAM_BOOTSTRAP_HASH = "fba17e3c7550bfcd35bc7f60e04a0f7ba4dad21ce8c8a5704d257c37ce1c9c36"


class SecureRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if (target.scheme != "https" or target.username or target.password
                or target.hostname not in {"github.com", "release-assets.githubusercontent.com",
                                           "objects.githubusercontent.com", "dl.winehq.org",
                                           "repo.steampowered.com"}):
            raise Problem(tr("確認できないダウンロード先への転送を中止しました。"))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(source, target, progress, local=None):
    """Stream either source through exactly the same length and digest checks."""
    if local:
        path = Path(local) / source.name
        if path.is_symlink() or not path.is_file():
            raise Problem(tr("配布ファイルがありません: {0}", source.name))
        stream = path.open("rb")
    else:
        try:
            stream = build_opener(SecureRedirect()).open(source.request(), timeout=30)
        except URLError as exc:
            raise Problem(tr("{0} を取得できませんでした。接続先と通信を確認してください（{1}）。", source.name, exc.reason)) from exc
    received = 0
    sha = hashlib.sha256()
    deadline = time.monotonic() + 900
    with stream, target.open("xb") as out:
        while chunk := stream.read(512 * 1024):
            received += len(chunk)
            if received > source.size or time.monotonic() > deadline:
                raise Problem(tr("{0} のサイズまたは転送時間が上限を超えました。", source.name))
            sha.update(chunk)
            out.write(chunk)
            progress(received)
    if received != source.size or sha.hexdigest() != source.sha256:
        raise Problem(tr("{0} のサイズまたは SHA-256 が一致しません。導入を中止しました。", source.name))


def _extract_ucrt(package, stage):
    # Never execute the installer. Only the x64 CRT goes into the component.
    tools = package.parent / "tools"
    extractor = tools / "usr/bin/cabextract"
    libs = tools / "usr/lib/x86_64-linux-gnu"
    verify_file(extractor, "e27a264a4e6b3687aeacdaacb5874e9b59dc1aa2bc7e6c2145d48ea3edf8be6e")
    verify_file(libs / "libmspack.so.0.1.0", "58d0488d261f679de65b85f6ecf28b8ee80a161a01993104c58d9eb0f79553f6")
    if (libs / "libmspack.so.0").resolve() != libs / "libmspack.so.0.1.0":
        raise Problem(tr("展開ツールのライブラリが一致しません。"))
    for source, name, dest in ((package, "a10", tools), (tools / "a10", "ucrtbase.dll", stage)):
        subprocess.run([extractor, "-q", "-F", name, "-d", dest, source], check=True, timeout=30,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                       env={"PATH": "/usr/bin:/bin", "LD_LIBRARY_PATH": str(libs)})


def _unpack(package, stage, *, wine_aliases=False):
    # This accepts only archives from CATALOG after the full hash has matched.
    if package.suffix == ".deb":
        subprocess.run(["/usr/bin/dpkg-deb", "--extract", package, stage], check=True, timeout=240,
                       stdin=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin", "DPKG_DEB_THREADS_MAX": "2"})
        return
    if package.suffix == ".zst":
        unpacked = package.with_suffix("")
        with unpacked.open("xb") as out:
            subprocess.run(["/usr/bin/zstd", "-qdc", package], stdout=out, check=True, timeout=90,
                           stdin=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin"})
        package = unpacked
    aliases = []
    with tarfile.open(package, "r:*") as tar:
        for item in tar:
            if item.isdir():
                continue
            path = stage / item.name
            if not path.resolve().is_relative_to(stage):
                raise Problem(tr("配布アーカイブの展開先が不正です。"))
            # Only this pinned Wine build ships aliases. Defer them so no
            # archive entry can ever be extracted through a newly created link.
            if wine_aliases and item.issym() and item.linkname in {"wine", "winegcc", "winegcc.1"}:
                aliases.append((path, item.linkname))
                continue
            if not item.isfile():
                raise Problem(tr("配布アーカイブに予期しない項目があります。"))
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tar.extractfile(item) as source, path.open("xb") as out:
                shutil.copyfileobj(source, out)
            path.chmod(0o700 if item.mode & 0o111 else 0o600)

    for alias, name in aliases:
        target = alias.with_name(name)
        if not target.is_file() or target.is_symlink():
            raise Problem(tr("Wine のリンク先を確認できません。"))
        alias.symlink_to(name)


def verify_file(path, expected):
    if not path.is_file() or path.resolve() != path:
        raise Problem(tr("ファイルが見つからないか、リンクに置き換わっています: {0}", path))
    with path.open("rb") as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != expected:
            raise Problem(tr("{0} の内容が変わりました。実行を中止します。", path.name))


def system_ca_bundle():
    # Never take the code-signing trust store from the launch environment.
    for name in ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt",
                 "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem", "/etc/ssl/ca-bundle.pem",
                 "/etc/ssl/cert.pem"):
        path = Path(name)
        if path.is_file():
            return path
    raise Problem(tr("署名の検証に必要な Linux の CA 証明書がありません。"))


def authenticode(store, snapshot, ca, tsa, *, msix):
    """Verify with a per-call trust store. Never install CA certificates on the host."""
    verifier = entry(store, "signatures")
    if not installed(store, "signatures"):
        raise Problem(tr("「ランタイム」で署名検証を準備してください（component install signatures）。"))
    verify_file(verifier, SIGNER_HASH)
    try:
        result = subprocess.run(
            [verifier, "verify", "-index", "0", "-CAfile", ca, "-TSA-CAfile", tsa, "-in", snapshot],
            env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}, cwd=snapshot.parent, timeout=120,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
    except subprocess.TimeoutExpired as exc:
        raise Problem(tr("署名の検証がタイムアウトしました。証明書の失効確認先への接続を確認してください。")) from exc
    output = result.stdout.decode("utf-8", errors="replace")
    subject = re.search(r"(?m)^\s*Subject: (.+)$", output)
    markers = {"Signature verification: ok"}
    if msix:
        markers.add("Checking Data hashes:")
    else:
        markers.update(("Timestamp Server Signature verification: ok", "Signature CRL verification: ok",
                        "Timestamp Server Signature CRL verification: ok"))
    if (result.returncode or not output.rstrip().endswith("Succeeded") or not subject
            or not markers.issubset(line.strip() for line in output.splitlines())):
        kind = "MSIX" if msix else tr("インストーラー")
        raise Problem(tr("{0} の署名・内容・証明書を検証できませんでした。処理を中止しました。公式の配布元、CA 証明書、失効確認先への通信を確認してください。", kind))
    return "".join(c for c in subject[1] if c.isprintable())[:512]


def directory(store, key):
    return store.paths.data / "components" / CATALOG[key].directory


def entry(store, key):
    return directory(store, key) / CATALOG[key].entry


def installed(store, key):
    path = entry(store, key)
    return path.is_file() and path.resolve() == path


def registered_wine(store, db=None):
    """An unregistered download must not suppress setup for a new environment."""
    if db is None:
        with store.transaction() as conn:
            return registered_wine(store, conn)
    loader = entry(store, "wine")
    server = loader.with_name("wineserver")
    if not all(p.is_file() and p.resolve() == p and os.access(p, os.X_OK) for p in (loader, server)):
        return None
    row = db.execute("SELECT id FROM runtimes WHERE loader=? AND server=?",
                     (str(loader), str(server))).fetchone()
    return row[0] if row else None


def check_platform(key):
    if key not in ("fonts", "noto") and platform.machine() not in ("x86_64", "amd64"):
        raise Problem(tr("この追加機能の配布物は x86_64 Linux 用です。"))
    if key == "wine" and CATALOG[key] is WOW64:
        try:
            libc = os.confstr("CS_GNU_LIBC_VERSION")
        except (OSError, ValueError):
            libc = None
        if not libc or not libc.startswith("glibc "):
            raise Problem(tr("この Wine には glibc が必要です。"))
        return
    if key in ("wine", "tpm", "vulkan", "ucrt") and not _noble():
        raise Problem(tr("この追加機能の自動インストールには Ubuntu 24.04 が必要です。"))
    if key in ("steam", "wine", "tpm", "vulkan", "fonts", "noto", "ucrt") and not Path("/usr/bin/dpkg-deb").is_file():
        raise Problem(tr("この配布形式には dpkg-deb が必要です。"))
    if key in ("steam", "wine") and not Path("/lib/ld-linux.so.2").is_file():
        raise Problem(tr("32 bit 用のライブラリがないため、自動で準備できません。"
                         "Ubuntu では i386 を有効にし、libc6:i386 などの 32 bit 用ライブラリを追加してください。"))
    if key == "directx" and not Path("/usr/bin/zstd").is_file():
        raise Problem(tr("展開用の zstd が必要です。"))


def validate(stage, key):
    program = stage / CATALOG[key].entry
    if not program.is_file() or program.resolve() != program:
        raise Problem(tr("展開した配布物の内容が一致しません。"))
    if key == "noto":
        verify_file(program, "b76b0433203017ca80401b2ee0dd69350349871c4b19d504c34dbdd80541690a")
        verify_file(program.with_name("NotoSansCJK-Bold.ttc"),
                    "faa5f3656a78b2e2d450d27fe8382c778bc2b6bb5ea29c986664a6a435056ceb")
        verify_file(program.with_name("NotoSerifCJK-Regular.ttc"),
                    "93069d8e9e45d515cc421c971a79e6a5777704b348e36a9ef86578bf58adef77")
        verify_file(program.with_name("NotoSerifCJK-Bold.ttc"),
                    "9d3c0d769c703cfe41c49cbe2b14d4718e26545593dc247485486335b783fe94")
    if key == "fonts":
        fonts = stage / "usr/share/fonts/opentype"
        verify_file(fonts / "ipafont-gothic/ipag.ttf",
                    "503af4a8b84d1079b8e2e358dc7f7a7fb8cb7a1f212f35eaef6782dbfc75a55e")
        verify_file(fonts / "ipafont-gothic/ipagp.ttf",
                    "a63f6153841e56ec9df1b31a54d98d3f41d8aaa1c3d8df30a33502296f5b8068")
        verify_file(fonts / "ipafont-mincho/ipam.ttf",
                    "ab923870b9ea047179c14fa78eede8d3957b6bfed26577253b5f08f75c102a34")
        verify_file(fonts / "ipafont-mincho/ipamp.ttf",
                    "75c2fd0b6f3f2b2c56a95b7ac2236034a04e0b83605ffb6d149b6dcbbcfb06fb")
    if key == "signatures":
        verify_file(program, SIGNER_HASH)
    if key == "vulkan":
        verify_file(program, "f850851cd176c646851f42287902d5ee737849f275c1a64cb319b4985bdfbb4c")
    if key == "tpm":
        libs = stage / "usr/lib/x86_64-linux-gnu"
        verify_file(program, "5e9e073fc569588b9fa87dff6785233a714a27c234d23da940e708f44e25368d")
        verify_file(libs / "swtpm/libswtpm_libtpms.so.0.0.0",
                    "d5387902bf7bd24b73bd0f443b52ab64f24775160a2eda402acdaf563b468bbc")
        verify_file(libs / "libtpms.so.0.9.3",
                    "da614da9fb7e77701be5a5db46d392a90b36c019f0af390fa4edee771b2c952f")
        for path, target in (("libtpms.so.0", "libtpms.so.0.9.3"),
                             ("swtpm/libswtpm_libtpms.so.0", "swtpm/libswtpm_libtpms.so.0.0.0")):
            if (libs / path).resolve() != libs / target:
                raise Problem(tr("仮想 TPM のライブラリのリンクが一致しません。"))
    if key == "ucrt":
        verify_file(program, "51cbbde17a768930300236facd9738f54b7801e6715771ff8af90bfbe3fad44f")
    if key == "nvidia":
        verify_file(program, CUDA_HASH)
        verify_file(program.with_name("nvapi64.dll"), NVAPI_HASH)
    if key == "directx":
        from .graphics import DLLS
        for relative, expected in DLLS.items():
            verify_file(stage / relative, expected)
    if key == "steam":
        verify_file(program, STEAM_SCRIPT_HASH)
        verify_file(program.with_name("bootstraplinux_ubuntu12_32.tar.xz"), STEAM_BOOTSTRAP_HASH)
    if key == "wine":
        if CATALOG[key] is WOW64:
            verify_file(program, "57c017cf62031e3e2b8f53ed0e43f2f1fe996b98f0e301224e9c5e1b31b1e56c")
            verify_file(program.with_name("wineserver"),
                        "bd03625bda94a12868a1bed83c14e66c652d863209d909a3b6f69775e244deea")
        wine = Wine.detect({"id": "local", "loader": str(program), "server": str(program.with_name("wineserver"))})
        if wine.version != "11.0":
            raise Problem(tr("Wine 11.0 を確認できませんでした。"))


def install(store, key, *, local=None, progress=lambda message: None, require_existing=False):
    """Download only after an explicit GUI/CLI choice. Commit on the same filesystem."""
    unprivileged()
    check_platform(key)
    item = CATALOG[key]
    base = private_dir(store.paths.data / "components")
    target = directory(store, key)
    try:
        with locked(store.paths.locks / f"{key}.component"):
            if os.path.lexists(target):
                if target.is_symlink() or not installed(store, key):
                    raise Problem(tr("既存のフォルダーを保護するため中止しました: {0}", target))
                validate(target, key)
            else:
                if require_existing:
                    raise Problem(tr("保存済みのファイルが見つかりません。もう一度準備してください。"))
                if shutil.disk_usage(base).free < item.space_mb * 1_000_000:
                    raise Problem(tr("作業用に約 {0} MB の空き容量が必要です。", item.space_mb))
                with tempfile.TemporaryDirectory(dir=base) as tmp:
                    stage = Path(tmp) / "new"
                    stage.mkdir(mode=0o700)
                    completed = 0

                    def report(count):
                        pct = (completed + count) * 100 // item.size
                        progress(tr("{0} を検査中… {1}%", item.display_title, pct) if local else
                                 tr("{0} を取得中… {1}%", item.display_title, pct))

                    for source in item.sources:
                        report(0)
                        package = Path(tmp) / source.name
                        fetch(source, package, report, local)
                        completed += source.size
                        progress(tr("SHA-256 一致 · {0} を展開中…", source.name))
                        if key == "ucrt" and package.suffix == ".exe":
                            _extract_ucrt(package, stage)
                        else:
                            target_dir = Path(tmp) / "tools" if key == "ucrt" else stage
                            _unpack(package, target_dir, wine_aliases=item is WOW64)
                    validate(stage, key)
                    stage.rename(target)
            if key == "wine":
                register_wine(store)
            return {"id": key, "name": item.display_title, "path": str(entry(store, key)), "installed": True}
    except BlockingIOError as exc:
        raise Problem(tr("{0} は別の画面で準備中です。", item.display_title)) from exc
    except (subprocess.SubprocessError, tarfile.TarError) as exc:
        raise Problem(tr("{0} の展開に失敗しました。既存の環境は変更していません。", item.display_title)) from exc


def register_wine(store):
    from .environments import Environments
    loader = entry(store, "wine")
    server = loader.with_name("wineserver")
    if key := registered_wine(store):
        return store.get("runtimes", key)
    return Environments(store).register(f"{wine_provider()} 11.0 · WinHarbor", loader, server)


def describe(store):
    return [{"id": key, "name": item.display_title, "size": item.size, "installed": installed(store, key),
             "sources": [asdict(source) for source in item.sources],
             "path": str(entry(store, key)), "phase": tr("導入済み") if installed(store, key) else tr("未導入")}
            for key, item in CATALOG.items()]
