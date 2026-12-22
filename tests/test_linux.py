"""Distro selection, component trust boundaries and WoW64 configuration."""

import io
import os
import tarfile
from pathlib import Path
from unittest.mock import patch

from support import Case

from winharbor import cli, components
from winharbor.common import Problem


class LinuxSupport(Case):
    def test_pick_package_only_when_all_native_prerequisites_match(self):
        noble = {"ID": "ubuntu", "VERSION_ID": "24.04"}
        cases = [
            (noble, "", components.WINEHQ),
            (noble, "/lib/ld-linux.so.2", components.WOW64),
            (noble, "/usr/bin/dpkg-deb", components.WOW64),
            ({"ID": "ubuntu", "VERSION_ID": "26.04"}, "", components.WOW64),
            ({"ID": "linuxmint", "ID_LIKE": "ubuntu"}, "", components.WOW64),
            ({"ID": "debian"}, "", components.WOW64),
            ({"ID": "fedora"}, "", components.WOW64),
            ({"ID": "arch"}, "", components.WOW64),
        ]
        for host, missing, expected in cases:
            with (self.subTest(host=host, missing=missing),
                  patch.object(components.platform, "freedesktop_os_release", return_value=host),
                  patch.object(Path, "is_file", lambda path, missing=missing: str(path) != missing)):
                self.assertIs(components.wine_package(), expected)
        with patch.object(components.platform, "freedesktop_os_release", side_effect=OSError):
            self.assertIs(components.wine_package(), components.WOW64)

    @patch.dict(components.CATALOG, wine=components.WOW64)
    def test_wow64_needs_neither_dpkg_nor_i386_but_rejects_incompatible_hosts(self):
        with (patch.object(components.platform, "machine", return_value="x86_64"),
              patch.object(Path, "is_file", return_value=False),
              patch.object(os, "confstr", return_value="glibc 2.40")):
            components.check_platform("wine")
            self.assertEqual(components.wine_provider(), "Kron4ek")
            with patch.object(os, "confstr", return_value=None), self.assertRaisesRegex(Problem, "glibc"):
                components.check_platform("wine")
            with (patch.object(components.platform, "machine", return_value="aarch64"),
                  self.assertRaisesRegex(Problem, "x86_64")):
                components.check_platform("wine")
            with patch.object(components, "_noble", return_value=False):
                for key in ("tpm", "vulkan", "ucrt"):
                    with self.assertRaisesRegex(Problem, "Ubuntu"):
                        components.check_platform(key)

    @patch.dict(components.CATALOG, wine=components.WOW64)
    def test_incomplete_download_cannot_be_registered(self):
        source, = components.WOW64.sources
        (self.home / source.name).write_bytes(b"truncated")
        with (patch.object(components, "check_platform"), patch.object(components, "_unpack") as unpack,
              self.assertRaisesRegex(Problem, "SHA-256")):
            components.install(self.store, "wine", local=self.home)
        unpack.assert_not_called()
        self.assertFalse(components.directory(self.store, "wine").exists())
        self.assertIsNone(components.registered_wine(self.store))

    @patch.dict(components.CATALOG, wine=components.WOW64)
    def test_cached_binary_must_be_checked_before_executing_it(self):
        loader = components.entry(self.store, "wine")
        loader.parent.mkdir(parents=True)
        loader.write_bytes(b"invalid")
        with (patch.object(components.Wine, "detect") as detect, self.assertRaises(Problem)):
            components.validate(components.directory(self.store, "wine"), "wine")
        detect.assert_not_called()

    @patch.dict(components.CATALOG, wine=components.WOW64)
    def test_wow64_rejects_32_bit_only_prefix_before_creation(self):
        with patch.object(components.Wine, "detect") as probe:
            probe.return_value.loader = str(components.entry(self.store, "wine"))
            probe.return_value.server = str(components.entry(self.store, "wine").with_name("wineserver"))
            managed = components.register_wine(self.store)["id"]
        with self.assertRaisesRegex(Problem, "64 bit"):
            self.envs.create("legacy", runtime=managed, arch="win32")
        self.assertFalse(self.envs.list())
        self.assertEqual(self.envs.create("new", runtime=managed)["arch"], "win64")

    def test_wine_aliases_cannot_escape_or_redirect_extraction(self):
        package = self.home / "runtime.tar"
        for index, (aliases, link, valid) in enumerate((
            (True, "wine", True), (False, "wine", False), (True, "../../wine", False),
            (True, "/bin/wine", False), (True, "winegcc", False),
        )):
            stage = self.home / str(index)
            with tarfile.open(package, "w") as archive:
                item = tarfile.TarInfo("bin/wineboot")
                item.type, item.linkname = tarfile.SYMTYPE, link
                archive.addfile(item)
                file = tarfile.TarInfo("bin/wine")
                file.size = 2
                archive.addfile(file, io.BytesIO(b"ok"))
            if valid:
                components._unpack(package, stage, wine_aliases=aliases)
                self.assertEqual((stage / "bin/wineboot").read_bytes(), b"ok")
            else:
                with self.assertRaises(Problem):
                    components._unpack(package, stage, wine_aliases=aliases)

    def test_missing_gtk_shows_host_packages_without_running_a_package_manager(self):
        with (patch.dict(os.environ, DISPLAY=":9"),
              patch.object(components.platform, "freedesktop_os_release", return_value={"ID": "fedora"}),
              patch.object(os, "access", return_value=True),
              patch.object(cli.subprocess, "Popen") as launch):
            message = cli._desktop_requirements()
        self.assertIn("gobject-introspection", message)
        self.assertEqual(launch.call_args.args[0][0], "/usr/bin/zenity")
        self.assertEqual(launch.call_args.args[0][-1], message)
        self.assertFalse(launch.call_args.kwargs.get("shell"))

    def test_ca_lookup_does_not_trust_environment_overrides(self):
        fedora = Path("/etc/pki/tls/certs/ca-bundle.crt")
        with (patch.dict(os.environ, SSL_CERT_FILE="/tmp/other.pem"),
              patch.object(Path, "is_file", lambda p: p in (fedora, Path("/tmp/other.pem")))):
            self.assertEqual(components.system_ca_bundle(), fedora)
        with patch.object(Path, "is_file", return_value=False), self.assertRaisesRegex(Problem, "CA"):
            components.system_ca_bundle()
