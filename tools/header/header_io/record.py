"""Watching pins: captures with a trigger, a live measurement of one pin, and the self test.

Measured on a Raspberry Pi 4 (2026-12, kernel 6.18):

    kernel edges   an idle pin moved by its own pull-up: every edge kept up to about 5 kHz, 3 in 10,000 missed at
                   10 kHz, 1 in 500 at 20 kHz, 1 in 50 at 80 kHz. The time given is 1.5 us late, 99 in 100 are within
                   6 us, and now and then one is 0.1 ms or more late.
    fast burst     the clock of SPI transfers, which has a known number of edges: a look every 0.25 us, whole
                   transfers up to 250 kHz, 98.7 % of the edges at 500 kHz, half of them at 1 MHz. Now and then an
                   interrupt hides 10 to 20 us.
"""

from __future__ import annotations

import threading
import time
from collections import deque

from .capture import MAX_EDGES, Capture, from_changes, from_events, measure
from .hardware import EVENT, BoardError

LIMITS = {
    "edges": "The kernel times each edge to about 2 \u00b5s, with one now and then 0.1 ms late. Every edge is kept up to about "
             "5 kHz; at 20 kHz about 1 in 500 is missed.",
    "burst": "The pins are looked at every quarter of a microsecond, for up to 0.1 s, whatever they are being used for. It "
             "follows clocks up to about 250 kHz. Now and then the device is busy with something else for 10 to 20 \u00b5s: when a "
             "byte does not fit, take it again.",
    "usb": "An analyzer on USB samples up to 24 million times a second and does not miss any. It takes 5 V signals too.",
}
BURST_MS = (1, 5, 20, 50, 100)


def parse(raw: bytes) -> list[tuple[int, int, int, int]]:
    """(time, 1 rising or 2 falling, gpio, running count) for each edge the kernel gave."""
    return [(t, kind, line, seq) for t, kind, line, seq, _ in EVENT.iter_unpack(raw)]


def burst(hw, gpios: list[int], ms: float, trigger: dict | None = None, names: dict | None = None, wait: float = 10.0,
          stop=None, force=None) -> Capture | None:
    """None when the trigger never came."""
    got = hw.burst({"mask": sum(1 << g for g in gpios), "ns": int(ms * 1e6), "trigger": trigger, "wait": wait}, stop, force)
    if not got.get("triggered"):
        return None
    cap = from_changes(got["changes"], gpios, got["ns"], got["step_ns"], got["at"], names)
    if got["worst_ns"] > 200_000:
        cap.notes.append(f"The device was busy: for {got['worst_ns'] / 1e6:.1f} ms in one place nothing was looked at.")
    if got.get("full"):
        cap.notes.append("The signals changed too often to keep all of it. This is the first part.")
    return cap


# ---------- Captures ----------

