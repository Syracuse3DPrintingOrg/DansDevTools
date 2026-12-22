"""What this device remembers: the tags it has seen and the names people gave them, and a log of every change."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS tags (uid TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL, what TEXT NOT NULL,
    icon TEXT NOT NULL, state TEXT NOT NULL, message BLOB, first REAL NOT NULL, last REAL NOT NULL, times INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS log (id INTEGER PRIMARY KEY, at REAL NOT NULL, batch TEXT NOT NULL, action TEXT NOT NULL, uid TEXT NOT NULL,
    kind TEXT NOT NULL, result TEXT NOT NULL, what TEXT NOT NULL, says TEXT NOT NULL, seconds REAL NOT NULL);
CREATE INDEX IF NOT EXISTS log_batch ON log(batch);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
MOST_TAGS, MOST_LOG = 5000, 20000


class Book:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        self.db.row_factory = sqlite3.Row
        if str(path) != ":memory:":
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        with self.lock:
            self.db.close()

    def _all(self, sql: str, *args) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def _run(self, sql: str, *args) -> int:
        with self.lock:
            return self.db.execute(sql, args).rowcount

    # Tags ----------------------------------------------------------------------------------

    def seen(self, uid: str, kind: str, what: str, icon: str, state: str, message: bytes | None) -> None:
        now = time.time()
        with self.lock:
            self.db.execute("INSERT INTO tags (uid, kind, what, icon, state, message, first, last) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                            "ON CONFLICT(uid) DO UPDATE SET kind=excluded.kind, what=excluded.what, icon=excluded.icon, state=excluded.state, "
                            "message=excluded.message, times=times + (excluded.last - last > 5), last=excluded.last",
                            (uid, kind, what, icon, state, message, now, now))
            # A name is somebody's work: only tags without one make room.
            self.db.execute("DELETE FROM tags WHERE uid IN (SELECT uid FROM tags WHERE name='' ORDER BY last DESC LIMIT -1 OFFSET ?)", (MOST_TAGS,))

    def tags(self) -> list[dict]:
        rows = self._all("SELECT uid, name, kind, what, icon, state, message IS NOT NULL AS kept, first, last, times FROM tags ORDER BY last DESC LIMIT 10000")
        return [{**r, "kept": bool(r["kept"])} for r in rows]

    def tag(self, uid: str) -> dict | None:
        rows = self._all("SELECT * FROM tags WHERE uid=?", uid)
        return rows[0] if rows else None

    def name_of(self, uid: str) -> str:
        rows = self._all("SELECT name FROM tags WHERE uid=?", uid)
        return rows[0]["name"] if rows else ""

    def rename(self, uid: str, name: str) -> bool:
        return self._run("UPDATE tags SET name=? WHERE uid=?", name, uid) > 0

    def forget(self, uid: str) -> bool:
        return self._run("DELETE FROM tags WHERE uid=?", uid) > 0

    def tags_csv(self) -> str:
        rows = self._all("SELECT uid, name, kind, what, first, last, times FROM tags ORDER BY last DESC")
        return table(["uid", "name", "kind", "content", "first_seen_utc", "last_seen_utc", "times_seen"],
                     [[r["uid"], r["name"], r["kind"], r["what"], iso(r["first"]), iso(r["last"]), r["times"]] for r in rows])

    # The log -------------------------------------------------------------------------------

    def note(self, action: str, uid: str, kind: str, result: str, what: str, says: str, seconds: float, batch: str = "") -> None:
        with self.lock:
            self.db.execute("INSERT INTO log (at, batch, action, uid, kind, result, what, says, seconds) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (time.time(), batch, action, uid, kind, result, what[:300], says[:300], round(seconds, 2)))
            self.db.execute("DELETE FROM log WHERE id <= (SELECT MAX(id) FROM log) - ?", (MOST_LOG,))

    def log(self, batch: str = "", most: int = 300) -> list[dict]:
        if batch:
            return self._all("SELECT * FROM log WHERE batch=? ORDER BY id DESC LIMIT ?", batch, most)
        return self._all("SELECT * FROM log ORDER BY id DESC LIMIT ?", most)

    def log_csv(self, batch: str = "") -> str:
        rows = self.log(batch, MOST_LOG)[::-1]
        return table(["time_utc", "batch", "action", "uid", "kind", "result", "content", "note", "seconds"],
                     [[iso(r["at"]), r["batch"], r["action"], r["uid"], r["kind"], r["result"], r["what"], r["says"], r["seconds"]] for r in rows])

    # Settings ------------------------------------------------------------------------------

    def get(self, key: str, default=None):
        rows = self._all("SELECT value FROM settings WHERE key=?", key)
        return json.loads(rows[0]["value"]) if rows else default

    def set(self, key: str, value) -> None:
        self._run("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", key, json.dumps(value))


def iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def table(head: list[str], rows: list[list]) -> str:
    """CSV that a spreadsheet does not run: what came off a tag may begin with = or @."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(head)
    for row in rows:
        w.writerow(["'" + c if isinstance(c, str) and c[:1] in "=+-@\t\r" and c else c for c in row])
    return out.getvalue()
