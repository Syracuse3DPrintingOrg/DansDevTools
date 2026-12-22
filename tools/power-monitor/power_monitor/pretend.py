"""Gear that is not there: fakes that speak each device's own protocol, with its quirks. The tests and the demo use the same ones.

Each stands where a port would: HID fakes have write(), feature(), read() and
close(); serial ones have write(), read(), in_waiting and close(), as pyserial
does. So what is tried here is the real driver, down to the last checksum. What
they do comes from the sources named in the drivers.

The demo's hours pass in a minute (SPEED), and pages say that they are simulated.
"""

from __future__ import annotations

import math
import random
import struct
import threading
import time

from .drivers import dmm, eload, usbtester
from .drivers.stream import Stream
from .hid import HidError

SPEED = 60.0




class Fake:
    """What the HID fakes share: a queue of reports with the time each is due."""

    def __init__(self, clock=time.monotonic, sleep=time.sleep) -> None:
        self.clock, self.sleep = clock, sleep
        self.out: list[tuple[float, bytes]] = []
        self.unplugged = False
        self.closed = False
        self.written: list[bytes] = []
        self.about: dict = {}

    def check(self) -> None:
        if self.unplugged:
            raise HidError("The device was unplugged")

    def later(self, data: bytes, after: float = 0.0) -> None:
        self.out.append((self.clock() + after, data))

    def feature(self, data: bytes) -> None:
        self.check()

    def tick(self) -> None:
        """Make what is due by now."""

    def read(self, timeout: float) -> bytes:
        end = self.clock() + timeout
        while True:
            self.check()
            self.tick()
            if self.out and self.out[0][0] <= self.clock():
                return self.out.pop(0)[1]
            left = end - self.clock()
            if left <= 0:
                return b""
            due = self.out[0][0] - self.clock() if self.out else 0.01
            self.sleep(max(0.0005, min(left, due, 0.02)))

    def close(self) -> None:
        self.closed = True


# USB testers --------------------------------------------------------------------------------------------

class Port5V:
    """A charger, what is between it and the tester, and what draws from it. scene picks a setting of the table."""

    # volts with nothing drawn, ohms of the charger, ohms of the cable, amps, D+, D-
    SCENES = {
        "empty": ("Nothing Plugged In", (0.0, 0.06, 0.0, 0.0, 0.0, 0.0)),
        "idle": ("Charger Only", (5.13, 0.06, 0.0, 0.0, 0.62, 0.61)),
        "bare": ("Charger and a 2 A Load", (5.13, 0.06, 0.0, 2.0, 0.62, 0.61)),
        "good": ("The Same, Through a Good Cable", (5.13, 0.06, 0.115, 2.0, 0.62, 0.61)),
        "thin": ("The Same, Through a Thin Cable", (5.13, 0.06, 0.29, 2.0, 0.62, 0.61)),
        "phone": ("A Phone, Fast Charging", (9.08, 0.08, 0.1, 2.1, 0.0, 0.0)),
        "bank": ("A Power Bank Giving", (5.08, 0.12, 0.0, 2.4, 0.0, 0.0)),
    }

    def __init__(self, clock) -> None:
        self.clock = clock
        self.noise = random.Random(5)
        self.pick("phone")

    def pick(self, scene: str) -> None:
        self.scene, self.since = scene, self.clock()

    def now(self) -> tuple[float, float, float, float]:
        volts, inner, cable, amps, dp, dn = self.SCENES[self.scene][1]
        t, r = self.clock() - self.since, self.noise.gauss
        if self.scene == "phone":                      # constant current, then a tail, then a trickle: an hour and a quarter
            hours = t * SPEED / 3600
            if t < 0.6:
                volts, amps, dp, dn = 5.1, 0.35, 0.62, 0.61
            elif hours > 0.45:
                amps = max(0.02, amps * math.exp(-(hours - 0.45) / 0.17))
            amps *= 1 + 0.03 * math.sin(t * 1.7) + (0.12 if math.sin(t * 0.9) > 0.97 else 0)
        elif self.scene == "bank" and t * SPEED / 3600 > 1.4:
            volts = amps = 0.0
        amps = max(0.0, amps + r(0, 0.0015)) if amps else 0.0
        return max(0.0, volts - amps * (inner + cable) + r(0, 0.0012)) if volts else 0.0, amps, max(0.0, dp + r(0, 0.002)) if dp else 0.003, max(0.0, dn + r(0, 0.002)) if dn else 0.002


