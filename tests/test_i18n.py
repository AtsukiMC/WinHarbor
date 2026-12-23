"""Exercise the translation catalog in the same archive shipped to users."""

import ast
import gettext
import io
import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from winharbor import i18n
from winharbor.common import Problem

PROGRAM = Path(__file__).resolve().parents[1] / "dist/winharbor"


class LocalizationTests(unittest.TestCase):
    def test_language_negotiation(self):
        self.assertEqual(i18n.language({"LANG": "ja_JP.UTF-8"}), "ja")
        self.assertEqual(i18n.language({"LANG": "fr_FR.UTF-8"}), "en")
        self.assertEqual(i18n.language({"LANGUAGE": "ko:ja-JP:en"}), "ja")
        self.assertEqual(i18n.language({"LC_ALL": "en_GB", "LANG": "ja_JP"}), "en")
        self.assertEqual(i18n.language({"LANG": "C.UTF-8"}), "ja")
        self.assertEqual(i18n.language({"LANG": "ja_JP"}, "en"), "en")
        self.assertEqual(i18n.language({"WINHARBOR_LANG": "ja"}, "en"), "ja")

    def test_language_changes_after_restart(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {
            "HOME": home, "XDG_CONFIG_HOME": home, "LANGUAGE": "ja", "WINHARBOR_LANG": "",
        }):
            def help_text():
                return subprocess.check_output([PROGRAM, "--help"], text=True, timeout=15)

            self.assertIn("Windows アプリと実行環境を管理します。", help_text())
            i18n.save_language("en")
            self.assertIn("Manage Windows apps and environments.", help_text())
            i18n.save_language("auto")
            self.assertIn("Windows アプリと実行環境を管理します。", help_text())

    def test_missing_wine_is_explained_in_the_selected_language(self):
        with tempfile.TemporaryDirectory() as home:
            for locale, expected in [("en", "Wine or wineserver could not be found"),
                                     ("ja", "Wine または wineserver が見つかりません")]:
                output = subprocess.check_output(
                    [PROGRAM, "runtime", "list"], text=True, timeout=15,
                    env={"HOME": home, "PATH": home, "LANG": "C.UTF-8", "WINHARBOR_LANG": locale},
                )
                self.assertIn(expected, output)

    def test_unsafe_settings_file(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"XDG_CONFIG_HOME": home}):
            i18n.save_language("ja")
            path = Path(home) / "winharbor/language"
            path.write_text("unexpected")
            self.assertEqual(i18n.preference(), "auto")
            path.unlink()
            target = Path(home) / "target"
            target.write_text("ja")
            path.symlink_to(target)
            with self.assertRaises(Problem):
                i18n.save_language("en")
            self.assertEqual(target.read_text(), "ja")

    def test_packaged_translations(self):
        with zipfile.ZipFile(PROGRAM) as archive:
            data = archive.read("winharbor/locale/en/LC_MESSAGES/winharbor.mo")
            catalog = gettext.GNUTranslations(io.BytesIO(data))
            self.assertEqual(catalog.gettext("ログの管理"), "Manage logs")
            for name in archive.namelist():
                if not name.endswith(".py"):
                    continue
                for node in ast.walk(ast.parse(archive.read(name))):
                    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                            and node.func.id == "tr"):
                        continue
                    message = ast.literal_eval(node.args[0])
                    translated = catalog.gettext(message)
                    self.assertNotEqual(translated, message, f"{name}:{node.lineno}: {message}")
                    values = [1] * (len(node.args) - 1)
                    translated.format(*values)
