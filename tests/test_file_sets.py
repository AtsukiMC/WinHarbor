"""Exercise saved sets against the temporary catalog and fake Wine workers."""

from unittest.mock import patch

from support import Case, pe

from winharbor import file_sets
from winharbor.common import Problem, inspect_file
from winharbor.store import Store


class FileSets(Case):
    def setUp(self):
        super().setUp()
        self.notes = self.folder / "取材メモ & 写真.txt"
        self.notes.write_text("draft")
        self.plan = self.folder / "map.pdf"
        self.plan.write_bytes(b"example")
        self.editor = self.apps.add(self.info, args=["--edit"])
        self.reader = self.apps.add(inspect_file(pe(self.home / "reader.exe")), fresh=True)
        self.pairs = [(self.notes, self.editor), (self.plan, self.reader)]

    def test_save_reload_and_run_original_files_across_prefixes(self):
        before = self.apps.list()
        group = file_sets.save(self.jobs, "  週末の取材  ", self.pairs)
        self.assertEqual(group.name, "週末の取材")
        self.assertEqual(file_sets.saved_sets(Store()), [group])
        replacement = self.home / "write.tmp"
        replacement.write_text("updated")
        replacement.replace(self.notes)
        keys = file_sets.open_all(self.jobs, group)
        self.assertEqual(len(keys), 2)
        for key, (path, target) in zip(keys, self.pairs):
            result = self.wait(key)
            self.assertEqual(result["phase"], "done", self.jobs.log(key))
            env = self.store.get("environments", target["environment"])
            run, = [item for item in self.trace(env) if item["args"][0] == target["path"]]
            self.assertEqual(run["prefix"], str(self.store.paths.prefix(env["id"])))
            self.assertTrue(run["args"][-1].endswith("\\" + path.name), run["args"])
            self.assertEqual(run["args"][1:-1], ["--edit"] if path == self.notes else [])
        file_sets.remove(self.store, group)
        self.assertEqual(file_sets.saved_sets(self.store), [])
        self.assertEqual(self.store.query("SELECT * FROM file_set_entries"), [])
        self.assertEqual(self.apps.list(), before)
        self.assertEqual(self.notes.read_text(), "updated")
        self.assertTrue(self.plan.is_file())

    def test_full_set_reuses_one_app_and_keeps_file_order(self):
        paths = [self.folder / f"page-{i}.txt" for i in range(12)]
        for path in paths:
            path.write_text(path.name)
        pairs = [(path, self.editor) for path in paths]
        file_sets.save(self.jobs, "pages", pairs)
        group, = file_sets.saved_sets(self.store)
        with patch.object(self.jobs, "submit", return_value="queued") as submit:
            file_sets.open_all(self.jobs, group)
            requests = [call.kwargs["files"] for call in submit.call_args_list]
            self.assertEqual([request.checked_paths()[0] for request in requests], list(map(str, paths)))

    def test_reject_invalid_files_and_duplicate_names(self):
        setup = self.apps.add(inspect_file(pe(self.home / "setup.exe")))
        for bad in [[], [self.pairs[0]] * 2, [self.pairs[0]] * 13, [(self.exe, self.reader)],
                    [(self.folder, self.editor)], [(self.notes, setup)]]:
            with self.subTest(bad=bad), self.assertRaises(Problem):
                file_sets.save(self.jobs, "one", bad)
        group = file_sets.save(self.jobs, "one", self.pairs)
        with self.assertRaises(Problem):
            file_sets.save(self.jobs, "one", self.pairs[:1])
        self.assertEqual(file_sets.saved_sets(self.store), [group])

    def test_missing_or_redirected_document_blocks_entire_set(self):
        group = file_sets.save(self.jobs, "one", self.pairs)
        self.plan.unlink()
        with patch.object(self.jobs, "submit") as submit:
            with self.assertRaises(Problem):
                file_sets.open_all(self.jobs, group)
            self.plan.symlink_to(self.home / "other.pdf")
            self.plan.write_text("unrelated")
            with self.assertRaises(Problem):
                file_sets.open_all(self.jobs, group)
            submit.assert_not_called()

    def test_replacement_executable_and_removed_app_do_not_retarget(self):
        group = file_sets.save(self.jobs, "one", self.pairs)
        with open(self.reader["path"], "ab") as output:
            output.write(b"changed")
        with self.assertRaises(Problem):
            file_sets.open_all(self.jobs, group)
        self.apps.remove(self.reader["id"])
        self.apps.add(inspect_file(self.reader["path"]))
        with self.assertRaises(Problem):
            file_sets.open_all(self.jobs, group)
        self.assertEqual(self.jobs.list(), [])
        self.assertEqual(file_sets.saved_sets(self.store), [group])

    def test_migration_and_concurrent_edit(self):
        self.store.execute("DROP TABLE file_set_entries")
        self.store.execute("DROP TABLE file_sets")
        self.assertEqual(file_sets.saved_sets(Store()), [])
        group = file_sets.save(self.jobs, "one", self.pairs)
        changed = file_sets.save(self.jobs, "two", self.pairs[1:], group)
        with self.assertRaises(Problem):
            file_sets.save(self.jobs, "three", self.pairs, group)
        with self.assertRaises(Problem):
            file_sets.remove(self.store, group)
        with self.assertRaises(Problem):
            file_sets.open_all(self.jobs, group)
        self.assertEqual(file_sets.saved_sets(self.store), [changed])
        self.assertEqual(self.jobs.list(), [])

    def test_export_set_refresh_after_rename_and_protect_conflict(self):
        import json

        from winharbor import desktop

        program = self.home / "winharbor-runner.py"
        program_bytes = b"# runner\n"
        program.write_bytes(program_bytes)
        receipt = self.store.paths.data / "installation.json"
        receipt.write_text(json.dumps({
            "version": desktop.VERSION,
            "hashes": {"program": desktop._hash(program_bytes)},
        }), encoding="utf-8")

        desktop_dir = self.home / "Desktop"
        desktop_dir.mkdir()

        with patch.object(desktop, "destinations", return_value={"program": program}):
            group = file_sets.save(self.jobs, "My notes", self.pairs)
            path = desktop.export_set(self.store, group, desktop_dir)
            original = path.read_text(encoding="utf-8")
            self.assertIn("Name=My notes\n", original)

            renamed = file_sets.save(self.jobs, "Renamed", self.pairs, group)
            with self.assertRaises(desktop.ShortcutExists) as ctx:
                desktop.export_set(self.store, renamed, desktop_dir)
            self.assertTrue(ctx.exception.can_refresh)
            self.assertEqual(ctx.exception.existing_name, "My notes")
            self.assertEqual(ctx.exception.path, path)
            self.assertEqual(path.read_text(encoding="utf-8"), original)

            refreshed = desktop.export_set(self.store, renamed, desktop_dir, replace=True)
            self.assertEqual(refreshed, path)
            updated = path.read_text(encoding="utf-8")
            self.assertIn("Name=Renamed\n", updated)
            self.assertNotIn("Name=My notes\n", updated)
            self.assertEqual(path.stat().st_mode & 0o777, 0o700)

            # A Name-only user edit must never be overwritten, even with replace=True.
            name_edited = updated.replace("Name=Renamed\n", "Name=Custom label\n")
            path.write_text(name_edited, encoding="utf-8")
            with self.assertRaises(desktop.ShortcutExists) as name_conflict:
                desktop.export_set(self.store, renamed, desktop_dir)
            self.assertFalse(name_conflict.exception.can_refresh)
            with self.assertRaises(desktop.ShortcutExists) as name_replace_conflict:
                desktop.export_set(self.store, renamed, desktop_dir, replace=True)
            self.assertFalse(name_replace_conflict.exception.can_refresh)
            self.assertEqual(path.read_text(encoding="utf-8"), name_edited)

            # An unrecorded existing shortcut must also stay intact.
            path.write_text(updated, encoding="utf-8")
            saved_receipt = json.loads(receipt.read_text(encoding="utf-8"))
            saved_receipt.pop("file_set_shortcuts", None)
            receipt.write_text(json.dumps(saved_receipt), encoding="utf-8")
            with self.assertRaises(desktop.ShortcutExists) as unrecorded_conflict:
                desktop.export_set(self.store, renamed, desktop_dir, replace=True)
            self.assertFalse(unrecorded_conflict.exception.can_refresh)
            self.assertEqual(path.read_text(encoding="utf-8"), updated)

            # An edited or unrelated file must never be overwritten, even with replace=True.
            edited = updated + "Comment=user edited\n"
            path.write_text(edited, encoding="utf-8")
            with self.assertRaises(desktop.ShortcutExists) as conflict:
                desktop.export_set(self.store, renamed, desktop_dir, replace=True)
            self.assertFalse(conflict.exception.can_refresh)
            self.assertEqual(path.read_text(encoding="utf-8"), edited)

            # A symlink at the shortcut destination must also remain untouched.
            target = self.home / "keep.txt"
            target.write_text("keep me", encoding="utf-8")
            path.unlink()
            path.symlink_to(target)
            with self.assertRaises(desktop.ShortcutExists) as link_conflict:
                desktop.export_set(self.store, renamed, desktop_dir, replace=True)
            self.assertFalse(link_conflict.exception.can_refresh)
            self.assertTrue(path.is_symlink())
            self.assertEqual(target.read_text(encoding="utf-8"), "keep me")
