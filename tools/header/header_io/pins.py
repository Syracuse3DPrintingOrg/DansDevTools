"""Who holds which pin, and everything that sets one.

A pin belongs to the kernel, to another program, to one job of this tool (an output, a capture, a measurement, a
signal being made), or to nobody. A pin somebody else holds is never touched. A pin with a special function (the
serial console, say) is taken over only after a confirmation, and can be put back.

What this tool drives is written to a file as well, because this kernel leaves a pin driven when the program that
held it dies: at the next start those pins become inputs again.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from pathlib import Path

from . import board
from .hardware import CONSUMER, BoardError

USES = {"output": "set as an output", "blink": "blinking", "hold": "held", "measure": "being measured",
        "capture": "being captured", "signal": "making a signal", "test": "being tested"}
MINE = ("output", "blink", "hold")   # what a new job may replace without asking
HOLD_S = 1.2          # a held button that stops saying so lets go after this long
WATCH_S = 3.0         # levels are followed this long after somebody last asked
STEP_S = 0.005


def owner(consumer: str) -> str:
    """Who has a pin, in words, from the name its holder gave the kernel."""
    c = consumer.lower()
    if "onewire" in c or c.startswith("w1"):
        return "the 1-Wire driver"
    if "spi" in c and "cs" in c:
        return "SPI, as its chip select"
    if c in ("", "?", "kernel"):
        return "the system"
    if c.startswith(("gpio-fan", "fan")):
        return "the fan driver"
    if c.startswith(("led", "act", "pwr")):
        return "a status light"
    return f"\u201c{consumer[:32]}\u201d"


class Pins:
    def __init__(self, hw, state_dir: Path) -> None:
        self.hw, self.path = hw, state_dir / "driven.json"
        self.lock = threading.RLock()
        self.jobs: dict[int, dict] = {}        # gpio -> {"use", "handle", ...} for what this tool holds
        self.was: dict[int, dict] = {}         # special functions taken over, to put back
        self.info = hw.info()
        self._read_at, self._read = 0.0, {}
        self._watched, self._watching = 0.0, None
        self.trace: deque[tuple[float, int]] = deque(maxlen=20000)
        self._reset_left_over()

    # What every pin is doing --------------------------------------------------------------

    def raw(self, fresh: bool = False) -> dict[int, dict]:
        with self.lock:
            if fresh or time.monotonic() - self._read_at > 0.15:
                self._read, self._read_at = self.hw.read(), time.monotonic()
            return self._read

    def _describe(self, gpio: int, pin: dict) -> dict:
        special = pin["function"] not in ("input", "output", "none")
        console = self.info["console"] and gpio in (14, 15)
        ours = self.jobs.get(gpio)
        out = {"gpio": gpio, "name": f"GPIO {gpio}", "kind": board.KIND.get(gpio, "gpio"), "job": board.JOB.get(gpio, ""),
               "function": pin["function"], "pull": pin["pull"], "level": pin["level"], "by": "", "use": "",
               "says": {"input": "Input", "output": "Output", "none": "Not connected inside"}.get(pin["function"], ""),
               "short": {"input": "in", "output": "out", "none": "off"}.get(pin["function"], ""), "warn": "",
               "was": self.was.get(gpio, {}).get("function", "")}
        if special:
            out["says"], out["short"] = board.words(pin["function"]), board.short(pin["function"])
        if ours:
            out.update(state="ours", use=ours["use"], by="this tool")
        elif pin["consumer"] and pin["consumer"] != CONSUMER:
            by = owner(pin["consumer"])
            # The kernel gives only its own name for a pin a bus driver has; the function says which bus.
            out.update(state="taken", by=f"the system, as {out['says']}" if special and by == "the system" else by)
        elif special:
            out["state"] = "special"
        else:
            out["state"] = "free"
        if console:
            out["warn"] = "This pin carries the serial console, the way in when the network is down."
            if special:
                out["by"] = "the serial console"
        elif gpio in (0, 1):
            out["warn"] = "Kept for the chip that tells the board which HAT is fitted. Leave it alone when a HAT is on."
        elif gpio in (2, 3):
            out["warn"] = "The board has a fixed 1.8 k\u03a9 pull-up on this pin, so it reads high with nothing connected."
        return out

    def pins(self) -> list[dict]:
        """All forty places in order."""
        with self.lock:
            raw = self.raw()
            out = []
            for place, what in enumerate(board.HEADER, 1):
                if isinstance(what, str):
                    name, text = board.SUPPLY[what]
                    out.append({"place": place, "supply": what, "name": name, "text": text, "kind": what.lower()})
                elif what in raw:
                    out.append({"place": place, **self._describe(what, raw[what])})
                else:
                    out.append({"place": place, "gpio": what, "name": f"GPIO {what}", "kind": board.KIND.get(what, "gpio"),
                                "job": board.JOB.get(what, ""), "state": "unknown", "level": None, "says": "Not known",
                                "short": "", "by": "", "use": "", "warn": "", "pull": "", "function": "", "was": ""})
            return out

    def one(self, gpio: int) -> dict:
        self.check(gpio)
        with self.lock:
            raw = self.raw(True)
            if gpio not in raw:
                raise BoardError(self.info["why"] or "The pins could not be read.")
            pin = self._describe(gpio, raw[gpio])
        job = self.jobs.get(gpio, {})
        return {**pin, "place": board.PLACE[gpio], "functions": board.in_words(self.hw.functions().get(gpio, [])),
                "hz": job.get("hz")}

    @staticmethod
    def check(gpio) -> int:
        if isinstance(gpio, bool) or not isinstance(gpio, int) or gpio not in board.PLACE:
            raise BoardError("Choose a GPIO pin on the header.")
        return gpio

    # Following the levels -------------------------------------------------------------------

    def levels(self, since: float = 0.0) -> dict:
        """The levels now, and their changes since a moment, as seen 200 times a second while somebody looks."""
        with self.lock:
            self._watched = time.monotonic()
            if self._watching is None or not self._watching.is_alive():
                self.trace.clear()
                self._watching = threading.Thread(target=self._follow, daemon=True)
                self._watching.start()
        now = time.time()
        word = self.hw.levels()
        if word is None:
            word = sum((p["level"] or 0) << g for g, p in self.raw().items())
        return {"now": now, "levels": word, "changes": [[t, w] for t, w in list(self.trace) if t > since][-4000:]}

    def _follow(self) -> None:
        last = None
        step = STEP_S if self.hw.levels() is not None else 0.2
        while time.monotonic() - self._watched < WATCH_S:
            word = self.hw.levels()
            if word is None:
                word = sum((p["level"] or 0) << g for g, p in self.raw(True).items())
            if word != last:
                self.trace.append((time.time(), word))
                last = word
            time.sleep(step)

    # Setting pins ------------------------------------------------------------------------------

    def needs_ask(self, gpio: int) -> str:
        """What a person has to agree to before this pin is set, or nothing."""
        pin = self.one(gpio)
        if pin["state"] == "special":
            if pin["by"] == "the serial console":
                return (f"{pin['name']} carries the serial console. As a plain pin it stops the console until you put it "
                        "back or the device restarts. Use it anyway?")
            return f"{pin['name']} is in use as {pin['says']}. Taking it stops that until you put it back. Use it anyway?"
        if gpio in (0, 1) and pin["state"] == "free":
            return f"{pin['name']} is kept for the identity chip of a HAT. Use it anyway?"
        return ""

    def may_take(self, gpio: int, over: bool = False, watch: bool = False) -> dict:
        """Refuse, in words, a pin that is not free for this. over: a person agreed to stop its special function.
        watch: only to look at it, which must not switch off an output of this tool's own."""
        pin = self.one(gpio)
        if pin["state"] == "taken":
            raise BoardError(f"{pin['name']} is in use by {pin['by']}, so it cannot be used here.")
        if pin["state"] == "ours" and (watch or self.jobs[gpio]["use"] not in MINE):
            raise BoardError(f"{pin['name']} is {USES[self.jobs[gpio]['use']]}. Stop that first.")
        if pin["state"] == "special" and not over:
            raise BoardError(f"{pin['name']} is in use as {pin['says']}. Use Fast Burst in Logic to watch it without "
                             "taking it over, or set it as an input on the Pins page first.")
        return pin

    def claim(self, gpio: int, use: str, handle=None, over: bool = False, **more) -> None:
        """This tool holds the pin from now on. Whatever output it had here is let go first."""
        with self.lock:
            pin = self.may_take(gpio, over, use in ("capture", "measure"))
            if pin["state"] == "special":
                raw = self.raw()[gpio]
                self.was.setdefault(gpio, {"function": pin["says"], "alt": raw["alt"], "pull": raw["pull"]})
            self.let_go(gpio)
            self.jobs[gpio] = {"use": use, "handle": handle, **more}
            self._read_at = 0.0

    def let_go(self, gpio: int) -> None:
        with self.lock:
            job = self.jobs.pop(gpio, None)
            self._read_at = 0.0
            if not job:
                return
            if job.get("stop"):
                job["stop"].set()
            if job.get("handle") is not None:
                try:
                    job["handle"].close()
                except (OSError, ValueError):
                    pass
            self._remember()

    def _remember(self) -> None:
        """Which pins would stay driven if this program died now, and what the taken ones were."""
        driven = {"driven": sorted(g for g, j in self.jobs.items() if j["use"] in (*MINE, "signal")),
                  "was": {str(g): w for g, w in self.was.items()}}
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(driven))
            os.replace(tmp, self.path)
        except OSError:
            pass

    def _reset_left_over(self) -> None:
        try:
            left = json.loads(self.path.read_text())
            driven, was = list(left["driven"]), dict(left["was"])
        except (OSError, ValueError, TypeError, KeyError):
            return
        for gpio in driven:
            try:
                pin = self.raw(True).get(self.check(gpio))
                if pin and pin["function"] == "output" and pin["consumer"] in ("", CONSUMER):
                    self.hw.set_input(gpio)
            except BoardError:
                continue
        # A pin that has its special function again (the device restarted) has nothing to put back.
        now = self.raw(True)
        self.was = {int(g): w for g, w in was.items()
                    if g.isdigit() and int(g) in now and now[int(g)]["function"] in ("input", "output")}
        self._remember()

    def set_input(self, gpio: int, pull: str, over: bool = False) -> None:
        if pull not in ("", "up", "down", "none"):
            raise BoardError("The pull is up, down or none.")
        with self.lock:
            self.claim(gpio, "output", over=over)
            self.let_go(gpio)
            self.hw.set_input(gpio, pull)
            self._read_at = 0.0
            self._remember()

    def set_output(self, gpio: int, level: int, over: bool = False) -> None:
        if level not in (0, 1) or isinstance(level, bool):
            raise BoardError("An output is 0 or 1.")
        with self.lock:
            job = self.jobs.get(gpio)
            if job and job["use"] == "output" and job["handle"]:
                job["handle"].set(level)
                self._read_at = 0.0
                return
            self.claim(gpio, "output", over=over)
            self._drive(gpio, level)

    def _drive(self, gpio: int, level: int):
        try:
            handle = self.hw.drive(gpio, level)
        except BoardError:
            self.jobs.pop(gpio, None)
            raise
        self.jobs[gpio]["handle"] = handle
        self._read_at = 0.0
        self._remember()
        return handle

    def blink(self, gpio: int, hz: float, over: bool = False) -> None:
        if isinstance(hz, bool) or not isinstance(hz, (int, float)) or not 0.1 <= hz <= 20:
            raise BoardError("A pin can blink 0.1 to 20 times a second here. Signals goes faster.")
        with self.lock:
            stop = threading.Event()
            self.claim(gpio, "blink", over=over, stop=stop, hz=hz)
            handle = self._drive(gpio, 1)

        def run() -> None:
            level = 1
            while not stop.wait(0.5 / hz):
                level ^= 1
                with self.lock:
                    if stop.is_set():
                        return
                    handle.set(level)
        threading.Thread(target=run, daemon=True).start()

    def hold(self, gpio: int, level: int, over: bool = False) -> None:
        """High or low for as long as this is called again and again: a finger on a button."""
        if level not in (0, 1) or isinstance(level, bool):
            raise BoardError("An output is 0 or 1.")
        with self.lock:
            job = self.jobs.get(gpio)
            if job and job["use"] == "hold":
                job["until"] = time.monotonic() + HOLD_S
                return
            stop = threading.Event()
            self.claim(gpio, "hold", over=over, stop=stop, until=time.monotonic() + HOLD_S)
            self._drive(gpio, level)

        def run() -> None:
            while not stop.wait(0.05):
                with self.lock:
                    job = self.jobs.get(gpio)
                    if not job or job.get("stop") is not stop:
                        return
                    if time.monotonic() > job["until"]:
                        self.let_go(gpio)
                        return
        threading.Thread(target=run, daemon=True).start()

    def put_back(self, gpio: int) -> None:
        with self.lock:
            was = self.was.get(gpio)
            if not was:
                raise BoardError(f"GPIO {gpio} had no special function to put back.")
            self.may_take(gpio)
            self.let_go(gpio)
            self.hw.put_back(gpio, was["alt"], was["pull"])
            del self.was[gpio]
            self._read_at = 0.0
            self._remember()

    def release_all(self) -> int:
        """Every output this tool holds becomes an input. Captures and measurements go on."""
        with self.lock:
            mine = [g for g, j in self.jobs.items() if j["use"] in MINE]
            for gpio in mine:
                self.let_go(gpio)
            return len(mine)

    def close(self) -> None:
        with self.lock:
            for gpio in list(self.jobs):
                self.let_go(gpio)

    def summary(self) -> dict:
        """For the tile and the top of the page, from what is held: no hardware is read."""
        with self.lock:
            out = [g for g, j in self.jobs.items() if j["use"] in MINE]
            signal = [g for g, j in self.jobs.items() if j["use"] == "signal"]
        if signal:
            return {"text": f"Making a signal on GPIO {signal[0]}", "tone": "warn", "badge": ""}
        if out:
            return {"text": f"{len(out)} output{'s' if len(out) > 1 else ''} on: GPIO " + ", ".join(map(str, sorted(out)[:4])),
                    "tone": "warn", "badge": str(len(out))}
        return {"text": "Nothing driven", "tone": "ok", "badge": ""}
