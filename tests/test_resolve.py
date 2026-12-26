"""Windows Resolve uses verified CUDA and CRT files without replacing drivers."""

import hashlib
import os
import zipfile
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from support import ARCHIVE, Case, pe

from winharbor import components, graphics, launch, resolve
from winharbor.common import Problem, inspect_file
from winharbor.wine import WineSession


class Resolve(Case):
    def test_disabled_adapter_does_not_request_setup_or_override(self):
        with (patch.dict(os.environ, WINHARBOR_DISABLE_ADAPTERS="1"),
              patch.object(Path, "is_file", return_value=True)):
            self.assertFalse(resolve.supported(self.info))
            self.assertIsNone(resolve.prompt(self.store, self.folder, self.info))

    def setUp(self):
        super().setUp()
        root = self.folder / "Blackmagic Design/DaVinci Resolve"
        root.mkdir(parents=True)
        self.info = SimpleNamespace(path=str(root / "Resolve.exe"), arch="x64")
        self.original = root / "nvcuda.dll"
        self.original.write_bytes(b"original")
        self.api = resolve.nvapi(self.folder)
        self.api.parent.mkdir(parents=True)
        self.runtime = self.api.with_name("ucrtbase.dll")
        self.runtime.write_bytes(bytes(64) + b"Wine builtin DLL\0")
        self.source = self.folder / "source"
        self.source.write_bytes(b"verified")
        self.sha = hashlib.sha256(b"verified").hexdigest()

    def test_runtime_uses_the_correct_ubuntu_archives(self):
        tools = components.CATALOG["ucrt"].sources[:2]
        self.assertEqual([item.url.rsplit("/", 1)[0] for item in tools], [
            "https://archive.ubuntu.com/ubuntu/pool/universe/c/cabextract",
            "https://archive.ubuntu.com/ubuntu/pool/main/libm/libmspack",
        ])

    def test_unavailable_crt_prevents_all_downloads(self):
        with (patch.object(graphics, "supports_directx", return_value=True),
              patch.object(components, "_noble", return_value=False),
              patch.object(components, "install") as install):
            env = self.envs.create("Editor")
            with self.assertRaisesRegex(Problem, "Ubuntu 24.04"):
                resolve.prepare(self.store, self.envs, env["id"], None)
            install.assert_not_called()

    def test_only_target_program_on_nvidia(self):
        with patch.object(Path, "is_file", return_value=True):
            self.assertTrue(resolve.supported(self.info))
            self.info.arch = "x86"
            self.assertFalse(resolve.supported(self.info))
            self.info.arch = "x64"
            self.info.path = "/tmp/Resolve.exe"
            self.assertFalse(resolve.supported(self.info))

    def test_editor_frame_is_set_before_cuda_and_respects_app_preferences(self):
        info = inspect_file(pe(Path(self.info.path)))
        session = WineSession(SimpleNamespace(loader="wine"), self.folder, {})
        row = {"id": "1" * 32, "app": None, "kind": "exe"}
        key = r"Software\Wine\AppDefaults\Resolve.exe\X11 Driver"
        header = "[" + key.lower().replace("\\", "\\\\") + "] 1\n"
        for settings, native in (("", True), ('"Decorated"="N"', True), ('"decorated"="Y"', False)):
            (self.folder / "user.reg").write_text(header + settings)
            with (self.subTest(settings=settings), ExitStack() as stack,
                  patch.object(launch, "_prepare", return_value=(info, False, True)),
                  patch.object(session, "_setup") as setup,
                  patch.object(session, "wait_server") as wait,
                  patch.object(resolve, "launch", return_value=session),
                  patch.object(launch.processes, "program_windows") as windows,
                  patch.object(WineSession, "start")):
                launch.start(self.store, self.envs, {}, row, {"args": [], "cwd": ""},
                             session, 1, stack, lambda phase: None)
                if settings:
                    setup.assert_not_called()
                else:
                    setup.assert_called_once_with(
                        session._helper("reg", "add", "HKCU\\" + key, "/v", "Decorated", "/d", "N"), 1)
                wait.assert_called_once_with(timeout=8)
                self.assertEqual(windows.call_args.kwargs, {"native_frame": native})

    def test_install_is_independent_and_rejects_modified_files_and_links(self):
        with patch.object(components, "NVAPI_HASH", self.sha):
            resolve._add_nvapi(self.source, self.api)
            resolve._add_nvapi(self.source, self.api)
            self.assertFalse(self.source.samefile(self.api))
            self.api.write_bytes(b"custom")
            with self.assertRaises(Problem):
                resolve._add_nvapi(self.source, self.api)
            self.assertEqual(self.api.read_bytes(), b"custom")
            self.api.unlink()
            self.api.symlink_to(self.source)
            with self.assertRaises(Problem):
                resolve._add_nvapi(self.source, self.api)
            self.api.unlink()
            self.source.write_bytes(b"bad")
            with self.assertRaises(Problem):
                resolve._add_nvapi(self.source, self.api)
            self.assertFalse(self.api.exists())

    def test_loading_requires_opt_in_per_environment(self):
        self.api.write_bytes(b"verified")
        self.assertFalse(resolve.configured(self.store, self.folder))
        with self.store.transaction(write=True) as db:
            self.store.set_preference(db, "resolve-cuda:" + self.folder.name, "1")
        self.assertTrue(resolve.configured(self.store, self.folder))
        self.assertFalse(resolve.configured(self.store, self.folder / "another"))

    def test_before_and_after_setup_with_old_failure(self):
        with (patch.object(resolve, "supported", return_value=True) as supported,
              patch.object(resolve.diagnostics, "resolve_gpu_failure", return_value=True) as failure):
            self.assertEqual(resolve.prompt(self.store, self.folder, self.info), "prepare")
            with self.store.transaction(write=True) as db:
                self.store.set_preference(db, "resolve-cuda:" + self.folder.name, "1")
            self.assertIsNone(resolve.prompt(self.store, self.folder, self.info))
            failure.assert_not_called()
            supported.return_value = False
            self.assertEqual(resolve.prompt(self.store, self.folder, self.info), "retry")

    def test_skip_only_the_affected_depth_camera_driver(self):
        with patch.object(resolve, "PS1080", self.source), patch.object(resolve, "PS1080_HASH", self.sha):
            self.assertEqual(resolve._camera_mounts(), ("--ro-bind", "/dev/null", str(self.source)))
            self.source.write_bytes(b"updated")
            self.assertEqual(resolve._camera_mounts(), ())
            self.source.unlink()
            self.assertEqual(resolve._camera_mounts(), ())

    def test_overrides_apply_to_resolve_only_and_require_mounts(self):
        self.api.write_bytes(b"verified")
        session = WineSession(None, self.folder, {"WINEDLLOVERRIDES": "dxgi=n"}, ("bwrap", "--"))
        with (patch.object(components, "NVAPI_HASH", self.sha),
              patch.object(components, "validate") as validate,
              patch.object(graphics, "launch_session", return_value=session),
              patch.object(graphics, "_probe", return_value=True) as probe):
            window = resolve.launch(self.store, {}, session, self.info)
            self.assertEqual([call.args[1] for call in validate.call_args_list], ["nvidia", "ucrt"])
            self.assertIn("ucrtbase,vcruntime140=n,b", window.env["WINEDLLOVERRIDES"])
            self.assertIn("nvcuda,nvapi64=n", window.env["WINEDLLOVERRIDES"])
            self.assertIn(str(self.original), window.wrapper)
            self.assertIn(str(self.runtime), window.wrapper)
            self.assertEqual(session.env["WINEDLLOVERRIDES"], "dxgi=n")
            self.assertEqual(self.original.read_bytes(), b"original")
            probe.return_value = False
            with self.assertRaises(Problem):
                resolve.launch(self.store, {}, session, self.info)
            probe.return_value = True
            self.runtime.write_bytes(b"custom")
            with self.assertRaises(Problem):
                resolve.launch(self.store, {}, session, self.info)
            self.assertEqual(self.runtime.read_bytes(), b"custom")

    def test_restricted_desktop_uses_verified_local_libraries(self):
        info = inspect_file(pe(Path(self.info.path)))
        self.api.write_bytes(b"verified")
        cuda = components.entry(self.store, "nvidia")
        cuda.parent.mkdir(parents=True)
        cuda.write_bytes(b"verified")
        directx = cuda.with_name("dxgi.dll")
        directx.write_bytes(b"verified")
        session = WineSession(SimpleNamespace(loader="wine"), self.folder, {"WINEDLLOVERRIDES": "dxgi=n"},
                              local_dlls={directx: self.sha})
        with (ExitStack() as stack, patch.object(components, "NVAPI_HASH", self.sha),
              patch.object(components, "CUDA_HASH", self.sha), patch.object(components, "validate"),
              patch.object(graphics, "launch_session", return_value=session),
              zipfile.ZipFile(ARCHIVE) as archive,
              patch.object(resolve, "files", return_value=zipfile.Path(archive, "winharbor/"))):
            launch = resolve.launch(self.store, {}, session, info, stack=stack)
            helper = Path(launch.env["LD_PRELOAD"])
            self.assertEqual(helper.read_bytes(), archive.read("winharbor/assets/resolve.so"))
            self.assertNotIn("LD_PRELOAD", session.env)
            self.assertEqual(launch.env["WINHARBOR_RESOLVE_CRT"], str(components.entry(self.store, "ucrt")))
            cmd = launch.command(info, [])
            self.assertEqual(cmd, launch.command(info, []))
            self.assertTrue(cmd[1].startswith("C:\\WinHarbor Resolve\\"))
            target = self.folder / "drive_c" / cmd[1][3:].replace("\\", "/")
            self.assertTrue(target.samefile(info.path))
            local_cuda = target.with_name("nvcuda.dll")
            self.assertEqual(local_cuda.read_bytes(), b"verified")
            self.assertEqual(target.with_name("dxgi.dll").read_bytes(), b"verified")
            local_cuda.write_bytes(b"modified")
            with self.assertRaises(Problem):
                launch.command(info, [])
            self.assertEqual(self.original.read_bytes(), b"original")
        self.assertFalse(helper.exists())
