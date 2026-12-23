"""Exercise the translation catalog in the same archive shipped to users."""

import ast
import gettext
import io
import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from winharbor import cli, i18n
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

    def test_json_keeps_legacy_strings_in_both_languages(self):
        with tempfile.TemporaryDirectory() as home:
            def command(language, *args):
                return subprocess.check_output(
                    [PROGRAM, *args], text=True, timeout=15,
                    env={"HOME": home, "PATH": home, "LANG": "C.UTF-8", "WINHARBOR_LANG": language},
                )

            for args in (("runtime", "list"), ("claude-links", "status")):
                ja = json.loads(command("ja", "--json", *args))
                en = json.loads(command("en", "--json", *args))
                self.assertEqual(en, ja)
            self.assertEqual(en["name"], "Windows 版 Claude のログイン")
            self.assertEqual(en["phase"], "未設定")
            self.assertIn("Claude for Windows sign-in", command("en", "claude-links", "status"))

    def test_link_phase_is_translated_only_for_human_output(self):
        stream = io.StringIO()
        with (patch.object(i18n, "catalog") as catalog, patch.object(cli, "Store") as store, patch("os.umask"),
              patch("winharbor.browser.recover"), patch("winharbor.browser.candidates", return_value=["example"]),
              patch("winharbor.desktop.browser_rules", return_value={}), redirect_stdout(stream)):
            store.return_value.get.return_value = {"id": "user-app"}
            catalog.return_value.gettext.side_effect = lambda message: "Not set" if message == "未設定" else message
            self.assertEqual(cli.main(["--json", "links", "list", "user-app"]), 0)
            self.assertEqual(json.loads(stream.getvalue()), [{"name": "example", "phase": "未設定"}])
            stream.seek(0)
            stream.truncate()
            self.assertEqual(cli.main(["links", "list", "user-app"]), 0)
            self.assertEqual(stream.getvalue().strip(), "example  Not set")

    def test_source_messages_restore_ui_language_after_error(self):
        with patch.object(i18n, "catalog") as catalog:
            catalog.return_value.gettext.return_value = "Translated"
            with self.assertRaises(Problem), i18n.source_messages():
                self.assertEqual(i18n.tr("元の値 {0}", 2), "元の値 2")
                raise Problem()
            self.assertEqual(i18n.tr("元の値"), "Translated")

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
