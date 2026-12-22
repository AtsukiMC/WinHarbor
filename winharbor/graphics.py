"""Process-local Direct3D bindings. Never overwrite an application's or Wine's DLLs."""

import os
import re
import subprocess
from pathlib import Path

from . import components
from .common import Problem, unprivileged
from .wine import _host

# Hash the installed native DLLs too: checking a downloaded tarball does not
# guard against later partial installs, edits or architecture mixups.
DLLS = {
    "dxvk-3.2.1/x32/d3d10core.dll": "db8611fd10bf8702289859ff6a53e51659b91dcb7606e9f471581bb84645e934",
    "dxvk-3.2.1/x32/d3d11.dll": "4a0d231282b66d2a2f3aabf0c1080439e7bbafd38f008d855e6342ba16e096df",
    "dxvk-3.2.1/x32/d3d8.dll": "0856419c442c9ba5c180ad32f82f45e6d4f90891c8e117cf39ccd07bb8b30cc5",
    "dxvk-3.2.1/x32/d3d9.dll": "a55b3977be2d0772acdecab9c8dd77737ca796482cc9153ebd98e4a915bcfa99",
    "dxvk-3.2.1/x32/dxgi.dll": "2fa0fd986c7dc7991a1a615d91cbe3136af6a32f238ffcd53bb81aea08f5d8f8",
    "dxvk-3.2.1/x64/d3d10core.dll": "dc901e0083cdd4e17c735c0efa15c8c94c35fd75929765604e8cfcf5f9e566e6",
    "dxvk-3.2.1/x64/d3d11.dll": "6ddc278ea2cab3bc86ccbc82d3d71f38a8c9acc5f5068e3cce8b5ec0f7db761a",
    "dxvk-3.2.1/x64/d3d8.dll": "9d9e7b65bdfc2c68f41188c5af9cdff6955bdd21ac414aa02c1f8e069b17f27c",
    "dxvk-3.2.1/x64/d3d9.dll": "4dfa75535232d7197e20d03a04e4929883d0c8090338cd3d6a9d611d9bedb3db",
    "dxvk-3.2.1/x64/dxgi.dll": "eeada6e931a810333c8888dc7eea7195c7ed735ec8f7cebbbbb9ff6eac26e401",
    "vkd3d-proton-3.2/x64/d3d12.dll": "c53ef84c0948df474b71c50c70dfd3e885101af3a5582c276a48e181e760c90b",
    "vkd3d-proton-3.2/x64/d3d12core.dll": "9718e470804f3f1bd78fa2cb6af8dbecbb1b2184d2becab35b513723be8a5340",
    "vkd3d-proton-3.2/x86/d3d12.dll": "1476aa93b1f6dbc2a0e630a9fee2cc9a6e2ae941a2c77a1a8c711c43a531acc4",
    "vkd3d-proton-3.2/x86/d3d12core.dll": "4a41b6d81086ce4501e890bf758c97171029aa314e6b43ad7ff8b7dfa5163ef0",
}


def supports_directx(arch, version):
    major = version.split(".", 1)[0]
    return arch == "win64" and major.isdecimal() and int(major) >= 11


def check_runtime(env, wine):
    if not supports_directx(env["arch"], wine.version):
        raise Problem("ゲーム用 DirectX には Wine 11 以上の 64 bit 環境が必要です。"
                      "詳細設定で「ゲーム用 DirectX」をオフにするか、対応する環境を選んでください。")


def check(store, env, wine):
    check_runtime(env, wine)
    if not components.installed(store, "directx"):
        raise Problem("「ゲーム」から DXVK と VKD3D-Proton を準備してください。")


def _devices(output):
    # Restrict output to display names and public versions. Never persist GPU UUIDs.
    devices = []
    for section in re.split(r"(?m)^GPU[0-9]+:\s*$", output)[1:]:
        fields = {}
        for line in section.splitlines():
            key, _, value = line.partition("=")
            value = value.strip()
            if value.isprintable() and len(value) <= 255:
                fields[key.strip()] = value
        kind = fields.get("deviceType", "").removeprefix("PHYSICAL_DEVICE_TYPE_")
        name = fields.get("deviceName")
        api = fields.get("apiVersion", "")
        if not name or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", api):
            continue
        if kind not in ("DISCRETE_GPU", "INTEGRATED_GPU", "VIRTUAL_GPU"):
            continue
        devices.append({"name": name, "version": api, "driver": fields.get("driverInfo", ""), "type": kind})
    return devices


def _detect(store, *, timeout=12):
    unprivileged()
    program = Path("/usr/bin/vulkaninfo")
    if not os.access(program, os.X_OK):
        if not components.installed(store, "vulkan"):
            try:
                components.check_platform("vulkan")
            except Problem as exc:
                raise Problem("GPU の一覧を表示するには、Linux に vulkan-tools をインストールしてください。") from exc
            raise Problem("GPU の一覧を取得するには「ランタイム」で vulkaninfo を準備してください。")
        components.validate(components.directory(store, "vulkan"), "vulkan")
        program = components.entry(store, "vulkan")
    env = _host()
    env.update(PATH="/usr/bin:/bin", LC_ALL="C")
    try:
        result = subprocess.run([program, "--summary"], env=env, cwd="/", timeout=timeout, check=True,
                                stdin=subprocess.DEVNULL, capture_output=True)
    except subprocess.SubprocessError as exc:
        raise Problem("Vulkan の GPU を確認できませんでした。ドライバーの導入状況を確認してください。") from exc
    devices = _devices(result.stdout.decode(errors="replace"))
    if not devices:
        raise Problem("Vulkan から利用できる GPU がありません。ドライバーを確認してください。")
    return devices


