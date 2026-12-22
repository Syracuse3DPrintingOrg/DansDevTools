"""Auto: look at whatever is on the probes, and set the scope so that it fills the picture and stands still.

First the fast look (a burst at the scope's highest rate, 85 microseconds) and then the slow one (120 ms of the stream). A
fast signal looked at slowly folds down to a wrong frequency, so where the fast look sees a rhythm, it is believed."""

from __future__ import annotations

from . import decode, hantek
from .hantek import Setup
from .measure import measure
from .rules import DOWN, TDIVS, VDIVS, at_least

FAST = ((48e6, 1), (24e6, 2))                 # channel 1 alone, and both
SLOW = 8e6
SLOW_SECONDS = 0.12


def _codes(tool, setup: Setup, ch: int, x, fast: bool) -> dict:
    k, b = tool.scale(ch, setup.ranges[ch], fast)
    return measure(x, setup.rate, k, b)


def _signal(m: dict, probe: int) -> bool:
    """Whether something is there that is more than noise."""
    return not m.get("quiet", True) and (m["steady"] or m["rests"] or m["v"]["vpp"] > 0.3 * probe)


def _bus(slow) -> dict | None:
    """Clock and data of I2C or SPI, when that is what the two channels are."""
    wires = [decode.digital(x[-800_000:], SLOW, "")[0] for x in slow]
    if not all(wires):
        return None
    got = decode.guess(wires, decode.shorten(wires, int(slow[0][-800_000:].size / SLOW * 1e9), 900))
    return got if got and got["kind"] in ("i2c", "spi") else None


def _glance(tool, ch: int, ranges: list) -> dict:
    """The fast look at one channel."""
    rate, n = FAST[ch]
    setup = Setup(rate, n, list(ranges))
    got = tool.quick(setup)
    return _codes(tool, setup, ch, got[ch], True) if got else {"v": {}, "quiet": True, "steady": False, "rests": False, "edges": 0}


def _pause(wire, bit: float) -> float | None:
    """How long a line has to rest high to say that a message begins with its next edge, in seconds. None when it never does."""
    highs = [b - a for i, (a, b) in enumerate(zip(wire.edges, wire.edges[1:])) if (wire.first ^ (i & 1)) == 0]
    longest = max(highs, default=0)
    return round(longest * 0.6e-9, 9) if longest > 25 * bit else None


def _range(m: dict, probe: int) -> float:
    """The smallest range with some room above the signal."""
    most = max(abs(m["v"].get("max", 0)), abs(m["v"].get("min", 0))) / probe
    return next((r for r in sorted(hantek.RANGES) if r >= most * 1.12), 5.0)


