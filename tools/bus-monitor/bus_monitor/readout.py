"""What the screen shows at a glance, kept in memory: how much traffic, and each value's latest.

Meter counts frames, damaged frames and faults a second for each source, over
the last minute. Values keeps every decoded quantity once with a trace of
where it has been. Both are fed by the manager for every item, including the
ones the log's rate limit leaves out, and answer without touching the disk.
"""

from __future__ import annotations

import hashlib
import threading
import time
from array import array
from collections import deque

from .words import digits, number, readings, unit_of

SPAN = 60          # seconds the shares are taken over
RATE_SPAN = 20     # seconds the rate is taken over
MAX_VALUES = 1500  # quantities kept in all; the one heard longest ago goes first
POINTS = 2048      # points kept for each number
TEXTS = 60         # changes kept for each text


class Meter:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.slots: dict[str, deque] = {}
        self.began: dict[str, float] = {}

    def add(self, source: str, damaged: bool, faulty: bool, ts: float) -> None:
        second = int(ts)
        with self.lock:
            q = self.slots.get(source)
            if q is None:
                q = self.slots[source] = deque(maxlen=SPAN + 5)
                self.began[source] = ts
            if not q or q[-1][0] != second:
                q.append([second, 0, 0, 0])
            q[-1][1] += 1
            q[-1][2] += damaged
            q[-1][3] += faulty

    def forget(self, source: str) -> None:
        with self.lock:
            self.slots.pop(source, None)
            self.began.pop(source, None)

    def read(self, source: str | None = None, now: float | None = None) -> dict:
        """{"rate": frames a second, "items", "damaged", "faults", "share": damaged of all} for one source or all."""
        now = now or time.time()
        items = damaged = faults = recent = 0
        with self.lock:
            names = [source] if source is not None else list(self.slots)
            began = min((self.began[n] for n in names if n in self.began), default=now)
            for name in names:
                for second, n, bad, faulty in self.slots.get(name, ()):
                    if second < now - SPAN:
                        continue
                    items, damaged, faults = items + n, damaged + bad, faults + faulty
                    # The second in progress is left out of the rate, or it would always read a little low.
                    if int(now) - RATE_SPAN <= second < int(now):
                        recent += n
        span = max(1.0, min(RATE_SPAN, int(now) - int(began)))
        return {"rate": round(recent / span, 2), "items": items, "damaged": damaged, "faults": faults,
                "share": round(damaged / items, 4) if items else 0.0}


class Trace:
    """Times and numbers, at most POINTS of them. When it is full, every other point of its older half goes,
    so the last while is always whole and the hours before it get coarser instead of being lost."""

    def __init__(self) -> None:
        self.t, self.v = array("d"), array("d")

    def add(self, ts: float, value: float) -> None:
        if len(self.t) >= POINTS:
            half = POINTS // 2
            self.t = self.t[:half:2] + self.t[half:]
            self.v = self.v[:half:2] + self.v[half:]
        self.t.append(ts)
        self.v.append(value)

    def tail(self, n: int) -> list[float]:
        return list(self.v[-n:])


def average(t: list[float], v: list[float]) -> float:
    """The mean over time, so the stretch where the trace is coarse counts for as long as it lasted."""
    span = t[-1] - t[0] if t else 0
    if span <= 0:
        return float(v[-1]) if v else 0.0
    return sum((t[i + 1] - t[i]) * (v[i] + v[i + 1]) / 2 for i in range(len(t) - 1)) / span


