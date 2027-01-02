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

    def test_folder_hints_only_cover_same_named_files(self):
        self.assertEqual(file_sets.folder_hints(["/work/January/Agenda.txt", "/work/February/Agenda.txt",
                                                 "/work/January/Budget.txt"]),
                         {"/work/January/Agenda.txt": "January", "/work/February/Agenda.txt": "February"})
        self.assertEqual(file_sets.folder_hints(["/a/2026/notes.txt", "/b/2026/notes.txt", "/c/notes.txt"]),
                         {"/a/2026/notes.txt": "a/2026", "/b/2026/notes.txt": "b/2026", "/c/notes.txt": "/c"})
        self.assertEqual(file_sets.folder_hints(["/notes.txt", "/a/notes.txt"]),
                         {"/notes.txt": "/", "/a/notes.txt": "a"})
        self.assertEqual(file_sets.folder_hints(["/a/one.txt", "/a/one.txt", "/a/two.txt"]), {})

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
