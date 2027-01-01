"""Runtime names are unique and duplicate errors leave the catalog unchanged."""

import io
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from support import Case

from winharbor import cli


class RuntimeNames(Case):
    def test_duplicate_name_reports_name_and_preserves_registrations(self):
        def detect(runtime):
            return SimpleNamespace(loader=runtime["loader"], server=runtime["server"])

        def command(name, path):
            stdout, stderr = io.StringIO(), io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                result = cli.main(["--json", "runtime", "add", name, path])
            return result, stdout.getvalue(), stderr.getvalue()

        with patch("winharbor.cli.unprivileged"), patch("winharbor.environments.Wine.detect", side_effect=detect):
            self.assertEqual(0, command("Test {0}", "/first/wine")[0])
            before = self.store.query("SELECT * FROM runtimes ORDER BY rowid")
            for path in ("/first/wine", "/second/wine"):
                code, out, err = command("Test {0}", path)
                self.assertEqual(1, code)
                self.assertEqual("", out)
                self.assertIn("Test {0}", err)
                self.assertIn("別の名前", err)
                self.assertNotIn("UNIQUE", err)
                self.assertEqual(before, self.store.query("SELECT * FROM runtimes ORDER BY rowid"))
            self.assertEqual(0, command("Other", "/second/wine")[0])
            self.assertEqual(["system", "Test {0}", "Other"],
                             [row["name"] for row in self.store.query("SELECT name FROM runtimes ORDER BY rowid")])
