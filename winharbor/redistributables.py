"""Pinned installers and interactive Microsoft desktop prerequisites."""

import os
import shutil
import ssl
import tempfile
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from . import components
from .common import Problem, inspect_file, locked, private_dir, unprivileged
from .components import Source

_PKI = "https://www.microsoft.com/pki/certs/"
_CODE_SIGNING = Source(_PKI + "MicRooCerAut2011_2011_03_22.crt", 1521,
                       "847df6a78497943f27fc72eb93f9a637320a02b561d0a91b09e87a7807ed7c61")
_TIME_STAMP = Source(_PKI + "MicRooCerAut_2010-06-23.crt", 1521,
                     "df545bf919a2439c36983b54cdfc903dfa4f37d3996d8d84b4c31eec6f3c163e")
_VC = "https://download.visualstudio.microsoft.com/download/pr/"
_NET = "https://builds.dotnet.microsoft.com/dotnet/WindowsDesktop/10.0.16/windowsdesktop-runtime-10.0.16-win-"
VC_NAME = "Visual C++ v14 · 14.52.37025"
NET_NAME = ".NET Desktop Runtime 10.0.16"


@dataclass(frozen=True)
class Installer:
    product: str
    arch: str
    signer: str
    source: Source

    @property
    def title(self):
        return f"{self.product}（{self.arch}）"


def _vc(arch, release, size, sha):
    url = f"{_VC}{release}/{sha.upper()}/VC_redist.{arch}.exe"
    return Installer(VC_NAME, arch, "Microsoft Corporation", Source(url, size, sha))


def _net(arch, size, sha):
    return Installer(NET_NAME, arch, ".NET", Source(f"{_NET}{arch}.exe", size, sha))


CATALOG = {
    "vc-x64": _vc("x64", "abe25094-a33b-4d5d-8ada-f9e2e1bdd7a0", 18863152,
                  "7aca0477c32519e54d888102ecf02495c8c05f83d61858a73bf75958ddc29835"),
    "vc-x86": _vc("x86", "9b86116f-5f77-4f8f-8eba-bcea3cbdddc6", 6917368,
                  "067b997e8e2d444eda6f5adce816fcab23154192c4c04f8eebb24b01a757f4bf"),
    "dotnet10-x64": _net("x64", 60025416, "cb64d47d25e65b95d9a33acacabc8742bf432db2cc687e0642765566fc3a3fd3"),
    "dotnet10-x86": _net("x86", 55595352, "4c2f5f103cabe571433fd5dea6e8bea2bb7a9128580d4f379cd1cbe5c4e7c1a6"),
}


def catalog():
    return [{"id": key, "name": item.title,
             "sources": [asdict(source) for source in (item.source, _CODE_SIGNING, _TIME_STAMP)]}
            for key, item in CATALOG.items()]


def valid_for(item, env):
    # The x64 VC bootstrapper is itself PE32. Check the payload architecture.
    return item.arch == "x86" or env["arch"] == "win64"


@contextmanager
def pinned(store, source, title, *, local, progress):
    """Publish only after length, digest and any vendor-specific checks pass."""
    unprivileged()
    base = private_dir(store.paths.data / "installers")
    try:
        # Share the existing lock with older WinHarbor installations.
        with locked(store.paths.locks / "microsoft-installers.lock"):
            if shutil.disk_usage(base).free < source.size + 64 * 1024**2:
                raise Problem("インストーラーの検証に必要な空き容量がありません。")
            with tempfile.TemporaryDirectory(dir=base) as tmp:
                dest = private_dir(base / source.sha256)
                existing = dest / source.name
                origin = dest if os.path.lexists(existing) else local
                candidate = Path(tmp) / source.name

                def report(total):
                    stage = "確認" if origin else "取得"
                    progress(f"{title} を{stage}中… {total * 100 // source.size}%")

                components.fetch(source, candidate, report, origin)
                yield candidate, existing
                if not os.path.lexists(existing):
                    os.link(candidate, existing)  # Never replace an existing file.
                    candidate.unlink()
                components.verify_file(existing, source.sha256)
    except BlockingIOError as exc:
        raise Problem("別の画面で依存ソフトを確認しています。完了後にやり直してください。") from exc


def prepare(store, env, key, *, local=None, progress=lambda message: None):
    """Only return a path after SHA-256, Authenticode, timestamp and CRL checks."""
    unprivileged()
    item = CATALOG[key]
    if not valid_for(item, env):
        raise Problem("この実行環境には x86 用のインストーラーを選択してください。")
    if not components.installed(store, "signatures"):
        components.install(store, "signatures", local=local, progress=progress)
    with pinned(store, item.source, item.product, local=local, progress=progress) as (candidate, existing):
        progress("Microsoft の証明書を確認中…")

        def certificate(source):
            # Trust only these two roots for this single, pinned Microsoft executable.
            raw = candidate.parent / source.name
            components.fetch(source, raw, lambda _: None, local)
            pem = raw.with_suffix(".pem")
            pem.write_text(ssl.DER_cert_to_PEM_cert(raw.read_bytes()), encoding="ascii")
            return pem

        ca, tsa = certificate(_CODE_SIGNING), certificate(_TIME_STAMP)
        progress("発行元・タイムスタンプ・失効情報を確認中…")
        signer = components.authenticode(store, candidate, ca, tsa, msix=False)
        if not signer.startswith(f"CN={item.signer},O=Microsoft Corporation,"):
            raise Problem("Microsoft の署名者を確認できません。")
    return inspect_file(existing)


def start(jobs, env, key, info):
    item = CATALOG[key]
    return jobs.submit(env, info, dependency=item.title, expected_digest=item.source.sha256)
