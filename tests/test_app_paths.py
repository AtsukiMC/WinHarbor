import os
from unittest.mock import patch

from support import Case, pe

from winharbor import registry
from winharbor.common import Problem
from winharbor.locations import profile_path


def registration(name, value, *, wow=False):
    branch = r"Wow6432Node\\" if wow else ""
    section = rf"[Software\\{branch}Microsoft\\Windows\\CurrentVersion\\App Paths\\{name}] 123"
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'{section}\n#time=123\n@="{escaped}"\n"Path"="ignored"\n'


class AppPaths(Case):
    def setUp(self):
        super().setUp()
        self.env = self.initialized()
        self.prefix = self.store.paths.prefix(self.env["id"])
        self.system = self.prefix / "system.reg"
        self.user = self.prefix / "user.reg"
        self.main = self.prefix / "drive_c/Program Files/Reader/Book.exe"
        self.value = r"C:\Program Files\Reader\Book.exe"
        self.main.parent.mkdir(parents=True)
        pe(self.main)
        self.header = self.system.read_text()
        self.write_system(registration("book.exe", self.value))

    def write_system(self, entries):
        self.system.write_text(self.header + "\n" + entries)

    def candidates(self):
        return [result["path"] for result in self.apps.discover(menu_only=True)]

    def test_registry_keys_must_name_a_single_valid_executable(self):
        for name in ("dir/Book.exe", r"dir\x002fBook.exe", "NUL.exe", "dir:Book.exe", "bad?.exe"):
            with self.subTest(name=name):
                key = registration(name, "ignored").splitlines()[0]
                self.assertIsNone(registry._program_name(key.encode()))
                types = rf"[Software\\Classes\\Applications\\{name}\\SupportedTypes]"
                self.assertIsNone(registry._application(types.encode()))
        key = registration("本.exe", "ignored").splitlines()[0]
        self.assertEqual(registry._program_name(key.encode()), (False, "本.EXE"))

    def test_registry_replaced_between_stat_and_open(self):
        index = registry._index
        replacement = self.prefix / "fresh.reg"
        replacement.write_text(self.header)

        def replace_once(path, identity):
            if path == self.system and replacement.exists():
                replacement.replace(path)
            return index(path, identity)

        with patch.object(registry, "_index", side_effect=replace_once):
            self.assertEqual([], list(registry.programs(self.prefix)))
        self.assertFalse(replacement.exists())

    def test_registry_updates_stop_after_one_retry(self):
        with (patch.object(registry, "_index", side_effect=registry._RegistryChanged) as index,
              self.assertRaisesRegex(Problem, "少し待ってから再検索")):
            list(registry.programs(self.prefix))
        self.assertEqual(2, index.call_count)

    def test_read_only_suggestions_revalidate_files_and_avoid_starting_wine(self):
        before = self.trace(self.env)
        self.assertEqual([str(self.main)], self.candidates())
        self.assertFalse(self.apps.list())
        with patch.object(registry, "_program_name", side_effect=AssertionError("cache miss")):
            self.assertEqual([str(self.main)], self.candidates())
            self.main.unlink()
            self.assertFalse(self.candidates())
            pe(self.main, dll=True)
            self.assertFalse(self.candidates())
        self.assertEqual(before, self.trace(self.env))

    def test_same_name_from_native_and_wow_views_and_quoted_user_path(self):
        old = self.prefix / "drive_c/Program Files (x86)/Reader/Book.exe"
        old.parent.mkdir(parents=True)
        pe(old, x64=False)
        self.write_system(registration("Book.exe", self.value)
                               + registration("Book.exe", r"C:\Program Files (x86)\Reader\Book.exe", wow=True))
        self.assertCountEqual([str(self.main), str(old)], self.candidates())
        personal = profile_path(self.prefix) / "AppData/Local/資料/Book.exe"
        personal.parent.mkdir(parents=True)
        pe(personal)
        path = "C:\\" + str(personal.relative_to(self.prefix / "drive_c")).replace("/", "\\")
        header = self.user.read_text() + "\n"
        self.user.write_text(header + registration("Book.exe", f'"{path}"').replace("資料", r"\x8cc7\x6599"))
        self.assertCountEqual([str(personal), str(old)], self.candidates())
        self.user.write_text(header + registration("Book.exe", "invalid"))
        self.assertEqual([str(old)], self.candidates())

    def test_unsafe_targets_duplicate_defaults_and_links_never_become_candidates(self):
        bad = [f'{self.value} "%1"', f'"{self.value}" -flag', "Z:\\Book.exe", "http://server/Book.exe",
               r"\\host\share\Book.exe", r"C:\Program Files\Reader\..\Reader\Book.exe",
               r"C:\windows\Book.exe", r"%ProgramFiles%\Reader\Book.exe", "C:\\Book.exe"]
        for path in ("windows/Book.exe", "Book.exe"):
            target = self.prefix / "drive_c" / path
            target.parent.mkdir(exist_ok=True)
            pe(target)
        for value in bad:
            self.write_system(registration("Book.exe", value))
            with self.subTest(value=value):
                self.assertFalse(self.candidates())
        self.write_system(registration("other.exe", self.value))
        self.assertFalse(self.candidates())
        self.write_system(registration("Book.exe", self.value) + '@="broken"\n')
        self.assertFalse(self.candidates())
        self.write_system(registration("Book.exe", self.value) * 2)
        self.assertFalse(self.candidates())
        self.write_system(registration("Book.exe", self.value))
        self.main.unlink()
        self.main.symlink_to(self.exe)
        self.assertFalse(self.candidates())

    def test_windows_spelling_and_optional_exe_extension(self):
        self.write_system(registration("BOOK.EXE", r"c:\PROGRAM FILES\reader\BOOK"))
        self.assertEqual([str(self.main)], self.candidates())
        ambiguous = self.main.with_name("book.exe")
        pe(ambiguous)
        self.assertFalse(self.candidates())
        self.write_system(registration("BOOK.EXE", self.value))
        self.assertEqual([str(self.main)], self.candidates())

    def test_similar_unicode_keys_cannot_confuse_two_distinct_executables(self):
        street = self.main.with_name("Straße.exe")
        expanded = self.main.with_name("Strasse.exe")
        pe(street)
        pe(expanded)
        value = r"C:\Program Files\Reader\Straße.exe"
        wrong = registration("STRASSE.EXE", value)
        self.write_system(wrong)
        self.assertFalse(self.candidates())
        right = registration("STRAßE.EXE", value)
        self.write_system(right + registration("STRASSE.EXE", r"C:\Program Files\Reader\Strasse.exe"))
        self.assertCountEqual([str(street), str(expanded)], self.candidates())

    def test_wrong_case_cannot_open_a_linked_directory_or_temp_folder(self):
        shortcut = self.main.parent.with_name("Library")
        shortcut.symlink_to(self.main.parent)
        self.write_system(registration("Book.exe", r"C:\PROGRAM FILES\library\Book"))
        self.assertFalse(self.candidates())
        path = profile_path(self.prefix) / "AppData/Local/Temp/Book.exe"
        path.parent.mkdir(parents=True, exist_ok=True)
        pe(path)
        value = "C:\\" + str(path.relative_to(self.prefix / "drive_c")).replace("/", "\\").upper()
        self.write_system(registration("Book.exe", value))
        self.assertFalse(self.candidates())

    def test_hide_then_restore_by_full_scan_and_registration(self):
        item, = self.apps.scan(menu_only=True)[0]
        self.apps.hide(item)
        self.assertFalse(self.candidates())
        candidate, = self.apps.scan()[0]
        record = self.apps.register(candidate)
        self.assertEqual(self.env["id"], record["environment"])
        self.assertEqual("", record["trusted"])
        self.assertFalse(self.candidates())

    def test_damaged_or_unbounded_registry_cannot_block_other_sources(self):
        with patch.object(registry, "_MAX_REGISTRY", 12):
            items, warnings = self.apps.scan()
            self.assertEqual([str(self.main)], [item.path for item in items])
            self.assertTrue(warnings)
        self.system.unlink()
        os.mkfifo(self.system)
        with self.assertRaises(Problem):
            list(registry.programs(self.prefix))
        self.system.unlink()
        self.system.symlink_to(self.exe)
        with self.assertRaises(Problem):
            list(registry.programs(self.prefix))
