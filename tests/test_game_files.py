"""Protect game folders, user data and DLLs when temporary mounts are unavailable."""

import hashlib
import subprocess
from pathlib import PureWindowsPath
from unittest.mock import patch

from support import Case, pe

from winharbor import game_files, graphics
from winharbor.common import Problem, inspect_file


class LocalGame(Case):
    def setUp(self):
        super().setUp()
        self.prefix = self.root / "prefix"
        (self.prefix / "drive_c").mkdir(parents=True)
        self.libraries = {}
        for arch in ("x64", "x32"):
            path = self.root / arch / "dxgi.dll"
            path.parent.mkdir()
            path.write_bytes(arch.encode())
            self.libraries[path] = hashlib.sha256(path.read_bytes()).hexdigest()

    def launch(self, info=None):
        with patch("builtins.print"):
            target = game_files.executable(self.prefix, info or self.info, self.libraries)
        path = PureWindowsPath(target)
        self.assertEqual("C:\\", path.anchor)
        return (self.prefix / "drive_c").joinpath(*path.parts[1:])

    def test_aliases_are_stable_per_game_and_use_the_right_architecture(self):
        second = pe(self.folder / "Game32.exe", x64=False)
        first = self.launch()
        other = self.launch(inspect_file(second))
        self.assertEqual(self.exe, first.resolve())
        self.assertEqual(second, other.resolve())
        self.assertNotEqual(first.parent, other.parent)
        self.assertEqual(b"x64", first.with_name("dxgi.dll").read_bytes())
        self.assertEqual(b"x32", other.with_name("dxgi.dll").read_bytes())
        self.assertFalse(self.exe.with_name("dxgi.dll").exists())
        save = first.with_name("save.dat")
        save.write_bytes(b"progress")
        self.assertEqual(first, self.launch())
        self.assertEqual(b"progress", save.read_bytes())

    def test_layout_preserves_sibling_data_and_skips_symbolic_links(self):
        folder = self.folder / "Binaries/Win64"
        assets = self.folder / "Data"
        assets.mkdir()
        folder.mkdir(parents=True)
        exe = inspect_file(pe(folder / "Game.exe"))
        (folder / "not-a-file").symlink_to(self.home)
        (assets / "map").write_text("terrain")
        target = self.launch(exe)
        self.assertEqual("terrain", (target.parents[2] / "Data/map").read_text())
        self.assertFalse(target.with_name("not-a-file").is_symlink())
        target.unlink()
        target.symlink_to(self.exe)
        with self.assertRaisesRegex(Problem, "保護"):
            self.launch(exe)

    def test_existing_game_libraries_and_replaced_copies_are_never_overwritten(self):
        library = self.folder / "DXGI.dll"
        library.write_bytes(b"shipped")
        with self.assertRaisesRegex(Problem, "独自"):
            self.launch()
        self.assertEqual(b"shipped", library.read_bytes())
        library.unlink()
        library.symlink_to(self.exe)
        with self.assertRaisesRegex(Problem, "独自"):
            self.launch()
        library.unlink()
        copy = self.launch().with_name("dxgi.dll")
        copy.write_bytes(b"user-changed")
        with self.assertRaisesRegex(Problem, "内容が変わりました"):
            self.launch()
        self.assertEqual(b"user-changed", copy.read_bytes())

    def test_bad_copy_cannot_leave_a_partial_dll(self):
        source = next(iter(self.libraries))
        source.write_bytes(b"truncated")
        with self.assertRaisesRegex(Problem, "内容が変わりました"):
            self.launch()
        self.assertFalse(list(self.prefix.rglob("*.dll")))
        source.write_bytes(b"x64")
        self.assertTrue(self.launch().with_name("dxgi.dll").is_file())

    def test_no_unrelated_files_from_downloads_or_user_home(self):
        folder = self.home / "Downloads"
        folder.mkdir()
        exe = inspect_file(pe(folder / "Game.exe"))
        pe(folder / "Other.exe")
        (folder / "Other.dll").write_text("unrelated")
        target = self.launch(exe)
        self.assertEqual({"Game.exe", "dxgi.dll"}, {p.name for p in target.parent.iterdir()})

    def test_localized_downloads_are_not_an_application_directory(self):
        alias = self.home / "Téléchargements"
        alias.symlink_to(self.folder, target_is_directory=True)
        self.envs.set_default(separate=True)
        original = self.apps.add(self.info, share=True)
        other = inspect_file(pe(self.folder / "Other.exe"))
        (self.folder / "Private.txt").write_text("unrelated")
        (self.folder / "dxgi.dll").write_bytes(b"not part of this game")
        with patch("winharbor.locations.download_folder", return_value=alias):
            self.assertEqual(original, self.apps.suggest(self.info)[1])
            self.assertEqual((None, None), self.apps.suggest(other))
            with self.assertRaisesRegex(Problem, "専用"):
                self.apps.add(other, share=True)
            target = self.launch()
            self.assertEqual({self.exe.name, "dxgi.dll"}, {p.name for p in target.parent.iterdir()})
            self.assertEqual(b"x64", target.with_name("dxgi.dll").read_bytes())
            self.assertEqual(b"not part of this game", (self.folder / "dxgi.dll").read_bytes())

    def test_asset_update_does_not_force_deleting_data_after_relaunch(self):
        asset = self.folder / "map.dat"
        asset.write_bytes(b"data")
        target = self.launch()
        asset.unlink()
        self.assertEqual(target, self.launch())
        asset.write_bytes(b"new")
        self.assertEqual(b"new", self.launch().with_name(asset.name).read_bytes())

    def test_atomic_save_replaces_the_link_and_survives_relaunch(self):
        # MoveFileExW(REPLACE_EXISTING) replaces the directory entry, not
        # the link target. A second launch must use the game's new file.
        saves = [self.folder / name for name in ("スロット 1.SAV", "settings.ini", "save.dat")]
        for source in saves:
            source.write_text("original")
        target = self.launch()
        for source in saves:
            slot = target.with_name(source.name)
            self.assertTrue(slot.is_symlink())
            temp = slot.with_suffix(".tmp")
            temp.write_text("progress")
            temp.replace(slot)
            self.assertFalse(slot.is_symlink())
        self.assertEqual(target, self.launch())
        for source in saves:
            self.assertEqual("original", source.read_text())
            self.assertEqual("progress", target.with_name(source.name).read_text())

        # An update to the original must not overwrite the private save,
        # or be overwritten by a guessed synchronization direction.
        saves[0].write_text("changed elsewhere")
        with patch("builtins.print") as output:
            game_files.executable(self.prefix, self.info, self.libraries)
        messages = "\n".join(call.args[0] for call in output.call_args_list)
        self.assertIn(str(target.parent), messages)
        self.assertIn(str(self.folder), messages)
        self.assertEqual("changed elsewhere", saves[0].read_text())
        self.assertEqual("progress", target.with_name(saves[0].name).read_text())

    def test_wine_distinct_asset_names_keep_separate_links(self):
        for name in ("Straße.dat", "STRASSE.dat"):
            (self.folder / name).write_text(name)
        target = self.launch()
        self.assertEqual(target, self.launch())
        for name in ("Straße.dat", "STRASSE.dat"):
            self.assertEqual(name, target.with_name(name).read_text())
        (self.folder / "strasse.DAT").touch()
        with self.assertRaisesRegex(Problem, "大文字と小文字"):
            self.launch()

    def test_private_saves_do_not_weaken_conflict_checks(self):
        protected = ("engine.dll", "extra.exe", "data.pak", "slot.ſav")
        for name in (*protected, "slot.sav"):
            source = self.folder / name
            source.write_bytes(b"original")
        target = self.launch()
        for name in protected:
            with self.subTest(name=name):
                item = target.with_name(name)
                item.unlink()
                item.write_bytes(b"replacement")
                with self.assertRaisesRegex(Problem, "保護"):
                    self.launch()
                self.assertEqual(b"original", (self.folder / name).read_bytes())
                self.assertEqual(b"replacement", item.read_bytes())
                item.unlink()
                self.launch()
        slot = target.with_name("slot.sav")
        slot.unlink()
        slot.symlink_to(self.exe)
        with self.assertRaisesRegex(Problem, "保護"):
            self.launch()
        slot.unlink()
        slot.hardlink_to(self.exe)
        with self.assertRaisesRegex(Problem, "保護"):
            self.launch()
        slot.unlink()
        slot.mkdir()
        with self.assertRaisesRegex(Problem, "保護"):
            self.launch()

    def test_only_expected_namespace_denials_use_local_libraries(self):
        for message in (b"bwrap: setting up uid map: Permission denied", b"creating new namespace"):
            error = subprocess.CalledProcessError(1, "bwrap", stderr=message)
            with patch("subprocess.run", side_effect=error):
                self.assertFalse(graphics._probe(["bwrap"]))
        with patch("subprocess.run", side_effect=FileNotFoundError()):
            self.assertFalse(graphics._probe(["bwrap"]))
        error = subprocess.CalledProcessError(1, "bwrap", stderr=b"unknown bind mount")
        with patch("subprocess.run", side_effect=error), self.assertRaisesRegex(Problem, "bubblewrap"):
            graphics._probe(["bwrap"])
