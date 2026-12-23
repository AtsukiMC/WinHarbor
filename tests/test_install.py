import hashlib
import json
import os
import re
import subprocess
import tarfile
import zipfile
from pathlib import Path
from unittest.mock import patch

from support import ARCHIVE, PROJECT, Case

from winharbor import DESKTOP_ID, VERSION, desktop
from winharbor.common import Problem, inspect_file
from winharbor.desktop import (
    archive_open,
    destinations,
    document_group,
    document_settings,
    render,
)
from winharbor.documents import (
    GROUPS,
    TYPES,
    groups,
    mime_types,
    selected_file,
    selected_files,
)


class Installation(Case):
    def setUp(self):
        super().setUp()
        os.environ["PATH"] = str(self.tools) + ":/usr/bin:/bin"
        self.paths = destinations()
        self.config = self.home / ".config/mimeapps.list"
        self.config.parent.mkdir()
        self.config.write_text("[Default Applications]\napplication/x-msi=test.reader.desktop;\n")

    def command(self, *args, fail=False):
        proc = subprocess.run([ARCHIVE, *args], check=False, capture_output=True, text=True, timeout=12)
        if fail:
            self.assertNotEqual(0, proc.returncode, proc.stdout)
        else:
            self.assertEqual(0, proc.returncode, proc.stderr)
        return proc

    def test_system_package_keeps_shortcuts_without_copying_the_binary(self):
        original = ARCHIVE.read_bytes()
        item = self.apps.add(self.info)
        key = item["id"]
        with (patch.object(desktop, "SYSTEM_PROGRAM", ARCHIVE),
              patch.object(desktop, "executable", return_value=ARCHIVE)):
            desktop.install(advertise=True, choose_files=True)
            self.assertTrue(desktop.system_integration(self.store))
            self.assertFalse(self.paths["program"].exists())
            with patch.object(desktop, "VERSION", "99.1.0"):
                self.assertTrue(desktop.advertisement(self.store))
                desktop.set_advertisement(self.store, True, quick=True)
                desktop.update_menu(self.store, [item], enabled=True)
                self.assertTrue(desktop.in_menu(self.store, key))
                for name in (desktop.CHOOSER_DESKTOP, self.paths["entry"].name, f"{DESKTOP_ID}.App{key}.desktop"):
                    self.assertIn(str(ARCHIVE), self.paths["entry"].with_name(name).read_text())
                desktop.install(remove=True)
        self.assertEqual(original, ARCHIVE.read_bytes())
        self.assertFalse(self.paths["program"].exists() or self.paths["entry"].exists())

    def test_package_registration_cannot_replace_a_personal_install(self):
        self.command("install", "--open-with")
        previous = self.paths["program"].read_bytes()
        with (patch.object(desktop, "SYSTEM_PROGRAM", ARCHIVE),
              patch.object(desktop, "executable", return_value=ARCHIVE), self.assertRaises(Problem)):
            desktop.install(advertise=True)
        self.assertEqual(previous, self.paths["program"].read_bytes())

    def test_opt_in_app_menu_only_references_the_stable_id(self):
        before = self.config.read_bytes()
        item = self.apps.add(self.info, name=r'見本 $ %f "A" \nExec=other')
        key = item["id"]
        entry = self.paths["entry"].with_name(f"{DESKTOP_ID}.App{key}.desktop")
        self.command("app", "shortcut", key, fail=True)
        self.command("install")
        self.assertFalse(entry.exists())
        self.command("app", "shortcut", key)
        text = entry.read_text()
        self.assertEqual(1, len([line for line in text.splitlines() if line.startswith("Exec=")]))
        self.assertIn("desktop --app " + key + "\n", text)
        self.assertNotIn("MimeType=", text)
        self.assertNotIn(item["path"], text)
        subprocess.run(["desktop-file-validate", entry], check=True, timeout=10)
        self.command("install")
        self.command("app", "edit", key, "--name", "新しい表示名", "--trust")
        self.assertIn("Name=新しい表示名\n", entry.read_text())
        self.command("desktop", "--app", key)
        self.assertEqual("done", self.wait(self.jobs.list()[0]["id"])["phase"])
        self.exe.write_bytes(self.exe.read_bytes() + b"modified")
        self.command("desktop", "--app", key, fail=True)
        self.assertEqual(1, len(self.jobs.list()))
        self.envs.archive(item["environment"])
        self.assertIn("NoDisplay=true", entry.read_text())
        self.command("desktop", "--app", key, fail=True)
        self.envs.archive(item["environment"], restore=True)
        self.assertIn("NoDisplay=false", entry.read_text())
        self.command("app", "shortcut", key, "--remove")
        self.assertFalse(entry.exists())
        self.assertTrue(self.exe.exists())
        self.command("app", "shortcut", key)
        self.command("uninstall")
        self.assertFalse(entry.exists())
        self.assertEqual(before, self.config.read_bytes())
        self.assertEqual(key, self.apps.list()[0]["id"])

    def test_window_class_uses_only_a_plain_exe_basename_not_display_name_or_path(self):
        self.command("install")
        for name, hint in (("Bright Editor 2.EXE", "bright editor 2.exe"), ("文書.exe", None),
                           ("Other Setup.exe", None), ("New %f.exe", None)):
            with self.subTest(name=name):
                path = self.folder / name
                path.write_bytes(self.exe.read_bytes())
                record = self.apps.add(inspect_file(path), name="Renamed", menu=True)
                entry = self.paths["entry"].with_name(f"{DESKTOP_ID}.App{record['id']}.desktop")
                data = entry.read_text()
                self.assertNotIn(str(path), data)
                self.assertEqual([] if not hint else [hint], re.findall("^StartupWMClass=(.*)$", data, re.MULTILINE))
                subprocess.run(["desktop-file-validate", entry], check=True, timeout=5)
                if hint:
                    self.envs.archive(record["environment"])
                    self.assertNotIn("StartupWMClass=", entry.read_text())
                    self.envs.archive(record["environment"], restore=True)
                    self.assertEqual(data, entry.read_text())

    def test_badges_follow_document_permissions_without_setting_defaults(self):
        before = self.config.read_bytes()
        self.command("install")
        extension = self.paths["badges"]
        self.assertEqual(extension.read_bytes(), (PROJECT / "winharbor/assets/winharbor_badges.py").read_bytes())
        key = self.apps.add(self.info)["id"]
        entry = self.paths["entry"].with_name(f"{DESKTOP_ID}.App{key}.desktop")
        with patch("winharbor.desktop.menu_icon", return_value=b"art"):
            for group, expected in ((".txt", ".txt;"), ("pdf", ".pdf;"), ("none", None)):
                self.apps.shortcut(key, documents=group)
                lines = [line for line in entry.read_text().splitlines() if line.startswith("X-WinHarbor-Extensions=")]
                self.assertEqual(lines, ["X-WinHarbor-Extensions=" + expected] if expected else [])
        self.command("uninstall")
        self.assertFalse(extension.exists())
        self.assertEqual(before, self.config.read_bytes())

    def test_menu_icon_lifetime_and_foreign_edits(self):
        self.command("install")
        key = self.apps.add(self.info)["id"]
        icon = self.store.paths.data / f"app-{key}.png"
        entry = self.paths["entry"].with_name(f"{DESKTOP_ID}.App{key}.desktop")
        with patch("winharbor.desktop.menu_icon", return_value=b"art"):
            self.apps.shortcut(key)
        before = entry.read_bytes()
        self.assertIn(f"Icon={icon}\n", before.decode())
        self.assertEqual(b"art", icon.read_bytes())
        self.command("install")
        self.assertEqual(b"art", icon.read_bytes())
        self.assertEqual(before, entry.read_bytes())
        icon.write_bytes(b"changed by user")
        with self.assertRaisesRegex(Problem, "保護"):
            self.apps.shortcut(key, remove=True)
        self.assertEqual(b"changed by user", icon.read_bytes())
        self.assertEqual(before, entry.read_bytes())
        self.command("uninstall", fail=True)
        self.assertTrue(self.paths["program"].exists())
        icon.write_bytes(b"art")
        self.command("uninstall")
        self.assertFalse(icon.exists() or entry.exists())
        self.assertTrue(self.exe.exists())

    def test_document_shortcut_inherits_no_default_or_execution_permission(self):
        before = self.config.read_bytes()
        app = self.apps.add(self.info)
        key = app["id"]
        self.command("install")
        entry = self.paths["entry"].with_name(f"{DESKTOP_ID}.App{key}.desktop")
        original = self.folder / "パス 100% & $.TXT"
        original.write_text("確認")
        self.command("app", "shortcut", key, "--documents", "text")
        self.assertIn(" --document %f\n", entry.read_text())
        self.assertIn("MimeType=text/plain;text/markdown;\n", entry.read_text())
        subprocess.run(["desktop-file-validate", entry], check=True, timeout=5)
        self.assertFalse(self.apps.list()[0]["trusted"])
        self.command("install")
        self.assertEqual("text", document_group(self.store, key, verify=True))
        self.command("app", "edit", key, "--name", "文書", "--trust")
        self.command("desktop", "--app", key, "--document", original)
        self.assertEqual("done", self.wait(self.jobs.list()[0]["id"])["phase"])
        env = self.store.get("environments", app["environment"])
        self.assertIn([self.info.path, "Z:" + str(original).replace("/", "\\")],
                      [call["args"] for call in self.trace(env)])
        self.command("desktop", "--app", key, "--document", self.exe, fail=True)
        self.command("desktop", "--app", key, "--document", self.folder, fail=True)
        self.assertEqual(1, len(self.jobs.list()))
        self.envs.archive(app["environment"])
        self.assertNotIn("MimeType=", entry.read_text())
        self.envs.archive(app["environment"], restore=True)
        self.assertIn("MimeType=", entry.read_text())
        self.command("app", "shortcut", key, "--documents", "none")
        self.assertNotIn("MimeType=", entry.read_text())
        self.assertNotIn("--document", entry.read_text())
        self.command("desktop", "--app", key, "--document", original, fail=True)
        self.assertEqual(1, len(self.jobs.list()))
        self.assertEqual(before, self.config.read_bytes())
        self.assertEqual("確認", original.read_text())

    def test_document_shortcut_permissions_follow_the_original_app(self):
        key = self.apps.add(self.info)["id"]
        self.command("install")
        for group in TYPES:
            self.apps.shortcut(key, documents=group)
            self.assertEqual(group, document_group(self.store, key, verify=True))
        self.apps.edit(key, environment=self.envs.create("テスト")["id"])
        self.assertEqual("none", document_group(self.store, key))
        self.apps.shortcut(key, documents="text")
        self.apps.shortcut(key, remove=True)
        self.assertEqual("none", document_group(self.store, key))
        installer = self.folder / "Setup.exe"
        installer.write_bytes(self.exe.read_bytes())
        with self.assertRaises(Problem):
            self.apps.shortcut(self.apps.add(inspect_file(installer))["id"], documents="text")
        link = self.folder / "not a document.txt"
        link.symlink_to(installer)
        for path in (link, self.folder / "missing.txt", self.exe):
            with self.assertRaises(Problem):
                selected_file("text", path)

    def test_selected_types_and_batches_require_separate_opt_in(self):
        baseline = self.config.read_bytes()
        self.command("install", "--open-with")
        app = self.apps.add(self.info)
        key = app["id"]
        entry = self.paths["entry"].with_name(f"{DESKTOP_ID}.App{key}.desktop")
        self.command("app", "shortcut", key, "--multiple", fail=True)
        self.assertFalse(entry.exists())
        self.command("app", "shortcut", key, "--documents", "video", "--documents", "text")
        self.assertEqual(("text,video", False), document_settings(self.store, key, verify=True))
        self.assertIn(" --document %f\n", entry.read_text())
        self.assertIn("video/mp4;", entry.read_text())
        self.assertNotIn("audio/flac;", entry.read_text())
        text = self.folder / "テスト $ & 100%.TXT"
        movie = self.folder / "番号 2.mp4"
        text.write_text("hi")
        movie.write_bytes(b"example")
        self.command("app", "edit", key, "--trust")
        self.command("desktop", "--app", key, "--document", text, movie, fail=True)
        self.assertFalse(self.jobs.list())
        self.command("app", "shortcut", key, "--multiple")
        self.assertIn(" --document %F\n", entry.read_text())
        self.command("install")
        self.assertEqual(("text,video", True), document_settings(self.store, key, verify=True))
        self.command("desktop", "--app", key, "--document", text, self.exe, fail=True)
        self.assertFalse(self.jobs.list())
        self.command("desktop", "--app", key, "--document", movie, text)
        job, = self.jobs.list()
        self.assertEqual("done", self.wait(job["id"])["phase"])
        expected = [self.info.path, *("Z:" + str(path).replace("/", "\\") for path in (movie, text))]
        env = self.store.get("environments", app["environment"])
        self.assertIn(expected, [item["args"] for item in self.trace(env)])
        self.envs.archive(app["environment"])
        self.assertNotIn("--document", entry.read_text())
        self.envs.archive(app["environment"], restore=True)
        self.assertIn(" --document %F\n", entry.read_text())
        self.command("app", "shortcut", key, "--no-multiple")
        self.assertEqual(("text,video", False), document_settings(self.store, key))
        self.command("app", "shortcut", key, "--multiple")
        self.apps.edit(key, environment=self.envs.create("別の場所")["id"])
        self.assertEqual(("none", False), document_settings(self.store, key))
        self.assertNotIn("--document", entry.read_text())
        self.assertEqual(baseline, self.config.read_bytes())

    def test_offer_documents_preserves_types_and_refuses_stale_or_duplicate_settings(self):
        self.command("install")
        app = self.apps.add(self.info)
        key = app["id"]
        self.apps.shortcut(key, documents="video", multiple=True)
        before = document_settings(self.store, key)
        self.apps.offer_documents(app, self.info, before, ["text", "music"])
        after = ("text,music,video", True)
        self.assertEqual(after, document_settings(self.store, key, verify=True))
        with self.assertRaises(Problem):
            self.apps.offer_documents(app, self.info, before, ["pdf"])
        with self.assertRaises(Problem):
            self.apps.offer_documents(app, self.info, after, ["video"])
        self.apps.edit(key, name="new")
        with self.assertRaises(Problem):
            self.apps.offer_documents(app, self.info, after, ["pdf"])
        self.assertEqual(after, document_settings(self.store, key, verify=True))
        record = self.store.paths.data / "installation.json"
        data = json.loads(record.read_text())
        for invalid in ([key, key], [None], [[]], [key + "0"], key):
            record.write_text(json.dumps(dict(data, multiple_documents=invalid)))
            with self.subTest(invalid=invalid), self.assertRaises(Problem):
                document_settings(self.store, key)

    def test_moved_app_cannot_take_a_pending_multiple_document_grant(self):
        self.command("install")
        app = self.apps.add(self.info)
        self.apps.shortcut(app["id"], documents="text", multiple=True)
        env = self.envs.create("移動先")
        self.apps.edit(app["id"], environment=env["id"], menu=True, documents="music,video", multiple=True)
        self.assertEqual(("none", False), document_settings(self.store, app["id"], verify=True))

    def test_each_category_advertises_only_reviewed_document_types(self):
        self.command("install")
        key = self.apps.add(self.info)["id"]
        self.apps.shortcut(key, documents=",".join(TYPES), multiple=True)
        entry = self.paths["entry"].with_name(f"{DESKTOP_ID}.App{key}.desktop")
        subprocess.run(["desktop-file-validate", entry], check=True, timeout=5)
        self.assertIn(" --document %F\n", entry.read_text())
        self.assertIn("MimeType=" + mime_types(",".join(TYPES)), entry.read_text())
        for suffix in (".exe", ".msi", ".msix", ".lnk", ".bat", ".sh", ".desktop", ".appx", ".url", ".cmd"):
            self.assertNotIn(suffix, GROUPS)
        for key, ext in (("books", ".EPUB"), ("music", ".flac"), ("art", ".psd"),
                         ("source", ".cpp"), ("data", ".JSON"), ("archives", ".tar.gz")):
            file = self.folder / ("資料" + ext)
            file.write_text("sample")
            self.assertEqual(str(file), selected_file(key, file))
        for value in ("invalid", "", "text,", "text,text", "none,text", "text,application/something",
                      "application/x-executable\nExec=run", ["text"], None):
            with self.subTest(value=value), self.assertRaises(Problem):
                groups(value)
        text = self.folder / "sample.txt"
        text.write_bytes(b"test")
        self.assertEqual([str(text)] * 64, selected_files("text", [text] * 64, multiple=True))
        for paths in ([], [text] * 65, [text, self.folder], [text, self.exe]):
            with self.assertRaises(Problem):
                selected_files("text", paths, multiple=True)

    def test_zip_handler_requires_opt_in_and_never_edits_mimeapps(self):
        baseline = self.config.read_bytes()
        self.command("install", "--zip", fail=True)
        self.command("install", "--open-with")
        self.assertNotIn("application/zip;", self.paths["entry"].read_text())
        self.assertFalse(archive_open(self.store))
        self.command("install", "--zip")
        self.assertTrue(archive_open(self.store))
        self.command("install")
        self.assertIn("application/zip;", self.paths["entry"].read_text())
        self.command("install", "--no-zip")
        self.assertFalse(archive_open(self.store))
        self.assertIn("application/x-msi;", self.paths["entry"].read_text())
        self.command("install", "--zip")
        self.command("install", "--no-open-with")
        self.assertNotIn("MimeType=", self.paths["entry"].read_text())
        self.assertFalse(archive_open(self.store))
        self.command("uninstall")
        self.assertEqual(baseline, self.config.read_bytes())

    def test_changed_shortcut_and_cache_failure_leave_document_settings_intact(self):
        key = self.apps.add(self.info)["id"]
        self.command("install")
        entry = self.paths["entry"].with_name(f"{DESKTOP_ID}.App{key}.desktop")
        self.apps.shortcut(key, documents="text")
        before = entry.read_bytes()
        with patch("winharbor.desktop._update_cache", return_value="失敗"), self.assertRaises(Problem):
            self.apps.shortcut(key, documents="pdf")
        self.assertEqual("text", document_group(self.store, key, verify=True))
        self.assertEqual(before, entry.read_bytes())
        entry.write_text("user changes")
        with self.assertRaises(Problem):
            document_group(self.store, key, verify=True)
        with self.assertRaises(Problem):
            self.apps.shortcut(key, documents="none")
        self.assertEqual("user changes", entry.read_text())

    def test_preserve_unmanaged_and_edited_shortcuts(self):
        key = self.apps.add(self.info)["id"]
        self.command("install")
        entry = self.paths["entry"].with_name(f"{DESKTOP_ID}.App{key}.desktop")
        entry.write_text("user file")
        self.command("app", "shortcut", key, fail=True)
        self.assertEqual("user file", entry.read_text())
        entry.unlink()
        self.command("app", "shortcut", key)
        entry.write_text("user change")
        self.command("app", "remove", key, fail=True)
        self.command("uninstall", fail=True)
        self.assertEqual("user change", entry.read_text())
        self.assertTrue(self.paths["program"].exists())
        self.assertEqual(key, self.apps.list()[0]["id"])
        entry.unlink()
        self.command("app", "remove", key)
        self.assertEqual([], self.apps.list())

    def test_remove_shortcut_on_purge_or_removing_app(self):
        self.command("install")
        for purge in (True, False):
            with self.subTest(purge=purge):
                app = self.apps.add(self.info)
                self.apps.edit(app["id"], menu=True)
                entry = self.paths["entry"].with_name(f'{DESKTOP_ID}.App{app["id"]}.desktop')
                self.assertTrue(entry.is_file())
                if purge:
                    key = app["environment"]
                    self.envs.archive(key)
                    self.envs.purge(key, key)
                else:
                    self.apps.remove(app["id"])
                self.assertFalse(entry.exists())

    def test_menu_and_opt_in_mime_preserve_preference_files(self):
        before = self.config.read_bytes()
        self.command("install")
        path = self.paths["entry"]
        self.assertFalse((path.parent / "mimeinfo.cache").exists())
        self.assertEqual(ARCHIVE.read_bytes(), self.paths["program"].read_bytes())
        self.assertTrue(self.paths["icon"].is_file())
        self.assertIn(" desktop %f\n", path.read_text())
        self.assertNotIn("MimeType=", path.read_text())
        self.command("install", "--open-with")
        self.command("install")
        entry = path.read_text()
        for mime in ("application/x-msdownload", "application/x-msi", "application/x-dosexec",
                     "application/vnd.microsoft.portable-executable", "application/msix", "application/appx",
                     "application/msixbundle", "application/appxbundle"):
            self.assertIn(mime + ";", entry)
        self.assertEqual(DESKTOP_ID + ".desktop", path.name)
        self.command("install", "--no-open-with")
        self.assertNotIn("MimeType=", path.read_text())
        self.command("uninstall")
        self.assertFalse(any(p.exists() for p in self.paths.values()))
        self.assertTrue(self.store.filename.exists())
        self.assertEqual(before, self.config.read_bytes())
        self.assertFalse((path.parent / "mimeapps.list").exists())

    def test_missing_mime_cache_tool_is_visible_only_when_needed(self):
        with patch.dict(os.environ, PATH=str(self.tools)):
            self.assertEqual("", json.loads(self.command("--json", "install").stdout)["error"])
            message = json.loads(self.command("--json", "install", "--open-with").stdout)["error"]
            self.assertIn("desktop-file-utils", message)
        self.command("uninstall")

    def test_quick_open_requires_file_manager_consent_and_survives_reinstallation(self):
        before = self.config.read_bytes()
        self.command("install", "--quick-open", fail=True)
        self.assertFalse(self.paths["entry"].exists())
        self.command("install", "--open-with")
        self.assertIn(" desktop %f\n", self.paths["entry"].read_text())
        self.assertNotIn("--quick", self.paths["entry"].read_text())
        self.command("install", "--quick-open")
        self.assertIn(" desktop --quick %f\n", self.paths["entry"].read_text())
        self.command("install", "--no-quick-open")
        self.command("install")
        entry = self.paths["entry"].read_text()
        self.assertIn(" desktop %f\n", entry)
        self.assertIn("MimeType=", entry)
        self.command("install", "--quick-open")
        self.command("install", "--no-open-with")
        entry = self.paths["entry"].read_text()
        self.assertNotIn("--quick", entry)
        self.assertNotIn("MimeType=", entry)
        self.assertEqual(before, self.config.read_bytes())

    def test_damaged_preferences_cannot_enable_quick_launch_on_update(self):
        self.command("install", "--open-with", "--no-quick-open")
        before = {path: path.read_bytes() for path in self.paths.values()}
        record = self.store.paths.data / "installation.json"
        settings = json.loads(record.read_text())
        for value in (b"{", b"[" * 1200, b"\xff", json.dumps(dict(settings, quick="false")).encode(),
                      json.dumps(dict(settings, advertise=1)).encode()):
            with self.subTest(value=value[:30]):
                record.write_bytes(value)
                result = self.command("install", fail=True)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(record.read_bytes(), value)
                self.assertEqual({path: path.read_bytes() for path in self.paths.values()}, before)

    def test_publication_preserves_late_edits_and_reverts_earlier_writes(self):
        record = self.home / "installation.json"
        first = self.home / "first.desktop"
        later = self.home / "later.desktop"
        first.write_bytes(b"original")
        later.write_bytes(b"previous")
        changes = [(path, hashlib.sha256(path.read_bytes()).hexdigest(), (b"new", 0o644))
                   for path in (first, later)]
        replace = desktop._replace

        def concurrent_edit(path, value, mode):
            replace(path, value, mode)
            if path == first and value == b"new":
                later.write_bytes(b"edited by another app")

        with patch.object(desktop, "_replace", side_effect=concurrent_edit), self.assertRaises(Problem):
            desktop._publish(record, {}, changes)
        self.assertEqual(first.read_bytes(), b"original")
        self.assertEqual(later.read_bytes(), b"edited by another app")
        self.assertFalse(record.exists())

    def test_changed_receipt_stops_publication_without_replacing_the_new_record(self):
        record = self.home / "installation.json"
        record.write_bytes(b"{}")
        shortcut = self.home / "demo.desktop"

        def concurrent_edit():
            record.write_bytes(b'{"advertise":true}')

        with self.assertRaises(Problem):
            desktop._publish(record, {}, [(shortcut, None, (b"new", 0o644))], verify=concurrent_edit)
        self.assertEqual(record.read_bytes(), b'{"advertise":true}')
        self.assertFalse(shortcut.exists())

    def test_reject_oversize_or_invalid_receipts(self):
        record = self.home / "installation.json"
        for data in ({"shortcuts": {"bad": "0" * 64}}, {"hashes": {"program": []}}):
            record.write_text(json.dumps(data))
            with self.assertRaises(Problem):
                desktop._receipt(record)
        with record.open("wb") as stream:
            stream.truncate(desktop.MAX_MANAGED_BYTES + 1)
        with self.assertRaises(Problem):
            desktop._receipt(record)

    def test_does_not_replace_unowned_program(self):
        path = self.paths["program"]
        path.parent.mkdir(parents=True)
        path.write_bytes(b"existing")
        self.command("install", fail=True)
        self.assertEqual(b"existing", path.read_bytes())
        self.assertFalse(self.paths["entry"].exists())

    def test_uninstall_rejects_modified_file_before_removing_anything(self):
        self.command("install")
        self.paths["icon"].write_bytes(b"my icon")
        self.command("uninstall", fail=True)
        self.assertEqual(b"my icon", self.paths["icon"].read_bytes())
        self.assertTrue(self.paths["entry"].is_file())
        self.assertTrue(self.paths["program"].is_file())

    def test_entry_path_quoting_and_supported_mime_only(self):
        path = Path("/tmp/試験 Space & %f %U \x60cmd\x60 $var 'two' a\\b \"quoted\"/winharbor")
        value = render(path, advertise=True).decode()
        line = next(line for line in value.splitlines() if line.startswith("Exec="))
        self.assertIn("%%f %%U", line)
        self.assertIn(r"\\$var", line)
        self.assertNotIn("application/x-executable;", value)
        self.assertNotIn("application/octet-stream;", value)
        self.assertNotIn("application/x-ole-storage;", value)
        self.assertNotIn("sh -c", line)

    def test_packaged_assets_and_crc(self):
        self.assertEqual(b"\x7fELF", ARCHIVE.read_bytes()[:4])
        with zipfile.ZipFile(ARCHIVE) as archive:
            self.assertIsNone(archive.testzip())
            for module in (PROJECT / "winharbor").glob("*.py"):
                self.assertEqual(module.read_bytes(), archive.read(module.relative_to(PROJECT).as_posix()))
            self.assertTrue({"__main__.py", "winharbor/cli.py", "winharbor/jobs.py",
                             "winharbor/assets/icon.svg", "winharbor/assets/style.css",
                             "winharbor/assets/Xbox.cmd", "winharbor/assets/Play.cmd"} <= set(archive.namelist()))
            for name in archive.namelist():
                self.assertNotIn("..", name)
                self.assertNotIn("test", name)
                self.assertFalse(name.endswith((".log", ".pyc", ".exe", ".msi", ".db")))
        recorded = (ARCHIVE.parent / "SHA256SUMS").read_text().split()[0]
        self.assertEqual(hashlib.sha256(ARCHIVE.read_bytes()).hexdigest(), recorded)

    def test_documentation_links_work_in_the_extracted_distribution(self):
        manifest = json.loads((ARCHIVE.parent / "manifest.json").read_bytes())
        paths = {item["path"] for item in manifest["files"]}
        for name in sorted(paths):
            if not name.endswith(".md"):
                continue
            document = PROJECT / name
            for link in re.findall(r"\]\(([^)\n]+)\)", document.read_text()):
                if link.startswith(("https://", "http://", "#")):
                    continue
                target = (document.parent / link.split("#")[0]).resolve().relative_to(PROJECT)
                self.assertIn(str(target), paths, f"Missing file referenced from {name}")

    def test_native_entrypoint_ignores_pythonpath(self):
        marker = self.home / "unexpected-python-startup"
        (self.folder / "sitecustomize.py").write_text(
            f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")
        with patch.dict(os.environ, PYTHONPATH=str(self.folder)):
            self.assertEqual("WinHarbor " + VERSION, self.command("--version").stdout.strip())
        self.assertFalse(marker.exists())

    def test_release_content_modes_and_manifest(self):
        top = f"WinHarbor-{VERSION}"
        package = ARCHIVE.parent / f"{top}-linux-x86_64.tar.gz"
        docs = {"LICENSE", "README.md", "CONTRIBUTING.md", "SECURITY.md", "docs/QUICKSTART.en.md", "docs/GUIDE.md",
                "docs/ARCHITECTURE.md", "docs/COMPATIBILITY.md", "docs/TESTING.md", "docs/images/welcome.png",
                "docs/COMPATIBILITY.en.md", "website/assets/welcome-en.png", "docs/RELEASING.md",
                "docs/TESTING-HISTORY.md", "docs/ADAPTERS.md", "CHANGELOG.md", "CODE_OF_CONDUCT.md"}
        files = docs | {"dist/winharbor", "dist/manifest.json", "dist/SHA256SUMS"}
        with tarfile.open(package, "r:gz") as archive:
            self.assertCountEqual(archive.getnames(), [f"{top}/{path}" for path in files])
            for item in archive:
                path = item.name.removeprefix(top + "/")
                self.assertTrue(item.isfile())
                self.assertEqual(item.mode, 0o755 if path == "dist/winharbor" else 0o644)
                content = archive.extractfile(item).read()
                if path == "dist/SHA256SUMS":
                    self.assertEqual(content.splitlines(), (PROJECT / path).read_bytes().splitlines()[:2])
                else:
                    self.assertEqual(content, (PROJECT / path).read_bytes())
        manifest = json.loads((ARCHIVE.parent / "manifest.json").read_bytes())
        self.assertEqual((manifest["desktopId"], manifest["version"]), (DESKTOP_ID, VERSION))
        features = manifest["optional"]
        self.assertIn("GIO", features["browserLinks"])
        self.assertIn("com.valvesoftware.Steam", features["steamFlatpak"])
        self.assertNotIn("bubblewrap", features["gameMode"])
        self.assertIn("bubblewrap", features["temporaryDllMounts"])
        self.assertCountEqual([e["path"] for e in manifest["files"]], docs | {"dist/winharbor"})
        for entry in manifest["files"]:
            path = PROJECT / entry["path"]
            self.assertEqual(entry["mode"], "0755" if path == ARCHIVE else "0644")
            self.assertEqual(entry["bytes"], path.stat().st_size)
            self.assertEqual(entry["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        checksums = (ARCHIVE.parent / "SHA256SUMS").read_text().splitlines()
        names = ["winharbor", "manifest.json", package.name]
        self.assertEqual(checksums, [f"{hashlib.sha256((ARCHIVE.parent / n).read_bytes()).hexdigest()}  {n}"
                                     for n in names])

    def test_extracted_binary_installs_and_removes_only_its_program_files(self):
        top = f"WinHarbor-{VERSION}"
        binary = self.root / "展開 先" / "winharbor"
        binary.parent.mkdir()
        with tarfile.open(ARCHIVE.parent / f"{top}-linux-x86_64.tar.gz") as archive:
            item = archive.getmember(top + "/dist/winharbor")
            self.assertTrue(item.isfile())
            binary.write_bytes(archive.extractfile(item).read())
            binary.chmod(item.mode)
        before = self.config.read_bytes()
        subprocess.run([binary, "install", "--open-with"], capture_output=True, check=True, timeout=12)
        installed = self.paths["program"]
        version = subprocess.check_output([installed, "--version"], text=True, timeout=12)
        self.assertEqual(version.strip(), f"WinHarbor {VERSION}")
        self.assertEqual(json.loads(subprocess.check_output([installed, "--json", "env", "list"], timeout=12)), [])
        subprocess.run([installed, "uninstall"], capture_output=True, check=True, timeout=12)
        self.assertFalse(any(path.exists() for path in self.paths.values()))
        self.assertTrue(self.store.filename.is_file())
        self.assertEqual(before, self.config.read_bytes())

    def test_xdg_custom_paths_and_home_with_metacharacters(self):
        new_home = self.root / "確認 10% & $money 'quoted'"
        data = self.root / "custom data"
        with patch.dict(os.environ, HOME=str(new_home), XDG_DATA_HOME=str(data)):
            self.command("install", "--open-with")
            files = destinations()
            self.assertEqual(files["entry"].parent, data / "applications")
            self.assertEqual(files["program"].parent, new_home / ".local/bin")
            proc = subprocess.run([files["program"], "--json", "env", "list"], check=True,
                                  capture_output=True, text=True)
            self.assertEqual([], json.loads(proc.stdout))
            self.command("uninstall")
