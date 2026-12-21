"""Local games, package boundaries and owner-preserving launch requests."""

import json
import os
from pathlib import Path
from unittest.mock import patch

from support import Case, pe

from winharbor import diagnostics, game_scan, games, heroic
from winharbor.common import Problem, inspect_file


class Scan(Case):
    def test_scan_only_presents_real_game_candidates(self):
        unity = self.folder / "日本語 Test_Data"
        unity.mkdir()
        pe(unity / "tool.exe")
        for ignored in ("UnityCrashHandler64", "unins000", "CrashReportClient", "setup-x64", "dxsetup"):
            pe(self.folder / f"{ignored}.exe")
        (self.folder / "not-a-program.exe").write_text("not an executable")
        pe(self.folder / "library.exe", dll=True)
        pe(self.folder / "日本語 Test.exe", x64=False)
        pe(self.folder / "example.exe")
        (self.folder / "example.pck").touch()
        shipping = self.folder / "Story" / "Binaries" / "Win64"
        shipping.mkdir(parents=True)
        pe(shipping / "Story-Win64-Shipping.exe")
        (self.folder / "Engine").mkdir()
        pe(self.folder / "Engine/Utility.exe")
        (self.folder / "loop").symlink_to(self.folder)
        (self.folder / "elsewhere").symlink_to(self.home)
        (self.folder / "link.exe").symlink_to(self.exe)
        os.mkfifo(self.folder / "fifo.exe")
        with patch("subprocess.Popen") as start:
            report = game_scan.scan(self.folder)
            start.assert_not_called()
        found = report["candidates"]
        self.assertEqual({"アプリ Test", "日本語 Test", "example", "Story-Win64-Shipping"},
                         {item["name"] for item in found})
        self.assertIn(("日本語 Test", "x86", "Unity"), [(i["name"], i["arch"], i["detail"]) for i in found])
        self.assertIn("Godot", [item["detail"] for item in found])
        self.assertEqual("Story-Win64-Shipping", found[-1]["name"])
        self.assertTrue(report["notes"])
        self.assertEqual([], self.apps.list())

    def test_xbox_and_msix_are_not_presented_as_standalone_copies(self):
        for subdir, extras in (("XboxGames/製品/Content", ()), ("WindowsApps/Test", ()),
                               ("packed", ("AppxManifest.xml",)),
                               ("launcher", ("MicrosoftGame.config", "GameLaunchHelper.exe"))):
            folder = self.folder / subdir
            folder.mkdir(parents=True)
            for name in extras:
                (folder / name).touch()
            pe(folder / "Store.exe")
            self.assertEqual([game_scan.STORE_NOTE], game_scan.scan(folder)["notes"])
        (self.folder / "MicrosoftGame.config").touch()
        report = game_scan.scan(self.folder)
        self.assertEqual([str(self.exe)], [item["path"] for item in report["candidates"]])
        self.assertIn("GDK", report["candidates"][0]["detail"])
        self.assertIn(game_scan.STORE_NOTE, report["notes"])

    def test_windows_game_pass_content_is_distinct_from_an_ordinary_gdk_release(self):
        product = self.folder / "XboxGames" / "Example Game" / "Content" / "Bin"
        product.mkdir(parents=True)
        xbox = inspect_file(pe(product / "game.exe"))
        self.assertEqual("xbox-game", diagnostics.kind(xbox))
        self.assertEqual("Example Game", diagnostics.xbox_game_folder(xbox.path))
        self.apps.add(xbox, game=True)
        self.assertEqual([], games.local_games(self.store))
        (self.folder / "MicrosoftGame.config").touch()
        self.assertEqual("exe", diagnostics.kind(self.info))
        helper = inspect_file(pe(self.folder / "GameLaunchHelper.exe"))
        self.assertEqual("xbox-game", diagnostics.kind(helper))
        self.apps.add(helper, game=True)
        self.apps.add(self.info, game=True)
        self.assertEqual([self.info.path], [app["path"] for app in games.local_games(self.store)])

    def test_limits_and_root_selection(self):
        for folder in ("", self.home, self.exe, "/", "/proc", "/dev", "/sys"):
            with self.subTest(folder=folder), self.assertRaises(Problem):
                game_scan.scan(folder)
        for n in range(5):
            pe(self.folder / f"{n}.exe")
        with patch.object(game_scan, "MAX_GAMES", 3):
            report = game_scan.scan(self.folder)
            self.assertEqual(3, len(report["candidates"]))
            self.assertIn(game_scan.LIMIT_NOTE, report["notes"])
        with patch.object(game_scan, "MAX_ENTRIES", 1):
            report = game_scan.scan(self.folder)
            self.assertIn(game_scan.LIMIT_NOTE, report["notes"])
            # A package manifest could be among the unexamined entries.
            self.assertEqual([], report["candidates"])

    def test_package_markers_are_recognized_without_following_links(self):
        (self.folder / "AppxManifest.xml").symlink_to(self.home / "absent.xml")
        report = game_scan.scan(self.folder)
        self.assertEqual([], report["candidates"])
        self.assertEqual([game_scan.STORE_NOTE], report["notes"])

    def test_installer_not_listed_as_game(self):
        self.apps.add(self.info, game=True)
        self.apps.add(inspect_file(pe(self.folder / "Setup.exe")), game=True)
        local = games.library(self.store)["local"]
        self.assertEqual([str(self.exe)], [item["path"] for item in local])
        self.assertNotIn("args", local[0])


