"""A car that is not there: control units on a CAN bus in memory, for the demo and the tests.

It answers frame by frame, as a real one does: a long answer waits for flow control
and is dropped without it, a unit can say "response pending", sleep until it has
been asked a few times, or live on 29 bit addresses, and the bus carries the car's
own traffic. The engine runs with a small air leak, so that the numbers fit the
codes: a lean mixture, a misfire now and then, two self-tests not finished.

Forms from ISO 15765-2 and -4, SAE J1979 (see obd.py) and ISO 14229-1.
"""

from __future__ import annotations

import heapq
import math
import random
import threading
import time

from .frames import ERR_ACK, ERR_BUSERROR, ERR_PROT, Frame, PortError, Queued

N_BS = 0.4       # how long a unit waits for flow control before it drops its answer


def code(text: str) -> bytes:
    """P0171 as its two bytes."""
    return bytes([("PCBU".index(text[0]) << 6) | int(text[1]) << 4 | int(text[2], 16), int(text[3:5], 16)])


def bits(base: int, pids) -> bytes:
    v = 0
    for p in pids:
        if base < p <= base + 32:
            v |= 1 << (32 - (p - base))
    return v.to_bytes(4, "big")


class Unit:
    """One control unit. handle() gets a question and returns the answer, None for silence."""

    delay = 0.004

    def __init__(self, tx: int, rx: int, ext: bool = False, functional: bool = True) -> None:
        self.tx, self.rx, self.ext, self.functional = tx, rx, ext, functional
        self.sending: list[bytes] = []
        self.deadline = 0.0

    def handle(self, q: bytes, to_all: bool, car: Car):
        return None

    def pending(self, q: bytes) -> float:
        """Seconds of "response pending" before this answer."""
        return 0.0


class Standard(Unit):
    """A unit that answers the standard questions (J1979): the engine and the transmission."""

    def __init__(self, tx: int, rx: int, pids: dict[int, object], ext: bool = False, name: bytes = b"") -> None:
        super().__init__(tx, rx, ext)
        self.pids, self.name = pids, name
        self.stored: list[str] = []
        self.waiting: list[str] = []
        self.permanent: list[str] = []
        self.frame: dict[int, bytes] = {}
        self.light, self.not_ready = False, set()
        self.vin = b""
        self.calibration = b""
        self.misfires: list[tuple[int, int]] = []
        self.tests: dict[int, list[tuple[int, int, int, int, int]]] = {}
        self.one_at_a_time = False
        self.refuses_running = True
        self.identity: dict[int, bytes] = {}
        self.faults: list[tuple[str, int, int]] = []

    def monitor(self) -> bytes:
        # misfire, fuel, parts; then catalyst, evap, o2, heater, egr
        ready = lambda n: 0 if n in self.not_ready else 1  # noqa: E731
        b = 0x07 | sum((1 - ready(n)) << (4 + i) for i, n in enumerate(("misfire", "fuel", "parts")))
        has = {"catalyst": 0, "evap": 2, "o2": 5, "heater": 6, "egr": 7}
        return bytes([(0x80 if self.light else 0) | len(self.stored), b, sum(1 << i for i in has.values()), sum((1 - ready(n)) << i for n, i in has.items())])

    def _all(self) -> list[int]:
        top = max([1, *self.pids])
        return [1, *self.pids, *range(0x20, top, 0x20)]

    def value(self, pid: int) -> bytes | None:
        if pid % 0x20 == 0:
            return bits(pid, self._all()) if pid == 0 or any(p > pid for p in self.pids) else None
        if pid == 1:
            return self.monitor()
        got = self.pids.get(pid)
        return got() if callable(got) else got

    def handle(self, q: bytes, to_all: bool, car: Car):
        s = q[0]
        if s == 1:
            pids = q[1:]
            if self.one_at_a_time and len(pids) > 1:
                return None
            out = b"".join(bytes([p]) + v for p in pids if (v := self.value(p)) is not None)
            return b"\x41" + out if out else None
        if s == 2:
            out = b""
            for p, n in zip(q[1::2], q[2::2]):
                if p % 0x20 == 0:
                    v = bits(p, [*self.frame, *range(0x20, max([1, *self.frame]), 0x20)]) if p == 0 or any(x > p for x in self.frame) else None
                else:
                    v = self.frame.get(p) or (b"\0\0" if p == 2 else None)
                if v is not None and n == 0:
                    out += bytes([p, n]) + v
            return b"\x42" + out if out else None
        if s in (3, 7, 10):
            rows = {3: self.stored, 7: self.waiting, 10: self.permanent}[s]
            return bytes([s + 0x40, len(rows)]) + b"".join(code(c) for c in rows)
        if s == 4:
            if self.refuses_running and car.rpm > 200:
                return b"\x7f\x04\x22"
            self.stored, self.waiting, self.frame, self.light = list(car.stubborn) if self.tx == car.engine.tx else [], [], {}, False
            self.not_ready = {"catalyst", "evap", "o2", "heater", "egr"}
            self.misfires = [(0, 0) for _ in self.misfires]
            car.cleared = car.clock()
            return b"\x44"
        if s == 6 and self.misfires:
            if q[1] % 0x20 == 0 and q[1] <= 0xA0:
                more = [n for n in range(0x20, 0xA1, 0x20)]
                return b"\x46" + q[1:2] + bits(q[1], [*self.tests, *more, *range(0xA1, 0xA2 + len(self.misfires))])
            if q[1] in self.tests and "o2" not in self.not_ready:
                return b"\x46" + b"".join(bytes([q[1], t, unit]) + b"".join(x.to_bytes(2, "big") for x in (v, lo, hi)) for t, unit, v, lo, hi in self.tests[q[1]])
            rows = [(sum(a for a, _ in self.misfires), sum(b for _, b in self.misfires)), *self.misfires]
            if 0xA1 <= q[1] < 0xA1 + len(rows):
                late, now = rows[q[1] - 0xA1]
                return b"\x46" + b"".join(bytes([q[1], t, 0x24]) + v.to_bytes(2, "big") + b"\0\0\xff\xff" for t, v in ((0x0B, late), (0x0C, now)))
            return None
        if s == 9:
            if q[1] == 2 and self.vin:
                return b"\x49\x02\x01" + self.vin
            if q[1] == 4 and self.calibration:
                return b"\x49\x04\x01" + self.calibration.ljust(16, b"\0")
            if q[1] == 6 and self.calibration:
                return b"\x49\x06\x01\x1c\xa4\x71\x0e"
            return None
        return uds(self, q)


