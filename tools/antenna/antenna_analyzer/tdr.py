"""The time domain: where along a cable the reflections come from.

A sweep of S11 at f0, 2 f0, 3 f0 ... is the spectrum of what a very short pulse would bring back, so an inverse
Fourier transform turns it into that echo. The value at 0 Hz, which no analyzer measures, is followed down from the
lowest points; the negative frequencies are the mirror image, because an echo is a real voltage. That is the low pass
mode of a bench analyzer, and it is the one that tells an open from a short. A Kaiser window (beta 0, 6 and 13, as the
NanoVNA's own firmware and the HP 8753 use) trades how sharp a peak is against how far its skirts reach.

Distance is time * c * velocity factor / 2: there and back.
"""

from __future__ import annotations

import cmath
import math

from . import rf

WINDOWS = {"sharp": 0.0, "normal": 6.0, "clean": 13.0}
# The width of a peak at half its height, as a part of 1/f_stop (HP 8753 manual, low pass impulse).
WIDTHS = {"sharp": 0.60, "normal": 0.98, "clean": 1.39}


def bessel_i0(x: float) -> float:
    total = term = 1.0
    q, k = x * x / 4, 1
    while term > total * 1e-12 and k < 200:
        term *= q / (k * k)
        total += term
        k += 1
    return total


def kaiser_half(n: int, beta: float) -> list[float]:
    """The right half of a Kaiser window: 1 at the middle (0 Hz) and lowest at the last of n points above it."""
    if not beta:
        return [1.0] * (n + 1)
    top = bessel_i0(beta)
    return [bessel_i0(beta * math.sqrt(max(0.0, 1 - (k / n) ** 2))) / top for k in range(n + 1)]


def ifft(x: list[complex]) -> list[complex]:
    """The inverse transform, radix 2, without the 1/N."""
    n = len(x)
    if n & (n - 1):
        raise ValueError("the length must be a power of two")
    out, j = list(x), 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j |= bit
        if i < j:
            out[i], out[j] = out[j], out[i]
    size = 2
    while size <= n:
        half = size >> 1
        turn = [cmath.exp(2j * math.pi * k / size) for k in range(half)]
        for at in range(0, n, size):
            for k in range(half):
                a, b = out[at + k], out[at + k + half] * turn[k]
                out[at + k], out[at + k + half] = a + b, a - b
        size <<= 1
    return out


def at_zero(freqs: list[float], s: list[complex]) -> float:
    """S11 at 0 Hz: the first points followed down, by size and phase, to a real number."""
    n = min(len(s), 6)
    p = rf.unwrapped(s[:n])
    slope = (p[n - 1] - p[0]) / (freqs[n - 1] - freqs[0]) if n > 1 else 0.0
    phase = p[0] - slope * freqs[0]
    size = abs(s[0]) + ((abs(s[0]) - abs(s[n - 1])) / (freqs[n - 1] - freqs[0]) * freqs[0] * 0.5 if n > 1 else 0.0)
    return math.copysign(min(1.0, max(0.0, size)), math.cos(phase))


def plan(length: float, vf: float, low: float, high: float, most: int, at: float = 0.0) -> dict:
    """The sweep that shows a cable up to this length: f0, 2 f0 ... up to as high as is of use.

    f0 decides how far one can see (c vf / 2 f0) and the last frequency how finely. An echo that goes there and back
    twice comes from twice as far, and one from beyond the reach folds back onto the near end like a fault that is not
    there, so the reach is two and a half times the length. The highest frequency falls as the cable gets longer, since
    a long cable eats the high ones, but not under `at`, the frequency whose loss is wanted, while the points last.
    """
    need = rf.C * vf / (2 * 2.5 * max(0.3, length))
    top = min(high, max(200e6, 6e9 / max(1.0, length / 3), min(at * 1.01, need * most)))
    points = max(101, min(most, math.ceil(top / need)))
    f0 = max(int(math.ceil(low)), int(min(top / points, need)))
    return {"start": f0, "stop": f0 * points, "points": points, "reach": rf.C * vf / (2 * f0)}


