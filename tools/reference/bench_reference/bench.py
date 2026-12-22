"""What the bench keeps: timers and a stopwatch that go on when nobody is looking, and notes.

Both are small JSON files in the state directory, written only when somebody
changes something. A timer is kept as the moment it ends on the clock that
counts from boot, which setting the time does not move. After a restart of the
device the wall clock says how long it was away.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

MOST_TIMERS = 12
MOST_NOTES = 200
NOTE_CHARS = 8000
LONGEST = 100 * 3600


class Refused(ValueError):
    """Something a person asked for that cannot be done, as a sentence."""


def _boot() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return "one boot"


def _boottime() -> float:
    return time.clock_gettime(getattr(time, "CLOCK_BOOTTIME", time.CLOCK_MONOTONIC))


def _write(path: Path, data) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    os.replace(tmp, path)


def _read(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _name(value, fallback: str) -> str:
    return " ".join(value.split())[:40] if isinstance(value, str) and value.strip() else fallback


def _duration(s: float) -> str:
    s = max(0, round(s))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min" + (f" {s % 60} s" if s % 60 and s < 600 else "")
    return f"{s // 3600} h {s % 3600 // 60:02d} min"


class Clock:
    def __init__(self, path: Path, now=_boottime, wall=time.time, boot=_boot) -> None:
        self.path, self.now, self.wall, self.boot = path, now, wall, boot
        self.lock = threading.Lock()
        self.timers: list[dict] = []
        self.watch: dict = {"start": None, "before": 0.0, "laps": []}
        self.seq = 0
        self._load()

    def _load(self) -> None:
        d = _read(self.path)
        if not isinstance(d, dict):
            return
        try:
            # Off for a while: move every running moment back by the time it was away.
            shift = 0.0 if d["boot"] == self.boot() else self.now() - d["at"] - max(0.0, self.wall() - d["wall"])
            for t in d["timers"][:MOST_TIMERS]:
                self.timers.append({"id": int(t["id"]), "name": _name(t["name"], "Timer"), "seconds": float(t["seconds"]),
                                    "end": None if t["end"] is None else float(t["end"]) + shift, "left": float(t["left"]), "run": int(t["run"]), "seen": bool(t["seen"])})
            w = d["watch"]
            self.watch = {"start": None if w["start"] is None else float(w["start"]) + shift, "before": float(w["before"]), "laps": [float(x) for x in w["laps"]][:200]}
            self.seq = max([int(d["seq"]), *(t["id"] for t in self.timers)])
        except (KeyError, TypeError, ValueError):
            self.timers, self.watch = [], {"start": None, "before": 0.0, "laps": []}

    def _save(self) -> None:
        _write(self.path, {"boot": self.boot(), "at": self.now(), "wall": self.wall(), "seq": self.seq, "timers": self.timers, "watch": self.watch})

    def _left(self, t: dict) -> float:
        return t["left"] if t["end"] is None else t["end"] - self.now()

    def _elapsed(self) -> float:
        w = self.watch
        return w["before"] + (0.0 if w["start"] is None else max(0.0, self.now() - w["start"]))

    def state(self) -> dict:
        with self.lock:
            return {"timers": [{"id": t["id"], "name": t["name"], "seconds": t["seconds"], "running": t["end"] is not None, "left": round(self._left(t), 2),
                                "done": t["end"] is not None and self._left(t) <= 0, "seen": t["seen"]} for t in self.timers],
                    "watch": {"running": self.watch["start"] is not None, "elapsed": round(self._elapsed(), 3), "laps": self.watch["laps"]}}

    def act(self, op: str, body: dict) -> dict:
        with self.lock:
            if op == "add":
                self._add(body)
            elif op.startswith("watch-"):
                self._watch(op[6:])
            else:
                self._timer(op, body)
            self._save()
        return self.state()

    def _add(self, body: dict) -> None:
        if len(self.timers) >= MOST_TIMERS:
            raise Refused(f"There are {MOST_TIMERS} timers already. Remove one first.")
        s = body.get("seconds")
        if isinstance(s, bool) or not isinstance(s, (int, float)) or not 1 <= s <= LONGEST:
            raise Refused("A timer runs from one second to 100 hours.")
        self.seq += 1
        self.timers.append({"id": self.seq, "name": _name(body.get("name"), f"{_duration(s)} timer"), "seconds": float(s), "end": self.now() + s,
                            "left": float(s), "run": 1, "seen": False})

    def _timer(self, op: str, body: dict) -> None:
        t = next((t for t in self.timers if t["id"] == body.get("id")), None)
        if t is None:
            raise Refused("That timer is gone.")
        left = self._left(t)
        if op == "remove":
            self.timers.remove(t)
        elif op == "pause" and t["end"] is not None and left > 0:
            t["left"], t["end"] = left, None
        elif op == "start" and t["end"] is None:
            t["end"], t["seen"], t["run"] = self.now() + (left if left > 0 else t["seconds"]), False, t["run"] + 1
        elif op == "again":
            t["end"], t["seen"], t["run"] = self.now() + t["seconds"], False, t["run"] + 1
        elif op == "reset":
            t["end"], t["left"], t["seen"] = None, t["seconds"], False
        elif op == "more":
            # From now when it has rung, so a minute more is a minute.
            t["end"], t["left"], t["seen"], t["run"] = (None if t["end"] is None else self.now() + max(0.0, left) + 60), max(0.0, left) + 60, False, t["run"] + 1
        elif op == "seen":
            t["seen"] = True
        elif op == "name":
            t["name"] = _name(body.get("name"), t["name"])
        elif op not in ("pause", "start"):
            raise Refused("A timer cannot do that.")

    def _watch(self, op: str) -> None:
        w = self.watch
        if op == "start" and w["start"] is None:
            w["start"] = self.now()
        elif op == "stop" and w["start"] is not None:
            w["before"], w["start"] = self._elapsed(), None
        elif op == "lap" and w["start"] is not None:
            if len(w["laps"]) >= 200:
                raise Refused("There are 200 laps already. Reset the stopwatch first.")
            w["laps"].append(round(self._elapsed(), 3))
        elif op == "reset":
            self.watch = {"start": None, "before": 0.0, "laps": []}
        elif op not in ("start", "stop", "lap"):
            raise Refused("The stopwatch cannot do that.")

    def alerts(self) -> list[dict]:
        out = []
        for t in self.state()["timers"]:
            if t["done"] and not t["seen"]:
                run = next(x["run"] for x in self.timers if x["id"] == t["id"])
                out.append({"id": f"timer-{t['id']}-{run}", "title": f"{t['name']} is done", "text": f"It ran for {_duration(t['seconds'])}.", "tone": "warn"})
        return out

    def line(self) -> str:
        """The one thing worth a tile's line, or nothing."""
        s = self.state()
        going = sorted((t for t in s["timers"] if t["running"] and not t["done"]), key=lambda t: t["left"])
        done = [t for t in s["timers"] if t["done"] and not t["seen"]]
        if done:
            return f"{done[0]['name']} is done"
        if going:
            return f"{going[0]['name']}: {_duration(going[0]['left'])} left" + (f", {len(going) - 1} more" if len(going) > 1 else "")
        return "Stopwatch running" if s["watch"]["running"] else ""


