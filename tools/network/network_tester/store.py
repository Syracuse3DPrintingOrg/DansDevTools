"""What the tool remembers: networks, the devices on each, earlier checks and the settings. One SQLite file."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS networks (id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', subnet TEXT NOT NULL,
    gateway TEXT NOT NULL, first REAL NOT NULL, last REAL NOT NULL, sweeps INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS devices (network TEXT NOT NULL, key TEXT NOT NULL, ip TEXT NOT NULL, mac TEXT NOT NULL,
    first REAL NOT NULL, last REAL NOT NULL, looked REAL NOT NULL DEFAULT 0, name TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '', new INTEGER NOT NULL DEFAULT 0, facts TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (network, key));
CREATE TABLE IF NOT EXISTS checks (id INTEGER PRIMARY KEY, network TEXT NOT NULL, t REAL NOT NULL, tone TEXT NOT NULL,
    says TEXT NOT NULL, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tests (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, t REAL NOT NULL, tone TEXT NOT NULL,
    title TEXT NOT NULL, says TEXT NOT NULL, result TEXT NOT NULL);
"""
KEEP_TESTS = 2000
KEEP_CHECKS, KEEP_NETWORKS, KEEP_DEVICES = 200, 40, 2000
DEFAULTS = {"iface": "", "auto_check": True, "watch": False, "ping": ["gateway", "1.1.1.1"], "profiles": [], "switches": []}


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        with self.lock:
            self.db.close()

    def _all(self, sql: str, *args) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args)]

    def _do(self, sql: str, *args) -> int:
        with self.lock:
            return self.db.execute(sql, args).lastrowid or 0

    # Settings ------------------------------------------------------------------------------

    def settings(self) -> dict:
        out = dict(DEFAULTS)
        for row in self._all("SELECT key, value FROM settings"):
            if row["key"] in DEFAULTS:
                try:
                    out[row["key"]] = json.loads(row["value"])
                except ValueError:
                    pass
        return out

    def set(self, key: str, value) -> None:
        self._do("INSERT INTO settings VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 key, json.dumps(value))

    # Networks --------------------------------------------------------------------------------

    def network(self, ident: str, subnet: str, gateway: str) -> dict:
        now = time.time()
        self._do("INSERT INTO networks (id, subnet, gateway, first, last) VALUES (?, ?, ?, ?, ?) "
                 "ON CONFLICT(id) DO UPDATE SET last = excluded.last", ident, subnet, gateway, now, now)
        old = self._all("SELECT id FROM networks ORDER BY last DESC LIMIT -1 OFFSET ?", KEEP_NETWORKS)
        for row in old:
            self._do("DELETE FROM devices WHERE network = ?", row["id"])
            self._do("DELETE FROM networks WHERE id = ?", row["id"])
        return self._all("SELECT * FROM networks WHERE id = ?", ident)[0]

    def network_name(self, ident: str) -> str:
        found = self._all("SELECT name FROM networks WHERE id = ?", ident)
        return found[0]["name"] if found else ""

    def rename_network(self, ident: str, name: str) -> None:
        self._do("UPDATE networks SET name = ? WHERE id = ?", name, ident)

    def swept(self, ident: str) -> None:
        self._do("UPDATE networks SET sweeps = sweeps + 1 WHERE id = ?", ident)

    def never_swept(self, ident: str) -> bool:
        return not self._all("SELECT 1 FROM networks WHERE id = ? AND sweeps > 0", ident)

    # Devices ---------------------------------------------------------------------------------

    def devices(self, network: str) -> dict[str, dict]:
        out = {}
        for row in self._all("SELECT * FROM devices WHERE network = ?", network):
            try:
                row["facts"] = json.loads(row["facts"])
            except ValueError:
                row["facts"] = {}
            row["new"] = bool(row["new"])
            out[row["key"]] = row
        return out

    def save_device(self, d: dict) -> None:
        self._do("INSERT INTO devices (network, key, ip, mac, first, last, looked, name, note, new, facts) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(network, key) DO UPDATE SET ip = excluded.ip, "
                 "mac = excluded.mac, last = excluded.last, looked = excluded.looked, name = excluded.name, "
                 "note = excluded.note, new = excluded.new, facts = excluded.facts",
                 d["network"], d["key"], d["ip"], d["mac"], d["first"], d["last"], d["looked"], d["name"], d["note"],
                 int(d["new"]), json.dumps(d["facts"]))

    def forget_device(self, network: str, key: str) -> None:
        self._do("DELETE FROM devices WHERE network = ? AND key = ?", network, key)

    # Checks ----------------------------------------------------------------------------------

    def add_check(self, network: str, result: dict) -> int:
        ident = self._do("INSERT INTO checks (network, t, tone, says, result) VALUES (?, ?, ?, ?, ?)", network,
                         result["t"], result["tone"], result["says"], json.dumps(result))
        self._do("DELETE FROM checks WHERE id <= ?", ident - KEEP_CHECKS)
        return ident

    def checks(self) -> list[dict]:
        return self._all("SELECT c.id, c.t, c.tone, c.says, c.network, COALESCE(n.name, '') AS name, "
                         "COALESCE(n.subnet, '') AS subnet FROM checks c LEFT JOIN networks n ON n.id = c.network "
                         "ORDER BY c.id DESC LIMIT ?", KEEP_CHECKS)

    def check(self, ident: int) -> dict | None:
        found = self._all("SELECT id, network, result FROM checks WHERE id = ?", ident)
        return {**json.loads(found[0]["result"]), "id": found[0]["id"], "network": found[0]["network"]} if found else None

    def check_before(self, network: str, ident: int) -> dict | None:
        found = self._all("SELECT id FROM checks WHERE network = ? AND id < ? ORDER BY id DESC LIMIT 1", network, ident)
        return self.check(found[0]["id"]) if found else None

    def clear_checks(self) -> None:
        self._do("DELETE FROM checks")

    # AutoTests and performance tests ---------------------------------------------------------------

    def add_test(self, kind: str, title: str, result: dict) -> int:
        ident = self._do("INSERT INTO tests (kind, t, tone, title, says, result) VALUES (?, ?, ?, ?, ?, ?)", kind, result["t"], result["tone"], title, result["says"], json.dumps(result))
        self._do("DELETE FROM tests WHERE id <= ?", ident - KEEP_TESTS)
        return ident

    def tests(self, kind: str) -> list[dict]:
        return self._all("SELECT id, t, tone, title, says FROM tests WHERE kind = ? ORDER BY id DESC", kind)

    def test(self, ident: int) -> dict | None:
        found = self._all("SELECT id, title, result FROM tests WHERE id = ?", ident)
        return {**json.loads(found[0]["result"]), "id": found[0]["id"], "title": found[0]["title"]} if found else None

    def clear_tests(self, kind: str) -> None:
        self._do("DELETE FROM tests WHERE kind = ?", kind)
