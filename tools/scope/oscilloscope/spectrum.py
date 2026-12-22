"""What a signal is made of: its spectrum, the peaks in it, and what each peak is likely to be."""

from __future__ import annotations

import numpy as np

SIZE = 32768                                  # points in one transform: 7 ms of work on a Raspberry Pi 4
FLOOR = -140.0


def amounts(volts: np.ndarray, rate: float, most: float | None = None) -> tuple[np.ndarray, float] | None:
    """(RMS volts in each step of frequency, the step in Hz). most limits the span, which makes the steps finer: samples are
    averaged together first, so what lies above does not fold back into the picture."""
    group = max(1, int(rate / (2.6 * most))) if most else 1
    group = min(group, max(1, volts.size // 1024))
    if group > 1:
        n = volts.size // group
        volts = volts[:n * group].reshape(n, group).mean(1)
        rate = rate / group
    if volts.size < 64:
        return None
    size = min(SIZE, 1 << int(np.log2(volts.size)))
    turns = min(8, max(1, (volts.size - size) // (size // 2) + 1))
    window = np.hanning(size).astype(np.float32)
    total = np.zeros(size // 2 + 1)
    for i in range(turns):
        part = volts[i * size // 2:i * size // 2 + size]
        part = (part - part.mean()) * window
        total += np.abs(np.fft.rfft(part)) ** 2
    power = total / turns
    # A sine of 1 V RMS reads 1 at its peak: divide by half the window's sum, and by the root of two for RMS.
    return np.sqrt(power) * 2 / window.sum() / np.sqrt(2), rate / size


def peaks(rms: np.ndarray, step: float, most: int = 8) -> list[dict]:
    """The peaks that stand well above what is around them: {"hz", "rms"}, the largest first."""
    if rms.size < 16:
        return []
    db = 20 * np.log10(np.maximum(rms, 1e-9))
    quiet = float(np.median(db))
    inner = db[2:-2]
    top = (inner > db[1:-3]) & (inner >= db[3:-1]) & (inner > db[:-4]) & (inner > db[4:]) & (inner > quiet + 14)
    at = np.flatnonzero(top) + 2
    at = at[at >= 2]
    if not at.size:
        return []
    at = at[np.argsort(-db[at])]
    best = float(db[at[0]])
    out: list[dict] = []
    for i in at:
        if len(out) >= most or db[i] < best - 60:
            break
        # Between two steps the window spreads a tone over both, in a known way: from the larger neighbour's share follows
        # where between them it lies, and how much higher it is than either.
        side = 1 if rms[i + 1] >= rms[i - 1] else -1
        r = rms[i + side] / rms[i]
        d = float(np.clip((2 * r - 1) / (r + 1), 0.0, 0.5))
        hz = (i + side * d) * step
        if any(abs(hz - p["hz"]) < 3.5 * step for p in out):
            continue
        out.append({"hz": float(hz), "rms": float(rms[i] * (np.pi * d * (1 - d * d) / np.sin(np.pi * d) if d > 1e-6 else 1.0))})
    return out


def ordinal(n: int) -> str:
    return f"{n}{'th' if 10 < n % 100 < 14 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def named(found: list[dict], step: float, mains: bool = True) -> list[dict]:
    """What each peak is, as far as its frequency tells. mains is False for a signal that is known to be something else."""
    if not found:
        return []
    first = min((p for p in found if p["rms"] > 0.1 * found[0]["rms"]), key=lambda p: p["hz"])
    base = found[0] if found[0]["hz"] <= first["hz"] * 1.01 or abs(found[0]["hz"] / first["hz"] - round(found[0]["hz"] / first["hz"])) > 0.02 else first
    f0 = base["hz"]
    for p in found:
        hz, near = p["hz"], max(1.5 * step, 0.004 * p["hz"])
        times = round(hz / f0)
        line = next((m for m in (50.0, 60.0) for n in (1, 2, 3, 5) if abs(hz - m * n) < max(step, 0.8)), None) if mains and step < 8 else None
        if line:
            n = round(hz / line)
            p["name"] = f"Mains, {line:.0f} Hz" if n == 1 else f"Mains, {n} x {line:.0f} Hz"
            p["mains"] = n
        elif p is base:
            p["name"] = "Strongest" if base is found[0] else "Fundamental"
        elif 2 <= times <= 60 and f0 > 5 * step and abs(hz - times * f0) < near * 2:
            p["name"] = f"{ordinal(times)} harmonic"
            p["harmonic"] = times
        else:
            p["name"] = ""
    return found


def says(found: list[dict], volts_text, hz_text) -> str:
    if not found:
        return "No tone stands out: only noise."
    top = found[0]
    more = [p for p in found if p.get("harmonic")]
    if top.get("mains"):
        return (f"Mostly hum from the mains: {hz_text(top['hz'])} at {volts_text(top['rms'])} RMS." +
                (" The part at twice the mains frequency comes from a rectifier: look at the supply's capacitors."
                 if any(p.get("mains") == 2 for p in found) else ""))
    if more:
        odd = all(p["harmonic"] % 2 for p in more)
        size = (sum(p["rms"] ** 2 for p in more) ** 0.5) / top["rms"]
        if odd and len(more) >= 2 and size > 0.2:
            return f"{hz_text(top['hz'])} with only odd harmonics, which is what a square wave is made of."
        return f"{hz_text(top['hz'])} at {volts_text(top['rms'])} RMS. Its harmonics add up to {100 * size:.{0 if size > 0.1 else 1}f} %."
    if len(found) == 1:
        return f"One clean tone: {hz_text(top['hz'])} at {volts_text(top['rms'])} RMS."
    return f"The strongest is {hz_text(top['hz'])} at {volts_text(top['rms'])} RMS, with {len(found) - 1} more."


def for_page(rms: np.ndarray, step: float, places: int = 900) -> tuple[list[float], list[float]]:
    """The curve in dB for the chart: the greatest in each place, so no peak is lost."""
    db = 20 * np.log10(np.maximum(rms, 10 ** (FLOOR / 20)))
    k = max(1, -(-db.size // places))
    n = db.size // k
    x = (np.arange(n) + 0.5) * k * step if k > 1 else np.arange(n) * step
    return [round(float(v), 6) for v in x], [round(float(v), 1) for v in db[:n * k].reshape(n, k).max(1)]
