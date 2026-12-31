"""Offline tests for opt-in prerequisites. The verifier in these unit tests is a stub."""

import hashlib
import json
import os
import subprocess
from dataclasses import replace
from unittest.mock import patch

from support import ARCHIVE, Case, pe

from winharbor import components, redistributables
from winharbor.common import Problem, inspect_file

SIGNER = "CN=Microsoft Corporation,O=Microsoft Corporation,L=Redmond,ST=Washington,C=US"


class Prerequisites(Case):
    def setUp(self):
        super().setUp()
        self.env = self.envs.standard(create=True)
        self.sources = self.home / "input"
        self.sources.mkdir()
        self.file = pe(self.sources / "VC_redist.x64.exe", x64=False)
        self.sha = hashlib.sha256(self.file.read_bytes()).hexdigest()
        item = redistributables.CATALOG["vc-x64"]
        product = replace(item, source=replace(item.source, size=self.file.stat().st_size, sha256=self.sha))
        self.enterContext(patch.dict(redistributables.CATALOG, {"vc-x64": product}))
        for key in ("_CODE_SIGNING", "_TIME_STAMP"):
            source = getattr(redistributables, key)
            content = source.name.encode()
            (self.sources / source.name).write_bytes(content)
            digest = hashlib.sha256(content).hexdigest()
            self.enterContext(patch.object(redistributables, key, replace(source, size=len(content), sha256=digest)))
        self.enterContext(patch.object(components, "installed", return_value=True))
        self.verify = self.enterContext(patch.object(components, "authenticode", return_value=SIGNER))

    def prepare(self):
        return redistributables.prepare(self.store, self.env, "vc-x64", local=self.sources)

    def test_explicit_setup_preserves_consent_and_checks_digest_in_worker(self):
        info = self.prepare()
        self.assertFalse(self.jobs.list())
        self.assertFalse(self.apps.list())
        self.assertEqual("x86", info.arch)
        self.assertEqual(info, self.prepare())
        self.assertEqual(2, self.verify.call_count)
        log = self.wait(redistributables.start(self.jobs, self.env, "vc-x64", info))
        self.assertEqual("done", log["phase"], log)
        self.assertEqual(self.sha, log["fingerprint"])
        cmd = [event["args"] for event in self.trace(self.env) if event["args"][0] == info.path]
        self.assertEqual([[info.path]], cmd)
        job = redistributables.start(self.jobs, self.env, "vc-x64", self.info)
        self.assertEqual("failed", self.wait(job)["phase"])
        self.assertIn("変更", self.jobs.log(job))
        self.assertFalse(any(e["args"][0] == self.info.path for e in self.trace(self.env)))

    def test_pe32_bootstrapper_for_x64_never_runs_in_a_32_bit_prefix(self):
        self.env = self.envs.create("32bit", arch="win32")
        with self.assertRaisesRegex(Problem, "x86"):
            self.prepare()
        self.verify.assert_not_called()
        self.assertEqual([], self.jobs.list())

    def test_wrong_root_or_signer_does_not_publish_exe(self):
        root = self.sources / redistributables._CODE_SIGNING.name
        original = root.read_bytes()
        root.write_bytes(b"wrong")
        with self.assertRaises(Problem):
            self.prepare()
        self.verify.assert_not_called()
        root.write_bytes(original)
        self.verify.return_value = "CN=Microsoft Corporation,O=Other"
        with self.assertRaisesRegex(Problem, "署名者"):
            self.prepare()
        self.assertEqual([], list(self.store.paths.data.rglob("*.exe")))
        self.assertEqual([], self.jobs.list())

    def test_modified_or_linked_cache_never_overwrites_user_file(self):
        from pathlib import Path
        cached = Path(self.prepare().path)
        cached.write_bytes(b"changed")
        with self.assertRaises(Problem):
            self.prepare()
        self.assertEqual(b"changed", cached.read_bytes())
        cached.unlink()
        cached.symlink_to(self.file)
        with self.assertRaises(Problem):
            self.prepare()
        self.assertTrue(cached.is_symlink())
        self.assertEqual("x86", inspect_file(self.file).arch)
        self.assertEqual(1, self.verify.call_count)


class SignatureChecks(Case):
    def test_bad_or_missing_revocation_results_are_not_success(self):
        sign = components.entry(self.store, "signatures")
        sign.parent.mkdir(parents=True)
        sign.write_bytes(b"stub")
        fields = [f"Subject: {SIGNER}", "Signature verification: ok", "Signature CRL verification: ok",
                  "Timestamp Server Signature verification: ok", "Timestamp Server Signature CRL verification: ok",
                  "Succeeded"]
        with (patch.object(components, "SIGNER_HASH", hashlib.sha256(sign.read_bytes()).hexdigest()),
              patch.object(subprocess, "run") as run):
            def invoke(lines, code=0):
                run.return_value = subprocess.CompletedProcess([], code, stdout="\n".join(lines).encode())
                return components.authenticode(self.store, self.exe, self.exe, self.exe, msix=False)

            self.assertEqual(SIGNER, invoke(fields))
            for skip in range(len(fields)):
                with self.subTest(skip=skip), self.assertRaises(Problem):
                    invoke(fields[:skip] + fields[skip + 1:])
            with self.assertRaises(Problem):
                invoke(fields, code=1)
            self.assertEqual({"PATH": "/usr/bin:/bin",
                              "LC_ALL": "C"}, run.call_args.kwargs["env"])


class CatalogHelpTests(Case):
    def test_deps_catalog_help_documents_json_flag_and_preserves_schema(self):
        def catalog(language, *args):
            return subprocess.check_output(
                [ARCHIVE, *args], text=True, timeout=15,
                env={**os.environ, "WINHARBOR_LANG": language, "COLUMNS": "120"},
            )

        for language, example in (("ja", "配布元 URL"), ("en", "source URLs")):
            with self.subTest(language=language):
                help_text = catalog(language, "deps", "catalog", "--help")
                self.assertIn(example, help_text)
                self.assertIn("winharbor --json deps catalog", help_text)
                plain = catalog(language, "deps", "catalog")
                entries = json.loads(catalog(language, "--json", "deps", "catalog"))
                self.assertEqual(len(entries), len(redistributables.CATALOG))
                self.assertEqual(plain.splitlines(), [f"{e['id']}  {e['name']}" for e in entries])
                for entry in entries:
                    self.assertEqual(set(entry), {"id", "name", "sources"})
                    self.assertTrue(entry["sources"])
                    for source in entry["sources"]:
                        self.assertEqual(set(source), {"url", "size", "sha256"})
