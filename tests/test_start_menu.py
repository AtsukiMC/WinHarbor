"""Local Start Menu discovery must never turn a .lnk into an executable command."""

import json
import os
import struct
import subprocess
from unittest.mock import patch

from support import ARCHIVE, Case, pe

from winharbor import start_menu
from winharbor.common import Problem
from winharbor.locations import profile_path


def shortcut(path, *, wide=False, args="", flags=0, encoding="ascii"):
    header = bytearray(76)
    header[:20] = bytes.fromhex("4c0000000114020000000000c000000000000046")
    struct.pack_into("<I", header, 20, 0xB7 | flags)
    volume = struct.pack("<4I", 17, 3, 1234, 16) + b"\0"
    head = 36 if wide else 28
    ansi = path.encode(encoding, "replace") + b"\0\0"
    local = head + len(volume)
    suffix = local + len(ansi) - 1
    extra = path.encode("utf-16-le") + bytes(4) if wide else b""
    size = suffix + 1 + len(extra)
    info = struct.pack("<7I", size, head, 1, head, local, 0, suffix)
    if wide:
        info += struct.pack("<II", suffix + 1, size - 2)
    data = bytearray(header + b"\x02\0\0\0" + info + volume + ansi + extra)
    for field in ("Caption", "C:\\", args + "\0"):
        data.extend(struct.pack("<H", len(field)) + field.encode("utf-16-le"))
    return bytes(data) + bytes(4)


