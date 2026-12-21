"""Official release selection, integrity checks and user-only installation."""

import hashlib
import json
import os
import platform
from unittest.mock import patch

from support import ARCHIVE, Case

from winharbor import ICON_NAME, VERSION, desktop, diagnostics, updates
from winharbor.common import Problem
from winharbor.locations import profile_path


def metadata(data):
    return {"tag_name": "v" + VERSION, "draft": False, "prerelease": False, "assets": [{
        "name": f"WinHarbor-{VERSION}-linux-{platform.machine()}", "id": 42, "size": len(data),
        "digest": "sha256:" + hashlib.sha256(data).hexdigest(), "state": "uploaded",
    }]}


class Updates(Case):
    def setUp(self):
        super().setUp()
        os.environ["PATH"] = "/usr/bin:/bin"

    def test_release_selection(self):
        data = metadata(b"example")
        self.assertIsNone(updates.select(data))
        with patch.object(updates, "VERSION", "2.9.6"):
            self.assertEqual(updates.select(data).asset_id, 42)
            for change in ({"tag_name": "v1/../../x"}, {"prerelease": True}, {"draft": True},
                           {"assets": []}, {"assets": data["assets"] * 2}):
                with self.subTest(change=change), self.assertRaises(Problem):
                    updates.select(dict(data, **change))
            for change in ({"size": 0}, {"size": updates.MAX_SIZE + 1}, {"digest": ""}, {"id": "../other"}):
                with self.subTest(change=change), self.assertRaises(Problem):
                    updates.select(dict(data, assets=[dict(data["assets"][0], **change)]))

    def test_changed_or_corrupt_download_never_installs(self):
        with patch.object(updates, "VERSION", "2.9.6"):
            release = updates.select(metadata(b"file"))
            with patch.object(updates, "latest", return_value=None), self.assertRaises(Problem):
                updates.apply(release, self.jobs)
            with (patch.object(updates, "latest", return_value=release),
                  patch.object(updates, "_github", return_value=b"evil"), self.assertRaises(Problem)):
                updates.apply(release, self.jobs)
            with patch.object(self.jobs, "list", return_value=[1]), self.assertRaises(Problem):
                updates.apply(release, self.jobs)
        self.assertFalse(desktop.destinations()["program"].exists())

    def test_install_verified_archive_and_icon(self):
        data = ARCHIVE.read_bytes()
        result = metadata(data)
        defaults = self.home / ".config/mimeapps.list"
        defaults.parent.mkdir(exist_ok=True)
        defaults.write_text("[Default Applications]\ntext/plain=keep.desktop\n")
        before = defaults.read_bytes()
        with (patch.object(updates, "VERSION", "2.9.6"),
              patch.object(updates, "_github", side_effect=[json.dumps(result).encode(), data])):
            updates.apply(updates.select(result), self.jobs)
        paths = desktop.destinations()
        self.assertEqual(paths["program"].read_bytes(), data)
        self.assertEqual(defaults.read_bytes(), before)
        self.assertIn(f"Icon={ICON_NAME}\n", paths["entry"].read_text())
        self.assertEqual(paths["launcher_icon"].stem, ICON_NAME)
        self.assertIn(b"#FFCC00", paths["launcher_icon"].read_bytes())

    def test_resolve_uses_only_latest_detection_and_regular_log(self):
        self.assertTrue(diagnostics.resolve_program("Blackmagic Design/DaVinci Resolve/Resolve.exe"))
        self.assertFalse(diagnostics.resolve_program("Other/Resolve.exe"))
        log = profile_path(self.folder) / "AppData/Roaming/Blackmagic Design/DaVinci Resolve/Support/logs/davinci_resolve.log"
        log.parent.mkdir(parents=True)
        failure = "Starting GPUDetect\nNo matched GPUs found.\nFailed to select a valid compute API."
        log.write_text(failure)
        self.assertTrue(diagnostics.resolve_gpu_failure(self.folder))
        log.write_text(failure + "\nStarting GPUDetect\nCUDA")
        self.assertFalse(diagnostics.resolve_gpu_failure(self.folder))
        log.unlink()
        external = self.home / "external"
        external.write_text(failure)
        log.symlink_to(external)
        self.assertFalse(diagnostics.resolve_gpu_failure(self.folder))
