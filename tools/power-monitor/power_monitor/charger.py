"""USB chargers, cables and what goes through them, worked out from a tester's samples. Arithmetic only: usbbench.py runs it.

Where the figures come from:

| What | Source |
|---|---|
| D+ and D- of a charger's fixed dividers (2.0 and 2.7 V: 5 W, 2.7 and 2.0 V: 10 W, 2.7 and 2.7 V: 12 W, 1.2 and 1.2 V) and joined together (DCP) | TI TPS2513A and TPS2514A data sheet, SLVSBY8 |
| D+ and D- that ask for a Quick Charge voltage: 0.6 and 0 V is 5 V, 3.3 and 0.6 V is 9 V, 0.6 and 0.6 V is 12 V, 3.3 and 3.3 V is 20 V, and 0.6 and 3.3 V is the mode of version 3 with small steps | Power Integrations CHY100 and CHY103 data sheets, table 1 |
| Voltage on CC for what a USB-C charger offers at 5 V: 0.25 to 0.61 V is the least, 0.70 to 1.16 V is 1.5 A, 1.31 to 2.04 V is 3 A | USB Type-C specification 2.0, table 4-36 |
| What a cable may lose at its rated current: 0.50 V in the supply wire and 0.25 V in the return, plugs included | USB Type-C specification 2.0, 4.4.1 |
"""

from __future__ import annotations

import math
from collections import deque

from .words import amount

PLUGGED = 3.0              # volts under which nothing is on the USB port
FLOOR = 0.03               # amps under which nothing is charging: the tester itself takes about this
LOSS = 0.75                # volts a cable may lose, out and back
GAP = 0.5                  # seconds between two samples that are not bridged


def _near(value: float, want: float, by: float = 0.2) -> bool:
    return abs(value - want) <= by


def fast_charge(v: float, dp: float, dn: float, cc: tuple[float, float] | None = None) -> dict:
    """What a charger is doing, in words: {"id", "title", "text", "sure"}. sure: the pins say so, and it is not a guess from the voltage."""
    def says(ident: str, title: str, text: str, sure: bool = True) -> dict:
        return {"id": ident, "title": title, "text": text, "sure": sure}

    if v < PLUGGED:
        return says("none", "No Charger", "Plug a charger into the tester.")
    volts = f"{v:.0f} V" if abs(v - round(v)) < 0.35 else f"{v:.1f} V"
    if v > 5.7:
        if _near(dp, 3.3, 0.35) and _near(dn, 0.6) and _near(v, 9, 0.9):
            return says("qc2", "Quick Charge, 9 V", "D+ and D- ask for 9 V the Quick Charge 2.0 way.")
        if _near(dp, 0.6) and _near(dn, 0.6) and _near(v, 12, 1.2):
            return says("qc2", "Quick Charge, 12 V", "D+ and D- ask for 12 V the Quick Charge 2.0 way.")
        if _near(dp, 3.3, 0.35) and _near(dn, 3.3, 0.35) and _near(v, 20, 1.5):
            return says("qc2", "Quick Charge, 20 V", "D+ and D- ask for 20 V the Quick Charge 2.0 way.")
        if _near(dp, 0.6) and dn > 2.9:
            return says("qc3", f"Quick Charge 3.0, {volts}", "D+ and D- are in the mode that moves the voltage in small steps.")
        if any(_near(v, w, 0.06 * w) for w in (9, 12, 15, 20, 28)):
            return says("pd", f"USB Power Delivery, {volts}", "Most likely: the voltage is one of its steps, and D+ and D- ask for nothing. The tester does not tell what was agreed.", False)
        return says("other", f"Fast Charging, {volts}", "Power Delivery with a voltage the phone chose (PPS), or a phone maker's own way. The tester does not tell which.", False)
    if cc:
        up = max(cc)
        if 1.31 <= up <= 2.04:
            return says("c30", "USB-C, Offers 3 A", "The charger says on the CC pin that 3 A may be drawn at 5 V.")
        if 0.70 <= up <= 1.16:
            return says("c15", "USB-C, Offers 1.5 A", "The charger says on the CC pin that 1.5 A may be drawn at 5 V.")
        if 0.25 <= up <= 0.61:
            return says("c05", "USB-C, Basic Power", "The charger offers only what a computer's port does: 0.5 to 0.9 A.")
    if _near(dp, 2.7) and _near(dn, 2.7):
        return says("a12", "5 V, up to 2.4 A", "The 12 W kind made for iPads.")
    if _near(dp, 2.7) and _near(dn, 2.0):
        return says("a10", "5 V, up to 2.1 A", "The 10 W kind made for iPads.")
    if _near(dp, 2.0) and _near(dn, 2.7):
        return says("a5", "5 V, up to 1 A", "The 5 W kind made for iPhones.")
    if _near(dp, 1.2) and _near(dn, 1.2):
        return says("s12", "5 V, up to 2 A", "D+ and D- are at 1.2 V, as chargers for Samsung tablets have them.")
    if dp > 0.35 and abs(dp - dn) < 0.12:
        return says("dcp", "5 V Wall Charger", "D+ and D- are joined, which tells a phone that it may take 1.5 A or more.")
    if _near(dp, 0.6) and dn < 0.3:
        return says("qc", "5 V, Ready for Quick Charge", "The device behind the tester asked whether the charger can do more, and stayed at 5 V.")
    return says("five", "Plain 5 V", "Nothing on D+ and D- says that more can be drawn. A computer's port looks like this, and so does a USB-C charger before its device asks.", False)


