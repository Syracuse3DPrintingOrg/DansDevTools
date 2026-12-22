"""Infrared protocols: from times on a wire to a protocol, an address and a command, and back.

A signal is a dictionary, the same in the store, the files and the page:

    {"protocol": "NEC", "address": 4, "command": 8}
    {"protocol": "raw", "frequency": 38000, "data": [mark, space, mark, ...]}   µs, beginning and ending with a mark

Times come from two sources each: the Linux kernel's decoders (drivers/media/rc/ir-*-decoder.c) and the protocol
notes in Arduino-IRremote (MIT) or Flipper Zero's firmware, with San Bergmans' knowledge base (sbprojects.net) behind
all of them. Where they differ by a few µs it does not matter: a receiver module stretches or shortens every mark by up
to five periods of the carrier anyway (Vishay TSOP382, figure 1), which is measured here and taken out before anything
is compared. Addresses and commands are counted as Flipper Zero does, so that its files mean the same here.
"""

from __future__ import annotations

SPLIT = 6000            # µs of silence that ends a frame: longer than any header's space
LONGEST = 1_500_000     # µs in one raw signal
MOST = 1024             # times in one raw signal, as many as a Flipper file allows

# Pulse distance: header mark and space, bit mark, the space of a 0 and of a 1, bits, period of a repeat, least first.
DISTANCE = {
    "NEC": (9000, 4500, 562, 562, 1687, 32, 110_000),
    "NEC42": (9000, 4500, 562, 562, 1687, 42, 110_000),
    "Samsung32": (4500, 4500, 550, 550, 1650, 32, 108_000),
    "Kaseikyo": (3456, 1728, 432, 432, 1296, 48, 130_000),
    "JVC": (8400, 4200, 525, 525, 1575, 16, 60_000),
    "RCA": (4000, 4000, 500, 1000, 2000, 24, 64_000),
}
CARRIER = {"SIRC": 40000, "SIRC15": 40000, "SIRC20": 40000, "RC5": 36000, "RC5X": 36000, "RC6": 36000, "Kaseikyo": 37000}
SIRC = {12: "SIRC", 15: "SIRC15", 20: "SIRC20"}
# How a person knows them, the largest address and command, and the width to print them in.
PROTOCOLS = {
    "NEC": ("NEC", 0xFF, 0xFF), "NECext": ("NEC, extended", 0xFFFF, 0xFFFF), "NEC42": ("NEC, 42 bits", 0x1FFF, 0xFF),
    "NEC42ext": ("NEC, 42 bits, extended", 0x3FFFFFF, 0xFFFF), "Samsung32": ("Samsung", 0xFF, 0xFF),
    "SIRC": ("Sony, 12 bits", 0x1F, 0x7F), "SIRC15": ("Sony, 15 bits", 0xFF, 0x7F), "SIRC20": ("Sony, 20 bits", 0x1FFF, 0x7F),
    "RC5": ("RC5", 0x1F, 0x3F), "RC5X": ("RC5, extended", 0x1F, 0x3F), "RC6": ("RC6", 0xFF, 0xFF),
    "Kaseikyo": ("Panasonic (Kaseikyo)", 0x3FFFFFF, 0x3FF), "JVC": ("JVC", 0xFF, 0xFF), "RCA": ("RCA", 0xF, 0xFF),
    "Denon": ("Denon", 0x1F, 0xFF), "Sharp": ("Sharp", 0x1F, 0xFF)}
VENDORS = {0x2002: "Panasonic", 0x3254: "Denon", 0x5AAA: "Sharp", 0x0103: "JVC", 0x23CB: "Mitsubishi", 0x6314: "Fujitsu"}


class CodeError(ValueError):
    """A sentence for the screen."""


