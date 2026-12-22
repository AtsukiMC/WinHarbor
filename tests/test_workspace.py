"""Default routing, catalog upgrades, launch profiles and recovery from real installer log shapes."""

import shutil
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from support import ARCHIVE, Case, msi, pe

from winharbor import components, diagnostics
from winharbor.common import Problem, inspect_file
from winharbor.store import SCHEMA, Store


class StandardEnvironment(Case):
    def test_initialized_catalog_can_be_opened_while_other_connections_hold_transactions(self):
        env = self.envs.create("確認中")
        for write in (False, True):
            with self.subTest(write=write), self.store.transaction(write=write) as db:
                db.execute("SELECT id FROM environments").fetchall()
                result = subprocess.run([ARCHIVE, "--json", "env", "list"], check=True,
                                        capture_output=True, text=True, timeout=4)
                self.assertIn(env["id"], result.stdout)

    def test_concurrent_first_launch_uses_one_environment(self):
        files = [inspect_file(pe(self.folder / f"アプリ {i}.exe", x64=i % 2 == 0)) for i in range(8)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            registered = list(pool.map(self.apps.add, files))
        target = self.envs.defaults()
        self.assertEqual(1, len(self.envs.list()))
        self.assertEqual(("Windows", "win64", "win11", "shared"),
                         tuple(target[k] for k in ("name", "arch", "windows", "mode")))
        self.assertEqual({target["id"]}, {a["environment"] for a in registered})
        self.assertEqual(target["id"], self.apps.suggest(self.info)[0]["id"])

    def test_existing_catalog_and_conflicting_windows_name(self):
        legacy = self.envs.create("Windows")
        before = self.apps.add(self.info, legacy["id"], args=["--文書", "a b"], share=True)
        with sqlite3.connect(self.store.filename) as db:
            for table in ("game_mode", "preferences", "games"):
                db.execute("DROP TABLE " + table)
            self.assertIn("PRAGMA user_version = 1", SCHEMA)
        store = Store()
        self.assertEqual(before, store.get("apps", before["id"]))
        new = self.apps.add(inspect_file(pe(self.home / self.exe.name)))
        self.assertNotEqual(new["environment"], before["environment"])
        self.assertEqual("Windows (2)", self.envs.defaults()["name"])
        self.assertEqual(legacy, self.apps.suggest(inspect_file(pe(self.folder / "helper.exe")))[0])
        self.assertEqual(before, self.apps.suggest(self.info)[1])
        self.assertEqual("win10", self.store.get("environments", legacy["id"])["windows"])

    def test_auto_prefers_registered_local_runtime_but_keeps_existing_choice(self):
        with patch.object(components, "entry", return_value=self.tools / "wine"):
            managed = components.register_wine(self.store)
            self.assertEqual(managed["id"], self.envs.standard(create=True)["runtime"])
            old = self.envs.create("旧設定")
            self.envs.set_default(old["id"])
            self.assertEqual(old, self.envs.standard(create=True))
            with self.assertRaises(Problem):
                self.envs.standard(create=True, runtime=managed["id"])

    @patch.dict(components.CATALOG, wine=components.WINEHQ)
    def test_unregistered_wine_can_be_verified_and_registered_without_downloading(self):
        loader = components.entry(self.store, "wine")
        (self.store.paths.data / "components").mkdir(mode=0o700)
        shutil.copytree(self.tools, loader.parent)
        (self.home / "version").write_text("11.0")
        managed = components.register_wine(self.store)
        self.assertEqual(components.registered_wine(self.store), managed["id"])
        self.envs.unregister(managed["id"])
        self.assertTrue(components.installed(self.store, "wine"))
        self.assertIsNone(components.registered_wine(self.store))
        with (patch.object(components, "check_platform"),
              patch.object(components, "fetch", side_effect=AssertionError("unexpected download"))):
            components.install(self.store, "wine", require_existing=True)
        new = components.registered_wine(self.store)
        self.assertNotEqual(managed["id"], new)
        self.assertEqual(new, self.envs.standard(create=True)["runtime"])
        loader.with_name("wineserver").unlink()
        self.assertIsNone(components.registered_wine(self.store))

    def test_missing_cached_wine_never_starts_an_unannounced_download(self):
        with (patch.object(components, "check_platform"),
              patch.object(components, "fetch", side_effect=AssertionError("unexpected download")),
              self.assertRaisesRegex(Problem, "保存済み")):
            components.install(self.store, "wine", require_existing=True)

    @patch.dict(components.CATALOG, wine=components.WINEHQ)
    def test_wine_setup_without_i386_explains_what_is_missing(self):
        ubuntu = {"ID": "ubuntu", "VERSION_ID": "24.04"}
        with (patch.object(components.platform, "machine", return_value="x86_64"),
              patch.object(components.platform, "freedesktop_os_release", return_value=ubuntu),
              patch.object(Path, "is_file", lambda path: path != Path("/lib/ld-linux.so.2")),
              self.assertRaisesRegex(Problem, "libc6:i386")):
            components.check_platform("wine")

    def test_explicit_choices_and_archive(self):
        first = self.apps.add(self.info)
        separate = self.apps.add(inspect_file(pe(self.home / "別.exe")), fresh=True)
        self.assertNotEqual(first["environment"], separate["environment"])
        self.envs.set_default(separate["environment"])
        self.assertEqual(first, self.apps.suggest(self.info)[1])
        self.assertEqual(separate["environment"], self.apps.add(inspect_file(msi(self.folder / "a.msi")))["environment"])
        self.envs.archive(separate["environment"])
        self.assertEqual("auto", self.envs.defaults()["mode"])
        self.assertEqual(first, self.store.get("apps", first["id"]))
        with self.assertRaises(Problem):
            self.envs.set_default(separate["environment"])

    def test_no_32bit_only_default_or_foreign_c_drive(self):
        env = self.envs.create("x86", arch="win32")
        with self.assertRaises(Problem):
            self.envs.set_default(env["id"])
        target = self.envs.standard(create=True)
        folder = self.store.paths.prefix(env["id"]) / "drive_c"
        folder.mkdir(parents=True)
        info = inspect_file(pe(folder / "some.exe", x64=False))
        self.assertEqual(env, self.apps.suggest(info)[0])
        with self.assertRaises(Problem):
            self.apps.add(info, target["id"])

    def test_separate_mode_archive_and_reset(self):
        self.envs.set_default(separate=True)
        with self.assertRaises(Problem):
            self.envs.standard(create=True)
        self.assertEqual("separate", self.envs.defaults()["mode"])
        self.apps.add(self.info)
        self.assertIsNone(self.envs.standard())
        self.envs.set_default()
        self.assertEqual("auto", self.envs.defaults()["mode"])
        self.assertNotEqual(self.apps.list()[0]["environment"], self.envs.standard(create=True)["id"])

    def test_simultaneous_x86_and_x64_runs_only_initialize_one_shared_prefix(self):
        helper = inspect_file(pe(self.home / "別アプリ.exe", x64=False))
        with ThreadPoolExecutor(max_workers=2) as executor:
            ids = list(executor.map(self.jobs.open, (self.info, helper)))
        jobs = [self.wait(job) for job in ids]
        self.assertEqual(["done", "done"], [job["phase"] for job in jobs])
        self.assertEqual(1, len({job["environment"] for job in jobs}))
        self.assertEqual(1, sum("環境を初期化中" in self.jobs.log(j) for j in ids))

    def test_game_flag_persisted_until_disabled_and_invalid_settings_roll_back(self):
        app = self.apps.add(self.info, game=True)
        self.assertTrue(self.store.get("apps", app["id"])["game"])
        self.assertTrue(self.apps.list()[0]["game"])
        self.assertTrue(self.apps.edit(app["id"], name="ゲーム")["game"])
        with self.assertRaises(Problem):
            self.apps.edit(app["id"], path=str(msi(self.home / "setup.msi")))
        self.assertEqual(str(self.exe), self.store.get("apps", "ゲーム")["path"])
        self.assertFalse(self.apps.edit(app["id"], game=False)["game"])
        self.assertFalse(self.store.query("SELECT * FROM game_mode"))

    def test_game_failure_cannot_disable_subsequent_standard_launch(self):
        app = self.apps.add(self.info, game=True)
        failure = self.wait(self.jobs.run(app))
        self.assertEqual("failed", failure["phase"])
        self.assertIn("ゲーム用", failure["error"])
        self.assertEqual("done", self.wait(self.jobs.run(app, game=False))["phase"])
        self.assertTrue(self.store.get("apps", app["id"])["game"])

    def test_builtin_cannot_be_a_link_and_is_not_registered(self):
        env = self.initialized()
        tools = self.store.paths.prefix(env["id"]) / "drive_c/windows/system32"
        tools.mkdir(parents=True, exist_ok=True)
        (tools / "notepad.exe").symlink_to(self.exe)
        with self.assertRaises(Problem):
            self.jobs.tool("notepad", env["id"])
        pe(tools / "taskmgr.exe")
        self.assertEqual("done", self.wait(self.jobs.tool("tasks", env["id"]))["phase"])
        self.assertFalse(self.apps.list())


class Diagnostics(Case):
    def test_mixed_utf8_cp932_and_terminal_control(self):
        raw = ("環境を初期化中\n".encode() + "reg: 操作は正常に完了しました\r\n".encode("cp932")
               + b"\x1b[34mwin11\x1b[0m\x00")
        self.assertEqual("環境を初期化中\nreg: 操作は正常に完了しました\nwin11�", diagnostics.decode_log(raw))

    def test_diagnostics_require_evidence_for_specific_remedies(self):
        for log, expected, unrelated in (
            ("failed to load libEGL", "EGL", "Vulkan"),
            ("no suitable device", "機器", "Vulkan"),
            ("could not load kernel32.dll", "kernel32.dll", "32 bit"),
            ("bwrap: permission denied", "bubblewrap", "ゲーム用 DLL"),
        ):
            with self.subTest(log=log):
                message = diagnostics.explain(log, failed=True)
                self.assertIn(expected, message)
                self.assertNotIn(unrelated, message)
                self.assertEqual("", diagnostics.explain(log, failed=False))

    def test_nonfatal_wine_noise_is_not_an_installer_failure(self):
        self.assertFalse(diagnostics.explain("err:ole:start_rpcss\nWinHttpGetProxyForUrl 12180\n"
                                             "Download complete: 100\n", failed=False))
        self.assertIn("VCRUNTIME140.dll", diagnostics.explain(
            "err:module:import_dll Library VCRUNTIME140.dll (which is needed by app) not found", failed=True))
        self.assertIn("Vulkan", diagnostics.explain("VK_ERROR_INITIALIZATION_FAILED", failed=True))
        self.assertIn(".NET", diagnostics.explain("hostfxr.dll", failed=True))
        self.assertIn("署名", diagnostics.explain("0x800B0003 MSIX", failed=True))
        self.assertIn("GLX", diagnostics.explain("vkGetPhysicalDeviceSurfaceCapabilities2KHR", failed=True))

    def test_log_and_download_correlation_and_symlink_rejection(self):
        prefix = self.home / "p"
        temp = prefix / "drive_c/users/user/Temp"
        temp.mkdir(parents=True)
        package = temp / "Claude-42.msix"
        package.write_bytes(b"")
        output = "=== Claude Setup abc ===\nDownloading MSIX to C:\\users\\user\\Temp\\Claude-42.msix\n"
        signature = "Verifying Authenticode signature on C:\\users\\user\\Temp\\Claude-42.msix\n0x800B0003\n"
        log = temp / "ClaudeSetup.log"
        log.write_text(signature.replace("42", "43"))
        self.assertEqual((package, False), diagnostics.claude_download(prefix, output))
        log.write_text(signature)
        self.assertEqual((package, True), diagnostics.claude_download(prefix, output))
        self.assertIn("0x800B0003", diagnostics.explain(output, failed=False, prefix=prefix))
        self.assertEqual((None, False), diagnostics.claude_download(prefix, output.replace("users\\user", "users\\..")))
        package.unlink()
        package.symlink_to(self.exe)
        self.assertIsNone(diagnostics.claude_download(prefix, output)[0])
        temp.rename(temp.with_name("old"))
        temp.symlink_to("old")
        self.assertEqual((None, False), diagnostics.claude_download(prefix, output))

    def test_claude_setup_requires_content_and_cli_does_not_loop(self):
        file = pe(self.folder / "Claude Setup.exe")
        self.assertEqual("setup", diagnostics.kind(inspect_file(file)))
        with file.open("ab") as handle:
            handle.write(b"ClaudeSetup.log api.anthropic.com/api/desktop --msix-path")
        self.assertEqual("claude", diagnostics.kind(inspect_file(file)))
        result = subprocess.run([sys.executable, "-I", ARCHIVE, "open", file], text=True,
                                capture_output=True, timeout=8, check=False)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("package claude", result.stderr)
        self.assertFalse(self.apps.list())
        self.assertEqual("exe", diagnostics.kind(inspect_file(pe(self.folder / "Claude.exe"))))
        self.assertEqual("steam", diagnostics.kind(inspect_file(pe(self.folder / "SteamSetup.exe"))))
        self.assertEqual("xbox", diagnostics.kind(inspect_file(pe(self.folder / "XboxInstaller.exe"))))
        self.assertTrue(Path(file).exists())
