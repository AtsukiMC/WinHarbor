import json
import os
import subprocess
import zipfile
from pathlib import Path
from unittest.mock import patch

from support import ARCHIVE, Case, pe

from winharbor import (
    archives,
    desktop,
    documents,
    downloads,
    file_support,
    portable,
    registry,
)
from winharbor.common import Problem, digest, inspect_file


class Downloads(Case):
    def setUp(self):
        super().setUp()
        self.directory = self.home / "日本語の ダウンロード"
        self.directory.mkdir()

    def package(self, name="sakura-tag-v2.4.3-Win32-Release-Exe.zip", *members):
        path = self.directory / name
        with zipfile.ZipFile(path, "w") as archive:
            for member in members or ("sakura.exe",):
                archive.write(self.exe, member)
        return path

    def test_suggest_without_extracting_registering_or_executing(self):
        path = self.package()
        with patch.object(zipfile.ZipFile, "open", side_effect=AssertionError("inflated a member")):
            item, = downloads.find(self.directory)
            self.assertEqual(item.path, path)
            self.assertEqual("サクラエディタ", item.product.title)
            self.assertFalse(item.installer)
            self.assertEqual("sakura.exe", item.member)
        self.assertEqual([], self.apps.list())
        self.assertEqual([], self.envs.list())
        self.assertEqual([], self.jobs.list())
        self.assertEqual([path], list(self.directory.iterdir()))
        self.assertFalse(desktop.destinations()["entry"].exists())

    def test_successful_exe_and_installer_are_different_choices(self):
        self.package("sakura-tag-Win32-Release-Installer.zip", "sakura_install2-4-3-7173-x86.exe")
        self.package("npp.8.9.9.1.portable.zip", "updater/GUP.exe", "notepad++.exe")
        editor = pe(self.directory / "SAKURA.EXE")
        other = self.directory / "qView-7.1-win64"
        other.mkdir()
        pe(other / "qView.exe")
        results = downloads.find(self.directory)
        self.assertCountEqual(["インストーラー", "ZIP", "アプリ本体", "アプリ本体"], [i.kind for i in results])
        self.assertEqual("notepad++.exe", next(i.member for i in results if i.product.title == "Notepad++"))
        self.assertEqual(2, len(downloads.find(self.directory, [editor])))

    def test_a_download_only_accepts_document_types_for_that_program(self):
        self.package()
        item, = downloads.find(self.directory)
        txt, img = self.home / "note.txt", self.home / "photo.png"
        txt.write_text("text")
        img.write_bytes(b"png")
        self.assertTrue(item.supports(documents.Selection.capture(txt)))
        self.assertFalse(item.supports(documents.Selection.capture([txt, img])))

    def test_unlisted_downloads_are_reviewable_without_guessing_document_types(self):
        app = pe(self.directory / "文庫リーダー.exe")
        setup = pe(self.directory / "Calendar Setup.exe")
        portable = self.package("Atlas-Windows-x64.zip", "bin/Atlas.exe")
        folder = self.directory / "水彩-portable"
        folder.mkdir()
        paint = pe(folder / "ペイント.exe")
        note = self.home / "memo.txt"
        note.write_text("test")
        selection = documents.Selection.capture(note)
        found = {item.path: item for item in downloads.find(self.directory)}
        self.assertEqual(set(found), {app, setup, portable, paint})
        self.assertEqual(found[app].product.title, "文庫リーダー")
        self.assertTrue(found[setup].installer)
        self.assertEqual(found[portable].member, "bin/Atlas.exe")
        for item in found.values():
            self.assertFalse(item.product.types)
            self.assertFalse(item.supports(selection))
        self.assertNotIn(app, [item.path for item in downloads.find(self.directory, [app])])
        self.assertFalse(self.envs.list() or self.apps.list() or self.jobs.list())

    def test_unlisted_downloads_do_not_scan_private_archives_or_guess_between_programs(self):
        self.package("旅行の写真.zip", "SlideShow.exe")
        self.package("private-portableFile.zip", "notes.exe")
        private = self.directory / "family"
        private.mkdir()
        pe(private / "viewer.exe")
        (self.directory / "report-win64").symlink_to(private)
        pe(self.directory / ".hidden.exe")
        pe(self.directory / "broken.exe", dll=True)
        ambiguous = self.package("Calendar.win64.zip", "a.exe", "b.exe")
        helper = self.package("calendar.portable.zip", "updater.exe")
        with patch.object(archives, "program_names", wraps=archives.program_names) as read:
            self.assertFalse(downloads.find(self.directory))
        self.assertCountEqual([ambiguous, helper], [call.args[0] for call in read.call_args_list])

    def test_a_familiar_name_cannot_decide_between_two_programs(self):
        self.package("Editor.portable.zip", "sakura.exe", "MyEditor.exe")
        self.package("Sketch-win64.zip", "update/tool.exe", "Sketch.exe")
        result, = downloads.find(self.directory)
        self.assertEqual(result.member, "Sketch.exe")

    def test_assisted_installers_do_not_get_a_direct_launch_offer(self):
        for name in ("SteamSetup.exe", "DiscordSetup.exe", "XboxInstaller.exe"):
            pe(self.directory / name)
        self.assertFalse(downloads.find(self.directory))
        self.assertFalse(self.envs.list() or self.apps.list() or self.jobs.list())

    def test_unrelated_files_nonlocal_links_and_disabled_locations(self):
        self.package("private.zip")
        self.package("sakura.zip", "other.exe")
        self.package("sakura-ambiguous.zip", "32/sakura.exe", "64/sakura.exe")
        self.package("sakura-traversal.zip", "../sakura.exe")
        self.package("sakura-broken.zip").write_bytes(b"broken")
        (self.directory / "sakura.exe").symlink_to(self.exe)
        (self.directory / "sakura-new.zip").symlink_to(self.directory / "private.zip")
        (self.directory / "sakura-1").symlink_to(self.folder)
        os.mkfifo(self.directory / "npp-test.zip")
        pe(self.directory / "update.exe")
        pe(self.folder / "sakura.exe")
        (self.directory / "notepad++.exe").write_bytes(b"not PE")
        self.assertFalse(downloads.find(self.directory))
        for path in (None, self.home, Path("/"), Path("."), self.directory / "sakura-1"):
            self.assertFalse(downloads.find(path))

    def test_directory_scan_is_bounded_and_cached(self):
        for i in range(18):
            self.package(f"sakura-{i}.zip")
        with patch.object(archives, "program_names", wraps=archives.program_names) as read:
            self.assertEqual(12, len(downloads.find(self.directory)))
            self.assertEqual(12, read.call_count)
            self.assertEqual(12, len(downloads.find(self.directory)))
            self.assertEqual(12, read.call_count)

    def test_stale_offer_cannot_be_reused(self):
        path = self.package()
        item, = downloads.find(self.directory)
        item.check()
        path.rename(self.directory / "original.zip")
        self.package()
        with self.assertRaises(Problem):
            item.check()
        with self.assertRaises(Problem):
            archives.preview(path, expected=item.identity)
        fresh, = downloads.find(self.directory)
        self.assertNotEqual(item.identity, fresh.identity)
        path.unlink()
        path.symlink_to(self.directory / "original.zip")
        with self.assertRaises(Problem):
            item.check()

    def test_off_is_persistent_and_clears_cached_downloads(self):
        self.package()
        self.assertTrue(downloads.enabled(self.store))
        with patch.object(archives, "program_names", wraps=archives.program_names) as read:
            self.assertTrue(downloads.find(self.directory))
            downloads.set_enabled(self.store, False)
            self.assertFalse(downloads.enabled(self.store))
            downloads.set_enabled(self.store, True)
            self.assertTrue(downloads.find(self.directory))
            self.assertEqual(read.call_count, 2)

    def test_display_names_for_raw_programs_and_installers_keep_explicit_names(self):
        editor = inspect_file(pe(self.directory / "sakura.exe"))
        setup = inspect_file(pe(self.directory / "sakura_install2-4-3-7173-x86.exe"))
        renamed = inspect_file(pe(self.directory / "Notepad++.exe"))
        self.assertEqual(self.apps.add(editor)["name"], "サクラエディタ")
        self.assertEqual(self.apps.add(setup)["name"], "サクラエディタ セットアップ")
        self.assertEqual(self.apps.add(renamed, name="仕事用")["name"], "仕事用")
        self.assertIsNone(file_support.product(setup.path))
        self.assertIsNone(file_support.setup_product(editor.path))

    def test_bad_document_handler_does_not_reserve_or_initialize_a_prefix(self):
        path = self.package("npp-installer.zip", "npp.8.9.9.1.Installer.x64.exe")
        with self.assertRaisesRegex(Problem, "インストーラー"):
            portable.add(self.store, archives.preview(path), file_types="text")
        self.assertFalse(self.envs.list() or self.apps.list() or self.jobs.list())

    def test_original_document_identity_survives_selection_and_setup(self):
        msg = self.home / "-文書 & $ 100%.TxT"
        pdf = self.home / "資料.pdf"
        msg.write_text("原稿")
        pdf.write_bytes(b"PDF")
        pending = documents.Selection.capture([pdf, msg])
        self.assertEqual("text,pdf", pending.groups)
        self.assertEqual([str(pdf), str(msg)], pending.checked_paths())
        msg.write_text("変更しました")
        with self.assertRaises(Problem):
            pending.checked_paths()
        msg.unlink()
        msg.symlink_to(self.exe)
        for value in (self.exe, msg, [pdf, msg], [pdf] * 65, self.directory):
            with self.subTest(value=value), self.assertRaises(Problem):
                documents.Selection.capture(value)

    def test_setup_must_not_be_a_document_handler(self):
        directory = self.package("sakura-installer.zip", "sakura_install2-4-3-7173-x86.exe")
        env = self.initialized()
        self.install()
        result, = downloads.find(self.directory)
        self.assertTrue(result.installer)
        with self.assertRaisesRegex(Problem, "インストーラー"):
            portable.add(self.store, archives.preview(directory), environment=env["id"], file_types="text")
        self.assertFalse(self.apps.list())
        self.assertFalse(list(desktop.destinations()["entry"].parent.glob("*.App*.desktop")))

    def install(self, *options):
        os.environ["PATH"] = f"{self.tools}:/usr/bin:/bin"
        subprocess.run([ARCHIVE, "install", *options], check=True, capture_output=True, timeout=15)

    def test_text_chooser_independent_of_quick_open_and_explicit_defaults(self):
        config = self.home / ".config/mimeapps.list"
        config.parent.mkdir(exist_ok=True)
        original = b"[Default Applications]\ntext/plain=system-editor.desktop;\n"
        config.write_bytes(original)
        self.install("--open-with", "--quick-open")
        entry = desktop.destinations()["entry"]
        self.assertNotIn("text/plain;", entry.read_text())
        self.install("--text-files")
        self.install()
        self.assertTrue(desktop.text_open(self.store) and desktop.quick_open(self.store))
        self.assertIn("text/plain;text/markdown;", entry.read_text())
        self.assertNotIn("application/zip;", entry.read_text())
        desktop.set_advertisement(self.store, True, quick=False, archives=True)
        self.assertTrue(desktop.text_open(self.store))
        self.assertIn("application/zip;", entry.read_text())
        self.install("--no-text-files")
        self.assertFalse(desktop.text_open(self.store))
        self.assertNotIn("text/plain;", entry.read_text())
        self.install("--no-open-with")
        self.assertNotIn("MimeType=", entry.read_text())
        self.assertEqual(original, config.read_bytes())

    def test_cli_registers_an_editor_and_its_types_together_without_trust(self):
        self.install()
        path = self.package()
        added = json.loads(subprocess.check_output(
            [ARCHIVE, "--json", "portable", "add", path, "--documents", "text"], timeout=20))
        self.assertFalse(added["trusted"])
        self.assertEqual("サクラエディタ", added["name"])
        key = added["id"]
        self.assertEqual(("text", False), desktop.document_settings(self.store, key, verify=True))
        self.apps.shortcut(key, multiple=True)
        again = portable.add(self.store, archives.preview(path), file_types="text,source")
        self.assertEqual(key, again["id"])
        self.assertEqual(("text,source", True), desktop.document_settings(self.store, key))
        self.assertFalse(downloads.find(self.directory, [again["path"]]))
        self.assertEqual(1, len(self.apps.list()))
        self.apps.remove(key)
        self.assertTrue(Path(added["path"]).exists())
        self.assertEqual("none", desktop.document_group(self.store, key))
        external = pe(self.directory / "Notepad++.exe")
        app = json.loads(subprocess.check_output(
            [ARCHIVE, "--json", "app", "add", external, "--documents", "text", "--documents", "source"], timeout=10))
        self.assertEqual("text,source", desktop.document_group(self.store, app["id"]))
        self.assertFalse(app["trusted"])

    def test_failure_to_publish_cancels_registration(self):
        self.install()
        with patch("winharbor.desktop._update_cache", return_value="cache error"), self.assertRaises(Problem):
            self.apps.add(inspect_file(self.exe), file_types="text")
        self.assertFalse(self.apps.list())
        self.assertFalse(list(desktop.destinations()["entry"].parent.glob("*.App*.desktop")))

    def test_removing_document_access_during_hashing_does_not_grant_trust(self):
        self.install()
        program = inspect_file(self.exe)
        record = self.apps.add(program, file_types="text")
        file = self.home / "原稿.txt"
        file.write_text("initial")
        selection = documents.Selection.capture(file)
        fingerprint = digest(program)
        self.apps.shortcut(record["id"], documents="image")
        with self.assertRaises(Problem):
            self.apps.confirm(record, program, game=False, fingerprint=fingerprint, selection=selection)
        self.assertFalse(self.store.get("apps", record["id"])["trusted"])
        self.assertEqual(("image", False), desktop.document_settings(self.store, record["id"], verify=True))


