"""Numbers from samples, and whether to believe them.

Every value comes with a note when something about the capture makes it doubtful: the signal ran past the range, too few
samples fell on an edge, the edge is as fast as the scope itself, no whole period was seen. A number nobody should rely on
is worse than none if it does not say so."""

from __future__ import annotations

import math

import numpy as np

from . import trigger

MOST = 262_144                                # samples looked at in one go
SCOPE_RISE = 17.5e-9


def _levels(x: np.ndarray, lo: float, hi: float) -> tuple[float, float, bool]:
    """(base, top, whether the signal rests at both): where a square wave stays, not where it overshoots to."""
    span = hi - lo
    if span < 3:
        return lo, hi, False
    if x.dtype == np.uint8:
        counts = np.bincount(x[::max(1, x.size // 65536)], minlength=256)
        width, start = 1.0, 0.0
    else:
        counts, marks = np.histogram(x[::max(1, x.size // 65536)], bins=256, range=(lo, hi))
        width, start = marks[1] - marks[0], lo + (marks[1] - marks[0]) / 2
    near = max(1, int(round(0.03 * span / width)))
    middle = int((((lo + hi) / 2) - start) / width)

    def rest(part: np.ndarray, offset: int) -> tuple[float, float]:
        total = part.sum()
        if not total:
            return 0.0, 0.0
        k = int(part.argmax())
        a, b = max(0, k - near), min(part.size, k + near + 1)
        close = part[a:b]
        return start + width * (offset + float((close * np.arange(a, b)).sum()) / max(1, close.sum())), close.sum() / total
    base, sure_low = rest(counts[:middle + 1], 0)
    top, sure_high = rest(counts[middle + 1:], middle + 1)
    # A sine, and more so one with a flattened top, spends up to half of its upper half this close to one level.
    # Two levels close together in the middle of far spikes are a small signal with spikes, not a square wave.
    if sure_low > 0.55 and sure_high > 0.55 and top - base > 0.45 * span:
        return base, top, True
    return lo, hi, False


def _rhythm(x: np.ndarray, period: float) -> float:
    """The period in samples, from the spectrum's peak near where the crossings put it."""
    n = min(x.size, 16384)
    part = x[:n].astype(np.float32)
    level = np.log(np.abs(np.fft.rfft((part - part.mean()) * np.hanning(n))) + 1e-9)
    about = n / period
    a, b = max(1, int(about * 0.9)), min(level.size - 1, int(about * 1.1) + 2)
    if b - a < 3:
        return period
    i = a + int(level[a:b].argmax())
    if not 1 <= i < level.size - 1:
        return period
    left, mid, right = level[i - 1:i + 2]
    bend = left - 2 * mid + right
    return n / (i + (0.5 * (left - right) / bend if bend else 0.0))


def _slope(x: np.ndarray, at: np.ndarray, rising: np.ndarray, want: bool, base: float, top: float) -> tuple[float | None, int]:
    """(median 10 to 90 % time in samples, how many edges)."""
    lo, hi = base + 0.1 * (top - base), base + 0.9 * (top - base)
    mine = np.flatnonzero(rising == want)[1:25]
    times = []
    for k in mine:
        i = int(at[k])
        before = int(at[k - 1]) if k else 0
        after = int(at[k + 1]) if k + 1 < at.size else x.size
        a, b = max((before + i) // 2, i - 4000), min((i + after) // 2 + 1, i + 4000)
        seg = x[a:b].astype(float)
        m = i - a
        if not want:
            seg = lo + hi - seg                # a falling edge, turned over, is a rising one between the same two levels
        under = np.flatnonzero(seg[:m + 1] <= lo)
        over = np.flatnonzero(seg[max(0, m - 1):] >= hi)
        if not under.size or not over.size:
            continue
        j, h = int(under[-1]), int(over[0]) + max(0, m - 1)
        if h <= j:
            continue
        t0 = j + (lo - seg[j]) / (seg[j + 1] - seg[j]) if seg[j + 1] != seg[j] else j
        t1 = h - 1 + (hi - seg[h - 1]) / (seg[h] - seg[h - 1]) if seg[h] != seg[h - 1] else h
        times.append(t1 - t0)
    return (float(np.median(times)), len(times)) if times else (None, 0)


def measure(x: np.ndarray, rate: float, k: float, b: float, eight: bool = True, limit_rise: float | None = SCOPE_RISE) -> dict:
    """All of it for one channel. {"v": {id: value}, "doubt": {id: why}, "notes": [text], and what words.py goes by}."""
    if x.size > MOST:
        x = x[:MOST]
    out: dict = {"v": {}, "doubt": {}, "notes": [], "clipped": False, "steady": False, "rests": False, "edges": 0, "n": int(x.size), "rate": float(rate)}
    if x.size < 16:
        return out
    v, doubt = out["v"], out["doubt"]
    lo, hi = float(x.min()), float(x.max())
    volts = lambda code: code * k + b  # noqa: E731
    if eight:
        ends = int(np.count_nonzero(x == 0)) + int(np.count_nonzero(x == 255))
        out["clipped"] = ends > max(3, x.size // 20000)
    base, top, rests = _levels(x, lo, hi)
    amp = top - base
    out.update(rests=rests, steps=hi - lo, amplitude=amp * abs(k))
    v.update(max=volts(hi), min=volts(lo), vpp=(hi - lo) * abs(k))
    part = slice(0, x.size)
    ac = float(np.std(x[::max(1, x.size // 65536)].astype(np.float32)))
    # A few steps of noise are not a signal, and neither is one that hardly ever leaves its middle.
    quiet = hi - lo < 5 or (hi - lo < 16 and hi - lo > 6 * ac) or amp < 2.5
    if not quiet:
        v.update(high=volts(top), low=volts(base))
        at, rising = trigger.edges(x, (top + base) / 2, max(1.5, 0.15 * amp))
        out["edges"] = int(at.size)
        ups = at[rising]
        if ups.size >= 2:
            level, band = (top + base) / 2, max(1.5, 0.15 * amp)
            pick = ups if ups.size <= 400 else np.concatenate((ups[:200], ups[-200:]))
            when = trigger.exact(x, pick, np.ones(pick.size, bool), level, band)
            period = (when[-1] - when[0]) / (ups.size - 1)
            each = np.diff(when) if ups.size <= 400 else np.concatenate((np.diff(when[:200]), np.diff(when[200:])))
            usual = float(np.median(each))
            alike = np.abs(each - usual) < max(0.08 * usual, 0.8)
            spread = float(np.std(each[alike]) / usual) if alike.any() else 1.0
            out["steady"] = bool(alike.mean() >= 0.98)   # a clock that pauses between bytes is not a steady one
            if not alike.all() and alike.mean() > 0.8:
                period = float(each[alike].mean())           # an edge lost in the noise does not make the signal slower
            out["jitter"] = spread * period / rate
            part = slice(int(ups[0]), int(ups[-1]))
            if period < 12:
                # So few samples in a period fall on the same places each time, and look like levels. What the signal's shape
                # is cannot be told, and its rhythm is better found from all of the samples at once than from the crossings.
                rests, base, top = False, lo, hi
                out.update(rests=False, amplitude=(hi - lo) * abs(k), fast=True)
                v.update(high=volts(top), low=volts(base))
                period = _rhythm(x, period)
            v["period"], v["freq"] = period / rate, rate / period
            falls = at[~rising]
            inside = falls[(falls > ups[0]) & (falls < ups[-1])]
            if inside.size == ups.size - 1:
                fine = trigger.exact(x, inside[:400], np.zeros(min(400, inside.size), bool), level, band)
                starts = trigger.exact(x, ups[:-1][:400], np.ones(min(400, inside.size), bool), level, band)
                highs = float(np.mean(fine - starts))
                v["width"], v["duty"] = highs / rate, 100 * highs / period
                v["gap"] = (period - highs) / rate
                out["duties"] = float(np.std((fine - starts) / period))
            if not out["steady"]:
                doubt["freq"] = doubt["period"] = "The periods are not alike, so this is only their average."
                doubt["duty"] = "The pulses are not alike, so this is only their average."
            if period < 2.5:
                doubt["freq"] = doubt["period"] = "Fewer than three samples in each period. The real frequency may be far higher."
            for want, name in ((True, "rise"), (False, "fall")):
                took, count = _slope(x, at, rising, want, base, top)
                if took is None:
                    continue
                v[name] = took / rate
                if limit_rise and took / rate < 2.5 * limit_rise and rate >= 24e6:
                    doubt[name] = f"This is as fast as the scope itself can follow ({limit_rise * 1e9:.3g} ns). The real edge may be much faster."
                elif took < 3:
                    doubt[name] = "Only a sample or two fell on the edge. Make time/div smaller."
        elif at.size:
            doubt["freq"] = "Less than one whole period was seen. Make time/div larger."
        if rests:
            up, down = 100 * (hi - top) / amp, 100 * (base - lo) / amp
            beyond = max(up, down)
            v["over"] = beyond if beyond * amp / 100 > 2.5 else 0.0
            out["ring"] = max(hi - top, base - lo) * abs(k) if v["over"] else 0.0
    y = x[part] if part.stop - part.start >= 16 else x
    mean = float(y.mean(dtype=np.float64))
    # A 32-bit float has no room for the squares of a long record, so the mean goes first.
    ac = float(np.sqrt(np.mean((y.astype(np.float32) - np.float32(mean)) ** 2, dtype=np.float64)))
    v["mean"] = volts(mean)
    v["acrms"] = ac * abs(k)
    v["rms"] = math.hypot(v["mean"], v["acrms"])
    out["quiet"] = quiet
    out["crest"] = (hi - lo) / 2 / ac if ac else 0.0
    if out["clipped"]:
        out["notes"].append("The signal goes past what this range can hold. Make volts/div larger, or use the probe at x10.")
        for name in ("vpp", "high", "low", "max", "min", "rms", "acrms", "mean", "over", "rise", "fall"):
            if name in v:
                doubt[name] = "The signal is cut off at the end of the range."
    elif eight and not quiet and hi - lo < 25:
        for name in ("vpp", "high", "low", "rise", "fall", "over"):
            if name in v:
                doubt.setdefault(name, "The signal is only a few steps of the scope high. Make volts/div smaller.")
    if v.get("freq", 0) > 12e6:
        for name in ("vpp", "high", "low", "rms", "acrms"):
            doubt.setdefault(name, "Near the 20 MHz limit the scope shows less than there is.")
    for name in ("mean", "high", "low", "min", "max"):
        if name in v and abs(v[name]) < 0.05 * abs(k):
            v[name] = 0.0                      # far finer than the converter can tell from nothing
    out["v"] = {name: float(value) for name, value in v.items() if math.isfinite(value)}
    for name, value in out.items():           # numpy's own kinds do not go into JSON
        if isinstance(value, np.generic):
            out[name] = value.item()
    return out


def phase(a: np.ndarray, b: np.ndarray, one: dict, two: dict) -> dict | None:
    """How far channel 2 lags behind channel 1: {"deg", "delay" in samples}. None when they do not have the same rhythm."""
    f, g = one["v"].get("freq"), two["v"].get("freq")
    if not f or not g or abs(f - g) > 0.02 * f or not one["steady"] or not two["steady"]:
        return None
    if not one["rests"] or not two["rests"]:
        # Of round signals the fundamental's phase, taken from every sample, which noise hardly moves.
        n = min(a.size, b.size, max(32768, int(4 * one["rate"] / f)))
        n = int(int(n * f / one["rate"]) * one["rate"] / f)          # whole periods
        if n < 16:
            return None
        turn = np.exp(-2j * np.pi * f / one["rate"] * np.arange(n))
        first, second = (complex(np.dot(x[:n] - x[:n].mean(dtype=np.float64), turn)) for x in (a, b))
        if not first or not second:
            return None
        share = -np.angle(second / first) / (2 * np.pi)
        return {"deg": float(share * 360), "delay": float(share * one["rate"] / f)}
    marks = []
    for x in (a[:MOST], b[:MOST]):
        base, top, _ = _levels(x, float(x.min()), float(x.max()))
        band = max(1.5, 0.15 * (top - base))
        at, rising = trigger.edges(x, (top + base) / 2, band)
        ups = at[rising][:300]
        marks.append(trigger.exact(x, ups, np.ones(ups.size, bool), (top + base) / 2, band))
    if min(m.size for m in marks) < 2:
        return None
    period = float(np.mean(np.diff(marks[0])))
    after = np.searchsorted(marks[0], marks[1], side="right") - 1
    late = (marks[1] - marks[0][np.clip(after, 0, None)])[after >= 0] / period
    turn = np.angle(np.mean(np.exp(2j * np.pi * late))) / (2 * np.pi)
    return {"deg": float(turn * 360), "delay": float(turn * period)}


class Statistics:
    """Least, greatest, mean and spread of each number since they were last cleared."""

    def __init__(self) -> None:
        self.rows: dict[str, list[float]] = {}

    def add(self, measured: dict) -> None:
        for name, value in measured["v"].items():
            if not math.isfinite(value):
                continue
            r = self.rows.get(name)
            if r is None:
                self.rows[name] = [1, value, value, value, 0.0]
                continue
            r[0] += 1
            r[1], r[2] = min(r[1], value), max(r[2], value)
            step = value - r[3]
            r[3] += step / r[0]
            r[4] += step * (value - r[3])

    def view(self) -> dict:
        return {name: {"n": r[0], "min": r[1], "max": r[2], "mean": r[3], "sd": math.sqrt(r[4] / (r[0] - 1)) if r[0] > 1 else 0.0}
                for name, r in self.rows.items()}