def auto(tool) -> str:
    with tool.lock:
        s = tool.settings
        probes = [c["probe"] for c in s["ch"]]
        for c in s["ch"]:
            c["coupling"] = "dc"
        tool.dc = [0.0, 0.0]
    # Two rounds: the first finds out how large the signals are, the second looks again in the range that fits. Both looks
    # count for that: a clock as fast as the slow look's own rate stands still in it.
    ranges = [5.0, 5.0]
    for _ in range(2):
        setup = Setup(SLOW, 2, list(ranges))
        slow = tool.gather(setup, SLOW_SECONDS)
        seen = [_codes(tool, setup, ch, slow[ch][-262144:], False) for ch in (0, 1)]
        quick = [_glance(tool, ch, ranges) for ch in (0, 1)]
        ranges = [max(_range(seen[ch], probes[ch]), _range(quick[ch], probes[ch])) for ch in (0, 1)]
        if ranges == setup.ranges:
            break
    stride = max(1, slow[0].size // 262144)
    long = [_codes(tool, Setup(SLOW / stride, 2, setup.ranges), ch, slow[ch][::stride], False) for ch in (0, 1)]
    active = [ch for ch in (0, 1) if any(_signal(m, probes[ch]) for m in (seen[ch], long[ch], quick[ch]))]
    # A steady voltage is worth showing too, when it is not simply zero.
    lit = [ch for ch in (0, 1) if ch not in active and abs(seen[ch]["v"].get("mean", 0)) > 0.25 * probes[ch]]
    on = sorted(active + lit) or [0]
    bus = _bus(slow) if len(active) == 2 else None
    best = {}
    for ch in on:
        m = quick[ch]
        if _signal(m, probes[ch]) and m["steady"] and m["edges"] >= 9:
            best[ch] = m
        else:
            best[ch] = next((x for x in (seen[ch], long[ch]) if x["edges"] >= 5), long[ch])
    source = next((ch for ch in on if best[ch]["steady"]), (active or on)[0])
    if bus:
        source = 0 if bus["options"].get("swap") else 1            # a transfer begins with the data line falling
    m = best[source]
    with tool.lock:
        s = tool.settings
        for ch in (0, 1):
            s["ch"][ch]["on"] = ch in on
        for place, ch in enumerate(on):
            _place(s["ch"][ch], best[ch], place, len(on))
        s["pos"], s["acquire"], s["sampling"] = 0.0, "peak", "auto"
        v = m["v"]
        level = (v["high"] + v["low"]) / 2 if "high" in v else v.get("mean", 0.0)
        s["trigger"].update(source=source, kind="rise", level=round(float(level), 6), mode="auto")
        s["tdiv"], s["trigger"]["kind"] = _time(tool, m, slow[source], ranges[source])
        if bus:
            bit = 1 / best[1 - source]["v"].get("freq", 1e5)
            s["tdiv"], s["trigger"]["kind"] = at_least(3 * bit, TDIVS), "fall"
        if s["trigger"]["kind"] == "fall":
            # Begin at the first edge after a pause, so that the message stands still from its start.
            wire = decode.digital(slow[source][:800_000], SLOW, "")[0]
            pause = _pause(wire, 1e9 * (bit if bus else s["tdiv"] / 3)) if wire else None
            if pause and pause >= 40e-9:
                s["trigger"].update(kind="longer", high=True, width=pause)
            s["pos"] = 4 * s["tdiv"]
        tool.running, tool.single = True, False
    if not active and not lit:
        return "There is no signal on either probe."
    if m.get("clipped"):
        return "The signal is larger than the scope takes" + (" at x1. Set the probe to x10, on the probe and here." if probes[source] == 1 else ".")
    return ""


def _place(c: dict, m: dict, place: int, count: int) -> None:
    """Volts/div and position, so that the signal fills its share of the picture and zero falls on a half division."""
    hi, lo = m["v"].get("max", 0.0), m["v"].get("min", 0.0)
    room = 5.6 if count == 1 else 3.2
    if m.get("quiet"):
        # A steady voltage: show it above its zero, not a picture of the converter's noise.
        lo, hi = min(0.0, lo), max(0.0, hi)
        room = 3.0 if count == 1 else 2.0
        if hi - lo < 0.05 * c["probe"]:
            hi, lo = 0.2 * c["probe"], -0.2 * c["probe"]
    vdiv = at_least((hi - lo) / room / c["probe"], VDIVS) * c["probe"]
    centre = 0.0 if count == 1 else DOWN / 4 * (1 if place == 0 else -1)
    c["vdiv"] = vdiv
    exact, edge = centre - (hi + lo) / 2 / vdiv, (hi - lo) / 2 / vdiv
    whole = round(exact)                      # on a line of the grid when that leaves the signal in the picture
    c["pos"] = float(whole) if count == 1 and abs(centre + whole - exact) + edge < 3.8 else round(exact * 2) / 2


def _time(tool, m: dict, x, span: float) -> tuple[float, str]:
    """(time/div, which edge): three to six periods, or some thirty bits of serial data."""
    if m.get("quiet"):
        return 1e-3, "rise"
    if m["steady"]:
        return at_least(3 / m["v"]["freq"] / 10, TDIVS), "rise"
    if m["rests"] and m["edges"] >= 6:
        wire, _ = decode.digital(x[:400_000], SLOW, "")
        if wire:
            wire.edges = wire.edges[:1500]
            bit = decode.bit_time(wire)
            if bit:
                return at_least(30 * bit * 1e-9 / 10, TDIVS), "fall" if decode.idle_level(wire, wire.edges[-1]) else "rise"
    if m["v"].get("freq"):
        return at_least(4 / m["v"]["freq"] / 10, TDIVS), "rise"
    return (50e-3 if m["edges"] else 1e-3), "rise"
