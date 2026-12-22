"""Making a signal on a pin: PWM, a servo, a train of pulses, a slow square wave, a stepper's step and direction.

The timing runs in a process of its own (rt.py). The signal lives only while the page that made it keeps asking
after it: when the page is left, the screen sleeps or this tool stops, the pin becomes an input again.
"""

from __future__ import annotations

import json
import math
import subprocess
import threading
import time

from .hardware import BoardError

QUIET_S = 4.0
MODES = {"pwm": "PWM", "square": "Square wave", "servo": "Servo", "train": "Pulses", "step": "Stepper"}
# Measured on a Raspberry Pi 4 with a fast burst on the same pin: 1 kHz at 25 % came out as 999.7 Hz at 25.6 %, a servo's
# 1500 us as 1485 to 1511, a pulse of 100 us as 109 and one of 20 us as 23.
LIMIT = ("A program sets each edge, to about 10 \u00b5s, and now and then one is 0.1 ms or more late. That is fine for motors, "
         "lights, servos and test signals up to 2 kHz.")


def number(body: dict, name: str, label: str, low: float, high: float, unit: str = "", whole: bool = False) -> float:
    value = body.get(name)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise BoardError(f"{label} is a number.")
    if not low <= value <= high:
        raise BoardError(f"{label} is {low:g} to {high:g}{' ' + unit if unit else ''}.")
    return int(value) if whole else value


def check(body: dict) -> dict:
    """What a page asks for, checked and complete, as rt.py takes it."""
    mode = body.get("mode")
    if mode not in MODES:
        raise BoardError("Choose PWM, a servo, pulses, a square wave or a stepper.")
    out = {"mode": mode, "gpio": body.get("gpio")}
    if mode == "pwm":
        out.update(hz=number(body, "hz", "The frequency", 1, 2000, "Hz"), duty=number(body, "duty", "The duty", 0, 100, "%"))
    elif mode == "square":
        out.update(hz=number(body, "hz", "The frequency", 0.05, 50, "Hz"), duty=50)
    elif mode == "servo":
        lo, hi = number(body, "lo_us", "The low end", 400, 2600, "\u00b5s"), number(body, "hi_us", "The high end", 400, 2600, "\u00b5s")
        if hi - lo < 50:
            raise BoardError("The high end has to be at least 50 \u00b5s above the low end.")
        out.update(us=number(body, "us", "The pulse", lo, hi, "\u00b5s"), lo_us=lo, hi_us=hi, sweep=body.get("sweep") is True,
                   seconds=number(body, "seconds", "The time for one sweep", 0.3, 30, "s"))
    elif mode == "train":
        width = number(body, "width_us", "The pulse width", 20, 5_000_000, "\u00b5s")
        period = number(body, "period_us", "The time between pulses", 100, 10_000_000, "\u00b5s")
        if period < width + 50:
            raise BoardError("The time from one pulse to the next has to be at least 50 \u00b5s longer than the pulse.")
        out.update(count=number(body, "count", "The number of pulses", 1, 1_000_000, whole=True), width_us=width, period_us=period,
                   level=1 if body.get("level", 1) else 0)
        if out["count"] * period > 600e6:
            raise BoardError("That would take more than ten minutes. Send fewer pulses or put them closer together.")
    else:
        out.update(dir_gpio=body.get("dir_gpio"), dir=1 if body.get("dir") else 0,
                   steps=number(body, "steps", "The number of steps", -1, 1_000_000, whole=True),
                   speed=number(body, "speed", "The speed", 1, 2000, "steps a second"),
                   accel=number(body, "accel", "The acceleration", 50, 20000, "steps a second each second"))
        if out["steps"] == 0:
            raise BoardError("Give at least one step.")
        if out["dir_gpio"] == out["gpio"]:
            raise BoardError("Step and direction need a pin each.")
    return out


