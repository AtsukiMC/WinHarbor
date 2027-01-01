import json
import os
import shutil
import struct
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from support import Case, msi, pe

from winharbor.apps import Program, setup_matches
from winharbor.common import (
    Paths,
    Problem,
    arguments,
    checked_id,
    digest,
    inspect_file,
    parse_arguments,
    search_key,
    unprivileged,
    xdg,
)
from winharbor.environments import check_purge_mounts
from winharbor.inventory import packages
from winharbor.store import Store


class Validation(Case):
    def test_search_matches_width_kana_case_and_combining_marks(self):
        self.assertEqual(search_key(" ﾒﾓ ＡｂＣ "), search_key("めも Abc"))
        self.assertEqual(search_key("カ\u3099イト\u3099"), search_key("がいど"))
        self.assertNotEqual(search_key("ソフト 1"), search_key("ソフト 2"))

    def test_refuses_root_and_setuid(self):
        for real, effective in ((0, 0), (0, 1000), (1000, 0), (1000, 1001)):
            with (patch("os.getuid", return_value=real), patch("os.geteuid", return_value=effective),
                  self.assertRaises(Problem)):
                unprivileged()

    def test_xdg_defaults_relative_and_absolute(self):
        self.assertEqual(self.home / ".local/share/winharbor", self.store.paths.data)
        self.assertEqual(self.home / ".local/state/winharbor/logs", self.store.paths.logs)
        os.environ["XDG_DATA_HOME"] = "relative"
        self.assertEqual(self.home / "fallback", xdg("XDG_DATA_HOME", "fallback"))
        os.environ["XDG_DATA_HOME"] = str(self.home / "Data area")
        self.assertEqual(self.home / "Data area/winharbor", Paths.current().data)

    def test_private_directories_and_catalog(self):
        for path in (self.store.paths.prefixes, self.store.paths.data, self.store.paths.logs):
            self.assertEqual(0o700, path.stat().st_mode & 0o777)
        self.assertEqual(0o600, self.store.filename.stat().st_mode & 0o777)
        self.store.paths.data.chmod(0o755)
        with self.assertRaises(Problem):
            Store()

    def test_catalog_refuses_hard_links_before_chmod(self):
        copy = self.home / "external"
        copy.hardlink_to(self.store.filename)
        copy.chmod(0o640)
        with self.assertRaisesRegex(Problem, "カタログ"):
            Store()
        self.assertEqual(0o640, copy.stat().st_mode & 0o777)

    def test_special_files_and_non_windows_extensions(self):
        pipe = self.folder / "pipe.exe"
        os.mkfifo(pipe)
        for path in (pipe, self.folder, pe(self.folder / "file.com")):
            with self.assertRaises(Problem):
                inspect_file(path)

    def test_invalid_pe(self):
        for payload in (b"", b"MZ", b"MZ" + b"\xff" * 64, b"MZ" + b"\0" * 128):
            self.exe.write_bytes(payload)
            with self.assertRaises(Problem):
                inspect_file(self.exe)
        with self.assertRaisesRegex(Problem, "DLL"):
            inspect_file(pe(self.exe, dll=True))
        for offset, value in ((84, 0xAA64), (86, 0), (100, 1024), (104, 0x10B)):
            data = bytearray(pe(self.exe).read_bytes())
            struct.pack_into("<H", data, offset, value)
            self.exe.write_bytes(data)
            with self.assertRaises(Problem):
                inspect_file(self.exe)

    def test_msi_database_not_just_ole_magic(self):
        path = msi(self.folder / "setup.MsI")
        self.assertEqual(inspect_file(path).kind, "msi")
        for offset in (0, 26, 30, 48, 1090, 1104):
            data = bytearray(msi(path).read_bytes())
            data[offset] ^= 0xFF
            path.write_bytes(data)
            with self.assertRaises(Problem):
                inspect_file(path)

    def test_file_identity_change_during_hash(self):
        self.exe.write_bytes(self.exe.read_bytes() + b"new")
        with self.assertRaises(Problem):
            digest(self.info)

    def test_replaced_by_fifo_or_link_does_not_block_digest(self):
        self.exe.unlink()
        os.mkfifo(self.exe)
        with self.assertRaises(Problem):
            digest(self.info)
        self.exe.unlink()
        self.exe.symlink_to(self.exe)
        with self.assertRaises((OSError, Problem)):
            inspect_file(self.exe)

    def test_json_arguments_require_a_string_array(self):
        for invalid in ("null", "{}", "true", "1", "[2]", '["ok",null]', '[', r'["\u0000"]', r'["\ud800"]'):
            with self.subTest(invalid=invalid), self.assertRaises(Problem):
                parse_arguments(invalid)
        self.assertEqual(["", "a b", "日本語"], parse_arguments('["", "a b", "日本語"]'))

    def test_ids_and_args(self):
        for key in ("../danger", "xyz", "a" * 33, "A" * 32):
            with self.assertRaises(Problem):
                checked_id(key)
        for bad in (["\0", "x"], [8], "a", {"a": 1}, ["a" * 32001]):
            with self.assertRaises(Problem):
                arguments(bad)

    def test_inventory_unicode_and_no_arbitrary_commands(self):
        reg = self.home / "fixture.reg"
        reg.write_text(r'''[Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\demo] 3
"DisplayName"="\x65e5\x672c \"test\""
"DisplayVersion"="1.2"
"UninstallString"="do not run"

[Software\\Other\\Uninstall\\foo]
"DisplayName"="wrong"
''')
        self.assertEqual([{"DisplayName": '日本 "test"', "DisplayVersion": "1.2"}], list(packages(reg)))