class Notes:
    def __init__(self, path: Path, wall=time.time) -> None:
        self.path, self.wall = path, wall
        self.lock = threading.Lock()
        self.items: list[dict] = []
        d = _read(path)
        for n in d if isinstance(d, list) else []:
            if isinstance(n, dict) and isinstance(n.get("text"), str) and isinstance(n.get("id"), int):
                self.items.append({"id": n["id"], "text": n["text"][:NOTE_CHARS], "at": float(n.get("at") or 0), "pinned": n.get("pinned") is True})

    def list(self) -> list[dict]:
        with self.lock:
            return sorted(self.items, key=lambda n: (not n["pinned"], -n["at"]))

    def save(self, ident, text, pinned) -> dict:
        if not isinstance(text, str) or not text.strip():
            raise Refused("Write something first.")
        if len(text) > NOTE_CHARS:
            raise Refused(f"A note holds {NOTE_CHARS} characters. Start another one.")
        text = text.replace("\r\n", "\n").rstrip()
        with self.lock:
            note = next((n for n in self.items if n["id"] == ident), None)
            if note is None:
                if len(self.items) >= MOST_NOTES:
                    raise Refused(f"There are {MOST_NOTES} notes already. Delete one first.")
                note = {"id": max([0, *(n["id"] for n in self.items)]) + 1, "text": "", "at": 0.0, "pinned": False}
                self.items.append(note)
            if note["text"] != text:
                note["text"], note["at"] = text, self.wall()
            if isinstance(pinned, bool):
                note["pinned"] = pinned
            _write(self.path, self.items)
            return dict(note)

    def delete(self, ident) -> None:
        with self.lock:
            left = [n for n in self.items if n["id"] != ident]
            if len(left) == len(self.items):
                raise Refused("That note is gone already.")
            self.items = left
            _write(self.path, self.items)
