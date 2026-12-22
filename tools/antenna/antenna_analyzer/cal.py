"""Calibration: taking the analyzer's own bridge, plugs and test cable out of the reading.

Three known things on port 1 (an open, a short and a load) give the three error terms of a reflection measurement:
directivity e00, source match e11 and reflection tracking e10e01. A cable from port 1 to port 2 gives transmission
tracking. The model, with M the measured and G the real reflection:

    M = e00 + e10e01 G / (1 - e11 G)      that is      e00 + G M e11 - G (e00 e11 - e10e01) = M

which is linear in its three unknowns, so the standards may be anything that is known and need not be ideal.
S21 uses the enhanced response model: these analyzers send from port 1 only, so the match of port 2 stays in the
reading. With e11 and the measured S11 the source's own mismatch comes out:

    S21 = (S21m - e30) (1 - e11 S11) / ((S21thru - e30) (1 - e11 S11thru))

References: Agilent AN 1287-3 (error correction), D. Rytting, "Network Analyzer Error Models and Calibration
Methods". scikit-rf is used by the tests to check both.
"""

from __future__ import annotations

import bisect
import cmath
import math
import time

from . import rf

STEPS = ("open", "short", "load", "thru", "isolation")
NEEDED = ("open", "short", "load")
NAMES = {"open": "open", "short": "short", "load": "load", "thru": "through", "isolation": "isolation"}
IDEAL = {"name": "Ideal", "open_c": 0.0, "open_ps": 0.0, "short_ps": 0.0, "load_r": 50.0}
# How far outside the calibrated range is still inside it: rounding, not a real difference.
SLACK = 2e-6


def standard(step: str, kit: dict, f: float) -> complex:
    """What a standard really reflects at a frequency. open_c is in fF, the delays are one way in ps."""
    w = math.tau * f
    if step == "open":
        y = 1j * w * kit.get("open_c", 0.0) * 1e-15 * rf.Z0
        return (1 - y) / (1 + y) * cmath.exp(-2j * w * kit.get("open_ps", 0.0) * 1e-12)
    if step == "short":
        return -cmath.exp(-2j * w * kit.get("short_ps", 0.0) * 1e-12)
    return rf.reflection(complex(kit.get("load_r", 50.0)))


def solve(m: tuple[complex, complex, complex], g: tuple[complex, complex, complex]) -> tuple[complex, complex, complex]:
    """(e00, e11, e10e01) from three measured values and what they should have been."""
    # Rows: 1, G M, -G = M. Subtracting the first row leaves two equations in e11 and delta.
    (m1, m2, m3), (g1, g2, g3) = m, g
    a, b, r = g2 * m2 - g1 * m1, g1 - g2, m2 - m1
    c, d, s = g3 * m3 - g1 * m1, g1 - g3, m3 - m1
    det = a * d - b * c
    if abs(det) < 1e-12:
        raise ValueError("the standards do not differ")
    e11, delta = (r * d - b * s) / det, (a * s - r * c) / det
    e00 = m1 - g1 * m1 * e11 + g1 * delta
    return e00, e11, e00 * e11 - delta


