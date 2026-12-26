"""Opt-in browser handoffs with a real XDG association and a test Wine."""

import hashlib
import json
import os
import subprocess
import time
from unittest.mock import patch

from support import ARCHIVE, Case, pe

from winharbor import browser, desktop, drives, locations, protocols
from winharbor.common import Problem, inspect_file

SCHEME = "example-chat"
LOGIN = SCHEME + "://login/callback?code=TEST_ONLY_SECRET%3D&state=not-a-code"
NORMAL = SCHEME + "://chat/open"
PREVIOUS = "regular-handler.desktop"


def registration(scheme=SCHEME, *, exe=r"C:\Program Files\Sample\Chat.exe", tail='-- "%1"'):
    command = json.dumps(f'"{exe}" {tail}', ensure_ascii=False)
    return (f'#arch=win64\n[Software\\\\Classes\\\\{scheme}] 171717\n"URL Protocol"=""\n'
            f'[Software\\\\Classes\\\\{scheme}\\\\shell\\\\open\\\\command] 171717\n@={command}\n')


class Browser(Case):
    def setUp(self):
        super().setUp()
        os.environ.update(PATH=str(self.tools) + ":/usr/bin:/bin", XDG_CURRENT_DESKTOP="GNOME")
        self.config = self.home / ".config/mimeapps.list"
        self.config.parent.mkdir()
        self.original = (f"# existing choices\n[Default Applications]\nx-scheme-handler/{SCHEME}={PREVIOUS};\n"
                         "x-scheme-handler/https=unchanged.desktop;\n").encode()
        self.config.write_bytes(self.original)
        self.cli("install")
        self.desktop = self.home / ".local/share/applications"
        (self.desktop / PREVIOUS).write_text(
            "[Desktop Entry]\nType=Application\nName=Previous\nExec=capture %u\n"
            f"MimeType=x-scheme-handler/{SCHEME};\nNoDisplay=true\n")
        capture = self.tools / "capture"
        capture.write_text("#!/usr/bin/python3 -I\nimport hashlib,pathlib,sys\n"
                           "pathlib.Path.home().joinpath('prior').write_text(hashlib.sha256(sys.argv[1].encode()).hexdigest())")
        capture.chmod(0o700)
        subprocess.run(["update-desktop-database", self.desktop], check=True, timeout=10)
        self.env = self.envs.standard(create=True)
        self.assertEqual("done", self.wait(self.jobs.submit(self.env))["phase"])
        self.prefix = self.store.paths.prefix(self.env["id"])
        self.path = self.prefix / "drive_c/Program Files/Sample/Chat.exe"
        self.path.parent.mkdir(parents=True)
        self.app = self.apps.add(inspect_file(pe(self.path)), args=["wait-for-stop", "private-option"])
        self.registry = self.prefix / "user.reg"
        self.registry.write_text(registration())
        self.running = []

        def cleanup():
            (self.prefix / "busy").unlink(missing_ok=True)
            for key in self.running:
                self.wait(key)
        self.addCleanup(cleanup)

    def cli(self, *args, fail=False):
        proc = subprocess.run([ARCHIVE, *args], check=False, capture_output=True, text=True, timeout=30)
        self.assertNotIn("TEST_ONLY", proc.stdout + proc.stderr)
        self.assertEqual(proc.returncode != 0, fail, proc.stdout + proc.stderr)
        return proc.stdout

    def start(self):
        key = self.jobs.run(self.app)
        self.running.append(key)
        row = self.jobs.wait(key, mode="started", timeout=20)
        self.assertEqual("running", row["phase"], self.jobs.log(key))
        self.eventually(lambda: (self.prefix / "busy").exists())
        return key

    def eventually(self, check):
        deadline = time.monotonic() + 10
        while not check():
            if time.monotonic() > deadline:
                self.fail("Condition not met")
            time.sleep(0.03)

    def test_upgrade_waits_for_active_temporary_handoff(self):
        self.cli("links", "enable", self.app["id"], SCHEME)
        key = self.start()
        record = self.store.paths.data / "installation.json"
        original = record.read_bytes()
        with patch.object(desktop, "VERSION", "new"), self.assertRaisesRegex(Problem, "連携中"):
            desktop.install()
        self.assertEqual(original, record.read_bytes())
        (self.prefix / "busy").unlink()
        self.wait(key)
        self.assertEqual(self.original, self.config.read_bytes())
        self.cli("install")

    def test_window_activation_failure_never_replays_a_delivered_link(self):
        self.cli("links", "enable", self.app["id"], SCHEME)
        key = self.start()
        history = self.jobs.list()
        with patch.dict(os.environ, DISPLAY=":test"), patch.object(
                browser.Jobs, "present", side_effect=Problem("window closed")) as present:
            browser.dispatch(self.store, SCHEME, LOGIN)
            present.assert_called_once_with(key)
            with self.assertRaises(Problem):
                browser.dispatch(self.store, "other-chat", LOGIN)
            present.assert_called_once_with(key)
        self.assertTrue(desktop.routing_status(self.store, SCHEME)["forwarded"])
        self.assertEqual(1, sum(LOGIN in item["args"] for item in self.trace(self.env)))
        self.assertEqual(history, self.jobs.list())

    def test_auto_is_idle_until_launch_and_returns_to_previous_on_exit(self):
        self.assertEqual({SCHEME: True}, browser.candidates(self.store, self.app))
        self.cli("links", "enable", self.app["id"], SCHEME)
        self.assertEqual(self.config.read_bytes(), self.original)
        state = desktop.link_state(self.store, SCHEME)
        self.assertTrue(state["automatic"])
        self.assertFalse(state["active"])
        key = self.start()
        state = desktop.link_state(self.store, SCHEME, verify=True)
        self.assertTrue(state["active"])
        self.assertEqual(PREVIOUS, state["previous"])
        subprocess.run(["desktop-file-validate", desktop._link_path(SCHEME)], check=True, timeout=10)
        history = self.jobs.list()
        self.assertFalse(desktop.routing_status(self.store, SCHEME)["forwarded"])
        self.cli("_app-link", SCHEME, LOGIN)
        self.assertTrue(desktop.routing_status(self.store, SCHEME)["forwarded"])
        trace = self.trace(self.env)[-1]
        self.assertEqual([str(self.path), "--", LOGIN], trace["args"])
        self.assertEqual(str(self.prefix), trace["prefix"])
        self.assertEqual(history, self.jobs.list())
        self.assertFalse((self.home / "prior").exists())
        self.cli("_app-link", SCHEME, NORMAL)
        self.eventually(lambda: (self.home / "prior").is_file())
        self.assertEqual(hashlib.sha256(NORMAL.encode()).hexdigest(), (self.home / "prior").read_text())
        self.assertEqual(1, sum(LOGIN in item["args"] for item in self.trace(self.env)))
        for file in [*self.store.paths.logs.iterdir(), self.store.filename, self.store.paths.data / "installation.json"]:
            self.assertNotIn(b"TEST_ONLY_SECRET", file.read_bytes())
        self.cli("install")
        self.assertTrue(desktop.link_state(self.store, SCHEME, verify=True)["active"])
        (self.prefix / "busy").unlink()
        self.assertEqual("failed", self.wait(key)["phase"])  # Test app exits with code 1.
        self.assertFalse(desktop.routing_status(self.store, SCHEME)["forwarded"])
        self.assertEqual(self.config.read_bytes(), self.original)
        self.assertFalse(desktop._link_path(SCHEME).exists())
        self.cli("_app-link", SCHEME, LOGIN, fail=True)
        self.cli("links", "disable", SCHEME)
        self.assertEqual({}, desktop.browser_rules(self.store))

    def test_late_consent_and_concurrent_changes_are_reversible(self):
        self.start()
        self.cli("links", "enable", self.app["id"], SCHEME)
        self.assertTrue(desktop.link_state(self.store, SCHEME, verify=True)["active"])
        updated = self.original.replace(PREVIOUS.encode(), b"new-choice.desktop") + b"text/plain=editor.desktop\n"
        self.config.write_bytes(updated)
        self.cli("_app-link", SCHEME, LOGIN, fail=True)
        self.cli("links", "disable", SCHEME)
        self.assertEqual(updated, self.config.read_bytes())
        self.assertFalse(desktop._link_path(SCHEME).exists())
        self.assertFalse((self.home / "prior").exists())

    def test_uninstall_removes_all_active_handlers_in_one_edit(self):
        self.registry.write_text(registration() + registration("other-tool", tail='"%1"'))
        for scheme in (SCHEME, "other-tool"):
            self.cli("links", "enable", self.app["id"], scheme)
        self.start()
        for scheme in (SCHEME, "other-tool"):
            self.assertTrue(desktop.link_state(self.store, scheme)["active"])
        self.cli("_app-link", "other-tool", "other-tool:/oauth/callback?state=TEST_ONLY")
        self.assertEqual(2, len(self.trace(self.env)[-1]["args"]))
        self.cli("uninstall")
        self.assertEqual(self.original, self.config.read_bytes())
        self.assertFalse(any(self.desktop.glob("*.Link-*.desktop")))

    def test_refuses_ambiguous_registry_and_system_schemes(self):
        for data in (registration("https"), registration("claude"), registration("file"),
                     registration("steam"), registration("mailto"), registration("example;bad"),
                     registration(exe="other.exe"), registration(tail='"%1" /danger'),
                     registration(tail='--exec "%1"'), registration(tail='"%2"'),
                     registration() * 2, registration().replace('"URL Protocol"=""', "")):
            with self.subTest(data=data):
                self.registry.write_text(data)
                self.assertFalse(browser.candidates(self.store, self.app))
        self.registry.unlink()
        self.registry.symlink_to(self.path)
        with self.assertRaisesRegex(Problem, "環境の構造が不正"):
            browser.candidates(self.store, self.app)
        self.assertEqual(self.config.read_bytes(), self.original)

    def test_protocols_use_live_drive_mappings_and_the_exact_registered_file(self):
        app = self.apps.add(self.info, self.env["id"])
        folders = locations.Folders(self.envs)
        pin = folders.pin(self.env["id"], drives.selection(self.store, self.folder))
        folders.home_drive(self.env["id"], connect=True)
        home_path = "H:\\" + self.exe.relative_to(self.home).as_posix().replace("/", "\\")
        self.registry.write_text(
            registration("portable-notes", exe=pin["windows"] + "アプリ TEST.exe")
            + registration("other-login", exe=home_path, tail='"%1"'))
        self.assertEqual({"portable-notes": True, "other-login": False}, browser.candidates(self.store, app))
        # An equally plausible, case-distinct target cannot inherit consent.
        pe(self.folder / "アプリ test.EXE")
        self.assertEqual({"other-login": False}, browser.candidates(self.store, app))
        folders.home_drive(self.env["id"], connect=False)
        self.assertEqual({}, browser.candidates(self.store, app))
        self.assertEqual(self.original, self.config.read_bytes())

    def test_registry_views_cannot_supply_each_others_missing_fields(self):
        for view in (r"Classes\\Wow6432Node", r"Wow6432Node\\Classes"):
            with self.subTest(view=view):
                data = registration("another-app", exe=r"c:\PROGRAM FILES\Sample\chat.exe")
                self.registry.write_text(data.replace("Classes", view))
                self.assertEqual({"another-app": True}, browser.candidates(self.store, self.app))
                self.registry.write_text(data.replace("Classes", view, 1))
                self.assertEqual({}, browser.candidates(self.store, self.app))
        (self.prefix / "system.reg").write_text(registration())
        self.registry.write_text(registration().partition('"URL Protocol"')[0])
        self.assertEqual({}, browser.candidates(self.store, self.app))

    def test_no_handoff_after_change_or_wrong_scheme(self):
        self.cli("links", "enable", self.app["id"], SCHEME)
        self.start()
        for args in ((SCHEME, LOGIN.replace(SCHEME, "other")), (SCHEME, LOGIN + "%00"),
                     ("file", LOGIN), ("claude", LOGIN), (SCHEME, LOGIN, LOGIN), ("--help", LOGIN)):
            self.cli("_app-link", *args, fail=True)
        self.registry.write_text(registration(tail='"%1"'))
        self.cli("_app-link", SCHEME, LOGIN, fail=True)
        self.registry.write_text(registration())
        self.path.write_bytes(self.path.read_bytes() + b"update")
        self.cli("_app-link", SCHEME, LOGIN, fail=True)
        self.assertFalse((self.home / "prior").exists())
        self.assertNotIn(LOGIN, (self.prefix / "trace").read_text())
        with patch.object(browser, "dispatch", side_effect=RuntimeError(LOGIN)), \
                patch("sys.stderr.write") as write:
            self.assertEqual(1, browser.receive([SCHEME, LOGIN]))
            self.assertNotIn("TEST_ONLY", str(write.call_args_list))

    def test_finished_parent_restores_handler_while_other_app_keeps_server_busy(self):
        self.cli("links", "enable", self.app["id"], SCHEME)
        self.app = self.apps.edit(self.app["id"], args=["hold"])
        key = self.jobs.run(self.app)
        self.running.append(key)
        self.eventually(lambda: self.jobs.get(key)["phase"] == "draining")
        self.eventually(lambda: self.config.read_bytes() == self.original)
        self.assertTrue((self.prefix / "busy").exists())

    def test_callback_route_cannot_hide_traversal_or_separators(self):
        for path in ("%2e", ".%2E", "%2e%2E", "a%5Cb", "a%2fb", "%09", "%1F", "%7f"):
            with self.subTest(path=path), self.assertRaises(Problem):
                protocols.parse_uri(f"{SCHEME}://login/{path}/callback", SCHEME)
        with self.assertRaises(Problem):
            protocols.parse_uri(f"{SCHEME}:////login/callback", SCHEME)
        query = "redirect=https%3A%2F%2Fexample.org%2F&code=a%2Fb%3D"
        self.assertEqual(protocols.parse_uri(f"{SCHEME}://login/?{query}", SCHEME).query, query)

    def test_supported_callbacks_do_not_require_inspecting_authorization_parameters(self):
        for uri in (LOGIN, f"{SCHEME}://vendor/did-authenticate#TEST_ONLY", f"{SCHEME}:/oauth2/redirect?TEST_ONLY"):
            self.assertTrue(protocols.is_callback(uri, SCHEME))
        for uri in (NORMAL, f"{SCHEME}://chat/open?login=TEST_ONLY", f"{SCHEME}://login"):
            self.assertFalse(protocols.is_callback(uri, SCHEME))

    def test_rule_is_not_inherited_by_another_executable_or_restored_environment(self):
        self.cli("links", "enable", self.app["id"], SCHEME)
        self.apps.edit(self.app["id"], name="Renamed")
        self.assertIn(SCHEME, desktop.browser_rules(self.store))
        self.apps.edit(self.app["id"], path=self.exe)
        self.assertFalse(desktop.browser_rules(self.store))
        self.apps.edit(self.app["id"], path=self.path)
        self.cli("links", "enable", self.app["id"], SCHEME)
        self.envs.archive(self.env["id"])
        self.envs.archive(self.env["id"], restore=True)
        self.assertFalse(desktop.browser_rules(self.store))

    def test_removing_app_releases_all_handlers_and_does_not_forget_on_shortcut_removal(self):
        self.registry.write_text(registration() + registration("other-tool"))
        for scheme in (SCHEME, "other-tool"):
            self.cli("links", "enable", self.app["id"], scheme)
        self.start()
        self.apps.shortcut(self.app["id"], remove=True)
        self.assertTrue(desktop.link_state(self.store, SCHEME)["active"])
        self.apps.remove(self.app["id"])
        self.assertFalse(desktop.browser_rules(self.store))
        self.assertFalse(any(self.desktop.glob("*.Link-*.desktop")))
        self.assertEqual(self.config.read_bytes(), self.original)
        self.assertTrue((self.prefix / "busy").exists())

    def test_reentering_active_app_does_not_rebind_or_restore_early(self):
        self.cli("links", "enable", self.app["id"], SCHEME)
        self.start()
        active = self.config.read_bytes()
        browser.start(self.store, self.app)
        browser.recover(self.store)
        browser.finish(self.store, self.app["id"])
        self.assertEqual(self.config.read_bytes(), active)
        self.assertNotEqual(active, self.original)

    def test_crash_recovery_restores_previous_without_replaying_orphan_login(self):
        self.cli("links", "enable", self.app["id"], SCHEME)
        rule = desktop.browser_rules(self.store)[SCHEME]
        desktop.switch_link(self.store, SCHEME, True, expected=rule)
        with self.envs.gate(self.env["id"]):
            browser.recover(self.store)
            self.assertTrue(desktop.link_state(self.store, SCHEME)["active"])
        self.cli("_app-link", SCHEME, LOGIN, fail=True)
        self.assertFalse((self.home / "prior").exists())
        self.assertEqual(self.original, self.config.read_bytes())
        self.assertEqual(rule, desktop.browser_rules(self.store)[SCHEME])

    def test_abrupt_exit_during_activation_leaves_a_recoverable_session(self):
        self.cli("links", "enable", self.app["id"], SCHEME)
        rule = desktop.browser_rules(self.store)[SCHEME]
        with (patch.object(desktop, "_previous_handler", return_value=PREVIOUS),
              patch.object(desktop, "_update_cache", side_effect=SystemExit),
              self.assertRaises(SystemExit)):
            desktop.switch_link(self.store, SCHEME, True, expected=rule)
        self.assertNotEqual(self.original, self.config.read_bytes())
        self.assertIn("session", desktop.browser_rules(self.store)[SCHEME])
        self.cli("links", "list", self.app["id"])
        self.assertEqual(self.original, self.config.read_bytes())
        self.assertEqual(rule, desktop.browser_rules(self.store)[SCHEME])
        self.assertFalse(desktop._link_path(SCHEME).exists())

    def test_first_handler_can_close_first_even_if_it_created_preferences(self):
        self.registry.write_text(registration() + registration("other-tool"))
        self.config.unlink()
        for scheme in (SCHEME, "other-tool"):
            self.cli("links", "enable", self.app["id"], scheme)
        self.start()
        self.cli("links", "disable", SCHEME)
        self.assertTrue(desktop.link_state(self.store, "other-tool")["active"])
        self.cli("links", "disable", "other-tool")
        self.assertFalse(self.config.exists())
