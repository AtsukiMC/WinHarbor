"""Realistic Steam metadata and explicit launch commands without accounts or network."""

import hashlib
import os
import subprocess
from pathlib import Path
from unittest.mock import call, patch

from support import ARCHIVE, Case, pe

from winharbor import VERSION, components, games, graphics
from winharbor.apps import Applications
from winharbor.common import Problem, inspect_file, search_key
from winharbor.wine import Wine

GAME = "https://www.xbox.com/ja-JP/play/games/sample-title/BT5P2X999VH2"
STORE = "https://store.steampowered.com/app/1536610/OpenTTD/"


class Games(Case):
    def setUp(self):
        super().setUp()
        self.clients = patch.object(games, "steam_clients", return_value={"system": ["/usr/bin/steam"]})
        self.clients.start()
        self.addCleanup(self.clients.stop)

    def test_duplicate_steam_registration_identifies_original(self):
        for first, second, lang, message in (("1536610", STORE, "en", "already saved"),
                                             (STORE, "1536610", "ja", "登録済み")):
            saved = games.bookmark(self.store, "Original", first)
            result = subprocess.run([ARCHIVE, "--json", "games", "add", "Other", second],
                                    env={**os.environ, "WINHARBOR_LANG": lang}, capture_output=True, text=True,
                                    check=False, timeout=15)
            self.assertEqual(1, result.returncode, result.stderr)
            self.assertEqual("", result.stdout)
            self.assertIn(message, result.stderr)
            self.assertIn("Original", result.stderr)
            self.assertNotIn("UNIQUE", result.stderr)
            self.assertEqual([saved], self.store.query("SELECT * FROM games"))
            games.forget(self.store, saved["id"])
        games.bookmark(self.store, "Original", "123")
        games.bookmark(self.store, "Original", "456")
        self.assertEqual(2, len(self.store.query("SELECT * FROM games")))

    def test_strict_steam_ids_and_links(self):
        self.assertEqual("1536610", games.app_id(STORE + "?campaign=123#page"))
        self.assertEqual("123", games.app_id("123"))
        for value in ("", "--x", "123/title", "0", "01", "4294967296", "steam://run/20", "1; echo",
                      "https://store.steampowered.com.evil/app/123/", "http://store.steampowered.com/app/1/"):
            with self.subTest(value=value), self.assertRaises(Problem):
                games.app_id(value)

    def test_xbox_keeps_only_safe_title_path(self):
        self.assertEqual(GAME, games.xbox_url(GAME + "?user=secret#private"))
        self.assertEqual(GAME.replace("/games/", "/launch/"),
                         games.xbox_url(GAME.replace("/games/", "/launch/")))
        for value in ("file:///tmp/game", "https://www.xbox.com/login", "--app=x",
                      GAME.replace("www.", "user:pw@"), GAME.replace("xbox.com", "xbox.com.evil"),
                      GAME.replace("sample-title", "%2E%2e"), GAME.replace("sample-title", "malicious%2Ffolder"),
                      GAME.replace("https:", "javascript:"), GAME.replace("games", "settings"), GAME + "/extra"):
            with self.subTest(value=value), self.assertRaises(Problem):
                games.xbox_url(value)

    def test_launch_only_passes_validated_app_id_and_sanitized_url(self):
        saved = games.bookmark(self.store, "サンプル", GAME + "?token=not-stored")
        self.assertEqual(GAME, games.library(self.store)["saved"][0]["target"])
        with patch.object(games, "_browser") as web, patch.object(games, "_run") as run:
            games.run_saved(self.store, saved["id"])
            web.assert_called_once_with(GAME, window=True)
            steam = games.bookmark(self.store, "OpenTTD", STORE)
            games.run_saved(self.store, steam["id"])
            run.assert_called_once_with(["/usr/bin/steam", "-applaunch", "1536610"])
            with self.assertRaises(Problem):
                games.launch(self.store, "steam", "--danger")
            with self.assertRaises(Problem):
                games.launch(self.store, "unknown", "1")
            self.assertEqual(1, run.call_count)
        with self.assertRaises(Problem):
            games.bookmark(self.store, "duplicate", "1536610")
        games.forget(self.store, saved["id"])
        with self.assertRaises(Problem):
            games.run_saved(self.store, saved["id"])

    def test_forget_unlists_local_game_and_preserves_app_and_bookmarks(self):
        apps = Applications(self.store)
        local_exe = pe(self.home / "Arcade.exe")
        app = apps.add(inspect_file(local_exe), game=True)
        local_id = games.library(self.store)["local"][0]["id"]
        self.assertEqual(app["id"], local_id)
        steam = games.bookmark(self.store, "OpenTTD", STORE)
        xbox = games.bookmark(self.store, "Cloud Title", GAME)

        games.forget(self.store, local_id)

        self.assertEqual([], games.library(self.store)["local"])
        preserved = self.store.get("apps", local_id)
        self.assertEqual(str(local_exe), preserved["path"])
        self.assertEqual(1, preserved["game"])
        self.assertTrue(local_exe.is_file())
        self.assertEqual({steam["id"], xbox["id"]},
                         {row["id"] for row in games.library(self.store)["saved"]})

        for missing in (local_id, "1536610", "heroic:example", "unknown-id"):
            with self.subTest(missing=missing), self.assertRaises(Problem):
                games.forget(self.store, missing)

        games.forget(self.store, steam["id"])
        self.assertEqual([xbox["id"]], [row["id"] for row in games.library(self.store)["saved"]])

    def test_saved_game_lookup_reports_ids_and_keeps_unknown_registration(self):
        saved = games.bookmark(self.store, "Demo", "123")
        with self.assertRaisesRegex(Problem, r"登録 ID missing のゲームがありません。games list"):
            games.forget(self.store, "missing")
        self.assertEqual(saved["id"], self.store.query("SELECT id FROM games")[0]["id"])
        with self.assertRaisesRegex(Problem, r"ゲーム ID missing が見つかりません。games list"):
            games.run_saved(self.store, "missing")
        games.forget(self.store, saved["id"])
        self.assertEqual([], self.store.query("SELECT id FROM games"))

    def test_host_launch_has_clean_home_environment_and_argv(self):
        with patch("subprocess.Popen") as popen:
            popen.return_value.wait.return_value = 0
            games.launch(self.store, "steam")
            args, kw = popen.call_args
            self.assertEqual((["/usr/bin/steam", "steam://open/games"],), args)
            self.assertFalse(kw.get("shell"))
            self.assertEqual(Path.home(), kw["cwd"])
            self.assertFalse(any(name.startswith("WINE") or name == "TEST_SECRET" for name in kw["env"]))
            popen.return_value.wait.return_value = 1
            with self.assertRaisesRegex(Problem, "終了値 1"):
                games.launch(self.store, "steam")

    def test_game_clients_inherit_a_locale_for_non_ascii_paths(self):
        for lang, override, expected in (
            (None, "ja_JP.UTF-8", "ja_JP.UTF-8"),
            ("", "ja_JP.UTF-8", "ja_JP.UTF-8"),
            ("fr_FR.UTF-8", "ja_JP.UTF-8", "fr_FR.UTF-8"),
            (None, None, None),
        ):
            with self.subTest(lang=lang, override=override), patch.dict(os.environ), patch("subprocess.Popen") as start:
                for key, value in (("LANG", lang), ("LC_ALL", override)):
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value
                start.return_value.wait.return_value = 0
                games.launch(self.store, "steam")
                child = start.call_args.kwargs["env"]
                self.assertEqual(child.get("LANG"), expected)
                self.assertEqual(child.get("LC_ALL"), override)
                self.assertEqual(os.environ.get("LANG"), lang)

    def test_managed_steam_checks_display_before_launch(self):
        display = subprocess.CompletedProcess(["/usr/bin/xdpyinfo"], 0, b"number of extensions: 1\n    RANDR\n")
        with patch.object(games, "steam_clients", return_value={"winharbor": ["launcher"]}), \
                patch.object(components, "validate"), patch.dict(os.environ, DISPLAY=":1"), \
                patch("os.access", return_value=True), patch.object(subprocess, "run", return_value=display) as probe, \
                patch.object(games, "_run") as launch:
            with self.assertRaisesRegex(Problem, "GLX"):
                games.launch(self.store, "steam")
            launch.assert_not_called()
            self.assertEqual(["/usr/bin/xdpyinfo"], probe.call_args.args[0])
            self.assertNotIn("TEST_SECRET", probe.call_args.kwargs["env"])
            display.stdout = b"number of extensions: 2\n    GLX\n    RANDR\n"
            games.launch(self.store, "steam", "42")
            launch.assert_called_once_with(["launcher", "-applaunch", "42"])

    def test_display_probe_is_optional_and_bounded(self):
        with patch.dict(os.environ, DISPLAY=":1"), patch("os.access", return_value=False) as access, \
                patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("xdpyinfo", 4)) as probe:
            games._check_steam_display()
            probe.assert_not_called()
            access.return_value = True
            with self.assertRaisesRegex(Problem, "接続"):
                games._check_steam_display()
            self.assertEqual(4, probe.call_args.kwargs["timeout"])

    def test_bootstrap_notice_is_specific_to_an_uninitialized_managed_launcher(self):
        clients = {"winharbor": ["launcher"]}
        self.assertFalse(games.steam_first_run({}))
        self.assertFalse(games.steam_first_run({"system": ["steam"], **clients}))
        self.assertTrue(games.steam_first_run(clients))
        program = self.home / ".local/share/Steam/steam.sh"
        program.parent.mkdir(parents=True)
        program.write_text("exit 0")
        self.assertTrue(games.steam_first_run(clients))
        program.chmod(0o700)
        self.assertFalse(games.steam_first_run(clients))

    def test_multiple_libraries_including_old_format_filter_helpers_and_partial_installs(self):
        root = self.home / ".local/share/Steam"
        folder = root / "steamapps"
        folder.mkdir(parents=True)
        extra = self.home / "別 ドライブ"
        second = self.home / "2"
        (folder / "libraryfolders.vdf").write_text(
            f'"LibraryFolders" {{ "0" {{ "path" "{root}" }} "1" {{ "path" "{extra}" '
            f'"apps" {{ "42" "500" }} }} // legacy\n"2" "{second}" }}')
        for drive, appid, title, state in [(root, 10, "Proton Experimental", 4), (extra, 42, "タイトル", 6),
                                           (second, 446, "Space", 4), (extra, 57, "Partial", 2)]:
            apps = drive / "steamapps"
            (apps / "common" / title).mkdir(parents=True)
            (apps / f"appmanifest_{appid}.acf").write_text(
                f'"AppState" {{ "appid" "{appid}" "StateFlags" "{state}" "name" "{title}" "installdir" "{title}" }}')
        (folder / "appmanifest_12.acf").write_text('"AppState" {')
        result = games.library(self.store)
        self.assertEqual(["446", "42"], [i["id"] for i in result["installed"]])
        self.assertEqual(1, len(result["errors"]))
        games.bookmark(self.store, "自分の名前", "42")
        result = games.library(self.store)
        self.assertEqual(1, len(result["installed"]))
        self.assertEqual("system", result["saved"][0]["client"])
        self.assertEqual(str(extra / "steamapps/common/タイトル"), result["saved"][0]["path"])

    def test_saved_steam_game_matches_installed_name_and_nickname(self):
        apps = self.home / ".local/share/Steam/steamapps"
        folder = apps / "common/Game"
        folder.mkdir(parents=True)
        (apps / "appmanifest_123.acf").write_text(
            '"AppState" { "appid" "123" "name" "The Original" "installdir" "Game" "StateFlags" "4" }')
        saved = games.bookmark(self.store, "Alias", "123")
        result = games.library(self.store)
        self.assertFalse(result["installed"])
        self.assertEqual(1, len(result["saved"]))
        item = result["saved"][0]
        for title in ("the original", "ORIGINAL", "Ａｌｉａｓ"):
            self.assertTrue(games.matches_name(item, search_key(title)), title)
        self.assertFalse(games.matches_name(item, search_key("unrelated")))
        self.assertEqual("Alias", item["name"])
        self.assertEqual(saved["id"], item["id"])
        self.assertEqual("123", item["target"])
        self.assertEqual("system", item["client"])
        self.assertEqual(str(folder), item["path"])
        self.assertNotIn("installed_name", self.store.query("SELECT * FROM games WHERE id=?", saved["id"])[0])
        self.assertTrue(games.matches_name({"name": "Other game"}, search_key("other")))

    def test_optional_steam_route_requires_a_unique_local_installed_title(self):
        apps = self.home / ".local/share/Steam/steamapps"
        sub = apps / "common/My Title/bin/ゲーム"
        sub.mkdir(parents=True)
        info = inspect_file(pe(sub / "試験.exe"))
        self.assertIsNone(games.game_for_file(self.store, info))
        self.assertIsNone(games.game_for_file(self.store, self.info))
        manifest = '"AppState" {{ "appid" "{}" "name" "Title" "installdir" "My Title" "StateFlags" "4" }}'
        (apps / "appmanifest_123.acf").write_text(manifest.format(123))
        with patch.object(subprocess, "Popen") as run:
            item = games.game_for_file(self.store, info)
            self.assertEqual(("123", "system"), (item["target"], item["client"]))
            games.bookmark(self.store, "保存した名前", "123")
            self.assertEqual("保存した名前", games.game_for_file(self.store, info)["name"])
            (apps / "appmanifest_456.acf").write_text(manifest.format(456))
            self.assertIsNone(games.game_for_file(self.store, info))
            run.assert_not_called()
        unknown = self.folder / "steamapps/common/My Title"
        unknown.mkdir(parents=True)
        self.assertIsNone(games.game_for_file(self.store, inspect_file(pe(unknown / "test.exe"))))

    def test_same_game_in_different_clients_routes_to_selected_copy_only(self):
        home = self.home / ".local/share/Steam/steamapps"
        second = self.home / ".var/app/com.valvesoftware.Steam/data/Steam/steamapps"
        for apps in (home, second):
            (apps / "common/Game").mkdir(parents=True)
            (apps / "appmanifest_123.acf").write_text(
                '"AppState" { "appid" "123" "name" "Title" "installdir" "Game" "StateFlags" "4" }')
        exe = inspect_file(pe(second / "common/Game/probe.exe"))
        with (patch.object(games, "steam_clients", return_value={"system": [], "flatpak": []}),
              patch.object(games, "_manifest", wraps=games._manifest) as read):
            result = games.game_for_file(self.store, exe)
            self.assertEqual("flatpak", result["client"])
            self.assertEqual("123", result["target"])
            read.assert_called_once_with(second / "appmanifest_123.acf")

    def test_launch_by_id_does_not_scan_other_manifests(self):
        folder = self.home / ".local/share/Steam/steamapps"
        (folder / "common/Game").mkdir(parents=True)
        for number in range(100, 110):
            (folder / f"appmanifest_{number}.acf").write_text(
                f'"AppState" {{ "appid" "{number}" "name" "Game" "installdir" "Game" "StateFlags" "4" }}')
        with (patch.object(games, "launch") as launch,
              patch.object(games, "_manifest", wraps=games._manifest) as read):
            games.run_saved(self.store, "106")
            read.assert_called_once_with(folder / "appmanifest_106.acf")
            launch.assert_called_once_with(self.store, "steam", "106", client="system")
            for invalid in ("../../106", "0106", "--open", "404"):
                with self.subTest(invalid=invalid), self.assertRaises(Problem):
                    games.run_saved(self.store, invalid)
            self.assertEqual(1, launch.call_count)

    def test_invalid_manifest_cannot_redirect_to_another_program(self):
        file = self.home / "appmanifest_1.acf"
        for appid, folder in [("2", "title"), ("1", "../outside"), ("1", "a\\b")]:
            file.write_text(f'"AppState" {{ "appid" "{appid}" "name" "x" "installdir" "{folder}" "StateFlags" "4" }}')
            with self.assertRaises(Problem):
                games._manifest(file)
        file.write_bytes(b"\0" * (2 * 1024**2 + 1))
        with self.assertRaises(Problem):
            games._vdf(file)
        file.unlink()
        os.mkfifo(file)
        with self.assertRaises(Problem):
            games._vdf(file)


