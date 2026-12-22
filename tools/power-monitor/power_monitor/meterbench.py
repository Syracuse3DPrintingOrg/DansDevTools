"""What the Meter page adds to a multimeter: lowest, highest and average, the change from a zero, limits, and sorting parts.

All of it is done here on the readings as they come. The meter's own HOLD, REL
and MIN/MAX buttons are left alone.
"""

from __future__ import annotations

import math
import threading
import time

from benchkit import gate

from .drivers import dmm
from .settings import TOOL, SettingsError, number
from .shelf import Shelf, check_limits

STILL = 0.005          # readings this close together are of a part that has settled
HOLD = 0.45            # seconds they have to stay so


class Sorter:
    """Pass or fail for one part after another. Each is judged once, when its reading stands still, and the next only after a gap."""

    def __init__(self, func: str, lo: float | None, hi: float | None) -> None:
        self.func, self.lo, self.hi = func, lo, hi
        self.good = self.bad = 0
        self.last: dict | None = None
        self.parts: list[list] = []
        self.ready = True
        self.near: list[tuple[float, float]] = []

    def gap(self, value: float) -> bool:
        """Nothing is between the probes. On ohms that is an open line; a capacitance or a voltage is near nothing then."""
        if math.isnan(value):
            return True
        if self.func in ("ohm", "ohm4", "cont", "diode"):
            return False
        least = min(abs(x) for x in (self.lo, self.hi) if x is not None)
        return abs(value) < 0.15 * least

    def feed(self, t: float, value: float) -> None:
        if self.gap(value):
            self.ready, self.near = True, []
            return
        if not self.ready:
            return
        self.near = [(at, v) for at, v in self.near if abs(v - value) <= STILL * abs(value) + 1e-15] + [(t, value)]
        if len(self.near) >= 3 and t - self.near[0][0] >= HOLD:
            v = sum(x for _, x in self.near) / len(self.near)
            ok = (self.lo is None or v >= self.lo) and (self.hi is None or v <= self.hi)
            self.good, self.bad = self.good + ok, self.bad + (not ok)
            self.last = {"value": v, "ok": ok, "n": self.good + self.bad}
            self.parts = [*self.parts, [v, ok]][-200:]
            self.ready, self.near = False, []

    def public(self) -> dict:
        return {"lo": self.lo, "hi": self.hi, "good": self.good, "bad": self.bad, "last": self.last, "ready": self.ready, "parts": self.parts[-40:]}


class Watch:
    def __init__(self, driver) -> None:
        self.driver, self.seen, self.changed = driver, 0, -1
        self.zero: float | None = None
        self.sorter: Sorter | None = None
        self.reset()

    def reset(self) -> None:
        self.since: float | None = None
        self.n, self.total = 0, 0.0
        self.low: tuple[float, float] | None = None
        self.high: tuple[float, float] | None = None


