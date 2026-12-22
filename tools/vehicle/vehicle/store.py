"""The cars this device has met, their snapshots, and the settings: one SQLite file."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS cars (id INTEGER PRIMARY KEY, vin TEXT NOT NULL DEFAULT '', name TEXT NOT NULL, make TEXT NOT NULL DEFAULT '', year INTEGER, facts TEXT NOT NULL DEFAULT '{}', seen REAL NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS cars_vin ON cars(vin) WHERE vin != '';
CREATE TABLE IF NOT EXISTS snapshots (id INTEGER PRIMARY KEY, car INTEGER NOT NULL, t REAL NOT NULL, why TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', brief TEXT NOT NULL, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS snapshots_car ON snapshots(car, t);
CREATE TABLE IF NOT EXISTS notes (car INTEGER NOT NULL, code TEXT NOT NULL, text TEXT NOT NULL, t REAL NOT NULL, PRIMARY KEY (car, code));
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
DEFAULTS = {"us": True, "agreed": False, "dbc": "", "tiles": []}
KEEP = 200       # snapshots of one car


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)
        self._settings = {**DEFAULTS, **{k: json.loads(v) for k, v in self.db.execute("SELECT key, value FROM settings")}}

    def close(self) -> None:
        with self.lock:
            self.db.close()

    def _all(self, sql: str, *args) -> list[tuple]:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def _run(self, sql: str, *args) -> int:
        with self.lock:
            return self.db.execute(sql, args).lastrowid

    # Settings
    def get(self, key: str):
        return self._settings[key]

    def set(self, key: str, value) -> None:
        self._settings[key] = value
        self._run("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", key, json.dumps(value))

    # Cars
    def cars(self) -> list[dict]:
        rows = self._all("SELECT c.id, c.vin, c.name, c.make, c.year, c.facts, c.seen, (SELECT COUNT(*) FROM snapshots s WHERE s.car = c.id) FROM cars c ORDER BY c.seen DESC LIMIT 200")
        return [{"id": r[0], "vin": r[1], "name": r[2], "make": r[3], "year": r[4], "facts": json.loads(r[5]), "seen": r[6], "snapshots": r[7]} for r in rows]

    def car(self, ident: int) -> dict | None:
        return next((c for c in self.cars() if c["id"] == ident), None)

    def meet(self, vin: str, name: str, make: str, year: int | None) -> int:
        """The car with this VIN, made when it is new. A car that gives no VIN is a new one each time a person says so."""
        if vin:
            got = self._all("SELECT id FROM cars WHERE vin = ?", vin)
            if got:
                self._run("UPDATE cars SET seen = ? WHERE id = ?", time.time(), got[0][0])
                return got[0][0]
        return self._run("INSERT INTO cars (vin, name, make, year, seen) VALUES (?, ?, ?, ?, ?)", vin, name[:60], make, year, time.time())

    def edit(self, ident: int, **values) -> None:
        for key in values:
            if key not in ("name", "facts", "make", "year", "seen"):
                raise KeyError(key)
            self._run(f"UPDATE cars SET {key} = ? WHERE id = ?", json.dumps(values[key]) if key == "facts" else values[key], ident)

    def forget(self, ident: int) -> None:
        for sql in ("DELETE FROM snapshots WHERE car = ?", "DELETE FROM notes WHERE car = ?", "DELETE FROM cars WHERE id = ?"):
            self._run(sql, ident)

    # Snapshots
    def snapshot(self, car: int, why: str, data: dict, t: float | None = None) -> int:
        # What a list shows is kept by itself: a hundred whole snapshots take a second to read.
        brief = {"answer": data["verdict"]["answer"], "tone": data["verdict"]["tone"], "codes": [c["code"] for c in data["codes"]], "odometer": (data.get("values") or {}).get("A6")}
        got = self._run("INSERT INTO snapshots (car, t, why, brief, data) VALUES (?, ?, ?, ?, ?)", car, t or time.time(), why[:60], json.dumps(brief), json.dumps(data, separators=(",", ":")))
        self._run("DELETE FROM snapshots WHERE car = ? AND id NOT IN (SELECT id FROM snapshots WHERE car = ? ORDER BY t DESC LIMIT ?)", car, car, KEEP)
        return got

    def snapshots(self, car: int) -> list[dict]:
        rows = self._all("SELECT id, t, why, note, brief FROM snapshots WHERE car = ? ORDER BY t DESC LIMIT ?", car, KEEP)
        return [{"id": i, "t": t, "why": why, "note": note, **json.loads(brief)} for i, t, why, note, brief in rows]

    def one(self, ident: int) -> dict | None:
        got = self._all("SELECT id, car, t, why, note, data FROM snapshots WHERE id = ?", ident)
        return {"id": got[0][0], "car": got[0][1], "t": got[0][2], "why": got[0][3], "note": got[0][4], **json.loads(got[0][5])} if got else None

    def before(self, car: int, t: float) -> dict | None:
        got = self._all("SELECT id FROM snapshots WHERE car = ? AND t < ? ORDER BY t DESC LIMIT 1", car, t)
        return self.one(got[0][0]) if got else None

    def remark(self, ident: int, note: str) -> None:
        self._run("UPDATE snapshots SET note = ? WHERE id = ?", note, ident)

    def drop(self, ident: int) -> None:
        self._run("DELETE FROM snapshots WHERE id = ?", ident)

    # What a code turned out to be on this car
    def notes(self, car: int) -> dict[str, str]:
        return dict(self._all("SELECT code, text FROM notes WHERE car = ?", car))

    def note(self, car: int, code: str, text: str) -> None:
        if text:
            self._run("INSERT INTO notes (car, code, text, t) VALUES (?, ?, ?, ?) ON CONFLICT(car, code) DO UPDATE SET text=excluded.text, t=excluded.t", car, code, text, time.time())
        else:
            self._run("DELETE FROM notes WHERE car = ? AND code = ?", car, code)
