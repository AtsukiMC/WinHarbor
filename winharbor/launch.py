"""Prepare compatibility hooks within a worker's prefix gate and lease."""

import os
from dataclasses import replace
from pathlib import Path

from . import browser, diskmark, drives, media, processes, resolve
from .apps import compatible
from .common import Problem, arguments, digest, inspect_file, working_directory
from .diagnostics import installer_file, resolve_program
from .graphics import launch_session
from .locations import document_args
from .wine import prepare_window


class LeaseBusy(Problem):
    """The launch did not acquire the prefix lease. No program was started."""


def _prepare(store, envs, env, row, request, session, output, stack):
    key = row["id"]
    env_id = row["environment"]
    mono = request.get("mono", False)
    discord_setup = request.get("discord_setup", False)
    info = inspect_file(row["path"])
    if info.path != row["path"] or list(info.identity) != request["identity"]:
        raise Problem("起動前にファイルが変更されました。もう一度選択してください。")
    compatible(env, info)
    # Determine this before a self-deleting installer disappears.
    setup = row["kind"] in ("dependency", "msi") or installer_file(info.path)
    if not setup and info.arch == "x64" and row["kind"] == "exe" and not info.wine_builtin:
        media.configure(session, output, lease=lambda: envs.lease(env_id))
        if inspect_file(info.path).identity != info.identity:
            raise Problem("起動前にファイルが変更されました。もう一度選択してください。")
    cuda = resolve.supported(info) and resolve.configured(store, session.prefix)
    try:
        # The first Wine client determines how wineserver reads
        # System32. Keep the Resolve runtime out of other clients.
        stack.enter_context(envs.lease(env_id, shared=not (mono or discord_setup or cuda)))
    except BlockingIOError as exc:
        raise LeaseBusy("この環境は使用中です。アプリやインストーラーを閉じてからやり直してください。") from exc
    if row["kind"] == "dependency" or request.get("expected_digest") is not None:
        fingerprint = digest(info)
        if request.get("expected_digest") and request["expected_digest"] != fingerprint:
            raise Problem("確認後にファイルが変更されました。実行を中止します。")
        store.update_job(key, fingerprint=fingerprint)
        if mono:
            from . import wine_mono
            wine_mono.before_install(session, fingerprint)
    if discord_setup:
        from . import discord
        discord.before_setup(session, output)
    return info, setup, cuda


def start(store, envs, env, row, request, session, output, stack, progress):
    """Keep native helpers alive through wineserver drain via the caller's stack."""
    key = row["id"]
    info, setup, cuda = _prepare(store, envs, env, row, request, session, output, stack)
    progress("starting")
    game = request.get("game", False)
    if game:
        if info.kind != "exe":
            raise Problem("ゲーム用 DirectX は EXE にだけ使用できます。")
        print("[WinHarbor] ゲーム用 DirectX · DXVK / VKD3D-Proton", flush=True)
    args = arguments(request["args"] + document_args(session.prefix, request.get("files", ()), store=store))
    if row["app"] and not setup:
        from . import discord
        if discord.is_client(session.prefix, info.path):
            discord.prepare_window(store, session, info, output)
            if discord.first_run(store, session.prefix, info):
                args = ["--squirrel-firstrun", *args]
    # This preference affects only verified windows of this launch, never
    # the shared prefix or another program with the same executable name.
    native_frame = bool(not setup and (request.get("app") or {}).get("app_controls"))
    if resolve_program(info.path) and os.environ.get("WINHARBOR_DISABLE_ADAPTERS") != "1":
        # Wine computes the editor's client area before its first X11 map.
        # Finish reg.exe before the CUDA session takes over the prefix.
        native_frame = prepare_window(session, Path(info.path).name, "Decorated", output) or native_frame
    if cuda:
        display = resolve.prepare_display(session, output)
        session.wait_server(timeout=8)
        launch = resolve.launch(store, env, display, info, stack=stack)
    else:
        launch = launch_session(store, env, session, game=game)
    if row["kind"] == "exe":
        # A per-application tag or preload must not affect later
        # session helpers, even when launch_session returned session.
        # Keep installer diagnostics, native helpers and game path redirects
        # on the direct loader. Only ordinary GUI images need desktop handles.
        gui_handles = info.gui and not (info.wine_builtin or setup or game or cuda)
        launch = replace(launch, env=launch.env.copy(), gui_handles=gui_handles)
        if diskmark.prepare(info, launch.env, stack):
            launch.gui_handles = False  # The direct I/O helper reports through stderr.
            store.update_job(key, fingerprint=diskmark.DISKMARK)
        launch.env["WINHARBOR_JOB"] = processes.launch_tag(key, info)
        stack.enter_context(processes.program_windows(info, launch.env["WINHARBOR_JOB"],
                                                      native_frame=native_frame))
    try:
        if row["app"]:
            browser.start(store, request["app"])
        pins = drives.routes(store, session.prefix) if info.kind == "msi" else ()
        child = launch.start(info, args, working_directory(request["cwd"]), output, pins=pins)
    except Exception:
        if row["app"]:
            browser.finish(store, row["app"])
        raise
    return child, info, setup
