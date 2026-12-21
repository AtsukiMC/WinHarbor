"""The staging cache contains only verified files and never supplies update instructions."""

import hashlib
from pathlib import Path
from unittest.mock import patch

from support import Case

from winharbor import discord_updates
from winharbor.common import Problem


class DiscordUpdates(Case):
    def setUp(self):
        super().setUp()
        self.cache = self.home / "Discord/download-app"
        self.cache.parent.mkdir()
        self.stage = self.home / "stage"
        self.stage.mkdir()
        self.payload = b"verified module"
        self.sha = hashlib.sha256(self.payload).hexdigest()
        self.origin = self.folder / "test/module/1/full.distro"
        self.origin.parent.mkdir(parents=True)
        self.origin.write_bytes(self.payload)
        self.catalog = {"test": {"module": (len(self.payload), self.sha)}}

    def prepare(self):
        with patch.object(discord_updates, "CATALOG", self.catalog):
            files = discord_updates.stage(self.stage, "test", self.folder, lambda _: None)
            self.assertEqual(files, [self.sha])

    def publish(self):
        discord_updates.publish(self.stage, self.cache.parent, [self.sha])

    def test_each_setup_caches_the_other_host_and_deduplicates_shared_modules(self):
        for version in ("1.0.9273", "1.0.9274"):
            with self.subTest(version=version):
                entries = dict(discord_updates.downloads(version))
                self.assertNotIn(version, entries)
                self.assertEqual(len(entries), 12)
                self.assertEqual(len({s.sha256 for s in entries.values()}), 12)
                self.assertEqual(len([p for p in entries if "/" not in p]), 1)
                for path, item in entries.items():
                    self.assertEqual(item.url, "https://stable.dl2.discordapp.net/distro/app/"
                                     f"stable/win/x64/{path}/full.distro")
                    self.assertRegex(item.sha256, r"^[0-9a-f]{64}$")
                self.assertIn(f"{sum(s.size for s in entries.values()) / 1e6:.1f} MB",
                              discord_updates.description(version))

    def test_unknown_version_cannot_provide_a_url(self):
        with self.assertRaisesRegex(Problem, "未対応"):
            list(discord_updates.downloads("../../outside"))

    def test_missing_download_preserves_choice_to_install_without_updates(self):
        self.origin.unlink()
        with self.assertRaisesRegex(Problem, "オフ"):
            self.prepare()
        self.assertFalse(self.cache.exists())

    def test_stage_then_publish_by_digest(self):
        self.prepare()
        self.assertFalse(self.cache.exists())
        self.publish()
        target = self.cache / self.sha
        self.assertEqual(target.read_bytes(), self.payload)
        self.assertEqual(target.stat().st_nlink, 1)
        before = target.stat()
        self.prepare()
        self.publish()
        self.assertEqual(before.st_ino, target.stat().st_ino)
        self.assertEqual([target], list(self.cache.iterdir()))

    def test_invalid_or_changed_download_is_not_published(self):
        self.origin.write_bytes(b"!" * len(self.payload))
        with self.assertRaisesRegex(Problem, "SHA-256"):
            self.prepare()
        self.assertFalse(self.cache.exists())
        (self.stage / self.sha).write_bytes(b"changed after download")
        with self.assertRaisesRegex(Problem, "内容"):
            self.publish()
        self.assertFalse((self.cache / self.sha).exists())

    def test_cache_path_must_not_escape_the_prefix(self):
        self.prepare()
        self.cache.symlink_to(self.folder)
        with self.assertRaisesRegex(Problem, "リンク"):
            self.publish()
        self.assertFalse((self.folder / self.sha).exists())

    def test_preserve_existing_files_and_never_follow_cache_entries(self):
        self.prepare()
        self.cache.mkdir()
        entry = self.cache / self.sha
        entry.write_bytes(b"keep")
        with self.assertRaisesRegex(Problem, "内容"):
            self.publish()
        self.assertEqual(entry.read_bytes(), b"keep")
        entry.unlink()
        entry.symlink_to(self.origin)
        with self.assertRaisesRegex(Problem, "リンク"):
            self.publish()
        self.assertEqual(self.origin.read_bytes(), self.payload)
        self.assertEqual(Path(entry.readlink()), self.origin)
