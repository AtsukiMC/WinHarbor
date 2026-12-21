"""Opt-in .NET Framework support, paired with the exact stable Wine release."""

from dataclasses import dataclass

from .common import Problem, inspect_file
from .components import Source
from .environments import Environments
from .inventory import packages
from .redistributables import pinned


@dataclass(frozen=True)
class Mono:
    version: str
    source: Source

    @property
    def title(self):
        return f"Wine Mono {self.version}"


def _release(version, size, sha256):
    name = f"wine-mono-{version}-x86.msi"
    url = f"https://dl.winehq.org/wine/wine-mono/{version}/{name}"
    return Mono(version, Source(url, size, sha256))


# Wine's dlls/appwiz.cpl/addons.c pins one MSI (including x64) for each tag.
RELEASES = {
    "9.0": _release("8.1.0", 84905984, "0ed3ec533aef79b2f312155931cf7b1080009ac0c5b4c2bcfeb678ac948e0810"),
    "10.0": _release("9.4.0", 84639232, "cf6173ae94b79e9de13d9a74cdb2560a886fc3d271f9489acb1cfdbd961cacb2"),
    "11.0": _release("10.4.1", 85504000, "071f4b2887e1c97a11d791ff3d65be9429eed6dec4c2708888bfd546ba358e23"),
}


def release(version):
    if version not in RELEASES:
        raise Problem(f"Wine {version} に合う Wine Mono を確認できません。Wine 9.0、10.0、11.0 に対応しています。")
    return RELEASES[version]


def _products(prefix):
    for name in ("system.reg", "user.reg"):
        yield from packages(prefix / name)


def check_conflicts(prefix):
    for item in _products(prefix):
        name = item["DisplayName"].casefold()
        if name.startswith("wine mono"):
            raise Problem("この環境には既に Wine Mono が登録されています。上書きしません。")
        if name.startswith(("microsoft .net framework", ".net framework")):
            raise Problem(".NET Framework が登録されています。Wine Mono は別の環境に追加してください。")
    framework = prefix / "drive_c/windows/Microsoft.NET"
    for directory in framework.glob("Framework*/v*"):
        if any((directory / name).is_file() for name in ("clr.dll", "mscorwks.dll")):
            raise Problem(".NET Framework のファイルがあるため、この環境には Wine Mono を追加しません。")


def select(store, env):
    envs = Environments(store)
    wine = envs.wine(env)
    if env["version"] and env["version"] != wine.signature:
        raise Problem("Wine の版または場所が変わりました。先に環境設定で更新を確認してください。")
    return release(wine.version)


def prepare(store, env, item, *, local=None, progress=lambda message: None):
    # Do not hold the prefix lock across a download. Check again under an
    # exclusive lease in the worker, including freshly initialized prefixes.
    with Environments(store).maintenance(env["id"]) as (current, prefix):
        if item != select(store, current):
            raise Problem("Wine の版が変わりました。もう一度開いてください。")
        if prefix and current["phase"] == "ready":
            check_conflicts(prefix)
    with pinned(store, item.source, item.title, local=local, progress=progress) as (candidate, existing):
        if inspect_file(candidate).kind != "msi":
            raise Problem("Wine Mono のインストーラーを確認できません。")
    return inspect_file(existing)


def start(jobs, env, item, info):
    return jobs.submit(env, info, dependency=item.title, extra=["/qn"],
                       expected_digest=item.source.sha256, mono=True)


def before_install(session, fingerprint):
    item = release(session.wine.version)
    if item.source.sha256 != fingerprint:
        raise Problem("この Wine に対応する Wine Mono ではありません。")
    session.wait_server(timeout=1)
    check_conflicts(session.prefix)


def installed(prefix, item):
    registered = {p["DisplayName"] for p in _products(prefix) if p.get("DisplayVersion") == item.version}
    return {"Wine Mono Runtime", "Wine Mono Windows Support"} <= registered


def verify_install(session):
    # Wine writes registry snapshots when the last client has left.
    item = release(session.wine.version)
    if not installed(session.prefix, item):
        raise Problem(f"{item.title} の登録を確認できません。導入履歴のログを確認してください。")