# One charger, from the moment it was plugged in ---------------------------------------------------

class Session:
    """What one charger has shown since it was plugged in: its voltage with nothing drawn, the most it gave, and how far it sagged."""

    def __init__(self) -> None:
        self.since: float | None = None
        self.reset()

    def reset(self) -> None:
        self.since = None
        self.gone = 0.0
        self.free: float | None = None            # volts at 5 V with next to nothing drawn
        self.top_w, self.top = 0.0, (0.0, 0.0)    # the most watts, and the volts and amps then
        self.low: float | None = None
        self.levels: dict[int, float] = {}        # seconds at each voltage step
        self.seen: dict[str, dict] = {}           # each way of charging that showed, by its id
        self.kinds: dict[str, float] = {}

    def feed(self, rows: list[tuple], cc=None) -> None:
        """Samples (t, v, a, dp, dn) in their order. A quarter second of them is one step: nothing shorter names a charger."""
        for i in range(0, len(rows), 25):
            part = rows[i:i + 25]
            n = len(part)
            t = part[-1][0]
            v, a, dp, dn = (math.fsum(r[k] for r in part) / n for k in (1, 2, 3, 4))
            if v < PLUGGED:
                self.gone = self.gone or t
                if t - self.gone > 2 and self.since is not None:
                    self.reset()
                    self.gone = t
                continue
            self.gone = 0.0
            if self.since is None:
                self.since = t
            if a < FLOOR * 2 and v < 5.7:
                self.free = v if self.free is None else self.free + 0.2 * (v - self.free)
            if v * a > self.top_w:
                self.top_w, self.top = v * a, (v, a)
            if a > 0.2 and v < 5.7:
                self.low = v if self.low is None else min(self.low, v)
            step = n / 100
            level = min((5, 9, 12, 15, 20, 28), key=lambda x: abs(x - v))
            self.levels[level] = self.levels.get(level, 0.0) + step
            got = fast_charge(v, dp, dn, cc)
            self.kinds[got["id"]] = self.kinds.get(got["id"], 0.0) + step
            self.seen[got["id"]] = got

    def public(self) -> dict:
        """The way of charging worth telling is the best that lasted a second."""
        order = ("pd", "qc3", "qc2", "other", "c30", "a12", "a10", "s12", "c15", "a5", "qc", "dcp", "c05", "five")
        best = next((k for k in order if self.kinds.get(k, 0) >= 1.0), "")
        return {"since": self.since, "free": self.free, "watts": self.top_w, "volts": self.top[0], "amps": self.top[1], "low": self.low,
                "levels": sorted(k for k, s in self.levels.items() if s >= 1.0), "kind": self.seen[best]["title"] if best else ""}


