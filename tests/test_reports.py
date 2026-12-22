import tempfile
import unittest
import zipfile
from pathlib import Path

from winharbor import reports
from winharbor.common import Problem


class Reports(unittest.TestCase):
    def test_private_archive_has_only_reviewed_content(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "reports"
            report, body = reports.save(folder, "画面が開きません", "", [])
            self.assertEqual(0o600, report.stat().st_mode & 0o777)
            with zipfile.ZipFile(report) as data:
                self.assertEqual(["report.txt"], data.namelist())
                self.assertEqual(body, data.read("report.txt").decode())
            with self.assertRaises(Problem):
                reports.save(folder, "説明", "", [b"x"] * 6)
            self.assertEqual([report], list(folder.iterdir()))

    def test_preview_obscures_common_identifiers(self):
        log = f"{Path.home()}/file\nC:\\Users\\Alice\\file\nhttps://example.org/abc\n"
        clean = reports.redact(log + "Cookie: sid=123\nmail@example.net\nTOKEN=456")
        self.assertIn("~/file", clean)
        for secret in ("123", "456", "example", "Alice", "abc"):
            self.assertNotIn(secret, clean)

    def test_never_follow_links(self):
        with tempfile.TemporaryDirectory() as root:
            link = Path(root) / "screen.png"
            link.symlink_to(Path("docs/images/welcome.png").resolve())
            with self.assertRaises(OSError):
                reports.photo(link)