class Catalog(Case):
    def test_relocate_preserves_identity_without_transferring_permissions(self):
        old = self.apps.add(self.info, args=["設定 1"], trusted=digest(self.info), share=True,
                            cwd=str(self.folder), game=True)
        target = self.exe.rename(self.home / "整理したアプリ.exe")
        current = self.apps.relocate(old, inspect_file(target))
        self.assertEqual({**old, "path": str(target), "cwd": "", "trusted": "", "folder": None}, current)
        self.assertEqual([], self.jobs.list())

    def test_relocate_rejects_installer_wrong_drive_and_existing_registration(self):
        old = self.apps.add(self.info)
        self.exe.rename(self.folder / "renamed.exe")
        extra = self.envs.create("別の場所")
        drive = self.store.paths.prefix(extra["id"]) / "drive_c"
        drive.mkdir(parents=True)
        other = pe(self.home / "other.exe")
        self.apps.add(inspect_file(other))
        for candidate in (pe(self.home / "Setup.exe"), msi(self.home / "Setup.msi"),
                          pe(drive / "reader.exe"), other):
            with self.subTest(file=candidate), self.assertRaises(Problem):
                self.apps.relocate(old, inspect_file(candidate))
        self.assertEqual(old, self.store.get("apps", old["id"]))

    def test_relocate_rejects_old_setup_and_unreadable_source(self):
        setup = pe(self.folder / "ExampleSetup.exe")
        installer = self.apps.add(inspect_file(setup))
        setup.unlink()
        moved = inspect_file(pe(self.home / "moved.exe"))
        with self.assertRaisesRegex(Problem, "インストーラー"):
            self.apps.relocate(installer, moved)
        original = self.apps.add(self.info)
        self.folder.chmod(0)
        try:
            with self.assertRaisesRegex(Problem, "アクセスできません"):
                self.apps.relocate(original, moved)
        finally:
            self.folder.chmod(0o700)
        for record in (original, installer):
            self.assertEqual(record, self.store.get("apps", record["id"]))

    def test_relocate_fails_if_either_file_or_registration_changes(self):
        old = self.apps.add(self.info)
        moved = self.exe.rename(self.home / "new.exe")
        selected = inspect_file(moved)
        pe(self.exe)
        with self.assertRaisesRegex(Problem, "元の場所"):
            self.apps.relocate(old, selected)
        self.exe.unlink()
        pe(moved, x64=False)
        with self.assertRaisesRegex(Problem, "変わりました"):
            self.apps.relocate(old, selected)
        self.store.execute("UPDATE apps SET name='更新後' WHERE id=?", old["id"])
        with self.assertRaisesRegex(Problem, "変わりました"):
            self.apps.relocate(old, inspect_file(moved))
        self.assertEqual({**old, "name": "更新後"}, self.store.get("apps", old["id"]))

    def test_relocate_blocks_running_job(self):
        old = self.apps.add(self.info)
        moved = self.exe.rename(self.home / "new.exe")
        self.store.execute("INSERT INTO jobs(id,environment,env_name,app,title,path,kind,started,phase) "
                           "VALUES ('job',?,'Windows',?,'Test',?,'exe',1,'running')",
                           old["environment"], old["id"], old["path"])
        with self.assertRaisesRegex(Problem, "終了"):
            self.apps.relocate(old, inspect_file(moved))
        self.assertEqual(old, self.store.get("apps", old["id"]))

    def test_no_shared_download_folder_or_reserved_filename_collision(self):
        folder = self.home / "ダウンロード"
        folder.mkdir()
        info = inspect_file(pe(folder / ("a" * 32 + ".exe")))
        with self.assertRaisesRegex(Problem, "専用"):
            self.apps.add(info, share=True)
        app = self.apps.add(info)
        self.assertEqual(app, self.store.get("apps", app["id"]))

    def test_exact_then_explicit_longest_folder_then_independent(self):
        one, two = self.envs.create("甲"), self.envs.create("乙")
        self.apps.add(self.info, one["id"], share=True)
        child = self.folder / "child"
        child.mkdir()
        helper = inspect_file(pe(child / "helper.exe"))
        self.assertEqual(one["id"], self.apps.suggest(helper)[0]["id"])
        self.apps.add(helper, "乙", share=True)
        self.assertEqual(two["id"], self.apps.suggest(inspect_file(pe(child / "b.exe")))[0]["id"])
        exact = self.apps.add(inspect_file(pe(child / "c.exe")), "甲")
        self.assertEqual(one["id"], self.apps.suggest(inspect_file(exact["path"]))[0]["id"])
        outside = inspect_file(pe(self.home / "independent.exe"))
        self.assertEqual((None, None), self.apps.suggest(outside))
        self.apps.add(outside)
        self.assertEqual(3, len(self.envs.list()))

    def test_same_basename_does_not_force_same_environment(self):
        self.envs.set_default(separate=True)
        a = self.apps.add(self.info)
        b = self.apps.add(inspect_file(pe(self.home / self.exe.name)))
        self.assertNotEqual(a["environment"], b["environment"])
        with self.assertRaisesRegex(Problem, "同名"):
            self.store.get("apps", a["name"])

    def test_full_path_canonicalization(self):
        alias = self.home / "alias.exe"
        alias.symlink_to(self.exe)
        app = self.apps.add(inspect_file(alias))
        self.assertEqual(app, self.apps.suggest(self.info)[1])
        self.assertEqual(app["path"], str(self.exe))

    def test_conflicting_folder_mapping_rolls_back(self):
        one = self.apps.add(self.info, share=True)
        two = self.envs.create("other")
        with self.assertRaises(Problem):
            self.apps.add(inspect_file(pe(self.folder / "child.exe")), two["id"], share=True)
        self.assertEqual([one["id"]], [r["id"] for r in self.apps.list()])

    def test_atomic_parallel_registration(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _: self.apps.add(self.info, reuse=True), range(12)))
        self.assertEqual(1, len({row["id"] for row in results}))
        self.assertEqual(1, len(self.envs.list()))

    def test_edit_preserves_exact_arguments_but_invalidates_trust(self):
        app = self.apps.add(self.info)
        values = ["", "abc def", "$HOME", "\"quote\"", "日本語"]
        new = self.apps.edit(app["id"], args=values, cwd=str(self.home), name="新しい名前", trust=True)
        self.assertEqual(values, json.loads(new["args"]))
        self.assertEqual(digest(self.info), new["trusted"])
        self.assertEqual("", self.apps.edit(app["id"], name="改名")["trusted"])
        self.apps.remove(app["id"])
        self.assertTrue(self.exe.exists())
        self.assertEqual(1, len(self.envs.list()))

    def test_edit_rejects_a_path_registered_to_another_app(self):
        app = self.apps.add(self.info, name="編集 {0}")
        taken = self.apps.add(inspect_file(pe(self.home / "Arcade.exe")), name="アーケード {0}")
        with self.assertRaisesRegex(Problem, r"「アーケード \{0\}」として登録済み"):
            self.apps.edit(app["id"], path=taken["path"], name="変更後")
        self.assertEqual([app, taken], [self.store.get("apps", row["id"]) for row in (app, taken)])

        self.assertEqual(app, self.apps.edit(app["id"], path=app["path"]))
        unused = pe(self.home / "Unused.exe")
        self.assertEqual({**app, "path": str(unused)}, self.apps.edit(app["id"], path=str(unused)))
        self.assertEqual(taken, self.store.get("apps", taken["id"]))

    def test_archived_registration_does_not_hijack_other_environment(self):
        app = self.apps.add(self.info)
        self.envs.archive(app["environment"])
        self.assertFalse(self.apps.list())
        with self.assertRaises(Problem):
            self.apps.suggest(self.info)
        self.envs.archive(app["environment"], restore=True)
        self.assertEqual(app, self.apps.suggest(self.info)[1])

    def test_purge_confirmation_and_retained_data(self):
        env = self.initialized()
        prefix = self.store.paths.prefix(env["id"])
        self.apps.add(self.info, env["id"])
        (prefix / "drive_c" / "linked").symlink_to(self.home)
        with self.assertRaises(Problem):
            self.envs.purge(env["id"], env["id"])
        self.envs.archive(env["id"])
        with self.assertRaises(Problem):
            self.envs.purge(env["id"], env["name"])
        self.envs.purge(env["id"], env["id"])
        self.assertFalse(prefix.exists())
        self.assertTrue(self.exe.exists())
        self.assertFalse(self.envs.list(archived=True))
        self.assertEqual("done", self.jobs.list()[0]["phase"])

    def test_bind_mount_and_unavailable_mount_table_prevent_purge(self):
        path = self.store.paths.prefix("a" * 32)
        head = b"51 1 8:3 /folder "
        escape = os.fsencode(path).replace(b" ", rb"\040")
        for data in (b"", b"bad line", head + escape + b" rw", head + escape + b"/drive_c/saved rw"):
            with patch.object(Path, "read_bytes", return_value=data), self.assertRaises(Problem):
                check_purge_mounts(path)
        with patch.object(Path, "read_bytes", return_value=head + escape + b"-other rw"):
            check_purge_mounts(path)
        with patch.object(Path, "read_bytes", side_effect=PermissionError), self.assertRaises(Problem):
            check_purge_mounts(path)

    def test_interrupted_purge_can_only_finish_with_confirmation(self):
        env = self.initialized()
        key = env["id"]
        self.envs.archive(key)
        self.store.execute("UPDATE environments SET phase='purging' WHERE id=?", key)
        shutil.rmtree(self.store.paths.prefix(key))
        with self.assertRaises(Problem):
            self.envs.archive(key, restore=True)
        with self.assertRaises(Problem):
            self.envs.purge(key, "wrong")
        self.envs.purge(key, key)
        self.assertEqual([], self.envs.list(archived=True))

    def test_prefix_link_or_replacement_is_never_adopted(self):
        env = self.initialized()
        prefix = self.store.paths.prefix(env["id"])
        original = prefix.with_suffix(".orig")
        prefix.rename(original)
        prefix.symlink_to(self.home)
        with self.assertRaises(Problem):
            self.envs.archive(env["id"])
        prefix.unlink()
        prefix.mkdir(mode=0o700)
        with self.assertRaises(Problem):
            self.envs.prefix(env)
        self.assertTrue((original / "user.reg").is_file())

    def test_setup_names_only_prioritize_whole_product_matches(self):
        def app(filename, title):
            return Program(inspect_file(pe(self.folder / filename)), title, "id", "default")

        tool = app("Player.exe", "Video Studio Player")
        product = app("Studio.exe", "Video Studio")
        alternate = app("VideoStudio.exe", "Video Studio Beta")
        self.assertEqual([product], setup_matches("Video_Studio_21.2.2_Windows", [tool, product]))
        self.assertEqual([product, alternate], setup_matches("VideoStudio-Setup-x64", [tool, product, alternate]))
        self.assertFalse(setup_matches("Setup", [tool, product]))
        self.assertFalse(setup_matches("Video", [tool, product]))
        sequel = app("VideoStudio2.exe", "Video Studio 2")
        self.assertEqual([sequel], setup_matches("Video Studio 2 Setup", [product, sequel]))
        editor = app("Writer.exe", "文書エディタ")
        self.assertEqual([editor], setup_matches("文書エディタ セットアップ", [tool, editor]))

    def test_installer_candidates_ignore_archive_timestamps_and_do_not_auto_register(self):
        env = self.initialized()
        folder = self.store.paths.prefix(env["id"]) / "drive_c/Program Files/追加製品"
        folder.mkdir(parents=True)
        new = pe(folder / "アプリ.exe")
        os.utime(new, (1, 1))
        pe(folder / "Another Setup.exe")
        pe(folder / "unins000.exe")
        (folder / "link.exe").symlink_to(self.exe)
        pe(folder / "tool.dll")
        info = inspect_file(new)
        changed = new.stat().st_ctime
        self.assertEqual([info], self.apps.recent_programs(env, changed - 1))
        self.assertEqual([], self.apps.recent_programs(env, changed + 1))
        self.assertEqual([], self.apps.list())

    def test_newer_schema_refused(self):
        self.store.execute("PRAGMA user_version=2")
        with self.assertRaises(Problem):
            Store()