# A cable --------------------------------------------------------------------------------------------

class Level:
    """The volts and amps now, once they have been still for a moment."""

    NEED = 150                 # samples: 1.5 seconds

    def __init__(self) -> None:
        self.rows: deque = deque(maxlen=self.NEED)

    def feed(self, rows: list[tuple]) -> None:
        self.rows.extend((r[1], r[2]) for r in rows)

    def steady(self) -> tuple[float, float] | None:
        """(volts, amps), averaged. None while they move, or nothing is plugged in."""
        if len(self.rows) < self.NEED:
            return None
        volts, amps = [r[0] for r in self.rows], [r[1] for r in self.rows]
        v, a = math.fsum(volts) / len(volts), math.fsum(amps) / len(amps)
        half = self.NEED // 2
        first, last = math.fsum(amps[:half]) / half, math.fsum(amps[-half:]) / half
        vfirst, vlast = math.fsum(volts[:half]) / half, math.fsum(volts[-half:]) / half
        if v < PLUGGED or abs(last - first) > max(0.02, 0.03 * a) or abs(vlast - vfirst) > 0.03:
            return None
        return v, a


def cable(bare: tuple[float, float], through: tuple[float, float], free: float | None = None) -> dict:
    """What a cable is worth, from the volts and amps without it and with it, and the volts with nothing drawn when they are known.

    {"milliohms", "good_for", "verdict", "text", "rough", "drops": [[amps, volts lost, watts lost]]}. Raises ValueError with a sentence.
    """
    (v1, a1), (v2, a2) = bare, through
    if min(a1, a2) < 0.3:
        raise ValueError("Too little current for this. Use something that draws at least half an ampere, such as a phone that is not full.")
    if abs(v1 - v2) > 2.0 and abs(v1 - round(v1)) < 0.6 and v1 > 7 > v2 or v2 - v1 > 1.0:
        raise ValueError(f"The charger gave {amount(v1, 'V')} the first time and {amount(v2, 'V')} the second. Measure again with a load that stays at one voltage.")
    inner = max(0.0, (free - v1) / a1) if free is not None and v1 < 5.7 and free < 5.7 else None       # the charger's own sag, per ampere
    apart = abs(a1 - a2) / max(a1, a2)
    ohms = ((free - v2) / a2 - inner) if inner is not None else (v1 - v2) / a2
    rough = apart > 0.1 and inner is None
    if ohms < -0.02:
        raise ValueError("The voltage was higher with the cable than without it, so something else changed. Measure again.")
    ohms = max(0.0, ohms)
    good = next((amps for amps in (5, 3, 2, 1) if ohms * amps <= LOSS), 0)
    lost = [[amps, round(ohms * amps, 3), round(ohms * amps * amps, 2)] for amps in (1, 2, 3, 5)]
    if good == 5:
        verdict, text = "Fine for 5 A", "It loses little even at the most a USB cable carries."
    elif good == 3:
        verdict, text = "Fine for 3 A, not for 5 A", "Good for phones, tablets and 60 W laptop chargers."
    elif good == 2:
        verdict, text = "Fine for 2 A, not for 3 A", "A phone charges, but fast charging at 5 V will be slower than it could be."
    elif good == 1:
        verdict, text = "Good for 1 A at most", "Charging is slow with it. Keep it for a keyboard or a light."
    else:
        verdict, text = "Do not charge with it", "It loses so much that a phone may stop charging, and it gets warm. It is broken, or very thin."
    return {"milliohms": round(ohms * 1000), "good_for": good, "verdict": verdict, "text": text, "rough": rough, "drops": lost,
            "bare": [round(v1, 3), round(a1, 3)], "through": [round(v2, 3), round(a2, 3)]}


# What went through -------------------------------------------------------------------------------------

