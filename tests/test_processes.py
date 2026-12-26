"""Window selection and force stop must use the exact same launch identity."""

import os
import shutil
import signal
import subprocess
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import call, patch

from support import Case

from winharbor import processes
from winharbor.common import Problem, identifier, inspect_file


class ProcessTests(Case):
    def setUp(self):
        super().setUp()
        self.proc = self.root / "fake-proc"
        self.proc.mkdir()
        (self.proc / "exe").symlink_to(self.tools / "wine")
        self.image = processes._image_id(self.info)
        self.header = b"400000-401000 r--p 00000000 " + self.image + b"  /apps/Editor.EXE\n"
        (self.proc / "maps").write_bytes(self.header)
        self.prefix = self.home / "テスト環境"
        self.job = {"id": identifier(), "path": self.info.path}
        self.tag = processes.launch_tag(self.job["id"], self.info)
        (self.proc / "environ").write_bytes(
            b"WINHARBOR_JOB=" + self.tag.encode() + b"\0WINEPREFIX=" + os.fsencode(self.prefix) + b"\0")

    def test_frame_detection_does_not_require_an_icon_or_a_known_program(self):
        with (patch.dict(os.environ, DISPLAY=":99", WINHARBOR_DISABLE_ADAPTERS="0"),
              patch.object(Path, "is_file", return_value=True),
              patch("winharbor.icons.window_pixels", return_value=None) as pixels,
              patch.object(subprocess, "Popen") as start):
            with processes.program_windows(self.info, self.tag):
                self.assertEqual(start.call_args.args[0][1:],
                                 ["_program-auto", Path(self.info.path).name, "WINHARBOR_JOB=" + self.tag])
                start.return_value.stdin.write.assert_called_once_with(bytes(64 * 64 * 4))
            start.reset_mock()
            os.environ["WINHARBOR_DISABLE_ADAPTERS"] = "1"
            with processes.program_windows(self.info, self.tag):
                start.assert_not_called()
            pixels.return_value = b"\xff" * (64 * 64 * 4)
            with processes.program_windows(self.info, self.tag, native_frame=True):
                self.assertEqual(start.call_args.args[0][1], "_program-icons")

    def test_identity_is_bound_to_one_launch_prefix_and_image(self):
        self.assertTrue(processes._matches(self.proc, self.prefix, self.tag, {self.image}))
        for prefix, tag, images in [
            (self.prefix, processes.launch_tag(identifier(), self.info), {self.image}),
            (self.prefix / "other", self.tag, {self.image}),
            (self.prefix, self.tag, {self.image + b"0"}),
        ]:
            with self.subTest(prefix=prefix, tag=tag, images=images):
                self.assertFalse(processes._matches(self.proc, prefix, tag, images))

    def test_ambiguous_or_replaced_image_is_not_a_target(self):
        for mappings in [
            self.header + b"500000-501000 r--p 00000000 00:01 2  /apps/Another.exe\n",
            self.header.rstrip() + b" (deleted)\n",
            self.header.replace(b"00000000", b"00001000"),
            self.header.replace(b"r--p", b"---p"),
        ]:
            with self.subTest(mappings=mappings):
                (self.proc / "maps").write_bytes(mappings)
                self.assertFalse(processes._matches(self.proc, self.prefix, self.tag, {self.image}))

    def test_ordinary_actions_never_signal_even_without_a_window(self):
        with (patch.object(processes, "_targets", return_value={21: 6, 32: 7}),
              patch("subprocess.run") as run, patch("signal.pidfd_send_signal") as terminate):
            self.assertFalse(processes.present(self.job, self.prefix))
            self.assertFalse(processes.stop(self.job, self.prefix, force=False))
            run.assert_not_called()
            with patch.dict(os.environ, DISPLAY=":test"):
                run.return_value.returncode = 0
                self.assertTrue(processes.present(self.job, self.prefix))
                self.assertEqual("_present-window", run.call_args.args[0][1])
                self.assertEqual("21 32", run.call_args.kwargs["input"])
                run.return_value.returncode = 3
                with self.assertRaises(processes.PendingDialog):
                    processes.stop(self.job, self.prefix, force=False)
                run.side_effect = subprocess.TimeoutExpired("test helper", 4)
                self.assertFalse(processes.stop(self.job, self.prefix, force=False))
                self.assertEqual("_close-windows", run.call_args.args[0][1])
            terminate.assert_not_called()

    def test_hidden_check_is_read_only_and_requires_an_identified_launch(self):
        with (patch.object(processes, "_targets", return_value={12: 3, 14: 5}) as targets,
              patch.object(processes, "_window_request", return_value=True) as request,
              patch("signal.pidfd_send_signal") as send):
            self.assertTrue(processes.hidden(self.job, self.prefix))
            request.assert_called_once_with("_windows-hidden", {12: 3, 14: 5})
            targets.return_value = {}
            with self.assertRaisesRegex(Problem, "特定できません"):
                processes.hidden(self.job, self.prefix)
            self.assertEqual(1, request.call_count)
            send.assert_not_called()

    def test_lease_mode_not_program_name_determines_if_another_launch_can_start(self):
        env = self.envs.create("test")
        self.assertFalse(self.jobs.exclusive(env["id"]))
        with self.envs.lease(env["id"], shared=True):
            self.assertFalse(self.jobs.exclusive(env["id"]))
        with self.envs.lease(env["id"]):
            self.assertTrue(self.jobs.exclusive(env["id"]))
        self.assertFalse(self.jobs.exclusive(env["id"]))

    def test_other_office_suites_use_the_same_shared_document_safeguards(self):
        folder = self.prefix / "drive_c/Program Files (x86)/Document Suite 24/program"
        folder.mkdir(parents=True)
        host = folder / "soffice.bin"
        job = dict(self.job, path=str(folder / "SWriter.EXE"))
        self.assertEqual(host, processes.document_host(job, self.prefix))
        with patch("signal.pidfd_send_signal") as send, self.assertRaisesRegex(Problem, "Document Suite 24"):
            processes.stop(job, self.prefix, force=True)
        send.assert_not_called()
        self.assertIsNone(processes.document_host(job, self.prefix / "other"))

    def test_shared_documents_are_never_signal_targets_or_ordinary_executables(self):
        folder = self.prefix / "drive_c/Program Files/LibreOffice/program"
        folder.mkdir(parents=True)
        writer = folder / "swriter.exe"
        host = folder / "soffice.bin"
        shutil.copyfile(self.exe, writer)
        shutil.copyfile(self.exe, host)
        job = dict(self.job, path=str(writer))
        self.assertEqual(host, processes.document_host(job, self.prefix))
        self.assertIsNone(processes.document_host(dict(job, path=str(folder / "example.exe")), self.prefix))
        self.assertIsNone(processes.document_host(dict(job, path=str(self.home / "swriter.exe")), self.prefix))
        with self.assertRaises(Problem):
            inspect_file(host)
        launcher = inspect_file(writer)
        info = processes._host_image(host, launcher)
        image = processes._image_id(info)
        tag = processes.launch_tag(job["id"], launcher)
        (self.proc / "environ").write_bytes(
            b"WINHARBOR_JOB=" + tag.encode() + b"\0WINEPREFIX=" + os.fsencode(self.prefix) + b"\0")
        header = b"400000-401000 r--p 00000000 " + image + b"  /app/soffice.bin\n"
        (self.proc / "maps").write_bytes(header)
        self.assertTrue(processes._matches(self.proc, self.prefix, tag, {image}))
        self.assertFalse(processes._matches(self.proc, self.prefix, self.tag, {image}))
        (self.proc / "maps").write_bytes(header + self.header)
        self.assertFalse(processes._matches(self.proc, self.prefix, tag, {image}))
        with (patch.object(processes, "_targets", side_effect=[{1: 4}, {2: 5}, {1: 4}, {2: 5}]) as targets,
              patch.object(processes, "_window_request", return_value=True) as request,
              patch("signal.pidfd_send_signal") as signal_call):
            self.assertTrue(processes.present(job, self.prefix))
            self.assertTrue(processes.stop(job, self.prefix, force=False))
            self.assertEqual([call("_present-window", {2: 5}), call("_close-document", {2: 5})], request.call_args_list)
            self.assertEqual([launcher, info, launcher, info], [item.args[3] for item in targets.call_args_list])
            self.assertTrue(all(item.args[2] == tag for item in targets.call_args_list))
            with self.assertRaises(Problem):
                processes.stop(job, self.prefix, force=True)
            signal_call.assert_not_called()
        with (patch.object(processes, "_targets", side_effect=[{1: 3}, {2: 4, 3: 5}]),
              patch.object(processes, "_window_request") as request, self.assertRaises(Problem)):
            processes.stop(job, self.prefix, force=False)
        request.assert_not_called()
        host.unlink()
        host.symlink_to(self.exe)
        with self.assertRaises(Problem):
            processes._host_image(host, launcher)

    def test_browser_name_only_orders_already_identified_targets(self):
        with patch.object(Path, "read_bytes", side_effect=[b"CrRendererMain\n", b"CrBrowserMain\n"]):
            self.assertEqual(processes._browser_main({57: 9, 82: 12}), 12)
        with patch.object(Path, "read_bytes", return_value=b"CrBrowserMain\n"):
            self.assertIsNone(processes._browser_main({57: 9, 82: 12}))
        with patch.object(Path, "read_bytes", side_effect=ProcessLookupError):
            self.assertIsNone(processes._browser_main({57: 9, 82: 12}))

    def test_force_stops_browser_main_first_and_leaves_exited_renderers_alone(self):
        with (patch.object(processes, "_targets", return_value={21: 6, 32: 7, 48: 9}),
              patch.object(processes, "_browser_main", return_value=7),
              patch.object(processes, "_remaining", return_value=set()),
              patch("signal.pidfd_send_signal") as send):
            self.assertTrue(processes.stop(self.job, self.prefix, force=True))
            send.assert_called_once_with(7, signal.SIGTERM)

    def test_force_escalates_only_for_remaining_verified_handles(self):
        with (patch.object(processes, "_targets", return_value={21: 6, 32: 7, 48: 9}),
              patch.object(processes, "_browser_main", return_value=7),
              patch.object(processes, "_remaining", return_value={9}),
              patch("signal.pidfd_send_signal") as send):
            self.assertTrue(processes.stop(self.job, self.prefix, force=True))
            self.assertEqual(send.call_args_list, [call(7, signal.SIGTERM), call(9, signal.SIGKILL)])

    def test_wait_distinguishes_an_exited_process_from_a_live_one(self):
        with subprocess.Popen(["/usr/bin/true"]) as child:
            exited = os.pidfd_open(child.pid)
            self.addCleanup(os.close, exited)
            live = os.pidfd_open(os.getpid())
            self.addCleanup(os.close, live)
            self.assertEqual(child.wait(timeout=5), 0)
            self.assertEqual(processes._remaining([live, exited], .05), {live})

    def test_successors_follow_only_live_handles_and_rescan_after_each_generation(self):
        with ExitStack() as stack:
            def launch():
                child = stack.enter_context(subprocess.Popen(["/usr/bin/cat"], stdin=subprocess.PIPE))
                fd = os.pidfd_open(child.pid)
                stack.callback(os.close, fd)
                return child, fd

            def finish(child):
                child.stdin.close()
                self.assertEqual(child.wait(timeout=5), 0)

            stale, stale_fd = launch()
            first, first_fd = launch()
            second, second_fd = launch()
            last, last_fd = launch()
            finish(stale)
            groups = [{stale.pid: stale_fd, first.pid: first_fd, second.pid: second_fd}, {last.pid: last_fd}, {}]
            with (patch.object(processes, "_targets", side_effect=groups) as find,
                  patch("signal.pidfd_send_signal") as terminate):
                observer = processes.successors(self.prefix, self.job["id"], self.info)
                stack.callback(observer.close)
                for child, scans in ((first, 1), (second, 1), (last, 2)):
                    self.assertEqual(next(observer), child.pid)
                    self.assertEqual(find.call_count, scans)
                    finish(child)
                self.assertIsNone(next(observer, None))
                self.assertEqual(find.call_count, 3)
                self.assertTrue(all(item.args[1:] == (self.prefix, self.tag, self.info) for item in find.call_args_list))
                terminate.assert_not_called()

    def test_successor_update_cannot_override_a_concurrent_stop(self):
        key = self.job["id"]
        self.store.execute("INSERT INTO jobs(id,environment,env_name,title,path,kind,started,phase,pid) "
                           "VALUES (?,?,'test','test',?,'exe',0,'running',22)", key, identifier(), self.info.path)

        def replacements():
            yield 23
            with patch.object(self.jobs, "_supervised", return_value=True):
                row = self.jobs.wait(key, mode="parent", timeout=1)
            self.assertEqual((row["phase"], row["code"], row["pid"]), ("running", 0, 23))
            self.store.update_job(key, phase="app_stopping")
            yield 24
            self.fail("The worker kept following the launch after a force stop")

        with patch.object(processes, "successors", return_value=replacements()):
            self.jobs.follow_children(self.job, self.prefix, self.info, 0)
        row = self.store.get("jobs", key)
        self.assertEqual((row["phase"], row["pid"]), ("app_stopping", 23))

    def test_missing_target_ends_observation_but_rejects_window_actions(self):
        with patch.object(processes, "_targets", return_value={}), patch("signal.pidfd_send_signal") as terminate:
            self.assertEqual(list(processes.successors(self.prefix, self.job["id"], self.info)), [])
            with self.assertRaisesRegex(Problem, "特定できません"):
                processes.present(self.job, self.prefix)
            with self.assertRaisesRegex(Problem, "特定できません"):
                processes.stop(self.job, self.prefix, force=True)
            terminate.assert_not_called()

    def test_finished_job_cannot_activate_a_reused_pid(self):
        key = self.jobs.open(self.info)
        self.assertEqual("done", self.wait(key)["phase"])
        with patch.object(processes, "present") as present:
            with self.assertRaisesRegex(Problem, "実行中"):
                self.jobs.present(key)
            present.assert_not_called()
