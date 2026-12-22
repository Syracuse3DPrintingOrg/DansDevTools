"""A band made from a good signal, and the count of the pictures that stayed inside it."""

from __future__ import annotations

import numpy as np

from .rules import ToolError

PLACES = 500


class Mask:
    def __init__(self, about: list[dict], parts: list[bytes], view: tuple[float, float], across: float, updown: dict[int, float], now: float) -> None:
        """across is in seconds, updown in volts by channel."""
        self.t0, self.t1 = view
        self.t = np.linspace(view[0], view[1], PLACES)
        self.bands: dict[int, tuple] = {}
        reach = max(1, int(round(across / (view[1] - view[0]) * PLACES)))
        for ch, lo, hi in self._curves(about, parts):
            low, high = lo.copy(), hi.copy()
            for d in range(1, reach + 1):     # as far to either side as the signal may shift
                low[d:], low[:-d] = np.fmin(low[d:], lo[:-d]), np.fmin(low[:-d], lo[d:])
                high[d:], high[:-d] = np.fmax(high[d:], hi[:-d]), np.fmax(high[:-d], hi[d:])
            self.bands[ch] = (low - updown[ch], high + updown[ch])
        if not self.bands:
            raise ToolError("There is no picture to make the band from.")
        self.on, self.halt = True, False
        self.began = now
        self.clear()

    def clear(self) -> None:
        self.passes = self.fails = 0
        self.last_fail, self.where = 0.0, None

    def _curves(self, about: list[dict], parts: list[bytes]):
        """Each channel's least and greatest volts at the band's places."""
        i = 0
        for tr in about:
            arrays = [np.frombuffer(p, "<u2").astype(np.float32) * tr["k"] + tr["b"] for p in parts[i:i + (2 if tr["two"] else 1)]]
            i += len(arrays)
            t = tr["at"] + np.arange(tr["n"]) * tr["step"]
            lo, hi = arrays[0], arrays[-1]
            yield tr["ch"], np.interp(self.t, t, lo, np.nan, np.nan), np.interp(self.t, t, hi, np.nan, np.nan)

    def judge(self, about: list[dict], parts: list[bytes], now: float) -> bool:
        """Count one picture. True when it left the band."""
        bad = False
        for ch, lo, hi in self._curves(about, parts):
            if ch not in self.bands:
                continue
            low, high = self.bands[ch]
            with np.errstate(invalid="ignore"):
                out = (lo < low) | (hi > high)
            if out.any():
                bad = True
                self.where = {"ch": ch, "t": float(self.t[int(np.argmax(out))])}
        if bad:
            self.fails, self.last_fail = self.fails + 1, now
        else:
            self.passes += 1
        return bad

    def view(self) -> dict:
        return {"on": self.on, "halt": self.halt, "passes": self.passes, "fails": self.fails, "last": self.last_fail, "where": self.where, "began": self.began}

    def shape(self) -> dict:
        clean = lambda a: [None if not np.isfinite(v) else round(float(v), 5) for v in a]  # noqa: E731
        return {"t0": self.t0, "t1": self.t1, "bands": {str(ch): {"lo": clean(lo), "hi": clean(hi)} for ch, (lo, hi) in self.bands.items()}}