class Calibration:
    """Raw readings of the standards, and the error terms worked out from them."""

    def __init__(self, freqs: list[int], raw: dict[str, list[complex]], kit: dict | None = None, **about) -> None:
        self.freqs, self.raw, self.kit = freqs, raw, {**IDEAL, **(kit or {})}
        self.id = str(about.get("id", ""))
        self.name = str(about.get("name", ""))
        self.made = float(about.get("made") or time.time())
        self.device = str(about.get("device", ""))        # the analyzer it belongs to, by serial number where it has one
        self.model = str(about.get("model", ""))
        self.breaks = [float(b) for b in about.get("breaks") or []]
        self.speed = str(about.get("speed", ""))
        if not all(k in raw for k in NEEDED):
            raise ValueError("a calibration needs an open, a short and a load")
        self.e00, self.e11, self.track = [], [], []
        for i, f in enumerate(freqs):
            g = (standard("load", self.kit, f), standard("open", self.kit, f), standard("short", self.kit, f))
            a, b, c = solve((raw["load"][i], raw["open"][i], raw["short"][i]), g)
            self.e00.append(a)
            self.e11.append(b)
            self.track.append(c)
        self.two = "thru" in raw
        self.leak = raw.get("isolation") or [0j] * len(freqs)
        self.through = []
        if self.two:
            seen = raw.get("thru_s11")
            for i in range(len(freqs)):
                back = self._gamma(seen[i], self.e00[i], self.e11[i], self.track[i]) if seen else 0j
                self.through.append((raw["thru"][i] - self.leak[i]) * (1 - self.e11[i] * back))

    @staticmethod
    def _gamma(m: complex, e00: complex, e11: complex, track: complex) -> complex:
        d = m - e00
        q = track + d * e11
        return d / q if q else 0j

    @property
    def start(self) -> int:
        return self.freqs[0]

    @property
    def stop(self) -> int:
        return self.freqs[-1]

    def covers(self, start: float, stop: float) -> bool:
        return start >= self.start * (1 - SLACK) and stop <= self.stop * (1 + SLACK)

    def _place(self, f: float) -> tuple[int, int, float] | None:
        """The two calibrated points a frequency lies between, and how far along. None outside the calibration."""
        fs, n = self.freqs, len(self.freqs)
        if f < fs[0] * (1 - SLACK) or f > fs[-1] * (1 + SLACK):
            return None
        i = bisect.bisect_left(fs, f)
        if i <= 0 or n < 2:
            return 0, 0, 0.0
        if i >= n:
            return n - 1, n - 1, 0.0
        if fs[i] == f:
            return i, i, 0.0
        a, b = fs[i - 1], fs[i]
        # Above 300 MHz a NanoVNA measures on a harmonic of its generator, and the error terms step where it changes
        # to the next one. Between two points on either side of such a step a straight line means nothing: the line
        # through the two nearest points on the same side is followed instead, as the NanoVNA's firmware does.
        for edge in self.breaks:
            if a < edge <= b:
                if f < edge:
                    return (i - 2, i - 1, (f - fs[i - 2]) / (a - fs[i - 2])) if i >= 2 and fs[i - 2] >= edge - 4 * (b - a) else (i - 1, i - 1, 0.0)
                return (i, i + 1, (f - b) / (fs[i + 1] - b)) if i + 1 < n else (i, i, 0.0)
        return i - 1, i, (f - a) / (b - a)

    def apply(self, freqs: list[float], s11: list[complex], s21: list[complex] | None) -> tuple[list[complex], list[complex] | None, int]:
        """The corrected readings, and how many points lay outside the calibration (those are left as measured)."""
        out1, out2, outside = [], [], 0
        two = s21 is not None and self.two
        for k, f in enumerate(freqs):
            where = self._place(f)
            if where is None:
                outside += 1
                out1.append(s11[k])
                if s21 is not None:
                    out2.append(s21[k])
                continue
            i, j, t = where
            e00 = self.e00[i] + (self.e00[j] - self.e00[i]) * t
            e11 = self.e11[i] + (self.e11[j] - self.e11[i]) * t
            track = self.track[i] + (self.track[j] - self.track[i]) * t
            g = self._gamma(s11[k], e00, e11, track)
            out1.append(g)
            if s21 is None:
                continue
            if not two:
                out2.append(s21[k])
                continue
            leak = self.leak[i] + (self.leak[j] - self.leak[i]) * t
            through = self.through[i] + (self.through[j] - self.through[i]) * t
            out2.append((s21[k] - leak) * (1 - e11 * g) / through if through else 0j)
        return out1, (out2 if s21 is not None else None), outside

    # Kept as text ---------------------------------------------------------------------------

    def dump(self) -> dict:
        return {"format": 1, "id": self.id, "name": self.name, "made": self.made, "device": self.device, "model": self.model,
                "breaks": self.breaks, "speed": self.speed, "kit": self.kit, "freqs": self.freqs,
                "raw": {k: [[round(v.real, 7), round(v.imag, 7)] for v in vs] for k, vs in self.raw.items()}}

    @classmethod
    def load(cls, data: dict) -> "Calibration":
        freqs = [int(f) for f in data["freqs"]]
        raw = {str(k): [complex(float(a), float(b)) for a, b in vs] for k, vs in data["raw"].items()}
        if not 2 <= len(freqs) <= 20000 or any(len(v) != len(freqs) for v in raw.values()) or any(b <= a for a, b in zip(freqs, freqs[1:])):
            raise ValueError("this is not a whole calibration")
        return cls(freqs, raw, data.get("kit"), **{k: data.get(k) for k in ("id", "name", "made", "device", "model", "breaks", "speed")})

    def about(self, now: float | None = None) -> dict:
        age = max(0.0, (now or time.time()) - self.made)
        return {"id": self.id, "name": self.name, "made": self.made, "start": self.start, "stop": self.stop, "points": len(self.freqs),
                "two": self.two, "device": self.device, "model": self.model, "kit": self.kit["name"], "age": age, "warning": aged(age)}


