"""Serial, I2C and SPI read out of a stopped capture.

The three decoders are the ones of Pins and Buses (tools/header, header_io/decode.py), copied because one tool does not
import another. What is new here is the way from volts to ones and zeros: the level half way between the signal's low and
its high, with some room for noise, and the crossing worked out between the samples.

Each decoder takes Channels and the length in ns and returns {"items", "says", "tone", "text"}. An item is
{"row", "t0", "t1", "text", "kind"}, its times in ns from the start, kind one of data, addr, mark, note or bad."""

from __future__ import annotations

import bisect
import statistics
from dataclasses import dataclass, field

import numpy as np

from . import trigger


@dataclass
class Channel:
    name: str
    first: int
    edges: list[int] = field(default_factory=list)
    rests: bool = True                        # stays at its two levels, as a digital signal does

    def at(self, t: int) -> int:
        return self.first ^ (bisect.bisect_right(self.edges, t) & 1)


MOST_EDGES = 100_000


def digital(x: np.ndarray, rate: float, name: str, level: float | None = None) -> tuple[Channel | None, float]:
    """One channel's codes as a wire that is high or low, and the code it is told by. None when it does not move enough."""
    if x.size < 16:
        return None, 0.0
    lo, hi = float(np.percentile(x[::max(1, x.size // 65536)], 0.5)), float(np.percentile(x[::max(1, x.size // 65536)], 99.5))
    lo, hi = min(lo, float(x.min()) + (hi - lo) * 0.2 if hi > lo else float(x.min())), max(hi, float(x.max()) * 0.8 + lo * 0.2)
    middle = (lo + hi) / 2 if level is None else level
    if hi - lo < 6:
        return None, middle
    at, rising = trigger.edges(x, middle, (hi - lo) * 0.12)
    first = int(not rising[0]) if at.size else int(float(x[x.size // 2]) > middle)
    at, rising = at[:MOST_EDGES], rising[:MOST_EDGES]
    fine = trigger.exact(x, at, rising, middle) if at.size <= 20000 else at.astype(float)
    from .measure import _levels
    return Channel(name, first, [int(round(t / rate * 1e9)) for t in fine], _levels(x, float(x.min()), float(x.max()))[2]), middle


BAUDS = (300, 600, 1200, 2400, 4800, 9600, 14400, 19200, 28800, 31250, 38400, 57600, 74880, 76800, 100000, 115200,
         128000, 230400, 250000, 256000, 420000, 460800, 500000, 576000, 921600, 1000000, 1500000, 2000000)
FORMATS = ("8N1", "8E1", "8O1", "7E1", "7O1", "8N2")
MAX_ITEMS = 20_000


def _item(row: str, t0: float, t1: float, text: str, kind: str = "data", **more) -> dict:
    return {"row": row, "t0": round(t0), "t1": round(t1), "text": text, "kind": kind, **more}


def _plural(n: int, one: str, many: str = "") -> str:
    return f"{n:,} {one if n == 1 else many or one + 's'}".replace(",", " ")


def rate_text(hz: float) -> str:
    for size, unit in ((1e6, "MHz"), (1e3, "kHz")):
        if hz >= size:
            return f"{hz / size:.4g} {unit}"
    return f"{hz:.4g} Hz"


def time_text(ns: float) -> str:
    for size, unit in ((1e9, "s"), (1e6, "ms"), (1e3, "\u00b5s")):
        if ns >= size:
            return f"{ns / size:.4g} {unit}"
    return f"{ns:.4g} ns"


# ---------- Serial ----------

def idle_level(ch: Channel, ns: int) -> int:
    """The level a line spends its longest stretch at: high for TTL serial, low for RS-232 straight off the plug."""
    marks = [0, *ch.edges, ns]
    longest = {0: 0, 1: 0}
    level = ch.first
    for a, b in zip(marks, marks[1:]):
        longest[level] = max(longest[level], b - a)
        level ^= 1
    return 1 if longest[1] >= longest[0] else 0


def bit_time(ch: Channel) -> float | None:
    """The length of one bit, from the shortest pulses, refined on all of them."""
    widths = sorted(b - a for a, b in zip(ch.edges, ch.edges[1:]) if b > a)
    if len(widths) < 4:
        return None
    # The very shortest may be a glitch or a late timestamp, so start from the shortest group of a few alike.
    guess = widths[0]
    for i, w in enumerate(widths[:-2]):
        if widths[i + 2] <= w * 1.35:
            guess = statistics.median([x for x in widths if w <= x <= w * 1.35])
            break
    for _ in range(4):
        pairs = [(w, round(w / guess)) for w in widths if 0.5 * guess < w < 10.5 * guess]
        pairs = [(w, n) for w, n in pairs if n and abs(w / guess - n) < 0.35]
        if not pairs:
            return guess
        guess = sum(w * n for w, n in pairs) / sum(n * n for _, n in pairs)
    return guess


def snap(baud: float) -> int:
    near = min(BAUDS, key=lambda b: abs(b - baud) / b)
    return near if abs(near - baud) / near < 0.035 else round(baud)


def _frames(ch: Channel, ns: int, baud: float, fmt: str, idle: int):
    """(start time, end time, value, what is wrong) for each character."""
    bits, parity = int(fmt[0]), fmt[1]
    stops = float(fmt[2:])
    bit = 1e9 / baud
    frame = (1 + bits + (parity != "N") + stops) * bit
    t = -1.0
    for edge_i, edge in enumerate(ch.edges):
        after = ch.first ^ ((edge_i + 1) & 1)
        if edge < t or after == idle:
            continue   # inside the last character, or on the way back to idle
        if edge + frame - 0.5 * stops * bit > ns:
            break
        value, wrong = 0, ""
        if ch.at(round(edge + 0.5 * bit)) == idle:
            continue   # shorter than half a bit: noise, not a start bit
        for i in range(bits):
            value |= (ch.at(round(edge + (1.5 + i) * bit)) == idle) << i
        at = 1.5 + bits
        if parity != "N":
            got = ch.at(round(edge + at * bit)) == idle
            if (bin(value).count("1") + got) % 2 != (0 if parity == "E" else 1):
                wrong = "parity"
            at += 1
        for k in range(max(1, int(stops))):
            if ch.at(round(edge + (at + k) * bit)) != idle:
                wrong = "stop bit"
        yield edge, edge + frame, value, wrong
        t = edge + frame - 0.6 * bit   # a little before the end, so a sender that runs fast is followed


def uart(ch: Channel, ns: int, baud: int | None = None, fmt: str | None = None, invert: bool | None = None) -> dict:
    idle = idle_level(ch, ns) if invert is None else (0 if invert else 1)
    auto = baud is None
    if baud is None:
        bit = bit_time(ch)
        if bit is None:
            return {"items": [], "tone": "warn", "text": "", "good": 0,
                    "says": "There is too little on this line to work out the speed. Capture for longer, or set the baud rate."}
        baud = snap(1e9 / bit)
    best = None
    # A line that hardly rests could be either way up, so both are tried. On a tie the first stands: the level it
    # rests at, and the plainest format.
    for way in (idle, 1 - idle) if invert is None else (idle,):
        for f in ([fmt] if fmt else FORMATS):
            got = list(_frames(ch, ns, baud, f, way))
            bad = sum(1 for g in got if g[3])
            if got and (best is None or bad / len(got) < best[2] / len(best[1]) - 1e-9):
                best, best_way = (f, got, bad), way
    if best is None:
        return {"items": [], "tone": "warn", "text": "", "good": 0, "says": "No characters were found on this line."}
    (f, got, bad), idle = best, best_way
    odd = {bin(g[2]).count("1") % 2 for g in got}
    if not fmt and f == "8N1" and len(got) >= 8 and len(odd) == 1 and any(g[2] & 0x80 for g in got):
        f = "7O1" if odd == {1} else "7E1"   # the eighth bit is always the parity of the others
        got = list(_frames(ch, ns, baud, f, idle))
        bad = sum(1 for g in got if g[3])
    printable = sum(1 for g in got if 32 <= g[2] < 127 or g[2] in (9, 10, 13))
    as_text = printable >= 0.7 * len(got)
    items = []
    for t0, t1, value, wrong in got[:MAX_ITEMS]:
        shown = chr(value) if as_text and 32 <= value < 127 else {10: "LF", 13: "CR", 9: "TAB"}.get(value) if as_text else None
        items.append(_item("Data", t0, t1, shown or f"{value:02X}", "bad" if wrong else "data", value=value,
                           note=f"0x{value:02X}, {value}" + (f", wrong {wrong}" if wrong else "")))
    text = "".join(chr(g[2]) if 32 <= g[2] < 127 or g[2] in (9, 10) else "" if g[2] == 13 else "\u00b7" for g in got) if as_text \
        else " ".join(f"{g[2]:02X}" for g in got)
    says = f"Serial at {baud} baud, {f}{', inverted' if idle == 0 else ''}: {_plural(len(got), 'character')}"
    says += ", all good." if not bad else f", {bad} with a wrong stop bit or parity."
    if bad > 0.2 * len(got):
        says += " The speed or the format is probably not right." if not auto else " This may not be serial data."
    return {"items": items, "says": says, "tone": "ok" if not bad else "warn", "text": text[:20000], "baud": baud, "format": f,
            "inverted": idle == 0, "good": 1 - bad / len(got), "count": len(got), "readable": printable / len(got)}


# ---------- I2C ----------

def i2c(scl: Channel, sda: Channel, ns: int) -> dict:
    marks = sorted([(t, 0, 1 if (i + scl.first) % 2 == 0 else 0) for i, t in enumerate(scl.edges)] +
                   [(t, 1, 1 if (i + sda.first) % 2 == 0 else 0) for i, t in enumerate(sda.edges)])
    clock, data = scl.first, sda.first
    items, bits, starts, transfers, nacks, odd = [], [], 0, [], 0, 0
    active, first, rises = False, True, []
    current = None

    def end_transfer(t: float) -> None:
        nonlocal current
        if current:
            current["t1"] = t
            transfers.append(current)
            current = None

    for t, line, level in marks:
        if line == 1:
            data = level
            if clock:   # data moving while the clock is high is a start or a stop
                if active and 1 < len(bits):
                    odd += 1
                if level == 0:
                    if active:
                        end_transfer(t)
                    items.append(_item("Bus", t, t, "Sr" if active else "S", "mark", note="Repeated start" if active else "Start"))
                    active, first, bits, starts = True, True, [], starts + 1
                else:
                    items.append(_item("Bus", t, t, "P", "mark", note="Stop"))
                    end_transfer(t)
                    active, bits = False, []
            continue
        clock = level
        if not (level and active):
            continue
        bits.append((t, data))
        rises.append(t)
        if len(bits) < 9:
            continue
        value = sum(b << (7 - i) for i, (_, b) in enumerate(bits[:8]))
        ack, t0 = bits[8][1] == 0, bits[0][0]
        t1 = t + (t - bits[7][0]) / 2
        if first:
            address, reads = value >> 1, value & 1
            current = {"address": address, "read": bool(reads), "data": [], "t0": t0, "ack": ack}
            items.append(_item("Bus", t0, t1, f"0x{address:02X} {'read' if reads else 'write'}{'' if ack else ', no answer'}",
                               "addr" if ack else "bad", address=address,
                               note=f"Address 0x{address:02X}, {'read' if reads else 'write'}, " +
                                    ("answered" if ack else "nothing answered")))
            nacks += not ack
        else:
            if current:
                current["data"].append(value)
            # The reader leaves the last byte unanswered to end a read: that is not a fault.
            fine = ack or (current is not None and current["read"])
            items.append(_item("Bus", t0, t1, f"{value:02X}", "data" if fine else "bad", value=value,
                               note=f"0x{value:02X}, {value}" + ("" if ack else ", last byte" if fine else ", refused")))
        first, bits = False, []
        if len(items) > MAX_ITEMS:
            break
    end_transfer(ns)
    seen = sorted({t["address"] for t in transfers})
    gaps = sorted(b - a for a, b in zip(rises, rises[1:]))
    hz = 1e9 / gaps[len(gaps) // 2] if len(gaps) > 8 else None
    if not transfers:
        return {"items": items, "tone": "warn", "text": "", "good": 0, "says": "No I2C transfer was found on these two lines.",
                "transfers": []}
    names = ", ".join(f"0x{a:02X}" for a in seen[:6]) + (" and more" if len(seen) > 6 else "")
    says = f"I2C{' at ' + rate_text(hz) if hz else ''}: {_plural(len(transfers), 'transfer')} with {names}"
    says += "." if not nacks else f". {nacks} got no answer."
    # Real traffic is whole bytes between a start and a stop.
    good = sum(1 for t in transfers if t["address"] >= 0x03) / (len(transfers) + odd + max(0, starts - len(transfers)))
    text = "\n".join(f"0x{t['address']:02X} {'read ' if t['read'] else 'write'} " + " ".join(f"{b:02X}" for b in t["data"]) +
                     ("" if t["ack"] else " no answer") for t in transfers[:4000])
    if odd > len(transfers):
        says += " Many bytes were cut short: the lines may be swapped, or the capture too slow for this bus."
    return {"items": items, "says": says, "tone": "warn" if nacks or odd > len(transfers) else "ok", "text": text, "good": good,
            "transfers": transfers[:4000], "count": len(transfers)}


# ---------- SPI ----------

def _sampling_edge(clk: Channel, lines: list[Channel]) -> int:
    """1 when data is steady at the rising edge of the clock, 0 at the falling one."""
    room = {0: [], 1: []}
    halves = sorted(b - a for a, b in zip(clk.edges, clk.edges[1:]))
    pause = 4 * halves[len(halves) // 2]
    for line in lines:
        for t in line.edges[:4000]:
            i = bisect.bisect_right(clk.edges, t)
            if 0 < i < len(clk.edges) and clk.edges[i] - clk.edges[i - 1] < pause:
                # Data changes soon after one edge, and the other edge comes after it has settled.
                to = 1 ^ ((i + clk.first) & 1)
                room[to].append(clk.edges[i] - t)
                room[1 ^ to].append(t - clk.edges[i - 1])
    if not room[0] and not room[1]:
        return 1
    # The changes gather just after the edge that shifts data out, which is not the one to sample at.
    def middle(x):
        return statistics.median(x) if x else 0
    before = {k: middle([v for v in room[k] if v >= 0]) for k in room}
    return 1 if before[1] >= before[0] else 0


def spi(clk: Channel, ns: int, mosi: Channel | None = None, miso: Channel | None = None, cs: Channel | None = None,
        mode: int | None = None, bits: int = 8, lsb: bool = False) -> dict:
    lines = [c for c in (mosi, miso) if c is not None]
    if len(clk.edges) < 8 or not lines:
        return {"items": [], "tone": "warn", "text": "", "good": 0, "says": "The clock line hardly moves, so there is no SPI here."}
    # Idle, the clock rests at the level it had in the longest pause.
    cpol = idle_level(clk, ns) if mode is None else mode >> 1
    rising = _sampling_edge(clk, lines) if mode is None else 1 ^ (mode >> 1) ^ (mode & 1)
    found = cpol << 1 | (1 ^ rising ^ cpol)
    ticks = [t for i, t in enumerate(clk.edges) if (1 ^ ((i + clk.first) & 1)) == rising]
    gaps = sorted(b - a for a, b in zip(ticks, ticks[1:]))
    period = gaps[len(gaps) // 2] if gaps else 1
    items, out, words, loose = [], {id(c): [] for c in lines}, 0, 0
    group: list[int] = []

    def flush() -> None:
        nonlocal group, loose
        loose += len(group) % bits
        group = []

    selected = cs is None
    groups = 0 if cs is not None else 1
    for i, t in enumerate(ticks):
        now = cs is None or cs.at(t) == 0
        fresh = i > 0 and (t - ticks[i - 1] > 4 * period if cs is None else cs.at(ticks[i - 1]) != cs.at(t) or
                           bisect.bisect_right(cs.edges, t) - bisect.bisect_right(cs.edges, ticks[i - 1]) > 1)
        if fresh or now != selected:
            flush()
            selected = now
            groups += now
        if not now:
            continue
        group.append(t)
        if len(group) % bits:
            continue
        chunk = group[-bits:]
        words += 1
        for c in lines:
            value = 0
            for k, at in enumerate(chunk):
                # Just before the edge: that is when the receiving side looks.
                b = c.at(at - 1)
                value |= b << (k if lsb else bits - 1 - k)
            out[id(c)].append(value)
            row = "MOSI" if c is mosi else "MISO"
            items.append(_item(row, chunk[0] - period / 2, chunk[-1] + period / 2, f"{value:0{(bits + 3) // 4}X}", "data", value=value,
                               note=f"{row} 0x{value:X}, {value}"))
        if len(items) > MAX_ITEMS:
            break
    flush()
    groups = max(1, groups)
    hz = 1e9 / period
    says = f"SPI at {rate_text(hz)}, mode {found}: {_plural(words, 'byte' if bits == 8 else 'word')} in {_plural(groups, 'group')}"
    says += "." if not loose else f", and {loose} loose clock ticks. The word length or the select line may be wrong."
    text = "\n".join(f"{'MOSI' if c is mosi else 'MISO'}: " + " ".join(f"{v:0{(bits + 3) // 4}X}" for v in out[id(c)][:4000]) for c in lines)
    return {"items": items, "says": says, "tone": "warn" if loose else "ok", "text": text, "mode": found, "count": words,
            "good": 0 if not words else 1 - min(1, loose / (words * bits)), "bytes": {("mosi" if c is mosi else "miso"): out[id(c)]
                                                                                     for c in lines}}


# ---------- What is it? ----------

NAMES = {"i2c": "I2C", "spi": "SPI", "uart": "Serial"}


def steady(ch: Channel) -> bool:
    """Whether it is a plain clock or PWM: every period as long as the next."""
    ticks = ch.edges[::2]
    gaps = [b - a for a, b in zip(ticks, ticks[1:])]
    if len(gaps) < 3:
        return False
    mid = statistics.median(gaps)
    return sum(1 for g in gaps if abs(g - mid) < 0.05 * mid) >= 0.95 * len(gaps)


def shorten(wires: list[Channel | None], ns: int, most: int) -> int:
    """Keep at most this many edges of each wire, and the same stretch of time of all of them: data without its clock would
    be read as nonsense. Returns the length that is left."""
    ns = min([ns] + [w.edges[most - 1] for w in wires if w and len(w.edges) >= most])
    for w in wires:
        if w:
            del w.edges[bisect.bisect_right(w.edges, ns):]
    return ns


def after_a_pause(wire: Channel) -> None:
    """Begin where a line has rested for a while, not in the middle of a character, which would be read as a wrong one."""
    gaps = [b - a for a, b in zip(wire.edges, wire.edges[1:])]
    if len(gaps) <= 20:
        return
    usual = statistics.median(gaps)
    cut = next((i for i, g in enumerate(gaps[:len(gaps) // 2]) if g > 12 * usual), None)
    if cut is not None:
        wire.first ^= (cut + 1) & 1
        del wire.edges[:cut + 1]


def run(kind: str, wires: list[Channel | None], ns: int, options: dict | None = None) -> dict:
    """Decode as asked. options: baud, format and invert for serial; swap when channel 1 is the data of I2C or SPI."""
    o = options or {}
    one, two = wires
    empty = {"items": [], "tone": "warn", "text": "", "good": 0}
    if kind == "uart":
        ch = two if o.get("channel") == 1 else one
        if ch is None:
            return {**empty, "says": f"Channel {2 if o.get('channel') == 1 else 1} does not move enough to read."}
        return uart(ch, ns, o.get("baud"), o.get("format"), o.get("invert"))
    if one is None or two is None:
        return {**empty, "says": f"{NAMES[kind]} needs the clock on one channel and the data on the other, and channel "
                                 f"{'1' if one is None else '2'} does not move. Connect both probes, and capture while something is sent."}
    clock, data = (two, one) if o.get("swap") else (one, two)
    if kind == "i2c":
        return i2c(clock, data, ns)
    return spi(clock, ns, mosi=data, mode=o.get("mode"))


def guess(wires: list[Channel | None], ns: int) -> dict | None:
    """What the signals most likely carry: {"kind", "options", "result"}, or None."""
    best, score = None, 0.35
    wires = [w if w and w.rests else None for w in wires]

    def offer(kind: str, options: dict, got: dict, value: float) -> None:
        nonlocal best, score
        if value > score:
            best, score = {"kind": kind, "options": options, "result": got}, value

    one, two = wires
    if one and two and min(len(one.edges), len(two.edges)) >= 2:
        for swap, (clock, data) in ((False, (one, two)), (True, (two, one))):
            if len(clock.edges) < 16:
                continue
            got = i2c(clock, data, ns)
            if got["good"]:
                answered = sum(1 for t in got["transfers"] if t["ack"]) / len(got["transfers"])
                offer("i2c", {"swap": swap}, got, got["good"] * (0.6 + 0.4 * answered))
            if len(clock.edges) >= 32 and len(clock.edges) >= len(data.edges) and _bursts(clock):
                got = spi(clock, ns, mosi=data)
                offer("spi", {"swap": swap}, got, got["good"] * 0.7)
    for i, ch in enumerate(wires):
        if ch and len(ch.edges) >= 4 and not steady(ch):
            got = uart(ch, ns)
            if got.get("count", 0) >= 2:
                # Anything with edges fits some odd speed for a few characters.
                usual = 1.0 if got["baud"] in BAUDS else 0.6 if got["count"] >= 12 else 0.2
                offer("uart", {"channel": i}, got, got["good"] ** 3 * usual * (0.8 + 0.2 * got["readable"]))
    return best


def _bursts(clk: Channel) -> bool:
    """Whether a clock runs in bursts of whole bytes, as SPI's does and a plain square wave does not."""
    ticks = clk.edges[::2]
    gaps = sorted(b - a for a, b in zip(ticks, ticks[1:]))
    if not gaps:
        return False
    period, runs, run = gaps[len(gaps) // 2], [], 1
    for a, b in zip(ticks, ticks[1:]):
        if b - a > 4 * period:
            runs.append(run)
            run = 1
        else:
            run += 1
    runs.append(run)
    return sum(1 for r in runs if r % 8 == 0) >= 0.8 * len(runs)
