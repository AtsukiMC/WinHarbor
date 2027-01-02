"""Exercise the translation catalog in the same archive shipped to users."""

import ast
import gettext
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
import zipfile
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path
from string import Formatter
from unittest.mock import MagicMock, patch

from support import fake_runtime, pe

from winharbor import cli, components, diagnostics, i18n, line_setup, pc
from winharbor.common import Problem

PROGRAM = Path(__file__).resolve().parents[1] / "dist/winharbor"

JAPANESE = re.compile(r"[ぁ-ゖァ-ヺ一-龥]")
# These are identifiers, search expressions, native language names and input
# from older logs. Translating them would change the app’s behavior.
DATA_STRINGS = {
    "common": {"ァ", "ヶ"},
    "diagnostics": {"ゲーム用 directx"},
    "diskmark": {"[WinHarbor] 測定先はメモリー上", "測定ファイルの読み書きに失敗",
                 "直接 I/O を有効にできません", "直接 I/O の状態を確認できません"},
    "document_view": {"ダウンロード"},
    "file_support": {"サクラエディタ", "秀丸エディタ"},
    "fonts": {"IPAゴシック", "IPA Pゴシック", "IPA明朝", "IPA P明朝", "メイリオ", "游ゴシック", "游明朝",
              "ＭＳ ゴシック", "ＭＳ Ｐゴシック", "ＭＳ 明朝", "ＭＳ Ｐ明朝"},
    "locations": {"ダウンロード"},
    "preferences": {"日本語"},
}


def is_data(module, value):
    if value in DATA_STRINGS.get(module, ()):
        return True
    if module in {"apps", "downloads", "start_menu"} and "|" in value:
        return value.startswith(("setup|install", "^(?:sakura", "unins|unwise"))
    if module == "desktop":
        return all(line.startswith(("Name[ja]=", "Comment[ja]=")) for line in value.splitlines()
                   if JAPANESE.search(line))
    return False


