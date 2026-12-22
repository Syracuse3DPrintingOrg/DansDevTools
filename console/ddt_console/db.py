"""SQLite: one short connection per request or job. The schema is created and
upgraded in place by numbered steps in SCHEMA."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime

from .config import get_settings

SCHEMA = [
    """
    CREATE TABLE devices (
        id INTEGER PRIMARY KEY,
        slug TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'dev',
        kind TEXT NOT NULL DEFAULT 'pi',
        address TEXT NOT NULL,
        ssh_user TEXT NOT NULL DEFAULT '',
        ssh_port INTEGER NOT NULL DEFAULT 22,
        ssh_key TEXT NOT NULL DEFAULT 'ssh_key',
        probe_port INTEGER NOT NULL DEFAULT 22,
        ota_port INTEGER NOT NULL DEFAULT 3232,
        ota_secret TEXT NOT NULL DEFAULT '',
        ota_noise_secret TEXT NOT NULL DEFAULT '',
        config TEXT NOT NULL DEFAULT '{}',
        online INTEGER NOT NULL DEFAULT 0,
        last_seen TEXT,
        last_checked TEXT,
        facts TEXT,
        facts_at TEXT,
        facts_error TEXT,
        created TEXT NOT NULL
    );
    CREATE TABLE tools (
        name TEXT PRIMARY KEY,
        manifest TEXT NOT NULL,
        updated TEXT NOT NULL
    );
    CREATE TABLE builds (
        id INTEGER PRIMARY KEY,
        tool TEXT NOT NULL REFERENCES tools(name) ON DELETE CASCADE,
        meta TEXT NOT NULL,
        file TEXT NOT NULL,
        size INTEGER NOT NULL,
        created TEXT NOT NULL,
        by TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE jobs (
        id INTEGER PRIMARY KEY,
        action TEXT NOT NULL,
        device_id INTEGER REFERENCES devices(id) ON DELETE SET NULL,
        device_name TEXT NOT NULL DEFAULT '',
        tool TEXT NOT NULL DEFAULT '',
        build_id INTEGER,
        state TEXT NOT NULL DEFAULT 'queued',
        log TEXT NOT NULL DEFAULT '',
        created TEXT NOT NULL,
        started TEXT,
        finished TEXT,
        by TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX jobs_device ON jobs(device_id, id);
    CREATE INDEX jobs_tool ON jobs(tool, id);
    CREATE TABLE health (
        device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
        tool TEXT NOT NULL,
        ok INTEGER NOT NULL,
        detail TEXT NOT NULL DEFAULT '',
        checked TEXT NOT NULL,
        PRIMARY KEY (device_id, tool)
    );
    """,
    """
    CREATE TABLE addons (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        category TEXT NOT NULL DEFAULT 'other',
        usb TEXT NOT NULL DEFAULT '',
        quantity INTEGER NOT NULL DEFAULT 1,
        location TEXT NOT NULL DEFAULT '',
        device_id INTEGER REFERENCES devices(id) ON DELETE SET NULL,
        source TEXT NOT NULL DEFAULT '',
        notes TEXT NOT NULL DEFAULT '',
        created TEXT NOT NULL,
        updated TEXT NOT NULL
    );
    CREATE INDEX addons_device ON addons(device_id);
    """,
    """
    ALTER TABLE tools ADD COLUMN catalog TEXT NOT NULL DEFAULT '';
    ALTER TABLE addons ADD COLUMN adapter TEXT NOT NULL DEFAULT '';
    CREATE TABLE upstream (
        tool TEXT PRIMARY KEY,
        remote TEXT NOT NULL DEFAULT '',
        ref TEXT NOT NULL DEFAULT '',
        head TEXT NOT NULL DEFAULT '',
        error TEXT NOT NULL DEFAULT '',
        checked TEXT NOT NULL
    );
    CREATE TABLE requests (
        id INTEGER PRIMARY KEY,
        tool TEXT NOT NULL,
        action TEXT NOT NULL DEFAULT 'publish',
        state TEXT NOT NULL DEFAULT 'pending',
        note TEXT NOT NULL DEFAULT '',
        created TEXT NOT NULL,
        by TEXT NOT NULL DEFAULT '',
        done TEXT
    );
    CREATE INDEX requests_state ON requests(state, id);
    """,
    """
    ALTER TABLE jobs ADD COLUMN params TEXT NOT NULL DEFAULT '';
    """,
    """
    ALTER TABLE health ADD COLUMN local INTEGER NOT NULL DEFAULT 0;
    """,
    """
    CREATE TABLE settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE sessions (digest TEXT PRIMARY KEY, expires INTEGER NOT NULL);
    """,
]


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect() -> sqlite3.Connection:
    settings = get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.db_path, timeout=10, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=10000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def session():
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def get_db():
    with session() as conn:
        yield conn


def setting(conn: sqlite3.Connection, name: str) -> str:
    row = conn.execute("SELECT value FROM settings WHERE name=?", (name,)).fetchone()
    return row["value"] if row else ""


def save_setting(conn: sqlite3.Connection, name: str, value: str) -> None:
    conn.execute("INSERT INTO settings (name, value) VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value=excluded.value", (name, value))


def migrate() -> int:
    with session() as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        for number, script in enumerate(SCHEMA[version:], start=version + 1):
            conn.executescript("BEGIN;" + script + f"PRAGMA user_version={number}; COMMIT;")
        return conn.execute("PRAGMA user_version").fetchone()[0]


def loads(text: str | None, default):
    if not text:
        return default
    try:
        return json.loads(text)
    except ValueError:
        return default
