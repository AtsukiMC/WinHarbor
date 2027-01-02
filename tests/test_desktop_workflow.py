"""Failure and recovery cases shared by the launcher and desktop."""

import os
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from support import Case, pe

from winharbor import (
    apps,
    desktop,
    drives,
    file_sets,
    locations,
    media,
    readiness,
    resolve,
    restore_points,
    updates,
)
from winharbor.common import Problem, digest, inspect_file


class DesktopWorkflow(Case):
    def test_replaced_editor_is_pinned_without_extending_the_desktop_grant(self):
        app = self.apps.edit(self.apps.add(self.info)["id"], trust=True)
        doc = self.home / "書類.txt"
        doc.write_text("draft")
        self.exe.write_bytes(self.exe.read_bytes() + b"updated")
        info = inspect_file(self.exe)
        self.assertTrue(self.jobs.file_changed(app, info))
        reviewed = digest(info)
        app = self.apps.confirm(app, info, game=False, fingerprint="")
        self.exe.write_bytes(self.exe.read_bytes() + b"swapped")
        result = self.wait(self.jobs.run(app, files=[doc], reviewed=reviewed))
        self.assertEqual(result["phase"], "failed")
        self.assertIn("確認後", result["error"])
        self.assertFalse(self.store.get("apps", app["id"])["trusted"])

    def test_review_changes_skip_and_reject_a_second_replacement(self):
        editor = self.apps.add(self.info)
        other = self.apps.add(inspect_file(pe(self.home / "second.exe")))
        docs = [self.home / f"資料 {i}.txt" for i in range(12)]
        for path in docs:
            path.write_text("draft")
        group = file_sets.save(self.jobs, "資料", [(p, editor if i else other) for i, p in enumerate(docs)])
        path = Path(other["path"])
        path.write_bytes(path.read_bytes() + b"update")
        with patch.object(self.jobs, "submit", return_value="key") as submit:
            with self.assertRaises(file_sets.ReviewRequired) as error:
                file_sets.open_all(self.jobs, group)
            submit.assert_not_called()
            issue, = error.exception.issues
            self.assertEqual(issue.entry.path, str(docs[0]))
            keys = file_sets.open_all(self.jobs, replace(group, entries=group.entries[1:]))
            self.assertEqual(len(keys), 11)
            path.write_bytes(path.read_bytes() + b"unexpected")
            with self.assertRaises(Problem):
                file_sets.approve_changes(self.jobs, group, [issue])
            _, issues = file_sets.check_set(self.jobs, group)
            file_sets.approve_changes(self.jobs, group, issues)
            saved, = file_sets.saved_sets(self.store)
            self.assertEqual(len(file_sets.open_all(self.jobs, saved)), 12)
            self.assertFalse(self.store.get("apps", other["id"])["trusted"])
            with self.assertRaises(Problem):
                file_sets.open_all(self.jobs, group)

    def test_set_permission_does_not_refresh_the_desktop_fingerprint(self):
        editor = self.apps.add(self.info)
        doc = self.home / "document.txt"
        doc.write_text("first")
        old = digest(self.info)
        self.wait(self.jobs.run(editor, reviewed=old))
        group = file_sets.save(self.jobs, "draft", [(doc, editor)])
        self.exe.write_bytes(self.exe.read_bytes() + b"new image")
        _, issues = file_sets.check_set(self.jobs, group)
        file_sets.approve_changes(self.jobs, group, issues)
        saved, = file_sets.saved_sets(self.store)
        key, = file_sets.open_all(self.jobs, saved)
        self.assertEqual(self.wait(key)["phase"], "done")
        self.assertEqual(self.jobs.known_digest(editor, inspect_file(self.exe)), old)
        file_sets.save(self.jobs, "revised", [(doc, editor)], saved)

    def test_partial_submission_can_retry_without_replaying_earlier_files(self):
        editor = self.apps.add(self.info)
        docs = [self.home / f"{i}.txt" for i in range(2)]
        for doc in docs:
            doc.touch()
        group = file_sets.save(self.jobs, "set", [(d, editor) for d in docs])
        with patch.object(self.jobs, "submit", side_effect=["ok", Problem("busy"), "second"]) as submit:
            with self.assertRaises(file_sets.Interrupted) as error:
                file_sets.open_all(self.jobs, group)
            self.assertEqual(error.exception.keys, ["ok"])
            file_sets.open_all(self.jobs, replace(group, entries=group.entries[1:]))
            self.assertEqual(submit.call_args.kwargs["files"].checked_paths(), [str(docs[1])])

    def test_shortcut_contains_only_the_id_and_cannot_replace_files(self):
        doc = self.home / "重要な文書.txt"
        doc.touch()
        group = file_sets.save(self.jobs, "資料 %F $HOME", [(doc, self.apps.add(self.info))])
        with patch.object(desktop, "_available", return_value=True):
            path = desktop.export_set(self.store, group, self.home)
            command, = [s for s in path.read_text().splitlines() if s.startswith("Exec=")]
            self.assertTrue(command.endswith(" file-set " + group.id))
            self.assertNotIn(doc.name, path.read_text())
            self.assertNotIn(group.name, command)
            with self.assertRaises(Problem):
                desktop.export_set(self.store, group, self.home)

    def test_restore_as_copy_preserves_links_and_current_data(self):
        env = self.initialized()
        prefix = self.envs.prefix(env)
        folders = locations.Folders(self.envs)
        folders.home_drive(env["id"], connect=True)
        folders.pin(env["id"], drives.selection(self.store, self.folder))
        source = prefix / "drive_c/app.ini"
        source.write_text("before")
        external = self.home / "unrelated"
        external.mkdir()
        (prefix / "drive_c/shared").symlink_to(external)
        (prefix / "drive_c/local").symlink_to(source)
        with self.envs.lease(env["id"], shared=True), self.assertRaises(Problem):
            restore_points.snapshot(self.envs, env["id"])
        point = restore_points.snapshot(self.envs, env["id"])
        source.write_text("after")
        clone = restore_points.restore(self.envs, point["point"])
        target = self.envs.prefix(clone) / "drive_c"
        self.assertFalse((target.parent / "dosdevices/h:").is_symlink())
        self.assertFalse((target.parent / "dosdevices/p:").is_symlink())
        self.assertTrue((prefix / "dosdevices/h:").is_symlink())
        self.assertTrue((prefix / "dosdevices/p:").is_symlink())
        self.assertEqual((target / "local").resolve(), target / "app.ini")
        self.assertEqual((target / "shared").readlink(), external)
        self.assertEqual((target / "app.ini").read_text(), "before")
        self.assertEqual(source.read_text(), "after")
        self.assertNotEqual(env["id"], clone["id"])
        registry = restore_points._root(self.envs) / point["point"] / "prefix" / "user.reg"
        registry.unlink()
        registry.symlink_to(prefix / "user.reg")
        with self.assertRaises(Problem):
            restore_points.restore(self.envs, point["point"])

    def test_same_second_restore_point_subtitles_use_distinct_ids(self):
        created = "2027-01-01T12:00:00"
        first = "1" * 8 + "2" * 24
        second = "1" * 8 + "3" * 24
        previous = "4" * 32
        subtitles = restore_points._subtitles([
            {"name": "Writer", "created": created, "point": first},
            {"name": "Writer", "created": created, "point": second},
            {"name": "Writer", "created": "2026-12-30T12:00:00", "point": previous},
        ])
        self.assertEqual(subtitles[first], "2027-01-01 12:00:00 · ID " + first[:9])
        self.assertEqual(subtitles[second], "2027-01-01 12:00:00 · ID " + second[:9])
        self.assertEqual(subtitles[previous], "2026-12-30 12:00:00")

    def test_restore_uses_reregistered_wine_only_at_the_original_location(self):
        runtime = self.envs.register("local", self.tools / "wine")
        key = self.envs.create("local", runtime=runtime["id"])["id"]
        self.assertEqual(self.wait(self.jobs.submit(self.store.get("environments", key)))["phase"], "done")
        saved = restore_points.snapshot(self.envs, key)
        self.envs.archive(key)
        self.envs.purge(key, key)
        self.envs.unregister(runtime["id"])
        with self.assertRaises(Problem):
            restore_points.restore(self.envs, saved["point"])
        new = self.envs.register("reregistered", self.tools / "wine")
        clone = restore_points.restore(self.envs, saved["point"])
        self.assertNotEqual(new["id"], runtime["id"])
        self.assertEqual(clone["runtime"], new["id"])

    def test_preflight_requires_verified_dll_and_caches_only_successful_probe(self):
        session = SimpleNamespace(env={"WINEARCH": "win64"}, wine=SimpleNamespace(version="11.0"), prefix=self.home)
        with patch.object(media, "_cache_key", return_value="a" * 64), patch.object(media, "_probe") as probe:
            self.assertIn("未確認", readiness.encoder_status(session))
            probe.assert_not_called()
            probe.side_effect = (False, True, True)
            self.assertFalse(media._available(session))
            self.assertTrue(media._available(session))
            self.assertTrue(media._available(session))
            self.assertEqual(probe.call_count, 2)
            with patch.object(media, "_cache_key", return_value="b" * 64):
                self.assertTrue(media._available(session))
                self.assertEqual(probe.call_count, 3)

    def test_cuda_uses_driver_layout_and_platform_not_a_product_name(self):
        (self.folder / "nvcuda.dll").write_bytes(b"windows")
        with patch.object(resolve, "driver_present", return_value=True):
            self.assertTrue(resolve.supported(self.info))
            with patch.object(resolve.components, "check_platform", side_effect=Problem("unavailable")):
                self.assertIsNone(resolve.prompt(self.store, self.home, self.info))
            with self.store.transaction(write=True) as db:
                self.store.set_preference(db, resolve._permission(self.home, self.info.path), "1")
            self.assertTrue(resolve.configured(self.store, self.home, self.info.path))
            self.assertFalse(resolve.configured(self.store, self.home, "another.exe"))

    def test_agreeing_installation_records_rank_an_unknown_program(self):
        main = SimpleNamespace(name="Tool", path="/apps/main.exe")
        helper = SimpleNamespace(name="Sidecar", path="/apps/helper.exe")
        with (patch.object(apps.start_menu, "programs", return_value=[main.path, helper.path]),
              patch.object(apps.registry, "programs", return_value=[main.path])):
            self.assertEqual(apps.recommended_programs(self.home, "bundle", [helper, main], []), [main])

    def test_native_update_requires_owner_and_uploaded_asset(self):
        name = "winharbor_8.0.0_amd64.deb"
        with (patch.object(Path, "is_file", return_value=True), patch.object(updates.subprocess, "run") as call):
            call.return_value.stdout = b"winharbor: /usr/bin/winharbor"
            self.assertEqual(updates.package_asset("8.0.0", [{"state": "uploaded", "name": name}]), name)
            self.assertFalse(updates.package_asset("8.0.0", [{"state": "new", "name": name}]))
            call.return_value.stdout = b"other"
            self.assertFalse(updates.package_asset("8.0.0", [{"state": "uploaded", "name": name}]))

    def test_fast_failure_is_not_a_successful_desktop_launch(self):
        with patch.object(self.jobs, "wait", return_value={"ended": None, "pid": os.getpid(), "code": None, "error": ""}), (
            patch.object(self.jobs, "get", return_value={"ended": 1, "error": "failed", "code": 5})
        ):
            self.assertEqual(self.jobs.desktop_start("request")["code"], 5)
