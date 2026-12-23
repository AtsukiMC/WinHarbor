"""Limit the direct-I/O adapter to a verified CrystalDiskMark installation."""

import os
import platform
import tempfile
from importlib.resources import files
from pathlib import Path

from .common import Problem, digest, inspect_file, private_dir, xdg
from .locations import local_child

DISKMARK = "4ac51fcd01866696b41d2894227557941b272ffa2d685837a22862eb61fa0f33"
DISKSPD = "7281bf6da6c03797016eddf2e8aaec4c644ae893d403d57a030b7e2e14b61079"


def _backend_matches(folder):
    # Wine resolves PE names case-insensitively even on case-sensitive hosts.
    try:
        for name in ("CdmResource", "DiskSpd", "DiskSpd64.exe"):
            folder = local_child(folder, name)
        return digest(inspect_file(folder)) == DISKSPD
    except (Problem, OSError):
        return False


def _library(stack):
    # Wine opens the library again after exec. Keep a private directory until
    # the session drains. LD_PRELOAD splits paths and expands loader tokens.
    for base in (Path("/tmp"), xdg("XDG_CACHE_HOME", ".cache") / "winharbor"):
        try:
            if base != Path("/tmp"):
                base = private_dir(base)
            if (any(c in str(base) for c in ":$") or any(c.isspace() for c in str(base))
                    or os.statvfs(base).f_flag & os.ST_NOEXEC):
                continue
            folder = stack.enter_context(tempfile.TemporaryDirectory(prefix="winharbor-dio-", dir=base))
            return Path(folder) / "diskmark.so"
        except OSError as exc:
            print(f"[WinHarbor] 測定用ライブラリの一時保存先を使えません。{exc}", flush=True)
    raise Problem("直接 I/O 用のライブラリを読み込めません。/tmp またはキャッシュの場所と権限を確認してください。")


def prepare(info, env, stack):
    if info.arch != "x64" or Path(info.path).name.casefold() != "diskmark64.exe":
        return False
    if os.environ.get("WINHARBOR_DISABLE_ADAPTERS") == "1":
        print("[WinHarbor] Direct I/O adapter disabled", flush=True)
        return False
    if platform.machine() != "x86_64" or digest(info) != DISKMARK:
        print("[WinHarbor] この版では測定値にメモリーの速度が含まれる場合があります。", flush=True)
        return False
    if not _backend_matches(Path(info.path).parent):
        print("[WinHarbor] 付属の DiskSpd を確認できないため、直接 I/O を使用しません。", flush=True)
        return False
    try:
        content = files("winharbor").joinpath("assets", "diskmark.so").read_bytes()
    except FileNotFoundError as exc:
        raise Problem("直接 I/O を使うにはビルド済みの WinHarbor から起動してください。") from exc
    library = _library(stack)
    with library.open("xb") as stream:
        stream.write(content)
    env["LD_PRELOAD"] = str(library)
    print("[WinHarbor] CrystalDiskMark の測定用ファイルに直接 I/O を要求します。", flush=True)
    return True


def measurement_note(output, code, fingerprint):
    """Never convert a Windows return code into a verdict on the measurement."""
    if fingerprint != DISKMARK:
        return ""
    if "[WinHarbor] 測定先はメモリー上" in output:
        return "メモリー上のドライブで測定しました。SSD や HDD の速度を調べるには、測定先を変更してください。"
    if any(f"[WinHarbor] {failure}" in output for failure in
           ("測定ファイルの読み書きに失敗", "直接 I/O を有効にできません", "直接 I/O の状態を確認できません")):
        return "直接 I/O での読み書きを確認できません。今回の測定値は使用しないでください。"
    if code in (2, 115):
        return (f"終了値 {code} は CrystalDiskMark の画面を閉じたときにも記録されます。"
                "この値だけでは、起動や測定が失敗したかどうかは分かりません。")
    return ""


def possible_window_close(job):
    """Use neutral wording only for verified builds with no more specific diagnosis."""
    code = job.get("code")
    if job.get("fingerprint") != DISKMARK or code not in (2, 115):
        return False
    return not job.get("error") or job["error"] == measurement_note("", code, DISKMARK)
