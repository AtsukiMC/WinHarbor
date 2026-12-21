"""Desktop and OpenURI must agree throughout an automatic login handoff."""

import os
import subprocess
from copy import deepcopy
from unittest.mock import patch

from support import ARCHIVE, Case

from winharbor import browser, desktop, portal
from winharbor.common import Problem

PREVIOUS = "org.example.Regular"
BROWSER = "com.google.Chrome"
OTHER = "org.example.Other"
RULE = {"app": "a" * 32, "environment": "c" * 32, "separator": True, "sha256": "b" * 64}
SCHEME = "sample-app"


class Portal(Case):
    def setUp(self):
        super().setUp()
        self.config = self.home / ".config/mimeapps.list"
        self.original = (f"[Default Applications]\nx-scheme-handler/{SCHEME}={PREVIOUS}.desktop;\n"
                         f"x-scheme-handler/claude={PREVIOUS}.desktop\n")
        self.config.parent.mkdir()
        self.config.write_text(self.original)
        subprocess.run([ARCHIVE, "install"], check=True, capture_output=True, timeout=8)
        self.choices = {
            SCHEME: {BROWSER: [PREVIOUS, "3", "3"], "": [PREVIOUS, "4"], OTHER: [PREVIOUS, "3", "3"]},
            "claude": {BROWSER: [PREVIOUS, "3", "3"]},
        }
        self.before = deepcopy(self.choices)
        self.options = {}
        self.enterContext(patch.object(desktop, "_previous_handler", return_value=PREVIOUS + ".desktop"))
        self.enterContext(patch.object(desktop, "_handler", side_effect=lambda s: desktop._link_path(s).name))
        self.enterContext(patch.object(desktop, "_update_cache", return_value=""))
        self.enterContext(patch.object(portal, "_browsers", return_value={BROWSER, ""}))
        self.lookup = self.enterContext(patch.object(portal, "_lookup",
                                                    side_effect=lambda s: (deepcopy(self.choices[s]), self.options)))
        self.write = self.enterContext(patch.object(portal, "_set", side_effect=self.update))
        desktop.save_rule(self.store, SCHEME, RULE)

    def update(self, scheme, source, values):
        self.choices[scheme][source] = values

    def start(self, scheme=SCHEME):
        desktop.switch_link(self.store, scheme, True, expected=RULE)

    def stop(self, scheme=SCHEME):
        desktop.switch_link(self.store, scheme, False, expected=desktop.browser_rules(self.store)[scheme])

    def assert_restored(self):
        self.assertEqual(self.before, self.choices)
        self.assertEqual(self.original, self.config.read_text())
        self.assertFalse(desktop._link_path(SCHEME).exists())
        self.assertEqual(RULE, desktop.browser_rules(self.store)[SCHEME])

    def test_switches_only_matching_browsers_and_preserves_counters(self):
        self.assertFalse(desktop.routing_status(self.store, SCHEME)["ready"])
        self.start()
        state = desktop.routing_status(self.store, SCHEME)
        self.assertTrue(state["ready"])
        self.assertEqual(2, state["browser_choices"])
        expected = desktop._link_path(SCHEME).stem
        self.assertEqual({BROWSER: [expected, "3", "3"], "": [expected, "4"], OTHER: [PREVIOUS, "3", "3"]},
                         self.choices[SCHEME])
        self.assertEqual(self.before["claude"], self.choices["claude"])
        self.stop()
        self.assert_restored()

    def test_multiple_schemes_release_independently_and_uninstall_restores(self):
        desktop.save_rule(self.store, "claude", RULE)
        self.start()
        self.start("claude")
        self.stop()
        self.assertEqual(self.before[SCHEME], self.choices[SCHEME])
        self.assertTrue(desktop.routing_status(self.store, "claude")["ready"])
        desktop.install(remove=True)
        self.assertEqual(self.before, self.choices)
        self.assertEqual(self.original, self.config.read_text())

    def test_manual_changes_and_removed_records_survive(self):
        self.start()
        self.choices[SCHEME][BROWSER] = [OTHER, "8", "2"]
        del self.choices[SCHEME][""]
        self.assertFalse(desktop.routing_status(self.store, SCHEME)["ready"])
        desktop.save_rule(self.store, SCHEME, None)
        self.assertEqual([OTHER, "8", "2"], self.choices[SCHEME][BROWSER])
        self.assertNotIn("", self.choices[SCHEME])
        self.assertEqual(self.original, self.config.read_text())

    def test_explicit_choice_required_or_different_receiver_is_never_overridden(self):
        for values in ([], [PREVIOUS], [PREVIOUS, "1", "3"], [OTHER, "3", "3"],
                       [PREVIOUS, "2147483647", "2147483647"], [PREVIOUS, "0", "0"],
                       [PREVIOUS, "NaN", "3"], [PREVIOUS, "5", "3", "custom"]):
            with self.subTest(values=values):
                self.choices[SCHEME] = {BROWSER: values}
                self.assertEqual({}, portal.snapshot(SCHEME, PREVIOUS + ".desktop"))
        self.choices = self.before
        self.options["always-ask"] = True
        self.start()
        self.stop()
        self.write.assert_not_called()

    def test_absent_portal_does_not_prevent_plain_xdg_handoff(self):
        self.lookup.side_effect = None
        self.lookup.return_value = None
        self.start()
        self.assertTrue(desktop.routing_status(self.store, SCHEME)["ready"])
        self.stop()
        self.write.assert_not_called()
        self.assert_restored()

    def test_legacy_permanent_choice_does_not_modify_portal(self):
        desktop.set_claude_links(self.store, True)
        self.assertFalse(desktop.routing_status(self.store, "claude")["ready"])
        desktop.set_claude_links(self.store, False)
        self.assert_restored()
        self.write.assert_not_called()

    def test_unrelated_remembered_choice_is_reported_even_with_no_snapshot(self):
        self.choices[SCHEME] = {BROWSER: [OTHER, "3", "3"]}
        self.start()
        state = desktop.routing_status(self.store, SCHEME)
        self.assertTrue(state["active"])
        self.assertFalse(state["ready"])
        self.assertIn("別のアプリ", state["phase"])
        self.stop()
        self.write.assert_not_called()

    def test_activation_conflict_undoes_only_our_first_write(self):
        def change_other(scheme, source, values):
            self.update(scheme, source, values)
            if self.write.call_count == 1:
                self.choices[scheme][""] = [OTHER, "3"]
        self.write.side_effect = change_other
        with self.assertRaisesRegex(Problem, "戻り先が変わりました"):
            self.start()
        self.before[SCHEME][""] = [OTHER, "3"]
        self.assert_restored()

    def test_timeout_after_write_reverses_both_commits(self):
        def timeout(scheme, source, values):
            self.update(scheme, source, values)
            if self.write.call_count == 2:
                raise Problem("D-Bus timed out")
        self.write.side_effect = timeout
        with self.assertRaisesRegex(Problem, "timed out"):
            self.start()
        self.assert_restored()

    def test_interrupted_switch_has_a_durable_recovery_record(self):
        def interrupt(scheme, source, values):
            self.update(scheme, source, values)
            raise SystemExit
        self.write.side_effect = interrupt
        with self.assertRaises(SystemExit):
            self.start()
        self.assertNotEqual(self.before, self.choices)
        self.write.side_effect = self.update
        browser.recover(self.store)
        self.assert_restored()

    def test_failed_release_leaves_receiver_installed_for_retry(self):
        self.start()
        self.write.side_effect = Problem("unavailable")
        with self.assertRaisesRegex(Problem, "unavailable"):
            self.stop()
        self.assertTrue(desktop.routing_status(self.store, SCHEME)["ready"])
        self.write.side_effect = self.update
        self.stop()
        self.assert_restored()

    def test_bad_saved_choice_rejected_before_use(self):
        for value in (None, [], {"x": "3"}, {"/": ["3"]}, {BROWSER: ["-1"]}, {BROWSER: [1]}):
            with self.subTest(value=value):
                self.assertFalse(portal.valid(value))
        self.assertIsNone(os.getenv("DBUS_SESSION_BUS_ADDRESS"))
        self.assertEqual({}, portal.snapshot(SCHEME, ""))
        self.lookup.assert_not_called()
