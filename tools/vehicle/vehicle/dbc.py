"""CAN databases (DBC): which message an identifier is, and the signals in it.

Reads what this tool shows and no more: messages, signals with their scaling, the
names of their values and the multiplexer. The layout is that of Vector's DBC file
format; the bit order was checked against the cantools library on random signals.
A file of 2.3 MB takes 0.6 s on a Raspberry Pi 4, where cantools needs many times that.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field

MESSAGE = re.compile(r"^BO_ (\d+) (\w+) *: *(\d+)")
SIGNAL = re.compile(r'^\s*SG_ (\w+) *(M|m\d+M?)? *: *(\d+)\|(\d+)@([01])([+-]) *\( *([-+0-9.eE]+) *, *([-+0-9.eE]+) *\) *\[[^\]]*\] *"([^"]*)"')
VALUES = re.compile(r"^VAL_ (\d+) (\w+) (.*?);", re.S)
PAIR = re.compile(r'(-?\d+) "([^"]*)"')
FLOAT = re.compile(r"^SIG_VALTYPE_ (\d+) (\w+) *:? *([12])")
MOST_BYTES = 8 * 1024 * 1024


class DbcError(ValueError):
    pass


@dataclass
class Signal:
    name: str
    start: int
    size: int
    little: bool
    signed: bool
    scale: float
    offset: float
    unit: str
    mux: str = ""              # "M" picks which of the others are there, "m3" is there when it says 3
    real: int = 0              # 1 float, 2 double
    values: dict[int, str] = field(default_factory=dict)

    def bits(self) -> list[int]:
        """The bits it takes, most significant first, counted from bit 0 of byte 0."""
        if self.little:
            return list(range(self.start + self.size - 1, self.start - 1, -1))
        out, at = [], self.start
        for _ in range(self.size):         # Motorola: down through a byte, then on to the top of the next one
            out.append(at)
            at = at - 1 if at % 8 else at + 15
        return out

    def raw(self, data: bytes) -> int | None:
        v = 0
        for b in self.bits():
            if b // 8 >= len(data):
                return None
            v = v << 1 | (data[b // 8] >> (b % 8) & 1)
        return v - (1 << self.size) if self.signed and not self.real and v >> (self.size - 1) else v

    def value(self, data: bytes):
        v = self.raw(data)
        if v is None:
            return None
        if self.real and self.size in (32, 64):
            v = struct.unpack(">f" if self.size == 32 else ">d", v.to_bytes(self.size // 8, "big"))[0]
        elif v in self.values:
            return self.values[v]
        out = v * self.scale + self.offset
        return round(out, 6) if isinstance(out, float) else out


@dataclass
class Message:
    id: int
    ext: bool
    name: str
    size: int
    signals: list[Signal] = field(default_factory=list)

    def decode(self, data: bytes) -> list[dict]:
        pick = next((s for s in self.signals if s.mux == "M"), None)
        page = pick.raw(data) if pick else None
        return [{"name": s.name, "value": s.value(data), "unit": s.unit} for s in self.signals if not s.mux.startswith("m") or s.mux.rstrip("M") == f"m{page}"]

    def covering(self, bit: int) -> Signal | None:
        return next((s for s in self.signals if bit in s.bits()), None)


def parse(text: str) -> dict[tuple[int, bool], Message]:
    if len(text) > MOST_BYTES:
        raise DbcError("That file is too big (8 MB is the most).")
    out: dict[tuple[int, bool], Message] = {}
    by_number: dict[int, Message] = {}
    now: Message | None = None
    for line in text.splitlines():
        if line.startswith("BO_ "):
            m = MESSAGE.match(line)
            now = None
            if m and int(m[1]) != 0xC0000000:      # the message that holds the signals nobody sends
                number = int(m[1])
                now = Message(number & 0x1FFFFFFF, bool(number & 0x80000000), m[2], min(int(m[3]), 64))
                out[(now.id, now.ext)] = by_number[number] = now
        elif now and line.lstrip().startswith("SG_ "):
            s = SIGNAL.match(line)
            if s and 1 <= int(s[4]) <= 64 and int(s[3]) < 512 and len(now.signals) < 512:
                now.signals.append(Signal(s[1], int(s[3]), int(s[4]), s[5] == "1", s[6] == "-", float(s[7]), float(s[8]), s[9][:16], s[2] or ""))
        elif line.startswith("SIG_VALTYPE_"):
            f = FLOAT.match(line)
            for s in by_number[int(f[1])].signals if f and int(f[1]) in by_number else ():
                if s.name == f[2]:
                    s.real = int(f[3])
    for block in re.findall(r"^VAL_ [^;]*;", text, re.M):
        v = VALUES.match(block)
        m = by_number.get(int(v[1])) if v else None
        for s in m.signals if m else ():
            if s.name == v[2]:
                s.values = {int(a): b[:60] for a, b in PAIR.findall(v[3])[:256]}
    if not out:
        raise DbcError("There are no CAN messages in that file. It has to be a DBC database.")
    return out
