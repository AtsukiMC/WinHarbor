"""Document-first requests are independent of app names and quick EXE launching."""

import json
import os
import subprocess
from pathlib import Path
from unittest.mock import patch

from support import ARCHIVE, Case

from winharbor import associations, desktop, documents, file_support
from winharbor.common import Problem


class FileSelection(Case):
    def file(self, suffix):
        path = self.folder / ("-日本語 & 100% %F %u " + suffix)
        path.write_bytes(b"test")
        return path

    def test_categories_and_individual_formats_are_distinct(self):
        selection = documents.Selection.capture([self.file(".Txt"), self.file(".PNG")])
        self.assertEqual("text,image", selection.groups)
        self.assertEqual(".txt,.png", selection.by_format().groups)
        self.assertEqual("text/plain;image/png;", documents.mime_types(selection.by_format().groups))
        self.assertEqual(("text", ".png"), documents.groups(".txt,.png,text"))
        self.assertEqual(("text", "image"), documents.groups("image,text,.png,.md"))
        self.assertFalse(documents.covers((".png",), "image"))
        self.assertFalse(documents.covers(("text",), ".csv"))
        self.assertTrue(documents.covers(("text",), ".txt"))
        self.assertFalse(documents.covers((".txt",), ".md"))

    def test_generic_ranking_uses_actual_declarations_instead_of_product_names(self):
        self.assertTrue(file_support.matches("notepad++.exe", {".txt"}, {}))
        self.assertFalse(file_support.matches("notepad++.exe", {".txt"}, {}, infer=False))
        declarations = {"editor.exe": {".txt", ".md"}, "viewer.exe": set()}
        self.assertTrue(file_support.matches("editor.exe", {".txt"}, declarations, infer=False))
        self.assertFalse(file_support.matches("editor.exe", {".txt", ".pdf"}, declarations, infer=False))
        self.assertFalse(file_support.matches("viewer.exe", set(), declarations, infer=False))

    def test_mapping_round_trip_and_aliases(self):
        self.assertFalse(documents.BLOCKED.intersection(documents.EXACT_TYPES))
        for ext, types in documents.EXACT_TYPES.items():
            with self.subTest(ext=ext):
                self.assertEqual(ext, documents.extension("example" + ext.upper()))
                self.assertEqual(types, tuple(documents.mime_types(ext).rstrip(";").split(";")))
                self.assertIn(ext, documents.type_title(ext))
                for mime in types:
                    self.assertRegex(mime, r"^[a-z0-9+.-]+/[a-z0-9+.-]+$")
                    self.assertNotIn(mime, {"application/octet-stream", "text/x-shellscript"})
        paths = [self.file(".JPEG"), self.file(".jpg")]
        self.assertEqual(".jpg", documents.Selection.capture(paths, precise=True).groups)
        self.assertEqual([str(p) for p in paths], documents.selected_files(".jpeg", paths, multiple=True))
        self.assertEqual(".tar.gz", documents.extension("FILE.tar.GZ"))
        self.assertFalse(documents.covers((".gz",), ".tar.gz"))
        self.assertTrue(documents.covers((".tgz",), ".tar.gz"))
        self.assertEqual("model/stl;", documents.mime_types(".stl"))

    def test_shortcut_cannot_open_a_lookalike_extension(self):
        actual = self.file(".CSV")
        other = self.file(".cſv")
        self.assertEqual(str(actual), documents.selected_file(".csv", actual))
        with self.assertRaises(Problem):
            documents.selected_file(".csv", other)
        self.assertEqual("", documents.Selection.capture(other, precise=True).groups)
        with self.assertRaises(Problem):
            documents.Selection.capture(self.file(".ſh"))

    def test_only_reviewed_formats_can_be_persisted(self):
        plain, custom = self.file(".txt"), self.file(".customtype")
        pending = documents.Selection.capture([plain, custom], precise=True)
        self.assertEqual("", pending.groups)
        self.assertEqual([str(plain), str(custom)], pending.checked_paths())
        for value in ("", ".exe", ".customtype", ".txt,.txt", "none,.txt", ".Txt", ".txt\nExec=example",
                      ".pdf,application/json", ".mp3;", ".txt,.unknown", "image/*", "x-scheme-handler/file"):
            with self.subTest(value=value), self.assertRaises(Problem):
                documents.mime_types(value)
        for value in (custom, self.file(".md"), self.file(".log")):
            with self.subTest(path=value), self.assertRaises(Problem):
                documents.selected_file(".txt", value)
        self.assertEqual(str(plain), documents.selected_file(".txt", plain))

    def test_denies_programs_aliases_special_files_and_invalid_windows_names(self):
        path = self.file(".txt")
        pipe = self.folder / "pipe.txt"
        os.mkfifo(pipe)
        alias = self.folder / "alias.exe"
        alias.symlink_to(path)
        hidden = self.folder / "safe.txt"
        hidden.symlink_to(self.exe)
        hostile = [self.exe, self.folder, pipe, alias, hidden, self.file("?.txt"), self.file(".txt ")]
        for ext in documents.BLOCKED:
            hostile.append(self.file(ext.upper()))
        for item in hostile:
            with self.subTest(item=item), self.assertRaises(Problem):
                documents.Selection.capture([path, item], precise=True)
            with self.subTest(item=item), self.assertRaises(Problem):
                documents.selected_file(".txt", item)

    def test_directory_suffix_does_not_request_a_file_shortcut(self):
        folder = self.home / "work.txt"
        folder.mkdir()
        selection = documents.Selection.capture(folder, allow_folder=True)
        self.assertTrue(selection.folder)
        self.assertFalse(selection.extensions or selection.groups)
        self.assertEqual([str(folder)], selection.checked_paths())
        with self.assertRaises(Problem):
            documents.Selection.capture(folder, precise=True)
        with self.assertRaises(Problem):
            documents.Selection.capture([folder, self.file(".txt")], allow_folder=True)

    def test_named_shortcut_preserves_file_identity_and_batch_boundaries(self):
        paths = [self.file(".txt"), self.file(".png")]
        selection = documents.Selection.authorized(".png,.txt", paths, multiple=True)
        self.assertEqual([str(p) for p in paths], selection.checked_paths())
        for group, multiple in ((".png,.txt", False), ("none", True), (".txt", True), (".png", True)):
            with self.subTest(group=group), self.assertRaises(Problem):
                documents.Selection.authorized(group, paths, multiple=multiple)
        paths[0].rename(self.folder / "old.txt")
        paths[0].write_bytes(b"test")
        with self.assertRaises(Problem):
            selection.checked_paths()

    def test_preferences_reader_ignores_associations_commands_and_invalid_files(self):
        folder = self.home / "xdg"
        folder.mkdir()
        (folder / "mimeapps.list").write_text(
            "[Added Associations]\ntext/plain=added.desktop;\n[Default Applications]\n"
            "text/plain=one.desktop; two.desktop;\napplication/octet-stream=other.desktop\n"
            "[Removed Associations]\ntext/plain=removed.desktop;\n")
        (folder / "invalid").write_bytes(b"[Default Applications]\ntext/plain=\xff")
        (folder / "large").write_bytes(b"[Default Applications]\ntext/plain=huge.desktop\n" + b" " * 4194304)
        os.mkfifo(folder / "pipe")
        defaults = associations._declared_defaults(folder.iterdir(), {"text/plain"})
        self.assertEqual({"text/plain": {"one.desktop", "two.desktop"}}, defaults)


