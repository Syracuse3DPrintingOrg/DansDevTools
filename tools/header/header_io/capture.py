"""Captures: up to 8 signals as the times at which they changed.

A Capture keeps, for each channel, its first level and the times of its changes in ns from the start. Everything
else (the traces, the decoders, the measurements, the files) works from that, wherever the signals came from.
"""

from __future__ import annotations

import array
import bisect
import json
import re
import statistics
import time
from dataclasses import dataclass, field

MAX_EDGES = 400_000
KIND = {"pins": "Kernel edges", "burst": "Fast burst", "usb": "USB logic analyzer", "example": "Example"}


@dataclass
class Channel:
    name: str
    first: int
    edges: list[int] = field(default_factory=list)
    gpio: int | None = None

    def at(self, t: int) -> int:
        return self.first ^ (bisect.bisect_right(self.edges, t) & 1)


@dataclass
class Capture:
    channels: list[Channel]
    ns: int                     # how long it is
    source: str = "pins"
    trigger: int | None = None  # where the trigger was, ns from the start
    step: int = 0               # ns between samples, 0 when the times are the kernel's
    missed: int = 0             # changes known to have been missed
    notes: list[str] = field(default_factory=list)
    taken: float = field(default_factory=time.time)
    id: str = ""
    title: str = ""

    def count(self) -> int:
        return sum(len(c.edges) for c in self.channels)

    def meta(self) -> dict:
        return {"id": self.id, "title": self.title, "taken": self.taken, "ns": self.ns, "source": self.source,
                "kind": KIND.get(self.source, self.source), "trigger": self.trigger, "step": self.step,
                "missed": self.missed, "notes": self.notes, "edges": self.count(),
                "channels": [{"name": c.name, "gpio": c.gpio, "first": c.first, "edges": len(c.edges)} for c in self.channels]}

    def packed(self) -> bytes:
        """Every channel's changes after each other as 64-bit floats, which the page reads without parsing."""
        out = array.array("d")
        for c in self.channels:
            out.extend(c.edges)
        return out.tobytes()

    def dump(self) -> str:
        return json.dumps({"v": 1, "ns": self.ns, "source": self.source, "trigger": self.trigger, "step": self.step,
                           "missed": self.missed, "notes": self.notes, "taken": self.taken, "title": self.title,
                           "channels": [[c.name, c.gpio, c.first, c.edges] for c in self.channels]},
                          separators=(",", ":"))

    @classmethod
    def load(cls, text: str, ident: str) -> "Capture":
        d = json.loads(text)
        return cls([Channel(n, f, e, g) for n, g, f, e in d["channels"]], d["ns"], d["source"], d["trigger"], d["step"],
                   d["missed"], d["notes"], d["taken"], ident, d.get("title", ""))


# ---------- From where they come ----------

def from_events(events: list[tuple[int, int, int, int]], gpios: list[int], final: dict[int, int], start: int, end: int,
                names: dict[int, str] | None = None) -> Capture:
    """Kernel edges, (time, 1 rising or 2 falling, gpio, count), as a capture from start to end.

    Two edges the same way one after the other mean one between them was missed: a change shorter than the kernel
    can follow. The pair is kept as no change at all, and counted.
    """
    channels, missed = [], 0
    for gpio in gpios:
        mine = [(t, 1 if kind == 1 else 0) for t, kind, line, _ in events if line == gpio]
        level = 1 - mine[0][1] if mine else final[gpio]
        ch = Channel((names or {}).get(gpio, f"GPIO {gpio}"), level, [], gpio)
        for t, to in mine:
            if to == level:
                missed += 1
                continue
            level = to
            if t <= start:
                ch.first = to   # what happened before the part that is kept only sets the level
            elif t <= end:
                ch.edges.append(t - start)
        channels.append(ch)
    counts = [e[3] for e in events]
    if counts:
        missed += max(0, counts[-1] - counts[0] + 1 - len(counts))   # dropped before they could be read
    return Capture(channels, max(1, end - start), "pins", missed=missed)


def from_changes(changes: list[list[int]], gpios: list[int], ns: int, step: int, trigger: int | None = None,
                 names: dict[int, str] | None = None, source: str = "burst") -> Capture:
    """Changes in a word of levels, [ns, levels], the first at 0, as a capture. gpios are the bits to take."""
    channels = []
    for gpio in gpios:
        level = changes[0][1] >> gpio & 1
        ch = Channel((names or {}).get(gpio, f"GPIO {gpio}"), level, [], gpio)
        for t, word in changes:
            now = word >> gpio & 1
            if now != level:
                level = now
                ch.edges.append(t)
        channels.append(ch)
    return Capture(channels, ns, source, step=step, trigger=trigger)


RUN = re.compile(rb"(.)\1*", re.S)


