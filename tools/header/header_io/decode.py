"""Decoders for the buses met every day, on a Capture's changes: serial, I2C, SPI, 1-Wire, PWM and servo.

Each takes Channels and the length in ns and returns {"items", "says", "tone", "text"}. An item is
{"row", "t0", "t1", "text", "kind"}, kind one of data, addr, mark, note or bad. guess() tries them all and says what
the wires most likely carry.
"""

from __future__ import annotations

import bisect
import statistics

from .capture import Capture, Channel, measure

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


# ---------- 1-Wire ----------

ROM = {0x33: "Read ROM", 0x55: "Match ROM", 0xCC: "Skip ROM", 0xF0: "Search ROM", 0xEC: "Alarm search"}
WORK = {0x44: "Convert temperature", 0xBE: "Read scratchpad", 0x4E: "Write scratchpad", 0x48: "Copy scratchpad",
        0xB8: "Recall EEPROM", 0xB4: "Read power supply"}


def crc8(data: bytes | list[int]) -> int:
    crc = 0
    for byte in data:
        for i in range(8):
            mix = (crc ^ byte >> i) & 1
            crc = crc >> 1 ^ (0x8C if mix else 0)
    return crc


def onewire(ch: Channel, ns: int) -> dict:
    items, bits, resets, answered, said = [], [], 0, 0, []
    stage, searching, rom, scratch = "", [], [], []
    lows = [(a, b) for i, (a, b) in enumerate(zip(ch.edges, ch.edges[1:])) if (ch.first ^ (i & 1)) == 1]
    skip, known = False, 0
    for n, (a, b) in enumerate(lows):
        width = b - a
        if width >= 400_000:
            resets += 1
            nxt = lows[n + 1] if n + 1 < len(lows) else None
            here = nxt is not None and nxt[0] - b < 80_000 and 50_000 <= nxt[1] - nxt[0] <= 300_000
            items.append(_item("1-Wire", a, b, "Reset", "mark", note=f"Reset, {time_text(width)}"))
            if here:
                answered += 1
                items.append(_item("1-Wire", nxt[0], nxt[1], "Present", "note", note="A device says it is there"))
            else:
                items.append(_item("1-Wire", b, b + 100_000, "Nobody", "bad", note="No device answered the reset"))
            skip, bits, stage, searching, rom, scratch = here, [], "rom", [], [], []
            continue
        if skip:
            skip = False
            continue
        if width > 200_000 or not stage:
            continue
        bits.append((a, 1 if width < 30_000 else 0, b))
        if stage == "search":
            searching.append(bits.pop()[1])
            if len(searching) % 3 == 0 and len(searching) == 192:
                code = [sum(searching[(k * 8 + i) * 3 + 2] << i for i in range(8)) for k in range(8)]
                said.append("Found " + rom_text(code))
                items.append(_item("1-Wire", a, b, rom_text(code), "addr", note="Found by the search"))
                stage = "work"
            continue
        if len(bits) < 8:
            continue
        value = sum(x[1] << i for i, x in enumerate(bits))
        t0, t1 = bits[0][0], max(bits[-1][2], bits[-1][0] + 60_000)
        bits = []
        text, kind, note = f"{value:02X}", "data", f"0x{value:02X}, {value}"
        if stage == "rom":
            if value in ROM:
                text, kind = ROM[value], "addr"
                said.append(text)
                known += 1
            stage = {0xCC: "work", 0x33: "code", 0x55: "code", 0xF0: "search", 0xEC: "search"}.get(value, "work")
        elif stage == "code":
            rom.append(value)
            if len(rom) == 8:
                note = rom_text(rom) + ("" if crc8(rom[:7]) == rom[7] else ", wrong check byte")
                said.append(rom_text(rom))
                stage = "work"
        elif stage == "work":
            if value in WORK:
                text, kind = WORK[value], "addr"
                said.append(text)
            stage = "scratch" if value == 0xBE else "data"
        elif stage == "scratch":
            scratch.append(value)
            if len(scratch) == 9:
                if crc8(scratch[:8]) == scratch[8]:
                    raw = int.from_bytes(bytes(scratch[:2]), "little", signed=True)
                    note = f"{raw / 16:g} \u00b0C if this is a DS18B20"
                    said.append(f"{raw / 16:g} \u00b0C")
                    items.append(_item("1-Wire", t1, t1 + 200_000, f"{raw / 16:g} \u00b0C", "note", note=note))
                else:
                    kind, note = "bad", "The check byte is wrong"
                stage = "data"
        items.append(_item("1-Wire", t0, t1, text, kind, value=value, note=note))
        if len(items) > MAX_ITEMS:
            break
    items.sort(key=lambda x: x["t0"])
    if not resets:
        return {"items": [], "tone": "warn", "text": "", "good": 0, "count": 0, "says": "No 1-Wire reset was found on this line."}
    says = f"1-Wire: {_plural(resets, 'reset')}, " + ("each answered by a device." if answered == resets else
                                                      "and no device answered." if not answered else f"{answered} answered.")
    return {"items": items, "says": says, "tone": "ok" if answered else "warn", "text": "\n".join(said[:2000]), "count": resets,
            "good": known / resets}


