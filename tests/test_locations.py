import os
import pwd
from pathlib import Path
from unittest.mock import patch

from support import Case

from winharbor import documents, drives
from winharbor.common import Problem
from winharbor.locations import (
    Folders,
    checked_path,
    document,
    document_args,
    windows_path,
)


class FolderTests(Case):
    def setUp(self):
        super().setUp()
        self.env = self.initialized()
        self.key = self.env["id"]
        self.prefix = self.envs.prefix(self.env)
        self.devices = self.prefix / "dosdevices"
        self.folders = Folders(self.envs)
        self.sample = self.folder / "一緒に編集 100% & $.txt"
        self.sample.write_text("original")

    def test_locate_home_in_another_environment(self):
        self.envs.set_default(self.key)
        extra = self.envs.create("別のアプリ")
        self.wait(self.jobs.submit(extra))
        address = "H:\\" + self.sample.relative_to(Path.home()).as_posix().replace("/", "\\")
        with self.assertRaises(Problem):
            self.folders.locate(None, address)

        self.folders.home_drive(extra["id"], connect=True)
        self.assertEqual(self.folders.locate(None, address), str(self.sample))
        self.assertEqual(self.envs.standard()["id"], self.key)
        with self.assertRaises(Problem):
            self.folders.locate(self.key, address)

    def test_locate_home_respects_existing_default_mapping(self):
        self.envs.set_default(self.key)
        extra = self.envs.create("別のアプリ")
        self.wait(self.jobs.submit(extra))
        self.folders.home_drive(extra["id"], connect=True)
        relative = self.sample.relative_to(Path.home())
        address = "H:\\" + relative.as_posix().replace("/", "\\")
        custom = self.home / "custom"
        other = custom / relative
        other.parent.mkdir(parents=True)
        other.write_text("different")
        link = self.devices / "h:"
        link.symlink_to(custom)

        with self.assertRaises(Problem):
            self.folders.locate(None, address)
        self.assertEqual(self.folders.locate(extra["id"], address), str(self.sample))

        custom.rename(self.home / "disconnected")
        with self.assertRaises(Problem):
            self.folders.locate(None, address)

    def test_existing_profile_links_and_home_route(self):
        self.assertTrue(windows_path(self.prefix, self.sample).startswith("Z:\\"))
        self.folders.home_drive(self.key, connect=True)
        self.assertTrue(self.folders.places(self.key)["managed"])
        self.assertTrue(self.folders.convert(self.key, self.sample).startswith("H:\\"))
        user = pwd.getpwuid(os.getuid()).pw_name
        profile = self.prefix / "drive_c/users" / user
        profile.mkdir(parents=True)
        (profile / "Documents").symlink_to(self.folder)
        expected = f"C:\\users\\{user}\\Documents"
        self.assertEqual(windows_path(self.prefix, self.sample), expected + "\\" + self.sample.name)
        item = next(entry for entry in self.folders.places(self.key)["items"] if entry["id"] == "Documents")
        self.assertEqual((item["shared"], item["path"], item["windows"]), (True, str(self.folder), expected + "\\"))
        self.folders.home_drive(self.key, connect=False)
        self.assertFalse((self.devices / "h:").is_symlink())
        self.assertEqual(self.sample.read_text(), "original")
        self.assertTrue((profile / "Documents").is_symlink())

    def test_windows_paths_round_trip_to_the_same_linux_file(self):
        for item in (self.sample, self.folder, self.prefix / "drive_c"):
            path = self.folders.convert(self.key, item)
            self.assertEqual(self.folders.locate(self.key, path), str(item))
        self.folders.home_drive(self.key, connect=True)
        target = self.folder / "Mixed Case.txt"
        target.touch()
        value = self.folders.convert(self.key, target)
        quoted = '"' + value.replace("Mixed Case.txt", "mixed case.TXT") + '"'
        self.assertEqual(self.folders.locate(self.key, quoted), str(target))
        (self.folder / "MIXED CASE.TXT").touch()
        with self.assertRaisesRegex(Problem, "複数"):
            self.folders.locate(self.key, quoted)

    def test_paste_keeps_a_full_width_space_and_never_trims_a_filename(self):
        short = self.folder / "資料"
        spaced = self.folder / "資料　"
        short.mkdir()
        spaced.mkdir()
        address = self.folders.convert(self.key, spaced)
        for value in (address, f'  "{address}"  '):
            with self.subTest(value=value):
                self.assertEqual(str(spaced), self.folders.locate(self.key, value))
        for suffix in (" ", "\t"):
            with self.subTest(suffix=suffix), self.assertRaises(Problem):
                self.folders.locate(self.key, self.folders.convert(self.key, short) + suffix)

    def test_case_matching_only_changes_reversible_single_utf16_units(self):
        drive = self.prefix / "drive_c"
        for name in ("Straße.txt", "oﬃce.txt", "ＦＩＬＥ.txt", "Kettle.txt", "𐐀A.txt", "ıdob.txt", "ſub.txt"):
            (drive / name).touch()
        self.assertEqual(str(drive / "Straße.txt"), self.folders.locate(self.key, r"C:\STRAßE.TXT"))
        self.assertEqual(str(drive / "ＦＩＬＥ.txt"), self.folders.locate(self.key, r"C:\ｆｉｌｅ.TXT"))
        for name in ("STRASSE.TXT", "STRAẞE.TXT", "office.txt", "Kettle.txt", "𐐨a.txt", "Idob.txt", "Sub.txt"):
            with self.subTest(name=name), self.assertRaises(Problem):
                self.folders.locate(self.key, "C:\\" + name)

    def test_find_a_unique_installation_by_path_without_switching_drives(self):
        self.envs.set_default(self.key)
        extra = self.envs.create("別のアプリ")
        self.wait(self.jobs.submit(extra))
        target = self.store.paths.prefix(extra["id"]) / "drive_c/日本語 & Test.txt"
        target.write_text("original")
        address = r"C:\日本語 & Test.txt"
        self.assertEqual(self.folders.locate(None, f'"{address}"'), str(target))
        self.assertEqual(self.folders.convert(None, target), address)
        self.assertEqual(self.envs.standard()["id"], self.key)
        with self.assertRaises(Problem):
            self.folders.locate(self.key, address)
        primary = self.prefix / "drive_c" / target.name
        primary.write_text("default")
        self.assertEqual(self.folders.locate(None, address), str(primary))
        self.envs.set_default(separate=True)
        with self.assertRaisesRegex(Problem, "複数"):
            self.folders.locate(None, address)
        self.assertEqual(self.folders.locate(extra["id"], address), str(target))
        self.envs.archive(extra["id"])
        self.assertEqual(self.folders.locate(None, address), str(primary))
        with self.assertRaises(Problem):
            self.folders.convert(None, target)

    def test_unsupported_case_equivalence_does_not_fall_through_to_another_drive(self):
        self.envs.set_default(self.key)
        alternate = self.envs.create("別のアプリ")
        self.wait(self.jobs.submit(alternate))
        (self.prefix / "drive_c/Straße.txt").touch()
        other = self.store.paths.prefix(alternate["id"]) / "drive_c/STRASSE.TXT"
        other.touch()
        address = r"C:\STRASSE.TXT"
        with self.assertRaisesRegex(Problem, "保存先を選"):
            self.folders.locate(None, address)
        self.assertEqual(str(other), self.folders.locate(alternate["id"], address))

    def test_never_search_other_drives_for_malformed_input(self):
        self.envs.set_default(self.key)
        for invalid in ("..", r"\\remote\share", r"C:\..\test", r"C:\Windows\CON", "Z:\\not-here"):
            with self.subTest(invalid=invalid), self.assertRaises(Problem):
                self.folders.locate(None, invalid)

    def test_automatic_lookup_never_switches_between_different_projects_on_p(self):
        self.envs.set_default(self.key)
        extra = self.envs.create("別のアプリ")
        self.wait(self.jobs.submit(extra))
        other = self.home / "別のプロジェクト"
        other.mkdir()
        second = other / self.sample.name
        second.write_text("別の原稿")
        self.folders.pin(extra["id"], drives.selection(self.store, other))
        address = "P:\\" + self.sample.name
        self.assertEqual(str(second), self.folders.locate(None, address))
        self.folders.pin(self.key, drives.selection(self.store, self.folder))
        self.assertEqual(str(self.sample), self.folders.locate(self.key, address))
        self.assertEqual(str(second), self.folders.locate(extra["id"], address))
        with self.assertRaisesRegex(Problem, "複数"):
            self.folders.locate(None, address)
        self.folder.rename(self.home / "移動後")
        with self.assertRaisesRegex(Problem, "複数"):
            self.folders.locate(None, address)
        self.assertEqual(str(second), self.folders.locate(extra["id"], address))

    def test_locate_rejects_remote_paths_devices_and_unknown_drives(self):
        for value in ("", "C:windows", "C:/windows/../", "file:///tmp/example", r"\\computer\share",
                      r"\\?\C:\windows", r"C:\nul", r"X:\missing", r"C:\part:stream", r"Z:\dev\null"):
            with self.subTest(value=value), self.assertRaises(Problem):
                self.folders.locate(self.key, value)
        drive = self.prefix / "drive_c"
        (drive / "outside").symlink_to(self.folder)
        (self.devices / "z:").unlink()
        for value in (r"Z:\tmp", r"C:\outside"):
            with self.assertRaises(Problem):
                self.folders.locate(self.key, value)

    def test_never_replace_other_or_recreated_drives(self):
        reserved = self.devices / "h::"
        reserved.symlink_to("not-mounted")
        with self.assertRaises(Problem):
            self.folders.home_drive(self.key, connect=True)
        self.assertEqual(reserved.readlink(), Path("not-mounted"))
        reserved.unlink()
        self.folders.home_drive(self.key, connect=True)
        replacement = self.devices / "replacement"
        replacement.symlink_to(self.home)
        replacement.replace(self.devices / "h:")
        for connect in (False, True):
            with self.assertRaises(Problem):
                self.folders.home_drive(self.key, connect=connect)
        self.assertTrue((self.devices / "h:").is_symlink())
        self.assertFalse(self.folders.places(self.key)["managed"])

    def test_keep_a_restricted_prefix_and_active_prefix_unchanged(self):
        (self.devices / "z:").unlink()
        with self.assertRaises(Problem):
            windows_path(self.prefix, self.sample)
        self.assertEqual(windows_path(self.prefix, self.prefix / "drive_c"), "C:\\")
        with self.envs.lease(self.key, shared=True), self.assertRaises(Problem):
            self.folders.home_drive(self.key, connect=True)
        self.assertFalse(os.path.lexists(self.devices / "h:"))

    def test_pinned_project_uses_a_short_drive_and_survives_archiving(self):
        saved = drives.selection(self.store, self.folder)
        project = self.folders.pin(self.key, saved)
        self.assertEqual(("P", True, True), (project["letter"], project["managed"], project["available"]))
        self.assertEqual(project, self.folders.pin(self.key, saved))
        self.assertEqual("P:\\" + self.sample.name, self.folders.convert(self.key, self.sample))
        self.assertEqual(str(self.sample), self.folders.locate(self.key, "p:\\" + self.sample.name))
        sub = self.folder / "sub"
        sub.mkdir()
        self.folders.pin(self.key, drives.selection(self.store, sub))
        self.assertEqual("Q:\\", self.folders.convert(self.key, sub))
        self.assertEqual(["Q:\\", "P:\\" + self.sample.name], document_args(
            self.prefix, [document(sub), document(self.sample)], store=self.store))
        self.envs.archive(self.key)
        self.envs.archive(self.key, restore=True)
        self.assertEqual(project, next(item for item in self.folders.places(self.key)["items"]
                                       if item.get("letter") == "P"))
        self.folders.unpin(self.key, "P:", expected=project)
        self.assertFalse(os.path.lexists(self.devices / "p:"))
        self.assertEqual("original", self.sample.read_text())
        self.assertTrue((self.devices / "q:").is_symlink())
        self.envs.archive(self.key)
        self.envs.purge(self.key, self.key)
        self.assertTrue(sub.is_dir())
        self.assertEqual("original", self.sample.read_text())
        self.assertFalse(self.store.query("SELECT key FROM preferences WHERE key GLOB 'drive:*'"))

    def test_documents_in_a_pinned_folder_use_only_windows_visible_components(self):
        project = self.home / "資料: 2026"
        project.mkdir()
        note = project / "原稿.txt"
        note.write_text("原稿")
        with self.assertRaises(Problem):
            document_args(self.prefix, [document(note)], store=self.store)
        self.folders.pin(self.key, drives.selection(self.store, project))
        selected = documents.Selection.authorized(".txt", note, multiple=False)
        self.assertEqual([r"P:\原稿.txt"], document_args(self.prefix, selected.files, store=self.store))
        self.assertEqual(str(note), self.folders.locate(self.key, r"P:\原稿.txt"))
        invalid = project / "別:原稿.txt"
        invalid.touch()
        with self.assertRaises(Problem):
            documents.Selection.authorized(".txt", invalid, multiple=False)

    def test_pinned_profile_folder_shows_the_same_windows_path_it_copies(self):
        profile = self.prefix / "drive_c/users" / pwd.getpwuid(os.getuid()).pw_name
        profile.mkdir(parents=True)
        (profile / "Documents").symlink_to(self.folder)
        self.folders.pin(self.key, drives.selection(self.store, self.folder))
        docs = next(item for item in self.folders.places(self.key)["items"] if item["id"] == "Documents")
        self.assertEqual(self.folders.convert(self.key, self.folder), docs["windows"])

    def test_profile_shortcut_can_hide_an_unrepresentable_parent(self):
        user = pwd.getpwuid(os.getuid()).pw_name
        profile = self.prefix / "drive_c/users" / user
        profile.mkdir(parents=True)
        subfolder = self.folder / "原稿: 12月"
        subfolder.mkdir()
        note = subfolder / "本文.txt"
        note.write_text("原稿")
        (profile / "Desktop").symlink_to(self.folder)
        (profile / "Documents").symlink_to(subfolder)
        expected = f"C:\\users\\{user}\\Documents\\本文.txt"
        self.assertEqual([expected], document_args(self.prefix, [document(note)]))
        self.assertEqual(str(note), self.folders.locate(self.key, expected))

    def test_document_argument_rejects_drive_retargeted_after_route_lookup(self):
        self.folders.pin(self.key, drives.selection(self.store, self.folder))
        stale_routes = drives.routes(self.store, self.prefix)
        replacement = self.home / "別のフォルダー"
        replacement.mkdir()
        # A hard link keeps the identity unchanged. The selected path must
        # still match so subsequent saves reach the intended directory.
        (replacement / self.sample.name).hardlink_to(self.sample)
        selected = document(self.sample)
        self.assertEqual("P:\\" + self.sample.name,
                         checked_path(self.prefix, self.sample, tuple(selected["identity"]), stale_routes))
        link = self.devices / "p:"
        link.unlink()
        link.symlink_to(replacement)
        with patch.object(drives, "routes", return_value=stale_routes), self.assertRaises(Problem):
            document_args(self.prefix, [selected], store=self.store)

    def test_folder_buttons_reject_a_replacement_at_the_same_path(self):
        pinned = self.folders.pin(self.key, drives.selection(self.store, self.folder))
        self.assertEqual(self.folder, self.folders.checked_folder(self.key, pinned))
        self.folder.rename(self.home / "移動後")
        self.folder.mkdir()
        with self.assertRaises(Problem):
            self.folders.checked_folder(self.key, pinned)

    def test_pinning_does_not_replace_or_remove_foreign_drives(self):
        (self.devices / "p::").symlink_to("not-mounted")
        (self.devices / "q:").symlink_to(self.folder)
        saved = self.folders.pin(self.key, drives.selection(self.store, self.folder))
        self.assertEqual("R", saved["letter"])
        link = self.devices / "r:"
        replacement = self.devices / "other"
        replacement.symlink_to(self.home)
        replacement.replace(link)
        self.assertFalse(self.folders.convert(self.key, self.sample).startswith("R:"))
        with self.assertRaises(Problem):
            self.folders.unpin(self.key, "R", expected=saved)
        self.assertIn("一覧から外しました", self.folders.unpin(self.key, "r:"))
        for name in ("p::", "q:", "r:"):
            self.assertTrue((self.devices / name).is_symlink())
        self.assertEqual(self.home, link.resolve())
        for letter in ("p", "q:", "C:", "Z", "../r", "rp", ""):
            with self.assertRaises(Problem):
                self.folders.unpin(self.key, letter)

    def test_pin_requires_the_chosen_directory_and_an_idle_environment(self):
        for invalid in (self.sample, self.home, self.store.paths.prefixes, Path("/"), Path("/dev"), self.root):
            with self.assertRaises(Problem):
                drives.selection(self.store, invalid)
        saved = drives.selection(self.store, self.folder)
        with self.envs.lease(self.key, shared=True), self.assertRaises(Problem):
            self.folders.pin(self.key, saved)
        moved = self.folder.with_name("moved")
        self.folder.rename(moved)
        self.folder.mkdir()
        with self.assertRaises(Problem):
            self.folders.pin(self.key, saved)
        self.assertFalse(os.path.lexists(self.devices / "p:"))
        pinned = self.folders.pin(self.key, drives.selection(self.store, moved))
        moved.rename(self.home / "new")
        self.assertFalse(drives.routes(self.store, self.prefix))
        with self.assertRaises(Problem):
            self.folders.locate(self.key, "P:\\")
        self.folders.unpin(self.key, pinned["letter"])
        self.assertFalse(os.path.lexists(self.devices / "p:"))
        self.assertEqual("original", (self.home / "new" / self.sample.name).read_text())

    def test_renamed_or_unrepresentable_file_is_not_misrouted(self):
        selected = document(self.sample)
        self.sample.write_text("changed while waiting")
        with self.assertRaises(Problem):
            document_args(self.prefix, [selected])
        for bad_name in ("NUL.txt", "conflict:stream", "two\\names", "a.", "trailing "):
            item = self.home / bad_name
            item.touch()
            with self.assertRaises(Problem):
                windows_path(self.prefix, item)
        with self.assertRaises(Problem):
            document("/dev/null")

    def test_pass_temporary_paths_as_discrete_arguments(self):
        app = self.apps.add(self.info, environment=self.key, args=["--edit"])
        result = self.wait(self.jobs.run(app, files=[self.sample, self.folder]))
        self.assertEqual("done", result["phase"])
        expected = [windows_path(self.prefix, item) for item in (self.sample, self.folder)]
        launch = next(item for item in self.trace(self.env) if item["args"][0] == str(self.exe))
        self.assertEqual([str(self.exe), "--edit", *expected], launch["args"])
        self.assertEqual(self.store.get("apps", app["id"])["args"], app["args"])
        self.assertNotIn(self.sample.name.encode(), self.store.filename.read_bytes())