class Count:
    """Watt hours and amp hours of one charge, or of what a power bank gives, with an end it finds by itself.

    It starts when more than START amps have flowed for a second. A charge ends when the watts have stayed under a
    twenty-fifth of the most for a minute: that is the trickle at the end. It ends at once when the plug is pulled, or
    when a power bank switches itself off.
    """

    START, QUIET, GONE = 0.05, 60.0, 8.0

    def __init__(self, kind: str, name: str, now: float, label: float | None = None, speed: float = 1.0) -> None:
        self.kind, self.name, self.label = kind, name, label      # kind: charge, or bank for a power bank giving
        self.speed = speed
        self.state, self.why = "waiting", ""
        self.began, self.last = now, None
        self.start: float | None = None
        self.wh = self.ah = self.seconds = self.missed = 0.0
        self.top_w = 0.0
        self.smooth: float | None = None
        self.quiet = self.gone = self.flowing = 0.0

    def feed(self, rows: list[tuple]) -> None:
        for t, v, a, *_ in rows:
            if self.state == "done":
                return
            dt, self.last = (t - self.last if self.last is not None else 0.0), t
            if dt <= 0:
                continue
            if self.state == "waiting":
                self.flowing = self.flowing + dt if a > self.START and v > PLUGGED else 0.0
                if self.flowing >= 1.0:
                    self.state, self.start, self.seconds = "running", t - 1.0, 0.0
                    self._count(v, a, 1.0)
                continue
            if dt > GAP:                            # the tester was away: nothing is made up for that time
                self.missed += dt
                continue
            self._count(v, a, dt)
            w = v * a
            self.smooth = w if self.smooth is None else self.smooth + min(1.0, dt * self.speed / 5) * (w - self.smooth)
            self.top_w = max(self.top_w, self.smooth)
            self.quiet = self.quiet + dt * self.speed if self.smooth < max(0.25, 0.04 * self.top_w) else 0.0
            self.gone = self.gone + dt * self.speed if v < PLUGGED else 0.0
            if self.gone >= self.GONE:
                self.finish("The power bank switched off." if self.kind == "bank" else "It was unplugged.", self.gone)
            elif self.quiet >= (self.GONE if self.kind == "bank" else self.QUIET):
                self.finish("The power bank stopped giving." if self.kind == "bank" else "It is full: it only takes a trickle now.", self.quiet)

    def _count(self, v: float, a: float, dt: float) -> None:
        hours = dt * self.speed / 3600
        self.ah += a * hours
        self.wh += v * a * hours
        self.seconds += dt * self.speed

    def finish(self, why: str, idle: float = 0.0) -> None:
        if self.state != "done":
            self.state, self.why = "done", why
            self.seconds = max(0.0, self.seconds - idle)       # the wait that showed it was over is not part of it

    def public(self) -> dict:
        return {"state": self.state, "kind": self.kind, "name": self.name, "label": self.label, "began": self.began, "start": self.start,
                "seconds": round(self.seconds, 1), "wh": round(self.wh, 4), "ah": round(self.ah, 5), "top_w": round(self.top_w, 2), "why": self.why,
                "missed": round(self.missed), "watts": round(self.smooth or 0.0, 3)}


def bank(runs: list[dict]) -> list[dict]:
    """What comes back out of each power bank: its newest charge against its newest discharge, by name.

    [{"name", "in_wh", "out_wh", "percent", "cells" (mAh at 3.7 V, as its label counts), "label"}]"""
    out = []
    for name in dict.fromkeys(r["name"] for r in runs if r["name"]):
        mine = [r for r in runs if r["name"] == name]
        given = next((r for r in mine if r["kind"] == "bank"), None)
        taken = next((r for r in mine if r["kind"] == "charge"), None)
        if given is None:
            continue
        label = given.get("label") or (taken or {}).get("label")
        out.append({"name": name, "out_wh": given["wh"], "in_wh": taken["wh"] if taken else None, "label": label,
                    "percent": round(100 * given["wh"] / taken["wh"], 1) if taken and taken["wh"] > 0 else None,
                    "cells": round(given["wh"] / 3.7 * 1000)})
    return out