class MeterBench:
    def __init__(self, poller, shelf: Shelf) -> None:
        self.poller, self.shelf = poller, shelf
        self.lock = threading.RLock()
        self.watches: dict[str, Watch] = {}

    def driver(self, cid: str):
        run = self.poller.run(cid)
        if run is None or getattr(run.driver, "gear", "") != "dmm":
            raise SettingsError("That source is not a multimeter.")
        return run.driver

    def watch(self, cid: str) -> Watch:
        driver = self.driver(cid)
        with self.lock:
            w = self.watches.get(cid)
            if w is None or w.driver is not driver:
                w = self.watches[cid] = Watch(driver)
            return w

    def tick(self) -> None:
        for run in list(self.poller.runs.values()):
            if getattr(run.driver, "gear", "") == "dmm":
                self._follow(self.watch(run.cfg["id"]))
        for cid in [c for c in self.watches if c not in self.poller.runs]:
            self.watches.pop(cid, None)

    def _follow(self, w: Watch) -> None:
        with self.lock:
            if w.changed != w.driver.changed:                      # another function: none of it means anything any more
                w.changed, w.zero, w.sorter = w.driver.changed, None, None
                w.reset()
            w.seen, rows = w.driver.ring.after(w.seen)
            for t, v in rows:
                if w.sorter:
                    w.sorter.feed(t, v)
                if math.isnan(v):
                    continue
                w.since = w.since or t
                w.n, w.total = w.n + 1, w.total + v
                w.low = (v, t) if w.low is None or v < w.low[0] else w.low
                w.high = (v, t) if w.high is None or v > w.high[0] else w.high

    # What a person sets -----------------------------------------------------------------------------

    def set(self, cid: str, data: dict) -> dict:
        w = self.watch(cid)
        self._follow(w)
        s = w.driver.now
        with self.lock:
            if s is None:
                raise SettingsError("The meter has given no reading yet.")
            key = dmm.FUNCTIONS[s.func][0]
            if data.get("reset"):
                w.reset()
            if "zero" in data:
                if data["zero"] and s.value is None:
                    raise SettingsError("There is no reading to count from: the leads are open.")
                w.zero = s.value if data["zero"] is True else number(data["zero"], "The zero", -1e12, 1e12, blank=True) if data["zero"] else None
            if "limits" in data:
                mine = {k: v for k, v in self.shelf.of("meters").get(cid, {}).items() if k != key}
                got = check_limits(data["limits"])
                self.shelf.keep("meters", cid, {**mine, key: got} if got else mine or None)
            if "sort" in data:
                got = check_limits(data["sort"])
                if data["sort"] is not None and got is None:
                    raise SettingsError("Type the lowest and the highest value that is good.")
                w.sorter = Sorter(s.func, got["lo"], got["hi"]) if got else None
        return self.view(cid)

    def set_function(self, cid: str, func) -> None:
        driver = self.driver(cid)
        if not driver.can_set:
            raise SettingsError("Turn the meter's own dial: this one cannot be set from here.")
        if func not in dmm.SETTABLE:
            raise SettingsError("Choose what to measure.")
        if not driver.simulated:
            gate.require_writes(TOOL)
        driver.set_function(func)

    # For the page ---------------------------------------------------------------------------------------

    def view(self, cid: str) -> dict:
        w = self.watch(cid)
        d = w.driver
        d.watched = time.monotonic()
        self._follow(w)
        with self.lock:
            s = d.now
            last = d.ring.after(max(0, d.ring.n - 1))[1]
            fresh = d.running and s is not None and bool(last) and d.clock() - last[-1][0] < max(4.0, 2 * d.cfg["interval"])
            out = {"fresh": fresh, "can_set": d.can_set, "simulated": d.simulated, "identity": d.identity, "allowed": d.simulated or gate.writes_state(TOOL)["on"],
                   "functions": [[f, dmm.FUNCTIONS[f][2]] for f in dmm.SETTABLE] if d.can_set else [], "function": s.func if s else ""}
            if s is None:
                return out
            key, unit, title, _ = dmm.FUNCTIONS[s.func]
            limits = self.shelf.of("meters").get(cid, {}).get(key)
            value = None if s.value is None else s.value - (w.zero or 0.0)

            def show(v: float | None) -> list:
                return [*dmm.face(v, unit, d.counts)] if v is not None else ["--", ""]

            side = "" if value is None or not limits else "low" if limits["lo"] is not None and value < limits["lo"] else \
                "high" if limits["hi"] is not None and value > limits["hi"] else "ok"
            digits = [s.shown, s.unit] if s.shown and w.zero is None else show(value)
            open_line = s.func in ("ohm", "ohm4", "cont", "diode")
            out.update(key=key, title=title, unit=unit, value=value, over=s.over, digits=["Open" if open_line else "Over Range", ""] if s.over else digits,
                       auto=s.auto, flags=list(s.flags), zero=show(w.zero) if w.zero is not None else None, limits=limits, side=side,
                       beep=s.func == "cont" and value is not None and value < 30,
                       stats={"n": w.n, "since": w.since, "low": show(w.low[0]) + [w.low[1]] if w.low else None, "high": show(w.high[0]) + [w.high[1]] if w.high else None,
                              "average": show(w.total / w.n) if w.n else None},
                       sort=w.sorter.public() if w.sorter else None)
            return out

    def trace(self, cid: str, seconds: float) -> dict:
        d = self.driver(cid)
        now = d.clock()
        rows = d.ring.between(now - seconds, now + 1)
        return {"now": now, "x": [round(r[0], 3) for r in rows], "y": [None if math.isnan(r[1]) else float(f"{r[1]:.7g}") for r in rows]}
