"""Bench supply control: set voltage, set the current limit, switch the output. Gated twice.

1. Writes must be on for this tool on this device (benchkit.gate, read again on
   every request).
2. Every write except Output off needs a confirmation: prepare names exactly
   what will be sent and returns a token that is good once, for one minute,
   for that action only. Output off is the safe direction and is sent at once
   (writes still have to be on).

Before Output on, the setpoints are read back and must be finite numbers
inside the supply's range, and they must be the same at commit as when the
person confirmed: a knob turned on the front panel in between refuses the
write. Every write is read back and a mismatch is reported. Each one is
logged as an event.

Only supplies can be written. Inverters, charge controllers, meters and
Home Assistant are read only, whatever the switch says.
"""

from __future__ import annotations

import asyncio
import math
import threading

from benchkit import gate, regmap

TOOL = "power-monitor"
OPS = {"set_voltage": "Set voltage", "set_current": "Set current limit", "output_on": "Output on",
       "output_off": "Output off"}


class ActionError(ValueError):
    pass


class ConfirmError(PermissionError):
    pass


def check_action(raw) -> dict:
    if not isinstance(raw, dict):
        raise ActionError("action is an object with channel, op and value")
    cid, op = raw.get("channel"), raw.get("op")
    if not isinstance(cid, str) or len(cid) > 31 or op not in OPS:
        raise ActionError(f"op is one of {', '.join(OPS)}")
    value = raw.get("value")
    if op in ("set_voltage", "set_current"):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ActionError("value is a finite number")
        value = float(value)
    else:
        value = None
    return {"channel": cid, "op": op, "value": value}


class Supplies:
    def __init__(self, poller) -> None:
        self.poller = poller
        self.confirm = gate.Confirmations(ttl=60)
        self._expect: dict[str, dict] = {}
        self._lock = threading.Lock()

    def _gate(self, cid: str) -> None:
        """Writes must be on, except for the simulated supply: nothing real is behind it."""
        run = self.poller.run(cid)
        if not getattr(run.driver if run else None, "simulated", False):
            gate.require_writes(TOOL)

    def _driver(self, cid: str):
        run = self.poller.run(cid)
        if run is None or run.driver is None or not getattr(run.driver, "is_supply", False):
            raise ActionError("That channel is not a supply this tool can control")
        return run.driver

    def _do(self, driver, method: str, *args):
        """Run a driver's supply call on the poller's loop (Modbus) or in a worker thread (SCPI)."""
        if getattr(driver, "blocking", True):
            return self.poller.call(asyncio.to_thread(getattr(driver, method + "_sync"), *args))
        return self.poller.call(getattr(driver, method)(*args))

    def state(self, cid: str) -> dict:
        return self._do(self._driver(cid), "supply_state")

    def prepare(self, raw) -> dict:
        action = check_action(raw)
        self._gate(action["channel"])
        driver = self._driver(action["channel"])
        try:
            plan = driver.plan_write(action["op"], action["value"])
        except (regmap.MapError, ValueError) as err:
            raise ActionError(str(err)) from err
        if action["op"] == "output_off":
            return {"token": None, "confirm": False, "summary": plan["text"],
                    "note": "Output off is sent without a confirmation: it is the safe direction."}
        st = self.state(action["channel"])
        lines = [plan["text"] + "."]
        expect = None
        if action["op"] == "output_on":
            if st["output_on"]:
                lines.append("The output is already on: nothing will be sent.")
            expect = {"voltage_set": st["voltage_set"], "current_set": st["current_set"]}
            lines.append(f"The output will come on at {st['voltage_set']:g} V with a {st['current_set']:g} A limit.")
        else:
            what = "voltage" if action["op"] == "set_voltage" else "current limit"
            unit = "V" if action["op"] == "set_voltage" else "A"
            lines.append(f"The {what} goes to {action['value']:g} {unit}.")
            if st["output_on"]:
                lines.append("The output is on: the new setting takes effect at once.")
        token = self.confirm.issue(action)
        with self._lock:
            if len(self._expect) > 200:
                self._expect.clear()
            self._expect[token] = expect or {}
        # says: the same without the register or command, for the device's screen.
        return {"token": token, "confirm": True, "summary": " ".join(lines), "says": " ".join(lines[1:]), "expires_in": 60,
                "state": st}

    def commit(self, token: str | None, raw, who: str = "") -> dict:
        action = check_action(raw)
        self._gate(action["channel"])
        driver = self._driver(action["channel"])
        expect = None
        if action["op"] != "output_off":
            if not isinstance(token, str) or not self.confirm.redeem(token, action):
                raise ConfirmError("The confirmation is missing, used, expired, or for a different action. "
                                   "Prepare the write again.")
            with self._lock:
                expect = self._expect.pop(token, {}) or None
        try:
            result = self._do(driver, "write", action["op"], action["value"], expect)
        except (regmap.MapError, ValueError) as err:
            self.poller.log.add_event(action["channel"], "write-refused", {**action, "error": str(err), "by": who})
            raise ActionError(str(err)) from err
        self.poller.log.add_event(action["channel"], "write", {**action, **result, "by": who})
        return result
