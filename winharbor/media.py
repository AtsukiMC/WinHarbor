"""Additional 64-bit Media Foundation encoders for managed Wine prefixes."""

import hashlib
import os
import subprocess
import tempfile
from contextlib import nullcontext
from importlib.resources import files
from pathlib import Path

from .common import Problem

# The video transform uses a private Wine class. Even another 11.0 build
# may ship a different implementation, so check the actual builtin as well.
_BUILTIN = "d26c7ffb82f2740572cb470f4f14feb9b1c74897ef1f9285941cc85e15b39348"
_CLASSES = {
    "wh-aac.dll": "e4799763-f670-49b2-b8c0-d487bfdd5bb9",
    "wh-h264.dll": "137a320d-5a2f-4903-b954-d869885e7f49",
}
# Buffered encoders can lose the last frames with clients that stop reading
# synchronously. Prefer the low-latency paths only in this Wine session.
_RANK = "nvcudah264enc:1024,openh264enc:1000"
_BLOCK = ";wh-aac,wh-h264="


def _available(session):
    if not Path("/usr/bin/gst-inspect-1.0").is_file():
        return False
    for codec in ("openh264enc", "nvcudah264enc"):
        if subprocess.run(
            ["/usr/bin/gst-inspect-1.0", "--exists", codec], check=False, cwd="/", env=session.env,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=6,
        ).returncode == 0:
            return True
    return False


def _payload():
    assets = files("winharbor").joinpath("assets")
    return {name: assets.joinpath(name).read_bytes() for name in _CLASSES}


def _installed(path, payload):
    for name, data in payload.items():
        item = path / name
        if item.resolve() != item or not item.is_file() or item.stat().st_size != len(data):
            return False
        with item.open("rb") as stream:
            if stream.read(len(data) + 1) != data:
                return False
    return True


def _registered(prefix, directory):
    snapshot = prefix / "system.reg"
    if snapshot.resolve() != snapshot or not snapshot.is_file() or snapshot.stat().st_size > 64 * 1024**2:
        raise Problem("動画のエンコーダーの登録先を確認できません。")
    with snapshot.open("rb") as stream:
        data = stream.read(64 * 1024**2 + 1)
    registered = set()
    for name, clsid in _CLASSES.items():
        key = rf"[Software\\Classes\\CLSID\\{{{clsid.upper()}}}\\InprocServer32]".encode()
        start = data.find(key)
        if start < 0:
            continue
        expected = rf'@="C:\\WinHarbor Media\\{directory}\\{name}"'.encode()
        section = data[start:start + 1024].partition(b"\n[")[0].splitlines()
        if expected in section and rf"\\{clsid}]".encode() in data:
            registered.add(name)
    return registered


def _register(session, output, directory, changes, *, remove):
    options = ["/u", "/s"] if remove else ["/s"]
    try:
        for name in _CLASSES:
            if name in changes:
                dll = rf"C:\WinHarbor Media\{directory}\{name}"
                session._setup(session._helper("regsvr32", *options, dll), output)
    finally:
        session.wait_server(timeout=15)


def configure(session, output, *, lease=nullcontext):
    """Called under the launch gate. Only modify an idle, verified prefix."""
    if session.env.get("WINEARCH") != "win64" or session.wine.version != "11.0":
        return False
    overrides = session.env.get("WINEDLLOVERRIDES", "").removesuffix(_BLOCK)
    session.env["WINEDLLOVERRIDES"] = overrides
    if session.env.get("GST_PLUGIN_FEATURE_RANK") == _RANK:
        session.env.pop("GST_PLUGIN_FEATURE_RANK")
    try:
        if _configure(session, output, lease):
            session.env["GST_PLUGIN_FEATURE_RANK"] = _RANK
            return True
    except BlockingIOError:
        # Retry on a later launch once the other client has exited.
        pass
    except (OSError, Problem, subprocess.TimeoutExpired) as exc:
        print(f"[WinHarbor] H.264 / AAC の設定を見送りました: {exc}", flush=True)

    # A prior registration can outlive a damaged file or an interrupted
    # upgrade. Never run that DLL, even to unregister it with regsvr32.
    if (session.prefix / "drive_c/WinHarbor Media").exists():
        session.env["WINEDLLOVERRIDES"] = overrides + _BLOCK
    return False


def _configure(session, output, lease):
    drive = session.prefix / "drive_c"
    builtin = drive / "windows/system32/mfh264enc.dll"
    if (not builtin.is_file() or builtin.resolve() != builtin or builtin.stat().st_size != 611239
            or hashlib.sha256(builtin.read_bytes()).hexdigest() != _BUILTIN):
        return False
    payload = _payload()
    directory = hashlib.sha256(b"".join(payload.values())).hexdigest()
    parent = drive / "WinHarbor Media"
    path = parent / directory
    if path.resolve() != path:
        raise Problem("動画のエンコーダーの保存先がリンクです。")
    exists = path.exists()
    if exists and not _installed(path, payload):
        raise Problem("動画のエンコーダーのファイルが変更されています。")
    active = _registered(session.prefix, directory) if exists else set()
    enabled = os.environ.get("WINHARBOR_DISABLE_ADAPTERS") != "1"
    if enabled and not _available(session):
        print("[WinHarbor] H.264 requires gst-inspect-1.0 and nvcudah264enc or openh264enc.", flush=True)
        enabled = False
    target = set(_CLASSES) if enabled else set()
    if target != active:
        with lease():
            session.wait_server(timeout=1)
            if not exists:
                parent.mkdir(mode=0o700, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=parent) as temporary:
                    for name, data in payload.items():
                        with (Path(temporary) / name).open("xb") as stream:
                            stream.write(data)
                    Path(temporary).rename(path)
            _register(session, output, directory, target ^ active, remove=not enabled)
            if _registered(session.prefix, directory) != target:
                raise Problem("動画のエンコーダーの登録を確認できませんでした。")
    return enabled
