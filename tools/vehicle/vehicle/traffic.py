"""Listening to a car's bus: every identifier with what changes in it, and which bits follow what a person does.

Nothing here sends. It has a socket of its own, so it hears the questions this
tool asks as well, and marks them.
"""

from __future__ import annotations

import re
import threading
import time
from collections import Counter

MOST_IDS = 2048
BOOKKEEPING = re.compile(r"counter|cntr|crc|chksum|checksum|alive|rolling|(^|_)(mc|cs)(_|$)|mux|vin|segment", re.I)
IDLE = re.compile(r"^(not[ _]?pressed|released|unpress|no[ _]?req|inactive|none|off|not[ _]?active|not[ _]?applied|open|false)", re.I)


class Row:
    __slots__ = ("id", "ext", "data", "count", "first", "last", "gap", "changed", "seen")

    def __init__(self, f) -> None:
        self.id, self.ext, self.data, self.count = f.id, f.ext, f.data, 0
        self.first = self.last = f.ts
        self.gap, self.changed, self.seen = 0.0, [0.0] * 64, bytearray(64)     # seen: every bit that ever changed


class Traffic:
    def __init__(self, port, clock=time.time) -> None:
        self.port, self.clock = port, clock
        self.lock = threading.Lock()
        self.rows: dict[tuple[int, bool], Row] = {}
        self.frames = self.garbled = 0
        self.finder: Finder | None = None
        self.error = ""
        self.wanted = clock()
        self.stopping = False
        self.since = clock()
        self.rate, self.mark = 0.0, (clock(), 0)
        self.thread = threading.Thread(target=self._run, name="traffic", daemon=True)
        self.thread.start()

    def _run(self) -> None:
        try:
            self.port.hear(None)
            while not self.stopping:
                if self.clock() - self.wanted > 6:      # nobody has the page open
                    return
                f = self.port.recv(0.2)
                if f is not None:
                    self.take(f)
        except OSError as err:
            self.error = str(err)
        finally:
            self.port.close()

    def alive(self) -> bool:
        return self.thread.is_alive()

    def stop(self) -> None:
        self.stopping = True
        self.thread.join(1)

    def take(self, f) -> None:
        with self.lock:
            if f.error:
                self.garbled += f.garbled
                return
            self.frames += 1
            key = (f.id, f.ext)
            r = self.rows.get(key)
            if r is None:
                if len(self.rows) >= MOST_IDS:
                    return
                r = self.rows[key] = Row(f)
            elif r.count:
                gap = f.ts - r.last
                r.gap = gap if not r.gap else r.gap * 0.9 + gap * 0.1
                for i in range(min(len(f.data), len(r.data))):
                    if f.data[i] != r.data[i]:
                        r.changed[i] = f.ts
                        r.seen[i] |= f.data[i] ^ r.data[i]
            r.data, r.last, r.count = f.data, f.ts, r.count + 1
            if self.finder:
                self.finder.take(key, f.data, f.ts)

    def heard(self) -> set[tuple[int, bool]]:
        with self.lock:
            return set(self.rows)

    def view(self, dbc: dict | None) -> dict:
        self.wanted = now = self.clock()
        with self.lock:
            if now - self.mark[0] >= 1:
                self.rate, self.mark = (self.frames - self.mark[1]) / (now - self.mark[0]), (now, self.frames)
            rows = []
            for (i, ext), r in sorted(self.rows.items(), key=lambda kv: (kv[0][1], kv[0][0])):
                m = dbc.get((i, ext)) if dbc else None
                rows.append({"id": f"{i:08X}" if ext else f"{i:03X}", "name": m.name if m else asked(i, ext), "data": r.data.hex().upper(), "count": r.count,
                             "ms": round(r.gap * 1000) if r.gap else 0, "gone": now - r.last > max(3.0, r.gap * 5),
                             # how lately each byte changed: 2 now, 1 a moment ago, 0 not
                             "hot": "".join("2" if now - r.changed[k] < 0.7 else "1" if now - r.changed[k] < 4 else "0" for k in range(len(r.data)))})
            return {"rows": rows, "frames": self.frames, "rate": round(self.rate), "garbled": self.garbled, "seconds": round(now - self.since), "error": self.error, "running": self.alive()}

    def one(self, key: tuple[int, bool], dbc: dict | None) -> dict | None:
        self.wanted = now = self.clock()
        with self.lock:
            r = self.rows.get(key)
            if not r:
                return None
            m = dbc.get(key) if dbc else None
            size = len(r.data)
            return {"id": f"{key[0]:08X}" if key[1] else f"{key[0]:03X}", "name": m.name if m else asked(*key), "size": size, "data": r.data.hex().upper(), "count": r.count, "ms": round(r.gap * 1000),
                    "last": round(now - r.last, 1), "seen": bytes(r.seen[:size]).hex().upper(), "signals": [{**s, "value": s["value"] if not isinstance(s["value"], float) else round(s["value"], 4)} for s in m.decode(r.data)] if m else []}


def short(v) -> str:
    return f"{v:g}" if isinstance(v, float) else str(v)


def asked(can_id: int, ext: bool) -> str:
    """What the standard says an identifier is."""
    if ext:
        return "Question to all" if can_id == 0x18DB33F1 else "Question" if can_id & 0x1FFF00FF == 0x18DA00F1 else "Answer" if can_id & 0x1FFFFF00 == 0x18DAF100 else ""
    return "Question to all" if can_id == 0x7DF else "Question" if 0x7E0 <= can_id <= 0x7E7 else "Answer" if 0x7E8 <= can_id <= 0x7EF else ""