def uds(unit, q: bytes):
    """19 02, 22 and 3E, for a unit with identity and faults."""
    if q[0] == 0x3E:
        return b"\x7e\x00"
    if q[0] == 0x22 and len(q) == 3:
        v = unit.identity.get(q[1] << 8 | q[2])
        return b"\x62" + q[1:3] + v if v else b"\x7f\x22\x31"
    if q[0] == 0x19 and q[1:2] == b"\x02" and len(q) == 3:
        # The ones "not tested yet" come too when the mask asks for them, as on a real unit.
        rows = [*unit.faults, ("C1001", 0x64, 0x50), ("U3003", 0x16, 0x50)]
        return b"\x59\x02\xff" + b"".join(code(c) + bytes([f, st]) for c, f, st in rows if st & q[2])
    return bytes([0x7F, q[0], 0x11])


class Module(Unit):
    """A unit that only knows the shop's questions (UDS)."""

    def __init__(self, tx, rx, identity: dict[int, bytes], faults=(), ext=False, slow: float = 0.0, asleep: int = 0, functional=False) -> None:
        super().__init__(tx, rx, ext, functional)
        self.identity, self.faults, self.slow, self.asleep = identity, list(faults), slow, asleep

    def pending(self, q: bytes) -> float:
        return self.slow if q[0] in (0x19, 0x22) else 0.0

    def handle(self, q: bytes, to_all: bool, car: Car):
        if self.asleep > 0:
            self.asleep -= 1          # each question wakes it a little
            return None
        return uds(self, q)


class Port(Queued):
    kind = "can"

    def __init__(self, wire: Wire) -> None:
        super().__init__()
        self.wire = wire

    def dead(self) -> str:
        return "The CAN adapter was unplugged. Plug it back in and connect again." if self.wire.unplugged else ""

    def send(self, can_id: int, data: bytes, ext: bool = False) -> None:
        if self.wire.unplugged:
            raise PortError(self.dead())
        self.wire.transmit(self, Frame(can_id, ext, bytes(data), time.time()))

    def close(self) -> None:
        if self in self.wire.ports:
            self.wire.ports.remove(self)