def fields(message):
    return Counter((name, spec, conversion) for _, name, spec, conversion in Formatter().parse(message)
                   if name is not None)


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

    def test_games_help_distinguishes_display_name_from_ids(self):
        for action, ja, en in (("add", "ゲームの表示名", "Display name for the game"),
                               ("run", "ゲーム ID（games list で確認）", "Game ID (see games list)"),
                               ("remove", "登録 ID（games list で確認）", "Registration ID (see games list)")):
            for language, expected in (("ja", ja), ("en", en)):
                with self.subTest(action=action, language=language):
                    help_text = subprocess.check_output(
                        [PROGRAM, "games", action, "--help"], text=True, timeout=15,
                        env={**os.environ, "WINHARBOR_LANG": language, "COLUMNS": "120"})
                    self.assertIn(expected, help_text)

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

            games = Path(home) / "WindowsApps"
            games.mkdir()
            for args in (("runtime", "list"), ("component", "list"), ("env", "default"), ("pc", "status"),
                         ("games", "scan", games), ("claude-links", "status")):
                ja = json.loads(command("ja", "--json", *args))
                en = json.loads(command("en", "--json", *args))
                self.assertEqual(en, ja)
            self.assertEqual(en["name"], "Windows 版 Claude のログイン")
            self.assertEqual(en["phase"], "未設定")
            self.assertIn("Claude for Windows sign-in", command("en", "claude-links", "status"))
            self.assertIn("Japanese fonts (Noto CJK)", command("en", "component", "list"))
            self.assertNotRegex(command("en", "pc", "status").replace(home, ""), JAPANESE)

    def test_packaged_errors_follow_language_and_keep_user_input(self):
        with tempfile.TemporaryDirectory() as home:
            for lang, expected in (("en", "No matching entry in environments"), ("ja", "指定した登録がありません")):
                with self.subTest(lang=lang):
                    item = "文書 {0}"
                    result = subprocess.run(
                        [PROGRAM, "env", "path", item], check=False, text=True, capture_output=True, timeout=15,
                        env={"HOME": home, "PATH": home, "LANG": "C.UTF-8", "WINHARBOR_LANG": lang},
                    )
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(expected, result.stderr)
                    self.assertIn(item, result.stderr)

    def test_json_does_not_change_the_language_of_stderr(self):
        key = "未設定 {0}"
        with tempfile.TemporaryDirectory() as home:
            for lang, expected in (
                ("en", f"Game ID {key} was not found. Check games list."),
                ("ja", f"ゲーム ID {key} が見つかりません。games list で確認してください。"),
            ):
                for flags in ([], ["--json"]):
                    with self.subTest(lang=lang, flags=flags):
                        result = subprocess.run(
                            [PROGRAM, *flags, "games", "run", key], check=False, text=True, capture_output=True,
                            timeout=15,
                            env={"HOME": home, "PATH": home, "LANG": "C.UTF-8", "WINHARBOR_LANG": lang},
                        )
                        self.assertEqual(result.returncode, 1)
                        self.assertEqual(result.stdout, "")
                        self.assertEqual(result.stderr, f"WinHarbor: {expected}\n")

    def test_component_requirements_and_launch_advice_in_english(self):
        with zipfile.ZipFile(PROGRAM) as archive:
            data = archive.read("winharbor/locale/en/LC_MESSAGES/winharbor.mo")
        with (patch.object(i18n, "catalog", return_value=gettext.GNUTranslations(io.BytesIO(data))),
              patch.object(components.platform, "machine", return_value="aarch64")):
            with self.assertRaisesRegex(Problem, "This component is built for x86_64 Linux"):
                components.check_platform("directx")
            failure = diagnostics.explain("wine mono is not installed", failed=True)
            self.assertIn("Dependencies and history", failure)
            self.assertNotRegex(failure, JAPANESE)
            self.assertEqual(diagnostics.launch_advice(diagnostics.MONO_HINT, 1), failure)
            self.assertIn(line_setup.VERSION, line_setup.client_hint())
            self.assertNotRegex(line_setup.client_hint(), JAPANESE)
            message = diagnostics.explain("", failed=True, code=255)
            self.assertIn("Exit code 255", message)
            self.assertEqual(diagnostics.launch_advice(message, 255), "Check the message displayed by the app.")
            for message in ("親プロセスの終了値 2。ログを確認してください。", "Parent process exit code 2. Check the log."):
                self.assertIn("View log", diagnostics.launch_advice(message, 2))
            with i18n.source_messages():
                self.assertEqual(diagnostics.explain("wine mono is not installed", failed=True), diagnostics.MONO_HINT)
                self.assertEqual(components.CATALOG["noto"].display_title, "日本語フォント（Noto CJK）")
                self.assertEqual(line_setup.client_hint(), line_setup.CLIENT_HINT)
                legacy = diagnostics.explain("", failed=True, path="Setup.exe", code=255)
            self.assertIn("full installer", diagnostics.launch_advice(legacy, 255))
            self.assertNotRegex(diagnostics.launch_advice(legacy, 255), JAPANESE)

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

    def test_json_error_only_translates_marked_parts(self):
        with patch.object(i18n, "catalog") as catalog:
            translations = {"状態 {0}: {1}": "Status {0}: {1}", "未設定": "Not set"}
            catalog.return_value.gettext.side_effect = translations.__getitem__
            with i18n.source_messages():
                message = i18n.tr("状態 {0}: {1}", i18n.tr("未設定"), "未設定")
                self.assertEqual(json.dumps(message, ensure_ascii=False), '"状態 未設定: 未設定"')
            self.assertEqual(i18n.error_text(Problem(message)), "Status Not set: 未設定")
            self.assertEqual(i18n.error_text(Problem("未設定")), "未設定")

    def test_pc_prerequisite_list_matches_selected_language_on_stderr(self):
        translations = {
            "仮想 PC の起動に必要です  ": "Required to start the virtual PC  ",
            "KVM の利用権限": "Permission to use KVM",
            "、": ", ",
        }
        cases = (
            (lambda _: ["swtpm"], "Required to start the virtual PC  swtpm"),
            (lambda _: [i18n.tr("KVM の利用権限")], "Required to start the virtual PC  Permission to use KVM"),
            (
                lambda _: [i18n.tr("KVM の利用権限"), "swtpm"],
                "Required to start the virtual PC  Permission to use KVM, swtpm",
            ),
        )
        with patch.object(i18n, "catalog") as catalog:
            catalog.return_value.gettext.side_effect = lambda msg: translations.get(msg, msg)
            for requirements, expected in cases:
                with self.subTest(expected=expected):
                    with patch.object(pc, "unprivileged"), patch.object(pc, "missing", side_effect=requirements):
                        with self.assertRaises(Problem) as direct_ctx:
                            pc.Machine(MagicMock()).start()
                        with i18n.source_messages(), self.assertRaises(Problem) as json_ctx:
                            pc.Machine(MagicMock()).start()
                    self.assertEqual(str(direct_ctx.exception), expected)
                    self.assertEqual(i18n.error_text(json_ctx.exception), expected)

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
                tree = ast.parse(archive.read(name))
                marked = set()
                for node in ast.walk(tree):
                    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                            and node.func.id in ("tr", "mark")):
                        continue
                    marked.add(node.args[0])
                    message = ast.literal_eval(node.args[0])
                    translated = catalog.gettext(message)
                    location = f"{name}:{node.lineno}: {message}"
                    self.assertNotEqual(translated, message, location)
                    self.assertNotRegex(translated, JAPANESE, location)
                    self.assertEqual(fields(message), fields(translated), location)
                    self.assertEqual(message.count("%s"), translated.count("%s"), location)
                    if node.func.id == "tr":
                        values = [1] * (len(node.args) - 1)
                        translated.format(*values)
                for node in ast.walk(tree):
                    if (isinstance(node, ast.Constant) and isinstance(node.value, str) and node not in marked
                            and JAPANESE.search(node.value) and not is_data(Path(name).stem, node.value)):
                        self.fail(f"{name}:{node.lineno}: Untranslated Japanese text: {node.value}")

    def test_english_counts_read_correctly_for_a_single_file(self):
        with zipfile.ZipFile(PROGRAM) as archive:
            data = archive.read("winharbor/locale/en/LC_MESSAGES/winharbor.mo")
        catalog = gettext.GNUTranslations(io.BytesIO(data))
        for message, values in (
                ("{0} 件のファイルを開いています", (1,)),
                ("「{0}」で中断しました。起動を依頼したファイルは {1} 件です。\n{2}", ("notes.txt", 1, "")),
                ("終了したアプリのログ　{0} 件　{1:.1f} MiB", (1, 0.5))):
            with self.subTest(message):
                self.assertNotRegex(catalog.gettext(message).format(*values), r"\b1 files\b")

    def test_duplicate_runtime_name_message_in_both_languages(self):
        name = "Test {0}"
        for lang, hint in (("en", "already registered. Choose a different name."),
                           ("ja", "既に登録されています。別の名前を指定してください。")):
            with self.subTest(lang=lang), tempfile.TemporaryDirectory() as profile:
                tools = fake_runtime(Path(profile))
                env = {"HOME": profile, "PATH": str(tools), "LANG": "C.UTF-8", "WINHARBOR_LANG": lang}

                def command(*args, check=True, env=env):
                    return subprocess.run([PROGRAM, "--json", "runtime", *args], env=env, text=True,
                                          capture_output=True, timeout=15, check=check)

                command("add", name, str(tools / "wine"))
                before = json.loads(command("list").stdout)
                result = command("add", name, str(tools / "wine"), check=False)
                self.assertEqual(1, result.returncode, result.stderr)
                self.assertEqual("", result.stdout)
                self.assertIn(name, result.stderr)
                self.assertIn(hint, result.stderr)
                self.assertNotIn("UNIQUE", result.stderr)
                self.assertEqual(before, json.loads(command("list").stdout))

    def test_registered_path_message_in_both_languages(self):
        for lang, hint in (("en", "This file is already registered as “Arcade {0}”."),
                           ("ja", "このファイルは「Arcade {0}」として登録済みです。")):
            with self.subTest(lang=lang), tempfile.TemporaryDirectory() as profile:
                env = {"HOME": profile, "PATH": profile, "LANG": "C.UTF-8", "WINHARBOR_LANG": lang}

                def command(*args, check=True, env=env):
                    return subprocess.run([PROGRAM, "--json", "app", *args], env=env, text=True,
                                          capture_output=True, timeout=15, check=check)

                arcade, editor = (pe(Path(profile) / name) for name in ("Arcade.exe", "Editor.exe"))
                command("add", arcade, "--name", "Arcade {0}")
                command("add", editor, "--name", "Editor")
                before = json.loads(command("list").stdout)
                result = command("edit", "Editor", "--path", arcade, check=False)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(hint, result.stderr)
                self.assertNotIn("UNIQUE", result.stderr)
                self.assertEqual(json.loads(command("list").stdout), before)
                command("edit", "Editor", "--path", editor)
                self.assertEqual(json.loads(command("list").stdout), before)

    def test_reserved_environment_name_messages_in_both_languages(self):
        archived_name = "Trial {0}"
        for lang, archived_hint, active_hint in (
            ("en", "An archived environment named", "Choose a different name."),
            ("ja", "削除済みの環境", "別の名前を指定してください。"),
        ):
            with self.subTest(lang=lang), tempfile.TemporaryDirectory() as profile:
                env = {"HOME": profile, "PATH": profile, "LANG": "C.UTF-8", "WINHARBOR_LANG": lang}

                def command(*args, check=True, env=env):
                    return subprocess.run([PROGRAM, "--json", "env", *args], env=env, text=True,
                                          capture_output=True, timeout=15, check=check)

                trial = json.loads(command("create", archived_name).stdout)
                other = json.loads(command("create", "Other").stdout)
                command("delete", trial["id"])

                for args in (("create", archived_name), ("edit", other["id"], "--name", archived_name)):
                    result = command(*args, check=False)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    for hint in (archived_hint, archived_name, "env list --deleted", "env restore"):
                        self.assertIn(hint, result.stderr)

                result = command("create", "Other", check=False)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(active_hint, result.stderr)
                self.assertNotIn("env restore", result.stderr)

                archived = json.loads(command("list", "--deleted").stdout)
                self.assertEqual([(row["id"], row["name"]) for row in archived], [(trial["id"], archived_name)])
                active = json.loads(command("list").stdout)
                self.assertEqual([(row["id"], row["name"]) for row in active], [(other["id"], "Other")])
                command("restore", trial["id"])
                self.assertEqual(json.loads(command("list", "--deleted").stdout), [])
                clash = command("edit", trial["id"], "--name", "Other", check=False)
                self.assertEqual(clash.returncode, 1, clash.stderr)
                self.assertIn(active_hint, clash.stderr)
                self.assertNotIn("env restore", clash.stderr)
                command("edit", other["id"], "--name", "Other")
                active = json.loads(command("list").stdout)
                self.assertEqual({row["id"]: row["name"] for row in active},
                                 {trial["id"]: archived_name, other["id"]: "Other"})