def check(s) -> dict:
    """A signal that can be stored and sent, or CodeError."""
    if not isinstance(s, dict):
        raise CodeError("That is not a signal.")
    if s.get("protocol") == "raw":
        data, hz = s.get("data"), s.get("frequency", 38000)
        if isinstance(hz, bool) or not isinstance(hz, int) or not 20000 <= hz <= 60000:
            raise CodeError("The carrier goes from 20 to 60 kHz here.")
        if not isinstance(data, list) or not 1 <= len(data) <= MOST or not all(type(x) is int and 1 <= x <= 500_000 for x in data):
            raise CodeError(f"A raw signal has 1 to {MOST} times, each of them up to half a second.")
        if sum(data) > LONGEST:
            raise CodeError("That signal is too long. A second and a half is the most.")
        return {"protocol": "raw", "frequency": hz, "data": data if len(data) % 2 else data[:-1]}
    if s.get("protocol") not in PROTOCOLS:
        raise CodeError("This tool does not know that protocol.")
    _, top_a, top_c = PROTOCOLS[s["protocol"]]
    for key, top in (("address", top_a), ("command", top_c)):
        v = s.get(key)
        if type(v) is not int or not 0 <= v <= top:
            raise CodeError(f"The {key} of {PROTOCOLS[s['protocol']][0]} goes from 0 to {top:X} (hex).")
    return {"protocol": s["protocol"], "address": s["address"], "command": s["command"]}


def same(a: dict, b: dict) -> bool:
    """Whether two signals are the same key."""
    if a["protocol"] != b["protocol"]:
        return False
    if a["protocol"] != "raw":
        return (a["address"], a["command"]) == (b["address"], b["command"])
    return alike(a["data"], b["data"])


def alike(a: list[int], b: list[int]) -> bool:
    """Whether two raw captures say the same, give or take what a receiver and a weak battery do."""
    return len(a) == len(b) and all(abs(x - y) <= max(220, 0.25 * max(x, y)) for x, y in zip(a, b))


def words(s: dict) -> dict:
    """{"protocol", "address", "command", "line"} for the screen."""
    if s["protocol"] == "raw":
        return {"protocol": "Not a known protocol", "address": "", "command": "", "line": f"Raw, {len(s['data'])} times, {sum(s['data']) / 1000:.0f} ms"}
    name, top_a, top_c = PROTOCOLS[s["protocol"]]
    if s["protocol"] == "Kaseikyo":
        name = VENDORS.get(s["address"] >> 8 & 0xFFFF, "Kaseikyo") + (" (Kaseikyo)" if s["address"] >> 8 & 0xFFFF in VENDORS else "")
    a, c = f"{s['address']:0{len(f'{top_a:X}')}X}", f"{s['command']:0{len(f'{top_c:X}')}X}"
    return {"protocol": name, "address": a, "command": c, "line": f"{name}, address {a}, command {c}"}


# ---------- Bits ----------

def _bits(value: int, n: int) -> list[int]:
    return [value >> i & 1 for i in range(n)]            # the lowest first, as all of these but RC5 and RC6 send them


def _value(bits: list[int]) -> int:
    return sum(b << i for i, b in enumerate(bits))


def _msb(bits: list[int]) -> int:
    return _value(bits[::-1])


def _kaseikyo_bits(address: int, command: int) -> list[int]:
    vendor, g1, g2, ident = address >> 8 & 0xFFFF, address >> 4 & 15, address & 15, address >> 24 & 3
    parity = (vendor & 0xFF) ^ (vendor >> 8)
    d2 = (parity & 15) ^ (parity >> 4) | g1 << 4
    d3, d4 = g2 | (command & 15) << 4, ident << 6 | command >> 4
    return _bits(vendor, 16) + _bits(d2, 8) + _bits(d3, 8) + _bits(d4, 8) + _bits(d2 ^ d3 ^ d4, 8)


def bits_of(s: dict) -> list[int]:
    """The bits of a protocol with a header, in the order they are sent."""
    p, a, c = s["protocol"], s["address"], s["command"]
    if p == "NEC":
        return _bits(a, 8) + _bits(~a, 8) + _bits(c, 8) + _bits(~c, 8)
    if p == "NECext":
        return _bits(a, 16) + _bits(c, 16)
    if p == "NEC42":
        return _bits(a, 13) + _bits(~a, 13) + _bits(c, 8) + _bits(~c, 8)
    if p == "NEC42ext":
        return _bits(a, 26) + _bits(c, 16)
    if p == "Samsung32":
        return _bits(a, 8) * 2 + _bits(c, 8) + _bits(~c, 8)
    if p == "JVC":
        return _bits(a, 8) + _bits(c, 8)
    if p == "RCA":
        return _bits(a, 4) + _bits(c, 8) + _bits(~a, 4) + _bits(~c, 8)
    if p == "Kaseikyo":
        return _kaseikyo_bits(a, c)
    if p in SIRC.values():
        return _bits(c, 7) + _bits(a, {"SIRC": 5, "SIRC15": 8, "SIRC20": 13}[p])
    if p in ("Denon", "Sharp"):
        return _bits(a, 5) + _bits(c, 8) + ([0, 0] if p == "Denon" else [0, 1])
    raise CodeError("This tool does not know that protocol.")