class FileHints(Case):
    def test_secondary_and_exact_only_formats_are_offered_to_unlisted_apps(self):
        env = self.initialized()
        prefix = self.store.paths.prefix(env["id"])
        table = str(pe(prefix / "drive_c/Data 2.exe"))
        image = str(pe(prefix / "drive_c/写真.exe"))
        with (prefix / "user.reg").open("a") as source:
            source.write(r'''
[Software\\Classes\\Applications\\Data 2.exe\\SupportedTypes]
".csv"=""
".bat"=""
[Software\\Classes\\Applications\\写真.exe\\SupportedTypes]
".AVIF"=""
''')
        hints = file_support.hints(self.store, [table, image], [])
        self.assertEqual(hints, {table: {".csv"}, image: {".avif"}})
        self.assertEqual(".csv", file_support.recommendation(table, hints))
        self.assertEqual(".avif", file_support.recommendation(image, hints))
        self.assertFalse(file_support.matches(table, {".xlsx"}, hints))
        self.assertFalse(file_support.matches(image, {".jpg"}, hints))
        self.assertTrue(file_support.matches(image, {".avif"}, hints, infer=False))

    def test_open_with_subkeys_require_known_extensions_and_a_bare_executable(self):
        env = self.initialized()
        prefix = self.store.paths.prefix(env["id"])
        path = str(pe(prefix / "drive_c/文書.exe"))
        other = str(pe(self.folder / "文書.exe"))
        initial = self.trace(env)
        with (prefix / "user.reg").open("a") as source:
            source.write(r'''
[Software\\Classes\\.CSV\\OpenWithList\\文書.exe] 123
@="Z:\\other.exe"
[Software\\Wow6432Node\\Classes\\.png\\OpenWithList\\文書.EXE]
[Software\\Classes\\.exe\\OpenWithList\\文書.exe]
[Software\\Classes\\.txt\\OpenWithList\\dir\\文書.exe]
[Software\\Classes\\.docx\\OpenWithList\\dir/文書.exe]
[Software\\Classes\\.pdf\\OpenWithList\\文書.exe\\shell\\open\\command]
[Software\\Classes\\.md\\OpenWithList]
"a"="文書.exe"
''')
        self.assertEqual({path: {".csv", ".png"}}, file_support.hints(self.store, [path, other], []))
        self.assertEqual([], list(registry.programs(prefix)))
        self.assertEqual(initial, self.trace(env))
        self.assertFalse(self.apps.list() or self.jobs.list(active=True))

    def test_unknown_or_hidden_types_do_not_reinstate_familiar_filename_hints(self):
        env = self.initialized()
        prefix = self.store.paths.prefix(env["id"])
        editor = str(pe(prefix / "drive_c/sakura.exe"))
        reader = str(pe(prefix / "drive_c/viewer.exe"))
        with (prefix / "user.reg").open("a") as source:
            source.write(r'''
[Software\\Classes\\Applications\\sakura.exe\\SupportedTypes]
".unknown"=""
[Software\\Classes\\.png\\OpenWithList\\viewer.exe]
[Software\\Classes\\Applications\\viewer.exe]
"NoOpenWith"=""
''')
        hints = file_support.hints(self.store, [editor, reader], [])
        for path in (editor, reader):
            self.assertEqual(frozenset(), hints[path])
            self.assertIsNone(file_support.recommendation(path, hints))

    def test_portable_editors_viewers_and_helpers(self):
        for name, group in (("sakura.exe", "text"), ("notepad++.EXE", "text"), ("SumatraPDF-3.6.1-64.exe", "pdf"),
                            ("qView.exe", "image"), ("7zFM.exe", "archives"), ("sCalc.exe", "sheet"),
                            ("vlc.exe", "video"), ("update.exe", None), ("sakura_install2.exe", None),
                            ("sakura.exe.exe", None), ("notepad++-setup.exe", None)):
            self.assertEqual(group, file_support.recommendation(name, {}))
        self.assertTrue(file_support.matches("sakura.exe", {".md", ".cpp", ".txt"}, {}))
        self.assertFalse(file_support.matches("sakura.exe", {".txt", ".exe"}, {}))

    def test_supported_types_are_advice_only_with_no_commands_and_no_cross_prefix_match(self):
        env = self.initialized()
        prefix = self.store.paths.prefix(env["id"])
        editor = pe(prefix / "drive_c/EdiTor.exe")
        outside = pe(self.folder / "editor.exe")
        user = prefix / "user.reg"
        initial = self.trace(env)
        user.write_text(user.read_text() + r'''
[Software\\Classes\\Applications\\editor.exe\\SupportedTypes] 123
".TXT"=""
".csv"=hex(0):
".exe"=""
".txt --execute"=""
[Software\\Classes\\Applications\\editor.exe\\shell\\open\\command] 123
@="Z:\\outside.exe %1"
''')
        hints = file_support.hints(self.store, [str(editor), str(outside)], [])
        self.assertEqual({str(editor): {".txt", ".csv"}}, hints)
        self.assertTrue(file_support.matches(str(editor), {".txt"}, hints))
        self.assertFalse(file_support.matches(str(editor), {".xlsx"}, hints))
        self.assertEqual("text", file_support.recommendation(str(editor), hints))
        self.assertIsNone(file_support.recommendation(str(outside), hints))
        self.assertEqual(initial, self.trace(env))
        self.assertEqual([], self.apps.list())
        self.assertEqual([], list(registry.programs(prefix)))

    def test_distinct_windows_names_do_not_share_program_hints(self):
        env = self.initialized()
        prefix = self.store.paths.prefix(env["id"])
        names = ["Straße.exe", "STRASSE.EXE", "文書　編集.EXE"]
        paths = [str(pe(prefix / "drive_c" / name)) for name in names]
        with (prefix / "user.reg").open("a") as registry_file:
            registry_file.write(r"""
[Software\\Classes\\Applications\\STRAßE.EXE\\SupportedTypes]
".txt"=""
[Software\\Classes\\Applications\\STRASSE.EXE\\SupportedTypes]
".pdf"=""
[Software\\Classes\\Applications\\文書　編集.exe\\SupportedTypes]
".csv"=""
""")
        self.assertEqual({paths[0]: {".txt"}, paths[1]: {".pdf"}, paths[2]: {".csv"}},
                         file_support.hints(self.store, paths, []))
        self.assertIsNone(file_support.product("ſwriter.exe"))
        self.assertIsNone(file_support.setup_product("npp.8.9.Inſtaller.x64.exe"))

    def test_explicit_windows_opt_out_overrides_known_names(self):
        env = self.initialized()
        prefix = self.store.paths.prefix(env["id"])
        path = str(pe(prefix / "drive_c/sakura.exe"))
        target = prefix / "user.reg"
        target.write_text(target.read_text() + r'''
[Software\\Wow6432Node\\Classes\\Applications\\sakura.exe\\SupportedTypes]
".txt"=""
[Software\\Classes\\Applications\\SAKURA.EXE]
"NoOpenWith"=""
''')
        hints = file_support.hints(self.store, [path], [])
        self.assertIn(path, hints)
        self.assertIsNone(file_support.recommendation(path, hints))
        self.assertFalse(file_support.matches(path, {".txt"}, hints))
        target.unlink()
        os.mkfifo(target)
        warnings = []
        file_support.hints(self.store, [path], warnings)
        self.assertTrue(warnings)
