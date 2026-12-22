import os
import stat
import struct
import subprocess
import zipfile
from pathlib import Path
from unittest.mock import patch

from support import ARCHIVE, Case, pe

from winharbor import archives, portable
from winharbor.common import Problem


class Portable(Case):
    def setUp(self):
        super().setUp()
        self.zip = self.folder / "日本語 & $ 100% アプリ.ZIP"
        self.binary = self.exe.read_bytes()
        self.tool = "アプリ 本体/テスト.exe"

    def write(self, *entries, compression=zipfile.ZIP_DEFLATED):
        with zipfile.ZipFile(self.zip, "w", compression=compression) as source:
            for name, data in entries:
                source.writestr(name, data)

    def preview(self):
        return archives.preview(self.zip)

    def test_zip_names_follow_windows_file_lookup(self):
        names = {"Straße/Tool.exe", "STRASSE/Tool.exe", "ﬃ.exe", "ffi.exe"}
        self.write(*[(name, self.binary) for name in sorted(names)])
        self.assertEqual({item.path for item in self.preview().executables}, names)
        self.write(("Ä.exe", self.binary), ("ä.EXE", self.binary))
        with self.assertRaises(Problem):
            self.preview()

    def test_preview_checks_executable_headers_and_writes_nothing(self):
        self.write(("更新/update.exe", pe(self.folder / "32.exe", x64=False).read_bytes()),
                   ("data.EXE", b"blob"), ("icon.exe", pe(self.folder / "dll.exe", dll=True).read_bytes()),
                   (self.tool, self.binary))
        before = set(self.folder.iterdir())
        preview = self.preview()
        self.assertEqual([(self.tool, "x64"), ("更新/update.exe", "x86")],
                         [(item.path, item.arch) for item in preview.executables])
        self.assertEqual(self.zip.name, preview.details()["name"])
        self.assertEqual(3076, preview.expanded)
        for choice in (None, "../update.exe", "icon.exe", "data.EXE", ""):
            with self.subTest(choice=choice), self.assertRaises(Problem):
                portable.add(self.store, preview, member=choice)
        self.assertEqual(before, set(self.folder.iterdir()))
        self.assertFalse(self.apps.list() or self.envs.list() or self.jobs.list())
        self.write(("notes.txt", b"hello"), ("test.msi", self.binary))
        self.assertEqual((), self.preview().executables)
        with self.assertRaises(Problem):
            portable.add(self.store, self.preview())

    def test_add_preserves_folders_settings_and_never_runs_the_program(self):
        self.write(("アプリ 本体/", b""), (self.tool, self.binary),
                   (r"アプリ 本体\言語\ja.ini", b"main"), ("空/", b""))
        before = self.zip.read_bytes()
        status = []
        app = portable.add(self.store, self.preview(), progress=status.append)
        self.assertTrue(any("100%" in line for line in status))
        self.assertEqual(self.envs.standard()["id"], app["environment"])
        self.assertEqual("", app["trusted"])
        destination = Path(app["path"])
        self.assertTrue(destination.is_relative_to(
            self.store.paths.prefix(app["environment"]) / "drive_c/WinHarbor Apps"))
        self.assertEqual(self.binary, destination.read_bytes())
        self.assertTrue((destination.parent.parent / "空").is_dir())
        data = destination.parent / "言語/ja.ini"
        self.assertEqual(b"main", data.read_bytes())
        self.assertEqual(["init"], [job["kind"] for job in self.jobs.list()])
        renamed = self.apps.edit(app["id"], name="メモ", args=["--portable"])
        self.assertEqual(renamed, portable.add(self.store, self.preview()))
        self.assertEqual(1, len(self.apps.list()))
        data.write_text("custom")
        with self.assertRaisesRegex(Problem, "上書き"):
            portable.add(self.store, self.preview())
        self.assertEqual("custom", data.read_text())
        self.assertEqual(before, self.zip.read_bytes())
        self.assertFalse(list(self.store.paths.data.glob("portable-*")))
        self.zip.unlink()
        self.assertEqual("done", self.wait(self.jobs.run(renamed))["phase"])

    def test_readding_as_game_keeps_settings_and_honors_an_explicit_request(self):
        self.write((self.tool, self.binary))
        plain = portable.add(self.store, self.preview())
        saved = self.apps.edit(plain["id"], name="ゲーム", args=["--windowed"], trust=True)
        as_game = portable.add(self.store, self.preview(), game=True)
        self.assertTrue(as_game["game"])
        self.assertEqual("", as_game["trusted"])
        for field in ("id", "path", "name", "args", "environment"):
            self.assertEqual(saved[field], as_game[field])
        self.assertEqual(as_game, portable.add(self.store, self.preview()))
        self.assertEqual(1, len(self.apps.list()))
        self.assertEqual(["init"], [job["kind"] for job in self.jobs.list()])

    def test_replaced_payload_and_unexpected_siblings_are_not_adopted(self):
        self.write((self.tool, self.binary))
        path = Path(portable.add(self.store, self.preview())["path"])
        other = path.with_name("extra.dll")
        other.write_bytes(b"user file")
        with self.assertRaisesRegex(Problem, "上書き"):
            portable.add(self.store, self.preview())
        self.assertEqual(b"user file", other.read_bytes())
        other.unlink()
        path.unlink()
        path.symlink_to(self.exe)
        with self.assertRaisesRegex(Problem, "上書き"):
            portable.add(self.store, self.preview())
        self.assertTrue(path.is_symlink())
        self.assertEqual(self.binary, self.exe.read_bytes())

    def test_legacy_japanese_archive(self):
        self.write(("abcd.exe", self.binary))
        raw = self.zip.read_bytes().replace(b"abcd.exe", "文字.exe".encode("cp932"))
        self.zip.write_bytes(raw)
        self.assertEqual("文字.exe", self.preview().select().path)

    def test_unflagged_zip_names_are_consistent_from_discovery_to_reuse(self):
        for encoding, folder in (("utf-8", "日本語アプリ"), ("utf-8", "Café"), ("cp437", "Café"),
                                 ("cp932", "表計算")):
            with self.subTest(encoding=encoding, folder=folder):
                raw_name = folder.encode(encoding)
                placeholder = "x" * len(raw_name)
                self.write((placeholder + "/tool.exe", self.binary), (placeholder + "/data.ini", b"settings"),
                           ("説明書.txt", b"readme"))
                self.zip.write_bytes(self.zip.read_bytes().replace(placeholder.encode(), raw_name))
                archive = self.preview()
                expected = folder + "/tool.exe"
                self.assertEqual((expected,), archives.program_names(self.zip, archive.identity))
                self.assertEqual(expected, archive.select().path)
                app = portable.add(self.store, archive)
                path = Path(app["path"])
                self.assertEqual(folder, path.parent.name)
                self.assertEqual(b"settings", path.with_name("data.ini").read_bytes())
                self.assertEqual(b"readme", (path.parent.parent / "説明書.txt").read_bytes())
                self.assertEqual(app, portable.add(self.store, self.preview()))

    def test_invalid_utf8_flag_and_decoded_collisions_are_rejected(self):
        self.write(("日本.exe", self.binary))
        self.zip.write_bytes(self.zip.read_bytes().replace("日本".encode(), b"\xff" * 6))
        with self.assertRaises(Problem):
            self.preview()
        self.write(("Cafxx.exe", self.binary), ("café.EXE", self.binary))
        self.zip.write_bytes(self.zip.read_bytes().replace(b"Cafxx", "Café".encode()))
        with self.assertRaises(Problem):
            self.preview()

    def test_path_escape_and_ambiguous_names(self):
        for name in ("../a", "/absolute", "a//a", ".\\file", "a/../../x", r"D:\a", r"\\host\file",
                     "saved.exe:ads", "NUL.txt", "CONIN$", "ConOut$.log", "Lpt¹", "NUL .txt", "COM².ini",
                     "folder /a", "a.", "dir/\n", "a" * 256, "x/" * 33 + "x",
                     "AppxManifest.xml", "appxmetadata/AppxBundleManifest.xml"):
            self.write((self.tool, self.binary), (name, b"content"))
            with self.subTest(name=name), self.assertRaises(Problem):
                self.preview()
        for a, b in (("a", "a/"), ("a", "a/b"), ("a/b", "A"), ("a/b", "A/d"), ("a", "A"),
                     ("a/b", "a\\b"), ("a/", "A/")):
            self.write((a, b""), (b, b""))
            with self.subTest(a=a, b=b), self.assertRaises(Problem):
                self.preview()
        self.assertFalse(self.envs.list())

    def test_links_special_files_and_invalid_zip(self):
        for kind in (stat.S_IFIFO, stat.S_IFLNK, stat.S_IFSOCK, stat.S_IFBLK, stat.S_IFCHR, stat.S_IFDIR):
            item = zipfile.ZipInfo("special")
            item.external_attr = (kind | 0o644) << 16
            self.write((item, b"../../external"))
            with self.subTest(kind=kind), self.assertRaises(Problem):
                self.preview()
        self.write((self.tool, self.binary), compression=zipfile.ZIP_BZIP2)
        with self.assertRaises(Problem):
            self.preview()
        self.write(("safe.exe", self.binary))
        raw = bytearray(self.zip.read_bytes())
        index = raw.index(b"PK\x01\x02")
        for damaged in (raw[:-4], raw.replace(b"safe.exe", b"s\0fe.exe"), b"text",
                        raw[:index + 8] + b"\x01" + raw[index + 9:]):
            self.zip.write_bytes(damaged)
            with self.assertRaises(Problem):
                self.preview()
        self.zip.unlink()
        os.mkfifo(self.zip)
        with self.assertRaises(Problem):
            self.preview()

    def test_metadata_file_and_expansion_limits_before_writes(self):
        self.write(("app.exe", self.binary), ("tool.exe", self.binary))
        for key in ("MAX_COMPRESSED", "MAX_DIRECTORY", "MAX_ENTRIES", "MAX_EXPANDED", "MAX_PROGRAMS"):
            with self.subTest(key=key), patch.object(archives, key, 1), self.assertRaises(Problem):
                self.preview()
        archive = self.preview()
        with patch("winharbor.portable.shutil.disk_usage") as usage:
            usage.return_value.free = 0
            with self.assertRaisesRegex(Problem, "空き容量"):
                portable.add(self.store, archive, member="app.exe")
        data = bytearray(self.zip.read_bytes())
        struct.pack_into("<HH", data, len(data) - 14, 1, 1)
        self.zip.write_bytes(data)
        with self.assertRaises(Problem):
            self.preview()
        self.assertFalse(self.envs.list())

    def test_limits_cover_implicit_folders_and_zip64_with_long_comment(self):
        self.write(("a/b/c/tool.exe", self.binary))
        with patch.object(archives, "MAX_ENTRIES", 3), self.assertRaises(Problem):
            self.preview()
        content = self.zip.read_bytes()
        end = bytearray(content[-22:])
        end[-2:] = b"\xff\xff"
        # The locator is inside the central directory comment, just before EOCD.
        directory = bytearray(content[:-22])
        header = directory.index(b"PK\x01\x02")
        struct.pack_into("<H", directory, header + 32, 20)
        length, = struct.unpack_from("<I", end, 12)
        struct.pack_into("<I", end, 12, length + 20)
        self.zip.write_bytes(directory + b"PK\x06\x07" + bytes(16) + end + bytes(65535))
        with self.assertRaisesRegex(Problem, "ZIP64"):
            self.preview()
        self.assertFalse(self.envs.list())

    def test_source_replacement_and_bad_crc_leave_no_registration(self):
        self.write((self.tool, self.binary))
        previous = self.preview()
        self.zip.rename(self.folder / "old.zip")
        self.write((self.tool, self.binary), ("helper.dll", b"good"), compression=zipfile.ZIP_STORED)
        with self.assertRaisesRegex(Problem, "変更"):
            portable.add(self.store, previous)
        self.zip.write_bytes(self.zip.read_bytes().replace(b"good", b"fail"))
        with self.assertRaises(Problem):
            portable.add(self.store, self.preview())
        self.assertFalse(self.envs.list() or self.apps.list() or self.jobs.list())
        self.assertFalse(list(self.store.paths.data.glob("portable-*")))

    def test_target_is_pinned_and_a_failed_registration_rolls_back(self):
        self.write((self.tool, self.binary))
        win32 = self.envs.create("32bit", arch="win32")
        with self.assertRaisesRegex(Problem, "64 bit"):
            portable.add(self.store, self.preview(), environment=win32["id"])
        self.assertFalse(self.jobs.list())
        env = self.initialized()
        base = self.store.paths.prefix(env["id"]) / "drive_c/WinHarbor Apps"
        with self.envs.gate(env["id"]), self.assertRaises(Problem):
            portable.add(self.store, self.preview(), environment=env["id"])
        self.assertFalse(base.exists())
        base.symlink_to(self.folder)
        with self.assertRaises(Problem):
            portable.add(self.store, self.preview(), environment=env["id"])
        base.unlink()
        with patch("winharbor.apps.Applications.add", side_effect=Problem("failed")), self.assertRaises(Problem):
            portable.add(self.store, self.preview(), environment=env["id"])
        self.assertEqual([], list(base.iterdir()))
        self.assertFalse(self.apps.list())

    def test_cli_default_separate_and_multiple_programs(self):
        self.write(("a.exe", self.binary), ("b.exe", self.binary))
        self.envs.set_default(separate=True)
        app = portable.add(self.store, self.preview(), member="a.exe", name="ひとつ目")
        self.assertIsNone(self.envs.standard())
        second = portable.add(self.store, self.preview(), environment=app["environment"], member="b.exe")
        self.assertEqual(Path(app["path"]).parent, Path(second["path"]).parent)
        self.assertNotEqual(app["id"], second["id"])
        result = subprocess.run([ARCHIVE, "--json", "open", self.zip, "--exe", "a.exe",
                                 "-e", app["environment"], "--wait-env", "--", "$x & ;"],
                                check=False, text=True, capture_output=True, timeout=15)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn([app["path"], "$x & ;"], [entry["args"] for entry in self.trace(
            self.store.get("environments", app["environment"]))])