class FakeFnirsi(Fake):
    """Any FNIRSI tester: silent until started, four samples every 40 ms, silent again half a second after the last "go on".

    every_packet: firmware that sends one packet and then waits to be asked (FNB48 and C1, and the FNB58 since 0.68).
    bad_crc: firmware that gets its own CRC wrong. Told things too fast it freezes, as the real one does.
    """

    def __init__(self, model: str = "fnb58", every_packet: bool | None = None, bad_crc: bool = False, clock=time.monotonic, sleep=time.sleep) -> None:
        super().__init__(clock, sleep)
        self.new = usbtester.MODELS[model]["new"]
        self.every_packet = not self.new if every_packet is None else every_packet
        self.bad_crc = bad_crc
        self.circuit = Port5V(clock)
        self.said: list[int] = []
        self.started = self.frozen = False
        self.last_word = -1.0
        self.until = 0.0
        self.next = 0.0
        self.owed = 0

    def write(self, data: bytes, report: int = 0) -> None:
        self.check()
        self.written.append(data)
        now = self.clock()
        if len(data) != 64 or data[0] != 0xAA or usbtester.crc8(data[1:63]) != data[63]:
            return
        code = data[1]
        if code in (0x81, 0x82) and now - self.last_word < 0.005:
            self.frozen = True                          # issue 7: its screen stands still, and only unplugging helps
        self.last_word = now
        self.said = [*self.said, code][-3:]
        if not self.started and self.said in ([0x81, 0x82, 0x82], [0x81, 0x82, 0x83]):
            self.started, self.next, self.until, self.owed = True, now + 0.04, now + 0.5, 1
        elif code == 0x83:
            self.until, self.owed = now + 0.5, 1
            self.next = max(self.next, now)

    def tick(self) -> None:
        now = self.clock()
        while self.started and not self.frozen and self.next <= now and self.next < self.until and (self.owed or not self.every_packet):
            self.out.append((self.next, self.packet()))
            self.owed = 0
            self.next += 0.04

    def packet(self, code: int = 0x04) -> bytes:
        body = bytes([code])
        for _ in range(4):
            v, a, dp, dn = self.circuit.now()
            body += usbtester.SAMPLE.pack(round(v * 1e5), round(a * 1e5), round(dp * 1e3), round(dn * 1e3), 1, 285)
        body += b"\x00"
        return b"\xaa" + body + bytes([usbtester.crc8(body) ^ (0x5A if self.bad_crc else 0)])


class FakePowerZ(Fake):
    """A KM003C on its HID interface. Asked for anything but its 44 bytes of readings it restarts, as the real one has been seen to."""

    def __init__(self, clock=time.monotonic, sleep=time.sleep) -> None:
        super().__init__(clock, sleep)
        self.circuit = Port5V(clock)
        self.cc = (1.68, 0.0)

    def write(self, data: bytes, report: int = 0) -> None:
        self.check()
        self.written.append(data)
        code, tid, asked = struct.unpack("<BBH", data[:4])
        if code != 0x0C:
            return
        if asked >> 1 != 0x0001:
            self.unplugged = True
            return
        v, a, dp, dn = self.circuit.now()
        block = struct.pack("<6i", round(v * 1e6), -round(a * 1e6), *([0] * 4)) + struct.pack(
            "<hHHHHHHHHH", round(28.5 * 128), round(self.cc[0] * 1e4), round(self.cc[1] * 1e4), round(dp * 1e4), round(dn * 1e4), 33000, 0x8000, 0, 0, 0)
        self.later(struct.pack("<BBHI", 0x41, tid, 10 << 6, 0x0001 | len(block) << 22) + block, 0.004)


# Multimeters -----------------------------------------------------------------------------------------------

