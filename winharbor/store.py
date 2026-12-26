"""SQLite catalog. Transactions never span a Wine subprocess or a UI prompt."""

import os
import sqlite3
import stat
from contextlib import contextmanager

from .common import Paths, Problem

SCHEMA = """
CREATE TABLE runtimes (
    id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, loader TEXT NOT NULL, server TEXT NOT NULL
);
INSERT INTO runtimes VALUES ('system', 'system', '', '');
CREATE TABLE environments (
    id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE,
    runtime TEXT NOT NULL REFERENCES runtimes(id),
    arch TEXT NOT NULL CHECK(arch IN ('win32','win64')),
    windows TEXT NOT NULL CHECK(windows IN ('win10','win11')),
    phase TEXT NOT NULL DEFAULT 'new' CHECK(phase IN ('new','preparing','ready','failed','purging')),
    version TEXT NOT NULL DEFAULT '', device INTEGER, inode INTEGER,
    archived INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT ''
);
CREATE TABLE apps (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL UNIQUE,
    environment TEXT NOT NULL REFERENCES environments(id) ON DELETE CASCADE,
    arch TEXT NOT NULL, cwd TEXT NOT NULL, args TEXT NOT NULL,
    folder TEXT, trusted TEXT NOT NULL DEFAULT ''
);
CREATE INDEX apps_by_env ON apps(environment);
CREATE TABLE jobs (
    id TEXT PRIMARY KEY, environment TEXT NOT NULL, env_name TEXT NOT NULL,
    app TEXT, title TEXT NOT NULL, path TEXT NOT NULL, kind TEXT NOT NULL,
    started REAL NOT NULL, ended REAL, phase TEXT NOT NULL, pid INTEGER,
    code INTEGER, error TEXT NOT NULL DEFAULT '', fingerprint TEXT NOT NULL DEFAULT ''
);
CREATE INDEX jobs_recent ON jobs(started DESC);
CREATE INDEX jobs_env ON jobs(environment, started DESC);
CREATE INDEX jobs_active ON jobs(environment) WHERE ended IS NULL;
PRAGMA user_version = 1;
"""


class Store:
    def __init__(self):
        self.paths = Paths.current()
        self.filename = self.paths.data / "catalog.sqlite3"
        if os.path.lexists(self.filename):
            st = self.filename.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_uid != os.getuid():
                raise Problem("カタログには本人が所有する、リンクのない通常ファイルが必要です。")
            if stat.S_IMODE(st.st_mode) != 0o600:
                os.chmod(self.filename, 0o600)
            # Even IF NOT EXISTS takes a writer through SQLite's commit path.
            # Don't serialize a new reader with the UI or a running worker.
            with self.transaction() as db:
                if db.execute("PRAGMA user_version").fetchone()[0] == 1:
                    tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'")
                    required = {"preferences", "games", "game_mode", "app_controls", "file_sets", "file_set_entries"}
                    if required <= {row[0] for row in tables}:
                        return
        # Another launcher may have completed initialization since our read.
        with self.transaction(write=True) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                for statement in SCHEMA.split(";"):
                    if statement.strip():
                        db.execute(statement)
            elif version != 1:
                raise Problem(f"カタログ形式 {version} に対応する WinHarbor を使用してください。")
            # These additions leave every 1.0 table and existing association intact.
            db.execute("CREATE TABLE IF NOT EXISTS preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS games (id TEXT PRIMARY KEY, name TEXT NOT NULL, "
                       "platform TEXT NOT NULL CHECK(platform IN ('steam','xbox')), target TEXT NOT NULL, "
                       "UNIQUE(platform,target))")
            db.execute("CREATE TABLE IF NOT EXISTS game_mode (app TEXT PRIMARY KEY "
                       "REFERENCES apps(id) ON DELETE CASCADE)")
            db.execute("CREATE TABLE IF NOT EXISTS app_controls (app TEXT PRIMARY KEY "
                       "REFERENCES apps(id) ON DELETE CASCADE)")
            db.execute("CREATE TABLE IF NOT EXISTS file_sets (id TEXT PRIMARY KEY, "
                       "name TEXT NOT NULL UNIQUE, revision INTEGER NOT NULL)")
            # Keep the original target visible for repair if an app is removed.
            db.execute("CREATE TABLE IF NOT EXISTS file_set_entries ("
                       "set_id TEXT NOT NULL REFERENCES file_sets(id) ON DELETE CASCADE, "
                       "path TEXT NOT NULL, app_id TEXT NOT NULL, app_name TEXT NOT NULL, "
                       "app_path TEXT NOT NULL, fingerprint TEXT NOT NULL, PRIMARY KEY(set_id, path))")
        os.chmod(self.filename, 0o600)

    @contextmanager
    def transaction(self, *, write=False):
        db = sqlite3.connect(self.filename, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except sqlite3.IntegrityError as exc:
            raise Problem(f"登録済みの名前・パス、または参照先を確認してください（{exc}）。") from exc
        finally:
            # close also rolls back an interrupted transaction
            db.close()

    def query(self, statement, *args):
        with self.transaction() as db:
            return [dict(row) for row in db.execute(statement, args)]

    def execute(self, statement, *args):
        with self.transaction(write=True) as db:
            return db.execute(statement, args).rowcount

    @staticmethod
    def preference(db, key, default=""):
        row = db.execute("SELECT value FROM preferences WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    @staticmethod
    def set_preference(db, key, value):
        db.execute("INSERT INTO preferences VALUES (?,?) ON CONFLICT(key) "
                   "DO UPDATE SET value=excluded.value", (key, value))

    def get(self, table, key, *, db=None, include_archived=False):
        if db is None:
            with self.transaction() as conn:
                return self.get(table, key, db=conn, include_archived=include_archived)
        conditions = {
            "environments": "id = :key OR name = :key",
            "apps": "id = :key OR name = :key OR path = :key",
            "runtimes": "id = :key OR name = :key",
            "jobs": "id = :key",
        }
        rows = db.execute(f"SELECT * FROM {table} WHERE {conditions[table]}", {"key": key}).fetchall()
        if not rows:
            raise Problem(f"指定した登録がありません（{table}）: {key}")
        if len(rows) > 1:
            raise Problem(f"同名の登録が複数あります。ID で指定してください: {key}")
        row = dict(rows[0])
        if table == "apps":
            row["game"] = bool(db.execute("SELECT 1 FROM game_mode WHERE app=?", (row["id"],)).fetchone())
            row["app_controls"] = bool(db.execute("SELECT 1 FROM app_controls WHERE app=?", (row["id"],)).fetchone())
        if row.get("archived") and not include_archived:
            raise Problem("この環境は削除済みです。復元してから使用してください。")
        return row

    def update_job(self, key, **values):
        assignments = ", ".join(f"{column}=?" for column in values)
        self.execute(f"UPDATE jobs SET {assignments} WHERE id=? AND ended IS NULL",
                     *values.values(), key)
