"""Temperatures over time, and an alarm when one passes its limit.

The series never grows past a fixed size: when it is full, neighbours are joined two and two, keeping the higher and the
lower of each pair, so a watch of a minute and one of a week both fit and no peak is lost."""

from __future__ import annotations

import math
import time

MOST = 4000             # moments kept
SAVE_EVERY = 600.0      # seconds between writes of a running watch: a memory card wears out
HOLD = 3.0              # seconds past a limit before it counts: a hand going through the picture is not a fault
ALL = 0                 # the key of the hottest spot in the whole picture, beside the marks' own numbers


class Series:
    def __init__(self) -> None:
        self.step = 1.0                     # seconds from one moment to the next
        self.times: list[float] = []
        self.high: dict[int, list] = {}
        self.low: dict[int, list] = {}
        self.open: dict[int, tuple[float, float]] = {}
        self.began: float | None = None

    def add(self, t: float, values: dict[int, float]) -> None:
        if self.began is None:
            self.began = t
        for k, v in values.items():
            a, b = self.open.get(k, (v, v))
            self.open[k] = (max(a, v), min(b, v))
        if t - self.began >= self.step:
            self.close(t)

    def close(self, t: float) -> None:
        n = len(self.times)
        self.times.append(self.began if n == 0 else t)
        for k in set(self.high) | set(self.open):
            high, low = self.high.setdefault(k, [None] * n), self.low.setdefault(k, [None] * n)
            a, b = self.open.get(k, (None, None))
            high.append(a)
            low.append(b)
        self.open, self.began = {}, t
        if len(self.times) >= MOST:
            self.halve()

    def halve(self) -> None:
        def join(values, pick):
            pairs = zip(values[::2], values[1::2])
            return [pick(x for x in p if x is not None) if any(x is not None for x in p) else None for p in pairs]
        self.times = self.times[1::2]
        self.high = {k: join(v, max) for k, v in self.high.items()}
        self.low = {k: join(v, min) for k, v in self.low.items()}
        self.step *= 2

    def view(self, keys: list[int], start: float = 0.0, most: int = 900) -> dict:
        """What a chart needs: the highest in each step, for the marks asked for."""
        first = next((i for i, t in enumerate(self.times) if t >= start), len(self.times))
        times, n = self.times[first:], len(self.times) - first
        every = max(1, math.ceil(n / most))
        def thin(values):
            part = values[first:]
            if every == 1:
                return [None if v is None else round(v, 2) for v in part]
            return [round(max(g), 2) if (g := [v for v in part[i:i + every] if v is not None]) else None for i in range(0, n, every)]
        return {"t": [round(t, 2) for t in times[::every]], "lines": [thin(self.high.get(k, [None] * len(self.times))) for k in keys]}

    def keep(self) -> dict:
        return {"step": self.step, "times": self.times, "high": self.high, "low": self.low}

    @classmethod
    def load(cls, data: dict) -> "Series":
        out = cls()
        n = len(data["times"])
        out.step, out.times = float(data["step"]), [float(t) for t in data["times"]][:MOST]
        for side in ("high", "low"):
            setattr(out, side, {int(k): list(v) for k, v in data[side].items() if len(v) == n})
        out.began = out.times[-1] if out.times else None
        return out


class Alarms:
    """Which limits are passed. A limit counts after HOLD seconds, and is over when the value is back by a margin."""

    def __init__(self) -> None:
        self.since: dict[tuple[int, str], float] = {}
        self.on: dict[tuple[int, str], dict] = {}
        self.count = 0

    @staticmethod
    def margin(limit: float) -> float:
        return max(1.0, abs(limit) * 0.02)

    def look(self, t: float, marks: list[dict], values: dict[int, float]) -> list[dict]:
        """Take in one picture's values. Returns the alarms that have just begun."""
        fresh, live = [], set()
        for m in marks:
            for side in ("above", "below"):
                key, limit, v = (m["id"], side), m[side], values.get(m["id"])
                if limit is None or v is None:
                    continue
                live.add(key)
                sign = 1 if side == "above" else -1
                past = (v - limit) * sign
                if key in self.on:
                    alarm = self.on[key]
                    alarm.update(v=v, worst=max(alarm["worst"], v) if sign > 0 else min(alarm["worst"], v), limit=limit, name=m["name"])
                    if past < -self.margin(limit):
                        self.since.setdefault(key, t)
                        if t - self.since[key] >= HOLD:
                            del self.on[key], self.since[key]
                    else:
                        self.since.pop(key, None)
                elif past > 0:
                    self.since.setdefault(key, t)
                    if t - self.since[key] >= HOLD:
                        del self.since[key]
                        self.count += 1
                        self.on[key] = {"n": self.count, "mark": m["id"], "name": m["name"], "side": side, "limit": limit, "v": v, "worst": v, "t": t}
                        fresh.append(self.on[key])
                else:
                    self.since.pop(key, None)
        for key in [k for k in self.on if k not in live]:
            del self.on[key]                            # the mark or its limit was taken away
        self.since = {k: v for k, v in self.since.items() if k in live}
        return fresh


class Watch:
    """A watch from Start to Stop. It goes on with nobody looking, and after the tool was restarted."""

    def __init__(self, load=None, save=None) -> None:
        self.save = save or (lambda data: None)
        self.series, self.alarms = Series(), Alarms()
        self.on, self.start, self.stop = False, 0.0, 0.0
        self.top: dict | None = None            # the hottest it has been: {"v", "t", "name"}
        self.events: list[dict] = []
        self.names: dict[int, str] = {}
        self.saved = 0.0
        data = load() if load else None
        if data:
            try:
                self.series = Series.load(data["series"])
                self.on, self.start, self.stop = bool(data["on"]), float(data["start"]), float(data["stop"])
                self.top, self.events = data["top"], list(data["events"])[-50:]
                self.names = {int(k): str(v) for k, v in data["names"].items()}
            except (KeyError, TypeError, ValueError):
                self.series, self.on = Series(), False

    def begin(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        self.series, self.alarms, self.top, self.events = Series(), Alarms(), None, []
        self.on, self.start, self.stop, self.names = True, now, 0.0, {}
        self.write(now)

    def end(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        if self.on:
            self.on, self.stop, self.alarms = False, now, Alarms()
            self.write(now)

    def take(self, t: float, marks: list[dict], values: dict[int, float]) -> list[dict]:
        """One picture's values, ALL included. Returns alarms that have just begun."""
        if not self.on:
            return []
        self.series.add(t, values)
        self.names.update({m["id"]: m["name"] for m in marks})
        keys = [m["id"] for m in marks if m["id"] in values] or [ALL]
        best = max(keys, key=lambda k: values[k])
        if self.top is None or values[best] > self.top["v"]:
            self.top = {"v": values[best], "t": t, "name": self.names.get(best, "")}
        fresh = self.alarms.look(t, marks, values)
        self.events = (self.events + [dict(a) for a in fresh])[-50:]
        if t - self.saved > SAVE_EVERY or fresh:
            self.write(t)
        return fresh

    def write(self, now: float) -> None:
        self.saved = now
        self.save({"on": self.on, "start": self.start, "stop": self.stop, "top": self.top, "events": self.events, "names": self.names,
                   "series": self.series.keep()})

    def view(self) -> dict:
        return {"on": self.on, "start": self.start, "stop": self.stop, "top": self.top, "events": self.events[-20:][::-1],
                "alarms": sorted(self.alarms.on.values(), key=lambda a: a["n"]), "length": len(self.series.times)}
