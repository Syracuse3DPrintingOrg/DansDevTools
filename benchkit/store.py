"""A small SQLite log for a bench tool: numeric samples and timestamped events (frames, faults).

WAL mode, one lock, one connection. Reads come back downsampled to at most
`points` rows so a page never gets a month of samples at once. Everything is
kept for `keep_days` and pruned on the hour.
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (ts REAL NOT NULL, series TEXT NOT NULL, value REAL NOT NULL);
CREATE INDEX IF NOT EXISTS samples_series ON samples(series, ts);
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, ts REAL NOT NULL, source TEXT NOT NULL,
    kind TEXT NOT NULL, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
CREATE INDEX IF NOT EXISTS events_source ON events(source, ts);
"""


def iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(ts)) + f".{int(ts % 1 * 1000):03d}Z"


class Log:
    def __init__(self, path: Path, keep_days: float = 30) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.keep = keep_days * 86400
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        self._db.execute("PRAGMA journal_mode=WAL")
        # NORMAL is safe with WAL (a power cut loses at most the last commits, never the file) and keeps
        # up with a busy bus on an SD card, where FULL fsyncs every insert.
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(SCHEMA)
        self._pruned = 0.0

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _maybe_prune(self, now: float) -> None:
        if now - self._pruned < 3600:
            return
        self._pruned = now
        cutoff = now - self.keep
        self._db.execute("DELETE FROM samples WHERE ts < ?", (cutoff,))
        self._db.execute("DELETE FROM events WHERE ts < ?", (cutoff,))

    def add_samples(self, rows: list[tuple[float, str, float]]) -> None:
        if not rows:
            return
        with self._lock:
            self._db.execute("BEGIN")
            self._db.executemany("INSERT INTO samples (ts, series, value) VALUES (?, ?, ?)", rows)
            self._db.execute("COMMIT")
            self._maybe_prune(time.time())

    def add_event(self, source: str, kind: str, data: dict, ts: float | None = None) -> int:
        with self._lock:
            cur = self._db.execute("INSERT INTO events (ts, source, kind, data) VALUES (?, ?, ?, ?)",
                                   (ts or time.time(), source[:80], kind[:40], json.dumps(data, default=str)[:65536]))
            self._maybe_prune(time.time())
            return cur.lastrowid

    def series(self) -> list[str]:
        with self._lock:
            return [r[0] for r in self._db.execute("SELECT DISTINCT series FROM samples ORDER BY series")]

    def samples(self, series: list[str], since: float, until: float | None = None, points: int = 2000) -> dict:
        """{series: [[ts, value], ...]} downsampled by averaging into equal time buckets."""
        until = until or time.time()
        span = max(until - since, 1.0)
        bucket = max(span / max(points, 10), 0.0)
        out: dict[str, list] = {}
        with self._lock:
            for name in series[:50]:
                if bucket <= 1:
                    rows = self._db.execute("SELECT ts, value FROM samples WHERE series=? AND ts BETWEEN ? AND ? "
                                            "ORDER BY ts", (name, since, until)).fetchall()
                else:
                    rows = self._db.execute(
                        "SELECT MIN(ts), AVG(value) FROM samples WHERE series=? AND ts BETWEEN ? AND ? "
                        "GROUP BY CAST((ts - ?) / ? AS INTEGER) ORDER BY 1", (name, since, until, since, bucket)
                    ).fetchall()
                out[name] = [[round(t, 3), v] for t, v in rows]
        return out

    def events(self, since_id: int = 0, source: str = "", kind: str = "", limit: int = 500) -> list[dict]:
        sql, args = "SELECT id, ts, source, kind, data FROM events WHERE id > ?", [since_id]
        if source:
            sql += " AND source=?"
            args.append(source)
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(min(max(limit, 1), 5000))
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [{"id": r[0], "ts": r[1], "time": iso(r[1]), "source": r[2], "kind": r[3], "data": json.loads(r[4])}
                for r in reversed(rows)]

    def samples_csv(self, series: list[str], since: float, until: float | None = None) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["time_utc", "series", "value"])
        until = until or time.time()
        with self._lock:
            for name in series[:50]:
                for ts, value in self._db.execute("SELECT ts, value FROM samples WHERE series=? AND ts BETWEEN ? AND ? "
                                                  "ORDER BY ts", (name, since, until)):
                    writer.writerow([iso(ts), name, value])
        return buf.getvalue()

    def events_csv(self, since: float, source: str = "") -> str:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["time_utc", "source", "kind", "data"])
        sql, args = "SELECT ts, source, kind, data FROM events WHERE ts >= ?", [since]
        if source:
            sql += " AND source=?"
            args.append(source)
        with self._lock:
            for ts, src, kind, data in self._db.execute(sql + " ORDER BY ts LIMIT 200000", args):
                writer.writerow([iso(ts), src, kind, data])
        return buf.getvalue()
