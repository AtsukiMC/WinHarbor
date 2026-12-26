import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import call, patch

from support import ARCHIVE, Case, msi, pe

from winharbor import diagnostics, drives
from winharbor.common import Problem, inspect_file, locked
from winharbor.jobs import MAX_LOG, _wait_for_exit
from winharbor.locations import Folders, profile_path
from winharbor.wine import Wine


class LaunchTests(Case):
    def test_exact_argv_cwd_and_filtered_environment(self):
        values = ["a b", "日本語", "$(touch INJECTION)", "; exit 5", 'x"y', ""]
        app = self.apps.add(self.info, cwd=self.home, args=values)
        result = self.wait(self.jobs.run(app, ["--end"]))
        self.assertEqual("done", result["phase"])
        env = self.store.get("environments", app["environment"])
        launches = [r for r in self.trace(env) if r["args"][0] == str(self.exe)]
        self.assertEqual(1, len(launches))
        run = launches[0]
        self.assertEqual([str(self.exe), *values, "--end"], run["args"])
        self.assertEqual(str(self.home), run["cwd"])
        self.assertEqual(str(self.store.paths.prefix(app["environment"])), run["prefix"])
        self.assertEqual("win64", run["arch"])
        self.assertEqual("winemenubuilder.exe=", run["override"])
        boot = next(r for r in self.trace(env) if r["args"][0].endswith("wineboot.exe"))
        self.assertEqual("winemenubuilder.exe=;mscoree,mshtml=", boot["override"])
        self.assertTrue(all("mscoree" not in r["override"] for r in self.trace(env)
                            if not r["args"][0].endswith("wineboot.exe")))
        self.assertEqual(str(self.tools / "wineserver"), run["server"])
        self.assertIsNone(run["secret"])
        self.assertFalse((self.home / "INJECTION").exists())

    def test_sakura_gets_gui_handles_without_changing_arguments_or_cwd(self):
        editor = inspect_file(pe(self.exe.parent / "SAKURA.EXE", x64=False, gui=True))
        values = [r"Z:\メモ 1.txt", "a&b"]
        app = self.apps.add(editor, cwd=self.home, args=values)
        result = self.wait(self.jobs.run(app))
        self.assertEqual("done", result["phase"])
        env = self.store.get("environments", app["environment"])
        run, = [item for item in self.trace(env) if editor.path in item["args"]]
        self.assertEqual([r"C:\windows\system32\start.exe", "/wait", "/d", ".", "/unix",
                          editor.path, *values], run["args"])
        self.assertEqual(str(self.home), run["cwd"])

    def test_renamed_installers_use_resource_hints_before_sampling_msix_markers(self):
        file = pe(self.folder / "My Download.exe")
        with file.open("ab") as stream:
            stream.write(b"--msix-path")
        with patch.object(diagnostics, "description", return_value="Sample Setup"):
            self.assertEqual("msix-installer", diagnostics.kind(inspect_file(file)))
            with file.open("ab") as stream:
                stream.write(b" ClaudeSetup.log api.anthropic.com/api/desktop")
            self.assertEqual("claude", diagnostics.kind(inspect_file(file)))
        ordinary = inspect_file(file.rename(self.folder / "ClaudeViewer.exe"))
        with patch.object(diagnostics, "_sample") as sample:
            self.assertEqual("exe", diagnostics.kind(ordinary))
            sample.assert_not_called()

    def test_x11_clipboard_sync_is_limited_to_wine_11_0_explorer(self):
        for version, display in (("9.0", ":1"), ("11.0", ""), ("11.0", ":1"), ("11.20", ":1")):
            with self.subTest(version=version, display=display), patch.dict(
                    os.environ, DISPLAY=display, WINEDEBUG="+clipboard"):
                wine = Wine("/wine", "/wineserver", version)
                session = wine.session(self.folder, "win64")
                expected = "fixme-all"
                if version == "11.0" and display:
                    expected += ",explorer.exe:trace+synchronous"
                self.assertEqual(session.env["WINEDEBUG"], expected)
                self.assertEqual(os.environ["WINEDEBUG"], "+clipboard")

    def test_documents_cannot_be_passed_to_setups_even_in_original_mode(self):
        setup = self.apps.add(inspect_file(pe(self.folder / "EditorSetup.exe")))
        sample = self.home / "選んだ文書.txt"
        sample.touch()
        with self.assertRaisesRegex(Problem, "インストーラー"):
            self.jobs.run(setup, files=[sample])
        result = subprocess.run([ARCHIVE, "run", setup["id"], "--original", "--file", sample],
                                check=False, capture_output=True, text=True, timeout=10)
        self.assertEqual(1, result.returncode)
        self.assertIn("インストーラー", result.stderr)
        self.assertNotIn(sample.name, result.stderr)
        self.assertEqual([], self.jobs.list())
        # Installer command-line options are independent from document selection.
        self.assertEqual("done", self.wait(self.jobs.run(setup, ["/quiet"]))["phase"])

    def test_dependency_cli_fails_for_confirmed_rollback_and_preserves_parent_code(self):
        env = self.envs.standard(create=True)
        result = subprocess.run(
            [ARCHIVE, "--json", "deps", "install", env["id"], self.exe, "--name", "試験用", "--wait-env",
             "--", "dotnet-rollback"], check=False, capture_output=True, text=True, timeout=15)
        self.assertEqual(1, result.returncode, result.stderr)
        job = json.loads(result.stdout)
        self.assertEqual(("failed", 0), (job["phase"], job["code"]))
        self.assertIn("Wine Mono", job["error"])

    def test_msi_absolute_windows_path_and_parameters(self):
        info = inspect_file(msi(self.folder / "インストーラー Setup.msi"))
        result = self.wait(self.jobs.open(info, extra=["/qn", "PROPERTY=A B"]))
        env = self.store.get("environments", result["environment"])
        inputs = [r["args"] for r in self.trace(env) if "msiexec" in r["args"][0]]
        self.assertEqual([[r"C:\windows\system32\msiexec.exe", "/i",
                           "Z:" + info.path.replace("/", "\\"), "/qn", "PROPERTY=A B"]], inputs)

    def test_msi_prevents_wrong_z_drive(self):
        env = self.initialized()
        z = self.store.paths.prefix(env["id"]) / "dosdevices/z:"
        z.unlink()
        z.symlink_to(self.home)
        info = inspect_file(msi(self.folder / "another.msi"))
        result = self.wait(self.jobs.open(info, environment=env["id"]))
        self.assertIn("Z:", result["error"])

    def test_msi_uses_the_same_drive_as_documents_without_access_to_z(self):
        env = self.initialized()
        prefix = self.envs.prefix(env)
        folders = Folders(self.envs)
        folders.home_drive(env["id"], connect=True)
        (prefix / "dosdevices/z:").unlink()
        home = inspect_file(msi(self.home / "共有ファイル.msi"))
        pinned = inspect_file(msi(self.folder / "更新 1.msi"))
        folders.pin(env["id"], drives.selection(self.store, self.folder))
        for info in (home, pinned):
            result = self.wait(self.jobs.open(info, environment=env["id"]))
            self.assertEqual("done", result["phase"], result["error"])
        runs = [r["args"][2] for r in self.trace(env) if "msiexec" in r["args"][0]]
        self.assertEqual([r"H:\共有ファイル.msi", r"P:\更新 1.msi"], runs)
        self.assertFalse(os.path.lexists(prefix / "dosdevices/z:"))

    def test_msi_rejects_a_redirected_drive_even_for_the_same_filename(self):
        env = self.initialized()
        prefix = self.envs.prefix(env)
        package = inspect_file(msi(self.folder / "package.msi"))
        msi(self.home / "package.msi")
        (prefix / "dosdevices/p:").symlink_to(self.home)
        session = self.envs.wine(env).session(prefix, env["arch"])
        with self.assertRaises(Problem):
            session.command(package, [], pins=[(self.folder, "P:\\")])

    def test_stale_reader_does_not_overwrite_a_completed_job(self):
        job = self.jobs.open(self.info, extra=["hold"])
        stale = self.jobs.wait(job, timeout=10)
        try:
            self.assertIsNone(stale["ended"])
        finally:
            self.envs.stop(stale["environment"])
        completed = self.wait(job)
        self.assertEqual("done", completed["phase"])
        self.assertEqual(completed, self.jobs._refresh(stale))
        self.assertEqual(completed, self.jobs.get(job))

    def wait_phase(self, key, phase):
        deadline = time.monotonic() + 8
        while (row := self.jobs.get(key))["phase"] != phase:
            if row["ended"] is not None or time.monotonic() >= deadline:
                self.fail(f"Expected {phase}, got {row['phase']}: {row['error']}")
            time.sleep(0.05)

    def resolve_log(self, prefix):
        log = profile_path(prefix) / "AppData/Roaming/Blackmagic Design/DaVinci Resolve/Support/logs/ResolveDebug.txt"
        log.parent.mkdir(parents=True, exist_ok=True)
        return log

    def test_resolve_shutdown_hint_ignores_old_or_redirected_logs_and_special_files(self):
        log = self.resolve_log(self.folder)
        log.write_bytes(b"Main thread exited successfully")
        self.assertTrue(diagnostics.resolve_closing(self.folder, 0))
        self.assertFalse(diagnostics.resolve_closing(self.folder, log.stat().st_mtime + 10))
        log.write_bytes(b"Accepted close event on main window\r\nRunning DaVinci Resolve v21")
        self.assertFalse(diagnostics.resolve_closing(self.folder, 0))
        log.write_bytes(b"Main thread exited successfully")
        target = log.rename(self.folder / "outside")
        log.symlink_to(target)
        self.assertFalse(diagnostics.resolve_closing(self.folder, 0))
        log.unlink()
        os.mkfifo(log)
        self.assertFalse(diagnostics.resolve_closing(self.folder, 0))

    def test_closing_uses_job_state_and_ignores_other_products_logs(self):
        env = self.envs.create("test")
        job = {"environment": env["id"], "path": self.info.path, "started": 0, "phase": "running"}
        log = self.resolve_log(self.store.paths.prefix(env["id"]))
        log.write_bytes(b"Accepted close event on main window")
        self.assertFalse(self.jobs.closing(job))
        for phase in ("draining", "app_stopping", "app_stopped"):
            self.assertTrue(self.jobs.closing(dict(job, phase=phase)))

    def test_resolve_closing_waits_without_holding_startup_gate(self):
        env = self.initialized()
        prefix = self.envs.prefix(env)
        folder = self.folder / "Blackmagic Design/DaVinci Resolve"
        folder.mkdir(parents=True)
        info = inspect_file(pe(folder / "Resolve.exe"))
        first = self.jobs.submit(env, info, extra=["wait-for-stop"])
        try:
            self.wait_phase(first, "running")
            # A setup requests an exclusive lease, just like CUDA-enabled Resolve.
            busy = self.wait(self.jobs.submit(env, self.info, discord_setup=True))
            self.assertIn("使用中", busy["error"])
            self.resolve_log(prefix).write_bytes(b"Accepted close event on main window")
            second = self.jobs.submit(env, self.info, discord_setup=True)
            self.wait_phase(second, "waiting_exit")
            self.assertIsNone(self.jobs.get(second)["pid"])
            with (self.envs.gate(env["id"]), self.assertRaises(BlockingIOError),
                  self.envs.lease(env["id"])):
                self.fail("The previous app still owns its lease")
        finally:
            (prefix / "busy").unlink(missing_ok=True)
            self.wait(first)
        self.assertEqual("done", self.wait(second)["phase"])
        self.assertEqual(1, sum(row["args"][0] == self.info.path for row in self.trace(env)))

    def test_stop_cancels_a_launch_waiting_for_wineserver(self):
        env = self.initialized()
        first = self.jobs.submit(env, self.info, extra=["hold"])
        try:
            self.wait_phase(first, "draining")
            second = self.jobs.submit(env, self.info, discord_setup=True)
            self.wait_phase(second, "waiting_exit")
            with self.assertRaisesRegex(Problem, "終了していません"):
                _wait_for_exit(self.store, second, [first], timeout=0)
            self.envs.stop(env["id"])
            result = self.wait(second)
            self.assertEqual(("stopped", None), (result["phase"], result["pid"]))
        finally:
            (self.envs.prefix(env) / "busy").unlink(missing_ok=True)
            self.wait(first)

    def test_retry_stops_when_the_previous_worker_disappears(self):
        previous = self.wait(self.jobs.open(self.info))
        self.store.execute("UPDATE jobs SET ended=NULL, phase='draining' WHERE id=?", previous["id"])
        current = self.wait(self.jobs.open(self.info))
        with self.assertRaisesRegex(Problem, "開き直しを中止"):
            _wait_for_exit(self.store, current["id"], [previous["id"]], timeout=1)
        self.assertEqual("lost", self.jobs.get(previous["id"])["phase"])

    def test_failed_or_stopped_app_is_not_automatically_reopened(self):
        previous = self.wait(self.jobs.open(self.info, extra=["fail"]))
        current = self.wait(self.jobs.open(self.info))
        for phase in ("failed", "app_stopped", "stopped"):
            self.store.execute("UPDATE jobs SET phase=? WHERE id=?", phase, previous["id"])
            self.assertEqual(phase, self.jobs.get(previous["id"])["phase"])
            with self.subTest(phase=phase), self.assertRaisesRegex(Problem, "開き直しを中止"):
                _wait_for_exit(self.store, current["id"], [previous["id"]], timeout=1)

    def test_child_lease_blocks_edit_then_releases(self):
        app = self.apps.add(self.info)
        job = self.jobs.run(app, ["hold"])
        try:
            self.assertEqual("draining", self.jobs.wait(job, timeout=10)["phase"])
            self.assertEqual([job], [r["id"] for r in self.jobs.list(active=True)])
            with self.assertRaisesRegex(Problem, "使用中"):
                self.envs.configure(app["environment"], name="busy")
        finally:
            self.envs.stop(app["environment"])
        self.assertEqual("done", self.wait(job)["phase"])
        self.envs.configure(app["environment"], name="idle")

    def test_explicit_stop_distinct_from_application_error(self):
        app = self.apps.add(self.info)
        key = self.jobs.run(app, ["wait-for-stop"])
        busy = self.store.paths.prefix(app["environment"]) / "busy"
        try:
            deadline = time.monotonic() + 10
            while not busy.exists():
                if time.monotonic() >= deadline:
                    self.fail("test app did not start")
                time.sleep(0.05)
            self.envs.stop(app["environment"])
            result = self.wait(key)
            self.assertEqual(("stopped", 1, ""), (result["phase"], result["code"], result["error"]))
        finally:
            busy.unlink(missing_ok=True)

    def font_import(self, env):
        calls = [r for r in self.trace(env) if r["args"][0].endswith("reg.exe")]
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["args"][1], "import")
        self.assertFalse(list((self.store.paths.prefix(env["id"]) / "drive_c").glob("*.reg")))
        lines = calls[0]["registry"].splitlines()
        self.assertEqual(lines[0], "Windows Registry Editor Version 5.00")
        self.assertEqual(lines[2], r"[HKEY_CURRENT_USER\Software\Wine\Fonts\Replacements]")
        replacements = {}
        for line in lines[3:]:
            if not line:
                break
            name, _, hex_data = line.partition("=hex(7):")
            data = bytes.fromhex(hex_data.replace(",", "")).decode("utf-16le")
            self.assertTrue(data.endswith("\0\0"))
            replacements[name.strip('"')] = data[:-2].split("\0")
        return replacements, lines[3 + len(replacements):]

    def test_new_prefix_font_fallbacks_preserved_on_reconfiguration(self):
        with patch.dict(os.environ, LC_ALL="ja_JP.UTF-8"):
            env = self.initialized()
            changed = self.envs.configure(env["id"], windows="win11")
            self.assertEqual("done", self.wait(self.jobs.submit(changed))["phase"])
        replacements, notepad = self.font_import(env)
        self.assertEqual(["MS Gothic", "MS PGothic", "MS UI Gothic", "Arial"], list(replacements)[:4])
        self.assertEqual(len(replacements), 20)
        self.assertTrue(all("IPAGothic" in values for values in replacements.values()))
        self.assertIn("IPAMincho", replacements["ＭＳ 明朝"])
        self.assertIn("IPAPMincho", replacements["MS PMincho"])
        self.assertIn("Noto Sans Mono CJK JP", replacements["Consolas"])
        self.assertIn("Noto Sans CJK JP", replacements["Yu Gothic UI"])
        self.assertEqual(notepad, ["", r"[HKEY_CURRENT_USER\Software\Microsoft\Notepad]", '"lfFaceName"="MS Gothic"'])

    def test_non_japanese_locale_keeps_default_notepad_and_arial(self):
        env = self.initialized()
        replacements, extras = self.font_import(env)
        self.assertEqual(["MS Gothic", "MS PGothic", "MS UI Gothic"], list(replacements))
        self.assertFalse(extras)

    def test_parallel_processes_initialize_once(self):
        env = self.envs.create("一斉起動")
        args = [ARCHIVE, "--json", "open", self.exe, "-e", env["id"], "--wait-env"]
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: subprocess.run(
                args, check=False, capture_output=True, timeout=25, text=True), range(4)))
        for result in results:
            self.assertEqual(0, result.returncode, result.stderr + result.stdout)
            self.assertEqual("done", json.loads(result.stdout)["phase"])
        trace = self.trace(env)
        self.assertEqual(1, len([r for r in trace if r["args"][0].endswith("wineboot.exe")]))
        self.assertEqual(4, len([r for r in trace if r["args"][0] == str(self.exe)]))

    def test_desktop_trusted_path_from_cli_is_gui_free(self):
        app = self.apps.add(self.info)
        self.apps.edit(app["id"], trust=True)
        result = subprocess.run([ARCHIVE, "desktop", self.exe], check=False, capture_output=True, timeout=20, text=True)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("done", self.wait(self.jobs.list()[0]["id"])["phase"])
        self.exe.write_bytes(self.exe.read_bytes() + b"changed")
        result = subprocess.run([ARCHIVE, "desktop", self.exe], check=False, capture_output=True, timeout=20)
        self.assertNotEqual(0, result.returncode)
        self.assertEqual(1, len(self.jobs.list()))

    def test_menu_activation_uses_exact_running_app_and_respects_exit_races(self):
        app = self.apps.add(self.info)
        match = {"id": "current", "kind": "exe", "phase": "running", "path": app["path"], "app": app["id"]}
        active = [dict(match, phase="draining"), dict(match, app="other"),
                  dict(match, path="other.exe"), dict(match, kind="msi"), match, dict(match, id="older")]
        with patch.object(self.jobs, "list", return_value=active) as jobs, patch.object(self.jobs, "present") as show:
            show.return_value = True
            self.assertTrue(self.jobs.present_existing(app))
            jobs.assert_called_once_with(active=True, environment=app["environment"])
            show.assert_called_once_with("current")
            show.return_value = False
            self.assertFalse(self.jobs.present_existing(app))
            show.side_effect = Problem("Cannot identify this window")
            with patch.object(self.jobs, "get", return_value=match), self.assertRaises(Problem):
                self.jobs.present_existing(app)
            with patch.object(self.jobs, "get", return_value=dict(match, phase="done")):
                self.assertFalse(self.jobs.present_existing(app))
            show.reset_mock()
            jobs.return_value = active[:4]
            self.assertFalse(self.jobs.present_existing(app))
            show.assert_not_called()

    def test_menu_reuses_older_window_when_latest_launch_is_closing_or_headless(self):
        app = self.apps.add(self.info)
        match = {"kind": "exe", "phase": "running", "path": app["path"], "app": app["id"]}
        launches = [dict(match, id=key) for key in ("closing", "headless", "visible", "another")]
        with (patch.object(self.jobs, "list", return_value=launches),
              patch.object(self.jobs, "get", return_value={"phase": "draining"}),
              patch.object(self.jobs, "present", side_effect=[Problem("closed"), False, True]) as show):
            self.assertTrue(self.jobs.present_existing(app))
            self.assertEqual(show.call_args_list, [call("closing"), call("headless"), call("visible")])

    def test_reject_missing_wine_without_creating_prefix(self):
        os.environ["PATH"] = ""
        result = self.wait(self.jobs.open(self.info))
        self.assertEqual("failed", result["phase"])
        self.assertIn("Wine または wineserver", result["error"])
        self.assertFalse(self.store.paths.prefix(result["environment"]).exists())

    def test_failed_initializer_retains_files_and_retry(self):
        bad = self.home / "badboot"
        bad.touch()
        first = self.wait(self.jobs.open(self.info))
        self.assertIn("17", first["error"])
        env = self.store.get("environments", first["environment"])
        self.assertEqual("failed", env["phase"])
        keep = self.store.paths.prefix(env["id"]) / "keep"
        keep.write_text("keep me")
        bad.unlink()
        next_job = self.wait(self.jobs.open(self.info))
        self.assertEqual("done", next_job["phase"])
        self.assertEqual("keep me", keep.read_text())

    def test_new_version_requires_explicit_acceptance(self):
        env = self.initialized()
        (self.home / "version").write_text("10.0")
        rejected = self.wait(self.jobs.submit(env))
        self.assertIn("更新を承認", rejected["error"])
        updated = self.envs.configure(env["id"], accept_update=True)
        self.assertEqual("done", self.wait(self.jobs.submit(updated))["phase"])
        self.assertIn("10.0", self.envs.list()[0]["version"])

    def test_acceptance_is_specific_to_the_detected_version_and_revokes_trust(self):
        env = self.initialized()
        app = self.apps.add(self.info, env["id"])
        self.apps.edit(app["id"], trust=True)
        (self.home / "version").write_text("10.0")
        updated = self.envs.configure(env["id"], accept_update=True)
        self.assertEqual("", self.store.get("apps", app["id"])["trusted"])
        (self.home / "version").write_text("11.0")
        self.assertIn("更新を承認", self.wait(self.jobs.submit(updated))["error"])

    def test_runtime_registration_and_reference_integrity(self):
        runtime = self.envs.register("カスタム", self.tools / "wine")
        env = self.envs.create("runtime test", runtime=runtime["id"])
        with self.assertRaises(Problem):
            self.envs.unregister(runtime["id"])
        self.envs.archive(env["id"])
        with self.assertRaises(Problem):
            self.envs.unregister(runtime["id"])
        self.envs.purge(env["id"], env["id"])
        self.envs.unregister(runtime["id"])
        self.assertTrue((self.tools / "wine").is_file())
        with self.assertRaises(Problem):
            self.envs.unregister("system")
        (self.home / "mismatch").touch()
        with self.assertRaisesRegex(Problem, "一致しません"):
            self.envs.register("incompatible", self.tools / "wine")

    def test_external_server_guard_without_local_worker(self):
        env = self.initialized()
        busy = self.store.paths.prefix(env["id"]) / "busy"
        busy.touch()
        with self.assertRaisesRegex(Problem, "使用中"):
            self.envs.archive(env["id"])
        busy.unlink()
        self.envs.archive(env["id"])

    def test_stale_supervisor_is_not_a_success(self):
        job = self.wait(self.jobs.open(self.info))
        self.store.execute("UPDATE jobs SET ended=NULL,phase='running',pid=? WHERE id=?", os.getpid(), job["id"])
        self.assertEqual("lost", self.jobs.get(job["id"])["phase"])
        self.assertEqual([], self.jobs.list(active=True))

    def test_diagnose_by_id_refreshes_lost_job_even_if_log_was_removed(self):
        job = self.wait(self.jobs.open(self.info))
        key = job["id"]
        # A warning in an incomplete log is not a diagnosis of the exit.
        self.store.paths.log(key).write_text("no suitable device")
        for removed in (False, True):
            with self.subTest(removed=removed):
                self.store.execute("UPDATE jobs SET ended=NULL,phase='running',code=NULL,error='' WHERE id=?", key)
                if removed:
                    self.store.paths.log(key).unlink()
                report = self.jobs.report(key)
                self.assertEqual("lost", report["phase"])
                self.assertIn("監視", report["message"])
                self.assertEqual(bool(report["output"]), not removed)
                self.assertEqual([], self.jobs.list(active=True))

    def test_rollback_is_visible_while_another_app_keeps_the_session_busy(self):
        app = self.apps.add(self.info)
        other = self.jobs.run(app, ["hold"])
        setup = inspect_file(pe(self.folder / "ExampleSetup.exe"))
        try:
            self.assertEqual("draining", self.jobs.wait(other, timeout=10)["phase"])
            key = self.jobs.open(setup, environment=app["environment"], extra=["dotnet-rollback"])
            parent = self.jobs.wait(key, timeout=10)
            self.assertEqual(("draining", 0), (parent["phase"], parent["code"]))
            self.assertTrue(parent["error"])
            self.assertEqual(self.jobs.recent_failures(), {
                (parent["app"], setup.path, app["environment"]): (key, 0),
            })
        finally:
            self.envs.stop(app["environment"])
        self.assertEqual("failed", self.wait(key)["phase"])
        self.assertEqual("done", self.wait(other)["phase"])

    def test_session_completion_requires_released_worker_lock_but_not_other_readers(self):
        key = self.jobs.open(self.info)
        final = self.wait(key)
        path = self.store.paths.log(key)
        with locked(path, create=False):
            with self.assertRaisesRegex(Problem, "待機期限"):
                self.jobs.wait(key, mode="session", timeout=0)
            self.assertEqual(final, self.jobs.wait(key, mode="parent", timeout=0))
        with locked(path, shared=True, create=False):
            self.assertEqual(final, self.jobs.wait(key, mode="session", timeout=0))

    def test_nonzero_and_untrusted_log_bytes(self):
        job = self.wait(self.jobs.open(self.info, extra=["fail"]))
        self.assertEqual(9, job["code"])
        self.assertEqual("failed", job["phase"])
        data = self.jobs.log(job["id"])
        self.assertIn("error", data)
        self.assertNotIn("\x1b", data)
        self.assertNotIn("\0", data)

    def test_log_cap_drains_chatty_process(self):
        job = self.wait(self.jobs.open(self.info, extra=["flood"]))
        self.assertEqual(0, job["code"])
        self.assertLess(self.store.paths.log(job["id"]).stat().st_size, MAX_LOG + 2048)
        self.assertIn("上限", self.jobs.log(job["id"]))

    def test_worker_rechecks_file_after_waiting_for_init(self):
        env = self.envs.create("waiting")
        with self.envs.gate(env["id"]):
            key = self.jobs.open(self.info, environment=env["id"])
            self.exe.write_bytes(self.exe.read_bytes() + b"changed")
        self.assertIn("変更", self.wait(key)["error"])
        self.assertFalse(any(r["args"][0] == str(self.exe) for r in self.trace(env)))

    def test_damaged_registry_not_overwritten(self):
        env = self.initialized()
        registry = self.store.paths.prefix(env["id"]) / "system.reg"
        registry.write_text("broken")
        result = self.wait(self.jobs.submit(env))
        self.assertEqual("failed", result["phase"])
        self.assertEqual("broken", registry.read_text())