class Wire:
    """The adapter: a speed, a mode, and the ports that programs opened on it."""

    def __init__(self, car: Car, shared: dict | None = None) -> None:
        self.car, self.ports = car, []
        self.set = dict(shared or {"up": False, "bitrate": 0, "listen_only": True})
        self.ours, self.unplugged, self.ups = shared is None, False, []

    def state(self) -> dict:
        return dict(self.set)

    def can_set(self) -> bool:
        return True

    def up(self, bitrate: int, listen_only: bool = True, one_shot: bool = False) -> None:
        self.ups.append((bitrate, listen_only, one_shot))
        self.set = {"up": True, "bitrate": bitrate, "listen_only": listen_only}
        self.car.plug(self)

    def port(self) -> Port:
        p = Port(self)
        self.ports.append(p)
        self.car.plug(self)
        return p

    def trouble(self, speed: int) -> str:
        return "Another program changed the adapter." if self.set["listen_only"] or self.set["bitrate"] != speed else ""

    def transmit(self, sender: Port, f: Frame) -> None:
        for p in self.ports[:]:
            if p is not sender:
                p.take(f)
        if self.set["listen_only"]:
            return
        if not self.car.awake or self.set["bitrate"] != self.car.bitrate:
            sender.take(Frame(0, False, b"\0" * 8, f.ts, ERR_ACK if not self.car.awake else ERR_PROT | ERR_BUSERROR))
            if self.car.awake:
                self.car.disturbed += 1
            return
        self.car.hear(f)

    def deliver(self, f: Frame) -> None:
        if not self.set["up"] or self.unplugged:
            return
        if self.set["bitrate"] != self.car.bitrate:
            f = Frame(0, False, b"\0" * 8, f.ts, ERR_PROT | ERR_BUSERROR)
        for p in self.ports[:]:
            p.take(f)

    def close(self) -> None:
        self.set["up"] = False
        self.car.unplug(self)


