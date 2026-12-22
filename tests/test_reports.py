import tempfile
import unittest
import zipfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from winharbor import reports
from winharbor.common import Problem


class Reports(unittest.TestCase):
    def test_reporting_links_match_the_github_template_and_guides(self):
        root = Path(__file__).resolve().parents[1]
        template = root / ".github/ISSUE_TEMPLATE/bug.yml"
        self.assertIn("template=" + template.name, reports.ISSUES)
        self.assertIn('labels: ["bug"]', template.read_text())
        self.assertIn(reports.SECURITY, template.read_text())
        for doc in ("README.md", "docs/GUIDE.md", "docs/QUICKSTART.en.md", "SECURITY.md"):
            with self.subTest(doc=doc):
                text = (root / doc).read_text()
                self.assertIn(reports.ISSUES, text)
                self.assertIn(reports.SECURITY, text)
        self.assertIn(reports.INBOX, (root / "CONTRIBUTING.md").read_text())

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

    def test_truncation_drops_the_rest_of_a_credential_line(self):
        log = "Authorization: " + "x" * reports.MAX_LOG_CHARS + "private\n起動中"
        clean = reports.redact(log)
        self.assertNotIn("private", clean)
        self.assertTrue(clean.endswith("起動中"))
        self.assertNotIn("private", reports.redact(log.splitlines()[0]))

    def test_user_names_with_spaces_and_authentication_details_are_not_shared(self):
        log = ("C:\\Users\\Alice Smith\\file.txt\n/home/山田 太郎/file.txt\n"
               "login_code=318729\ncallback?code=private\nsession-id: abc123\n"
               "ghp_sample\nhttps://example.net/link\nexit code=255")
        clean = reports.redact(log)
        for secret in ("Smith", "太郎", "318729", "private", "abc123", "sample", "example"):
            self.assertNotIn(secret, clean)
        self.assertIn("file.txt", clean)
        self.assertIn("exit code=255", clean)

    def test_long_line_and_repeated_replacements_fit_in_the_preview(self):
        line = "a" * reports.MAX_LOG_CHARS
        self.assertEqual(reports.redact(line), line)
        clean = reports.redact("token\n" * 10000 + "起動中")
        self.assertLessEqual(len(clean), reports.MAX_LOG_CHARS)
        self.assertTrue(clean.endswith("起動中"))

    def test_close_failure_removes_only_the_incomplete_archive(self):
        create = tempfile.NamedTemporaryFile

        @contextmanager
        def failing_close(**kwargs):
            with create(**kwargs) as output:
                yield output
            raise OSError("disk full")

        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "reports"
            previous, _ = reports.save(folder, "前回", "", [])
            with patch.object(tempfile, "NamedTemporaryFile", failing_close), self.assertRaises(OSError):
                reports.save(folder, "今回", "ログ", [])
            self.assertEqual([previous], list(folder.iterdir()))

    def test_redact_coloured_secrets_url_fragments_and_session_details(self):
        log = ("pass\x1b[31mword=hidden\x1b[0m\n#code=private\notp: 123456\n"
               "session=secretvalue\neyJdemo.payload.signature\n/home/other user/document.txt\n"
               "sk-sampleforlocaltests\n終了値 0")
        preview = reports.redact(log)
        for private in ("hidden", "private", "123456", "secretvalue", "payload", "other user", "sampleforlocal"):
            self.assertNotIn(private, preview)
        self.assertIn("document.txt", preview)
        self.assertIn("終了値 0", preview)

    def test_per_image_limit_also_applies_when_saving(self):
        with tempfile.TemporaryDirectory() as root, patch.object(reports, "MAX_BYTES", 2):
            folder = Path(root) / "reports"
            with self.assertRaises(Problem):
                reports.save(folder, "説明", "", [b"abc"])
            self.assertFalse(folder.exists())

    def test_never_follow_links(self):
        with tempfile.TemporaryDirectory() as root:
            link = Path(root) / "screen.png"
            link.symlink_to(Path("docs/images/welcome.png").resolve())
            with self.assertRaises(OSError):
                reports.photo(link)

    def test_attachment_size_limit_accounts_for_previous_photos(self):
        with patch.object(reports, "MAX_TOTAL_BYTES", 5):
            reports.check_images([b"abc", b"de"])
            with self.assertRaises(Problem):
                reports.check_images([b"abc", b"de", b"f"])