class FakeSerial:
    """A pyserial port with something on it that answers. baudrate: at any other speed than the device's own it hears nothing."""

    def __init__(self, device, baudrate: int, clock=time.monotonic) -> None:
        self.device, self.baudrate, self.clock = device, baudrate, clock
        self.buf = b""
        self.due: list[tuple[float, bytes]] = []
        self.wire = threading.Lock()
        self.timeout = 0.05
        self.gone = False

    def _arrived(self) -> None:
        if self.gone:
            raise OSError(5, "Input/output error")
        for data in self.device.speaks() if self.baudrate == self.device.baud else ():
            self.due.append((self.clock(), data))
        now = self.clock()
        while self.due and self.due[0][0] <= now:
            self.buf += self.due.pop(0)[1]

    @property
    def in_waiting(self) -> int:
        self._arrived()
        return len(self.buf)

    def write(self, data: bytes) -> None:
        self._arrived()
        if self.baudrate == self.device.baud:
            for after, said in self.device.hears(data):
                self.due.append((max(self.clock() + after, self.due[-1][0] if self.due else 0), said))

    def read(self, n: int = 1) -> bytes:
        end = time.monotonic() + self.timeout
        self._arrived()
        while not self.buf and time.monotonic() < end:
            time.sleep(0.004)
            self._arrived()
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def close(self) -> None:
        self.device.closed = True


class FakeXdm:
    """An OWON XDM1041: slow after a change of function, and with the mistakes of the firmware it is given."""

    baud = 115200
    UNITS = {"dcv": b"V", "acv": b"V", "ohm": b"\xa6\xb8", "cont": b"\xa6\xb8", "diode": b"V", "cap": b"nF", "freq": b"Hz", "dca": b"A", "aca": b"A", "temp": b"\xa1\xe6"}
    FUNC = {"dcv": "VOLT", "acv": "VOLT AC", "ohm": "RES", "cont": "CONT", "diode": "DIOD", "cap": "CAP", "freq": "FREQ", "dca": "CURR", "aca": "CURR AC", "temp": "TEMP"}

    def __init__(self, version: str = "V4.3.0", func: str = "dcv", clock=time.monotonic) -> None:
        self.version, self.func, self.clock = version, func, clock
        self.old = tuple(int(x) for x in version[1:].split(".")[:2]) < (4, 3)
        self.chatty = version == "V2.1.2"                # May 2021: OK, nOK, nOK to a command that asks nothing
        self.changed = -10.0
        self.before = 0.0
        self.stopped = 0.0                                # until when it answers nothing: its cold junction
        self.noise = random.Random(9)
        self.heard: list[str] = []
        self.locked = False
        self.closed = False
        self.buf = b""

    def value(self) -> float:
        t, r = self.clock(), self.noise.gauss
        if self.func == "ohm" or self.func == "cont":     # somebody measures one resistor after another: 1.5 s on, 1 s off
            n, at = divmod(t, 2.5)
            if at > 1.5:
                return 1e9
            part = random.Random(int(n)).gauss(1000, 6.5) if int(n) % 7 else 1034.0
            return part * (1 + r(0, 2e-5)) * (1 if at > 0.25 else 0.6 + at)
        return {"dcv": 12.034 + 0.012 * math.sin(t / 7) + r(0, 0.0006), "acv": 121.3 + r(0, 0.05), "diode": 0.6123 + r(0, 0.0003), "cap": 47.2e-9 + r(0, 2e-11),
                "freq": 60.01 + r(0, 0.004), "dca": 0.2413 + r(0, 0.0004), "aca": 0.7 + r(0, 0.002), "temp": 23.4 + 0.2 * math.sin(t / 30)}[self.func]

    def speaks(self) -> list[bytes]:
        return []

    def hears(self, data: bytes) -> list[tuple[float, bytes]]:
        self.buf += data
        out = []
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            out += self.answer(line.decode("ascii", "replace").strip())
        return out

    def answer(self, cmd: str) -> list[tuple[float, bytes]]:
        self.heard.append(cmd)
        now = self.clock()
        wait = max(0.02, self.stopped - now)
        settling = now - self.changed < 0.7
        if cmd == "*IDN?":
            return [(wait, f"OWON,XDM1041,00000000,{self.version},3\r\n".encode())]
        if cmd == "FUNC?":
            told = {"cont": "diode", "diode": "cont"}.get(self.func, self.func) if self.old else self.func
            return [(wait, (f'"{self.FUNC[told]}"' if not self.old else self.FUNC[told]).encode() + b"\r\n")]
        if cmd in ("MEAS1?", "MEAS?"):
            value = self.before if settling else self.value()       # the old function's value, and late
            self.before = value
            return [(wait + (0.5 if settling else 0.03), f"{value:.6E}\r\n".encode())]
        if cmd == "MEAS1:SHOW?":
            return [(wait, b"0.612 " + self.UNITS[self.func] + b"\r\n")]
        if cmd == "AUTO?":
            return [(wait, b"1\r\n")]
        if cmd == "SYST:REM":
            self.locked = True
        for func, words in dmm.FUNCTIONS.items():
            if cmd == words[3] and func in self.FUNC:
                self.func, self.changed = func, now
        return [(wait, b"OK\nnOK\nnOK\n")] if self.chatty and "?" not in cmd else []