class Maker:
    def __init__(self, hw, pins) -> None:
        self.hw, self.pins = hw, pins
        self.lock = threading.RLock()
        self.proc: subprocess.Popen | None = None
        self.spec: dict | None = None
        self.asked, self.stats, self.began, self.says = 0.0, {}, 0.0, ""

    def pins_of(self, spec: dict) -> list[int]:
        return [spec["gpio"]] + ([spec["dir_gpio"]] if spec.get("dir_gpio") is not None else [])

    def start(self, spec: dict, over: bool = False) -> None:
        with self.lock:
            self.stop()
            for g in self.pins_of(spec):
                self.pins.may_take(self.pins.check(g), over)
            for g in self.pins_of(spec):
                self.pins.claim(g, "signal", over=over)
            self.pins._remember()
            try:
                self.proc = self.hw.pulser(spec)
            except (OSError, BoardError):
                for g in self.pins_of(spec):
                    self.pins.let_go(g)
                raise BoardError("The signal could not be started. Try again.") from None
            self.spec, self.stats, self.says = spec, {}, ""
            self.asked = self.began = time.monotonic()
            threading.Thread(target=self._listen, args=(self.proc, spec), daemon=True).start()
            threading.Thread(target=self._guard, args=(self.proc,), daemon=True).start()

    def change(self, body: dict) -> bool:
        """A new speed, duty or position for the signal that runs. False when it has to be started again."""
        with self.lock:
            if not self.running() or self.spec["mode"] not in ("pwm", "square", "servo"):
                return False
            spec = check({**self.spec, **body})
            if spec["mode"] != self.spec["mode"] or spec["gpio"] != self.spec["gpio"]:
                return False
            keep = {k: v for k, v in spec.items() if k not in ("mode", "gpio")}
            if spec.get("sweep") and self.spec.get("sweep"):
                keep.pop("us")   # a sweep knows best where it is
            try:
                self.proc.stdin.write(json.dumps(keep) + "\n")
                self.proc.stdin.flush()
            except (OSError, ValueError):
                return False
            self.spec, self.asked = spec, time.monotonic()
            return True

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _listen(self, proc, spec: dict) -> None:
        for line in proc.stdout:
            try:
                stats = json.loads(line)
            except ValueError:
                continue
            if proc is self.proc:
                self.stats = stats
        proc.wait()
        with self.lock:
            if proc is self.proc:
                for g in self.pins_of(spec):
                    self.pins.let_go(g)
                if proc.returncode:
                    self.says = "The signal stopped by itself. Start it again."
                    for g in self.pins_of(spec):    # it may have died with the pin driven
                        try:
                            self.hw.set_input(g)
                        except BoardError:
                            pass
                elif self.stats.get("done"):
                    self.says = "Done."
                self.proc = None

    def _guard(self, proc) -> None:
        while proc.poll() is None:
            if time.monotonic() - self.asked > QUIET_S:
                with self.lock:
                    if proc is self.proc:
                        self.stop()
                return
            time.sleep(0.2)

    def stop(self) -> None:
        with self.lock:
            proc, spec, self.proc = self.proc, self.spec, None
            if proc is None:
                return
            try:
                proc.stdin.close()
                proc.wait(1.5)
            except (OSError, subprocess.TimeoutExpired):
                proc.kill()
                proc.wait(1.5)
            for g in self.pins_of(spec):
                self.pins.let_go(g)
                if proc.returncode:
                    try:
                        self.hw.set_input(g)
                    except BoardError:
                        pass

    def state(self) -> dict:
        """Also how the page says it is still there."""
        self.asked = time.monotonic()
        on = self.running()
        out = {"on": on, "says": self.says, "limit": LIMIT, "spec": self.spec if on else None}
        if on or self.stats:
            out.update(edges=self.stats.get("edges", 0), late_us=self.stats.get("late_us"), worst_us=self.stats.get("worst_us"),
                       us=self.stats.get("us"), seconds=round(time.monotonic() - self.began, 1) if on else None)
            if self.spec and self.spec["mode"] in ("train", "step"):
                total = self.spec["count"] if self.spec["mode"] == "train" else self.spec["steps"]
                skip = 1 if self.spec["mode"] == "step" else 0
                out["sent"], out["total"] = max(0, (out["edges"] - skip + 1) // 2), total
        return out
