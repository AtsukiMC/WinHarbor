"""No network, sessions or user credentials. All handlers run under a temporary HOME."""

import contextlib
import hashlib
import io
import json
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from support import ARCHIVE, Case, pe

from winharbor import claude_links, desktop, packages
from winharbor.common import Problem, inspect_file
from winharbor.desktop import CLAUDE_DESKTOP, CLAUDE_TYPE
from winharbor.mimeapps import Preference

PREVIOUS = "local-test.desktop"
LOGIN = "claude://login/google-auth?code=TEST_ONLY_NOT_A_GRANT%2B%3D&anon_id=synthetic"
OTHER = "claude://claude.ai/new"


class Associations(Case):
    def setUp(self):
        super().setUp()
        os.environ.update(PATH=str(self.tools) + ":/usr/bin:/bin", XDG_CURRENT_DESKTOP="GNOME")
        self.config = self.home / ".config/mimeapps.list"
        self.config.parent.mkdir()
        self.receipt = self.store.paths.data / "installation.json"
        self.link = desktop.destinations()["entry"].with_name(CLAUDE_DESKTOP)
        self.link.parent.mkdir(parents=True)
        # Explicitly control the prior handler. No real app may get a test link.
        receiver = self.tools / "receive"
        receiver.write_text(
            "#!/usr/bin/python3 -I\nimport sys,hashlib,pathlib\n"
            "with (pathlib.Path.home()/'received').open('a') as out:\n"
            "    print(hashlib.sha256(sys.argv[1].encode()).hexdigest(),file=out)\n")
        receiver.chmod(0o700)
        (self.link.parent / PREVIOUS).write_text(
            "[Desktop Entry]\nType=Application\nName=Test\nExec=receive %u\n"
            f"MimeType={CLAUDE_TYPE};\nNoDisplay=true\n")
        subprocess.run(["update-desktop-database", self.link.parent], check=True, timeout=10)
        self.original = ("# independent settings\r\n[Default Applications]\r\n"
                         "application/x-msi=msi.desktop;\r\n"
                         f"{CLAUDE_TYPE}={PREVIOUS}\r\n"
                         "x-scheme-handler/claude-cli=untouched.desktop;\r\n"
                         "[Added Associations]\r\ntext/plain=editor.desktop;").encode()
        self.config.write_bytes(self.original)
        self.config.chmod(0o640)
        self.cli("install")

    def cli(self, *args, fail=False):
        proc = subprocess.run([ARCHIVE, *args], check=False, capture_output=True, text=True, timeout=20)
        self.assertNotIn("TEST_ONLY", proc.stdout + proc.stderr)
        self.assertEqual(proc.returncode != 0, fail, proc.stdout + proc.stderr)
        return proc

    def status(self):
        return json.loads(self.cli("--json", "claude-links").stdout)

    def test_opt_in_only_round_trip_with_upgrade_and_uninstall(self):
        self.assertFalse(self.status()["configured"])
        self.assertFalse(self.link.exists())
        self.assertEqual(self.original, self.config.read_bytes())
        self.cli("claude-links", "enable")
        subprocess.run(["desktop-file-validate", self.link], check=True, timeout=8)
        self.assertIn("_claude-link %u\n", self.link.read_text())
        self.assertIn("NoDisplay=true", self.link.read_text())
        self.assertEqual(PREVIOUS, self.status()["previous"])
        self.cli("install")
        self.cli("claude-links", "enable")
        self.assertTrue(self.status()["enabled"])
        self.assertEqual(self.original.replace(PREVIOUS.encode(), (CLAUDE_DESKTOP + ";" + PREVIOUS).encode()),
                         self.config.read_bytes())
        self.assertEqual(0o640, self.config.stat().st_mode & 0o777)
        self.cli("claude-links", "disable")
        self.cli("claude-links", "disable")
        self.assertEqual(self.original, self.config.read_bytes())
        self.assertFalse(self.link.exists())
        self.cli("claude-links", "enable")
        self.cli("uninstall")
        self.assertEqual(self.original, self.config.read_bytes())
        self.assertFalse(self.link.exists())

    def test_missing_empty_and_partial_configs_round_trip(self):
        for raw in (None, b"", b"[Default Applications]", b"[Default Applications]  ",
                    b"# header\n", b"[Other]\nkey=unchanged\n",
                    b"[Default Applications]\nother=1", b"[Default Applications]\nx-scheme-handler/claude="):
            with self.subTest(raw=raw):
                if raw is None:
                    self.config.unlink()
                else:
                    self.config.write_bytes(raw)
                before = Preference.read(CLAUDE_TYPE)
                change, created = before.prepend(CLAUDE_DESKTOP)
                self.config.write_bytes(change[2][0])
                self.assertEqual([CLAUDE_DESKTOP], Preference.read(CLAUDE_TYPE).handlers)
                replacement = Preference.read(CLAUDE_TYPE).remove(CLAUDE_DESKTOP, created)[2]
                self.assertEqual(raw, replacement[0] if replacement else None)

    def test_leave_subsequent_user_choices_untouched(self):
        self.cli("claude-links", "enable")
        updated = self.original.replace(PREVIOUS.encode(), b"new-user-choice.desktop;")
        updated += b"\r\nimage/png=personal.desktop;"
        self.config.write_bytes(updated)
        self.assertFalse(self.status()["enabled"])
        self.cli("claude-links", "enable", fail=True)
        self.cli("_claude-link", LOGIN, fail=True)
        self.cli("claude-links", "disable")
        self.assertEqual(updated, self.config.read_bytes())
        self.assertFalse(self.link.exists())

    def test_unsafe_or_ambiguous_settings_block_changes(self):
        backup = self.home / "personal-settings"
        self.config.rename(backup)
        self.config.symlink_to(backup)
        self.cli("claude-links", "enable", fail=True)
        self.assertTrue(self.config.is_symlink())
        self.assertEqual(self.original, backup.read_bytes())
        self.config.unlink()
        for corrupt in (b"# invalid utf8 \xff\n", b"[Default Applications]\n[Default Applications]\n",
                        b"[Default Applications]\nx-scheme-handler/claude=1\nx-scheme-handler/claude=2\n"):
            self.config.write_bytes(corrupt)
            self.cli("claude-links", "enable", fail=True)
            self.assertEqual(corrupt, self.config.read_bytes())
            self.assertFalse(self.link.exists())

    def test_unreadable_desktop_query_does_not_leave_partial_settings(self):
        receipt = self.receipt.read_bytes()
        with (patch.object(desktop, "_previous_handler", return_value=PREVIOUS),
              patch.object(desktop, "_update_cache", return_value=""),
              patch.object(subprocess, "run", side_effect=UnicodeError("invalid desktop output")),
              self.assertRaisesRegex(Problem, "既定アプリ")):
            desktop.set_claude_links(self.store, True)
        self.assertEqual(self.original, self.config.read_bytes())
        self.assertEqual(receipt, self.receipt.read_bytes())
        self.assertFalse(self.link.exists())

    def test_invalid_prior_receiver_cannot_be_used(self):
        self.cli("claude-links", "enable")
        data = json.loads(self.receipt.read_text())
        for bad in (CLAUDE_DESKTOP, "missing-suffix", "wrong.desktop;second.desktop", "../test.desktop"):
            data["claude_links"]["previous"] = bad
            self.receipt.write_text(json.dumps(data))
            self.cli("_claude-link", LOGIN, fail=True)
        self.assertFalse((self.home / "received").exists())

    def test_cache_failure_or_override_rolls_back(self):
        receipt = self.receipt.read_bytes()
        for cache in ("cannot update", ""):
            with self.subTest(cache=cache), patch.object(desktop, "_previous_handler", return_value=""), \
                    patch.object(desktop, "_handler", return_value=""), \
                    patch.object(desktop, "_update_cache", return_value=cache), self.assertRaises(Problem):
                desktop.set_claude_links(self.store, True)
            self.assertEqual(self.original, self.config.read_bytes())
            self.assertEqual(receipt, self.receipt.read_bytes())
            self.assertFalse(self.link.exists())

    def test_concurrent_settings_change_is_not_overwritten_during_rollback(self):
        updated = self.original + b"\r\nimage/png=chosen-by-user.desktop;"

        def failed_update(_directory):
            self.config.write_bytes(updated)
            return "cache update failed"

        with (patch.object(desktop, "_previous_handler", return_value=""),
              patch.object(desktop, "_update_cache", side_effect=failed_update),
              self.assertRaisesRegex(Problem, "すべて元に戻せません")):
            desktop.set_claude_links(self.store, True)
        self.assertEqual(updated, self.config.read_bytes())
        self.assertFalse(self.link.exists())
        self.assertFalse(self.status()["configured"])

    def test_real_gio_forwarding_when_windows_closed(self):
        self.cli("_claude-link", LOGIN, fail=True)
        self.cli("claude-links", "enable")
        self.assertEqual(PREVIOUS, self.status()["previous"])
        marker = self.home / "received"
        for n, uri in enumerate((OTHER, LOGIN), start=1):
            self.cli("_claude-link", uri)
            deadline = time.monotonic() + 5
            while (not marker.exists() or len(marker.read_text().splitlines()) < n) and time.monotonic() < deadline:
                time.sleep(0.04)
            self.assertEqual(hashlib.sha256(uri.encode()).hexdigest(), marker.read_text().splitlines()[n - 1])
        self.assertEqual(2, len(marker.read_text().splitlines()))
        self.assertNotIn(LOGIN.encode(), self.receipt.read_bytes())
        self.assertNotIn(LOGIN.encode(), self.store.filename.read_bytes())
        self.assertEqual([], self.jobs.list())

    def test_invalid_desktop_invocations_never_echo_the_uri(self):
        for args in ((), (LOGIN, OTHER), ("--help", LOGIN), (LOGIN + "%0D",), ("https://TEST_ONLY",)):
            self.cli("_claude-link", *args, fail=True)
        with patch.object(claude_links, "dispatch", side_effect=ValueError(LOGIN)):
            caught = io.StringIO()
            with contextlib.redirect_stderr(caught):
                self.assertEqual(1, claude_links.receive([LOGIN]))
            self.assertNotIn("TEST_ONLY", caught.getvalue())


