"""What the USB page finds out: about the charger that is plugged in, a cable, and what a phone or a power bank took or gave.

It follows each tester's samples in the service, not in the page, so a count
goes on with the screen on another tool. The arithmetic is in charger.py.
"""

from __future__ import annotations

import threading
import time

from . import charger
from .settings import SettingsError
from .shelf import Shelf, name_of
from .words import amount

SAVE = 60.0          # seconds between writing down a count that is under way


class Watch:
    """One tester: how far its samples were read, and the jobs on it."""

    def __init__(self, driver) -> None:
        self.driver, self.seen = driver, 0
        self.session, self.level = charger.Session(), charger.Level()
        self.cable: dict | None = None
        self.gone = 0.0              # since when nothing is plugged in, for the swap of a cable
        self.count: charger.Count | None = None
        self.saved = 0.0


class UsbBench:
    def __init__(self, poller, shelf: Shelf, live) -> None:
        self.poller, self.shelf, self.live = poller, shelf, live
        self.lock = threading.RLock()
        self.watches: dict[str, Watch] = {}

    def driver(self, cid: str):
        run = self.poller.run(cid)
        if run is None or getattr(run.driver, "gear", "") != "usbtester":
            raise SettingsError("That source is not a USB tester.")
        return run.driver

    def watch(self, cid: str) -> Watch:
        driver = self.driver(cid)
        with self.lock:
            w = self.watches.get(cid)
            if w is None or w.driver is not driver:                 # new, or its settings were changed
                old, w = w, Watch(driver)
                w.count = old.count if old else self._resume(cid, driver)
                self.watches[cid] = w
            return w

    def _resume(self, cid: str, driver) -> charger.Count | None:
        """A count that was under way when the tool was stopped goes on. What passed meanwhile is not made up."""
        was = self.shelf.of("counting").get(cid)
        if not was:
            return None
        try:
            c = charger.Count(str(was["kind"]), str(was["name"]), float(was["began"]), was.get("label"), driver.speed)
            c.state, c.start = "running" if was["state"] == "running" else "waiting", was.get("start")
            c.wh, c.ah, c.seconds, c.top_w = (float(was[k]) for k in ("wh", "ah", "seconds", "top_w"))
            c.missed = float(was.get("missed", 0)) + (max(0.0, time.time() - float(was["saved"])) if c.state == "running" else 0.0)
        except (KeyError, TypeError, ValueError):
            return None
        return c

    # Every quarter second, while a tester is read ------------------------------------------------

    def tick(self) -> None:
        for run in list(self.poller.runs.values()):
            if getattr(run.driver, "gear", "") == "usbtester":
                with self.lock:
                    self._follow(run.cfg["id"], self.watch(run.cfg["id"]))
        for cid in [c for c in self.watches if c not in self.poller.runs]:
            self.watches.pop(cid, None)
            self.shelf.keep("counting", cid, None)

    def _follow(self, cid: str, w: Watch) -> None:
        w.seen, rows = w.driver.ring.after(w.seen)
        if not rows:
            return
        w.session.feed(rows, w.driver.cc)
        w.level.feed(rows)
        if w.cable and w.cable["step"] == "swap":
            for _t, v, *_ in rows:
                w.gone = w.gone + 1 if v < 1.0 else w.gone if w.gone >= 20 else 0       # samples in a row
            if w.gone >= 20 and rows[-1][1] > charger.PLUGGED:
                w.cable["step"], w.gone = "through", 0
                w.level.rows.clear()
        if w.cable and w.cable["step"] == "through":
            at = w.level.steady()
            if at and at[1] >= 0.3:
                self._measure(w, at)
        if w.count and w.count.state != "done":
            w.count.feed(rows)
            if w.count.state == "done":
                self._ended(cid, w)
            elif time.time() - w.saved > SAVE:
                w.saved = time.time()
                self.shelf.keep("counting", cid, {**w.count.public(), "saved": time.time()})

    def _ended(self, cid: str, w: Watch) -> None:
        got = w.count.public()
        self.shelf.keep("counting", cid, None)
        if got["wh"] >= 0.01:
            self.shelf.put("runs", {k: got[k] for k in ("kind", "name", "label", "start", "seconds", "wh", "ah", "top_w", "why", "missed")})
            self.poller.log.add_event(cid, "usb-count", {k: got[k] for k in ("kind", "name", "wh", "ah", "seconds", "why")})
            self.live.notes[f"usb-count:{cid}"] = {"title": f"{got['name']} {'gave' if got['kind'] == 'bank' else 'took'} {amount(got['wh'], 'Wh')}", "text": got["why"], "tone": "ok"}

    # The cable: without it, then with it -----------------------------------------------------------

    def cable(self, cid: str, do: str, name=None) -> dict:
        w = self.watch(cid)
        with self.lock:
            job = w.cable
            if do == "start":
                w.cable = {"step": "bare", "bare": None, "free": None, "result": None, "says": ""}
            elif do == "cancel":
                w.cable = None
            elif do == "again":                       # the next cable, against the same charger
                if not job or not job["bare"]:
                    raise SettingsError("Measure without a cable first.")
                w.cable, w.gone = {**job, "step": "swap", "result": None, "says": ""}, 0
            elif do == "take":
                if not job or job["step"] == "done":
                    raise SettingsError("Start again.")
                at = w.level.steady()
                if at is None:
                    raise SettingsError("The reading is not still yet. Wait a moment, or use something that draws the same all the time.")
                if at[1] < 0.3:
                    raise SettingsError("Too little is drawn. Use something that takes at least half an ampere.")
                if job["step"] == "bare":
                    free = w.session.free
                    job.update(step="swap", bare=list(at), free=free if free is not None and at[0] < 5.7 else None)
                    w.gone = 0
                elif job["step"] == "swap" and abs(at[0] - job["bare"][0]) < 0.005:
                    raise SettingsError("The reading is the same as without the cable. Put the cable between the charger and the tester.")
                else:
                    self._measure(w, at)
            elif do == "keep":
                if not job or not job["result"]:
                    raise SettingsError("Measure a cable first.")
                self.shelf.put("cables", {**job["result"], "name": name_of(name)})
                job["kept"] = True
            else:
                raise SettingsError("Start again.")
            return self.view_cable(w)

    def _measure(self, w: Watch, at: tuple[float, float]) -> None:
        job = w.cable
        try:
            job.update(step="done", result=charger.cable(tuple(job["bare"]), at, job["free"]), says="", kept=False)
        except ValueError as err:
            job.update(step="done", result=None, says=str(err))

    @staticmethod
    def view_cable(w: Watch) -> dict | None:
        if w.cable is None:
            return None
        at = w.level.steady()
        return {**{k: v for k, v in w.cable.items() if k != "free"}, "steady": at is not None, "enough": bool(at and at[1] >= 0.3)}

    # What went through ---------------------------------------------------------------------------------

    def start_count(self, cid: str, data: dict) -> dict:
        kind = data.get("kind")
        if kind not in ("charge", "bank"):
            raise SettingsError("Say whether something is charging, or a power bank is giving.")
        label = data.get("label")
        if label is not None and (isinstance(label, bool) or not isinstance(label, (int, float)) or not 50 <= label <= 1_000_000):
            raise SettingsError("The capacity on the label is in mAh, from 50 up.")
        w = self.watch(cid)
        with self.lock:
            w.count = charger.Count(kind, name_of(data.get("name")), time.time(), label, w.driver.speed)
            w.saved = 0.0
        return w.count.public()

    def stop_count(self, cid: str) -> dict | None:
        w = self.watch(cid)
        with self.lock:
            if w.count and w.count.state != "done":
                w.count.finish("Stopped here.")
                self._ended(cid, w)
            return w.count.public() if w.count else None

    def clear_count(self, cid: str) -> None:
        w = self.watch(cid)
        with self.lock:
            w.count = None
            self.shelf.keep("counting", cid, None)

    def keep_charger(self, cid: str, name) -> dict:
        w = self.watch(cid)
        with self.lock:
            got = w.session.public()
            if got["since"] is None:
                raise SettingsError("Plug a charger in first.")
            if got["watts"] < 0.5:
                raise SettingsError("Nothing has been drawn from it yet. Let it charge something for a moment, so there is something to compare.")
            return self.shelf.put("chargers", {**{k: v for k, v in got.items() if k != "since"}, "name": name_of(name)})

    # For the page ------------------------------------------------------------------------------------------

    def view(self, cid: str) -> dict:
        w = self.watch(cid)
        d = w.driver
        self.live.notes.pop(f"usb-count:{cid}", None)               # somebody is looking
        with self.lock:
            now = d.ring.after(max(0, d.ring.n - 20))[1]          # a fifth of a second
            fresh = d.running and bool(now) and d.clock() - now[-1][0] < 1.5
            n = len(now)
            v, a, dp, dn = (sum(r[k] for r in now) / n for k in (1, 2, 3, 4)) if fresh else (None,) * 4
            return {"fresh": fresh, "volts": v, "amps": a, "watts": v * a if fresh else None, "dplus": dp, "dminus": dn, "cc": list(d.cc) if d.cc else None,
                    "temperature": d.temp, "rate": d.rate, "charging": charger.fast_charge(v, dp, dn, d.cc) if fresh else None,
                    "session": w.session.public(), "cable": self.view_cable(w), "count": w.count.public() if w.count else None,
                    "simulated": d.simulated, "pretend": {"scenes": d.pretend["scenes"], "now": d.pretend["now"]()} if d.simulated else None}

    def results(self) -> dict:
        runs = self.shelf.of("runs")
        return {"cables": self.shelf.of("cables"), "chargers": self.shelf.of("chargers"), "runs": runs, "banks": charger.bank(runs)}
