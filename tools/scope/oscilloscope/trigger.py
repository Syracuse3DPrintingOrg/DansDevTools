"""Finding the place in the samples that a picture is hung on. The scope has no trigger of its own, so this is it.

Everything works in the converter's own steps (0 to 255). An edge counts only when the signal has first been a little to
the other side of the level (the hysteresis), or noise on a slow edge would trigger ten times."""

from __future__ import annotations

import numpy as np


def edges(x: np.ndarray, level: float, band: float, side: bool | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Every crossing of the level, in order: (sample index just after it, True for up). x is one channel's codes. side is
    where the signal was before the first sample, True for above, when that is known."""
    if x.size < 2:
        return np.empty(0, np.int64), np.empty(0, bool)
    if x.dtype == np.uint8:                   # numpy compares bytes with bytes at a gigabyte a second, with floats far slower
        hi, lo = int(np.ceil(level + band)), int(np.floor(level - band))
        if hi > 255 or lo < 0 or hi <= lo:
            hi, lo = int(np.floor(level)) + 1, int(np.floor(level))
        hi, lo = np.uint8(np.clip(hi, 0, 255)), np.uint8(np.clip(lo, 0, 255))
    else:
        hi, lo = level + band, level - band
    above, below = x >= hi, x <= lo
    up = np.flatnonzero(above[1:] > above[:-1]) + 1
    down = np.flatnonzero(below[1:] > below[:-1]) + 1
    if above[0]:
        up = np.concatenate(([0], up))
    if below[0]:
        down = np.concatenate(([0], down))
    if side is not None:
        up, down = (np.concatenate(([-1], up)), down) if side else (up, np.concatenate(([-1], down)))
    where = np.concatenate((up, down))
    rising = np.zeros(where.size, bool)
    rising[:up.size] = True
    order = np.argsort(where, kind="stable")
    where, rising = where[order], rising[order]
    if where.size < 2:
        return np.empty(0, np.int64), np.empty(0, bool)
    turn = rising[1:] != rising[:-1]          # above again without having been below is the same high
    return where[1:][turn], rising[1:][turn]


def exact(x: np.ndarray, at: np.ndarray, rising: np.ndarray, level: float, band: float = 0.0) -> np.ndarray:
    """The crossings to a fraction of a sample.

    An edge is noticed at the far side of the hysteresis; the level itself was crossed a little earlier. On a clean edge that
    is where the straight line between two samples meets the level. Noise makes a slow edge cross several times, and then
    neither the first nor the last is right: how many samples lay below says where the middle is."""
    out = np.empty(at.size, float)
    for k in range(at.size):
        i = int(at[k])
        a = max(0, i - 400 if band else i - 48)
        seg = x[a:i + 1].astype(np.float32)
        if not rising[k]:
            seg = 2 * level - seg              # a falling edge turned over is a rising one through the same level
        low = np.flatnonzero(seg < level)
        if not low.size or low[-1] + 1 >= seg.size:
            out[k] = i
            continue
        j = int(low[-1])
        if band:
            far = np.flatnonzero(seg <= level - band)
            start = int(far[-1]) if far.size else 0
            under = int(np.count_nonzero(seg[start:j + 1] < level))
            if under <= j - start:             # it went back and forth
                out[k] = a + start + under - 0.5
                continue
        rise = seg[j + 1] - seg[j]
        out[k] = a + j + (float((level - seg[j]) / rise) if rise else 0.0)
    return out


KINDS = ("rise", "fall", "either", "longer", "shorter")


def find(x: np.ndarray, level: float, band: float, kind: str = "rise", width: float = 0.0, high: bool = True) -> np.ndarray:
    """Samples at which the trigger condition is met. width is in samples: a pulse longer or shorter than it, which triggers
    where the pulse ends. high chooses which kind of pulse."""
    return Hunter(level, band, kind, width, high).feed(x, 0)


class Hunter:
    """The same, over a stream that comes in pieces: what the signal did at the end of one piece counts in the next, so an
    edge is neither missed nor found twice where two pieces meet."""

    def __init__(self, level: float, band: float, kind: str, width: float, high: bool) -> None:
        self.level, self.band, self.kind, self.width, self.high = level, band, kind, width, high
        self.side: bool | None = None
        self.last: int | None = None          # where the signal last changed sides

    def feed(self, x: np.ndarray, base: int) -> np.ndarray:
        """Where the condition is met in x, whose first sample is number base."""
        if x.size < 2:
            return np.empty(0, np.int64)
        lo, hi = float(x.min()), float(x.max())
        if (self.side is True and lo > self.level - self.band) or (self.side is False and hi < self.level + self.band):
            return np.empty(0, np.int64)      # it stayed on its side: most of the time this is all there is to do
        at, rising = edges(x, self.level, self.band, self.side)
        at = at + base
        if not at.size:
            if self.side is None:
                self.side = True if lo > self.level else False if hi < self.level else None
            return at
        before, self.side, was = self.last, bool(rising[-1]), self.last
        self.last = int(at[-1])
        if self.kind == "rise":
            return at[rising]
        if self.kind == "fall":
            return at[~rising]
        if self.kind == "either":
            return at
        all_at = at if was is None else np.concatenate(([before], at))
        if all_at.size < 2:
            return at[:0]
        length = np.diff(all_at)
        ends = (rising if was is not None else rising[1:]) != self.high
        return all_at[1:][ends & (length > self.width if self.kind == "longer" else length < self.width)]
