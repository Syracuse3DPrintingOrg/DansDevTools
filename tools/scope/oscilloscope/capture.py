"""What was sampled, in one form whatever it came from: the ring of a running scope, one burst, a file, a bench scope."""

from __future__ import annotations

import numpy as np


class Capture:
    """Samples of up to two channels at an even rate. Indexes are samples from any fixed beginning.

    A channel's volts are code * k + b, where the probe, the range and the calibration are already in k and b."""

    def __init__(self, rate: float, k: list[float], b: list[float], channels: list[bool], trig: float = 0.0, source: str = "", triggered: bool = True) -> None:
        self.rate, self.k, self.b, self.on = rate, list(k), list(b), list(channels)
        self.trig, self.source, self.triggered = trig, source, triggered
        self.holes: list[tuple[int, int]] = []           # stretches in which samples are missing
        self.bits = 8

    @property
    def span(self) -> tuple[int, int]:
        raise NotImplementedError

    def take(self, ch: int, a: int, b: int) -> np.ndarray:
        raise NotImplementedError

    def clip(self, a: int, b: int) -> tuple[int, int]:
        lo, hi = self.span
        return max(lo, a), min(hi, b)

    def volts(self, ch: int, a: int, b: int) -> np.ndarray:
        return self.take(ch, a, b).astype(np.float32) * np.float32(self.k[ch]) + np.float32(self.b[ch])

    def code(self, ch: int, volts: float) -> float:
        return (volts - self.b[ch]) / self.k[ch]

    def broken(self, a: int, b: int) -> bool:
        return any(lo < b and hi > a for lo, hi in self.holes)


class RingCapture(Capture):
    """A look into the ring of a stream. n channels lie side by side in it; channel 2 alone still comes with channel 1."""

    def __init__(self, ring, n: int, **kw) -> None:
        super().__init__(**kw)
        self.ring, self.n = ring, n

    @property
    def span(self) -> tuple[int, int]:
        n = self.n
        return -(-self.ring.oldest // n), self.ring.written // n

    def take(self, ch: int, a: int, b: int) -> np.ndarray:
        n = self.n
        if ch >= n:
            return np.empty(0, np.uint8)
        if n == 1:
            return self.ring.take(a, b)
        return self.ring.take(a * n + ch, b * n + ch, n)


class Kept(Capture):
    """Samples in arrays of their own: a burst, an opened session, a bench scope's record. begins is the index of the first."""

    def __init__(self, data: list, begins: int = 0, **kw) -> None:
        super().__init__(**kw)
        self.data, self.begins = data, begins

    @property
    def span(self) -> tuple[int, int]:
        size = max((d.size for d in self.data if d is not None), default=0)
        return self.begins, self.begins + size

    def take(self, ch: int, a: int, b: int) -> np.ndarray:
        d = self.data[ch]
        if d is None:
            return np.empty(0, np.uint8)
        return d[a - self.begins:b - self.begins]


def frozen(c: Capture, a: int, b: int) -> Kept:
    """A copy that nothing writes over."""
    a, b = c.clip(a, b)
    k = Kept([np.array(c.take(ch, a, b)) if c.on[ch] else None for ch in (0, 1)], a, rate=c.rate, k=c.k, b=c.b, channels=c.on,
             trig=c.trig, source=c.source, triggered=c.triggered)
    k.holes = [h for h in c.holes if h[0] < b and h[1] > a]
    k.bits = c.bits
    return k