class Routing(Case):
    def setUp(self):
        super().setUp()
        settings = patch.object(desktop, "claude_links", return_value={"enabled": True, "previous": PREVIOUS})
        settings.start()
        self.addCleanup(settings.stop)
        forwarding = patch.object(claude_links, "_previous")
        self.previous = forwarding.start()
        self.addCleanup(forwarding.stop)

    def start_claude(self, name="Claude テスト用"):
        env = self.envs.create(name)
        result = self.wait(self.jobs.submit(env))
        self.assertEqual("done", result["phase"])
        target = packages.claude_executable(self.store, env["id"])
        target.parent.mkdir(parents=True)
        info = inspect_file(pe(target))
        app = self.apps.add(info, env["id"], name="Claude", args=["wait-for-stop"])
        key = self.jobs.run(app)
        self.addCleanup(self.wait, key)
        self.addCleanup(self.envs.stop, env["id"])
        job = self.jobs.wait(key, mode="started", timeout=10)
        self.assertEqual("running", job["phase"])
        deadline = time.monotonic() + 5
        while not (self.store.paths.prefix(env["id"]) / "busy").is_file():
            if time.monotonic() >= deadline:
                self.fail("Fake Wine never started")
            time.sleep(0.02)
        return target, job

    def test_return_to_the_running_environment_only(self):
        exe, job = self.start_claude()
        other = self.envs.standard(create=True)
        self.assertNotEqual(job["environment"], other["id"])
        env = self.store.get("environments", job["environment"])
        pin = claude_links._payload_hash(exe.parent)
        history = self.jobs.list()
        with patch.object(claude_links, "PAYLOAD_HASH", pin):
            claude_links.dispatch(self.store, LOGIN)
        self.previous.assert_not_called()
        self.assertEqual(history, self.jobs.list())
        self.assertEqual("running", self.jobs.get(job["id"])["phase"])
        trace = self.trace(env)[-1]
        self.assertEqual(str(self.store.paths.prefix(job["environment"])), trace["prefix"])
        self.assertEqual([str(exe), "--disable-gpu", "--", LOGIN], trace["args"])
        self.assertNotIn(LOGIN.encode(), self.store.filename.read_bytes())
        self.assertFalse(any(LOGIN.encode() in f.read_bytes() for f in self.store.paths.logs.iterdir()))

    def test_no_handoff_to_copy_by_name_or_other_links(self):
        fake = pe(self.folder / "Claude.exe")
        app = self.apps.add(inspect_file(fake), name="Claude")
        with patch.object(claude_links, "_windows") as forward:
            with patch.object(claude_links.Jobs, "list", return_value=[
                    {"app": app["id"], "path": str(fake), "environment": app["environment"],
                     "phase": "running", "pid": 4}]):
                claude_links.dispatch(self.store, LOGIN)
            self.previous.assert_called_once_with(PREVIOUS, LOGIN)
            self.previous.reset_mock()
            self.start_claude()
            claude_links.dispatch(self.store, OTHER)
            self.previous.assert_called_once_with(PREVIOUS, OTHER)
            forward.assert_not_called()

    def test_briefly_busy_shared_environment_does_not_lose_or_retry_a_login(self):
        exe, job = self.start_claude()
        key = job["environment"]
        busy = threading.Event()
        gate = self.envs.gate

        @contextlib.contextmanager
        def observed(*args, **kwargs):
            try:
                with gate(*args, **kwargs):
                    yield
            except BlockingIOError:
                busy.set()
                raise

        with (patch.object(claude_links, "PAYLOAD_HASH", claude_links._payload_hash(exe.parent)),
              patch.object(claude_links.Environments, "gate", side_effect=observed),
              ThreadPoolExecutor(max_workers=1) as worker):
            with gate(key):
                pending = worker.submit(claude_links.dispatch, self.store, LOGIN)
                self.assertTrue(busy.wait(3))
            pending.result(timeout=8)
        trace = self.trace(self.store.get("environments", key))
        self.assertEqual(1, sum(LOGIN in item["args"] for item in trace))
        self.previous.assert_not_called()

    def test_busy_timeout_releases_the_gate(self):
        key = "a" * 32
        with self.envs.gate(key), self.assertRaisesRegex(Problem, "準備中"), self.envs.handoff(key, timeout=0.01):
            self.fail("gate acquired despite contention")
        with self.envs.handoff(key), self.assertRaises(BlockingIOError), self.envs.lease(key):
            self.fail("exclusive lease acquired while a handoff is in progress")

    def test_disabling_during_validation_prevents_delivery(self):
        exe, _ = self.start_claude()
        with (patch.object(claude_links, "PAYLOAD_HASH", claude_links._payload_hash(exe.parent)),
              patch.object(desktop, "claude_links", side_effect=[{"enabled": True}, {"enabled": False}]),
              patch.object(claude_links, "launch_session") as session, self.assertRaises(Problem)):
            claude_links.dispatch(self.store, LOGIN)
        session.return_value.start.assert_not_called()
        self.previous.assert_not_called()

    def test_modified_app_resources_or_missing_exe_do_not_fall_back(self):
        exe, job = self.start_claude()
        pin = claude_links._payload_hash(exe.parent)
        resource = exe.parent / "app.asar"
        resource.write_bytes(b"changed")
        with patch.object(claude_links, "PAYLOAD_HASH", pin):
            with self.assertRaisesRegex(Problem, "署名済み"):
                claude_links.dispatch(self.store, LOGIN)
            resource.unlink()
            resource.symlink_to(self.exe)
            with self.assertRaises(Problem):
                claude_links.dispatch(self.store, LOGIN)
            exe.unlink()
            with self.assertRaises(Problem):
                claude_links.dispatch(self.store, LOGIN)
        self.assertEqual("running", self.jobs.get(job["id"])["phase"])
        self.previous.assert_not_called()

    def test_ambiguous_sessions_get_no_link(self):
        self.start_claude("first")
        self.start_claude("second")
        with patch.object(claude_links, "_windows") as send, self.assertRaisesRegex(Problem, "複数"):
            claude_links.dispatch(self.store, LOGIN)
        send.assert_not_called()
        self.previous.assert_not_called()

    def test_no_relaunch_if_window_closes_while_checking_payload(self):
        exe, job = self.start_claude()
        pin = claude_links._payload_hash(exe.parent)
        with (patch.object(claude_links, "PAYLOAD_HASH", pin),
              patch.object(claude_links, "_running", side_effect=[job, None]),
              patch.object(claude_links, "launch_session") as session, self.assertRaises(Problem)):
            claude_links.dispatch(self.store, LOGIN)
        session.return_value.start.assert_not_called()
        self.previous.assert_not_called()

    def test_dispatch_failure_never_retries_or_routes_twice(self):
        with (patch.object(claude_links, "_running", return_value={"id": "1"}),
              patch.object(claude_links, "_windows", side_effect=Problem("failed")) as send,
              self.assertRaisesRegex(Problem, "failed")):
            claude_links.dispatch(self.store, LOGIN)
        send.assert_called_once()
        self.previous.assert_not_called()

    def test_invalid_or_disabled_link_never_reaches_a_receiver(self):
        with (patch.object(desktop, "claude_links", return_value={"enabled": False}),
              patch.object(claude_links, "_windows") as send, self.assertRaises(Problem)):
            claude_links.dispatch(self.store, LOGIN)
        send.assert_not_called()
        self.previous.assert_not_called()

    def test_reject_bad_uris_and_treat_query_as_opaque(self):
        self.assertTrue(claude_links.is_login(LOGIN))
        self.assertTrue(claude_links.is_login("CLAUDE://LOGIN/google-auth?x=a%20b%26c"))
        self.assertFalse(claude_links.is_login(OTHER))
        self.assertFalse(claude_links.is_login("claude://login.example.com/login?code=TEST_ONLY"))
        for uri in ("", "file:///tmp/name", "claude://", "--", "--debug", "claude://login@elsewhere/x?x",
                    "claude://login:80/go?x", "claude://login/google-auth", "claude://login?code=1",
                    "claude://login/../test?code=x", LOGIN + " ", LOGIN + "\n", LOGIN + "\\",
                    LOGIN + "%", LOGIN + "%FF%00", LOGIN + "%0A", LOGIN + "\0", LOGIN + '"',
                    LOGIN + "a" * 16500, "claude://[::1", "claude://login/テスト?x=1"):
            with self.subTest(uri=uri[:65]), self.assertRaises(Problem):
                claude_links.dispatch(self.store, uri)
        self.previous.assert_not_called()