def _read(name: str, bits: list[int]) -> dict | None:
    """The other way: what the bits of a protocol with a header mean, or None when they cannot be its own."""
    d = [_value(bits[i:i + 8]) for i in range(0, len(bits), 8)]
    if name == "NEC":
        if d[0] ^ d[1] == 0xFF and d[2] ^ d[3] == 0xFF:
            return {"protocol": "NEC", "address": d[0], "command": d[2]}
        return {"protocol": "NECext", "address": d[0] | d[1] << 8, "command": d[2] | d[3] << 8}
    if name == "NEC42":
        a, not_a, c, not_c = _value(bits[:13]), _value(bits[13:26]), _value(bits[26:34]), _value(bits[34:])
        if a ^ not_a == 0x1FFF and c ^ not_c == 0xFF:
            return {"protocol": "NEC42", "address": a, "command": c}
        return {"protocol": "NEC42ext", "address": a | not_a << 13, "command": c | not_c << 8}
    if name == "Samsung32":
        return {"protocol": name, "address": d[0], "command": d[2]} if d[0] == d[1] and d[2] ^ d[3] == 0xFF else None
    if name == "JVC":
        return {"protocol": name, "address": d[0], "command": d[1]}
    if name == "RCA":
        a, c, not_a, not_c = _value(bits[:4]), _value(bits[4:12]), _value(bits[12:16]), _value(bits[16:])
        return {"protocol": name, "address": a, "command": c} if a ^ not_a == 15 and c ^ not_c == 0xFF else None
    if name == "Kaseikyo":
        s = {"protocol": name, "address": d[4] >> 6 << 24 | d[1] << 16 | d[0] << 8 | d[2] >> 4 << 4 | d[3] & 15,
             "command": d[3] >> 4 | (d[4] & 0x3F) << 4}
        return s if _kaseikyo_bits(s["address"], s["command"]) == bits else None
    return None


# ---------- From times to a signal ----------

