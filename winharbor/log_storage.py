"""User-controlled retention for completed runs. Preserve launch history."""

import logging
import os
import stat
import time

from .common import Problem, locked

DAY = 86400
PERIODS = (0, 7, 30, 90)
RETENTION = "log-retention-days"
LAST_SWEEP = "log-last-sweep"


def _days(store, db):
    value = store.preference(db, RETENTION, "0")
    return next((days for days in PERIODS if value == str(days)), 0)


def _files(store, db, cutoff):
    rows = db.execute("SELECT id FROM jobs WHERE ended IS NOT NULL AND ended <= ?", (cutoff,))
    for row in rows:
        path = store.paths.log(row[0])
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1:
            yield path, info


def usage(store):
    size = count = 0
    with store.transaction() as db:
        for _, info in _files(store, db, time.time()):
            count += 1
            size += info.st_size
        return size, count, _days(store, db)


def _delete(store, db, cutoff):
    for path, info in _files(store, db, cutoff):
        try:
            with locked(path, create=False) as fd:
                current = os.fstat(fd)
                if (current.st_nlink == 1 and os.path.samestat(current, info)
                        and os.path.samestat(current, path.lstat())):
                    path.unlink()
        except (FileNotFoundError, BlockingIOError):
            # A finishing worker may still have its output open.
            continue


def clear(store):
    with store.transaction(write=True) as db:
        _delete(store, db, time.time())


def configure(store, days):
    if type(days) is not int or days not in PERIODS:
        raise ValueError(days)
    with store.transaction(write=True) as db:
        now = time.time()
        store.set_preference(db, RETENTION, str(days))
        if days:
            _delete(store, db, now - days * DAY)
            store.set_preference(db, LAST_SWEEP, str(int(now)))


def expire(store):
    """Check at launch. An unavailable log must not prevent an app from starting."""
    now = time.time()
    with store.transaction() as db:
        if not _days(store, db):
            return
        last = store.preference(db, LAST_SWEEP)
        if last.isdecimal() and len(last) < 15 and 0 <= now - int(last) < DAY:
            return
    try:
        with store.transaction(write=True) as db:
            days = _days(store, db)
            if days:
                _delete(store, db, now - days * DAY)
                store.set_preference(db, LAST_SWEEP, str(int(now)))
    except (OSError, Problem):
        logging.getLogger(__name__).exception("Could not expire WinHarbor logs")
