"""Distinguish the LINE download stub from the full setup, including old jobs."""

import hashlib
import json
import subprocess
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from support import ARCHIVE, Case, pe

from winharbor import diagnostics, games, line_setup
from winharbor.common import Problem, digest, inspect_file, locked


class LineSetup(Case):
    def setUp(self):
        super().setUp()
        self.source = pe(self.folder / "LineInst.exe", x64=False)
        info = inspect_file(self.source)
        self.full = replace(line_setup.FULL, size=info.identity[2], sha256=digest(info))
        self.bootstrap = pe(self.folder / "LineInst (1).EXE", x64=False)

    def prepare(self):
        return line_setup.prepare(self.store, local=self.folder)

    def test_filename_alone_never_selects_a_download(self):
        client = inspect_file(pe(self.folder / "LINE.exe"))
        with patch.object(diagnostics, "description", return_value="LineInstaller"):
            self.assertEqual("line", diagnostics.kind(inspect_file(self.bootstrap)))
            # Installer metadata with a renamed file still suggests ordinary setup.
            self.assertEqual("setup", diagnostics.kind(client))
            large = inspect_file(self.source)
            large = replace(large, identity=(*large.identity[:2], 77843992, *large.identity[3:]))
            self.assertEqual("setup", diagnostics.kind(large))
        with patch.object(diagnostics, "description", return_value="LINE"):
            self.assertEqual("exe", diagnostics.kind(client))
            self.assertEqual("setup", diagnostics.kind(inspect_file(self.source)))
        self.assertEqual("setup", diagnostics.kind(inspect_file(self.bootstrap)))
        self.assertTrue(diagnostics.installer_file(self.source))
        self.assertEqual("LINE", diagnostics.installer_product(self.bootstrap))
        self.assertFalse(self.jobs.list())

    def test_exit_code_is_not_a_unique_diagnosis(self):
        log = "winemenubuilder.exe -a -r (126)\nCoReleaseMarshalData failed with error 0x8001011d"
        explain = diagnostics.explain
        self.assertEqual("", explain(log, failed=False, code=0, path=self.bootstrap))
        self.assertEqual(diagnostics.LINE_HINT, explain(log, failed=True, code=255, path=self.bootstrap))
        self.assertNotIn("LINE", explain(log, failed=True, code=255, path=self.exe))
        self.assertNotIn("セットアップ", explain(log, failed=True, code=255, path=self.exe))
        self.assertNotIn("LINE", explain(log, failed=True, code=255, path=self.bootstrap,
                                        fingerprint="a" * 64))
        self.assertIn("本体入り", explain(log, failed=True, code=255, path="UnknownSetup.exe"))
        self.assertIn("署名", explain("Reason: NO_SIGNATURE", failed=True, code=255, path="LINE.exe"))
        self.assertNotIn("LINE", explain(log, failed=True, code=255, path=self.source,
                                        fingerprint=line_setup.FULL.sha256))
        self.assertNotIn("LINE", explain(log, failed=True, code=1, path=self.source))
        self.assertIn("32 bit", explain("wine32 is missing", failed=True, code=255, path=self.source))

    def test_cli_reports_failure_while_another_app_holds_the_server(self):
        app = self.apps.add(self.info)
        other = self.jobs.run(app, ["hold"])
        try:
            self.assertEqual(self.jobs.wait(other, timeout=10)["phase"], "draining")
            process = subprocess.run([ARCHIVE, "--json", "open", self.bootstrap, "--original", "--", "installer-255"],
                                     capture_output=True, text=True, timeout=12, check=False)
            self.assertEqual(process.returncode, 255, process.stderr)
            result = json.loads(process.stdout)
            self.assertEqual(result["phase"], "draining")
            self.assertEqual(result["error"], diagnostics.LINE_HINT)
            self.assertIn(other, [r["id"] for r in self.jobs.list(active=True)])
            self.assertEqual(self.jobs.recent_failures(), {
                (result["app"], result["path"], result["environment"]): (result["id"], 255)
            })
        finally:
            (self.store.paths.prefix(app["environment"]) / "busy").unlink(missing_ok=True)
        self.assertEqual(self.wait(other)["phase"], "done")
        self.assertEqual(self.wait(result["id"])["phase"], "failed")
        self.assertIn("0x8001011d", self.jobs.log(result["id"]))
        self.bootstrap.unlink()
        self.assertEqual(self.jobs.report(result["id"])["message"], diagnostics.LINE_HINT)

    def test_diagnosis_does_not_recommend_a_32_bit_environment(self):
        env = self.envs.create("古い環境", arch="win32")
        job = self.jobs.open(inspect_file(self.bootstrap), environment=env["id"], extra=["installer-255"])
        self.assertEqual(self.wait(job)["code"], 255)
        result = subprocess.check_output([ARCHIVE, "--json", "diagnose", job], text=True, timeout=10)
        self.assertIn("winharbor package line --separate", json.loads(result)["message"])
        self.assertEqual(len(self.envs.list()), 1)

    def test_verified_setup_reuses_selected_environment_without_copying_launch_options(self):
        env = self.envs.create("同じ環境")
        self.apps.add(inspect_file(self.bootstrap), env["id"], args=["--not-for-the-full-installer"])
        before = self.apps.list()
        with patch.object(line_setup, "FULL", self.full):
            info = self.prepare()
            self.assertNotEqual(info.path, str(self.source))
            self.assertFalse(self.jobs.list())
            self.source.unlink()
            self.assertEqual(self.prepare(), info)
            job = self.wait(line_setup.start(self.jobs, info, environment=env["id"]))
        self.assertEqual("done", job["phase"])
        self.assertEqual(self.full.sha256, job["fingerprint"])
        self.assertEqual([info.path], next(row["args"] for row in self.trace(env) if row["args"][0] == info.path))
        self.assertEqual(before, self.apps.list())
        self.assertIsNone(self.envs.standard())

    def test_cache_is_rechecked_and_never_repaired_by_overwriting_it(self):
        with patch.object(line_setup, "FULL", self.full):
            info = self.prepare()
            path = Path(info.path)
            path.write_bytes(b"changed")
            with self.assertRaisesRegex(Problem, "SHA-256"):
                self.prepare()
            self.assertEqual(path.read_bytes(), b"changed")
        self.assertFalse(self.envs.list())
        self.assertFalse(self.jobs.list())

    def test_reject_damaged_or_symlinked_downloads_without_installing(self):
        with patch.object(line_setup, "FULL", self.full):
            self.source.write_bytes(self.source.read_bytes()[:-1] + b"X")
            with self.assertRaisesRegex(Problem, "SHA-256"):
                self.prepare()
            self.source.unlink()
            self.source.symlink_to(self.bootstrap)
            with self.assertRaisesRegex(Problem, "配布ファイル"):
                self.prepare()
            self.assertIsNone(line_setup.cache_folder(self.store))
        self.assertFalse(self.jobs.list())

    def test_existing_installer_lock_protects_concurrent_setup(self):
        with (locked(self.store.paths.locks / "microsoft-installers.lock"),
              self.assertRaisesRegex(Problem, "別の画面")):
            self.prepare()
        self.assertFalse(self.jobs.list())

    def test_changed_file_rejected_by_worker_after_ui_confirmation(self):
        with patch.object(line_setup, "FULL", self.full):
            info = self.prepare()
            path = Path(info.path)
            path.write_bytes(path.read_bytes() + b"tampered")
            result = self.wait(line_setup.start(self.jobs, inspect_file(path)))
        self.assertEqual(result["phase"], "failed")
        self.assertIn("変更", result["error"])
        self.assertFalse(result["pid"])

    def test_x86_stub_requires_64_bit_target_and_separate_mode_is_respected(self):
        old = self.envs.create("32 bit", arch="win32")
        self.envs.set_default(separate=True)
        with patch.object(line_setup, "FULL", self.full):
            info = self.prepare()
            with self.assertRaisesRegex(Problem, "64 bit"):
                line_setup.start(self.jobs, info, environment=old["id"])
            self.assertFalse(self.jobs.list())
            job = self.wait(line_setup.start(self.jobs, info))
        self.assertEqual(job["phase"], "done")
        self.assertNotEqual(job["environment"], old["id"])
        self.assertEqual(self.envs.defaults()["mode"], "separate")

    def test_discovery_only_suggests_the_launcher_in_this_profile(self):
        env = self.initialized()
        prefix = self.store.paths.prefix(env["id"])
        target = line_setup.launcher(prefix)
        target.parent.mkdir(parents=True)
        for name in ("LineUpdater.exe", "LineUnInst.exe", "LineDiag.exe", "LineAppMgr.exe"):
            pe(target.parent / name)
        target.symlink_to(self.exe)
        self.assertFalse(self.apps.discover(env))
        target.unlink()
        pe(target)
        found, = self.apps.discover(env)
        self.assertEqual(found["path"], str(target))
        self.assertEqual(found["name"], "LINE")
        self.assertFalse(self.apps.list())
        self.apps.add(inspect_file(target), env["id"], name="LINE")
        self.assertFalse(self.apps.discover(env))