def harmonic(freqs: list[float]) -> bool:
    """Whether a sweep is f0, 2 f0, 3 f0 ... within a thousandth of f0, as the transform needs."""
    f0 = freqs[0]
    return f0 > 0 and len(freqs) >= 16 and all(abs(f - f0 * (i + 1)) < max(2.0, 0.002 * f0) for i, f in enumerate(freqs))


def echo(freqs: list[float], s11: list[complex], window: str = "normal", size: int = 0) -> dict:
    """{"t": seconds per step, "impulse", "step"}: both start at the plug. An ideal open is an impulse of +1."""
    if not harmonic(freqs):
        raise ValueError("the sweep does not start at one step from zero")
    n = len(s11)
    size = size or max(1024, min(8192, 1 << math.ceil(math.log2(4 * n))))
    if size < 2 * n + 2:
        raise ValueError("the transform is too short for the sweep")
    w = kaiser_half(n, WINDOWS[window])
    x = [0j] * size
    x[0] = complex(at_zero(freqs, s11))
    for k in range(1, n + 1):
        v = s11[k - 1] * w[k]
        x[k], x[size - k] = v, v.conjugate()
    h = [v.real for v in ifft(x)]
    peak = 1 + 2 * sum(w[1:])                 # what a reflection of 1 at one place adds up to
    # The transform is a circle: its last eighth is the time just before the pulse reached the plug, where nothing has
    # come back yet. The step is the running sum from there, and is 0 just before the plug: what lies there is a late
    # echo that has gone round the circle.
    shown, total, step = size - size // 8, 0.0, [0.0] * size
    for k in range(size):
        i = (k + shown) % size
        total += h[i] / size
        step[i] = total
    base = step[size - 1 - max(2, round(1.5 * WIDTHS[window] / freqs[-1] * freqs[0] * size))]
    step = [v - base for v in step]
    return {"t": 1 / (freqs[0] * size), "impulse": [v / peak for v in h[:shown]], "step": step[:shown]}


def metres(t: float, vf: float) -> float:
    return t * rf.C * vf / 2


def profile(step: list[float]) -> list[float]:
    """The impedance along the line from the step: 50 (1 + r) / (1 - r), kept between 0 and 1000 ohm."""
    out = []
    for r in step:
        r = max(-0.999, min(0.995, r))
        out.append(min(1000.0, rf.Z0 * (1 + r) / (1 - r)))
    return out


def peaks(freqs: list[float], got: dict, window: str, vf: float, least: float = 0.03, most: int = 12) -> list[dict]:
    """The places something comes back from, nearest first: {"m", "size" (signed), "i"}."""
    h, dt = got["impulse"], got["t"]
    width = WIDTHS[window] / freqs[-1] / dt        # in steps of the transform
    floor = 4.0 * rf.median([abs(v) for v in h])
    limit = max(least, floor, 0.04 * max(abs(v) for v in h))
    end = len(h) - max(2, int(width))
    found = []
    size = [abs(v) for v in h]
    reach = max(1, int(width * 0.9))
    for i in range(0, end):
        if size[i] < limit:
            continue
        lo, hi = max(0, i - reach), min(len(h), i + reach + 1)
        if size[i] < max(size[lo:hi]) or (found and i - found[-1]["i"] < reach):
            continue
        x, y = rf.vertex([float(k) for k in range(max(0, i - 1), i + 2)], size[max(0, i - 1):i + 2], 1 if i else 0)
        found.append({"m": metres(max(0.0, x) * dt, vf), "size": math.copysign(y, h[i]), "i": i})
    found.sort(key=lambda p: -abs(p["size"]))
    return sorted(found[:most], key=lambda p: p["i"])


def resolution(stop: float, vf: float, window: str) -> float:
    """Two things closer together than this look like one, in metres."""
    return metres(WIDTHS[window] / stop, vf)