class FakeUnit(Fake):
    """A UNI-T UT61E+ behind its cable. chip: cp2110 brings its bytes one at a time and wants its port set up first."""

    def __init__(self, chip: str = "cp2110", name: str = "UT61E+", sending: bool = True, clock=time.monotonic, sleep=time.sleep) -> None:
        super().__init__(clock, sleep)
        self.chip, self.name, self.sending = chip, name, sending
        self.about = {"vendor": 0x10C4, "product": 0xEA80} if chip == "cp2110" else {"vendor": 0x1A86, "product": 0xE729 if chip == "ch9329-fast" else 0xE429}
        self.ready = chip == "ch9329"
        self.mode, self.rng, self.text, self.flags = 0x02, 0, " 3.3012", (0, 0, 0)
        self.ac_turn = False

    def feature(self, data: bytes) -> None:
        self.check()
        if self.chip == "cp2110" and data[0] == 0x50:
            self.ready = data[1:5] == (9600).to_bytes(4, "big")
        if self.chip == "ch9329-fast" and data[:4] == b"\x00\x40\x4d\x01":
            self.ready = True

    def write(self, data: bytes, report: int = 0) -> None:
        self.check()
        body = data if self.chip == "cp2110" else data[1:1 + data[0]]
        if self.chip == "cp2110" and report != len(data):
            return
        self.written.append(body)
        if not (self.ready and self.sending):
            return
        if body == dmm.frame(b"\x5f"):
            self.say(dmm.frame(b"\xff\x00"))
            self.say(dmm.frame(self.name.encode()))
        elif body == dmm.frame(b"\x5e"):
            self.say(dmm.frame(self.reading()))

    def reading(self) -> bytes:
        flags, text = list(self.flags), self.text
        if self.mode == 0x19:                               # AC+DC: the two halves by turns
            self.ac_turn = not self.ac_turn
            flags[2] |= 8 if self.ac_turn else 0
            text = " 0.0500" if self.ac_turn else text
        return bytes((self.mode, 0x30 | self.rng)) + text.encode() + bytes((0, 0)) + bytes(0x30 | f for f in flags)

    def say(self, data: bytes) -> None:
        if self.chip == "cp2110":
            for i, b in enumerate(data):
                self.later(bytes((1, b)), 0.02 + i * 0.001)
        else:
            self.later(bytes([len(data)]) + data + bytes(63 - len(data)), 0.03)


# Battery testers -----------------------------------------------------------------------------------------------

class Cell:
    """A lithium cell: its voltage by how full it is, less what its own resistance takes, and a slower dip that comes and goes."""

    CURVE = ((0.0, 2.9), (0.02, 3.1), (0.05, 3.3), (0.1, 3.45), (0.2, 3.56), (0.4, 3.68), (0.6, 3.82), (0.8, 3.99), (0.95, 4.12), (1.0, 4.18))

    def __init__(self, ah: float = 2.45, ohms: float = 0.055, speed: float = SPEED, clock=time.monotonic) -> None:
        self.ah, self.ohms, self.speed, self.clock = ah, ohms, speed, clock
        self.used, self.dip, self.last = 0.0, 0.0, clock()

    def draw(self, amps: float) -> float:
        now = self.clock()
        dt, self.last = (now - self.last) * self.speed, now
        self.used += amps * dt / 3600
        self.dip += (amps * 0.035 - self.dip) * min(1.0, dt / 120)
        full = max(0.0, 1 - self.used / self.ah)
        for (f0, v0), (f1, v1) in zip(self.CURVE, self.CURVE[1:]):
            if full <= f1:
                volts = v0 + (v1 - v0) * (full - f0) / (f1 - f0)
                break
        if self.used > self.ah:
            volts -= (self.used - self.ah) * 20               # it falls off the end
        return max(0.0, volts - amps * self.ohms - self.dip)