class Recorder:
    """One capture at a time, on a thread. status() says how it is going, result has it when it is done."""

    def __init__(self, hw, pins) -> None:
        self.hw, self.pins = hw, pins
        self.state, self.says, self.result, self.count = "idle", "", None, 0
        self.began, self.until, self.stop, self.force = 0.0, 0.0, threading.Event(), threading.Event()
        self.thread: threading.Thread | None = None
        self.done = lambda cap: None   # set by the app: keeps the capture and gives it an id

    def status(self) -> dict:
        now = time.monotonic()
        return {"state": self.state, "says": self.says, "edges": self.count, "id": self.result.id if self.result else "",
                "for": round(now - self.began, 1) if self.state in ("waiting", "running") else 0,
                "left": round(max(0.0, self.until - now), 1) if self.state == "running" and self.until else None}

    def busy(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self, job, names: dict | None = None) -> None:
        """job() returns the capture, or None with self.says set."""
        if self.busy():
            raise BoardError("A capture is running. Stop it first.")
        self.stop, self.force = threading.Event(), threading.Event()
        self.state, self.says, self.result, self.count = "waiting", "", None, 0
        self.began, self.until = time.monotonic(), 0.0

        def run() -> None:
            try:
                cap = job()
                if cap is None:
                    self.state, self.says = "failed", self.says or "Nothing was captured."
                else:
                    self.done(cap)
                    self.result, self.state = cap, "done"
            except BoardError as err:
                self.state, self.says = "failed", str(err)
            except Exception:   # noqa: BLE001 - a capture must end in words, whatever broke
                self.state, self.says = "failed", "The capture stopped because of a fault in the tool. Try again."
                raise
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def finish(self) -> None:
        self.stop.set()

    def edges(self, gpios: list[int], seconds: float, trigger: dict | None, before: float, names: dict | None = None):
        """A job for start(): kernel edges.

        trigger: {"care", "want", "edge"} on the levels, bit n for GPIO n. want None is any change of those pins.
        """
        def job() -> Capture | None:
            held = []
            try:
                for g in gpios:
                    self.pins.claim(g, "capture")
                    held.append(g)
                line = self.hw.edges(gpios)
                try:
                    return self._record(line, gpios, seconds, trigger, before, names)
                finally:
                    line.close()
            finally:
                for g in held:
                    self.pins.let_go(g)
        return job

    def _record(self, line, gpios, seconds, trigger, before, names) -> Capture | None:
        start = time.monotonic_ns()
        word = sum(line.level(g) << g for g in gpios)
        at = None if trigger else start
        kept: deque[tuple[int, int, int, int]] = deque()
        care, want = (trigger["care"], trigger["want"]) if trigger else (0, 0)
        if trigger and not trigger.get("edge") and word & care == want:
            at = start
        early = int(before * 1e9)
        stopped_early = False
        while True:
            now = time.monotonic_ns()
            if at is None:
                if self.stop.is_set():
                    self.says = "Stopped before the trigger came."
                    return None
                if self.force.is_set():
                    at = now
            if at is not None:
                self.state, self.until = "running", (at + int(seconds * 1e9)) / 1e9
                if self.stop.is_set():
                    stopped_early = True
                    break
                if now >= at + int(seconds * 1e9):
                    break
            for event in parse(line.raw(0.05)):
                kept.append(event)
                if at is None:
                    t, kind, gpio, _ = event
                    was, word = word, (word | 1 << gpio) if kind == 1 else (word & ~(1 << gpio))
                    if (was ^ word) & care and (want is None or word & care == want):
                        at = t
            self.count = len(kept)
            if at is None:
                while len(kept) > MAX_EDGES // 4 or (kept and kept[0][0] < now - early - 1_000_000_000):
                    kept.popleft()
            elif len(kept) > MAX_EDGES:
                break
        end = min(time.monotonic_ns(), at + int(seconds * 1e9))
        if len(kept) > MAX_EDGES:
            end = kept[-1][0]
        final = {g: line.level(g) for g in gpios}
        begin = max(start, at - early) if trigger else start
        cap = from_events(list(kept), gpios, final, begin, max(end, begin + 1), names)
        cap.trigger = at - begin if trigger else None
        if len(kept) > MAX_EDGES:
            cap.notes.append("The signals changed too often to keep all of it. This is the first part.")
        elif stopped_early:
            cap.notes.append("Stopped by hand.")
        if cap.missed:
            cap.notes.append(f"{cap.missed} edges came too fast to be timed. Take it again with Fast Burst.")
        return cap

    def fast(self, gpios: list[int], ms: float, trigger: dict | None, wait: float, names: dict | None = None):
        """A job for start(): a fast burst. It looks at the pins without holding them."""
        def job() -> Capture | None:
            cap = burst(self.hw, gpios, ms, trigger, names, wait, self.stop, self.force)
            if cap is None:
                self.says = "Stopped before the trigger came." if self.stop.is_set() else \
                    "The trigger did not come in a minute. Check the wire and the trigger, or take it without one."
            return cap
        return job


