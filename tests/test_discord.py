"""Windows Discord setup, first launch, and file ownership boundaries."""

import hashlib
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, call, patch

from support import Case, pe

from winharbor import diagnostics, discord
from winharbor.common import Problem, digest, inspect_file, locked
from winharbor.locations import profile_path


class WindowsDiscord(Case):
    def setUp(self):
        super().setUp()
        (self.home / "version").write_text("11.0")
        self.setup = inspect_file(pe(self.folder / "DiscordSetup (2).EXE", x64=False))

    def plan(self):
        known = replace(discord.RELEASES[0], installer=digest(self.setup))
        with patch.object(discord, "RELEASES", (known,)):
            plan = discord.plan(self.store, self.setup)
            self.assertEqual(plan.release, known)
        return plan

    def test_names_only_offer_help(self):
        self.assertEqual(diagnostics.kind(self.setup), "discord")
        self.assertEqual(diagnostics.kind(inspect_file(pe(self.folder / "Discord.exe"))), "exe")
        self.assertNotIn(diagnostics.kind(inspect_file(pe(self.folder / "DiscordPTBSetup.exe"))), {"discord"})
        with self.assertRaisesRegex(Problem, "ファイル名"):
            discord.plan(self.store, self.setup)
        self.assertFalse(self.envs.list())
        self.assertFalse(self.jobs.list())

    def test_changed_program_never_installs_dependencies(self):
        plan = self.plan()
        with Path(self.setup.path).open("ab") as stream:
            stream.write(b"changed")
        with self.assertRaisesRegex(Problem, "変更"):
            discord.install(self.store, plan)
        self.assertFalse(self.envs.list())
        self.assertFalse(self.jobs.list())

    def test_unknown_release_requires_a_valid_publisher_before_creating_a_prefix(self):
        with (patch.object(discord, "description", return_value="Discord - https://discord.com/"),
              patch.object(discord.components, "installed", return_value=True),
              patch.object(discord.components, "authenticode", return_value="CN=Discord Inc.,O=Other,C=US") as verify):
            plan = discord.plan(self.store, self.setup)
            self.assertIsNone(plan.release)
            with self.assertRaisesRegex(Problem, "署名"):
                discord.install(self.store, plan)
            verify.assert_called_once()
            self.assertFalse(verify.call_args.kwargs["msix"])
        self.assertFalse(self.envs.list())

    def test_concurrent_installation_is_rejected_before_creating_an_environment(self):
        with (locked(self.store.paths.locks / "discord-setup.lock"),
              self.assertRaisesRegex(Problem, "別の画面")):
            discord.install(self.store, self.plan())
        self.assertFalse(self.envs.list())

    def test_never_adopt_existing_name_or_reuse_an_archived_environment(self):
        self.envs.create("Discord")
        before = self.envs.standard(create=True)
        dedicated = discord._environment(self.store, "system")
        self.assertEqual(dedicated["name"], "Discord (2)")
        self.assertEqual(dedicated, discord._environment(self.store, "system"))
        self.envs.archive(dedicated["id"])
        self.assertNotEqual(discord._environment(self.store, "system")["id"], dedicated["id"])
        self.assertEqual(before, self.envs.standard())

    def test_first_run_is_restricted_to_the_managed_app_and_pending_database(self):
        managed = discord._environment(self.store, "system")
        for env in (self.envs.create("通常用"), managed):
            prefix = self.store.paths.prefix(env["id"])
            root = discord.directory(prefix)
            version = root / "app-1.0.9273"
            version.mkdir(parents=True)
            info = inspect_file(pe(version / "Discord.exe"))
            self.assertFalse(discord.first_run(self.store, prefix, info))
            (version / "installer.db").touch()
            self.assertEqual(discord.first_run(self.store, prefix, info), env == managed)
            self.assertFalse(discord.first_run(self.store, prefix, inspect_file(pe(root / "Discord.exe"))))
            (root / "installer.db").touch()
            self.assertFalse(discord.first_run(self.store, prefix, info))

    def test_window_default_preserves_explicit_preferences_and_other_prefixes(self):
        managed = discord._environment(self.store, "system")
        for env in (self.envs.create("通常用"), managed):
            prefix = self.store.paths.prefix(env["id"])
            folder = discord.directory(prefix) / "app-1.0.9273"
            folder.mkdir(parents=True)
            info = inspect_file(pe(folder / "Discord.exe"))
            session = Mock(prefix=prefix)
            snapshot = prefix / "user.reg"
            snapshot.write_text('[Other]\n"Decorated"="N"\n')
            discord.prepare_window(self.store, session, info, 1)
            if env != managed:
                session._setup.assert_not_called()
                continue
            self.assertEqual(session._helper.call_args_list, [
                call("reg", "add", r"HKCU\Software\Wine\AppDefaults\Discord.exe\X11 Driver",
                     "/v", option, "/d", "N") for option in ("Decorated", "ClientSideGraphics")
            ])
            self.assertEqual(session._setup.call_args_list, [call(session._helper.return_value, 1)] * 2)
            session.reset_mock()
            key = r'[Software\\Wine\\AppDefaults\\discord.exe\\X11 Driver] 1'
            snapshot.write_text(key + '\n"Decorated"="N"\n')
            discord.prepare_window(self.store, session, info, 1)
            session._helper.assert_called_once_with(
                "reg", "add", r"HKCU\Software\Wine\AppDefaults\Discord.exe\X11 Driver",
                "/v", "ClientSideGraphics", "/d", "N")
            session.reset_mock()
            for value in ("Y", "N"):
                snapshot.write_text(key + f'\n"Decorated"="{value}"\n"clientsideGRAPHICS"="{value}"\n')
                discord.prepare_window(self.store, session, info, 1)
                session._setup.assert_not_called()

    def test_resize_frame_only_changes_an_idle_dedicated_stock_palette(self):
        env = discord._environment(self.store, "system")
        prefix = self.store.paths.prefix(env["id"])
        folder = discord.directory(prefix) / "app-1.0.9273"
        folder.mkdir(parents=True)
        info = inspect_file(pe(folder / "Discord.exe"))
        session = Mock(prefix=prefix)
        snapshot = prefix / "user.reg"
        stock = (r'[Control Panel\\Colors]' + "\n" +
                 "".join(f'"{name}"="{value}"\n' for name, (value, _) in discord.FRAME_COLORS.items()))
        with patch.object(discord.registry, "import_settings") as write:
            snapshot.write_text(stock)
            discord.prepare_window(self.store, session, info, 1)
            session.wait_server.assert_called_once_with(timeout=1)
            write.assert_called_once()
            colors = write.call_args.args[1][discord.COLORS]
            self.assertEqual(colors["ButtonFace"], '"36 37 41"')
            self.assertNotIn("Window", colors)
            write.reset_mock()
            snapshot.write_text(stock.replace("245 245 245", "123 45 67"))
            discord.prepare_window(self.store, session, info, 1)
            snapshot.write_text(stock)
            session.wait_server.side_effect = Problem("busy")
            discord.prepare_window(self.store, session, info, 1)
            session.wait_server.side_effect = None
            self.envs.set_default(env["id"])
            discord.prepare_window(self.store, session, info, 1)
            write.assert_not_called()

    def test_phoenix_is_discoverable_but_never_replaces_the_classic_client(self):
        env = self.initialized()
        prefix = self.store.paths.prefix(env["id"])
        root = discord.directory(prefix)
        folders = ("app-1.0.9273", "phoenix-1.2.3", "phoenix-backup")
        for folder in folders:
            (root / folder).mkdir(parents=True)
        classic, phoenix, invalid = (pe(root / folder / "Discord.exe") for folder in folders)
        (root / "phoenix-2.0.0").symlink_to(invalid.parent)
        self.assertEqual([classic], list(discord.clients(prefix)))
        self.assertCountEqual([classic, phoenix], discord.discover_clients(prefix))
        self.assertFalse(discord.is_client(prefix, phoenix))
        items, warnings = self.apps.scan([env], menu_only=True)
        self.assertFalse(warnings)
        self.assertIn(("Discord Phoenix", str(phoenix)), [(item.name, item.path) for item in items])

    def test_dont_overwrite_shortcuts_or_follow_replaced_install_paths(self):
        session = Mock(prefix=self.root / "private")
        desktop = profile_path(session.prefix) / "Desktop"
        desktop.mkdir(parents=True)
        shortcut = desktop / "Discord.lnk"
        shortcut.write_bytes(b"existing")
        with self.assertRaisesRegex(Problem, "ショートカット"):
            discord.before_setup(session, None)
        self.assertEqual(shortcut.read_bytes(), b"existing")
        root = discord.directory(session.prefix)
        root.parent.mkdir(parents=True)
        root.symlink_to(self.folder)
        with self.assertRaisesRegex(Problem, "上書き"):
            discord.before_setup(session, None)
        session.prepare_squirrel.assert_not_called()

    def test_recovery_verifies_the_exact_program_and_sibling_files(self):
        prefix = self.root / "private"
        root = discord.directory(prefix)
        version = root / ("app-" + discord.RELEASES[0].version)
        (version / "resources").mkdir(parents=True)
        pe(version / "Discord.exe")
        (version / "resources/app.asar").write_bytes(b"test package")
        (version / "updater.node").write_bytes(b"test updater")
        (root / "app-8.8.8").symlink_to(version)
        def sha(name):
            return hashlib.sha256((version / name).read_bytes()).hexdigest()

        release = replace(discord.RELEASES[0], program=sha("Discord.exe"), archive=sha("resources/app.asar"),
                          updater=sha("updater.node"))
        plan = discord.Plan(self.setup, release.installer, "system", (), release)
        client = discord._client(self.store, prefix, plan)
        self.assertEqual(client.path, str(version / "Discord.exe"))
        (version / "resources/app.asar").write_bytes(b"replacement")
        with self.assertRaisesRegex(Problem, "内容"):
            discord._client(self.store, prefix, plan)
        self.assertFalse(self.apps.list())