class Finder:
    """Which bits follow something a person does several times.

    First it listens while nothing is done, to learn which bytes move by themselves: a byte that takes more than two
    values or changes more than four times is a counter, a checksum or a live value. Judged by the byte and not by
    the bit, because the high bits of a counter stand still for a while. Then it counts how often each quiet bit
    leaves its rest and comes back, and the ones that did so as often as the person come first."""

    SETTLE, LISTEN = 3.0, 20.0

    def __init__(self, times: int, now: float) -> None:
        self.times, self.start, self.ended = times, now, 0.0
        self.quiet: dict[tuple[int, bool], list[Counter]] = {}
        self.moves: dict[tuple[int, bool], list[int]] = {}
        self.rest: dict[tuple[int, bool], bytes] = {}
        self.noisy: dict[tuple[int, bool], set[int]] = {}
        self.held: dict[tuple[int, bool], bytes] = {}
        self.away: dict[tuple, bool] = {}
        self.trips: Counter = Counter()          # (id, byte, bit): times it left its rest
        self.pressed: dict[tuple, bytes] = {}
        self.at: dict[tuple, float] = {}

    def phase(self, now: float) -> str:
        t = now - self.start
        return "done" if self.ended or t > self.SETTLE + self.LISTEN else "act" if t > self.SETTLE else "quiet"

    def left(self, now: float) -> float:
        t = now - self.start
        return max(0.0, self.SETTLE - t if t < self.SETTLE else self.SETTLE + self.LISTEN - t)

    def finish(self, now: float) -> None:
        self.ended = self.ended or now

    def take(self, key, data: bytes, now: float) -> None:
        phase = self.phase(now)
        if phase == "quiet":
            seen, moves, last = self.quiet.setdefault(key, [Counter() for _ in data]), self.moves.setdefault(key, [0] * len(data)), self.held.get(key)
            for i, b in enumerate(data[:len(seen)]):
                seen[i][b] += 1
                if last and i < len(last) and last[i] != b:
                    moves[i] += 1
            self.held[key] = data
            return
        if phase == "done":
            return
        if key not in self.rest:
            seen = self.quiet.get(key)
            if seen is None:                     # never heard while quiet: a message sent only for this
                self.rest[key], self.noisy[key] = bytes(len(data)), set()
            else:
                self.rest[key] = bytes(c.most_common(1)[0][0] for c in seen)
                self.noisy[key] = {i for i, c in enumerate(seen) if len(c) > 2 or self.moves[key][i] > 4}
        rest = self.rest[key]
        for i in range(min(len(rest), len(data))):
            if i in self.noisy[key]:
                continue
            diff = data[i] ^ rest[i]
            for bit in range(8):
                k = (key, i, bit)
                out = bool(diff >> bit & 1)
                if out and not self.away.get(k):
                    self.trips[k] += 1
                    self.pressed.setdefault(k, data)
                    self.at.setdefault(k, now)
                if out or k in self.away:
                    self.away[k] = out

    def results(self, dbc: dict | None) -> list[dict]:
        """Bits that moved together in one byte are one candidate. Best first."""
        groups: dict[tuple, list[tuple[int, int]]] = {}
        for (key, i, bit), n in self.trips.items():
            groups.setdefault((key, i, n), []).append((bit, n))
        out = []
        for (key, i, n), bits in groups.items():
            mask = sum(1 << b for b, _ in bits)
            k = (key, i, bits[0][0])
            m = dbc.get(key) if dbc else None
            s = m.covering(i * 8 + bits[0][0]) if m else None
            if s and BOOKKEEPING.search(s.name):
                continue
            rest, pressed = self.rest[key], self.pressed[k]
            off, on = (s.value(rest), s.value(pressed)) if s else (rest[i] & mask, pressed[i] & mask)
            # Held down when the listening began: it left its rest by being let go. Only the names can tell.
            if s and isinstance(on, str) and IDLE.match(on) and not (isinstance(off, str) and IDLE.match(off)):
                off, on = on, off
            miss = abs(n - self.times)
            out.append({"id": f"{key[0]:08X}" if key[1] else f"{key[0]:03X}", "byte": i, "bits": [b for b, _ in sorted(bits)], "mask": f"{mask:02X}", "times": n, "name": m.name if m else "", "signal": s.name if s else "",
                        "off": short(off), "on": short(on), "unit": s.unit if s else "", "exact": miss == 0, "score": miss * 10 + len(bits) - (3 if s else 0) + (0 if n > 1 else 5)})
        return sorted(out, key=lambda r: (r["score"], r["id"], r["byte"]))[:40]

    def view(self, now: float, dbc: dict | None) -> dict:
        phase = self.phase(now)
        out = {"phase": phase, "left": round(self.left(now), 1), "times": self.times, "ids": len(self.quiet)}
        if phase == "done":
            got = self.results(dbc)
            sure = [r for r in got if r["exact"]]
            out |= {"results": got, "says": f"{len(sure)} signal{'s' * (len(sure) != 1)} moved exactly {self.times} times. The first is the likeliest." if sure else
                    "Nothing moved exactly as often as you did. These came closest." if got else "Nothing followed you. The car may keep this signal behind its gateway, or send it on another pair of wires."}
        return out
