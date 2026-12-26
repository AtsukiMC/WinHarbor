"""Check the codec source cache and the DLLs in the packaged application."""

import hashlib
import io
import os
import platform
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from support import ARCHIVE, PROJECT

from tools import build_media, native


class MediaSourceTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.archive = Path(work.name) / "winharbor-build" / build_media.ARCHIVE
        self.enterContext(patch.dict(os.environ, XDG_CACHE_HOME=work.name))
        self.enterContext(patch.object(build_media, "SIZE", 3))
        self.enterContext(patch.object(build_media, "SHA256", hashlib.sha256(b"abc").hexdigest()))
        self.download = self.enterContext(patch.object(build_media, "urlopen"))

    def test_only_verified_bytes_are_cached_and_reused(self):
        self.download.return_value = io.BytesIO(b"abc")
        self.assertEqual(build_media._source(), b"abc")
        self.assertEqual(self.archive.read_bytes(), b"abc")
        self.assertEqual(build_media._source(), b"abc")
        self.archive.write_bytes(b"bad")
        with self.assertRaisesRegex(RuntimeError, "SHA-256"):
            build_media._source()
        self.download.assert_called_once()

    def test_rejects_wrong_size_or_hash_before_extracting_or_compiling(self):
        for data in (b"ab", b"abcd", b"bad"):
            with self.subTest(data=data):
                self.download.return_value = io.BytesIO(data)
                with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                    build_media.build(self.archive.parent.parent)
                self.assertFalse(self.archive.exists())

    def test_does_not_follow_or_replace_cache_links(self):
        self.archive.parent.mkdir()
        target = self.archive.with_name("other")
        target.write_bytes(b"abc")
        self.archive.symlink_to(target)
        with self.assertRaisesRegex(RuntimeError, "regular file"):
            build_media._source()
        self.assertTrue(self.archive.is_symlink())
        self.assertEqual(target.read_bytes(), b"abc")
        self.download.assert_not_called()


class MediaPackageTests(unittest.TestCase):
    def test_native_packages_include_both_licenses(self):
        license_text = (PROJECT / "LICENSE").read_bytes()
        with zipfile.ZipFile(ARCHIVE) as package:
            notice = package.read("winharbor/assets/vo-aacenc-NOTICE.txt")
        for kind in ("deb", "rpm", "arch"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as work:
                native.payload(Path(work), kind)
                share = Path(work) / "usr/share"
                if kind == "deb":
                    copyright_file = (share / "doc/winharbor/copyright").read_bytes()
                    self.assertTrue(copyright_file.startswith(license_text))
                    self.assertTrue(copyright_file.endswith(notice))
                else:
                    folder = share / "licenses/winharbor"
                    self.assertEqual((folder / "LICENSE").read_bytes(), license_text)
                    self.assertEqual((folder / "vo-aacenc-NOTICE.txt").read_bytes(), notice)

    def test_packaged_transforms_and_license(self):
        with zipfile.ZipFile(ARCHIVE) as package:
            dlls = {name for name in package.namelist() if name.endswith(".dll")}
            if platform.machine() != "x86_64":
                self.assertFalse(dlls)
                return
            self.assertEqual(dlls, {"winharbor/assets/wh-aac.dll", "winharbor/assets/wh-h264.dll"})
            for name in dlls:
                with self.subTest(name=name):
                    data = package.read(name)
                    self.assertEqual(data[:2], b"MZ")
                    offset, = struct.unpack_from("<I", data, 60)
                    signature, machine, timestamp, flags = struct.unpack_from("<4sH2xI10xH", data, offset)
                    self.assertEqual((signature, machine, timestamp), (b"PE\0\0", 0x8664, 0))
                    self.assertTrue(flags & 0x2000)  # IMAGE_FILE_DLL
                    for entry in (b"DllGetClassObject", b"DllRegisterServer", b"DllUnregisterServer"):
                        self.assertTrue(entry in data, f"Missing {entry!r} in {name}")
            notice = package.read("winharbor/assets/vo-aacenc-NOTICE.txt").decode()
            self.assertIn("Copyright 2003-2010 VisualOn", notice)
            self.assertIn("Copyright (c) 2005-2008, The Android Open Source Project", notice)
            self.assertIn("Apache License\nVersion 2.0, January 2004", notice)
