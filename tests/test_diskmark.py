import os
import platform
import subprocess
import tempfile
import unittest
import zipfile
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from support import ARCHIVE, pe

from winharbor import diskmark
from winharbor.common import Problem, digest, inspect_file


class DirectIO(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.info = inspect_file(pe(self.root / "DiskMark64.exe"))
        self.env = {}

    def test_disabled_adapter_keeps_a_normal_wine_launch(self):
        with (patch.dict(os.environ, WINHARBOR_DISABLE_ADAPTERS="1"),
              patch.object(diskmark, "digest", side_effect=AssertionError)):
            self.assertFalse(diskmark.prepare(self.info, self.env, self.stack))
        self.assertEqual({}, self.env)

    def test_other_programs_are_not_hashed_or_modified(self):
        info = inspect_file(pe(self.root / "editor.exe"))
        with patch.object(diskmark, "digest", side_effect=AssertionError):
            diskmark.prepare(info, self.env, self.stack)
        self.assertEqual(self.env, {})

    def test_name_alone_is_not_authority(self):
        diskmark.prepare(self.info, self.env, self.stack)
        self.assertEqual(self.env, {})

    @unittest.skipUnless(platform.machine() == "x86_64", "x86-64 adapter")
    def test_backend_and_private_library_lifetime(self):
        backend = self.root / "CdmResource/DiskSpd/DiskSpd64.exe"
        backend.parent.mkdir(parents=True)
        pe(backend)
        with patch.object(diskmark, "DISKMARK", digest(self.info)):
            diskmark.prepare(self.info, self.env, self.stack)
            self.assertEqual(self.env, {})
            with (patch.object(diskmark, "DISKSPD", digest(inspect_file(backend))),
                  zipfile.ZipFile(ARCHIVE) as package, ExitStack() as launch,
                  patch.object(diskmark, "files", return_value=zipfile.Path(package, "winharbor/"))):
                diskmark.prepare(self.info, self.env, launch)
                library = Path(self.env["LD_PRELOAD"])
                self.assertEqual(library.parent.stat().st_mode & 0o777, 0o700)
                self.assertTrue(library.read_bytes().startswith(b"\x7fELF"))
                self.assertNotEqual(os.environ.get("LD_PRELOAD"), str(library))
            self.assertFalse(library.exists())

    def test_verified_backend_may_use_different_case_but_not_a_different_binary(self):
        backend = self.root / "cdmresource/DISKSPD/diskspd64.EXE"
        backend.parent.mkdir(parents=True)
        pe(backend)
        with patch.object(diskmark, "DISKSPD", digest(inspect_file(backend))):
            self.assertTrue(diskmark._backend_matches(self.root))
            backend.write_bytes(backend.read_bytes() + b"changed")
            self.assertFalse(diskmark._backend_matches(self.root))

    def test_noexec_temporary_directory_uses_a_private_cache_or_stops(self):
        cache = self.root / "cache"
        temp = SimpleNamespace(f_flag=os.ST_NOEXEC)
        executable = SimpleNamespace(f_flag=0)
        with (patch.dict(os.environ, XDG_CACHE_HOME=str(cache)),
              patch.object(os, "statvfs", side_effect=[temp, executable])):
            library = diskmark._library(self.stack)
            self.assertTrue(library.is_relative_to(cache))
            self.assertEqual(library.parent.stat().st_mode & 0o777, 0o700)
        for parent in (cache, self.root / "cache:two", self.root / "cache two", self.root / "$ORIGIN"):
            with (self.subTest(parent=parent), patch.dict(os.environ, XDG_CACHE_HOME=str(parent)),
                  patch.object(os, "statvfs", side_effect=[temp, temp if parent == cache else executable]),
                  self.assertRaisesRegex(Problem, "ライブラリ")):
                diskmark._library(self.stack)

    def test_close_code_is_not_a_measurement_result(self):
        for code in (2, 115):
            self.assertIn("閉じた", diskmark.measurement_note("", code, diskmark.DISKMARK))
            self.assertEqual("", diskmark.measurement_note("", code, "unrelated"))
        self.assertEqual("", diskmark.measurement_note("", 7, diskmark.DISKMARK))
        self.assertEqual("", diskmark.measurement_note("", 0, diskmark.DISKMARK))

    @unittest.skipUnless(platform.machine() == "x86_64", "x86-64 adapter")
    def test_packaged_adapter_distinguishes_eof_memory_and_unrelated_io(self):
        # This is a native Linux fixture, never a substitute for the Wine test.
        work = Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir=ARCHIVE.parent)))
        with zipfile.ZipFile(ARCHIVE) as package:
            library = diskmark._library(self.stack)
            library.write_bytes(package.read("winharbor/assets/diskmark.so"))
        probe = work / "DiskSpd64.exe"
        source = Path(__file__).parent / "fixtures/adapter.c"
        subprocess.run([os.environ.get("CC", "cc"), "-Wall", "-Wextra", "-Werror", source, "-o", probe],
                       check=True, timeout=30)
        other = work / "Other"
        other.hardlink_to(probe)

        def read(program, file, *, eof=False):
            file.parent.mkdir(exist_ok=True)
            file.write_bytes(b"a" + bytes(4094) + b"z")
            result = subprocess.run([program, file, "eof" if eof else "read"],
                                    env={"LD_PRELOAD": str(library)}, capture_output=True,
                                    text=True, check=True, timeout=10)
            return result.stdout.strip(), result.stderr

        name = Path("CrystalDiskMark1234abcd/CrystalDiskMark89ABCDEF.tmp")
        self.assertEqual(("ordinary", ""), read(other, work / name))
        self.assertEqual(("ordinary", ""), read(probe, work / "untouched.tmp"))
        flags, output = read(probe, work / name, eof=True)
        self.assertEqual("direct", flags)
        self.assertNotIn("DiskSpd: O_DIRECT", output)
        self.assertIn("測定値は使用しない", diskmark.measurement_note(output, 115, diskmark.DISKMARK))
        if " /dev/shm tmpfs " in Path("/proc/mounts").read_text():
            ram = Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir="/dev/shm")))
            _, output = read(probe, ram / name)
            self.assertNotIn("DiskSpd: O_DIRECT", output)
            self.assertIn("メモリー上", diskmark.measurement_note(output, 0, diskmark.DISKMARK))
