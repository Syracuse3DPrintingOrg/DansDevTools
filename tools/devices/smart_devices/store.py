"""What the tool remembers: the devices, what it did to them, their backups, recipes and settings. One SQLite file."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS devices (key TEXT PRIMARY KEY, last REAL NOT NULL, info TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY, t REAL NOT NULL, key TEXT NOT NULL, title TEXT NOT NULL, says TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS backups (id INTEGER PRIMARY KEY, t REAL NOT NULL, key TEXT NOT NULL, info TEXT NOT NULL, config TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS recipes (id INTEGER PRIMARY KEY, name TEXT NOT NULL, settings TEXT NOT NULL);
"""
KEEP_DEVICES, KEEP_HISTORY, KEEP_BACKUPS, EACH = 1000, 5000, 2000, 10
DEFAULTS = {"watch": 5, "releases": True, "label": {"server": "", "printer": "", "printer_name": "", "design": "", "design_name": ""},
            "broker": {"host": "", "port": 1883, "tls": False, "user": "", "topics": "#", "discovery": "homeassistant"}}


class Store:
    def __init__(self, path: Path | str) -> None:
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        if isinstance(path, Path):              # a Tasmota backup holds its Wi-Fi password
            path.chmod(0o600)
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

    # Settings ------------------------------------------------------------------------------------------

    def setting(self, key: str):
        found = self._all("SELECT value FROM settings WHERE key = ?", key)
        value, default = json.loads(found[0]["value"]) if found else None, DEFAULTS.get(key)
        if isinstance(default, dict):
            return {**default, **(value if isinstance(value, dict) else {})}
        return default if value is None else value

    def set(self, key: str, value) -> None:
        self._do("INSERT INTO settings VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", key, json.dumps(value))

    # Devices -------------------------------------------------------------------------------------------

    def devices(self) -> list[dict]:
        return [{"key": r["key"], **json.loads(r["info"])} for r in self._all("SELECT key, info FROM devices ORDER BY last DESC LIMIT ?", KEEP_DEVICES)]

    def save_device(self, key: str, last: float, info: dict) -> None:
        self._do("INSERT INTO devices VALUES (?, ?, ?) ON CONFLICT(key) DO UPDATE SET last = excluded.last, info = excluded.info", key, last, json.dumps(info))

    def forget_device(self, key: str) -> None:
        self._do("DELETE FROM devices WHERE key = ?", key)

    # What was done -------------------------------------------------------------------------------------

    def wrote(self, key: str, title: str, says: str) -> None:
        ident = self._do("INSERT INTO history (t, key, title, says) VALUES (?, ?, ?, ?)", time.time(), key, title[:120], says[:300])
        if ident % 50 == 0:
            self._do("DELETE FROM history WHERE id <= ?", ident - KEEP_HISTORY)

    def history(self, key: str = "", most: int = 300) -> list[dict]:
        if key:
            return self._all("SELECT t, title, says FROM history WHERE key = ? ORDER BY id DESC LIMIT ?", key, most)
        return self._all("SELECT t, title, says FROM history ORDER BY id DESC LIMIT ?", most)

    # Backups -------------------------------------------------------------------------------------------

    def add_backup(self, key: str, info: dict, config: dict) -> int:
        """Keeps one, unless it is the same as the last. The last ten of each device stay."""
        text = json.dumps(config, sort_keys=True)
        last = self._all("SELECT id, config FROM backups WHERE key = ? ORDER BY id DESC LIMIT 1", key)
        if last and last[0]["config"] == text:
            self._do("UPDATE backups SET t = ?, info = ? WHERE id = ?", time.time(), json.dumps(info), last[0]["id"])
            return last[0]["id"]
        ident = self._do("INSERT INTO backups (t, key, info, config) VALUES (?, ?, ?, ?)", time.time(), key, json.dumps(info), text)
        self._do("DELETE FROM backups WHERE key = ? AND id NOT IN (SELECT id FROM backups WHERE key = ? ORDER BY id DESC LIMIT ?)", key, key, EACH)
        self._do("DELETE FROM backups WHERE id NOT IN (SELECT id FROM backups ORDER BY id DESC LIMIT ?)", KEEP_BACKUPS)
        return ident

    def backups(self, key: str = "") -> list[dict]:
        where, args = ("WHERE key = ?", (key,)) if key else ("", ())
        return [{"id": r["id"], "t": r["t"], "key": r["key"], "size": r["size"], **json.loads(r["info"])}
                for r in self._all(f"SELECT id, t, key, info, length(config) AS size FROM backups {where} ORDER BY t DESC LIMIT ?", *args, KEEP_BACKUPS)]

    def backup(self, ident: int) -> dict | None:
        found = self._all("SELECT id, t, key, info, config FROM backups WHERE id = ?", ident)
        return {"id": ident, "t": found[0]["t"], "key": found[0]["key"], **json.loads(found[0]["info"]), "config": json.loads(found[0]["config"])} if found else None

    def delete_backup(self, ident: int) -> None:
        self._do("DELETE FROM backups WHERE id = ?", ident)

    # Recipes -------------------------------------------------------------------------------------------

    def recipes(self) -> list[dict]:
        return [{"id": r["id"], "name": r["name"], "settings": json.loads(r["settings"])} for r in self._all("SELECT * FROM recipes ORDER BY name LIMIT 100")]

    def save_recipe(self, ident: int | None, name: str, settings: dict) -> int:
        if ident:
            self._do("UPDATE recipes SET name = ?, settings = ? WHERE id = ?", name, json.dumps(settings), ident)
            return ident
        return self._do("INSERT INTO recipes (name, settings) VALUES (?, ?)", name, json.dumps(settings))

    def delete_recipe(self, ident: int) -> None:
        self._do("DELETE FROM recipes WHERE id = ?", ident)
