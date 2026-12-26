import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from winharbor import media
from winharbor.wine import WineSession


class MediaSetup(unittest.TestCase):
    def setUp(self):
        self.prefix = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.drive = self.prefix / "drive_c"
        self.builtin = self.drive / "windows/system32/mfh264enc.dll"
        self.builtin.parent.mkdir(parents=True)
        self.builtin.write_bytes(b"a" * 611239)
        self.enterContext(patch.object(media, "_BUILTIN", hashlib.sha256(self.builtin.read_bytes()).hexdigest()))
        self.enterContext(patch.dict(os.environ, WINHARBOR_DISABLE_ADAPTERS="0"))
        self.session = WineSession(SimpleNamespace(version="11.0", loader="/bin/wine"), self.prefix,
                                   {"WINEARCH": "win64"})
        self.payload = {name: name.encode() for name in media._CLASSES}
        self.enterContext(patch.object(media, "_payload", return_value=self.payload))
        self.available = self.enterContext(patch.object(media, "_available", return_value=True))
        self.folder = self.drive / "WinHarbor Media"
        self.registry = self.prefix / "system.reg"
        self.registry.write_bytes(b"")
        self.session.wait_server = Mock()
        self.session._setup = Mock(side_effect=self.register)

    def register(self, args, output):
        self.assertEqual(args[:3], ["/bin/wine", r"C:\windows\system32\regsvr32.exe", "/s"])
        name = args[-1].split("\\")[-1]
        guid = media._CLASSES[name]
        key = rf"[Software\\Classes\\CLSID\\{{{guid.upper()}}}\\InprocServer32]"
        with self.registry.open("a") as file:
            print(key, file=file)
            print('@="' + args[-1].replace("\\", "\\\\") + '"', file=file)
            print(rf"[Software\\Classes\\MediaFoundation\\Transforms\\{guid}]", file=file)

    def test_only_install_missing_encoders_and_reuse_verified_files(self):
        self.assertTrue(media.configure(self.session, 1))
        self.assertIn("nvcudah264enc", self.session.env["GST_PLUGIN_FEATURE_RANK"])
        self.assertEqual(self.session._setup.call_count, 2)
        self.assertTrue(media.configure(self.session, 1))
        self.assertEqual(self.session._setup.call_count, 2)
        data = self.registry.read_text()
        self.registry.write_text(data[:data.index("wh-h264.dll")])
        self.assertTrue(media.configure(self.session, 1))
        self.assertEqual(self.session._setup.call_count, 3)
        self.assertEqual(self.builtin.read_bytes(), b"a" * 611239)

    def test_other_wine_versions_architectures_and_custom_builtins(self):
        self.session.env["WINEARCH"] = "win32"
        self.assertFalse(media.configure(self.session, 1))
        self.session.env["WINEARCH"] = "win64"
        self.session.wine.version = "11.1"
        self.assertFalse(media.configure(self.session, 1))
        self.session.wine.version = "11.0"
        self.builtin.write_bytes(b"b" * 611239)
        self.assertFalse(media.configure(self.session, 1))
        self.available.assert_not_called()
        self.assertFalse(self.folder.exists())

    def test_no_encoder_disabled_and_busy_prefix(self):
        self.available.return_value = False
        self.assertFalse(media.configure(self.session, 1))
        self.available.return_value = True
        self.assertFalse(media.configure(self.session, 1, lease=Mock(side_effect=BlockingIOError)))
        os.environ["WINHARBOR_DISABLE_ADAPTERS"] = "1"
        self.assertFalse(media.configure(self.session, 1))
        self.assertFalse(self.folder.exists())
        self.session._setup.assert_not_called()

    def test_never_overwrite_changed_or_redirected_files(self):
        self.folder.symlink_to(self.prefix)
        self.assertFalse(media.configure(self.session, 1))
        self.session._setup.assert_not_called()
        self.folder.unlink()
        self.assertTrue(media.configure(self.session, 1))
        dll = next(self.folder.glob("*/wh-aac.dll"))
        dll.write_bytes(b"changed")
        self.assertFalse(media.configure(self.session, 1))
        self.assertNotIn("GST_PLUGIN_FEATURE_RANK", self.session.env)
        self.assertIn("wh-aac,wh-h264=", self.session.env["WINEDLLOVERRIDES"])
        self.assertEqual(dll.read_bytes(), b"changed")
        self.assertEqual(self.session._setup.call_count, 2)
        dll.write_bytes(self.payload[dll.name])
        self.assertTrue(media.configure(self.session, 1))
        self.assertNotIn("wh-aac", self.session.env["WINEDLLOVERRIDES"])
