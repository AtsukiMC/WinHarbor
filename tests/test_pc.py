"""PC policy and validation, independent of KVM and installation media."""

import os
import shutil
import socket
import uuid
from contextlib import contextmanager
from unittest.mock import patch

from support import Case

from winharbor import pc
from winharbor.common import Problem, locked


class VirtualPC(Case):
    def setUp(self):
        super().setUp()
        self.vm = pc.Machine(self.store)
        self.iso = self.folder / "OS,format=qcow2.iso"
        self.iso.write_bytes(bytes(32768) + b"\x01CD001" + bytes(2048))

    @contextmanager
    def small_pc(self):
        with (patch.object(pc, "VARS", self.exe), patch.object(pc, "DISK_SIZE", 8192),
              patch.object(shutil, "disk_usage", return_value=shutil.disk_usage(self.folder)) as disk):
            disk.return_value = disk.return_value._replace(free=128 * 1024**3)
            pc._initialize(self.vm.directory)
            yield self.vm.directory

    def test_network_and_storage_are_explicit_and_local(self):
        identity = str(uuid.uuid4())
        with pc._medium(self.iso, iso=True) as setup:
            argv = pc._command(identity, 8, False, setup.fileno(), 8)
            self.assertEqual("none", argv[argv.index("-nic") + 1])
            self.assertNotIn("format=qcow2", " ".join(argv))
            self.assertEqual(2, sum("media=cdrom,readonly=on" in a for a in argv))
            self.assertIn(f"file=/proc/self/fd/{setup.fileno()},", " ".join(argv))
        for item in ("-virtfs", "-fsdev", "usb-host", "/dev/sd", "hostfwd", "hda-duplex", "vnc", "spice"):
            self.assertNotIn(item, " ".join(argv))
        network = pc._command(identity, 4, True, None, None)
        self.assertIn("model=e1000e", network[network.index("-nic") + 1])
        self.assertNotIn("hostfwd", " ".join(network))
        self.assertNotIn("media=cdrom", " ".join(network))

    def test_medium_rejects_devices_fake_iso_unsupported_and_oversized(self):
        fake = self.home / "foo.iso"
        fake.write_bytes(b"not an iso")
        for filename in (self.home, "/dev/null", fake, self.exe):
            with self.subTest(filename=filename), self.assertRaises(Problem), pc._medium(filename, iso=True):
                self.fail("invalid medium")
        with patch.object(pc, "ISO_TOOL", self.exe), self.assertRaisesRegex(Problem, "EXE"), pc._handoff(self.home, fake):
            self.fail("invalid transfer")
        with fake.open("wb") as stream:
            stream.truncate(16 * 1024**3 + 1)
        with self.assertRaisesRegex(Problem, "16 GiB"), pc._medium(fake):
            self.fail("oversized")

    def test_existing_disk_is_never_repaired_or_reformatted(self):
        with self.small_pc() as folder:
            self.assertEqual(pc._validate(folder), (folder / "id").read_text())
            with self.assertRaises(Problem):
                pc._initialize(folder)
            (folder / "system.raw").write_bytes(b"precious")
            with self.assertRaisesRegex(Problem, "サイズ"):
                pc._validate(folder)
            self.assertEqual(b"precious", (folder / "system.raw").read_bytes())

    def test_no_symlinked_tpm_or_monitor(self):
        with self.small_pc() as folder:
            (folder / "tpm").rename(folder / "preserved")
            (folder / "tpm").symlink_to(folder / "preserved")
            with self.assertRaises(Problem):
                pc._validate(folder)
            (folder / "control.sock").symlink_to(self.exe)
            with self.assertRaises(Problem):
                pc._monitor(folder, "query-status")

    def test_no_replacement_of_identifier(self):
        with self.small_pc() as folder:
            (folder / "id").write_text("Z" * 36)
            with self.assertRaisesRegex(Problem, "識別"):
                pc._validate(folder)
            self.assertEqual("Z" * 36, (folder / "id").read_text())

    def test_unused_socket_not_mistaken_for_running_machine(self):
        with self.small_pc() as folder:
            with socket.socket(socket.AF_UNIX) as server:
                server.bind(str(folder / "control.sock"))
            self.assertFalse(self.vm.status()["running"])
            with locked(self.vm.lock):
                self.assertTrue(self.vm.status()["running"])
            with self.assertRaises(Problem):
                self.vm.powerdown()

    def test_bad_input_cannot_initialize_vm(self):
        with (patch.object(pc, "missing", return_value=[]), patch.object(pc, "_tpm", return_value=([], {})),
              patch.dict(os.environ, {"DISPLAY": ":10"}), patch.object(pc.subprocess, "Popen") as launch):
            with self.assertRaises(Problem):
                self.vm.start(memory=9)
            with self.assertRaises(Problem):
                self.vm.start(iso=self.iso, file=self.iso, memory=4)
            launch.assert_not_called()
            self.assertFalse(self.vm.directory.exists())