def from_samples(data: bytes, rate: float, names: list[str]) -> Capture:
    """One byte a sample, bit n for channel n: what sigrok writes as binary."""
    step, channels = 1e9 / rate, [Channel(n, (data[0] >> i & 1) if data else 0) for i, n in enumerate(names)]
    last, total = data[0] if data else 0, 0
    for m in RUN.finditer(data):
        word = m[1][0]
        diff = word ^ last
        if diff:
            t = round(m.start() * step)
            for i, ch in enumerate(channels):
                if diff >> i & 1:
                    ch.edges.append(t)
                    total += 1
            if total > MAX_EDGES:
                break
            last = word
    cap = Capture(channels, max(1, round(len(data) * step)), "usb", step=round(step))
    if total > MAX_EDGES:
        cap.ns = max(c.edges[-1] for c in channels if c.edges)
        cap.notes.append("The signals changed too often to keep all of it. This is the first part.")
    return cap


# ---------- Out to other programs ----------

def to_samples(cap: Capture, rate: float) -> bytes:
    """One byte a sample, for sigrok-cli's binary input."""
    n = max(1, int(cap.ns * rate / 1e9))
    marks = sorted((min(n, int(t * rate / 1e9 + 0.999999)), i) for i, c in enumerate(cap.channels) for t in c.edges)
    word, at, out = sum(c.first << i for i, c in enumerate(cap.channels)), 0, bytearray()
    for sample, i in marks:
        if sample > at:
            out += bytes([word]) * (sample - at)
            at = sample
        word ^= 1 << i
    out += bytes([word]) * (n - at)
    return bytes(out)


def vcd(cap: Capture) -> str:
    """Value change dump: PulseView, GTKWave and most logic analyzer programs open it."""
    when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(cap.taken))
    lines = [f"$date {when} $end", "$version DDT Pins and Buses $end", "$timescale 1 ns $end", "$scope module capture $end"]
    for i, c in enumerate(cap.channels):
        lines.append(f"$var wire 1 {chr(33 + i)} {re.sub(r'[^A-Za-z0-9_]+', '_', c.name)} $end")
    lines += ["$upscope $end", "$enddefinitions $end", "#0", "$dumpvars"]
    lines += [f"{c.first}{chr(33 + i)}" for i, c in enumerate(cap.channels)] + ["$end"]
    last = 0
    for t, i, level in _merged(cap):
        if t != last:
            lines.append(f"#{t}")
            last = t
        lines.append(f"{level}{chr(33 + i)}")
    lines.append(f"#{cap.ns}")
    return "\n".join(lines) + "\n"


def csv(cap: Capture) -> str:
    """A row for every change: the time in seconds and all the levels."""
    levels = [c.first for c in cap.channels]
    rows = ["time_s," + ",".join('"' + c.name.replace('"', "'") + '"' for c in cap.channels),
            "0.000000000," + ",".join(map(str, levels))]
    for t, i, level in _merged(cap):
        levels[i] = level
        rows.append(f"{t / 1e9:.9f}," + ",".join(map(str, levels)))
    return "\n".join(rows) + "\n"


def _merged(cap: Capture):
    return sorted((t, i, c.first ^ (n & 1) ^ 1) for i, c in enumerate(cap.channels) for n, t in enumerate(c.edges))


# ---------- What a signal is doing ----------

def measure(first: int, edges: list[int], ns: int) -> dict:
    """Frequency, duty, widths and jitter of one signal, from its changes over ns.

    Periods run from rising edge to rising edge, or falling to falling when it rose fewer than twice.
    """
    level = first ^ (len(edges) & 1)
    out = {"level": level, "edges": len(edges), "hz": None, "duty": None, "period_ns": None, "high_ns": None,
           "low_ns": None, "jitter_ns": None, "min_ns": None, "max_ns": None, "steady": False}
    if not edges:
        return out
    start = 0 if first == 0 else 1            # edges[start] is the first rising edge
    rising, falling = edges[start::2], edges[1 - start::2]
    marks = rising if len(rising) > 1 else falling
    highs = [b - a for a, b in zip(edges[start::2], edges[start + 1::2])]
    lows = [b - a for a, b in zip(edges[1 - start::2], edges[2 - start::2])]
    if highs:
        out["high_ns"] = statistics.fmean(highs)
    if lows:
        out["low_ns"] = statistics.fmean(lows)
    if len(marks) < 2:
        return out
    periods = [b - a for a, b in zip(marks, marks[1:])]
    mean = (marks[-1] - marks[0]) / len(periods)
    out.update(period_ns=mean, hz=1e9 / mean if mean else None, min_ns=min(periods), max_ns=max(periods),
               jitter_ns=statistics.pstdev(periods) if len(periods) > 1 else 0.0)
    out["steady"] = len(periods) >= 3 and out["jitter_ns"] < mean * 0.05
    # Duty from the whole periods only, so the part before the first edge does not count.
    if marks is rising:
        high = sum(highs[: len(periods)])
    else:
        high = sum(h for h, at in zip(highs, rising) if marks[0] <= at < marks[-1])
    out["duty"] = 100 * high / (marks[-1] - marks[0]) if marks[-1] > marks[0] else None
    return out