class Car:
    """The units, the wires between them, and a thread that keeps their time while an adapter is on."""

    def __init__(self, bitrate: int = 500000, chatty: bool = True, clock=time.monotonic, vin: str = "", seed: int = 4) -> None:
        self.bitrate, self.chatty, self.clock, self.awake = bitrate, chatty, clock, True
        self.rng = random.Random(seed)
        self.lock = threading.Condition(threading.RLock())
        self.wires: list[Wire] = []
        self.units: list[Unit] = []
        self.heap: list = []
        self.n = self.disturbed = 0
        self.asked: list[tuple[float, int, bytes]] = []
        self.thread: threading.Thread | None = None
        self.born = clock()
        self.stubborn: list[str] = []
        self.cleared = 0.0
        self.rpm, self.speed, self.coolant, self.brake = 720.0, 0, 88.0, False
        self.warming = False
        self.presses: list[float] = []
        self._build(vin.encode())

    # The units ---------------------------------------------------------------------------------

    def _build(self, vin: bytes) -> None:
        t, wob = lambda: self.clock() - self.born, lambda size, period, shift=0.0: size * math.sin((self.clock() - self.born) / period * 6.2832 + shift)  # noqa: E731
        byte = lambda v: bytes([max(0, min(255, round(v)))])  # noqa: E731
        word = lambda v: max(0, min(65535, round(v))).to_bytes(2, "big")  # noqa: E731
        runs = lambda: self.rpm > 200  # noqa: E731
        lean = lambda: 17 if self.rpm < 1500 else 8  # noqa: E731
        cool = lambda: self.coolant if not self.warming else min(89, 24 + t() * 1.2)  # noqa: E731
        pids = {
            0x03: lambda: bytes([2 if runs() else 0, 0]), 0x04: lambda: byte((24 + wob(2, 7)) * 2.55 if runs() else 0), 0x05: lambda: byte(cool() + 40 + wob(0.6, 40)),
            0x06: lambda: byte((wob(3, 2.2) + 1) * 1.28 + 128), 0x07: lambda: byte(lean() * 1.28 + 128), 0x0B: lambda: byte(34 + wob(1.5, 5) if runs() else 100),
            0x0C: lambda: word((self.rpm + wob(14, 3.1) + self.rng.uniform(-8, 8)) * 4 if runs() else 0), 0x0D: lambda: byte(self.speed), 0x0E: lambda: byte((12 + wob(3, 4) + 64) * 2), 0x0F: lambda: byte(31 + 40),
            0x10: lambda: word((3.4 + wob(0.2, 6)) * 100 if runs() else 0), 0x11: lambda: byte(16.5 * 2.55 + wob(1, 9)), 0x14: lambda: byte((0.45 + 0.38 * math.copysign(1, wob(1, 1.4))) * 200) + byte(128 + wob(3, 2.2)),
            0x15: lambda: byte((0.66 + wob(0.03, 11)) * 200) + b"\xff", 0x1C: b"\x01", 0x1F: lambda: word(t() + 340), 0x21: lambda: word(0 if self.cleared else 212), 0x2E: lambda: byte(20 + wob(12, 20)), 0x2F: lambda: byte(58 * 2.55),
            0x30: lambda: byte(0 if self.cleared else 41), 0x31: lambda: word(0 if self.cleared else 1904), 0x33: byte(99), 0x42: lambda: word((14.1 + wob(0.06, 8) if runs() else 12.5) * 1000), 0x43: lambda: word(21 * 2.55),
            0x44: word(32768), 0x46: byte(22 + 40), 0x49: lambda: byte(15.7 * 2.55), 0x4A: lambda: byte(15.9 * 2.55), 0x4D: lambda: word(0 if self.cleared else 390), 0x51: b"\x01", 0x3C: lambda: word((612 + wob(9, 30) + 40) * 10), 0xA6: (1432874).to_bytes(4, "big"),
        }
        self.engine = e = Standard(0x7E0, 0x7E8, pids)
        e.stored, e.waiting, e.permanent, e.light, e.not_ready = ["P0171", "P0442"], ["P0302"], ["P0171"], True, {"catalyst", "evap"}
        e.frame = {0x02: code("P0171"), 0x03: b"\x02\0", 0x04: byte(27 * 2.55), 0x05: byte(90 + 40), 0x06: byte(6 * 1.28 + 128), 0x07: byte(18 * 1.28 + 128), 0x0C: word(748 * 4), 0x0D: b"\0", 0x11: byte(16 * 2.55), 0x42: word(14060)}
        e.vin, e.calibration = vin, b"DEMO-ENG-014.A2"
        # Test, scaling, value, least, most. The catalyst passes, but only just.
        e.tests = {0x01: [(0x01, 0x0A, 3200, 0, 0xFFFF), (0x05, 0x10, 40, 0, 120)], 0x02: [(0x81, 0x0B, 640, 300, 0xFFFF)], 0x21: [(0x80, 0x20, 212, 0, 224)], 0x3B: [(0x82, 0x01, 610, 0, 1500)], 0x41: [(0x83, 0x14, 480, 200, 900)]}
        e.misfires = [(2, 1), (61, 84), (1, 0), (3, 2)]
        e.identity = {0xF187: b"DEMO-12A650-BC", 0xF188: b"DEMO-14C204-CD", 0xF191: b"DEMO-12B565-AA"}
        e.faults = [("P0171", 0x00, 0x8D), ("P0442", 0x00, 0x88), ("P0302", 0x00, 0x04)]
        trans = Standard(0x7E1, 0x7E9, {0x0D: lambda: byte(self.speed), 0x1C: b"\x01"})
        trans.calibration = b"DEMO-TCM-006.C"
        trans.identity = {0xF187: b"DEMO-7J105-AF", 0xF188: b"DEMO-14C337-AB"}
        self.units = [
            e, trans,
            # A brake unit that needs its time, with a wheel sensor whose wire broke.
            Module(0x760, 0x768, {0xF187: b"DEMO-2C219-AE", 0xF188: b"DEMO-14C036-AB", 0xF18A: b"DEMO BRAKES"}, [("C0035", 0x13, 0x08), ("U0121", 0x00, 0x01 | 0x08)], slow=0.35, functional=True),
            # Airbags on 29 bit addresses, although the engine is on 11.
            Module(0x18DA53F1, 0x18DAF153, {0xF187: b"DEMO-14B321-AD", 0xF197: b"Airbags"}, ext=True),
            # The body unit sleeps: the first question only wakes it.
            Module(0x726, 0x72E, {0xF187: b"DEMO-15604-AA", 0xF197: b"Body Control"}, [("B1342", 0x49, 0x28)], asleep=1),
        ]

    # Time ----------------------------------------------------------------------------------------

    def plug(self, wire: Wire) -> None:
        with self.lock:
            if wire not in self.wires:
                self.wires.append(wire)
            if self.thread is None or not self.thread.is_alive():
                self.heap = []
                self.thread = threading.Thread(target=self._run, name="fake-car", daemon=True)
                self.thread.start()
                if self.chatty:
                    for k, (every, _) in enumerate(self.talk()):
                        self.later(0.003 * k + self.rng.uniform(0, every), self._talk, k)

    def unplug(self, wire: Wire) -> None:
        with self.lock:
            if wire in self.wires:
                self.wires.remove(wire)
            self.lock.notify_all()

    def later(self, wait: float, fn, *args) -> None:
        with self.lock:
            self.n += 1
            heapq.heappush(self.heap, (self.clock() + wait, self.n, fn, args))
            self.lock.notify_all()

    def _run(self) -> None:
        while True:
            with self.lock:
                if not self.wires:
                    self.thread = None
                    return
                if not self.heap:
                    self.lock.wait(0.5)
                    continue
                wait = self.heap[0][0] - self.clock()
                if wait > 0:
                    self.lock.wait(min(wait, 0.5))
                    continue
                _, _, fn, args = heapq.heappop(self.heap)
            fn(*args)

    def put(self, can_id: int, ext: bool, data: bytes) -> None:
        f = Frame(can_id, ext, data.ljust(8, b"\0"), time.time())
        for w in self.wires[:]:
            w.deliver(f)

    # The car's own traffic -------------------------------------------------------------------------

    def talk(self):
        """(seconds between, frame) for each message the car sends by itself."""
        c = self.clock
        count = lambda n: int((c() - self.born) * n) & 0xF  # noqa: E731

        def summed(d: list[int], can_id: int) -> bytes:
            return bytes([*d, (sum(d) + can_id) & 0xFF])

        def braking() -> bool:
            return self.brake or any(0 <= c() - t < 0.55 for t in self.presses)
        r = self.rng
        return (
            (0.05, lambda: (0x0C9, False, summed([*int(max(0, self.rpm + r.uniform(-9, 9))).to_bytes(2, "big"), 0, 0x10, 0, 0, count(20)], 0x0C9))),
            (0.05, lambda: (0x1A0, False, b"".join(int(self.speed * 100 + 10000 + r.randint(0, 1)).to_bytes(2, "big") for _ in range(4)))),
            (0.1, lambda: (0x120, False, summed([0x10 | (0x20 if braking() else 0), 0, 0x42 if braking() else 0, 0, 0, 0, count(10)], 0x120))),
            (0.2, lambda: (0x2F1, False, bytes([0x04 | (1 if braking() else 0), 0x80, 0, 0, 0xFF, 0, 0, 0]))),
            (0.5, lambda: (0x3B3, False, bytes([0x40, 0x48, 0x01, 0x10, 0, 0, 0, 0]))),
            (1.0, lambda: (0x420, False, bytes([int(self.coolant) + 40, 0x71, 0, 0, 0, 0, 0, int(c()) & 0xFF]))),
            (1.0, lambda: (0x18FEF117, True, bytes([0xFF, int(self.speed), 0, 0, 0xFF, 0xFF, 0xFF, 0xFF]))),
        )

    def _talk(self, k: int) -> None:
        every, make = self.talk()[k]
        if self.awake:
            self.put(*make())
        self.later(every * self.rng.uniform(0.98, 1.02), self._talk, k)

    def press(self, times: int, after: float) -> None:
        """Somebody presses the brake pedal this many times."""
        now = self.clock()
        self.presses = [now + after + i * 1.3 for i in range(times)]

    # Questions -------------------------------------------------------------------------------------

    def hear(self, f: Frame) -> None:
        self.asked.append((self.clock(), f.id, f.data))
        del self.asked[:-4000]
        for u in self.units:
            to_all = not f.ext and f.id == 0x7DF or f.ext and f.id == 0x18DB33F1
            if to_all and not (u.functional and (u.ext == f.ext or isinstance(u, Module))):
                continue
            if not to_all and (f.id, f.ext) != (u.tx, u.ext):
                continue
            kind = f.data[0] >> 4
            if kind == 3 and u.sending:
                if self.clock() > u.deadline:
                    u.sending = []           # it waited long enough
                    continue
                rest, u.sending = u.sending, []
                if f.data[0] & 0xF == 0:
                    for i, frame in enumerate(rest):
                        self.later(0.001 * (i + 1), self.put, u.rx, u.ext, frame)
            elif kind == 0 and 1 <= f.data[0] <= 7:
                q = bytes(f.data[1:1 + f.data[0]])
                self.later(u.delay * self.rng.uniform(0.7, 1.6), self._answer, u, q, to_all)

    def _answer(self, u: Unit, q: bytes, to_all: bool) -> None:
        wait = u.pending(q)
        if wait:
            self.put(u.rx, u.ext, bytes([3, 0x7F, q[0], 0x78]))
            self.later(wait, self._reply, u, q, to_all)
        else:
            self._reply(u, q, to_all)

    def _reply(self, u: Unit, q: bytes, to_all: bool) -> None:
        a = u.handle(q, to_all, self)
        if a is None or (to_all and a[0] == 0x7F and a[2] in (0x11, 0x12, 0x31)):
            return                          # asked of everybody, a unit does not say that it does not know
        if len(a) <= 7:
            return self.put(u.rx, u.ext, bytes([len(a)]) + a)
        u.sending = [bytes([0x20 | (i + 1) & 0xF]) + a[6 + 7 * i:13 + 7 * i] for i in range(-(-(len(a) - 6) // 7))]
        u.deadline = self.clock() + N_BS
        self.put(u.rx, u.ext, bytes([0x10 | len(a) >> 8, len(a) & 0xFF]) + a[:6])

    def answers(self, q: bytes, tx: int | None = None, ext: bool = False) -> list[tuple[Unit, float, bytes]]:
        """The same car without frames, for the fake ELM327: (unit, seconds of "response pending", answer)."""
        out = []
        for u in self.units:
            if (tx is None and u.functional and not isinstance(u, Module) and u.ext == ext) or (tx is not None and u.tx == tx and u.ext == ext):
                a = u.handle(q, tx is None, self) if self.awake else None
                if a is not None and not (tx is None and a[0] == 0x7F and a[2] in (0x11, 0x12, 0x31)):
                    out.append((u, u.pending(q), a))
        return out


DBC = '''VERSION ""

BO_ 201 Engine: 8 ECM
 SG_ EngineSpeed : 7|16@0+ (1,0) [0|8000] "rpm" X
 SG_ Engine_Counter : 51|4@0+ (1,0) [0|15] "" X
 SG_ Engine_Checksum : 63|8@0+ (1,0) [0|255] "" X

BO_ 416 Wheels: 8 ABS
 SG_ WheelFrontLeft : 7|16@0+ (0.01,-100) [0|300] "km/h" X
 SG_ WheelFrontRight : 23|16@0+ (0.01,-100) [0|300] "km/h" X
 SG_ WheelRearLeft : 39|16@0+ (0.01,-100) [0|300] "km/h" X
 SG_ WheelRearRight : 55|16@0+ (0.01,-100) [0|300] "km/h" X

BO_ 288 Pedals: 8 ECM
 SG_ BrakePedal : 5|1@0+ (1,0) [0|1] "" X
 SG_ BrakePressure : 23|8@0+ (0.5,0) [0|127] "bar" X
 SG_ Pedals_Counter : 51|4@0+ (1,0) [0|15] "" X
 SG_ Pedals_Checksum : 63|8@0+ (1,0) [0|255] "" X

BO_ 753 Lamps: 8 BCM
 SG_ StopLamp : 0|1@1+ (1,0) [0|1] "" X

BO_ 1056 Temperatures: 8 ECM
 SG_ Coolant : 7|8@0+ (1,-40) [-40|215] "degC" X

VAL_ 288 BrakePedal 0 "Released" 1 "Pressed" ;
VAL_ 753 StopLamp 0 "Off" 1 "On" ;
'''