def aged(age: float) -> str:
    """What time does to a calibration. The analyzers do not tell their temperature, so this goes by the clock."""
    if age > 30 * 86400:
        return "This calibration is more than a month old. Plugs wear and the analyzer drifts: do it again before you trust a small difference."
    if age > 86400:
        return "This calibration is more than a day old. Check it with the load on, or do it again, if the room is warmer or colder than it was."
    if age > 4 * 3600:
        return "Good while the analyzer stays at the temperature it was calibrated at. After it has been outdoors or in the sun, check it with the load on."
    return ""


# Was that really the standard? -----------------------------------------------------------------

def judge(step: str, s11: list[complex], s21: list[complex], earlier: dict[str, list[complex]],
          again: list[complex] | None = None, before: "Calibration | None" = None, freqs: list[int] | None = None) -> dict:
    """{"ok", "kind": "" | "refuse" | "ask", "says"} for a standard just measured, raw.

    How much a bare analyzer reads for a load differs from one make to the next (some have a directivity as poor as
    -3 dB), so the standards are compared with each other as far as possible, and only the first with a fixed limit.
    """
    size = rf.median([abs(v) for v in s11])

    def apart(a: list[complex], b: list[complex]) -> float:
        return rf.median([abs(x - y) for x, y in zip(a, b)])

    def no(says: str) -> dict:
        return {"ok": False, "kind": "refuse", "says": says}

    def ask(says: str) -> dict:
        return {"ok": False, "kind": "ask", "says": says}

    if again and step in NEEDED and size and apart(s11, again) > max(0.03 * size, 0.02):
        return no("The reading moved while it was measured. Tighten the plug until it stops turning, keep the cable still, and measure again.")
    if step == "open":
        if size < 0.25:
            return no("This reads like the load, not the open: almost nothing comes back. Take off what is on port 1, or put the open cap on it.")
    if step == "short":
        first = earlier.get("open")
        if size < 0.25:
            return no("This reads like the load, not the short: almost nothing comes back. Put the short on port 1.")
        if first and apart(s11, first) < 0.3 * rf.median([abs(v) for v in first]):
            return no("This still reads like the open. Take the open off port 1 and put the short on it, the one with a solid middle.")
    if step == "load":
        a, b = earlier.get("open"), earlier.get("short")
        if a and b:
            span = apart(a, b)
            if apart(s11, a) < 0.08 * span:
                return no("This still reads like the open: everything comes back. Put the load on port 1.")
            if apart(s11, b) < 0.08 * span:
                return no("This still reads like the short: everything comes back. Put the load on port 1.")
    if step == "thru":
        got, quiet = rf.median([abs(v) for v in s21]), earlier.get("load_s21")
        floor = rf.median([abs(v) for v in quiet]) if quiet else 0.0
        if got < max(0.05, 5 * floor):
            return no("Nothing arrives at port 2. Join port 1 and port 2 with the cable, and check both ends.")
    if step == "isolation":
        through = earlier.get("thru")
        if through and rf.median([abs(v) for v in s21]) > 0.05 * rf.median([abs(v) for v in through]):
            return no("The two ports are still joined. Take the cable off, and put the load on port 1.")
    if before and freqs and step in NEEDED and before.covers(freqs[0], freqs[-1]):
        # The same analyzer has been calibrated before: the reading should lie near what that standard gave then.
        then = {k: [rf.at(before.freqs, before.raw[k], f) for f in freqs] for k in NEEDED}
        near = min(then, key=lambda k: apart(s11, then[k]))
        if near != step and apart(s11, then[near]) < 0.25 * apart(s11, then[step]):
            return ask(f"This looks like the {NAMES[near]}: it reads the way the {NAMES[near]} did in the last calibration. Is the {NAMES[step]} on port 1?")
    if step in ("open", "short") and freqs and len(freqs) > 10:
        # With no older calibration to go by: followed down to 0 Hz the open ends at +1 and the short at -1.
        far = _at_zero(freqs, s11)
        if far is not None and (abs(far) > 2.3) == (step == "open") and not 1.0 < abs(far) < 2.3:
            other = "short" if step == "open" else "open"
            return ask(f"This looks more like the {other} than the {NAMES[step]}. Is the {NAMES[step]} on port 1?")
    return {"ok": True, "kind": "", "says": ""}


