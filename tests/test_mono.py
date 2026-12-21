"""Release pins, conflict detection, exclusive use and post-install checks."""

import hashlib
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from support import Case, msi, pe

from winharbor import diagnostics, wine_mono
from winharbor.common import Problem, inspect_file
from winharbor.wine_mono import RELEASES


class WineMono(Case):
    def setUp(self):
        super().setUp()
        self.env = self.envs.standard(create=True)
        self.item = wine_mono.select(self.store, self.env)
        self.assertEqual("8.1.0", self.item.version)
        self.file = msi(self.folder / self.item.source.name)
        source = replace(self.item.source, size=self.file.stat().st_size,
                         sha256=hashlib.sha256(self.file.read_bytes()).hexdigest())
        self.item = replace(self.item, source=source)
        self.enterContext(patch.dict(RELEASES, {"9.0": self.item}))

    def prepare(self):
        return wine_mono.prepare(self.store, self.env, self.item, local=self.folder)

    def ready(self):
        self.assertEqual("done", self.wait(self.jobs.submit(self.env))["phase"])
        self.env = self.store.get("environments", self.env["id"])
        self.prefix = self.envs.prefix(self.env)
        self.session = self.envs.wine(self.env).session(self.prefix, self.env["arch"])

    def register(self, product, version="8.1.0", hive="system.reg"):
        with (self.prefix / hive).open("a") as output:
            print(r"[Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\sample]", file=output)
            print(f'"DisplayName"="{product}"\n"DisplayVersion"="{version}"', file=output)

    def test_no_nearest_version_guess_and_no_silent_runtime_change(self):
        self.assertEqual("9.4.0", wine_mono.release("10.0").version)
        self.assertEqual("10.4.1", wine_mono.release("11.0").version)
        with self.assertRaisesRegex(Problem, "11.1"):
            wine_mono.release("11.1")
        self.ready()
        (self.home / "version").write_text("11.0")
        with self.assertRaisesRegex(Problem, "変わりました"):
            self.prepare()

    def test_only_exact_msi_can_be_cached_and_never_executed_by_verification(self):
        data = self.file.read_bytes()
        self.file.write_bytes(data[:-1] + b"x")
        with self.assertRaises(Problem):
            self.prepare()
        self.assertEqual([], list(self.store.paths.data.rglob("*.msi")))
        self.file.write_bytes(data)
        info = self.prepare()
        self.assertEqual("msi", info.kind)
        self.file.unlink()
        self.assertEqual(self.prepare(), info)
        Path(info.path).write_bytes(b"corrupt")
        with self.assertRaises(Problem):
            self.prepare()
        self.assertEqual([], self.jobs.list())

    def test_existing_framework_or_incomplete_installation_protected(self):
        self.ready()
        native = self.prefix / "drive_c/windows/Microsoft.NET/Framework64/v4.0.30319/clr.dll"
        native.parent.mkdir(parents=True)
        native.touch()
        with self.assertRaisesRegex(Problem, "Framework"):
            self.prepare()
        native.unlink()
        self.register("Microsoft Windows Desktop Runtime - 10.0.16")
        self.prepare()
        self.register("Microsoft .NET Framework 4.8.1", hive="user.reg")
        with self.assertRaisesRegex(Problem, "Framework"):
            self.prepare()

    def test_worker_rechecks_lease_pin_and_existing_install_after_download(self):
        self.ready()
        info = self.prepare()
        with self.envs.lease(self.env["id"], shared=True):
            with self.assertRaisesRegex(Problem, "使用中"):
                self.prepare()
            busy = self.wait(wine_mono.start(self.jobs, self.env, self.item, info))
            self.assertEqual("failed", busy["phase"])
            self.assertIn("使用中", busy["error"])
        wrong = self.wait(wine_mono.start(self.jobs, self.env, self.item, info))
        # The worker uses the packaged catalog, not the test double in this process.
        self.assertEqual("failed", wrong["phase"])
        self.assertIn("対応する", wrong["error"])
        self.register("Wine Mono Windows Support")
        with self.assertRaisesRegex(Problem, "上書き"):
            wine_mono.before_install(self.session, self.item.source.sha256)
        self.assertFalse(any("msiexec" in row["args"][0] for row in self.trace(self.env)))

    def test_confirm_both_products_and_exact_version(self):
        self.ready()
        self.register("Wine Mono Runtime")
        self.register("Wine Mono Windows Support", "7.0.0")
        with self.assertRaisesRegex(Problem, "登録"):
            wine_mono.verify_install(self.session)
        self.register("Wine Mono Windows Support")
        wine_mono.verify_install(self.session)

    def test_dotnet_rollback_even_when_bootstrapper_reports_success(self):
        setup = inspect_file(pe(self.folder / "ExampleSetup.exe"))
        result = self.wait(self.jobs.open(setup, extra=["dotnet-rollback"]))
        self.assertEqual((result["phase"], result["code"]), ("failed", 0))
        self.assertEqual(result["error"], diagnostics.MONO_HINT)
        self.assertEqual(self.jobs.report(result["id"])["message"], diagnostics.MONO_HINT)
        self.assertEqual(len(self.jobs.recent_failures()), 1)
        ok = self.wait(self.jobs.open(setup))
        self.assertEqual((ok["phase"], ok["code"]), ("done", 0))
        self.assertFalse(self.jobs.recent_failures())

    def test_dependency_and_msi_rollback_have_the_same_outcome_as_setup_exe(self):
        for file, dependency in ((pe(self.folder / "runtime.exe"), "Framework"),
                                 (msi(self.folder / "追加ソフト.msi"), None)):
            with self.subTest(suffix=file.suffix):
                key = self.jobs.submit(self.env, inspect_file(file), dependency=dependency, extra=["dotnet-rollback"])
                result = self.wait(key)
                self.assertEqual("failed", result["phase"])
                self.assertEqual(0, result["code"])
                self.assertEqual(diagnostics.MONO_HINT, result["error"])
                self.assertEqual(result["error"], self.jobs.report(key)["message"])

    def test_installer_rollback_after_successful_parent_exit(self):
        setup = inspect_file(pe(self.folder / "EditorSetup.exe"))
        app = self.apps.add(setup)
        key = self.jobs.run(app, ["child-rollback"])
        try:
            parent = self.jobs.wait(key, timeout=10)
            self.assertEqual(("draining", 0, ""), (parent["phase"], parent["code"], parent["error"]))
        finally:
            (self.store.paths.prefix(app["environment"]) / "finish-installer").touch()
        result = self.wait(key)
        report = self.jobs.report(key)
        self.assertEqual(diagnostics.MONO_HINT, report["message"])
        self.assertEqual(("failed", 0, report["message"]), (result["phase"], result["code"], result["error"]))
        self.assertIn((app["id"], setup.path, app["environment"]), self.jobs.recent_failures())

    def test_framework_modern_dotnet_and_xbox_have_distinct_guidance(self):
        output = "err:mscoree:CLRRuntimeInfo_GetRuntimeHost Wine Mono is not installed"
        self.assertEqual(diagnostics.MONO_HINT, diagnostics.explain(output, failed=True))
        self.assertNotIn("Wine Mono", diagnostics.explain("hostfxr.dll", failed=True))
        self.assertIn("Xbox", diagnostics.explain(output, failed=True, path="XboxInstaller (1).exe"))
        self.assertEqual("", diagnostics.explain(output, failed=False))