class ChooserInstallation(Case):
    def setUp(self):
        super().setUp()
        os.environ.update(PATH=str(self.tools) + ":/usr/bin:/bin", XDG_CURRENT_DESKTOP="GNOME",
                          XDG_CONFIG_DIRS=str(self.root / "system-config"), XDG_DATA_DIRS=str(self.root / "system"))
        self.entry = desktop.destinations()["entry"]
        self.helper = self.entry.with_name(desktop.CHOOSER_DESKTOP)
        self.receipt = self.store.paths.data / "installation.json"
        self.config = self.home / ".config/mimeapps.list"
        self.config.parent.mkdir(exist_ok=True)
        self.config.write_text("[Default Applications]\ntext/plain=baseline.desktop;\n"
                               "application/pdf=missing.desktop;\napplication/x-msi=baseline.desktop;\n")
        self.baseline = self.entry.with_name("baseline.desktop")
        self.baseline.parent.mkdir(parents=True, exist_ok=True)
        self.baseline.write_text("[Desktop Entry]\nType=Application\nName=Default\nExec=/bin/true %F\n"
                                 "MimeType=text/plain;image/png;application/x-msi;\n")
        subprocess.run(["update-desktop-database", self.entry.parent], check=True, timeout=8)

    def command(self, *argv, fail=False):
        proc = subprocess.run([ARCHIVE, "--json", *argv], check=False, capture_output=True, text=True, timeout=15)
        if fail:
            self.assertNotEqual(0, proc.returncode, proc.stdout)
            return
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout)

    def test_only_candidate_for_declared_and_working_defaults(self):
        before = self.config.read_bytes()
        self.command("install", "--open-with", "--quick-open")
        self.assertFalse(self.helper.exists())
        self.command("install", "--choose-files")
        subprocess.run(["desktop-file-validate", self.helper], check=True, timeout=8)
        content = self.helper.read_text()
        self.assertEqual(["MimeType=text/plain;"], [s for s in content.splitlines() if s.startswith("MimeType=")])
        self.assertIn(" open-with %F\n", content)
        self.assertNotIn("--quick", content)
        self.assertIn(" desktop --quick %f", self.entry.read_text())
        self.assertNotIn("text/plain", self.entry.read_text())
        self.assertTrue(desktop.chooser_enabled(self.store))
        self.command("install")
        self.assertEqual(content, self.helper.read_text())
        self.command("install", "--no-choose-files")
        self.assertFalse(self.helper.exists() or desktop.chooser_enabled(self.store))
        self.assertTrue(desktop.quick_open(self.store))
        self.command("install", "--choose-files")
        self.command("uninstall")
        self.assertFalse(self.helper.exists() or self.entry.exists())
        self.assertEqual(before, self.config.read_bytes())
        self.assertTrue(self.baseline.exists())

    def test_empty_file_recommends_chooser_and_text_editor_without_changing_default(self):
        mime = "application/x-zerosize"
        self.command("install", "--open-with", "--choose-files")
        self.command("app", "add", self.exe, "--documents", ".txt")
        editor, = self.entry.parent.glob("*.App*.desktop")
        self.assertNotIn(mime, editor.read_text())
        self.config.write_text(f"[Default Applications]\n{mime}=baseline.desktop;\n")
        before = self.config.read_bytes()
        self.command("install", "--open-with", "--choose-files")
        self.assertIn(f"MimeType={mime};", self.helper.read_text())
        self.assertNotIn(mime, self.entry.read_text())
        self.assertNotIn(mime, documents.mime_types(".txt"))
        query = (
            "from gi.repository import Gio; "
            f"mime = '{mime}'; "
            "print(Gio.AppInfo.get_default_for_type(mime, False).get_id()); "
            "print(*(app.get_id() for app in Gio.AppInfo.get_recommended_for_type(mime)))"
        )
        current, *choices = subprocess.check_output(
            ["/usr/bin/python3", "-I", "-c", query], text=True, timeout=8).split()
        self.assertEqual(self.baseline.name, current)
        self.assertIn(self.helper.name, choices)
        self.assertIn(editor.name, choices)
        self.assertIn("MimeType=text/plain;application/x-zerosize;", editor.read_text())
        empty = self.home / "empty.png"
        empty.touch()
        with self.assertRaises(Problem):
            documents.selected_file(".txt", empty)
        with patch.object(associations, "_with_defaults") as lookup:
            self.assertEqual("image/png;", associations.shortcut_types(".png"))
            lookup.assert_not_called()
        self.assertEqual(before, self.config.read_bytes())

    def test_document_chooser_does_not_require_auto_starting_windows_programs(self):
        self.command("install", "--choose-files")
        self.command("install")
        self.assertFalse(desktop.quick_open(self.store) or desktop.advertisement(self.store))
        self.assertTrue(desktop.chooser_enabled(self.store))
        self.assertNotIn("MimeType=", self.entry.read_text())
        self.assertIn("MimeType=text/plain;", self.helper.read_text())
        self.assertIn(self.helper.name, (self.entry.parent / "mimeinfo.cache").read_text())
        self.command("install", "--no-choose-files")
        self.assertNotIn(self.helper.name, (self.entry.parent / "mimeinfo.cache").read_text())

    def test_no_explicit_default_keeps_a_browsable_entry_without_a_mime_declaration(self):
        self.config.unlink()
        self.command("install", "--open-with", "--choose-files")
        self.assertFalse(self.config.exists())
        self.assertNotIn("MimeType=", self.helper.read_text())
        self.assertNotIn("NoDisplay=true", self.helper.read_text())
        self.assertFalse(self.jobs.list() or self.apps.list() or self.envs.list())

    def test_unowned_or_modified_chooser_is_preserved_without_partial_update(self):
        self.command("install")
        snapshot = self.receipt.read_bytes(), self.entry.read_bytes()
        self.helper.symlink_to(self.baseline)
        self.command("install", "--open-with", "--choose-files", fail=True)
        self.assertEqual(snapshot, (self.receipt.read_bytes(), self.entry.read_bytes()))
        self.assertTrue(self.helper.is_symlink())
        self.helper.unlink()
        self.command("install", "--open-with", "--choose-files")
        self.helper.write_text("personal customization")
        snapshot = self.receipt.read_bytes(), self.entry.read_bytes()
        self.command("install", "--no-open-with", fail=True)
        self.command("uninstall", fail=True)
        self.assertEqual(snapshot, (self.receipt.read_bytes(), self.entry.read_bytes()))
        self.assertEqual("personal customization", self.helper.read_text())

    def test_gui_changes_only_owned_entries_and_keeps_quick_open_separate(self):
        self.command("install", "--open-with", "--no-quick-open", "--zip")
        old = self.entry.read_bytes(), self.config.read_bytes()
        with patch.object(associations, "chooser_types", return_value=("image/png",)):
            desktop.set_advertisement(self.store, True, quick=False, choose_files=True)
        self.assertIn("MimeType=image/png;", self.helper.read_text())
        self.assertEqual(old, (self.entry.read_bytes(), self.config.read_bytes()))
        desktop.set_advertisement(self.store, False)
        self.assertFalse(self.helper.exists())
        self.assertEqual(old[1], self.config.read_bytes())

    def test_unknown_executable_consent_extension_and_removal(self):
        self.assertIsNone(file_support.product(self.exe))
        self.command("install", "--open-with", "--choose-files")
        record = self.command("app", "add", self.exe, "--documents", ".txt")
        key = record["id"]
        self.assertFalse(record["trusted"])
        shortcut, = self.entry.parent.glob("*.App*.desktop")
        self.assertNotIn(str(self.exe), shortcut.read_text())
        self.assertIn("MimeType=text/plain;\n", shortcut.read_text())
        self.assertIn(" --document %f\n", shortcut.read_text())
        self.assertEqual({key}, desktop.document_apps(self.store, ".txt"))
        self.assertFalse(desktop.document_apps(self.store, "text"))
        self.assertFalse(desktop.document_apps(self.store, ".md"))
        saved = self.store.get("apps", key)
        self.apps.offer_documents(saved, self.info, (".txt", False), [".png"])
        self.assertEqual((".txt,.png", False), desktop.document_settings(self.store, key, verify=True))
        with self.assertRaises(Problem):
            self.apps.offer_documents(saved, self.info, (".txt", False), [".jpg"])
        self.assertIn("MimeType=text/plain;image/png;\n", shortcut.read_text())
        self.command("app", "shortcut", key, "--documents", ".txt", "--documents", "text")
        self.assertEqual("text", desktop.document_group(self.store, key))
        self.command("app", "shortcut", key, "--documents", ".exe", fail=True)
        self.command("app", "shortcut", key, "--documents", "none")
        self.assertNotIn("MimeType=", shortcut.read_text())
        self.assertFalse(self.jobs.list())
        self.assertTrue(Path(record["path"]).is_file())
