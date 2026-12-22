"""How to sample for the picture that is asked for: at which rate, in one stream or in bursts, and in which range."""

from __future__ import annotations

from . import hantek
from .rules import ACROSS, DOWN

ENOUGH = 400_000                              # samples in one picture are plenty; more only costs time
ROLL = 0.5                                    # seconds: a picture longer than this moves along instead of waiting to be whole
BURST_SAMPLES = 4096                          # bytes of a burst that are used: hantek.BURST_SURE less what settles


def view(s: dict) -> tuple[float, float]:
    """The picture's two ends in seconds from the trigger."""
    half = ACROSS / 2 * s["tdiv"]
    return s["pos"] - half, s["pos"] + half


def range_for(s: dict, ch: int, dc: float = 0.0) -> float:
    """The smallest range that holds everything the picture can show of a channel, in volts at the socket."""
    c = s["ch"][ch]
    ends = [((side * DOWN / 2) - c["pos"]) * c["vdiv"] + (dc if c["coupling"] == "nodc" else 0.0) for side in (-1, 1)]
    if s["trigger"]["source"] == ch:
        ends.append(s["trigger"]["level"] + (dc if c["coupling"] == "nodc" else 0.0))
    most = max(abs(v) for v in ends) / c["probe"]
    return next((r for r in sorted(hantek.RANGES) if r >= most * 0.98), max(hantek.RANGES))


def sampling(s: dict, limit: float = hantek.STREAM_MOST, waiting: bool = False) -> tuple[float, int, bool]:
    """(rate, channels in the stream, whether in bursts). limit is what this computer's USB was found to carry. waiting is
    for something that may come only once: bursts look away 98 % of the time, a stream never does."""
    n = 2 if s["ch"][1]["on"] else 1
    window = ACROSS * s["tdiv"]
    if s["sampling"] == "fast" or (s["sampling"] == "auto" and not waiting):
        fast = max(r for r in hantek.RATES if r * n <= hantek.BURST_MOST)
        fits = BURST_SAMPLES / n / fast
        if window <= fits * 0.4 and abs(s["pos"]) <= fits * 0.4:
            return fast, n, True
    rates = sorted(r for r in hantek.RATES if r * n <= limit)
    if window >= ROLL:
        rates = [r for r in rates if r * window <= 1_000_000] or rates[:1]
        return rates[-1], n, False
    good = [r for r in rates if r * window <= ENOUGH] or rates[:1]
    return good[-1], n, False
