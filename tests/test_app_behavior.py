"""App names must not grant generic launch, discovery or window capabilities."""

from contextlib import ExitStack
from unittest.mock import patch

from support import Case, msi, pe

from winharbor import launch
from winharbor.common import Problem, inspect_file
from winharbor.locations import profile_path
from winharbor.store import Store
from winharbor.wine import WineSession


class ApplicationBehavior(Case):
    def test_gui_handles_follow_executable_metadata(self):
        env = self.initialized()
        for name, x64, gui, indirect in (
            ("無名のエディタ.exe", True, True, True),
            ("Photo Tool.exe", False, True, True),
            ("sakura.exe", True, False, False),
            ("Installer.exe", True, True, False),
        ):
            with self.subTest(name=name):
                info = inspect_file(pe(self.folder / name, x64=x64, gui=gui))
                self.assertEqual(info.gui, gui)
                result = self.wait(self.jobs.submit(env, info))
                self.assertEqual("done", result["phase"])
                run, = [row for row in self.trace(env) if info.path in row["args"]]
                expected = [r"C:\windows\system32\start.exe", "/wait", "/d", ".", "/unix"] if indirect else []
                self.assertEqual(run["args"], [*expected, info.path])

    def test_profile_candidates_match_layout_and_never_execute_updates(self):
        env = self.initialized()
        root = profile_path(self.store.paths.prefix(env["id"])) / "AppData/Local"

        def put(relative):
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            return pe(path)

        expected = {
            str(put("Canvas/app-2.4.19/Canvas.exe")): "Canvas",
            str(put("Canvas/preview-1.2.4/Canvas.exe")): "Canvas Preview",
            str(put("作図/bin/作図Launcher.exe")): "作図",
            str(put("Viewer/Viewer.exe")): "Viewer",
        }
        for relative in ("Canvas/app-3.0/Update.exe", "Canvas/test/Canvas.exe", "Temp/Temp.exe",
                         "Canvas/bin/Helper.exe", "Canvas/app-abc/Canvas.exe", "Update/Update.exe"):
            put(relative)
        (root / "Canvas/app-9.0").symlink_to(root / "Canvas/app-2.4.19")
        (root / "Link").mkdir()
        (root / "Link/Link.exe").symlink_to(self.exe)
        previous = self.trace(env)
        items, warnings = self.apps.scan([env], menu_only=True)
        self.assertFalse(warnings)
        self.assertEqual({item.path: item.name for item in items}, expected)
        self.assertFalse(self.apps.list())
        self.assertEqual(self.trace(env), previous)

    def test_large_unrelated_cache_does_not_hide_other_installations(self):
        env = self.initialized()
        prefix = self.store.paths.prefix(env["id"])
        root = profile_path(prefix) / "AppData/Local"
        cache = root / "Cache"
        cache.mkdir(parents=True)
        for i in range(6):
            (cache / str(i)).touch()
        expected = {root / "NewApp/bin/NewApp.exe", prefix / "drive_c/Program Files/Other/Other.exe"}
        for path in expected:
            path.parent.mkdir(parents=True)
            pe(path)
        warnings = []
        with patch("winharbor.start_menu._MAX_LOCAL_FOLDER", 4):
            found = self.apps.recent_programs(env, 0, warnings=warnings)
        self.assertEqual({p.path for p in found}, set(map(str, expected)))
        self.assertEqual(len(warnings), 1)
        self.assertIn("検索できなかった", warnings[0])

    def test_upgrade_without_window_table_preserves_apps_and_defaults(self):
        before = self.apps.add(self.info, args=["--document"], share=True)
        self.store.execute("DROP TABLE app_controls")
        restored = Store().get("apps", before["id"])
        self.assertEqual(before, restored)
        self.assertFalse(restored["app_controls"])

    def test_controls_are_opt_in_per_registration_and_reset_on_move(self):
        env = self.initialized()
        first = self.apps.add(self.info, env["id"], app_controls=True)
        folder = self.folder / "other"
        folder.mkdir()
        other = self.apps.add(inspect_file(pe(folder / self.exe.name)), env["id"])
        self.assertTrue(self.apps.edit(first["id"], name="A")["app_controls"])
        self.assertFalse(other["app_controls"])
        session = self.envs.wine(env).session(self.store.paths.prefix(env["id"]), env["arch"])
        for app in self.apps.list():
            info = inspect_file(app["path"])
            row = {"app": app["id"], "kind": "exe", "id": "9" * 32}
            request = {"app": app, "args": [], "cwd": ""}
            with (ExitStack() as stack, patch.object(launch, "_prepare", return_value=(info, False, False)),
                  patch.object(launch.processes, "program_windows") as windows, patch.object(WineSession, "start"),
                  patch.object(launch.browser, "start"), patch.object(session, "_setup") as registry):
                launch.start(self.store, self.envs, env, row, request, session, 1, stack, lambda phase: None)
                self.assertEqual(windows.call_args.kwargs["native_frame"], app["id"] == first["id"])
                with (patch.object(launch, "resolve_program", return_value=True),
                      patch.object(launch, "prepare_window", return_value=False)):
                    launch.start(self.store, self.envs, env, row, request, session, 1, stack, lambda phase: None)
                    self.assertEqual(windows.call_args.kwargs["native_frame"], app["id"] == first["id"])
                registry.assert_not_called()
        self.assertFalse(self.apps.edit(first["id"], path=pe(self.folder / "next.exe"))["app_controls"])
        self.apps.edit(other["id"], app_controls=True)
        self.apps.remove(other["id"])
        self.assertFalse(self.store.query("SELECT * FROM app_controls"))

    def test_installer_cannot_be_given_window_override(self):
        for path in (msi(self.folder / "Example.msi"), pe(self.folder / "TestSetup.exe")):
            with self.assertRaises(Problem):
                self.apps.add(inspect_file(path), app_controls=True)
        self.assertFalse(self.apps.list())