# ---------- One pin, live ----------

class Meter:
    """Follows one pin while somebody asks, and says what its signal is doing."""

    QUIET_S = 4.0

    def __init__(self, hw, pins) -> None:
        self.hw, self.pins = hw, pins
        self.lock = threading.Lock()
        self.gpio: int | None = None
        self.stop = threading.Event()
        self.asked = 0.0
        self.edges: deque[tuple[int, int]] = deque(maxlen=6000)   # (time, level after)
        self.level, self.total, self.missed, self.since = 0, 0, 0, 0.0
        self.fast: dict | None = None
        self.borrowed, self.says = False, ""

    def start(self, gpio: int) -> None:
        """A free pin is held as an input, with the kernel timing its edges. One in use, by a driver or by this tool's own
        signal, is looked at in bursts and left as it is."""
        self.finish()
        line, state = None, self.pins.one(gpio)["state"]
        if state == "free":
            self.pins.claim(gpio, "measure")
            try:
                line = self.hw.edges([gpio])
            except BoardError:
                self.pins.let_go(gpio)
                raise
        elif self.hw.levels() is None:
            raise BoardError(f"GPIO {gpio} is in use, and this board cannot look at a pin that is.")
        with self.lock:
            self.gpio, self.stop, self.asked = gpio, threading.Event(), time.monotonic()
            self.edges.clear()
            self.level = line.level(gpio) if line else 0
            self.total, self.missed, self.since, self.fast, self.says = 0, 0, time.time(), None, ""
        self.borrowed = line is None
        run = (self._run, (line, gpio, self.stop)) if line else (self._bursts, (gpio, self.stop, True))
        threading.Thread(target=run[0], args=run[1], daemon=True).start()

    def reset(self) -> None:
        with self.lock:
            self.total, self.missed, self.since = 0, 0, time.time()

    def finish(self) -> None:
        self.stop.set()
        gpio, self.gpio = self.gpio, None
        if gpio is not None and not self.borrowed:
            for _ in range(60):   # the thread lets the pin go
                if self.pins.jobs.get(gpio, {}).get("use") != "measure":
                    return
                time.sleep(0.02)

    def _run(self, line, gpio: int, stop: threading.Event) -> None:
        window_n, window_t = 0, time.monotonic()
        try:
            while not stop.is_set() and time.monotonic() - self.asked < self.QUIET_S:
                got = parse(line.raw(0.1))
                with self.lock:
                    for t, kind, _, _ in got:
                        level = 1 if kind == 1 else 0
                        self.total += 1
                        if level == self.level:
                            self.missed += 1
                            continue
                        self.level = level
                        self.edges.append((t, level))
                    window_n += len(got)
                now = time.monotonic()
                if now - window_t >= 0.25:
                    rate, window_n, window_t = window_n / (now - window_t), 0, now
                    if rate > 2 * 8_000 and self.hw.levels() is not None:
                        # Faster than the kernel can time well: stop its edges, which cost a core, and look in bursts.
                        line.close()
                        line = None
                        self._bursts(gpio, stop)
                        if stop.is_set() or time.monotonic() - self.asked >= self.QUIET_S:
                            return
                        line = self.hw.edges([gpio])
        except BoardError as err:
            self.says = str(err)
        finally:
            if line is not None:
                line.close()
            self.pins.let_go(gpio)

    def _bursts(self, gpio: int, stop: threading.Event, only: bool = False) -> None:
        """only: there is nothing to go back to when the signal is slow."""
        ms = 10
        while not stop.is_set() and time.monotonic() - self.asked < self.QUIET_S:
            try:
                cap = burst(self.hw, [gpio], ms)
            except BoardError as err:
                self.says = str(err)
                return
            got = measure(cap.channels[0].first, cap.channels[0].edges, cap.ns)
            with self.lock:
                self.fast = {**got, "step": cap.step}
                self.edges.clear()
                self.level = got["level"]
                self.total += len(cap.channels[0].edges)
            ms = 100 if got["hz"] is None or got["hz"] < 400 else 10
            if not only and (got["hz"] is None or got["hz"] < 4_000):
                with self.lock:
                    self.fast = None
                return
            stop.wait(0.3)

    def reading(self) -> dict:
        self.asked = time.monotonic()
        with self.lock:
            if self.gpio is None:
                return {"on": False, "says": self.says}
            now, edges, fast = time.monotonic_ns(), list(self.edges), self.fast
            out = {"on": True, "gpio": self.gpio, "total": self.total, "missed": self.missed, "since": self.since,
                   "how": "burst" if fast else "edges", "borrowed": self.borrowed, "says": self.says}
            level = self.level
        if fast:
            return {**out, **fast, "stopped_ns": None}
        # The last second, or as far back as it takes to see a slow signal, up to 20 s.
        recent = [e for e in edges if e[0] > now - 1_000_000_000]
        if len(recent) < 5:
            recent = [e for e in edges if e[0] > now - 20_000_000_000][-9:]
        got = measure(1 - recent[0][1] if recent else level, [t for t, _ in recent], 0)
        got["level"] = level
        quiet = now - edges[-1][0] if edges else None
        # Three periods without an edge: it has stopped, and the old figures are not what it does now.
        gone = got["period_ns"] is not None and quiet is not None and quiet > max(3 * got["max_ns"], 300_000_000)
        if gone or (quiet is not None and quiet > 20_000_000_000):
            got.update(hz=None, duty=None, period_ns=None, jitter_ns=None, high_ns=None, low_ns=None, steady=False)
        return {**out, **got, "edges": len(recent), "stopped_ns": quiet}