def _at_zero(freqs: list[int], values: list[complex]) -> float | None:
    """The phase in radians that a reflection has at 0 Hz if it goes on as it does in the sweep. None when that is a guess."""
    n = min(len(freqs), 201)
    p = rf.unwrapped(values[:n])
    span = freqs[n - 1] - freqs[0]
    # Only a sweep that starts near the bottom reaches 0 Hz without a leap, and only a slow turn can be followed.
    if span <= 0 or freqs[0] > 0.5 * span or abs(p[-1] - p[0]) > 6 * math.pi:
        return None
    mx, my = sum(freqs[:n]) / n, sum(p) / n
    den = sum((f - mx) ** 2 for f in freqs[:n])
    slope = sum((f - mx) * (q - my) for f, q in zip(freqs[:n], p)) / den
    zero = my - slope * mx
    return (zero + math.pi) % math.tau - math.pi


def check(cal: Calibration, step: str, freqs: list[int], s11: list[complex], s21: list[complex] | None) -> dict:
    """How far a standard, measured now and corrected, is from what it should be: the drift since the calibration."""
    g, t, outside = cal.apply(freqs, s11, s21)
    if outside:
        return {"ok": False, "says": "The sweep goes outside the calibration, so it cannot be checked with it."}
    if step == "thru":
        if not cal.two or not t:
            return {"ok": False, "says": "This calibration has no through, so there is nothing to check it against."}
        off = max(abs(rf.db(v)) for v in t)
        good = off < 0.3
        return {"ok": good, "error": off, "says": f"The through reads within {off:.2f} dB of 0. " + ("The calibration still holds." if good else "Calibrate again before you trust a loss this small.")}
    off = max(abs(a - standard(step, cal.kit, f)) for a, f in zip(g, freqs))
    left = rf.return_loss(complex(off))
    good = left > 30
    fair = left > 20
    says = f"What it still gets wrong is {off * 100:.1f} % of the wave. " + (
        "The calibration still holds." if good else
        "Fine for telling a good antenna from a bad one. Calibrate again for an SWR under 1.2." if fair else
        f"That is too much: either the {NAMES[step]} is not on port 1, or the calibration is no longer good. Do it again.")
    return {"ok": good or fair, "error": off, "left": left, "says": says}
