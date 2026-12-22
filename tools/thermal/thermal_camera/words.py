"""Temperatures in words. Everything is kept in C and turned into the person's unit here and in the page."""

from __future__ import annotations


def temp(c: float, unit: str = "C", digits: int | None = None) -> str:
    v = c * 9 / 5 + 32 if unit == "F" else c
    if digits is None:
        digits = 0 if abs(v) >= 30 else 1
    return f"{v:.{digits}f} \u00b0{unit}".replace("-0 ", "0 ").replace("-0.0 ", "0.0 ")


def diff(c: float, unit: str = "C") -> str:
    v = abs(c) * (1.8 if unit == "F" else 1)
    return f"{v:.0f}" if v >= 10 else f"{v:.1f}"


def picture(hot: float, cold: float, middle: float, high: float, low: float, unit: str, single: bool = False, what: str = "picture") -> str:
    """The one line over a live picture."""
    if single:
        return f"It sees {temp(hot, unit, 1)}."
    if hot >= high:
        return f"The hottest spot is over {temp(high, unit)}, more than this sensor can measure."
    if cold <= low:
        return f"The coldest spot is under {temp(low, unit)}, less than this sensor can measure."
    up, down = hot - middle, middle - cold
    if max(up, down) < 1.5:
        a, b = temp(cold, unit, 1).split(" ")[0], temp(hot, unit, 1)
        return f"Everything in the {what} is between {a} and {b}." if a != b.split(" ")[0] else f"Everything in the {what} is at {b}."
    if up >= 0.8 * down:
        return f"The hottest spot is {temp(hot, unit)}, {diff(up, unit)} above the rest of the {what}."
    return f"The coldest spot is {temp(cold, unit)}, {diff(down, unit)} below the rest of the {what}."


def span(seconds: float) -> str:
    s = max(0, round(seconds))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min"
    if s < 86400:
        return f"{s // 3600} h {s % 3600 // 60:02d} min"
    return f"{s // 86400} d {s % 86400 // 3600} h"