def rom_text(code: list[int]) -> str:
    return f"{code[0]:02x}-" + "".join(f"{b:02x}" for b in reversed(code[1:7]))


# ---------- PWM and servo ----------

def pwm(ch: Channel, ns: int, servo: bool = False) -> dict:
    m = measure(ch.first, ch.edges, ns)
    if m["hz"] is None:
        return {"items": [], "tone": "warn", "text": "", "good": 0, "says": "This line has no repeating pulses."}
    start = 0 if ch.first == 0 else 1
    items = []
    ups, downs = ch.edges[start::2], ch.edges[start + 1::2]
    for i, (a, b) in enumerate(zip(ups, downs)):
        if len(items) > MAX_ITEMS:
            break
        end = ups[i + 1] if i + 1 < len(ups) else None
        if servo:
            us = (b - a) / 1000
            fine = 400 <= us <= 2600
            items.append(_item("Position", a, b, f"{us:.0f} \u00b5s", "data" if fine else "bad", value=round(us),
                               note=f"{us:.0f} \u00b5s, {(us - 1500) / 1000 * 90:+.0f}\u00b0 from the middle"))
        elif end:
            items.append(_item("Duty", a, end, f"{100 * (b - a) / (end - a):.1f}%", "data",
                               note=f"High {time_text(b - a)} of {time_text(end - a)}"))
    if servo:
        widths = [x["value"] for x in items]
        spread = f"{min(widths)} to {max(widths)}" if max(widths) - min(widths) > 5 else f"{statistics.fmean(widths):.0f}"
        says = f"Servo pulses of {spread} \u00b5s, {m['hz']:.3g} times a second."
        return {"items": items, "says": says, "tone": "ok", "text": "\n".join(str(w) for w in widths[:4000]), "good": 1,
                "count": len(items)}
    says = f"{rate_text(m['hz'])}, high {m['duty']:.1f} % of the time." if m["duty"] is not None else f"{rate_text(m['hz'])}."
    if not m["steady"]:
        says += f" The period moves by {time_text(m['jitter_ns'])}."
    return {"items": items, "says": says, "tone": "ok", "text": says, "good": 1 if m["steady"] else 0.4, "count": len(items)}


# ---------- Which one is it ----------

NAMES = {"uart": "Serial (UART)", "i2c": "I2C", "spi": "SPI", "onewire": "1-Wire", "servo": "Servo", "pwm": "PWM"}


def run(cap: Capture, name: str, lines: dict, options: dict | None = None) -> dict:
    """One decoder on a capture. lines maps its inputs to channel numbers."""
    o = options or {}
    pick = {k: cap.channels[v] for k, v in lines.items() if v is not None}
    if name == "uart":
        out = uart(pick["rx"], cap.ns, o.get("baud"), o.get("format"), o.get("invert"))
    elif name == "i2c":
        out = i2c(pick["scl"], pick["sda"], cap.ns)
    elif name == "spi":
        out = spi(pick["clk"], cap.ns, pick.get("mosi"), pick.get("miso"), pick.get("cs"), o.get("mode"), o.get("bits") or 8,
                  bool(o.get("lsb")))
    elif name == "onewire":
        out = onewire(pick["data"], cap.ns)
    elif name in ("pwm", "servo"):
        out = pwm(pick["data"], cap.ns, name == "servo")
    else:
        raise KeyError(name)
    if cap.missed and out["tone"] == "warn" and cap.source == "pins":
        out["says"] += " Edges were missed in this capture. Take it again with Fast Burst."
    return {**out, "decoder": name, "name": NAMES[name], "lines": lines, "options": o, "channels": sorted(
        {v for v in lines.values() if v is not None})}