class Match:
    """What a frame turned out to be, and how well its times fit: off is the typical miss in µs."""

    def __init__(self, signal: dict | None, nominal: list[int], frame: list[int], excess: float, repeat: bool = False, toggle: int | None = None) -> None:
        self.signal, self.repeat, self.toggle, self.excess = signal, repeat, toggle, round(excess)
        scale = sum(frame) / max(1, sum(nominal))
        misses = sorted(abs(got - (excess if i % 2 == 0 else -excess) - want * scale) for i, (got, want) in enumerate(zip(frame, nominal)))
        self.off = round(misses[len(misses) * 3 // 4]) if misses else 0


def _excess(marks: list[int], nominal: int) -> float | None:
    """How much longer the marks came than they were sent, or None when no receiver does that."""
    e = sorted(marks)[len(marks) // 2] - nominal
    return e if -0.42 * nominal - 40 <= e <= 0.5 * nominal + 40 else None


def _distance(name: str, f: list[int]) -> Match | None:
    head_m, head_s, mark, zero, one, n, _ = DISTANCE[name]
    if len(f) != 2 * n + 3:
        return None
    e = _excess(f[2::2], mark)
    if e is None or not near(f[0] - e, head_m, 0.16) or not near(f[1] + e, head_s, 0.16):
        return None
    bits, middle, nominal = [], (zero + one) / 2, [head_m, head_s]
    for i in range(n):
        space = f[2 * i + 3] + e
        bit = int(space > middle)
        if not near(space, one if bit else zero, 0.35) or not near(f[2 * i + 2] - e, mark, 0.45):
            return None
        bits.append(bit)
        nominal += [mark, one if bit else zero]
    s = _read(name, bits)
    return Match(s, nominal + [mark], f, e) if s else None


def _sirc(f: list[int]) -> Match | None:
    n = (len(f) - 1) // 2
    if n not in SIRC or len(f) % 2 == 0:
        return None
    e = 600 - sorted(f[1::2])[n // 2]                        # the spaces are all alike: what they lack the marks have
    if abs(e) > 260 or not near(f[0] - e, 2400, 0.18):
        return None
    bits, nominal = [], [2400]
    for i in range(n):
        mark = f[2 * i + 2] - e
        bit = int(mark > 900)
        if not near(mark, 1200 if bit else 600, 0.3) or not near(f[2 * i + 1] + e, 600, 0.4):
            return None
        bits.append(bit)
        nominal += [600, 1200 if bit else 600]
    return Match({"protocol": SIRC[n], "address": _value(bits[7:]), "command": _value(bits[:7])}, nominal, f, e)


def _halves(f: list[int], unit: int, most: int) -> tuple[list[int], list[int], int] | None:
    """Two-phase code as its half bits, 1 for a mark: the excess that fits best is found by trying."""
    best = None
    for e in (0, 60, -60, 120, -120, 170):
        out, nominal, miss = [], [], 0.0
        for i, d in enumerate(f):
            units = (d - (e if i % 2 == 0 else -e)) / unit
            k = round(units)
            if not 1 <= k <= most or abs(units - k) > 0.36:
                break
            miss += abs(units - k)
            out += [1 - i % 2] * k
            nominal.append(k * unit)
        else:
            if best is None or miss < best[0]:
                best = (miss, out, nominal, e)
    return best[1:] if best else None


def _rc5(f: list[int]) -> Match | None:
    got = _halves(f, 889, 2) if 11 <= len(f) <= 27 else None
    if not got:
        return None
    half, nominal, e = [0] + got[0], got[1], got[2]        # a 1 begins with a space, which nobody sees at the start
    if len(half) == 27:
        half.append(0)
    if len(half) != 28 or any(half[i] == half[i + 1] for i in range(0, 28, 2)):
        return None
    bits = [half[i + 1] for i in range(0, 28, 2)]
    if not bits[0]:
        return None
    s = {"protocol": "RC5" if bits[1] else "RC5X", "address": _msb(bits[3:8]), "command": _msb(bits[8:])}
    return Match(s, nominal, f, e, toggle=bits[2])


def _rc6(f: list[int]) -> Match | None:
    if len(f) < 15 or not near(f[0], 2666, 0.16) or not near(f[1], 889, 0.35):
        return None
    got = _halves(f[2:], 444, 3)
    if not got:
        return None
    half, nominal, e = got[0], got[1], got[2]
    if len(half) == 43:
        half.append(0)
    if len(half) != 44:
        return None
    pairs = [(half[0], half[1]), *[(half[i], half[i + 1]) for i in (2, 4, 6)], (half[8], half[10]), *[(half[i], half[i + 1]) for i in range(12, 44, 2)]]
    if half[8] != half[9] or half[10] != half[11] or any(a == b for a, b in pairs):
        return None
    bits = [a for a, _ in pairs]                           # a 1 is a mark and then a space, the other way than in RC5
    if bits[0] != 1 or any(bits[1:4]):
        return None
    return Match({"protocol": "RC6", "address": _msb(bits[5:13]), "command": _msb(bits[13:])}, [2666, 889] + nominal, f, e, toggle=bits[4])


def _denon(f: list[int]) -> Match | None:
    """No header, short marks. Every frame comes a second time with its last ten bits turned over."""
    if len(f) != 31:
        return None
    e = _excess(f[::2], 280)
    if e is None:
        return None
    bits, nominal = [], []
    for i in range(15):
        space = f[2 * i + 1] + e
        bit = int(space > 1240)
        if not (1400 <= space <= 2150 if bit else 520 <= space <= 1080):
            return None
        bits.append(bit)
        nominal += [280, 1780 if bit else 750]
    end = bits[13:]
    turned = end[0] == 1                                     # 0 0 is Denon, 0 1 is Sharp, and these turned over
    if turned:
        bits = bits[:5] + [1 - b for b in bits[5:]]
    s = {"protocol": "Sharp" if bits[14] else "Denon", "address": _value(bits[:5]), "command": _value(bits[5:13])}
    return Match(s, nominal + [280], f, e, repeat=turned)


def _short(f: list[int], last: dict | None) -> Match | None:
    """Frames that only say: the same again."""
    if len(f) == 3 and near(f[0], 9000, 0.16) and near(f[1], 2250, 0.25):
        return Match(None, [9000, 2250, 562], f, f[2] - 562, repeat=True)
    if last and last["protocol"] == "JVC" and len(f) == 33:
        full = [8400, 4200] + f
        m = _distance("JVC", full)
        if m:
            m.repeat = True
            return m
    if len(f) == 5 and near(f[0], 4500, 0.16) and near(f[1], 4500, 0.16):
        return Match(None, [4500, 4500, 550, 1650, 550], f, f[2] - 550, repeat=True)
    return None


def near(got: float, want: float, part: float) -> bool:
    return abs(got - want) <= want * part


def decode(frame: list[int], last: dict | None = None) -> Match | None:
    """What one frame is. last is the signal before it in the same press, which short repeats need."""
    if len(frame) < 3 or len(frame) % 2 == 0:
        return None
    short = _short(frame, last)
    if short:
        return short
    for name in ("NEC", "Samsung32", "Kaseikyo", "JVC", "NEC42", "RCA"):
        m = _distance(name, frame)
        if m:
            return m
    return _sirc(frame) or _rc6(frame) or _rc5(frame) or _denon(frame)


def split(times: list[int]) -> list[tuple[list[int], int]]:
    """A press, mark first, as [(frame, the silence after it)]."""
    out, frame = [], []
    for i, d in enumerate(times):
        if i % 2 and d >= SPLIT:
            if frame:
                out.append((frame, d))
            frame = []
        else:
            frame.append(d)
    if frame:
        out.append((frame if len(frame) % 2 else frame[:-1], 0))
    return [(f, g) for f, g in out if f]


def despike(times: list[int]) -> tuple[list[int], int]:
    """Without the flickers of a few µs that lamps and long wires add, and how many there were."""
    out, spikes = list(times), 0
    i = 0
    while i < len(out):
        if out[i] < 90 and len(out) > 2:
            spikes += 1
            if i == 0:
                out = out[2:]
            elif i == len(out) - 1:
                out = out[:-2]
                break
            else:
                out[i - 1:i + 2] = [out[i - 1] + out[i] + out[i + 1]]
                i = max(0, i - 1)
        else:
            i += 1
    return out, spikes


def understand(times: list[int]) -> dict:
    """One press of a key, from the first mark to the last: {"signal", "repeats", "frames", "off", "excess", "spikes",
    "quality", "says"}."""
    times, spikes = despike(times)
    frames = split(times)
    signal, matches, repeats, unknown = None, [], 0, 0
    for f, _ in frames:
        m = decode(f, signal)
        if not m or signal and m.signal and not same(m.signal, signal):
            unknown += 1
            continue
        if signal is None:
            if m.signal is None:
                continue                                     # the first frame was missed: only "again" was heard
            signal = m.signal
        else:
            repeats += 1
        matches.append(m)
    if signal is None and frames:
        signal = raw(frames)
        repeats = max(0, len(frames) // max(1, len(split(signal["data"]))) - 1)
    off = max((m.off for m in matches), default=None)
    if signal is None or not frames or signal["protocol"] == "raw" and (len(signal["data"]) < 5 or sorted(signal["data"][::2])[len(signal["data"]) // 4] < 170):
        # No remote's marks are shorter than six periods of the carrier: a receiver would not see them.
        quality, says = "none", "Only flickers. That is most often a lamp, the sun or a loose wire."
        signal = None
    elif signal["protocol"] == "raw":
        quality, says = ("fair", "Not a protocol this tool knows. It can be learned and sent as it is.") if spikes < 4 else ("poor", "Not a clear signal. Hold the remote closer and press again.")
    elif unknown or spikes > 3 or off > 130:
        quality, says = "poor", "It can be read, but only just. Hold the remote closer, or try new batteries."
    elif off > 70 or spikes:
        quality, says = "fair", "Good enough."
    else:
        quality, says = "good", "Clean."
    return {"signal": signal, "repeats": repeats, "frames": len(frames), "off": off, "spikes": spikes, "quality": quality, "says": says,
            "whole": unknown == 0, "excess": matches[0].excess if matches else None, "toggle": matches[0].toggle if matches else None}


def raw(frames: list[tuple[list[int], int]]) -> dict:
    """The part of a press that repeats, as a raw signal: often one frame, for air conditioners two or three."""
    period = 1
    while period < len(frames) and not all(alike(frames[i][0], frames[i % period][0]) for i in range(period, len(frames) - (len(frames) > period + 1))):
        period += 1
    data: list[int] = []
    for i, (f, gap) in enumerate(frames[:period]):
        data += f
        if i < period - 1:
            data.append(min(gap, 500_000))
    return {"protocol": "raw", "frequency": 38000, "data": [max(1, min(500_000, round(x))) for x in data[:MOST - 1 if len(data) > MOST else MOST]]}


# ---------- From a signal to times ----------

def frame_of(s: dict, toggle: int = 0) -> list[int]:
    """One frame of a protocol, mark first and mark last."""
    p = s["protocol"]
    if p in ("RC5", "RC5X"):
        bits = [1, int(p == "RC5"), toggle & 1, *_bits(s["address"], 5)[::-1], *_bits(s["command"], 6)[::-1]]
        return _joined([(1 - b, b) for b in bits], 889)
    if p == "RC6":
        bits = [1, 0, 0, 0, *_bits(s["address"], 8)[::-1], *_bits(s["command"], 8)[::-1]]
        pairs = [(b, 1 - b) for b in bits]
        t = toggle & 1
        pairs[4:4] = [(t, t), (1 - t, 1 - t)]
        return [2666, 889] + _joined(pairs, 444)
    bits = bits_of(s)
    if p in SIRC.values():
        out = [2400]
        for b in bits:
            out += [600, 1200 if b else 600]
        return out
    if p in ("Denon", "Sharp"):
        out = []
        for b in bits:
            out += [264, 1846 if b else 791]
        return out + [264]
    head_m, head_s, mark, zero, one, *_ = DISTANCE[{"NECext": "NEC", "NEC42ext": "NEC42"}.get(p, p)]
    out = [head_m, head_s]
    for b in bits:
        out += [mark, one if b else zero]
    return out + [mark]


def _joined(pairs: list[tuple[int, int]], unit: int) -> list[int]:
    levels = [x for pair in pairs for x in pair]
    while levels and not levels[0]:
        levels.pop(0)
    while levels and not levels[-1]:
        levels.pop()
    out, last = [], None
    for x in levels:
        if x == last:
            out[-1] += unit
        else:
            out.append(unit)
            last = x
    return out


def carrier(s: dict) -> int:
    return s["frequency"] if s["protocol"] == "raw" else CARRIER.get(s["protocol"], 38000)


def press(s: dict, toggle: int = 0):
    """The frames of a key held down, without end: (times, the silence after them, whether the press may end here)."""
    p = s["protocol"]
    if p == "raw":
        while True:
            yield s["data"], 45_000, True
    first = frame_of(s, toggle)
    if p in ("Denon", "Sharp"):
        bits = bits_of(s)
        other = []
        for b in bits[:5] + [1 - b for b in bits[5:]]:
            other += [264, 1846 if b else 791]
        other.append(264)
        while True:
            yield first, 45_000, False
            yield other, 45_000, True
    if p in SIRC.values():
        n = 0
        while True:
            n += 1
            yield first, max(10_000, 45_000 - sum(first)), n >= 3          # a Sony set wants to hear it three times
    if p in ("RC5", "RC5X", "RC6"):
        while True:
            yield first, (114_000 if p != "RC6" else 107_000) - sum(first), True
    period = DISTANCE[{"NECext": "NEC", "NEC42ext": "NEC42"}.get(p, p)][6]
    yield first, period - sum(first) if p != "JVC" else 21_000, True
    again = [9000, 2250, 562] if p.startswith("NEC") else first[2:] if p == "JVC" else first
    while True:
        yield again, period - sum(again) if p != "JVC" else 21_000, True


def once(s: dict, frames: int | None = None) -> list[int]:
    """One short press as one list of times, with the silences between its frames in it."""
    out: list[int] = []
    for i, (times, gap, may_end) in enumerate(press(s)):
        out += times
        if may_end and (frames is None or i + 1 >= frames):
            return out
        out.append(gap)
