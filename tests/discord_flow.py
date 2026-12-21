"""Exercise Discord Setup and the actual updater. No network, real HOME or login."""

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

assert os.getuid() and Path.home() == Path("/tmp/winharbor-qa.offline/home")
assert {line.partition(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()
        if ":" in line} == {"lo"}
sys.path.insert(0, str(Path(__file__).resolve().parent))
from gtk_flow import Adw, app, check, cli, click, dialog, first, main, shot, wait

from winharbor import discord
from winharbor.locations import profile_path


def updater():
    visible = subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "^Discord Updater$"],
                             capture_output=True, text=True, check=False, timeout=5)
    return bool(visible.stdout.strip())


def workflow():
    yield 450
    destination = Path.home() / "日本語 & Test/DiscordSetup (1).exe"
    destination.parent.mkdir()
    shutil.copyfile("/inputs/DiscordSetup.exe", destination)
    with destination.open("rb") as stream:
        fingerprint = hashlib.file_digest(stream, "sha256").hexdigest()
    release = next((r for r in discord.RELEASES if r.installer == fingerprint), None)
    check("Exact signed Windows test input", release)
    linux_link = Path.home() / "Desktop/Discord.lnk"
    linux_link.parent.mkdir(exist_ok=True)
    linux_link.write_text("keep")
    other = cli("env", "create", "Discord")["id"]
    # Only prime the download cache. Do not preinstall anything in either prefix.
    cli("deps", "mono", other, "--verify-only", "--from-dir", "/inputs")
    before = app.envs.defaults()
    app.dialogs.open_path(destination, quick=True)
    confirm = dialog()
    yield from wait(lambda: not confirm.spinner.get_spinning())
    check("Quick open asks before creating an environment or launching Setup",
          len(cli("env", "list")) == 1 and not cli("status", "--all") and confirm.submit_button)
    yield 350
    shot("discord-confirm", confirm)
    updates = first(confirm, Adw.SwitchRow, "初回更新をまとめて準備する")
    check("The default offers a visible download size before confirmation",
          updates.get_active() and "MB" in updates.get_subtitle())
    updates.set_active(False)  # Use the selected installer, with no network in this test.
    click(confirm, "追加して開く")

    def ready():
        if confirm.get_visible() and confirm.message.get_visible():
            raise AssertionError(confirm.message.get_label())
        return not confirm.get_visible() and updater()

    yield from wait(ready, 180)
    client = discord.registered(app.store)
    key = client["environment"]
    prefix = Path(cli("env", "path", key))
    check("Isolated app with original default and namesake untouched",
          key != other and app.envs.defaults() == before and not cli("deps", "list", other)["history"])
    check("Windows shortcut stays in the private desktop",
          linux_link.read_text() == "keep" and (profile_path(prefix) / "Desktop/Discord.lnk").is_file())
    root = discord.directory(prefix)
    setup_logs = [root / "SquirrelSetup.log", root.parent / "SquirrelTemp/SquirrelSetup.log"]
    check("Setup and shortcut logs contain no unhandled exceptions",
          all(f.is_file() and "Unhandled exception" not in f.read_text(errors="replace") for f in setup_logs))
    client_path = root / f"app-{release.version}/Discord.exe"
    check("The full client, not the bootstrapper, is registered",
          Path(client["path"]) == client_path and client["arch"] == "x64")
    yield from wait(lambda: (root / "installer.db").is_file(), 30)
    check("First launch migrated the updater database", not (client_path.parent / "installer.db").exists())
    check("Verified Mono and successful silent setup",
          len(cli("deps", "list", key)["history"]) == 1 and
          all(j["phase"] == "done" and j["code"] == 0 for j in cli("status", "--all")[1:]))
    job, = cli("status")
    check("One live Windows client owned by this launch", job["phase"] == "running" and job["app"] == client["id"])
    app.refresh()
    yield 350
    click(first(app.body, Adw.ActionRow, "Discord"), "停止")
    yield from wait(lambda: app.dialogs.stop_prompts or app.jobs.get(job["id"])["phase"] != "running")
    if app.dialogs.stop_prompts:
        warning = app.dialogs.stop_prompts[job["id"]]
        check("Tray stop is opt-in", warning.get_default_response() == "close" and "Discord" in warning.get_heading())
        click(warning, "強制停止")
    yield from wait(lambda: not cli("status"))
    check("Stop ended this updater", not updater())
    app.dialogs.open_path(destination, quick=True)
    installed = dialog()
    check("Reopening Setup offers the existing app", installed.submit_button.get_label() == "Discord を開く")
    installed.close()
    fresh = cli("run", client["id"], "--detach")
    yield from wait(updater, 30)
    check("CLI can relaunch the same registered client", fresh["app"] == client["id"])
    cli("stop", fresh["id"], "--force", "--yes")
    yield from wait(lambda: not cli("status"))
    check("Reopened client can be stopped without reinstalling",
          cli("status", "--all")[0]["phase"] == "app_stopped" and len(cli("env", "list")) == 2)
    cli("app", "remove", client["id"])
    before = cli("status", "--all")
    found = cli("app", "discover", key)
    check("Discovery offers the client without Discord's update tools",
          [entry["path"] for entry in found if "/Local/Discord/" in entry["path"]] == [str(client_path)])
    restored = cli("package", "discord", destination, "--from-dir", "/inputs")
    check("Registration recovery rechecks the installed files without executing Setup again",
          restored["path"] == client["path"] and cli("status", "--all") == before)


if __name__ == "__main__":
    sys.exit(main(workflow))
