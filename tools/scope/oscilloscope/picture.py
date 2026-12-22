"""From samples to what the screen draws.

A picture has at most COLUMNS places across. Where many samples share one, the least and the greatest of them are sent, so
a spike of one sample is still there (Peak), or their average, which takes noise away (Smooth). Where there are few, the
samples themselves are sent, and between them the curve that a signal without anything above half the sampling rate must
have followed (sin x / x)."""

from __future__ import annotations

import json
import struct

import numpy as np

COLUMNS = 1000
MAGIC = b"SCOP"
TAPS = 8                                      # samples either side that the in-between points are worked out from


def between(x: np.ndarray, times: int) -> np.ndarray:
    """times - 1 points put between each two samples, by a windowed sin x / x."""
    if times <= 1 or x.size < 2:
        return x.astype(np.float32)
    padded = np.pad(x.astype(np.float32), TAPS, mode="edge")
    k = np.arange(-TAPS + 1, TAPS + 1)
    out = np.empty((x.size, times), np.float32)
    out[:, 0] = x
    for j in range(1, times):
        f = j / times
        w = np.sinc(f - k) * np.cos(np.pi * (f - k) / (2 * TAPS + 1)) ** 2
        w /= w.sum()
        # Sample i + f comes from samples i-TAPS+1 .. i+TAPS.
        out[:, j] = np.convolve(padded, w[::-1], "valid")[1:1 + x.size]
    return out.reshape(-1)[:(x.size - 1) * times + 1]


def draw(capture, ch: int, start: float, stop: float, how: str = "peak", columns: int = COLUMNS) -> dict | None:
    """One channel between two places (samples, not whole ones). {"at": first place, "step": samples a point, "lo", "hi"}:
    codes as 32-bit floats, hi None when there is one value a place."""
    lo, hi = capture.span
    a, b = max(lo, int(np.floor(start)) - TAPS), min(hi, int(np.ceil(stop)) + TAPS + 1)
    if b - a < 2:
        return None
    per = (stop - start) / columns
    if per >= 4:
        k = int(np.ceil(per))
        a = max(lo, int(np.floor(start)))
        a += (-a) % k if a > lo else 0        # the same samples share a column from one look to the next
        n = (min(hi, int(np.ceil(stop))) - a) // k
        if n < 1:
            return None
        x = np.ascontiguousarray(capture.take(ch, a, a + n * k)).reshape(n, k)
        if how == "peak":
            return {"at": a, "step": k, "lo": x.min(1).astype(np.float32), "hi": x.max(1).astype(np.float32)}
        return {"at": a + (k - 1) / 2, "step": k, "lo": x.mean(1, dtype=np.float32), "hi": None}
    x = capture.take(ch, a, b)
    if x.size < 2:
        return None
    times = 1 if x.size > 700 else min(16, max(2, int(np.ceil(700 / x.size))))
    return {"at": a, "step": 1 / times, "lo": between(x, times), "hi": None}


def on_grid(capture, ch: int, start: float, stop: float, columns: int = COLUMNS) -> tuple[np.ndarray, float, float] | None:
    """(values, how far the first lies after start, samples from one to the next), at the same places from start every time, so
    that pictures can be averaged: the trigger falls differently between the samples each time, and that is put right here."""
    lo, hi = capture.span
    step = (stop - start) / columns
    a, b = int(np.floor(start)) - TAPS, int(np.ceil(stop)) + TAPS + 1
    if a < lo or b > hi:
        return None
    if step >= 4:                             # half a sample is less than an eighth of a place then
        k = int(np.ceil(step))
        n, a = int((stop - start) // k), int(round(start))
        return np.ascontiguousarray(capture.take(ch, a, a + n * k)).reshape(n, k).mean(1, dtype=np.float32), (k - 1) / 2, float(k)
    x = capture.take(ch, a, b)
    times = max(1, min(16, int(np.ceil(2 / step))))
    return np.interp(start + np.arange(columns) * step - a, np.arange((x.size - 1) * times + 1) / times, between(x, times)).astype(np.float32), 0.0, step


def pack(facts: dict, traces: list[np.ndarray]) -> bytes:
    """"SCOP", the length of the JSON, the JSON, then each trace's points as 16-bit numbers: code x 256 (for a bench scope's
    longer codes, code), as "scale" of the trace says."""
    head = json.dumps(facts, separators=(",", ":")).encode()
    head += b" " * (-len(head) % 4)
    return struct.pack("<4sI", MAGIC, len(head)) + head + b"".join(np.clip(np.rint(t), 0, 65535).astype("<u2").tobytes() for t in traces)
