"""Steam launcher selection, consent boundaries and signed user installation."""

import base64
import hashlib
import io
import os
import subprocess
from pathlib import Path
from unittest.mock import Mock, patch

from support import Case

from winharbor import components, games
from winharbor import steam_runtime as steam
from winharbor.common import Problem, locked

FLATPAK = [steam.FLATPAK, "run", "--user", steam.STEAM_ID]


class SteamRuntime(Case):
    def test_no_retry_or_install_when_client_cannot_create_user_namespace(self):
        denial = subprocess.CompletedProcess([], 1, stderr=b"bwrap: setting up uid map: Permission denied")
        with (patch.object(games, "steam_clients", return_value={"winharbor": ["managed"]}),
              patch.object(components, "validate"), patch.object(steam, "_run", return_value=denial) as probe,
              patch.object(steam, "install") as install, patch.object(games, "_run") as launch):
            with self.assertRaisesRegex(steam.NeedsFlatpak, "Flatpak"):
                games.launch(self.store, "steam", "42")
            probe.assert_called_once_with(["/usr/bin/bwrap", "--ro-bind", "/", "/", "--", "/usr/bin/true"], timeout=6)
            launch.assert_not_called()
            install.assert_not_called()

    def test_known_blocked_client_selects_flatpak_once_before_any_game_launch(self):
        clients = {"flatpak": FLATPAK, "winharbor": ["managed"]}
        with (patch.object(games, "steam_clients", return_value=clients), patch.object(components, "validate"),
              patch.object(steam, "require_namespaces", side_effect=steam.NeedsFlatpak),
              patch.object(steam, "check_flatpak") as check, patch.object(games, "_run") as launch):
            games.launch(self.store, "steam", "42", client="winharbor")
            check.assert_called_once_with(FLATPAK)
            launch.assert_called_once_with([*FLATPAK, "-applaunch", "42"])
            check.side_effect = Problem("portal")
            with self.assertRaisesRegex(Problem, "portal"):
                games.launch(self.store, "steam")
            self.assertEqual(1, launch.call_count)

    def test_user_flatpak_has_its_own_library_and_initial_download_notice(self):
        folder = self.home / ".local/share/flatpak/app" / steam.STEAM_ID / "current/active"
        folder.mkdir(parents=True)
        with patch("os.access", return_value=True):
            self.assertEqual(FLATPAK, steam.flatpak_command())
        clients = {"flatpak": FLATPAK, "winharbor": ["managed"]}
        self.assertTrue(games.steam_first_run(clients))
        launcher = self.home / ".var/app" / steam.STEAM_ID / ".local/share/Steam/steam.sh"
        launcher.parent.mkdir(parents=True)
        launcher.write_bytes(b"")
        launcher.chmod(0o700)
        self.assertFalse(games.steam_first_run(clients))

    def test_portal_probe_is_bounded_offline_and_does_not_run_steam(self):
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            steam.check_flatpak(FLATPAK)
            command, = run.call_args.args
            self.assertEqual(FLATPAK[:-1], command[:3])
            self.assertIn("--command=/usr/bin/flatpak-spawn", command)
            self.assertIn("--unshare=network", command)
            self.assertEqual([steam.STEAM_ID, "--sandbox", "--no-network", "/usr/bin/true"], command[-4:])
            self.assertEqual(18, run.call_args.kwargs["timeout"])
            self.assertNotIn("TEST_SECRET", run.call_args.kwargs["env"])
            self.assertFalse(any(key.startswith("WINE") for key in run.call_args.kwargs["env"]))
            run.side_effect = subprocess.TimeoutExpired("flatpak", 18)
            with self.assertRaisesRegex(Problem, "ログイン"):
                steam.check_flatpak(FLATPAK)

    def test_signed_remote_is_created_only_in_user_scope_and_key_is_removed(self):
        key = b"official test key"
        paths = []

        def command(action, *args, **kwargs):
            self.assertIn("--user", args)
            self.assertNotIn("--no-gpg-verify", args)
            if action == "remotes":
                return ""
            self.assertEqual("remote-add", action)
            self.assertIn("--no-enumerate", args)
            path, = [Path(arg.partition("=")[2]) for arg in args if arg.startswith("--gpg-import=")]
            self.assertEqual(key, path.read_bytes())
            self.assertEqual(0o600, path.stat().st_mode & 0o777)
            self.assertEqual((steam.REMOTE, steam.FLATHUB), args[-2:])
            paths.append(path)

        with (patch.object(steam, "_flathub_key", return_value=key), patch.object(steam, "_flatpak", command)):
            self.assertEqual(steam.REMOTE, steam._remote())
        self.assertEqual(1, len(paths))
        self.assertFalse(paths[0].exists())

    def test_flathub_key_pin_is_checked_before_any_import(self):
        key = b"fixture-key"
        record = b"[Flatpak Repo]\nGPGKey=" + base64.b64encode(key) + b"\n"
        with patch.object(steam, "build_opener") as opener:
            opener.return_value.open.return_value = io.BytesIO(record)
            with self.assertRaisesRegex(Problem, "一致"):
                steam._flathub_key()
            with patch.object(steam, "KEY_SHA256", hashlib.sha256(key).hexdigest()):
                opener.return_value.open.return_value = io.BytesIO(record)
                self.assertEqual(key, steam._flathub_key())
                opener.return_value.open.return_value = io.BytesIO(record * 2)
                with self.assertRaisesRegex(Problem, "一致"):
                    steam._flathub_key()

    def test_preserve_existing_remote_and_never_overwrite_a_conflicting_name(self):
        with patch.object(steam, "_flatpak") as command, patch.object(steam, "_flathub_key") as fetch:
            command.return_value = f"flathub\t{steam.FLATHUB}\t\n"
            self.assertEqual("flathub", steam._remote())
            for url, flags in (("https://example.invalid/repo", ""), (steam.FLATHUB, "disabled"),
                               (steam.FLATHUB, "no-enumerate, no-gpg-verify")):
                command.return_value = f"{steam.REMOTE}\t{url}\t{flags}\n"
                with self.assertRaisesRegex(Problem, "保護"):
                    steam._remote()
            fetch.assert_not_called()
            self.assertTrue(all(call.args[0] == "remotes" for call in command.call_args_list))

    def test_explicit_install_never_starts_client_and_reuses_previous_installation(self):
        with (patch.object(os, "access", return_value=True), patch("platform.machine", return_value="x86_64"),
              patch.object(steam, "flatpak_command", side_effect=[None, FLATPAK, FLATPAK]),
              patch.object(steam, "_remote", return_value="flathub") as remote,
              patch.object(steam, "_flatpak") as command, patch.object(steam, "check_flatpak") as check,
              patch.object(games, "_run") as launch):
            with locked(self.store.paths.data / "steam-flatpak.lock"), self.assertRaisesRegex(Problem, "ほかの"):
                steam.install(self.store, Mock())
            for _ in range(2):
                steam.install(self.store, Mock())
            remote.assert_called_once()
            command.assert_called_once_with("install", "--user", "--assumeyes", "--noninteractive", "flathub",
                                            f"app/{steam.STEAM_ID}/x86_64/stable", timeout=1800)
            self.assertEqual(check.call_count, 2)
            launch.assert_not_called()
