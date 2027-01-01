"""Structural and transaction tests. Synthetic packages do not establish signature validity."""

import base64
import hashlib
import os
import stat
import subprocess
import time
import zipfile
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from support import ARCHIVE, Case

from winharbor import browser, components, desktop, packages
from winharbor.common import Problem

XML = """<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10">
<Identity Name="{name}" Version="1.2.3.4" ProcessorArchitecture="{arch}" />
<Applications><Application Id="App" Executable="app\\{exe}" EntryPoint="{entry}" /></Applications>
<Capabilities><Capability Name="packagedServices" /></Capabilities></Package>"""
HASH = "http://www.w3.org/2001/04/xmlenc#sha256"
PROTOCOL = """<uap3:Extension xmlns:uap3="http://schemas.microsoft.com/appx/manifest/uap/windows10/3"
 Category="windows.protocol"><uap3:Protocol Name="studio" Parameters="-- &quot;%1&quot;" /></uap3:Extension>"""


class Packages(Case):
    def sample(self, filename="試験 $ 1.msix", *, name="WinHarbor.Sample", arch="x64", signed=True,
               entry="Windows.FullTrustApplication", bad_block=False, missing=False, prefix="", extra=None,
               extensions=""):
        path = self.home / filename
        exe = "claude.exe" if name == "Claude" else "sample.exe"
        xml = XML.format(name=name, arch=arch, exe=exe, entry=entry)
        if extensions:
            xml = xml.replace(' /></Applications>', f'><Extensions>{extensions}</Extensions></Application></Applications>')
        files = {"AppxManifest.xml": (prefix + xml).encode(), "app/" + exe: self.exe.read_bytes(),
                 "app/data file": b"additional content" * 5000, "app/empty": b""}
        block_map = ET.Element("BlockMap", xmlns=packages.BLOCK_NS[1:-1], HashMethod=HASH)
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for field, content in files.items():
                archive.writestr(field.replace(" ", "%20"), content)
                if missing and "data" in field:
                    continue
                file = ET.SubElement(block_map, "File", Name=field.replace("/", "\\"), Size=str(len(content)))
                for index in range(0, len(content), 65536):
                    block = content[index:index + 65536]
                    digest = base64.b64encode(hashlib.sha256(block).digest()).decode("ascii")
                    ET.SubElement(file, "Block", Hash="wrong" if bad_block and index > 0 else digest)
            archive.writestr(packages.BLOCKS, ET.tostring(block_map))
            if signed:
                archive.writestr(packages.SIGNATURE, b"not a real signature")
            if extra:
                archive.writestr(extra, b"extra")
        return path

    def test_package_info_home_expansion(self):
        self.sample("demo.msix")
        self.assertEqual("x64", packages.preview("~/demo.msix").arch)
        for lang, message in (("en", "resolve the path"), ("ja", "パスを解決できません")):
            for suffix, flags in (("msix", []), ("appx", ["--json"])):
                path = f"~wh-test-unregistered/demo.{suffix}"
                result = subprocess.run([ARCHIVE, *flags, "package", "info", path],
                                        env={**os.environ, "WINHARBOR_LANG": lang}, capture_output=True, text=True,
                                        check=False, timeout=15)
                self.assertEqual(1, result.returncode, result.stderr)
                self.assertEqual("", result.stdout)
                self.assertIn(message, result.stderr)
                self.assertIn(path, result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_preview_is_not_a_signature_result_and_works_without_wine(self):
        pkg = packages.preview(self.sample("sample.AppX"))
        self.assertEqual(("app/sample.exe",), pkg.executables)
        self.assertEqual("x64", pkg.arch)
        self.assertTrue(pkg.services)
        self.assertFalse(self.envs.list())
        with self.assertRaisesRegex(Problem, "署名検証"):
            packages.import_package(self.store, pkg)
        self.assertFalse(self.envs.list())
        self.assertFalse(list(self.store.paths.data.glob("package-*")))

    def test_bundles_unsupported_arch_uwp_and_unsigned(self):
        cases = ({"arch": "arm64"}, {"signed": False}, {"entry": "Some.UWP.Application"},
                 {"prefix": '<!DOCTYPE a [<!ENTITY x "xx">]>'}, {"extra": "AppxMetadata/AppxBundleManifest.xml"})
        for kwargs in cases:
            with self.subTest(kwargs=kwargs), self.assertRaises(Problem):
                packages.preview(self.sample(**kwargs))

    def test_ambiguous_or_escaping_names(self):
        for name in ("../a", "/root", "%2E%2E/file", "apP/SAMPLE.exe", "app/con.exe", "a//b",
                     "foo%5c..%5cbar", "test%00x", "a:/file", "app/file.", "a/trailing%20", "a/./b"):
            with self.subTest(name=name), self.assertRaises(Problem):
                packages.preview(self.sample(extra=name))
        link = zipfile.ZipInfo("app/link")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        with self.assertRaises(Problem):
            packages.preview(self.sample(extra=link))

    def test_malformed_zip_tiny_file_excess_count_and_limits(self):
        path = self.home / "bad.msix"
        for data in (b"not zip", b"0" * 1024, self.sample().read_bytes()[:-6]):
            path.write_bytes(data)
            with self.assertRaises(Problem):
                packages.preview(path)
        for constant in ("MAX_ENTRIES", "MAX_SIZE"):
            with patch.object(packages, constant, 2), self.assertRaises(Problem):
                packages.preview(self.sample())

    def test_snapshot_rejects_replacements(self):
        package = packages.preview(self.sample())
        Path(package.path).write_bytes(b"replacement")
        with patch.object(packages, "_verify") as verifier, self.assertRaises(Problem):
            packages.import_package(self.store, package)
        verifier.assert_not_called()
        self.assertFalse(self.envs.list())

    def test_authenticode_program_rejects_even_if_success_string_appears(self):
        file = components.entry(self.store, "signatures")
        file.parent.mkdir(parents=True)
        file.write_bytes(b"dummy")
        for code, output in [(1, b"Subject: Test\nChecking Data hashes:\nSignature verification: ok\nSucceeded"),
                             (0, b"Subject: Test\nSucceeded"), (0, b"Checking Data hashes:\nSignature verification: ok")]:
            result = subprocess.CompletedProcess(["verify"], code, stdout=output)
            with (patch.object(components, "verify_file"), patch.object(subprocess, "run", return_value=result) as call,
                  self.assertRaisesRegex(Problem, "検証できません")):
                packages.import_package(self.store, packages.preview(self.sample()))
            argv = [str(s) for s in call.call_args[0][0]]
            self.assertIn("-CAfile", argv)
            self.assertIn("-TSA-CAfile", argv)
            self.assertFalse(any(arg.startswith("-ignore-") for arg in argv))
            self.assertFalse(self.envs.list())

    def test_issuer_must_match_for_claude(self):
        package = packages.preview(self.sample(name="Claude"))
        self.assertTrue(package.claude)
        with patch.object(packages, "_verify", return_value=r"CN=Anthropic\, PBC,O=Other"):
            with self.assertRaisesRegex(Problem, "署名者"):
                packages.import_package(self.store, package)
            self.assertFalse(self.envs.list())

    def test_verified_full_trust_protocols_require_consent_and_an_unchanged_payload(self):
        links = PROTOCOL + PROTOCOL.replace("studio", "design-tool").replace("-- ", "")
        package = packages.preview(self.sample(extensions=links))
        self.assertEqual({"studio": True, "design-tool": False}, dict(package.links))
        with patch.object(packages, "_verify", return_value="TEST ONLY"):
            app = packages.import_package(self.store, package)
        self.assertEqual(dict(package.links), browser.candidates(self.store, app))
        self.assertFalse(desktop.browser_rules(self.store))
        self.assertTrue(browser._binding(self.store, app, "studio")["separator"])
        self.assertFalse(browser._binding(self.store, app, "design-tool")["separator"])
        folder = Path(app["path"]).parent
        resource = folder / "data file"
        resource.write_bytes(b"edited")
        with self.assertRaisesRegex(Problem, "署名済み"):
            browser._binding(self.store, app, "studio")
        resource.unlink()
        resource.symlink_to(self.exe)
        with self.assertRaises(Problem):
            browser._binding(self.store, app, "design-tool")
        self.assertFalse(desktop.browser_rules(self.store))

    def test_unverified_and_ambiguous_protocols_are_never_offered(self):
        for links in (PROTOCOL * 2, PROTOCOL.replace("studio", "claude"), PROTOCOL.replace("studio", "https"),
                      PROTOCOL.replace("-- ", "--open "), PROTOCOL.replace('Category=', 'Executable="other.exe" Category=')):
            with self.subTest(extensions=links):
                self.assertFalse(packages.preview(self.sample(extensions=links)).links)
        package = packages.preview(self.sample(extensions=PROTOCOL, bad_block=True))
        with patch.object(packages, "_verify", return_value="TEST ONLY"), self.assertRaises(Problem):
            packages.import_package(self.store, package)
        self.assertFalse(self.store.query("SELECT * FROM preferences WHERE key LIKE 'msix-links:%'"))

    def test_changed_preview_and_failed_import_do_not_cache_protocols(self):
        package = packages.preview(self.sample(extensions=PROTOCOL))
        with patch.object(packages, "_verify", return_value="TEST ONLY"):
            with self.assertRaisesRegex(Problem, "異なるパッケージ"):
                packages.import_package(self.store, replace(package, links=(("forged", True),)))
            with patch.object(packages, "_publish", side_effect=Problem("test failure")), self.assertRaises(Problem):
                packages.import_package(self.store, package)
        self.assertFalse(self.store.query("SELECT * FROM preferences WHERE key LIKE 'msix-links:%'"))

    def test_package_fingerprint_strictly_traverses_directories(self):
        root = self.folder / "resources"
        (root / "extra" / "empty").mkdir(parents=True)
        with patch.object(packages, "MAX_DEPTH", 1), self.assertRaises(Problem):
            packages.payload_hash(root)
        with patch.object(os, "scandir", side_effect=PermissionError), self.assertRaises(PermissionError):
            packages.payload_hash(root)
        (root / "extra" / "link").symlink_to(self.folder)
        with self.assertRaises(Problem):
            packages.payload_hash(root)

    def test_approved_package_receives_only_its_callback_and_releases_it_on_exit(self):
        os.environ.update(PATH=str(self.tools) + ":/usr/bin:/bin", XDG_CURRENT_DESKTOP="GNOME")
        subprocess.run([ARCHIVE, "install"], check=True, capture_output=True, timeout=30)
        with patch.object(packages, "_verify", return_value="TEST ONLY"):
            item = packages.import_package(self.store, packages.preview(self.sample(extensions=PROTOCOL)))
        app = self.apps.edit(item["id"], args=["wait-for-stop", "do-not-replay"])
        browser.allow(self.store, app, "studio")
        self.assertFalse(desktop.link_state(self.store, "studio")["active"])
        env = self.store.get("environments", app["environment"])
        busy = self.store.paths.prefix(env["id"]) / "busy"
        key = self.jobs.run(app)
        try:
            self.assertEqual("running", self.jobs.wait(key, mode="started", timeout=10)["phase"], self.jobs.log(key))
            deadline = time.monotonic() + 5
            while not busy.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(busy.exists())
            uri = "studio://login/callback?state=TEST_ONLY"
            browser.dispatch(self.store, "studio", uri)
            self.assertEqual([app["path"], "--", uri], self.trace(env)[-1]["args"])
            (Path(app["path"]).parent.parent / packages.MANIFEST).write_text("changed")
            with self.assertRaises(Problem):
                browser.dispatch(self.store, "studio", uri)
            self.assertEqual(1, sum(uri in entry["args"] for entry in self.trace(env)))
        finally:
            busy.unlink(missing_ok=True)
            self.wait(key)
        self.assertFalse(desktop.link_state(self.store, "studio")["active"])

    def test_existing_claude_hint_excludes_other_builds_archives_and_symlinks(self):
        package = packages.preview(self.sample(name="Claude"))
        with patch.object(packages, "_verify", return_value=r"CN=Anthropic\, PBC,O=Anthropic\, PBC,test"):
            item = packages.import_package(self.store, package)
        self.assertEqual("[]", item["args"])
        self.assertEqual([], list(packages.registered_claude(self.store)))
        with patch.object(packages, "CLAUDE_MSIX", components.Source("test", 0, item["sha256"])):
            self.assertEqual([item["id"]], [a["id"] for a in packages.registered_claude(self.store)])
            self.envs.archive(item["environment"])
            self.assertEqual([], list(packages.registered_claude(self.store)))
            self.envs.archive(item["environment"], restore=True)
            exe = Path(item["path"])
            exe.unlink()
            exe.symlink_to(self.exe)
            self.assertEqual([], list(packages.registered_claude(self.store)))

    def test_block_map_mismatch_omitted_entries_and_architecture_prevent_publication(self):
        with patch.object(packages, "_verify", return_value="TEST ONLY"):
            for kwargs in ({"bad_block": True}, {"missing": True}, {"extra": "app/extra.exe"}, {"arch": "x86"}):
                with self.subTest(kwargs=kwargs), self.assertRaises(Problem):
                    packages.import_package(self.store, packages.preview(self.sample(**kwargs)))
            self.assertFalse(self.envs.list())
            self.assertFalse(self.apps.list())

    def test_verified_extraction_reuse_and_manual_edits_with_mocked_verifier(self):
        pkg = packages.preview(self.sample())
        with patch.object(packages, "_verify", return_value="TEST ONLY"):
            app = packages.import_package(self.store, pkg)
            environment = self.envs.defaults()
            self.assertTrue(app["added"])
            self.assertEqual("ready", environment["phase"])
            self.assertEqual(environment["id"], app["environment"])
            exe = Path(app["path"])
            self.assertEqual(exe.read_bytes(), self.exe.read_bytes())
            payload = exe.parent / "data file"
            self.assertEqual(b"additional content" * 5000, payload.read_bytes())
            self.assertEqual(hashlib.sha256(Path(pkg.path).read_bytes()).hexdigest(), app["sha256"])
            again = packages.import_package(self.store, pkg)
            self.assertFalse(again["added"])
            self.assertEqual(again["id"], app["id"])
            self.apps.remove(app["id"])
            self.assertTrue(packages.import_package(self.store, pkg)["added"])
            payload.write_bytes(b"x" * payload.stat().st_size)
            with self.assertRaisesRegex(Problem, "一致しません"):
                packages.import_package(self.store, pkg)
            self.assertEqual(payload.read_bytes()[:1], b"x")
            payload.unlink()
            payload.symlink_to(self.exe)
            with self.assertRaises(Problem):
                packages.import_package(self.store, pkg)
            self.assertTrue(payload.is_symlink())
            self.assertEqual(1, len(self.apps.list()))
            self.assertFalse(list(self.store.paths.data.glob("package-*")))

    def test_does_not_write_through_replaced_package_folder(self):
        env = self.initialized()
        prefix = self.store.paths.prefix(env["id"])
        (prefix / "drive_c/WinHarbor Packages").symlink_to(self.folder)
        sentinels = set(os.listdir(self.folder))
        with patch.object(packages, "_verify", return_value="TEST ONLY"), self.assertRaises(Problem):
            packages.import_package(self.store, packages.preview(self.sample()), environment=env["id"])
        self.assertEqual(sentinels, set(os.listdir(self.folder)))
        self.assertFalse(self.apps.list())
