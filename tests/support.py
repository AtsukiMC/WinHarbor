"""Temporary user homes and structural file samples, never executable code."""

import json
import os
import struct
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from winharbor.apps import Applications
from winharbor.common import inspect_file
from winharbor.environments import Environments
from winharbor.jobs import Jobs
from winharbor.store import Store

PROJECT = Path(__file__).resolve().parents[1]
ARCHIVE = PROJECT / "dist/winharbor"


def pe(path, *, x64=True, dll=False, gui=False):
    data = bytearray(1024)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 60, 80)
    data[80:84] = b"PE\0\0"
    struct.pack_into("<HHIIIHHH", data, 84, 0x8664 if x64 else 0x14C, 1, 0, 0, 0,
                     240 if x64 else 224, 0x2002 if dll else 2, 0x20B if x64 else 0x10B)
    struct.pack_into("<H", data, 80 + 24 + 68, 2 if gui else 3)
    path.write_bytes(data)
    return path


def msi(path):
    data = bytearray(1536)
    data[:8] = bytes.fromhex("d0cf11e0a1b11ae1")
    struct.pack_into("<HHH", data, 26, 3, 0xFFFE, 9)
    struct.pack_into("<I", data, 48, 1)
    data[1024 + 66] = 5
    data[1104:1120] = uuid.UUID("000c1084-0000-0000-c000-000000000046").bytes_le
    path.write_bytes(data)
    return path


def fake_runtime(home):
    tools = home / "テスト Runtime"
    tools.mkdir()
    for name in ("wine", "wineserver"):
        file = tools / name
        fixture = PROJECT / "tests/fixtures/fake_wine.py"
        file.write_bytes(b"#!/usr/bin/python3 -I\n" + fixture.read_bytes())
        file.chmod(0o755)
    return tools


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="winharbor-unit-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "日本語 Home"
        self.home.mkdir()
        self.tools = fake_runtime(self.home)
        env = {"HOME": str(self.home), "PATH": str(self.tools), "LANG": "C.UTF-8",
               "WINEPREFIX": "/do-not-use", "WINESERVER": "/wrong", "WINEARCH": "win32",
               "WINEDLLOVERRIDES": "broken", "TEST_SECRET": "not-forwarded"}
        overrides = patch.dict(os.environ, env, clear=True)
        overrides.start()
        self.addCleanup(overrides.stop)
        self.store = Store()
        self.apps = Applications(self.store)
        self.envs = Environments(self.store)
        self.jobs = Jobs(self.store)
        self.folder = self.home / "製品 $ & ;' (1) %"
        self.folder.mkdir()
        self.exe = pe(self.folder / "アプリ Test.EXE")
        self.info = inspect_file(self.exe)

    def trace(self, env):
        trace = self.store.paths.prefix(env["id"]) / "trace"
        return [json.loads(line) for line in trace.read_text().splitlines()]

    def wait(self, job):
        return self.jobs.wait(job, mode="session", timeout=15)

    def initialized(self):
        env = self.envs.create("検証用")
        result = self.wait(self.jobs.submit(env))
        self.assertEqual("done", result["phase"], self.jobs.log(result["id"]))
        return self.store.get("environments", env["id"])
