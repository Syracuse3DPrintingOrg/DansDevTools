"""What the tool remembers: what was plugged and unplugged, what was done to which drive, and settings."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import threading
import time
from pathlib import Path

MOST_EVENTS, MOST_WORK = 3000, 2000


class Store:
    def __init__(self, path: Path | str) -> None:
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.lock = threading.Lock()
        self._works: list[dict] | None = None
        with self.lock, self.db:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS events (n INTEGER PRIMARY KEY, t REAL, kind TEXT, tone TEXT, title TEXT, text TEXT, path TEXT, times INTEGER DEFAULT 1);
                CREATE TABLE IF NOT EXISTS work (id TEXT PRIMARY KEY, t REAL, ended REAL, kind TEXT, state TEXT, view TEXT, drawn TEXT);
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);""")

    def close(self) -> None:
        self.db.close()

    # Events ------------------------------------------------------------------------------------

    def event(self, kind: str, title: str, text: str = "", tone: str = "", path: str = "", t: float | None = None) -> None:
        """One line of the log. The same thing again within a minute is counted, not repeated: a bad cable says it ten times a second."""
        t = t or time.time()
        with self.lock, self.db:
            last = self.db.execute("SELECT n FROM events WHERE kind = ? AND title = ? AND path = ? AND t > ? ORDER BY n DESC LIMIT 1", (kind, title, path, t - 60)).fetchone() if kind not in ("in", "out") else None
            if last:
                self.db.execute("UPDATE events SET times = times + 1, t = ? WHERE n = ?", (t, last[0]))
                return
            self.db.execute("INSERT INTO events (t, kind, tone, title, text, path) VALUES (?, ?, ?, ?, ?, ?)", (t, kind, tone, title[:120], text[:400], path))
            self.db.execute("DELETE FROM events WHERE n <= (SELECT MAX(n) FROM events) - ?", (MOST_EVENTS,))

    def events(self, most: int = 400) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT n, t, kind, tone, title, text, path, times FROM events ORDER BY t DESC, n DESC LIMIT ?", (most,)).fetchall()
        return [dict(zip(("n", "t", "kind", "tone", "title", "text", "path", "times"), r, strict=True)) for r in rows]

    # Work -----------------------------------------------------------------------------------------

    def work(self, view: dict) -> None:
        """Keep a piece of work. What its chart is drawn from is kept apart, so the list stays light."""
        drawn = {k: view[k] for k in ("curves", "areas", "phases", "size") if k in view}
        rest = {k: v for k, v in view.items() if k not in drawn}
        with self.lock, self.db:
            if not drawn:
                old = self.db.execute("SELECT drawn FROM work WHERE id = ?", (view["id"],)).fetchone()
                drawn = json.loads(old[0]) if old else {}
            self.db.execute("INSERT OR REPLACE INTO work VALUES (?, ?, ?, ?, ?, ?, ?)", (view["id"], view["started"], view["ended"], view["kind"], view["state"], json.dumps(rest), json.dumps(drawn)))
            self.db.execute("DELETE FROM work WHERE id IN (SELECT id FROM work ORDER BY t DESC LIMIT -1 OFFSET ?)", (MOST_WORK,))
            self._works = None

    def works(self, most: int = 300) -> list[dict]:
        """The latest first. Asked for every second while the page is open, so it is remembered."""
        with self.lock:
            if self._works is None:
                self._works = [json.loads(r[0]) for r in self.db.execute("SELECT view FROM work ORDER BY t DESC LIMIT ?", (MOST_WORK,))]
            return self._works[:most]

    def one(self, ident: str) -> dict | None:
        with self.lock:
            row = self.db.execute("SELECT view, drawn FROM work WHERE id = ?", (ident,)).fetchone()
        return {**json.loads(row[0]), **json.loads(row[1])} if row else None

    def lost(self, running: set[str]) -> list[str]:
        """Work that was going on when the tool last stopped and that nobody knows of any more."""
        with self.lock:
            rows = self.db.execute("SELECT id, view FROM work WHERE state = 'running'").fetchall()
        out = []
        for ident, raw in rows:
            if ident in running:
                continue
            view = json.loads(raw)
            view.update(state="failed", why="tool", says="This device was restarted in the middle of it. What is on the drive is not finished: start again.", ended=view["ended"] or time.time())
            self.work(view)
            out.append(ident)
        return out

    def clear(self, what: str) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM events" if what == "events" else "DELETE FROM work WHERE state != 'running'")
            self._works = None

    def csv(self) -> str:
        """The work as a table for a spreadsheet, one drive a row."""
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["When", "Work", "Drive", "Serial", "Claims (GB)", "Result", "Holds (GB)", "Write (MB/s)", "Read (MB/s)", "Bad (bytes)", "Says"])
        for v in reversed(self.works(MOST_WORK)):
            r = v["result"]
            row = [time.strftime("%Y-%m-%d %H:%M", time.localtime(v["started"])), v["kind"], drive_name(v["drive"]), v["drive"].get("serial", ""), round((v["drive"].get("size") or 0) / 1e9, 2),
                   r.get("verdict") or v["state"], round(r["real"] / 1e9, 2) if r.get("real") else "", round(r["write"] / 1e6, 1) if r.get("write") else "", round(r["read"] / 1e6, 1) if r.get("read") else "", r.get("bad_bytes", ""), v["says"]]
            # A drive names itself: a name that begins like a formula is kept from being one.
            w.writerow([f"'{x}" if isinstance(x, str) and x[:1] in "=+-@\t\r" and x else x for x in row])
        return out.getvalue()

    # Settings ---------------------------------------------------------------------------------------

    def get(self, key: str, default=None):
        with self.lock:
            row = self.db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key: str, value) -> None:
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, json.dumps(value)))


def drive_name(d: dict) -> str:
    """What to call a drive: maker and model without repeating, or what the USB side says. A card has no name of its own: its reader has."""
    maker, model, said = ((d.get(k) or "").strip() for k in ("maker", "model", "product"))
    if "reader" in said.lower():
        slot = (d.get("unit") or "").rsplit(":", 1)[-1]
        return f"Card in {said[:50]}" + (f", slot {int(slot) + 1}" if slot.isascii() and slot.isdecimal() and int(slot) else "")
    if maker.lower() in ("generic", "generic-", "usb", "mass", "") or not model:
        if said and said.lower() not in ("mass storage device", "usb storage", "generic mass storage device"):
            return said[:60]
    return (model if model.lower().startswith(maker.lower()) else f"{maker} {model}").strip()[:60] or "USB drive"