def selected_gpu(store):
    with store.transaction() as db:
        return store.preference(db, "gpu")


def _launch_gpu(store):
    """A disconnected GPU must not filter out every usable device."""
    choice = selected_gpu(store)
    if not choice:
        return ""
    try:
        devices = _detect(store, timeout=3)
    except (Problem, OSError) as exc:
        # Missing diagnostic tools do not mean the selected GPU is gone.
        print(f"[WinHarbor] {exc} 保存した GPU の指定を使います。", flush=True)
        return choice
    if any(item["name"] == choice for item in devices):
        return choice
    print(f"[WinHarbor] 指定した GPU（{choice}）が見つからないため、今回は自動で選びます。", flush=True)
    return ""


def gpu(store, *, select=None):
    try:
        devices, message = _detect(store), ""
    except (Problem, OSError) as exc:
        devices, message = [], str(exc)
    if select is not None:
        if select and select not in {item["name"] for item in devices}:
            raise Problem(message or "表示された GPU の名前を指定してください。")
        with store.transaction(write=True) as db:
            store.set_preference(db, "gpu", select)
    choice = selected_gpu(store)
    if choice and devices and not any(item["name"] == choice for item in devices):
        message = "指定した GPU が見つかりません。再接続するまでは自動で選びます。"
    return {"name": choice or "自動", "selected": choice, "devices": devices, "message": message}


def launch_session(store, env, session, *, game):
    """The first client starts wineserver, which opens files for later clients.

    Expose the same view to that server no matter which app starts first.
    Selection of native vs builtin stays per application (and its children).
    If the host disallows mounts, only games use an application-local
    directory. Neither method replaces DLLs. Neither is a sandbox.
    """
    if not game and (not supports_directx(env["arch"], session.wine.version)
                     or not components.installed(store, "directx")):
        return session
    try:
        return _prepare(store, env, session, game)
    except (Problem, OSError) as exc:
        if game:
            raise
        print(f"[WinHarbor] ゲーム用 DirectX の準備を省略しました。{exc}", flush=True)
        return session


def _probe(mounts):
    # Some hosts ship bwrap but block user namespaces. Test exactly these
    # mounts before starting Wine, so we never have to retry a user's EXE.
    try:
        subprocess.run([*mounts, "--", "/usr/bin/true"], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True,
                       timeout=8, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
        return True
    except (FileNotFoundError, PermissionError):
        return False
    except (OSError, subprocess.SubprocessError) as exc:
        if isinstance(exc, subprocess.CalledProcessError):
            detail = (exc.stderr or b"").lower()
            if any(token in detail for token in (b"uid map", b"gid map", b"user namespace",
                                                  b"creating new namespace", b"operation not permitted")):
                return False
        raise Problem("ゲーム用 DLL を一時的に読み込めません。bubblewrap とユーザー名前空間の権限を確認するか、"
                      "「ゲーム用 DirectX」をオフにしてください。") from exc


def _prepare(store, env, session, game):
    from .wine import WineSession
    check(store, env, session.wine)
    base = components.directory(store, "directx")
    mounts = ["/usr/bin/bwrap", "--dev-bind", "/", "/"]
    # On restricted desktops ordinary programs need no DLLs. Avoid hashing
    # the entire graphics package just to discover that it cannot be mounted.
    if not game and not _probe(mounts):
        return session
    dlls = set()
    for relative, expected in DLLS.items():
        source = base / relative
        components.verify_file(source, expected)
        arch = "system32" if source.parent.name == "x64" else "syswow64"
        target = session.prefix / "drive_c" / "windows" / arch / source.name
        if target.resolve() != target or not target.is_file():
            raise Problem(f"Wine 側の DLL を安全に確認できません: {arch}/{source.name}")
        with target.open("rb") as file:
            if not file.read(96).startswith((b"Wine builtin DLL\0", b"Wine placeholder DLL\0"), 64):
                raise Problem(f"別途導入した DLL を保護するため、専用の環境を使用してください: {arch}/{source.name}")
        mounts.extend(("--ro-bind", str(source), str(target)))
        dlls.add(Path(relative).stem)
    mounted = _probe(mounts)
    if not mounted and not game:
        return session
    mode = session.env["WINEDLLOVERRIDES"] + ";" + ",".join(sorted(dlls)) + ("=n" if game else "=b")
    overrides = dict(session.env, WINEDLLOVERRIDES=mode)
    # Wine 11's new WoW64 runs x86 games on the host's 64-bit Vulkan stack.
    if game:
        overrides.update(WINEARCH="wow64", DXVK_LOG_LEVEL="info", VKD3D_DEBUG="info",
                         DXVK_LOG_PATH="none", VKD3D_SHADER_CACHE_PATH="0")
        selected = _launch_gpu(store)
        if selected:
            overrides.update(DXVK_FILTER_DEVICE_NAME=selected, VKD3D_FILTER_DEVICE_NAME=selected)
    if not mounted:
        print("[WinHarbor] アプリ専用のフォルダーから DirectX を読み込みます。", flush=True)
        local = {base / relative: sha for relative, sha in DLLS.items()}
        return WineSession(session.wine, session.prefix, overrides, local_dlls=local)
    return WineSession(session.wine, session.prefix, overrides, (*mounts, "--"), short_game_paths=game)