class GamePaths(Case):
    def setUp(self):
        super().setUp()
        prefix = self.root / "prefix"
        folder = prefix / "drive_c/日本語 Folder/With spaces"
        folder.mkdir(parents=True)
        self.game = inspect_file(pe(folder / "Example.exe"))
        self.session = Wine("/opt/wine/bin/wine", "/opt/wine/bin/wineserver", "11.0").session(prefix, "win64")
        self.session.short_game_paths = True

    def test_keeps_ascii_tail_arguments_and_cwd(self):
        target = r"C:\____~42\With spaces\Example.exe"
        with patch.object(self.session, "_winepath", side_effect=[r"C:\____~42", self.game.path]) as convert, \
                patch.object(subprocess, "Popen") as start:
            self.session.start(self.game, ["値 1", "; $(file)"], None, 1)
            self.assertEqual([call("-s", r"C:\日本語 Folder"), call("-u", target)], convert.call_args_list)
            start.assert_called_once()
            self.assertEqual([self.session.wine.loader, target, "値 1", "; $(file)"], start.call_args.args[0])
            self.assertEqual(Path(self.game.path).parent, start.call_args.kwargs["cwd"])

    def test_skips_ascii_directories_and_ordinary_apps(self):
        info = inspect_file(pe(self.root / "日本語.exe"))
        drives = self.session.prefix / "dosdevices"
        drives.mkdir()
        (drives / "z:").symlink_to("/")
        with patch.object(self.session, "_winepath") as convert:
            self.assertEqual(info.path, self.session.command(info, [])[1])
            self.session.short_game_paths = False
            self.assertEqual(self.game.path, self.session.command(self.game, [])[1])
            convert.assert_not_called()

    def test_unavailable_or_wrong_alias_never_executes_that_alias(self):
        for responses in ([subprocess.TimeoutExpired("winepath", 1)], ["Z:\\FOLDER"], ["C:\\.."], ["C:\\A?B"],
                          ["C:\\O\nX"], ["C:\\日本語"], ["C:\\TEST", self.info.path]):
            with self.subTest(responses=responses), patch.object(self.session, "_winepath", side_effect=responses):
                self.assertEqual([self.session.wine.loader, self.game.path], self.session.command(self.game, []))

    def test_change_during_path_probe_stops_execution(self):
        def replace(*_):
            pe(Path(self.game.path), x64=False)
            raise OSError("unavailable")

        with patch.object(self.session, "_winepath", side_effect=replace), patch.object(subprocess, "Popen") as start:
            with self.assertRaisesRegex(Problem, "変更"):
                self.session.start(self.game, [], None, 1)
            start.assert_not_called()