def guess(cap: Capture) -> list[dict]:
    """What the wires most likely carry, best first: [{"decoder", "lines", "options", "says", "score"}]."""
    busy = [i for i, c in enumerate(cap.channels) if len(c.edges) >= 4]
    if not busy:
        return []
    out = []

    def add(name: str, lines: dict, score: float, got: dict, options: dict | None = None) -> None:
        if score > 0.35:
            out.append({"decoder": name, "name": NAMES[name], "lines": lines, "options": options or {}, "says": got["says"],
                        "score": round(score, 2)})

    for a in busy:
        for b in busy:
            if a != b and len(cap.channels[a].edges) >= 16:
                got = i2c(cap.channels[a], cap.channels[b], cap.ns)
                if got["good"]:
                    answered = sum(1 for t in got["transfers"] if t["ack"]) / len(got["transfers"])
                    add("i2c", {"scl": a, "sda": b}, got["good"] * (0.6 + 0.4 * answered), got)
    if not out or out[0]["score"] < 0.7:
        # The clock moves the most. A line that falls once around the whole burst is the select.
        clock = max(busy, key=lambda i: len(cap.channels[i].edges))
        others = [i for i in range(len(cap.channels)) if i != clock]
        selects = [i for i in others if 1 <= len(cap.channels[i].edges) <= len(cap.channels[clock].edges) / 8
                   and idle_level(cap.channels[i], cap.ns) == 1]
        if len(cap.channels[clock].edges) >= 32 and len(others) >= 1:
            select = next((i for i in selects if _frames_clock(cap.channels[i], cap.channels[clock])), None)
            data = [i for i in others if i != select and i in busy][:2]
            if data and (select is not None or len(data) == 2 or _bursts(cap.channels[clock])):
                lines = {"clk": clock, "mosi": data[0], "miso": data[1] if len(data) > 1 else None, "cs": select}
                got = spi(cap.channels[clock], cap.ns, cap.channels[data[0]],
                          cap.channels[data[1]] if len(data) > 1 else None, cap.channels[select] if select is not None else None)
                add("spi", lines, got["good"] * (0.95 if select is not None else 0.7), got)
    taken = {i for g in out if g["score"] > 0.7 for i in g["lines"].values()}
    for i in busy:
        if i in taken:
            continue
        ch = cap.channels[i]
        got = onewire(ch, cap.ns)
        if got["count"]:
            add("onewire", {"data": i}, 0.95 * got["good"], got)
        m = measure(ch.first, ch.edges, cap.ns)
        is_servo = m["hz"] is not None and 30 <= m["hz"] <= 400 and 400_000 <= (m["high_ns"] or 0) <= 2_600_000
        if (m["steady"] and m["hz"] and len(ch.edges) >= 6) or (is_servo and len(ch.edges) <= 6):
            got = pwm(ch, cap.ns, is_servo)
            add("servo" if is_servo else "pwm", {"data": i}, 0.92 if m["steady"] else 0.7, got)
            continue
        got = uart(ch, cap.ns)
        if got.get("count", 0) >= 2:
            standard = 1.0 if got["baud"] in BAUDS else 0.7
            add("uart", {"rx": i}, got["good"] ** 3 * standard * (0.8 + 0.2 * got["readable"]), got)
        elif m["hz"]:
            add("pwm", {"data": i}, 0.4, pwm(ch, cap.ns))
    out.sort(key=lambda g: -g["score"])
    # One answer for each wire: the best stands.
    used, best = set(), []
    for g in out:
        wires = {v for v in g["lines"].values() if v is not None}
        if not wires & used:
            best.append(g)
            used |= wires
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


def _frames_clock(cs: Channel, clk: Channel) -> bool:
    """Whether the clock runs only while this line is low."""
    low = sum(1 for t in clk.edges[:2000] if cs.at(t) == 0)
    return low >= 0.95 * min(2000, len(clk.edges))
