"""Enable CUDA for Windows Resolve without replacing the bundled Windows driver."""

import hashlib
import os
import shutil
import subprocess
import tempfile
from dataclasses import replace
from importlib.resources import files
from pathlib import Path

from . import components, diagnostics, graphics
from .common import Problem
from .registry import user_values
from .wine import prepare_window

PS1080 = Path("/usr/lib/x86_64-linux-gnu/OpenNI2/Drivers/libPS1080.so.0")
PS1080_HASH = "75053e34c276785959499284324170eef470a3607cafb326171370ca409a8259"
COMPONENTS = ("directx", "nvidia", "ucrt")
_OFFLOAD = {"__NV_PRIME_RENDER_OFFLOAD": "1", "__GLX_VENDOR_LIBRARY_NAME": "nvidia"}


def supported(info):
    return (os.environ.get("WINHARBOR_DISABLE_ADAPTERS") != "1"
            and info.arch == "x64" and diagnostics.resolve_program(info.path)
            and Path("/proc/driver/nvidia/version").is_file())


def nvapi(prefix):
    return prefix / "drive_c/windows/system32/nvapi64.dll"


def configured(store, prefix):
    with store.transaction() as db:
        return store.preference(db, "resolve-cuda:" + prefix.name) == "1"


def _glx_vendor(env):
    """Probe a real context on the launch display, independently of Vulkan."""
    try:
        result = subprocess.run(
            ["/usr/bin/glxinfo", "-B"], check=False, cwd="/", env=dict(env, LC_ALL="C"),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode:
        return None
    for line in result.stdout.splitlines():
        if line.startswith(b"OpenGL vendor string:"):
            return line.partition(b":")[2].strip() or None
    return None


def prepare_display(session, output):
    """Keep Resolve's OpenGL preview on the GPU used for CUDA processing."""
    env = session.env
    if not env.get("DISPLAY") or "DRI_PRIME" in env:
        return session
    if any(key in env and env[key] != value for key, value in _OFFLOAD.items()):
        return session
    vendor = _glx_vendor(env)
    if not vendor or (vendor == b"NVIDIA Corporation" and _OFFLOAD.keys().isdisjoint(env)):
        return session
    offload = {**env, **_OFFLOAD}
    if offload != env:
        vendor = _glx_vendor(offload)
    if vendor != b"NVIDIA Corporation":
        print("[WinHarbor] Resolve · NVIDIA OpenGL is unavailable on this display.", flush=True)
        return session
    # Wine 11 prefers EGL, which can still select llvmpipe even when the
    # offloaded GLX context works. Respect explicit Resolve.exe settings.
    common = r"Software\Wine\X11 Driver"
    app = r"Software\Wine\AppDefaults\Resolve.exe\X11 Driver"
    try:
        settings = user_values(session.prefix, common, app)
    except OSError as exc:
        print(f"[WinHarbor] Resolve · Cannot read Wine display settings: {exc}", flush=True)
        return session
    effective = settings[common] | settings[app]
    if not prepare_window(session, "Resolve.exe", "UseEGL", output, section=effective):
        return session
    print("[WinHarbor] Resolve · NVIDIA OpenGL (GLX)", flush=True)
    return replace(session, env=offload)


def prompt(store, prefix, info):
    if os.environ.get("WINHARBOR_DISABLE_ADAPTERS") == "1":
        return None
    # A failure recorded before setup must not block the first CUDA launch.
    if supported(info):
        return None if configured(store, prefix) else "prepare"
    return "retry" if diagnostics.resolve_gpu_failure(prefix) else None


def _add_nvapi(source, target):
    # Resolve loads NVAPI explicitly from System32. Publish a complete copy
    # without replacing another installer’s file or linking to our cache.
    if target.parent.resolve(strict=True) != target.parent:
        raise Problem("Windows のシステムフォルダーがリンクになっています。")
    if not os.path.lexists(target):
        with tempfile.NamedTemporaryFile(dir=target.parent) as stage:
            with source.open("rb") as stream:
                shutil.copyfileobj(stream, stage)
            stage.flush()
            components.verify_file(Path(stage.name), components.NVAPI_HASH)
            os.link(stage.name, target)
    components.verify_file(target, components.NVAPI_HASH)


def prepare(store, envs, key, progress):
    env = store.get("environments", key)
    if not graphics.supports_directx(env["arch"], envs.wine(env).version):
        raise Problem("Windows 版 Resolve で GPU を使うには 64 ビット版の Wine 11 以降が必要です。")
    # Check the entire plan before downloading any part of it.
    for component in COMPONENTS:
        components.check_platform(component)
    for component in COMPONENTS:
        components.install(store, component, progress=progress)
    with envs.maintenance(key) as (current, prefix):
        if not prefix or current != env:
            raise Problem("設定が変更されました。もう一度起動してください。")
        _add_nvapi(components.entry(store, "nvidia").with_name("nvapi64.dll"), nvapi(prefix))
        with store.transaction(write=True) as db:
            store.set_preference(db, "resolve-cuda:" + prefix.name, "1")


def _camera_mounts():
    # GStreamer probes depth cameras during export. This OpenNI2 build calls
    # FD_SET with descriptors above FD_SETSIZE and aborts the entire editor.
    if PS1080.is_file() and PS1080.resolve() == PS1080:
        with PS1080.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() == PS1080_HASH:
                return ("--ro-bind", "/dev/null", str(PS1080))
    return ()


def _local_session(store, dx, options, stack):
    # AppArmor may allow bubblewrap in the development terminal but refuse it
    # from the desktop. Keep the original prefix and all project locations.
    if not dx.local_dlls or stack is None:
        raise Problem("Resolve の起動に必要なファイルを準備できません。")
    try:
        content = files("winharbor").joinpath("assets", "resolve.so").read_bytes()
    except FileNotFoundError as exc:
        raise Problem("ビルド済みの WinHarbor から Resolve を起動してください。") from exc
    work = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp", prefix="winharbor-resolve-")))
    if os.statvfs(work).f_flag & os.ST_NOEXEC:
        raise Problem("一時フォルダーで Resolve の動画再生用ライブラリを使用できません。")
    helper = work / "resolve.so"
    with helper.open("xb") as stream:
        stream.write(content)
    options.update(LD_PRELOAD=str(helper), WINHARBOR_RESOLVE_CRT=str(components.entry(store, "ucrt")))
    # Avoid loading the affected camera driver during GStreamer discovery.
    plugins = Path("/usr/lib/x86_64-linux-gnu/gstreamer-1.0")
    if _camera_mounts() and (plugins / "libgstopenni2.so").is_file():
        filtered = work / "plugins"
        filtered.mkdir()
        for plugin in plugins.glob("*.so"):
            if plugin.name != "libgstopenni2.so":
                (filtered / plugin.name).symlink_to(plugin)
        options.update(GST_PLUGIN_SYSTEM_PATH_1_0=str(filtered), GST_REGISTRY_1_0=str(work / "registry.bin"))
    libraries = {**dx.local_dlls, components.entry(store, "nvidia"): components.CUDA_HASH}
    return replace(dx, env=options, local_dlls=libraries)


def launch(store, env, session, info, *, stack=None):
    components.validate(components.directory(store, "nvidia"), "nvidia")
    components.verify_file(nvapi(session.prefix), components.NVAPI_HASH)
    original = Path(info.path).with_name("nvcuda.dll")
    if not original.is_file() or original.resolve() != original:
        raise Problem("Resolve に付属の nvcuda.dll が見つからないか、リンクになっています。")
    dx = graphics.launch_session(store, env, session, game=True)
    # Resolve calls cabsf during playback. Wine 11 exports a stub that aborts.
    runtime = nvapi(session.prefix).with_name("ucrtbase.dll")
    components.validate(components.directory(store, "ucrt"), "ucrt")
    if not runtime.is_file() or runtime.resolve() != runtime:
        raise Problem("Windows のランタイムを確認できません。")
    with runtime.open("rb") as stream:
        if not stream.read(96).startswith(b"Wine builtin DLL", 64):
            raise Problem("既に別のランタイムが入っています。既存の設定を保護するため中止しました。")
    options = dict(dx.env, DXVK_CONFIG="dxgi.hideNvidiaGpu = False",
                   WINEDLLOVERRIDES=dx.env["WINEDLLOVERRIDES"] + ";nvcuda,nvapi64=n;ucrtbase,vcruntime140=n,b")
    print("[WinHarbor] DaVinci Resolve · NVIDIA CUDA / DXVK", flush=True)
    if not dx.wrapper:
        return _local_session(store, dx, options, stack)
    mounts = (*dx.wrapper[:-1], "--ro-bind", str(components.entry(store, "nvidia")), str(original),
              "--ro-bind", str(components.entry(store, "ucrt")), str(runtime), *_camera_mounts())
    if not graphics._probe(mounts):
        raise Problem("Resolve で NVIDIA のライブラリを読み込めませんでした。")
    return replace(dx, env=options, wrapper=(*mounts, "--"), short_game_paths=False)