class Components(Case):
    def test_source_identifies_the_same_client_for_checks_and_downloads(self):
        source = components.CATALOG["noto"].sources[0]
        download, check = source.request(), source.request("HEAD")
        self.assertEqual((download.get_method(), check.get_method()), ("GET", "HEAD"))
        for request in (download, check):
            self.assertEqual(request.full_url, source.url)
            self.assertEqual(request.get_header("User-agent"),
                             f"WinHarbor/{VERSION} (+https://github.com/AtsukiMC/WinHarbor)")

    def test_pinned_length_and_hash_are_both_required(self):
        data = b"small data"
        (self.home / "pkg").write_bytes(data)
        url = "https://example.com/pkg"
        digest = hashlib.sha256(data).hexdigest()
        for idx, (size, checksum) in enumerate([(2, digest), (500, digest), (len(data), "0" * 64)]):
            with self.assertRaises(Problem):
                components.fetch(components.Source(url, size, checksum), self.folder / str(idx), lambda n: None, self.home)
        target = self.folder / "new"
        components.fetch(components.Source(url, len(data), digest), target, lambda n: None, self.home)
        self.assertEqual(data, target.read_bytes())

    def test_unapproved_redirects_fail_before_fetch(self):
        for url in ("http://github.com/a", "https://github.com.fake", "https://name:password@github.com/a"):
            with self.assertRaises(Problem):
                components.SecureRedirect().redirect_request(None, None, 302, "", {}, url)

    def test_bad_download_does_not_change_existing_components(self):
        target = components.directory(self.store, "signatures")
        (self.home / components.CATALOG["signatures"].sources[0].name).write_bytes(b"faulty")
        with self.assertRaises(Problem):
            components.install(self.store, "signatures", local=self.home)
        self.assertFalse(target.exists())
        target.mkdir()
        sentinel = target / "keep"
        sentinel.write_text("test")
        with self.assertRaises(Problem):
            components.install(self.store, "signatures", local=self.home)
        self.assertEqual("test", sentinel.read_text())

    def test_gpu_choice_drops_cpu_renderers_device_identifiers_and_stale_selection(self):
        sample = """GPU0:
        deviceName = GPU A
        deviceType = PHYSICAL_DEVICE_TYPE_DISCRETE_GPU
        apiVersion = 1.4.329
        deviceUUID = not-for-logs
        driverInfo = 5.25
GPU1:
        deviceName = Software renderer
        deviceType = PHYSICAL_DEVICE_TYPE_CPU
        apiVersion = 1.4.300
"""
        cards = graphics._devices(sample)
        self.assertEqual([{"name": "GPU A", "type": "DISCRETE_GPU", "version": "1.4.329", "driver": "5.25"}], cards)
        with patch.object(graphics, "_detect", return_value=cards):
            with self.assertRaises(Problem):
                graphics.gpu(self.store, select="--invalid")
            self.assertFalse(graphics.gpu(self.store)["selected"])
            self.assertEqual("GPU A", graphics.gpu(self.store, select="GPU A")["selected"])
        with patch.object(graphics, "_detect", side_effect=Problem("missing")):
            self.assertEqual("missing", graphics.gpu(self.store)["message"])
            self.assertEqual("", graphics.gpu(self.store, select="")["selected"])

    def _directx_files(self, prefix):
        source = components.directory(self.store, "directx")
        original = b"MZ" + bytes(62) + b"Wine builtin DLL\0"
        destinations = []
        hashes = {}
        for relative in graphics.DLLS:
            src = source / relative
            src.parent.mkdir(parents=True, exist_ok=True)
            src.write_bytes(relative.encode())
            hashes[relative] = hashlib.sha256(src.read_bytes()).hexdigest()
            target = prefix / "drive_c/windows" / ("system32" if src.parent.name == "x64" else "syswow64") / src.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(original)
            destinations.append(target)
        return hashes, original, destinations

    def test_game_gpu_selection_survives_disconnect_and_probe_failure(self):
        env = self.envs.standard(create=True)
        prefix = self.store.paths.prefix(env["id"])
        session = Wine("/wine", "/server", "11.0").session(prefix, "win64")
        hashes, _, _ = self._directx_files(prefix)
        with (patch.object(graphics, "DLLS", hashes), patch.object(graphics, "_probe", return_value=True),
              patch.object(graphics, "_detect", return_value=[{"name": "GPU B"}]) as detect):
            graphics.gpu(self.store, select="GPU B")
            detect.reset_mock()
            on = graphics.launch_session(self.store, env, session, game=True)
            off = graphics.launch_session(self.store, env, session, game=False)
            detect.assert_called_once()
            filters = ("DXVK_FILTER_DEVICE_NAME", "VKD3D_FILTER_DEVICE_NAME")
            for setting in filters:
                self.assertEqual("GPU B", on.env[setting])
                self.assertNotIn(setting, off.env)
                self.assertNotIn(setting, os.environ)
            detect.return_value = [{"name": "GPU A"}]
            self.assertIn("自動", graphics.gpu(self.store)["message"])
            with patch("builtins.print") as warning:
                unplugged = graphics.launch_session(self.store, env, session, game=True)
            self.assertIn("自動", warning.call_args.args[0])
            self.assertTrue(all(key not in unplugged.env for key in filters))
            self.assertEqual("GPU B", graphics.selected_gpu(self.store))
            detect.side_effect = Problem("一覧を取得できません")
            with patch("builtins.print") as warning:
                uncertain = graphics.launch_session(self.store, env, session, game=True)
            self.assertIn("一覧を取得できません", warning.call_args.args[0])
            self.assertTrue(all(uncertain.env[key] == "GPU B" for key in filters))
            detect.side_effect = None
            detect.return_value = [{"name": "GPU A"}, {"name": "GPU B"}]
            restored = graphics.launch_session(self.store, env, session, game=True)
            self.assertTrue(all(restored.env[key] == "GPU B" for key in filters))
            graphics.gpu(self.store, select="")
            detect.reset_mock()
            auto = graphics.launch_session(self.store, env, session, game=True)
            self.assertTrue(all(key not in auto.env for key in filters))
            detect.assert_not_called()

    def test_directx_requires_recent_wine_and_does_not_persist_mounts(self):
        env = self.envs.standard(create=True)
        prefix = self.store.paths.prefix(env["id"])
        wine = Wine("/wine", "/server", "11.0")
        session = wine.session(prefix, "win64")
        with self.assertRaises(Problem):
            graphics.check(self.store, env, Wine("", "", "9.0"))
        hashes, original, destinations = self._directx_files(prefix)
        with (patch.object(graphics, "DLLS", hashes), patch.object(os, "access", return_value=True),
              patch.object(subprocess, "run") as probe):
            prepared = graphics.launch_session(self.store, env, session, game=True)
            self.assertEqual([*prepared.wrapper, "/usr/bin/true"], probe.call_args.args[0])
            ordinary = graphics.launch_session(self.store, env, session, game=False)
            self.assertEqual(ordinary.wrapper, prepared.wrapper)
            self.assertTrue(ordinary.env["WINEDLLOVERRIDES"].endswith("=b"))
            self.assertTrue(prepared.env["WINEDLLOVERRIDES"].endswith("=n"))
            self.assertEqual(len(hashes), prepared.wrapper.count("--ro-bind"))
            self.assertEqual("wow64", prepared.env["WINEARCH"])
            self.assertEqual("win64", session.env["WINEARCH"])
            self.assertNotIn("d3d12", session.env["WINEDLLOVERRIDES"])
            self.assertIn("d3d12", prepared.env["WINEDLLOVERRIDES"])
            self.assertNotIn("DXVK_FILTER_DEVICE_NAME", prepared.env)
            self.assertTrue(all(path.read_bytes() == original for path in destinations))
            probe.side_effect = subprocess.CalledProcessError(1, "bwrap")
            with self.assertRaisesRegex(Problem, "bubblewrap"):
                graphics.launch_session(self.store, env, session, game=True)
            with patch("builtins.print") as warning:
                self.assertIs(graphics.launch_session(self.store, env, session, game=False), session)
                self.assertIn("bubblewrap", warning.call_args.args[0])
            probe.side_effect = subprocess.CalledProcessError(1, "bwrap", stderr=b"Operation not permitted")
            with patch.object(components, "verify_file") as verify:
                self.assertIs(graphics.launch_session(self.store, env, session, game=False), session)
                verify.assert_not_called()
            probe.side_effect = None
            destinations[-1].write_bytes(b"user installed")
            with self.assertRaises(Problem):
                graphics.launch_session(self.store, env, session, game=True)
            destinations[-1].unlink()
            destinations[-1].symlink_to(self.exe)
            with self.assertRaises(Problem):
                graphics.launch_session(self.store, env, session, game=True)
            self.assertTrue(self.exe.is_file())

    def test_missing_steam_does_not_fall_back_to_arbitrary_commands(self):
        with patch.object(games, "steam_clients", return_value={}), patch.object(subprocess, "Popen") as run:
            with self.assertRaisesRegex(Problem, "Steam"):
                games.launch(self.store, "steam", "1")
            run.assert_not_called()