# ---------- Self test ----------

def self_test(hw, pins, gpio: int, edges: int = 100) -> dict:
    """Moves an idle pin with its own pull resistors and checks that it follows, and that every edge is seen.

    Nothing is driven: a pull is about 50 k ohm, which anything connected easily overrides, and that shows too.
    """
    pin = pins.one(gpio)
    pull = pin["pull"]
    pins.claim(gpio, "test")
    try:
        line = hw.edges([gpio])
        try:
            line.pull(gpio, "up")
            time.sleep(0.02)
            up = line.level(gpio)
            line.pull(gpio, "down")
            time.sleep(0.02)
            down = line.level(gpio)
            while line.raw(0):
                pass
            seen = 0
            if up == 1 and down == 0:
                for i in range(edges):
                    line.pull(gpio, "down" if i % 2 else "up")
                    seen += len(parse(line.raw(0.02)))
            line.pull(gpio, pull or "down")
        finally:
            line.close()
    finally:
        pins.let_go(gpio)
    out = {"gpio": gpio, "up": up, "down": down, "sent": edges if up == 1 and down == 0 else 0, "seen": seen, "tone": "ok"}
    name = f"GPIO {gpio}"
    if up == 1 and down == 0:
        if seen == edges:
            out["says"] = f"{name} works, and nothing is holding it."
            out["more"] = f"It followed its own pull-up and pull-down, and the kernel saw all {edges} edges."
        else:
            out.update(tone="warn", says=f"{name} works, but the kernel saw {seen} of {edges} edges.",
                       more="More than that means noise or something else moving the pin. Fewer means the device is very busy.")
    elif up == down:
        held = "high" if up else "low"
        if gpio in (2, 3) and up:
            out["says"] = f"{name} reads high, as it should."
            out["more"] = "The board's own 1.8 k\u03a9 pull-up is on this pin and is stronger than the pull-down of this test."
        else:
            out.update(tone="warn", says=f"Something holds {name} {held}.",
                       more=f"It stayed {held} with the pull-up and with the pull-down. If nothing is connected to it, the pin "
                            "is damaged.")
    else:
        out.update(tone="bad", says=f"{name} answered the wrong way round.", more="Run the test again. If it says the same, the pin "
                   "is damaged.")
    return out