class LineClient(Case):
    def setUp(self):
        super().setUp()
        self.env = self.initialized()
        self.envs.set_default(self.env["id"])
        self.prefix = self.store.paths.prefix(self.env["id"])
        self.entry = line_setup.launcher(self.prefix)
        self.client = self.entry.parent / line_setup.VERSION / "LINE.exe"
        self.dll = self.prefix / "drive_c/windows/system32/crypt32.dll"
        self.client.parent.mkdir(parents=True)
        pe(self.entry)
        pe(self.client)
        pe(self.dll, dll=True)
        for name, path in (("_CLIENT", self.client), ("_LAUNCHER", self.entry), ("_CRYPT32", self.dll)):
            verified = path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest()
            override = patch.object(line_setup, name, verified)
            override.start()
            self.addCleanup(override.stop)

    def test_a_client_warning_is_not_an_install_failure_or_a_trust_grant(self):
        setup = inspect_file(pe(self.folder / "LineInst.exe"))
        source = replace(line_setup.FULL, size=setup.identity[2], sha256=digest(setup))
        with patch.object(line_setup, "FULL", source):
            ready = line_setup.prepare(self.store, local=self.folder)
            job = self.wait(line_setup.start(self.jobs, ready))
            self.assertEqual(("done", 0, ""), (job["phase"], job["code"], job["error"]))
            self.assertEqual(line_setup.CLIENT_HINT, self.jobs.report(job["id"])["message"])
            self.assertTrue(diagnostics.line_issue(self.apps, setup))
            self.assertTrue(diagnostics.line_issue(self.apps, inspect_file(self.entry)))
            other = self.envs.create("無関係")
            self.assertFalse(diagnostics.line_issue(self.apps, setup, environment=other["id"]))
            self.assertFalse(self.apps.list())
            self.assertFalse(self.jobs.recent_failures())
            self.dll.write_bytes(b"new dll")
            self.assertEqual("", self.jobs.report(job["id"])["message"])

    def test_only_verified_files_at_the_expected_path_trigger_advice(self):
        self.assertTrue(line_setup.client_issue(self.prefix))
        self.assertTrue(diagnostics.line_issue(self.apps, inspect_file(self.client)))
        self.assertFalse(diagnostics.line_issue(self.apps, inspect_file(pe(self.folder / "LINE.exe"))))
        self.assertFalse(line_setup.client_issue(self.prefix, self.exe))
        newer = self.entry.parent / "27.0.0.0"
        newer.mkdir()
        pe(newer / "LINE.exe")
        self.assertFalse(line_setup.client_issue(self.prefix))
        self.assertTrue(line_setup.client_issue(self.prefix, self.client))
        self.assertFalse(line_setup.client_issue(self.prefix, newer / "LINE.exe"))
        self.assertFalse(line_setup.client_issue(self.prefix, self.entry))

    def test_digest_cache_does_not_mask_an_update_or_a_symlink(self):
        for path in (self.client, self.entry, self.dll):
            with self.subTest(path=path.name):
                self.assertTrue(line_setup.client_issue(self.prefix))
                content = path.read_bytes()
                path.write_bytes(content[:-1] + b"X")
                self.assertFalse(line_setup.client_issue(self.prefix))
                path.unlink()
                mirror = self.folder / path.name
                mirror.write_bytes(content)
                path.symlink_to(mirror)
                self.assertFalse(line_setup.client_issue(self.prefix))
                path.unlink()
                mirror.rename(path)
                self.assertTrue(line_setup.client_issue(self.prefix))

    def test_known_older_setup_attempt_does_not_recommend_a_reinstall(self):
        path = self.folder / "LineInst (1).exe"
        self.assertEqual(line_setup.CLIENT_HINT, diagnostics.explain(
            "", failed=True, prefix=self.prefix, path=path, code=255, fingerprint=line_setup.BOOTSTRAP_SHA256))
        self.assertNotIn("LINE", diagnostics.explain(
            "", failed=True, prefix=self.prefix, path=path, code=255, fingerprint="c" * 64))
        self.assertFalse(diagnostics.explain("", failed=False, prefix=self.prefix, path=self.exe, code=0))

    def test_service_end_is_checked_again_when_clicking_a_stale_button(self):
        self.assertTrue(line_setup.chrome_available(line_setup.CHROME_END - timedelta(seconds=1)))
        self.assertFalse(line_setup.chrome_available(line_setup.CHROME_END))
        with patch("winharbor.games._run") as run:
            with patch.object(line_setup, "chrome_available", return_value=True):
                games.site("line-chrome")
            run.assert_called_once_with(["/usr/bin/gio", "open", games.SITES["line-chrome"]])
            run.reset_mock()
            with patch.object(line_setup, "chrome_available", return_value=False), self.assertRaises(Problem):
                games.site("line-chrome")
            run.assert_not_called()
