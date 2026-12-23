import os
import time
from pathlib import Path
from unittest.mock import patch

from support import Case

from winharbor import desktop, log_storage, updates
from winharbor.common import identifier, locked
from winharbor.jobs import Jobs


class LogRetention(Case):
    def job(self, age=None):
        key = identifier()
        end = None if age is None else time.time() - log_storage.DAY * age
        self.store.execute(
            "INSERT INTO jobs(id,environment,env_name,title,path,kind,started,ended,phase) "
            "VALUES(?,?,?,?,?,?,?,?,?)", key, identifier(), "test", "app", "", "exe",
            end or time.time(), end, "running" if end is None else "done")
        path = self.store.paths.log(key)
        path.write_text("event")
        return path

    def test_expiry_requires_consent_and_preserves_history(self):
        old, recent, active = self.job(100), self.job(3), self.job()
        log_storage.expire(self.store)
        self.assertEqual((10, 2, 0), log_storage.usage(self.store))
        log_storage.configure(self.store, 7)
        self.assertFalse(old.exists())
        self.assertEqual("done", Jobs(self.store).report(old.stem)["phase"])
        self.assertEqual((5, 1, 7), log_storage.usage(self.store))
        with patch("winharbor.log_storage.time.time", return_value=time.time() + 5 * log_storage.DAY):
            log_storage.expire(self.store)
        self.assertFalse(recent.exists())
        self.assertTrue(active.exists())

    def test_manual_cleanup_skips_links_active_and_locked_files(self):
        active, done, busy, symlink, hardlink = self.job(), self.job(1), self.job(2), self.job(3), self.job(4)
        symlink.unlink()
        symlink.symlink_to(active)
        other = hardlink.with_suffix(".txt")
        os.link(hardlink, other)
        with locked(busy, create=False):
            log_storage.clear(self.store)
        self.assertFalse(done.exists())
        for path in active, busy, symlink, hardlink, other:
            self.assertEqual("event", path.read_text())
        self.assertEqual((5, 1, 0), log_storage.usage(self.store))

    def test_invalid_or_disabled_settings_never_delete(self):
        recent = self.job(1)
        log_storage.configure(self.store, 7)
        log_storage.configure(self.store, 0)
        with self.assertRaises(ValueError):
            log_storage.configure(self.store, -1)
        with patch("winharbor.log_storage.time.time", return_value=time.time() + 100 * log_storage.DAY):
            log_storage.expire(self.store)
        self.assertTrue(recent.exists())

    def test_installation_source_uses_the_current_executable(self):
        self.assertEqual("system", updates.install_source(Path("/usr/bin/winharbor")))
        self.assertEqual("user", updates.install_source(desktop.destinations()["program"]))
        self.assertEqual("portable", updates.install_source(Path("/tmp/winharbor")))
