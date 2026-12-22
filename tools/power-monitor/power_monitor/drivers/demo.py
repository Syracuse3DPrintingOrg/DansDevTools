"""Readings that are made up, to try the screen with nothing wired. Every page marks them as simulated.

A load and a battery are functions of the time alone, so their history can be
filled in backwards and the line has no seam. The supply keeps its settings and
drives an 8 ohm resistor.
"""

from __future__ import annotations

import math
import threading
import time

from ..units import Reading

KINDS = {"load": "A workbench on a smart plug", "battery": "A 12 V battery running down", "supply": "A bench supply with a resistor on it",
         "tester": "A USB tester with a phone behind it", "meter": "A bench multimeter", "cell": "A battery tester with a lithium cell"}
LOAD_OHMS = 8.0
CYCLE = 5 * 3600.0          # the battery: four hours down, one hour back up
CAPACITY = 7.0


def _noise(t: float, seed: float) -> float:
    """-1 to 1, the same for the same moment."""
    x = math.sin(math.floor(t) * 12.9898 + seed * 78.233) * 43758.5453
    return 2 * (x - math.floor(x)) - 1


def load(t: float) -> dict[str, float]:
    """Lamps, a soldering station that comes on for 7 minutes in 20, and a fume fan."""
    watts = 38 + 1.2 * _noise(t, 1)
    at = t % 1200
    if at < 420:
        heating = at < 45 or (at % 14) < 5
        watts += 12 + (62 + 3 * _noise(t, 2) if heating else 0) + (25 * math.exp(-at) if at < 5 else 0)
    if t % 7200 < 2700:
        watts += 21 + _noise(t, 3)
    volts = 120.6 + 1.4 * math.sin(t / 5400) + 0.15 * _noise(t, 4) - watts * 0.004
    return {"voltage": volts, "current": watts / volts / 0.94, "power": watts}


def battery(t: float) -> dict[str, float]:
    at = t % CYCLE
    if at < 14400:
        used = at / 14400
        amps = 1.5 + 0.04 * _noise(t, 5)
        volts = 12.75 - 0.35 * (1 - math.exp(-at / 90)) - 1.05 * used - 0.6 * used ** 8
    else:
        back = (at - 14400) / 3600
        amps = -12.0 * (1 - back) - 0.05        # puts back what the discharge took
        volts = 10.9 + 3.4 * (1 - math.exp(-back * 5)) - 0.2 * back
    volts += 0.004 * _noise(t, 6)
    return {"voltage": volts, "current": amps, "power": abs(volts * amps)}


def last_full(now: float) -> float:
    return now - now % CYCLE


UNITS = {"voltage": "V", "current": "A", "power": "W"}


class DemoDriver:
    blocking = True
    simulated = True

    def __init__(self, cfg: dict, ctx, clock=time.time) -> None:
        self.cfg = cfg
        self.kind = cfg["kind"]
        self.clock = clock
        self.lock = threading.Lock()
        self.vset, self.iset, self.on = 12.0, 2.0, False

    @property
    def is_supply(self) -> bool:
        return self.kind == "supply"

    def _output(self) -> tuple[float, float, str]:
        if not self.on:
            return 0.0, 0.0, ""
        amps = self.vset / LOAD_OHMS
        if amps > self.iset:
            return self.iset * LOAD_OHMS, self.iset, "Constant current"
        return self.vset, amps, "Constant voltage"

    def read_sync(self) -> Reading:
        rd = Reading()
        now = self.clock()
        if self.kind == "supply":
            with self.lock:
                volts, amps, mode = self._output()
                rd.add("voltage", round(volts + (0.004 * _noise(now, 7) if self.on else 0), 3), "V")
                rd.add("current", round(amps + (0.002 * _noise(now, 8) if self.on else 0), 3), "A")
                rd.add("power", round(volts * amps, 3), "W")
                rd.add("voltage-setpoint", self.vset, "V", "setpoint")
                rd.add("current-setpoint", self.iset, "A", "setpoint")
                rd.add("output", int(self.on), "", "state", "On" if self.on else "Off")
                if mode:
                    rd.info["mode"] = mode
        else:
            for key, value in (load if self.kind == "load" else battery)(now).items():
                rd.add(key, round(value, 3), UNITS[key])
        rd.info["simulated"] = "yes"
        return rd

    def close_sync(self) -> None:
        pass

    # The supply, as supply.py drives a real one ----------------------------------------

    def limits(self) -> dict:
        return {"voltage": [0.0, 30.0], "current": [0.0, 5.0]}

    def supply_state_sync(self) -> dict:
        with self.lock:
            return {"voltage_set": self.vset, "current_set": self.iset, "output_on": self.on, "mode": self._output()[2],
                    "limits": self.limits()}

    def plan_write(self, op: str, value: float | None = None) -> dict:
        if op in ("set_voltage", "set_current"):
            top = self.limits()["voltage" if op == "set_voltage" else "current"][1]
            if value is None or isinstance(value, bool) or not math.isfinite(value) or not 0 <= value <= top:
                raise ValueError(f"{value!r} is outside 0 to {top:g}")
        elif op not in ("output_on", "output_off"):
            raise ValueError("unknown action")
        return {"text": "Nothing real is switched: this supply is simulated", "value": value}

    def write_sync(self, op: str, value: float | None, expect: dict | None = None) -> dict:
        self.plan_write(op, value)
        with self.lock:
            was = self.on
            if op == "set_voltage":
                self.vset = float(value)
            elif op == "set_current":
                self.iset = float(value)
            else:
                self.on = op == "output_on"
        return {"ok": True, "written": True, "was_on": was, "readback": value, "message": "Done"}

    def burst(self, seconds: float, stop, wait: float, on_wait=None, clock=time.monotonic, sleep=time.sleep) -> dict:
        """An inrush as a motor on 12 V would give it."""
        end = clock() + 1.5
        while clock() < end and not stop.is_set():
            sleep(0.05)
        rows = []
        for i in range(0, int(seconds * 1000) + 50):
            t = i - 50
            amps = 0.02 if t < 0 else 1.4 + 7.2 * math.exp(-t / 38) * (1 - math.exp(-t / 2.5)) + 0.03 * math.sin(t / 3)
            rows.append([float(t), round(amps + 0.01 * _noise(i, 9), 4)])
        return {"rows": rows, "quiet": 0.02}
