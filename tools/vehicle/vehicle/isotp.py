"""Questions to a car's control units over CAN, and their answers put back together (ISO-TP, ISO 15765-2).

The kernel can do this too (CAN_ISOTP), one socket for each unit. It is done here
because one question goes to every unit at once and up to eight answer together,
each in several frames, on 11 or on 29 bit identifiers, and because the fake car
in the tests has no kernel. The port hears only the identifiers that can be an
answer, and the thread that waits for them is the one that sends the flow
control, so it goes out as soon as the first frame lands.

Identifiers and times: ISO 15765-4:2005, tables 3, 5 and 6, and SAE J1979 table 5
(both are in the public record as part of 40 CFR 86.1806).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

FUNCTIONAL, FUNCTIONAL_EXT = 0x7DF, 0x18DB33F1
P2, P2_MORE = 0.050, 5.0          # the first answer, and the next after "response pending"
MARGIN = 0.060                    # USB, and a Python process that shares its processor
GAP = 0.025                       # from one question to the next: never faster than a scan tool
NEXT_FRAME = 0.250                # N_Cr is 150 ms
MOST = 4095                       # what a first frame can announce
PAD = 0x00


@dataclass(frozen=True)
class Unit:
    """Where a control unit is asked and where it answers."""
    tx: int
    rx: int
    ext: bool = False

    @property
    def key(self) -> str:
        return f"{self.tx:08X}" if self.ext else f"{self.tx:03X}"


def unit_of(rx: int, ext: bool) -> Unit | None:
    """The unit that answers a question to everybody on this identifier."""
    if ext:
        return Unit(0x18DA00F1 | (rx & 0xFF) << 8, rx, True) if rx & 0x1FFFFF00 == 0x18DAF100 else None
    return Unit(rx - 8, rx) if 0x7E8 <= rx <= 0x7EF else None


@dataclass
class Answer:
    unit: Unit
    data: bytes
    took: float = 0.0


@dataclass
class _Coming:
    size: int
    data: bytearray
    next: int = 1
    until: float = 0.0


@dataclass
class Stats:
    asked: int = 0
    unanswered: int = 0     # error frames that say nobody acknowledged
    garbled: int = 0
    broken: int = 0         # long answers that stopped part way
    last: float = field(default=0.0)


class Asker:
    """One question at a time. ask() returns every answer, or [] when nobody said anything."""

    kind = "can"

    def __init__(self, port, ext: bool = False, clock=time.monotonic, gap: float | None = None) -> None:
        self.port, self.ext, self.clock, self.gap = port, ext, clock, GAP if gap is None else gap
        self.stats = Stats()
        self.pairs: dict[tuple[int, bool], Unit] = {}    # units found by their address, by where they answer
        self.sent: set[tuple[int, bool]] = set()         # so that nobody takes our own questions for the car's traffic
        self.wide = None
        self._listen(False)

    def _listen(self, wide: bool) -> None:
        if wide != self.wide:
            self.port.hear(None if wide else [(0x7E8, 0x7F8, False), (0x18DAF100, 0x1FFFFF00, True)])
            self.wide = wide

    def close(self) -> None:
        self.port.close()

    def ask(self, payload: bytes, to: Unit | None = None, expect: int = 0, wait: float = 0.0, anyone: bool = False,
            is_answer=None, until_from: Unit | None = None) -> list[Answer]:
        """to: one unit, or everybody. expect: how many answers there will be, when that is known.
        until_from: the only unit whose answer counts, when everybody has to be asked.
        anyone: hear every identifier, for a unit whose answer may come from anywhere; is_answer(data) then decides."""
        if not 1 <= len(payload) <= 7:
            raise ValueError("a question is one frame")
        odd = to is not None and unit_of(to.rx, to.ext) != to
        self._listen(anyone or odd)
        pause = self.stats.last + self.gap - self.clock()
        if pause > 0:
            time.sleep(pause)
        self.port.drain()
        can_id, ext = (to.tx, to.ext) if to else ((FUNCTIONAL_EXT, True) if self.ext else (FUNCTIONAL, False))
        self.sent.add((can_id, ext))
        self.port.send(can_id, bytes([len(payload)]) + payload + bytes([PAD]) * (7 - len(payload)), ext)
        start = self.clock()
        self.stats.asked += 1
        self.stats.last = start
        until = start + (wait or P2 + MARGIN)
        coming: dict[tuple[int, bool], _Coming] = {}
        waiting: set[tuple[int, bool]] = set()     # said "response pending"
        out: list[Answer] = []
        want = 1 if to else expect
        while True:
            now = self.clock()
            ends = [until, *(c.until for c in coming.values())]
            if now >= max(ends) or (not coming and (want and len(out) >= want or until_from and any(a.unit == until_from for a in out))):
                break
            f = self.port.recv(min(max(ends) - now, 0.25))
            now = self.clock()
            for key in [k for k, c in coming.items() if now > c.until]:
                del coming[key]
                self.stats.broken += 1
            if f is None:
                continue
            if f.error:
                self.stats.unanswered += f.unanswered
                self.stats.garbled += f.garbled
                continue
            unit = self._from(f, to, anyone)
            if unit is None or not f.data:
                continue
            key, kind = (f.id, f.ext), f.data[0] >> 4
            if kind == 0:
                size = f.data[0] & 0xF
                data = bytes(f.data[1:1 + size])
                if not 1 <= size <= 7 or len(data) != size:
                    continue
            elif kind == 1 and len(f.data) == 8:
                size = (f.data[0] & 0xF) << 8 | f.data[1]
                if size < 8 or f.data[2] not in (payload[0] + 0x40, 0x7F):
                    continue
                # Clear to send, all of it, as fast as it can: the only values a legislated unit has to take (table 7).
                self.port.send(unit.tx, bytes([0x30, 0, 0]) + bytes([PAD]) * 5, unit.ext)
                coming[key] = _Coming(size, bytearray(f.data[2:]), 1, now + NEXT_FRAME)
                continue
            elif kind == 2 and key in coming:
                c = coming[key]
                if f.data[0] & 0xF != c.next & 0xF:
                    del coming[key]
                    self.stats.broken += 1
                    continue
                c.data += f.data[1:]
                c.next += 1
                c.until = now + NEXT_FRAME
                if len(c.data) < c.size:
                    continue
                data = bytes(c.data[:c.size])
                del coming[key]
            else:
                continue
            if data[0] == 0x7F:
                if len(data) < 3 or data[1] != payload[0]:
                    continue
                if data[2] == 0x78:                    # heard, and working on it
                    waiting.add(key)
                    until = max(until, now + P2_MORE)
                    continue
            elif data[0] != payload[0] + 0x40 or (is_answer and not is_answer(data)):
                continue                               # an answer to somebody else's question
            waiting.discard(key)
            out.append(Answer(unit, data, now - start))
            if not waiting and until > start + P2 + MARGIN and not wait:
                until = max(start + P2 + MARGIN, now)  # the slow one is done: no reason to go on waiting
        return out

    def _from(self, f, to: Unit | None, anyone: bool) -> Unit | None:
        if to is not None and not anyone:
            return to if (f.id, f.ext) == (to.rx, to.ext) else None
        got = self.pairs.get((f.id, f.ext)) or unit_of(f.id, f.ext)
        if got is None and anyone and to is not None:
            got = Unit(to.tx, f.id, f.ext)
        return got
