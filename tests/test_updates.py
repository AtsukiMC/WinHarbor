"""Official release selection, integrity checks and user-only installation."""

import hashlib
import json
import os
import platform
from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request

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

    def test_public_release_updates_without_gh_or_credentials(self):
        data = ARCHIVE.read_bytes()
        result = metadata(data)
        with (patch.object(updates, "VERSION", "2.9.6"),
              patch.object(updates, "GH", "/missing/gh"),
              patch.object(updates, "_authenticated", side_effect=AssertionError("used credentials")),
              patch.object(updates, "build_opener") as opener):
            opener.return_value.open.side_effect = [BytesIO(json.dumps(result).encode()), BytesIO(data)]
            updates.apply(updates.select(result), self.jobs)
            for call, endpoint in zip(opener.return_value.open.call_args_list, ("latest", "assets/42"), strict=True):
                request, = call.args
                self.assertEqual(request.full_url, f"https://api.github.com/repos/AtsukiMC/WinHarbor/releases/{endpoint}")
                self.assertFalse(request.has_header("Authorization"))
        self.assertEqual(desktop.destinations()["program"].read_bytes(), data)

    def test_only_access_errors_allow_authenticated_retry(self):
        with (patch.object(updates, "GH", "/usr/bin/python3"),
              patch.object(updates, "build_opener") as opener,
              patch.object(updates, "_authenticated", return_value=b"private") as authenticated):
            op = opener.return_value.open
            op.side_effect = HTTPError("https://api.github.com", 404, "not found", {}, None)
            self.assertEqual(updates._github("latest", limit=7), b"private")
            authenticated.assert_called_once_with("repos/AtsukiMC/WinHarbor/releases/latest",
                                                  "application/vnd.github+json", 20, 7)
            authenticated.reset_mock()
            op.side_effect = [TimeoutError(), HTTPError("https://api.github.com", 500, "error", {}, None),
                              BytesIO(b"oversize")]
            for _ in range(3):
                with self.assertRaises(Problem):
                    updates._github("latest", limit=7)
            authenticated.assert_not_called()

    def test_asset_redirects_are_limited_to_github_storage(self):
        redirect = updates._AssetRedirect()
        req = Request("https://api.github.com/", headers={"Accept": "application/octet-stream"})
        url = "https://release-assets.githubusercontent.com/asset"
        self.assertEqual(redirect.redirect_request(req, None, 302, "", {}, url).full_url, url)
        for target in ("http://release-assets.githubusercontent.com/asset", url.replace(".com", ".com.invalid"),
                       "https://other.example/asset", "https://user@objects.githubusercontent.com/asset"):
            with self.assertRaises(Problem):
                redirect.redirect_request(req, None, 302, "", {}, target)
        with self.assertRaises(Problem):
            redirect.redirect_request(Request("https://api.github.com/"), None, 302, "", {}, url)

    def test_release_selection(self):
        data = metadata(b"example")
        self.assertIsNone(updates.select(data))
        with patch.object(updates, "VERSION", "2.9.6"):
            self.assertEqual(updates.select(data).asset_id, 42)
            for change in ({"tag_name": "v1/../../x"}, {"tag_name": "v３.０.１"},
                           {"prerelease": True}, {"draft": True},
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

    def test_update_rejects_links_pipes_and_oversize_files_before_contacting_github(self):
        program = desktop.destinations()["program"]
        program.parent.mkdir(parents=True, exist_ok=True)
        untouched = self.home / "document"
        untouched.write_text("saved")
        with patch.object(updates, "latest") as query:
            for kind in ("link", "pipe", "oversize"):
                if kind == "link":
                    program.symlink_to(untouched)
                elif kind == "pipe":
                    os.mkfifo(program)
                else:
                    with program.open("wb") as stream:
                        stream.truncate(updates.MAX_SIZE + 1)
                with self.subTest(kind=kind), self.assertRaises(Problem):
                    updates.apply(None, self.jobs)
                program.unlink()
            query.assert_not_called()
        self.assertEqual(untouched.read_text(), "saved")

    def test_changed_update_destination_is_never_followed(self):
        data = ARCHIVE.read_bytes()
        program = desktop.destinations()["program"]
        program.parent.mkdir(parents=True, exist_ok=True)
        original = self.home / "unchanged"
        original.write_bytes(b"identical bytes")
        program.write_bytes(original.read_bytes())

        def replace(*args, **kwargs):
            program.unlink()
            program.symlink_to(original)
            return data

        with patch.object(updates, "VERSION", "2.9.6"):
            release = updates.select(metadata(data))
            with (patch.object(updates, "latest", return_value=release),
                  patch.object(updates, "_github", side_effect=replace),
                  patch.object(updates.subprocess, "run") as install,
                  patch.object(updates.subprocess, "check_output", return_value=f"WinHarbor {VERSION}".encode()),
                  self.assertRaises(Problem)):
                updates.apply(release, self.jobs)
            install.assert_not_called()
        self.assertEqual(original.read_bytes(), b"identical bytes")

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
