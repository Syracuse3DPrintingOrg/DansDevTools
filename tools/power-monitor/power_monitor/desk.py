"""The bench supply's front panel: what it does now, a timer that switches it off, and a log of its runs.

The timer lives here and not in the page, so it holds with the screen on
another tool or off. It is kept in the settings file, so a restart does not
lose it: one that ran out meanwhile switches the output off at once.
"""

from __future__ import annotations

import threading
import time

from benchkit import gate

from .settings import SettingsError, check_timer
from .supply import TOOL, ActionError
from .words import limit

SETTLE = 10.0        # seconds the current must stay under a cut-off before the output goes off


class Desk:
    def __init__(self, poller, supplies, settings, live) -> None:
        self.poller, self.supplies, self.settings, self.live = poller, supplies, settings, live
        self.runs: dict[str, dict] = {}            # the output is on: {"start", "last", "wh", "ah", "peak_a", "volts", "amps"}
        self.why: dict[str, tuple[float, str]] = {}
        self.under: dict[str, float] = {}
        self.lock = threading.Lock()

    def supply(self, cid: str):
        run = self.poller.run(cid)
        if run is None or not getattr(run.driver, "is_supply", False):
            raise ActionError("That source is not a supply this tool can control.")
        return run

    @staticmethod
    def keys(run) -> dict[str, str]:
        """Which reading is which. The register maps name their own; the others share one set."""
        if run.cfg["type"] == "modbus":
            s = run.driver.m["supply"]
            return {"volts": s.get("voltage_out", "voltage"), "amps": s.get("current_out", "current"), "watts": s.get("power_out", "power"),
                    "set_volts": s["voltage_set"], "set_amps": s["current_set"], "on": s["output_enable"], "mode": "regulation"}
        return {"volts": "voltage", "amps": "current", "watts": "power", "set_volts": "voltage-setpoint", "set_amps": "current-setpoint",
                "on": "output", "mode": ""}

    def now(self, run) -> dict:
        values, keys = run.reading["values"], self.keys(run)
        out = {k: values.get(name, {}).get("value") for k, name in keys.items() if k not in ("on", "mode")}
        on = values.get(keys["on"], {}).get("value")
        out["on"] = None if on is None else bool(on)
        out["mode"] = values.get(keys["mode"], {}).get("text", "") if keys["mode"] else run.reading["info"].get("mode", "")
        return out

    # Each reading ------------------------------------------------------------------------

    def heard(self, run, now: float, ok: bool) -> None:
        if not ok or not getattr(run.driver, "is_supply", False):
            return
        cid, at = run.cfg["id"], self.now(run)
        with self.lock:
            on = self.runs.get(cid)
            if at["on"]:
                if on is None:
                    on = self.runs[cid] = {"start": now, "last": now, "wh": 0.0, "ah": 0.0, "peak_a": 0.0,
                                           "volts": at["set_volts"], "amps": at["set_amps"]}
                dt = now - on["last"]
                if 0 < dt < max(15.0, 4 * run.cfg["interval"]):
                    on["ah"] += (at["amps"] or 0.0) * dt / 3600
                    on["wh"] += (at["amps"] or 0.0) * (at["volts"] or 0.0) * dt / 3600
                on.update(last=now, peak_a=max(on["peak_a"], at["amps"] or 0.0), volts=at["set_volts"], amps=at["set_amps"])
                return
            if on is None or at["on"] is None:
                return
            del self.runs[cid]
            said = self.why.pop(cid, None)
        why = said[1] if said and now - said[0] < 30 else "Switched off at the supply."
        self.poller.log.add_event(cid, "run", {"start": on["start"], "seconds": round(now - on["start"], 1), "wh": round(on["wh"], 4),
                                               "ah": round(on["ah"], 4), "peak_a": round(on["peak_a"], 4), "volts": on["volts"],
                                               "amps": on["amps"], "why": why}, now)
        self.clear_timer(cid)

    # The timer ----------------------------------------------------------------------------

    def set_timer(self, cid: str, data) -> dict:
        run = self.supply(cid)
        if not getattr(run.driver, "simulated", False):
            gate.require_writes(TOOL)
        timer = check_timer(data)
        if not self.now(run)["on"]:
            raise SettingsError("Switch the output on first: the timer switches it off.")
        self.settings.change(timers={**self.settings.timers, cid: timer})
        self.live.notes.pop(f"timer:{cid}", None)
        return timer

    def clear_timer(self, cid: str) -> None:
        self.under.pop(cid, None)
        self.live.notes.pop(f"timer:{cid}", None)
        if cid in self.settings.timers:
            self.settings.change(timers={k: v for k, v in self.settings.timers.items() if k != cid})

    def due(self, cid: str, timer: dict, now: float) -> str:
        """Why the output should go off now, or nothing."""
        if timer["until"] is not None and now >= timer["until"]:
            return "Switched off by the timer."
        run = self.poller.run(cid)
        if timer["below"] is None or run is None or not self.live.fresh(run, now):
            self.under.pop(cid, None)
            return ""
        at = self.now(run)
        if not at["on"] or at["amps"] is None or at["amps"] >= timer["below"]:
            self.under.pop(cid, None)
            return ""
        if now - self.under.setdefault(cid, now) < SETTLE:
            return ""
        return f"Switched off when the current fell under {limit(timer['below'], 'A')}."

    def tick(self, now: float | None = None) -> None:
        """Every second. Off is tried again until it goes, and says so when it cannot."""
        now = now or time.time()
        for cid, timer in list(self.settings.timers.items()):
            run = self.poller.run(cid)
            if run is None or not run.cfg["enabled"] or run.status == "ok" and self.now(run)["on"] is False:
                self.clear_timer(cid)
                continue
            why = self.due(cid, timer, now)
            if not why:
                continue
            try:
                self.why[cid] = (now, why)
                self.supplies.commit(None, {"channel": cid, "op": "output_off"}, "the timer")
                self.clear_timer(cid)
                self.poller.poll_now(cid)
            except Exception as err:  # noqa: BLE001 - a timer that cannot act has to say so, whatever the reason
                self.live.notes[f"timer:{cid}"] = {
                    "title": f"{run.cfg['title']} may still be on", "tone": "bad",
                    "text": "The timer could not switch it off because writes are off for this tool. Switch it off at the supply."
                    if isinstance(err, gate.WritesOff) else "The timer could not switch it off: it does not answer. Switch it off at the supply."}

    def wrote(self, cid: str, op: str) -> None:
        if op == "output_off":
            self.why[cid] = (time.time(), "Switched off here.")

    # For the page ----------------------------------------------------------------------------

    def view(self, cid: str, now: float | None = None) -> dict:
        now = now or time.time()
        run = self.supply(cid)
        simulated = bool(getattr(run.driver, "simulated", False))
        with self.lock:
            on = dict(self.runs[cid]) if cid in self.runs else None
        timer = self.settings.timers.get(cid)
        if on:
            on["seconds"] = round(now - on["start"], 1)
        return {"id": cid, "title": run.cfg["title"], "simulated": simulated, "fresh": self.live.fresh(run, now), **self.now(run),
                "limits": run.driver.limits(), "allowed": simulated or gate.writes_state(TOOL)["on"], "run": on,
                "timer": {**timer, "left": None if timer["until"] is None else max(0.0, timer["until"] - now)} if timer else None,
                "state": self.live.state(run, self.live.channel(cid), now)}

    def log(self, cid: str, limit: int = 60) -> list[dict]:
        return [{"id": e["id"], "end": e["ts"], **e["data"]} for e in reversed(self.poller.log.events(source=cid, kind="run", limit=limit))]