class Values:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.rows: dict[str, dict] = {}

    @staticmethod
    def key(source: str, group: str, name: str) -> str:
        return hashlib.sha256(f"{source}\0{group}\0{name}".encode()).hexdigest()[:16]

    def add(self, source: str, item: dict, ts: float) -> None:
        for r in readings(item):
            self._one(source, r, ts, bool(item.get("simulated")))

    def _one(self, source: str, r: dict, ts: float, simulated: bool) -> None:
        key = self.key(source, r["group"], r["name"])
        value = r["value"]
        numeric = isinstance(value, (int, float)) and not isinstance(value, bool)
        with self.lock:
            row = self.rows.pop(key, None)
            if row is None:
                if len(self.rows) >= MAX_VALUES:
                    self.rows.pop(next(iter(self.rows)))
                row = {"id": key, "source": source, "group": r["group"], "name": r["name"], "label": r["label"],
                       "unit": unit_of(r["name"], {r["name"]: r["unit"]}), "first": ts, "count": 0, "places": 0,
                       "simulated": simulated, "trace": None, "texts": None, "n": len(self.rows)}
            # Put back at the end, so the front of the dict is what was heard longest ago.
            self.rows[key] = row
            row.update(value=value, last=ts, count=row["count"] + 1)
            if numeric:
                if row["trace"] is None:
                    row.update(trace=Trace(), low=value, high=value, low_at=ts, high_at=ts)
                row["trace"].add(ts, float(value))
                if value < row["low"]:
                    row.update(low=value, low_at=ts)
                if value > row["high"]:
                    row.update(high=value, high_at=ts)
                if isinstance(value, float):
                    text = f"{value:.{digits(value)}f}".rstrip("0")
                    row["places"] = max(row["places"], min(digits(value), len(text.partition(".")[2])))
            else:
                if row["texts"] is None:
                    row["texts"] = deque(maxlen=TEXTS)
                if not row["texts"] or row["texts"][-1][1] != str(value):
                    row["texts"].append((ts, str(value)))

    @staticmethod
    def shown(row: dict, value) -> str:
        if row.get("name") in ("lat", "lon") and isinstance(value, float):
            return f"{value:.5f}"  # about a metre; fewer places would not move when the receiver does
        if isinstance(value, float):
            return number(value, min(row["places"], digits(value)))
        text = number(value)
        return text.capitalize() if text in ("on", "off") else text

    def _public(self, row: dict, spark: int) -> dict:
        numeric = row["trace"] is not None and isinstance(row["value"], (int, float)) and not isinstance(row["value"], bool)
        out = {k: row[k] for k in ("id", "source", "group", "name", "label", "unit", "last", "count", "simulated")}
        out.update(value=row["value"], shown=self.shown(row, row["value"]), numeric=numeric)
        if numeric:
            out.update(low=self.shown(row, row["low"]), high=self.shown(row, row["high"]))
            if spark:
                out["spark"] = [round(v, 6) for v in row["trace"].tail(spark)]
        return out

    def list(self, source: str = "", q: str = "", limit: int = 400, spark: int = 32) -> tuple[list[dict], int]:
        """The values of one source or all in the order they first came, and how many there are."""
        words = [w for w in q.lower().split() if w]
        with self.lock:
            rows = [r for r in self.rows.values() if not source or r["source"] == source]
            if words:
                rows = [r for r in rows if all(w in f"{r['group']} {r['label']} {r['unit']} {r['name']}".lower()
                                               for w in words)]
            rows.sort(key=lambda r: (r["source"], r["first"], r["n"]))
            return [self._public(r, spark) for r in rows[:limit]], len(rows)

    def one(self, key: str) -> dict | None:
        """A value with its whole trace: {"t": [...], "v": [...]} for a number, "changes" for a text."""
        with self.lock:
            row = self.rows.get(key)
            if row is None:
                return None
            out = self._public(row, 0)
            out["first"] = row["first"]
            if out["numeric"]:
                t, v = list(row["trace"].t), list(row["trace"].v)
                out.update(t=[round(x, 3) for x in t], v=[round(x, 6) for x in v], low_at=row["low_at"],
                           high_at=row["high_at"], places=row["places"],
                           average=self.shown({"places": row["places"] + 1, "name": row["name"]}, average(t, v)))
            else:
                out["changes"] = [{"ts": t, "text": s} for t, s in reversed(row["texts"] or [])]
            return out

    def reset(self, key: str) -> bool:
        with self.lock:
            return self.rows.pop(key, None) is not None

    def forget(self, source: str) -> None:
        with self.lock:
            for key in [k for k, r in self.rows.items() if r["source"] == source]:
                del self.rows[key]

    def keep(self, source: str, group: str, names) -> None:
        """Drop the values of one device whose names are no longer in use."""
        with self.lock:
            for key in [k for k, r in self.rows.items() if r["source"] == source and r["group"] == group and r["name"] not in names]:
                del self.rows[key]
