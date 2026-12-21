"""Old prefixes retain custom font choices, including after a partial update."""

import subprocess
from unittest.mock import patch

from support import Case

from winharbor import components, fonts
from winharbor.common import Problem


class Preferences(Case):
    def setUp(self):
        super().setUp()
        self.env = self.initialized()
        self.key = self.env["id"]
        self.prefix = self.store.paths.prefix(self.key)
        self.session = self.envs.wine(self.env).session(self.prefix, "win64")
        self.session.env["LC_ALL"] = "ja_JP.UTF-8"
        self.registry = self.prefix / "user.reg"

    def upgrade(self):
        settings = fonts._preferences(self.store, self.key)
        fonts.complete_aliases(self.envs, self.key, self.session, 1, lambda _: None, settings)

    def test_idle_upgrade_fills_missing_names_only(self):
        sample = '[software\\\\Wine\\\\Fonts\\\\Replacements]\n"ARIAL"="My Font"\n'
        with self.registry.open("a") as f:
            f.write(sample)

        def imported(session, entries, output):
            self.assertNotIn("Arial", entries[fonts.FALLBACKS])
            self.assertNotIn(fonts.NOTEPAD, entries)
            self.assertEqual(19, len(entries[fonts.FALLBACKS]))
            with self.registry.open("a") as f:
                for name in entries[fonts.FALLBACKS]:
                    f.write(f'"{name}"="test"\n')

        with patch.object(fonts, "_import", side_effect=imported) as register:
            with self.envs.lease(self.key, shared=True):
                self.upgrade()
            register.assert_not_called()
            self.upgrade()
            self.upgrade()
            register.assert_called_once()
        self.assertIn(sample, self.registry.read_text())
        self.assertEqual(0, fonts.describe(self.envs, self.key)["missing"])

    def test_system_fonts_require_an_exact_family_match(self):
        with patch("subprocess.run") as run:
            run.return_value.stdout = b"Noto Sans CJK JP Extra\nNot Noto Sans CJK JP\n"
            self.assertIs(fonts._system_noto(), False)
            run.return_value.stdout = b"Noto Sans CJK JP,Noto Sans CJK JP Light\n"
            self.assertIs(fonts._system_noto(), True)
            run.side_effect = subprocess.TimeoutExpired("fc-list", 3)
            self.assertIsNone(fonts._system_noto())

    def test_both_font_packages_can_be_used_without_changing_linux_settings(self):
        for key in ("fonts", "noto"):
            path = components.entry(self.store, key)
            path.parent.mkdir(parents=True)
            path.touch()
        fonts.configure_session(self.store, self.key, self.session)
        with open(self.session.env["FONTCONFIG_FILE"], encoding="utf-8") as stream:
            config = stream.read()
        for key in ("fonts", "noto"):
            self.assertIn(components.CATALOG[key].directory, config)
        self.assertEqual(2, config.count("<dir>"))

    def test_incomplete_noto_package_cannot_be_installed(self):
        package = components.CATALOG["noto"].sources[0]
        (self.home / package.name).write_bytes(b"incomplete")
        with self.assertRaisesRegex(Problem, "SHA-256"):
            components.install(self.store, "noto", local=self.home)
        self.assertFalse(components.directory(self.store, "noto").exists())

    def test_unapplied_change_does_not_leave_a_false_success(self):
        with self.assertRaisesRegex(Problem, "反映"):
            fonts.change(self.envs, self.key, scale=150)
        self.assertEqual(100, fonts.describe(self.envs, self.key)["scale"])
        self.assertEqual(100, fonts.change(self.envs, self.key, reset=True)["scale"])

    def test_dpi_restore_after_interrupted_import(self):
        def dpi(value):
            self.registry.write_text(f'#arch=win64\n[Control Panel\\\\Desktop]\n"LogPixels"=dword:{value:08x}\n')

        def partial(*args):
            dpi(144)
            raise Problem("interrupted")

        def restore(session, entries, output):
            self.assertEqual("dword:0000006c", entries[fonts.DESKTOP]["LogPixels"])
            dpi(108)

        dpi(108)
        with patch.object(fonts, "_import", side_effect=partial), self.assertRaisesRegex(Problem, "interrupted"):
            fonts.change(self.envs, self.key, scale=150, render="gray")
        self.assertEqual("auto", fonts.describe(self.envs, self.key)["render"])
        with patch.object(fonts, "_import", side_effect=restore):
            fonts.change(self.envs, self.key, reset=True)
        self.assertEqual(108, fonts._dpi(fonts._values(self.prefix)))

    def test_reject_external_dpi_override(self):
        fonts._save(self.store, self.key, {"original": 108, "applied": 120})
        with self.assertRaisesRegex(Problem, "別のツール"):
            fonts.change(self.envs, self.key, reset=True)
        with self.assertRaisesRegex(Problem, "不正"):
            fonts.change(self.envs, self.key, scale=0)
        with self.assertRaisesRegex(Problem, "同時"):
            fonts.change(self.envs, self.key, reset=True, repair=True)
