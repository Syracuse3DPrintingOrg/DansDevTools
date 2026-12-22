"""The arithmetic of reflection and transmission, on plain Python complex numbers.

S11 (gamma) is the wave that comes back out of what is connected, as a part of the wave that went in. S21 is the
part that arrives at the second port. Everything a page shows is worked out from those two.
"""

from __future__ import annotations

import bisect
import cmath
import math

C = 299_792_458.0      # metres a second
Z0 = 50.0
# A little noise puts a total reflection just over 1, where the formula for SWR turns negative. Above this it means
# "nearly everything comes back", and the page says "over 100".
MOST_SWR = 999.0
MOST_DB = 120.0


def swr(gamma: complex) -> float:
    m = abs(gamma)
    if m >= 1.0:
        return MOST_SWR
    return min(MOST_SWR, (1 + m) / (1 - m))


def db(value: complex | float) -> float:
    """20 log10 of a ratio of waves, never below -120 dB."""
    m = abs(value)
    return -MOST_DB if m <= 1e-6 else 20 * math.log10(m)


def return_loss(gamma: complex) -> float:
    """How far below what went in the wave that comes back is, in dB: more is better. Below 0 it is only noise."""
    return -db(gamma)


def delivered(gamma: complex) -> float:
    """The part of the power that goes into what is connected, 0 to 1."""
    return max(0.0, 1 - abs(gamma) ** 2)


def impedance(gamma: complex, z0: float = Z0) -> complex:
    d = 1 - gamma
    if abs(d) < 1e-9:
        d = 1e-9
    return z0 * (1 + gamma) / d


def reflection(z: complex, z0: float = Z0) -> complex:
    if cmath.isinf(z):
        return 1 + 0j
    return (z - z0) / (z + z0)


def series_part(s21: complex, z0: float = Z0) -> complex:
    """The impedance of a part between the middle pins of the two ports."""
    s21 = s21 if abs(s21) > 1e-9 else 1e-9
    return 2 * z0 * (1 - s21) / s21


def shunt_part(s21: complex, z0: float = Z0) -> complex:
    """The impedance of a part from the line between the two ports to ground."""
    d = 1 - s21
    return z0 * s21 / (2 * (d if abs(d) > 1e-9 else 1e-9))


def degrees(value: complex) -> float:
    return math.degrees(cmath.phase(value)) if value else 0.0


def unwrapped(values: list[complex]) -> list[float]:
    """The phase in radians without the jumps from +180 to -180 degrees."""
    out: list[float] = []
    turn = 0.0
    last = None
    for v in values:
        p = cmath.phase(v) if v else 0.0
        if last is not None:
            d = p - last
            if d > math.pi:
                turn -= math.tau
            elif d < -math.pi:
                turn += math.tau
        last = p
        out.append(p + turn)
    return out


def group_delay(freqs: list[float], values: list[complex]) -> list[float]:
    """Seconds a narrow signal takes, from the slope of the phase."""
    p, n = unwrapped(values), len(freqs)
    out = []
    for i in range(n):
        a, b = max(0, i - 1), min(n - 1, i + 1)
        d = freqs[b] - freqs[a]
        out.append(-(p[b] - p[a]) / (math.tau * d) if d else 0.0)
    return out


def grid(start: float, stop: float, points: int) -> list[int]:
    """Whole hertz from start to stop, both included."""
    if points < 2:
        return [round(start)]
    step = (stop - start) / (points - 1)
    return [round(start + i * step) for i in range(points)]


def at(freqs: list[float], values: list[complex], f: float) -> complex | None:
    """The value at a frequency, on a straight line between its neighbours. None outside the sweep."""
    n = len(freqs)
    if not n or f < freqs[0] - 0.5 or f > freqs[-1] + 0.5:
        return None
    i = bisect.bisect_left(freqs, f)
    if i <= 0:
        return values[0]
    if i >= n:
        return values[-1]
    a, b = freqs[i - 1], freqs[i]
    t = (f - a) / (b - a) if b > a else 0.0
    return values[i - 1] + (values[i] - values[i - 1]) * t


def vertex(xs: list[float], ys: list[float], i: int) -> tuple[float, float]:
    """The turning point of the parabola through a point and its neighbours: finer than the sweep's own steps."""
    if i <= 0 or i >= len(ys) - 1:
        return xs[i], ys[i]
    a, b, c = ys[i - 1], ys[i], ys[i + 1]
    d = a - 2 * b + c
    if not d:
        return xs[i], b
    t = max(-1.0, min(1.0, 0.5 * (a - c) / d))
    step = (xs[i + 1] - xs[i]) if t > 0 else (xs[i] - xs[i - 1])
    return xs[i] + t * step, b - 0.25 * (a - c) * t


def crossing(xs: list[float], ys: list[float], level: float, start: int, step: int) -> float | None:
    """Where the line through the points passes a level, walking from start. None when it never does."""
    i = start
    while 0 <= i + step < len(ys):
        a, b = ys[i], ys[i + step]
        if (a - level) * (b - level) <= 0 and a != b:
            return xs[i] + (xs[i + step] - xs[i]) * (level - a) / (b - a)
        i += step
    return None


def median(values: list[float]) -> float:
    s = sorted(values)
    n = len(s)
    return 0.0 if not n else s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def smooth(values: list[float], width: int) -> list[float]:
    """A running mean over width points, shorter at the ends."""
    n, half = len(values), max(0, width // 2)
    total = [0.0]
    for v in values:
        total.append(total[-1] + v)
    return [(total[min(n, i + half + 1)] - total[max(0, i - half)]) / (min(n, i + half + 1) - max(0, i - half)) for i in range(n)]


def hertz(f: float) -> str:
    """915 MHz, 162.55 MHz, 1090 MHz, 1.5 GHz, 2.44 GHz: as people say it."""
    for size, unit in ((1e9, "GHz"), (1e6, "MHz"), (1e3, "kHz")):
        if abs(f) >= size * 0.9999995:
            if unit == "GHz" and abs(f) < 2e9 and abs(f / 1e8 - round(f / 1e8)) > 1e-6:
                continue
            v = f / size
            text = f"{v:.3f}" if unit == "GHz" else f"{v:.3f}" if v < 100 else f"{v:.2f}" if v < 400 else f"{v:.1f}"
            return f"{text.rstrip('0').rstrip('.')} {unit}"
    return f"{f:.0f} Hz"


def about(f: float, digits: int = 3) -> str:
    """A width or an edge, which nobody needs to the kilohertz: 26.8 MHz."""
    if not f:
        return "0 Hz"
    size = math.floor(math.log10(abs(f)))
    return hertz(round(f, digits - 1 - size))


def si(value: float, unit: str, digits: int = 3) -> str:
    """4.7e-9, 'F' is 4.7 nF."""
    a = abs(value)
    if not a or not math.isfinite(a):
        return f"0 {unit}" if not a else f"-- {unit}"
    for size, prefix in ((1e9, "G"), (1e6, "M"), (1e3, "k"), (1, ""), (1e-3, "m"), (1e-6, "\u00b5"), (1e-9, "n"), (1e-12, "p"), (1e-15, "f")):
        if a >= size * 0.9995:
            break
    v = value / size
    places = max(0, digits - 1 - math.floor(math.log10(abs(v)))) if v else 0
    return f"{v:.{places}f} {prefix}{unit}"