class LoadBench:
    """What the two DL24 fakes share: a load at a constant current on a cell."""

    def __init__(self, cell: Cell | None = None, clock=time.monotonic) -> None:
        self.clock = clock
        self.cell = cell or Cell(clock=clock)
        self.on, self.set, self.cutoff, self.limit = False, 0.5, 0.0, 0
        self.mah = self.mwh = 0.0
        self.mode = 0
        self.began = 0.0
        self.draws = 1.0                    # below 1: it cannot get what was set, as in another mode

    def put_in(self, cell: Cell) -> None:
        self.cell = cell

    def state(self) -> tuple[float, float]:
        if self.on and self.limit and (self.clock() - self.began) * self.cell.speed >= self.limit * 60:
            self.on = False
        amps = self.set * self.draws if self.on else 0.0
        before = self.cell.used
        volts = self.cell.draw(amps)
        self.mah += (self.cell.used - before) * 1000
        self.mwh += (self.cell.used - before) * 1000 * volts
        return volts, amps

    def switch(self, on: bool) -> None:
        if on and not self.on:
            self.began = self.clock()
        self.on = on


class FakeDl24Serial(LoadBench):
    """The DL24 with a CH340: it answers PX-100 questions, and puts its own report in between every second."""

    baud = 9600

    def __init__(self, cell: Cell | None = None, clock=time.monotonic) -> None:
        super().__init__(cell, clock)
        self.report_at = clock() + 1.0
        self.heard: list[bytes] = []
        self.deaf = False
        self.obeys_cutoff = True
        self.closed = False

    def report(self) -> bytes:
        v, a = self.state()
        body = b"\x01\x02" + round(v * 10).to_bytes(3, "big") + round(a * 1000).to_bytes(3, "big") + bytes(3) + bytes(4) + bytes(3) + bytes(4) + (28).to_bytes(2, "big") + bytes((0, 0, 0x6F, 0xCA, 0x3C)) + bytes(4)
        body = body[:33].ljust(33, b"\0")
        return b"\xff\x55" + body + bytes([(sum(body) & 0xFF) ^ 0x44])

    def speaks(self) -> list[bytes]:
        if self.deaf or self.clock() < self.report_at:
            return []
        self.report_at = self.clock() + 1.0
        return [self.report()]

    def hears(self, data: bytes) -> list[tuple[float, bytes]]:
        self.heard.append(data)
        if self.deaf or len(data) != 6 or data[:2] != b"\xb1\xb2" or data[5] != 0xB6:
            return []
        code, one, two = data[2:5]
        v, a = self.state()
        if self.obeys_cutoff and self.on and v < self.cutoff:
            self.switch(False)
        if code < 0x10:
            if code == 1:
                self.switch(one == 1)
            elif code == 2:
                self.set = one + two / 100
            elif code == 3:
                self.cutoff = one + two / 100
            elif code == 4:
                self.limit = (one * 256 + two) / 60
            elif code == 5:
                self.mah = self.mwh = 0.0
            return [(0.015, b"\x6f")]
        number = {0x10: int(self.on), 0x11: round(v * 1000), 0x12: round(a * 1000), 0x14: round(self.mah), 0x15: round(self.mwh), 0x16: 31,
                  0x17: round(self.set * 100), 0x18: round(self.cutoff * 100)}.get(code)
        return [] if number is None else [(0.015, b"\xca\xcb" + number.to_bytes(3, "big") + b"\xce\xcf")]