class Heroic(Case):
    def setUp(self):
        super().setUp()
        self.config = self.home / ".config/heroic"
        self.command = ["/usr/bin/heroic"]
        clients = patch.object(heroic, "clients", return_value={"native": (self.command, self.config)})
        clients.start()
        self.addCleanup(clients.stop)

    def save(self, runner, data):
        file = self.config / heroic.CATALOGS[runner][1]
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(data))
        return file

    def test_only_the_owning_store_receives_a_validated_id(self):
        self.assertFalse(heroic.has_library())
        self.save("legendary", {"Quail": {"install_path": str(self.folder), "title": "家 & 庭",
                                         "executable": "untrusted.exe", "args": "--other"}})
        self.assertTrue(heroic.has_library())
        selected = games.game_for_file(self.store, self.info)
        self.assertEqual(("家 & 庭", "Epic Games"), (selected["name"], selected["store"]))
        self.save("gog", {"installed": [{"appName": "1234", "install_path": str(self.folder)}]})
        self.save("nile", [{"id": "example-id", "path": str(self.folder)}])
        self.assertIsNone(games.game_for_file(self.store, self.info))
        library = games.library(self.store)
        self.assertEqual({"Epic Games", "GOG", "Amazon Games"}, {item["store"] for item in library["heroic"]})
        with patch.object(games, "_run") as start, patch.object(games, "_browser") as browser, \
                patch("winharbor.pc.Machine.xbox") as machine:
            for runner, app_id in (("legendary", "Quail"), ("gog", "1234"), ("nile", "example-id")):
                games.run_saved(self.store, f"heroic:native:{runner}:{app_id}")
                start.assert_called_with([*self.command, f"heroic://launch?appName={app_id}&runner={runner}"])
            machine.assert_not_called()
            browser.assert_not_called()
            self.save("legendary", {})
            with self.assertRaises(Problem):
                games.run_saved(self.store, selected["id"])
            self.assertEqual(3, start.call_count)

    def test_windows_sideload_only_matches_the_chosen_file(self):
        game = {"app_name": "custom-game", "runner": "sideload", "title": "追加したゲーム",
                "install": {"platform": "Windows", "executable": str(self.exe)}, "is_installed": True}
        self.save("sideload", {"games": [
            game,
            {**game, "app_name": "url", "browserUrl": "https://example.invalid"},
            {**game, "app_name": "removed", "is_installed": False},
            {**game, "app_name": "native", "install": {**game["install"], "platform": "Linux"}},
            {**game, "app_name": "missing", "install": {"platform": "Windows", "executable": "missing.exe"}},
        ]})
        target = "heroic:native:sideload:custom-game"
        self.assertEqual([target], [i["id"] for i in games.library(self.store)["heroic"]])
        self.assertEqual(target, games.game_for_file(self.store, self.info)["id"])
        self.assertIsNone(heroic.owner(self.exe.with_name("別のアプリ.exe")))
        self.assertEqual([*self.command, "heroic://launch?appName=custom-game&runner=sideload"],
                         heroic.command(target))
        self.exe.unlink()
        with self.assertRaises(Problem):
            heroic.command(target)

    def test_invalid_metadata_and_options_never_become_a_command(self):
        bad = {"install_path": str(self.folder)}
        self.save("legendary", {"also&arg=bad": bad, "--opt": bad, "ok": {**bad, "is_dlc": True},
                                "broad": {"install_path": str(self.home)}, "root": {"install_path": "/"},
                                "bad": {"install_path": "../folder"}, "malformed": "test"})
        file = self.save("nile", [])
        file.write_text("{broken")
        other = self.save("gog", {})
        other.unlink()
        other.symlink_to(file)
        with patch.object(games, "_run") as start:
            report = games.library(self.store)
            self.assertEqual([], report["heroic"])
            self.assertEqual(2, len(report["errors"]))
            self.assertNotIn("broken", str(report))
            for key in ("legendary:also&arg=bad", "legendary:--opt", "unknown:id", "nile:", "gog:1234"):
                with self.subTest(key=key), self.assertRaises(Problem):
                    games.run_saved(self.store, "heroic:native:" + key)
            start.assert_not_called()

    def test_oversize_and_offline_entries(self):
        self.save("nile", [{"id": "example", "path": str(Path(self.folder) / "unmounted")}])
        report = games.library(self.store)
        self.assertEqual([], report["heroic"])
        self.assertEqual([], report["errors"])
        with patch.object(heroic, "MAX_BYTES", 1):
            self.assertTrue(games.library(self.store)["errors"])
