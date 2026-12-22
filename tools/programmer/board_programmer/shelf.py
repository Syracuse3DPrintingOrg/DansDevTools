"""What the device keeps: firmware files, backups and the history. SQLite, and the files beside it."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import shutil
import sqlite3
import threading
import time
import uuid
from pathlib import Path

from . import images, known

KEEP_FREE = 512 * 1024 * 1024
MOST_HISTORY = 5000
SCHEMA = """
CREATE TABLE IF NOT EXISTS firmware (id TEXT PRIMARY KEY, added REAL NOT NULL, sha256 TEXT NOT NULL, info TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS backups (id TEXT PRIMARY KEY, added REAL NOT NULL, sha256 TEXT NOT NULL, info TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY, at REAL NOT NULL, info TEXT NOT NULL, log TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class ShelfError(ValueError):
    """Said to the person as it is."""


class Shelf:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        for name in ("firmware", "backups", "work"):
            (folder / name).mkdir(parents=True, exist_ok=True)
        for left in (folder / "work").iterdir():   # what a stopped job left behind
            if left.is_file():
                left.unlink()
        self.lock = threading.RLock()
        self.db = sqlite3.connect(folder / "programmer.sqlite", check_same_thread=False, isolation_level=None, timeout=10)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        with self.lock:
            self.db.close()

    def room(self, size: int) -> None:
        if shutil.disk_usage(self.folder).free < KEEP_FREE + size:
            raise ShelfError("The device's storage is nearly full. Delete old backups or firmware first.")

    def _rows(self, table: str) -> list[dict]:
        with self.lock:
            rows = self.db.execute(f"SELECT id, added, sha256, info FROM {table} ORDER BY added DESC LIMIT 2000").fetchall()
        return [{"id": r[0], "added": r[1], "sha256": r[2], **json.loads(r[3])} for r in rows]

    def _one(self, table: str, ident: str, what: str) -> dict:
        with self.lock:
            r = self.db.execute(f"SELECT id, added, sha256, info FROM {table} WHERE id=?", (str(ident)[:40],)).fetchone()
        if not r:
            raise ShelfError(f"That {what} is not here any more.")
        return {"id": r[0], "added": r[1], "sha256": r[2], **json.loads(r[3])}

    # Firmware ------------------------------------------------------------------------------

    def firmware(self) -> list[dict]:
        return self._rows("firmware")

    def get(self, ident: str) -> dict:
        return self._one("firmware", ident, "firmware")

    def add(self, name: str, data: bytes, **about) -> dict:
        """Read a file, keep it, and say what it is. The same file twice is the one already here."""
        got = images.read(name, data)
        return self.keep(name, got, hashlib.sha256(data).hexdigest(), **about)

    def keep(self, name: str, got: dict, sha: str, **about) -> dict:
        with self.lock:
            same = self.db.execute("SELECT id FROM firmware WHERE sha256=?", (sha,)).fetchone()
            if same:
                return {**self.get(same[0]), "again": True}
            size = sum(len(p["data"]) for p in got["parts"])
            self.room(size)
            ident = uuid.uuid4().hex[:12]
            folder = self.folder / "firmware" / ident
            folder.mkdir()
            parts = []
            for n, p in enumerate(got["parts"]):
                ext = {"uf2": "uf2", "pico": "uf2", "elf": "elf"}.get(got["kind"], "hex" if p["data"].lstrip()[:1] == b":" else "bin")
                (folder / f"{n}.{ext}").write_bytes(p["data"])
                parts.append({"offset": p["offset"], "name": p["name"][:120], "file": f"{n}.{ext}", "size": len(p["data"]),
                              "sha256": hashlib.sha256(p["data"]).hexdigest()})
            layout, bare = images.settings(got["parts"]) if got["kind"] == "esp" else ([], True)
            # How much flash a board has to have for it.
            needs = got["flash"] or got.get("size", 0) or (0 if got["kind"] in ("uf2", "pico") else size + (0 if got["whole"] else got["parts"][0]["offset"]))
            info = {"needs": needs, "layout": layout, "bare": bare, "file": name[:120], "title": about.pop("title", "") or title(name, got), "kind": got["kind"], "chips": got["chips"],
                    "version": got["version"], "firmware": got["firmware"], "project": got["project"], "built": got["built"], "note": got["note"],
                    "flash": got["flash"], "whole": got["whole"], "size": size, "parts": parts, "families": got.get("families", []), "unsure": got.get("unsure", False),
                    "source": "", "licence": "", "home": "", "checked": "", **{k: v for k, v in about.items() if v}}
            self.db.execute("INSERT INTO firmware VALUES (?,?,?,?)", (ident, time.time(), sha, json.dumps(info)))
            return self.get(ident)

    def paths(self, item: dict) -> list[tuple[int, Path]]:
        """Where each part goes and its file, after checking that the storage still holds what was put there."""
        out = []
        for p in item["parts"]:
            path = self.folder / "firmware" / item["id"] / p["file"]
            try:
                fine = hashlib.sha256(path.read_bytes()).hexdigest() == p["sha256"]
            except OSError:
                fine = False
            if not fine:
                raise ShelfError("This file has changed or gone since it was added, so it was not used. Delete it and add it again.")
            out.append((p["offset"], path))
        return out

    def edit(self, ident: str, values: dict) -> dict:
        item = self.get(ident)
        info = {k: v for k, v in item.items() if k not in ("id", "added", "sha256")}
        if "title" in values:
            t = " ".join(str(values["title"]).split())[:80]
            if not t:
                raise ShelfError("Give it a name.")
            info["title"] = t
        if "chips" in values:
            chips = values["chips"]
            if item["kind"] in ("esp", "pico") or not isinstance(chips, list) or not 1 <= len(chips) <= 4 or not all(c in known.FAMILY for c in chips):
                raise ShelfError("That chip does not suit this file.")
            info["chips"] = chips
            if item["kind"] in ("raw", "avr", "stm32"):
                fam = known.FAMILY[chips[0]]
                info["kind"] = {"Espressif": "esp", "AVR": "avr", "STM32": "stm32", "Nordic": "stm32"}.get(fam, item["kind"])
        if "offset" in values:
            at = values["offset"]
            if isinstance(at, bool) or not isinstance(at, int) or not 0 <= at <= 0xFFFFFFFF or at % 4 or len(item["parts"]) != 1:
                raise ShelfError("That is not a place in a chip's memory.")
            info["parts"], info["unsure"] = [{**item["parts"][0], "offset": at}], False
        with self.lock:
            self.db.execute("UPDATE firmware SET info=? WHERE id=?", (json.dumps(info), ident))
        return self.get(ident)

    def delete(self, ident: str) -> None:
        item = self.get(ident)
        with self.lock:
            self.db.execute("DELETE FROM firmware WHERE id=?", (item["id"],))
        shutil.rmtree(self.folder / "firmware" / item["id"], ignore_errors=True)

    # Backups -------------------------------------------------------------------------------

    def backups(self) -> list[dict]:
        return self._rows("backups")

    def backup(self, ident: str) -> dict:
        return self._one("backups", ident, "backup")

    def backup_path(self, item: dict) -> Path:
        return self.folder / "backups" / f"{item['id']}.bin"

    def work(self, end: str = "bin") -> Path:
        return self.folder / "work" / f"{uuid.uuid4().hex[:12]}.{end}"

    def keep_backup(self, path: Path, **info) -> dict:
        """Take in a file a job read from a board."""
        data = path.read_bytes()
        sha, ident = hashlib.sha256(data).hexdigest(), uuid.uuid4().hex[:12]
        path.replace(self.folder / "backups" / f"{ident}.bin")
        with self.lock:
            self.db.execute("INSERT INTO backups VALUES (?,?,?,?)", (ident, time.time(), sha, json.dumps({"note": "", "size": len(data), **info})))
        return self.backup(ident)

    def note(self, ident: str, text: str) -> dict:
        item = self.backup(ident)
        info = {k: v for k, v in item.items() if k not in ("id", "added", "sha256")}
        info["note"] = " ".join(str(text).split())[:200]
        with self.lock:
            self.db.execute("UPDATE backups SET info=? WHERE id=?", (json.dumps(info), ident))
        return self.backup(ident)

    def sound(self, item: dict) -> Path:
        """A backup's file, once its bytes have been checked against what was read from the board."""
        path = self.backup_path(item)
        try:
            fine = hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"]
        except OSError:
            fine = False
        if not fine:
            raise ShelfError("This backup's file is damaged or gone, so it was not used.")
        return path

    def delete_backup(self, ident: str) -> None:
        item = self.backup(ident)
        with self.lock:
            self.db.execute("DELETE FROM backups WHERE id=?", (item["id"],))
        self.backup_path(item).unlink(missing_ok=True)

    def compare(self, a: str, b: str) -> dict:
        """Where two backups differ, in 4 kB blocks, named by the partitions they fall in."""
        one, two = self.backup(a), self.backup(b)
        x, y = self.sound(one).read_bytes(), self.sound(two).read_bytes()
        table = images.partitions(x, images.TABLE_AT) or images.partitions(y, images.TABLE_AT) if one["kind"] == "esp" else []
        areas: dict[str, dict] = {}
        blocks, step = 0, 4096
        for at in range(0, max(len(x), len(y)), step):
            if x[at:at + step] == y[at:at + step]:
                continue
            blocks += 1
            part = next((p for p in table if p["offset"] <= at < p["offset"] + p["size"]), None)
            name = part["name"] if part else "Bootloader" if table and at < images.TABLE_AT else "Partition table" if table and at < images.TABLE_AT + 4096 else "Not in a partition" if table else "Memory"
            area = areas.setdefault(name, {"name": name, "from": at, "to": at + step, "bytes": 0})
            area["to"], area["bytes"] = at + step, area["bytes"] + step
        return {"same": not blocks, "bytes": blocks * step, "areas": list(areas.values())[:40], "sizes": [len(x), len(y)]}

    # History -------------------------------------------------------------------------------

    def record(self, info: dict, log: str) -> int:
        with self.lock:
            cur = self.db.execute("INSERT INTO history (at, info, log) VALUES (?,?,?)", (time.time(), json.dumps(info), log[-20_000:]))
            self.db.execute("DELETE FROM history WHERE id <= ?", (cur.lastrowid - MOST_HISTORY,))
            return cur.lastrowid

    def history(self, limit: int = 500, batch: str = "") -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT id, at, info FROM history ORDER BY id DESC LIMIT ?", (max(1, min(limit, MOST_HISTORY)),)).fetchall()
        out = [{"id": r[0], "at": r[1], **json.loads(r[2])} for r in rows]
        return [h for h in out if h.get("batch") == batch] if batch else out

    def history_log(self, ident: int) -> str:
        with self.lock:
            r = self.db.execute("SELECT log FROM history WHERE id=?", (ident,)).fetchone()
        if not r:
            raise ShelfError("That entry is not here any more.")
        return r[0]

    def history_csv(self, batch: str = "") -> str:
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["time_utc", "what", "result", "board", "chip", "mac", "firmware", "version", "sha256", "seconds", "says"])
        for h in reversed(self.history(MOST_HISTORY, batch)):
            row = [time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(h["at"])), h.get("kind"), h.get("result"), h.get("board"), h.get("chip"), h.get("mac"),
                   h.get("what"), h.get("version"), h.get("sha256"), h.get("seconds"), h.get("says")]
            # A board's own words end up here: a spreadsheet must not take them for a formula.
            w.writerow(["'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" and v else v for v in ("" if v is None else v for v in row)])
        return out.getvalue()

    # Settings ---------------------------------------------------------------------------------

    def setting(self, name: str, default=None):
        with self.lock:
            r = self.db.execute("SELECT value FROM settings WHERE name=?", (name,)).fetchone()
        return json.loads(r[0]) if r else default

    def set(self, name: str, value) -> None:
        with self.lock:
            self.db.execute("INSERT INTO settings VALUES (?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value", (name, json.dumps(value)))


def title(name: str, got: dict) -> str:
    """What to call a file: the firmware and its version when it says, else its own name."""
    known_as = got["firmware"] or got["project"]
    stem = name.rsplit("/", 1)[-1]
    for end in (".bin", ".uf2", ".hex", ".elf", ".zip"):
        stem = stem.removesuffix(end)
    if known_as and got["project"] and got["project"].lower() not in (known_as.lower(), "esphome-web"):
        known_as = f"{got['project']} ({known_as})" if got["firmware"] else known_as
    return (f"{known_as} {got['version']}".strip() if known_as else stem)[:80] or "Firmware"