class FakeDl24Usb(LoadBench, Fake):
    """The DL24 as a HID device, firmware 1.1.0: it shows its cut-off and does not obey it, and a change of mode switches it off."""

    def __init__(self, cell: Cell | None = None, clock=time.monotonic, sleep=time.sleep) -> None:
        Fake.__init__(self, clock, sleep)
        LoadBench.__init__(self, cell, clock)
        self.hours = self.minutes = 0
        self.off_at = 0.0
        self.temp = 34.2
        self.refuses = False

    def write(self, data: bytes, report: int = 0) -> None:
        self.check()
        self.written.append(data[:10])
        if len(data) != 64 or data[:3] != b"\x55\x05\x01" or data[8:10] != b"\xee\xff":
            return
        code, d = data[3], data[4:8]
        if self.off_at and self.clock() >= self.off_at:
            self.on, self.off_at = False, 0.0
        if code == 0x05:
            v, a = self.state()
            words = [0] * 14
            words[1], words[2], words[3] = round(v * 1000), round(a * 1000), round(v * a * 1000)
            words[4], words[5], words[6] = 9999991 if not a else round(v / a * 1000), round(self.mwh), round(self.mah * 1000)
            words[7], words[9], words[12] = 30000, round(self.temp * 1000), int(self.on)
            self.later(b"\xaa\x05\x01\x05" + struct.pack("<14I", *words) + struct.pack("<H", 0xA0 if a else 0x20) + b"\xee\xff", 0.002)
        elif code == 0x03:
            out = bytearray(64)
            out[:4] = b"\xaa\x05\x01\x03"
            struct.pack_into(">f", out, 4, self.set)
            struct.pack_into(">f", out, 20, self.cutoff)
            out[48], out[53], out[54] = self.mode, self.hours, self.minutes
            self.later(bytes(out), 0.002)
        elif self.refuses:
            return
        elif code == 0x21:
            self.set, = struct.unpack(">f", d)
        elif code == 0x29:
            self.cutoff, = struct.unpack(">f", d)
        elif code == 0x25:
            self.switch(d[0] == 1)
        elif code == 0x31:
            if d[3] == 1:
                self.hours = d[0]
            else:
                self.minutes = d[0]
            self.limit = self.hours * 60 + self.minutes
        elif 0x47 <= code <= 0x4A:
            self.mode, self.off_at = code - 0x47, self.clock() + 0.25


# The demo ----------------------------------------------------------------------------------------------------------

def demo_gear(cfg: dict) -> Stream:
    """The real driver of a tester, a multimeter or a load, on a fake of it."""
    kind = cfg["kind"]
    if kind == "tester":
        driver = usbtester.UsbTester({**cfg, "model": "fnb58"}, None)
        fake = FakeFnirsi()
        driver.speed = SPEED
        driver.pretend = {"scenes": [[k, v[0]] for k, v in Port5V.SCENES.items()], "pick": fake.circuit.pick, "now": lambda: fake.circuit.scene}
        driver.connect = lambda: _again(fake)
    elif kind == "meter":
        driver = dmm.ScpiDmm({**cfg, "model": "owon-xdm", "transport": "serial", "port": "", "baudrate": 115200}, _Bench(FakeXdm()))
    else:
        fake = FakeDl24Usb()
        driver = eload.HidLoad({**cfg, "model": "dl24-usb", "max_current": 10.0, "max_power": 100.0}, None)
        driver.speed = SPEED
        driver.pretend = {"scenes": [["cell", "Put a Charged Cell In"]], "pick": lambda scene: fake.put_in(Cell(clock=fake.clock)), "now": lambda: ""}
        driver.connect = lambda: _again(fake)
    driver.simulated = True
    return driver


def _again(fake: Fake) -> Fake:
    """The same fake, plugged in once more."""
    fake.out.clear()
    fake.closed = False
    if isinstance(fake, FakeFnirsi):
        fake.started, fake.said = False, []
    return fake


class _Bench:
    """Stands for the drivers' context: one serial port with a fake on it."""

    def __init__(self, device) -> None:
        self.device = device

    def open_serial(self, port: str, baudrate: int, timeout: float):
        return FakeSerial(self.device, baudrate)