class StartMenu(Case):
    def setUp(self):
        super().setUp()
        self.env = self.initialized()
        self.prefix = self.store.paths.prefix(self.env["id"])
        self.menu = self.prefix / "drive_c/ProgramData/Microsoft/Windows/Start Menu/Programs"
        self.menu.mkdir(parents=True)
        self.link = self.menu / "別の表示名.lnk"
        self.path = self.prefix / "drive_c/Program Files/Tools/Example.exe"
        self.path.parent.mkdir(parents=True)
        self.value = r"C:\Program Files\Tools\Example.exe"
        pe(self.path)
        self.link.write_bytes(shortcut(self.value))

    def test_win32_and_unicode_entries_deduplicate_and_do_not_auto_register(self):
        profile = profile_path(self.prefix)
        user = profile / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/日本語"
        user.mkdir(parents=True)
        (user / "複製.LNK").write_bytes(self.link.read_bytes())
        local = profile / "AppData/Local/日本語 100%/メモ & テスト.exe"
        local.parent.mkdir(parents=True)
        pe(local)
        name = "C:\\" + str(local.relative_to(self.prefix / "drive_c")).replace("/", "\\")
        (user / "日本語.lnk").write_bytes(shortcut(name, wide=True))
        initial = self.jobs.list()
        items = self.apps.discover(menu_only=True)
        self.assertEqual({str(self.path), str(local)}, {item["path"] for item in items})
        self.assertEqual({"Example", "メモ & テスト"}, {item["name"] for item in items})
        self.assertEqual(2, len(items))
        self.assertFalse(self.apps.list())
        self.assertEqual(initial, self.jobs.list())
        self.assertEqual(items, json.loads(subprocess.check_output(
            [ARCHIVE, "--json", "app", "discover", "--menu"], text=True, timeout=10)))

    def test_legacy_japanese_path_uses_windows_acp_and_invalidates_on_change(self):
        # 表 has a trailing 0x5c byte in CP932. It must not become a path separator.
        tool = self.path.with_name("表　計算.exe")
        pe(tool)
        self.link.write_bytes(shortcut(r"C:\Program Files\Tools\表　計算.exe", encoding="cp932"))
        registry = self.prefix / "system.reg"
        original = registry.read_bytes()
        self.assertIsNone(start_menu.target(self.prefix, self.link))
        section = rb"[System\\ControlSet001\\Control\\Nls\\Codepage] 123" + b"\n"
        registry.write_bytes(original + section + b'"ACP"="932"\n')
        self.assertEqual(tool, start_menu.target(self.prefix, self.link))
        registry.write_bytes(original + section + b'[Other]\n"ACP"="932"\n')
        self.assertIsNone(start_menu.target(self.prefix, self.link))
        registry.write_bytes(original + section + b'"ACP"="65001"\n')
        self.assertIsNone(start_menu.target(self.prefix, self.link))

    def test_stale_shortcuts_never_substitute_a_different_program(self):
        street = self.path.with_name("Straße.exe")
        pe(street)
        for path in (r"C:\Program Fileſ\Tools\Example.exe", r"C:\Program Files\Tools\STRASSE.exe"):
            with self.subTest(path=path):
                self.link.write_bytes(shortcut(path, wide=True))
                self.assertIsNone(start_menu.target(self.prefix, self.link))
                self.assertFalse(self.apps.discover(menu_only=True))
        self.assertEqual({str(self.path), str(street)}, {item["path"] for item in self.apps.discover()})
        self.link.write_bytes(shortcut(r"C:\program files\TOOLS\STRAßE.EXE", wide=True))
        self.assertEqual(street, start_menu.target(self.prefix, self.link))

    def test_conflicting_root_spelling_cannot_redirect_a_shortcut(self):
        alternate = self.prefix / "drive_c/PROGRAM FILES/Tools/Example.exe"
        alternate.parent.mkdir(parents=True)
        pe(alternate)
        for root in ("PROGRAM FILES", "program files"):
            with self.subTest(root=root):
                self.link.write_bytes(shortcut(self.value.replace("Program Files", root)))
                self.assertIsNone(start_menu.target(self.prefix, self.link))
        self.link.write_bytes(shortcut(self.value))
        self.assertEqual(self.path, start_menu.target(self.prefix, self.link))

    def test_local_path_only_no_commands_or_external_targets(self):
        for path in (r"Z:\tmp\x.exe", r"\\server\share\file.exe", r"C:\windows\system32\cmd.exe",
                     self.value.replace("Tools", r"..\Program Files\Tools"), r"C:\Program Files\Tools\..\Tools\Example.exe",
                     self.value + " --argument", self.value + ":stream.exe", self.value + "\0.exe"):
            with self.subTest(path=path):
                self.link.write_bytes(shortcut(path))
                self.assertIsNone(start_menu.target(self.prefix, self.link))
        for payload in [shortcut(self.value, args="--open"), shortcut(self.value, flags=0x2000),
                        shortcut(self.value, flags=0x200), b"\0" * 70000]:
            self.link.write_bytes(payload)
            self.assertIsNone(start_menu.target(self.prefix, self.link))
        self.assertEqual([], self.apps.discover(menu_only=True))

    def test_malformed_shortcuts_never_break_discovery(self):
        original = self.link.read_bytes()
        for index in (0, 1, 19, 75, 76, 84, 95, 102, 115, len(original) - 6):
            self.link.write_bytes(original[:index])
            self.assertIsNone(start_menu.target(self.prefix, self.link))
        for offset in (80, 84, 88, 96, 104):
            data = bytearray(original)
            struct.pack_into("<I", data, offset, 0xffffffff)
            self.link.write_bytes(data)
            self.assertIsNone(start_menu.target(self.prefix, self.link))
        self.link.unlink()
        os.mkfifo(self.link)
        self.assertFalse(self.apps.discover(menu_only=True))

    def test_reject_symlinks_even_inside_drive_and_disk_changes_after_search(self):
        item, = self.apps.scan(menu_only=True)[0]
        self.path.write_bytes(self.path.read_bytes() + b"edit")
        with self.assertRaisesRegex(Problem, "変更"):
            self.apps.register(item)
        self.assertFalse(self.apps.list())
        other = self.path.with_name("Other.exe")
        self.path.rename(other)
        self.path.symlink_to(other)
        self.assertFalse(self.apps.discover(menu_only=True))
        self.path.unlink()
        other.rename(self.path)
        self.path.parent.rename(self.path.parent.with_name("Copy"))
        self.path.parent.symlink_to(self.path.parent.with_name("Copy"), target_is_directory=True)
        self.assertFalse(self.apps.discover(menu_only=True))
        self.path.parent.unlink()
        self.path.parent.with_name("Copy").rename(self.path.parent)
        self.link.rename(self.folder / "link")
        self.link.symlink_to(self.folder / "link")
        self.assertFalse(self.apps.discover(menu_only=True))

    def test_invalid_devices_and_auxiliary_tasks_do_not_become_first_launch_actions(self):
        for name in ("LPT1.exe", "aux.EXE", "Update.exe", "CrashReporter.exe"):
            pe(self.path.with_name(name))
            self.link.write_bytes(shortcut(self.value.replace("Example.exe", name)))
            with self.subTest(name=name):
                self.assertIsNone(start_menu.target(self.prefix, self.link))
        self.assertIn("Update", {entry["name"] for entry in self.apps.discover()})
        self.assertEqual(["Example"], [info.title for info in self.apps.recent_programs(self.env, 0)])

    def test_unreadable_menu_preserves_manually_discovered_programs(self):
        with patch("winharbor.start_menu._MAX_ENTRIES", 0):
            items, warnings = self.apps.scan()
            self.assertEqual([str(self.path)], [item.path for item in items])
            self.assertEqual(1, len(warnings))
            self.assertIn("スタートメニュー", warnings[0])
            with self.assertRaises(Problem):
                self.apps.discover(menu_only=True, warn=self.fail)

    def test_hide_and_remove_keep_manual_recovery_and_files(self):
        item, = self.apps.scan(menu_only=True)[0]
        self.apps.hide(item)
        self.assertFalse(self.apps.discover(menu_only=True))
        again, = self.apps.scan()[0]
        app = self.apps.register(again)
        self.assertEqual(self.env["id"], app["environment"])
        self.assertFalse(self.apps.discover())
        self.apps.remove(app["id"])
        self.assertFalse(self.apps.discover(menu_only=True))
        self.assertTrue(self.path.exists() and self.link.exists())
        self.assertEqual(str(self.path), self.apps.discover()[0]["path"])
        self.envs.archive(self.env["id"])
        self.assertEqual([], self.apps.discover())
        self.envs.purge(self.env["id"], self.env["id"])
        self.assertFalse(self.store.query("SELECT key FROM preferences WHERE key GLOB 'hidden-program:*'"))

    def test_broken_drive_is_reported_without_losing_another_drives_results(self):
        env = self.envs.create("別の場所")
        self.wait(self.jobs.submit(env))
        self.store.paths.prefix(env["id"]).joinpath("system.reg").unlink()
        self.envs.create("準備前")
        items, warnings = self.apps.scan()
        self.assertEqual([str(self.path)], [item.path for item in items])
        self.assertEqual(1, len(warnings))
        self.assertIn("別の場所", warnings[0])
        self.assertNotIn("準備前", warnings[0])
        with self.assertRaises(Problem):
            self.apps.discover()
        result = subprocess.run([ARCHIVE, "--json", "app", "discover"], check=True,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual([str(self.path)], [entry["path"] for entry in json.loads(result.stdout)])
        self.assertIn("別の場所", result.stderr)

    def test_discovery_diagnostics_follow_language_in_json_and_text(self):
        env = self.envs.create("Broken")
        self.wait(self.jobs.submit(env))
        self.store.paths.prefix(env["id"]).rename(self.root / "missing-prefix")
        for language in ("en", "ja"):
            for target in ([], [env["id"]]):
                with self.subTest(language=language, target=target):
                    def discover(*flags, target=target, language=language):
                        return subprocess.run([ARCHIVE, *flags, "app", "discover", *target],
                                              env=dict(os.environ, WINHARBOR_LANG=language),
                                              capture_output=True, text=True, timeout=10, check=False)

                    plain = discover()
                    result = discover("--json")
                    self.assertEqual(plain.returncode, 1 if target else 0)
                    self.assertEqual(result.returncode, plain.returncode)
                    self.assertIn("Couldn’t search Broken" if language == "en" else "Broken を検索できませんでした", plain.stderr)
                    self.assertEqual(result.stderr, plain.stderr)
                    if not target:
                        self.assertEqual(json.loads(result.stdout), self.apps.discover(warn=lambda message: None))

    def test_same_titles_keep_their_drives_even_if_default_changes(self):
        second = self.envs.create("二つ目")
        self.wait(self.jobs.submit(second))
        other = self.store.paths.prefix(second["id"]) / self.path.relative_to(self.prefix)
        other.parent.mkdir(parents=True)
        pe(other)
        items, errors = self.apps.scan()
        self.assertFalse(errors)
        self.assertEqual(2, len(items))
        self.envs.set_default(self.env["id"])
        item, = [entry for entry in items if entry.environment == second["id"]]
        app = self.apps.register(item)
        self.assertEqual(second["id"], app["environment"])
        self.assertEqual(str(other), app["path"])
        self.assertEqual(0, self.wait(self.jobs.run(app))["code"])
        self.assertIn([str(other)], [event["args"] for event in self.trace(second)])

    def test_menu_write_failure_rolls_back_the_registration(self):
        item, = self.apps.scan(menu_only=True)[0]
        with patch("winharbor.apps.update_menu", side_effect=Problem("変更済み")), self.assertRaises(Problem):
            self.apps.register(item, menu=True)
        self.assertFalse(self.apps.list())
        self.assertTrue(self.path.exists())
