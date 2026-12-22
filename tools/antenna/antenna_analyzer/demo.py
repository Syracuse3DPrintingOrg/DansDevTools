"""A made-up bench: analyzers that talk like the real ones, with real networks on their ports.

/panel?demo=1 runs the whole tool on it, and the tests do too. Each analyzer is a thread behind a pseudo-terminal and
a folder that looks like its place in sysfs, so finding, opening, asking and losing it all go the usual way. What it
says and when follows the firmware named in instruments.py: the echo, the prompt, the mask of scan, error texts, the
error terms a real bridge adds, the step where a NanoVNA changes harmonics, and the V2's FIFO that never stops.
"""

from __future__ import annotations

import cmath
import math
import os
import pty
import random
import select
import shutil
import struct
import tempfile
import threading
import time
import tty
from pathlib import Path

from . import cables, rf
from .bench import Bench
from .instruments import checksum

# Networks ----------------------------------------------------------------------------------------
# Each is a function of frequency in Hz that gives (S11, S21).

ONE = tuple[complex, complex]


def end(z: complex) -> ONE:
    return rf.reflection(z), 0j


class Matrix:
    """A chain of two-ports by its ABCD matrix."""

    def __init__(self, a: complex = 1, b: complex = 0, c: complex = 0, d: complex = 1) -> None:
        self.a, self.b, self.c, self.d = a, b, c, d

    def __mul__(self, o: "Matrix") -> "Matrix":
        return Matrix(self.a * o.a + self.b * o.c, self.a * o.b + self.b * o.d, self.c * o.a + self.d * o.c, self.c * o.b + self.d * o.d)

    def s(self, z0: float = 50.0) -> ONE:
        q = self.a + self.b / z0 + self.c * z0 + self.d
        return (self.a + self.b / z0 - self.c * z0 - self.d) / q, 2 / q

    def into(self, z: complex | None) -> complex:
        """The impedance seen at its input with z at the far end. None is nothing at all: an open."""
        if z is None:
            return self.a / self.c if self.c else complex(1e12)
        return (self.a * z + self.b) / (self.c * z + self.d)


def series(z: complex) -> Matrix:
    return Matrix(b=z)


def shunt(y: complex) -> Matrix:
    return Matrix(c=y)


def line(f: float, length: float, cable: dict, z0: float = 0.0) -> Matrix:
    z = z0 or cable["z"] or 50.0
    db = (cable.get("k1", 1.0) * math.sqrt(f / 1e6) + cable.get("k2", 0.001) * f / 1e6) * length / 100
    g = db / 8.685889638 + 1j * math.tau * f * length / (rf.C * cable["vf"])
    return Matrix(cmath.cosh(g), z * cmath.sinh(g), cmath.sinh(g) / z, cmath.cosh(g))


def whip(f: float, tuned: float, r: float = 44.0, q: float = 9.0, lead: float = 0.12) -> complex:
    """An antenna near its resonance is a resistance with a coil and a capacitor in series, behind a short pigtail."""
    x = f / tuned
    z = r * (0.55 + 0.45 * x * x) + 1j * r * q * (x - 1 / x)
    return line(f, lead, cables.BY_ID["rg174"]).into(z)


def quarter(length: float) -> float:
    """The frequency a wire this long is a quarter wave for."""
    return 0.25 * 0.95 * rf.C / length


def bandpass(f: float, f0: float, width: float, loss: float, floor: float, order: int = 4) -> ONE:
    x = (f / f0 - f0 / f) * f0 / width
    s21 = 10 ** (-loss / 20) / math.sqrt(1 + min(1e24, x ** (2 * order))) * cmath.exp(-1j * order * math.atan(x) - 2j * math.pi * f * 1.5e-9)
    s21 += 10 ** (floor / 20) * cmath.exp(1j * f / 3.1e7)
    size = min(0.98, math.sqrt(max(0.0, 1 - abs(s21) ** 2 * 10 ** (loss / 10))) + 0.05)
    return size * cmath.exp(-1j * math.atan(x) * 2 + 0.4j), s21


CRYSTAL = {"fs": 15_997_300.0, "lm": 6.6e-3, "rm": 11.0, "c0": 4.2e-12}


def crystal(f: float) -> complex:
    w = math.tau * f
    c = CRYSTAL
    cm = 1 / ((math.tau * c["fs"]) ** 2 * c["lm"])
    y = 1 / (c["rm"] + 1j * w * c["lm"] + 1 / (1j * w * cm)) + 1j * w * c["c0"]
    return 1 / y


def coil(f: float, value: float = 100e-9, q: float = 45.0, srf: float = 1.05e9) -> complex:
    w = math.tau * f
    r = math.tau * 250e6 * value / q * math.sqrt(f / 250e6)
    c = 1 / ((math.tau * srf) ** 2 * value)
    return 1 / (1 / (r + 1j * w * value) + 1j * w * c)


def capacitor(f: float, value: float = 22e-12, esr: float = 0.25, srf: float = 1.3e9) -> complex:
    w = math.tau * f
    return esr + 1j * w / ((math.tau * srf) ** 2 * value) + 1 / (1j * w * value)


def held(z: complex, fixture: str) -> ONE:
    return end(z) if fixture == "end" else (series(z) if fixture == "series" else shunt(1 / z)).s()


COAX = cables.BY_ID["lmr240"]
THINGS = [
    # id, name, group, what it reflects and lets through
    ("whip868", "A whip sold as 915 MHz", "Antennas", lambda f, w: end(whip(f, 868.5e6, 46, 13))),
    ("whip915", "A good 915 MHz whip", "Antennas", lambda f, w: end(whip(f, 916e6, 48, 7))),
    ("dual", "A dual band ham antenna", "Antennas", lambda f, w: end(whip(f, 146.2e6, 47, 12) if f < 250e6 else whip(f, 441e6, 42, 14))),
    ("wire", "A wire you are trimming", "Antennas", lambda f, w: end(whip(f, quarter(w.length), 40, 11, 0.03))),
    ("dummy", "A dummy load", "Antennas", lambda f, w: end(51.2 + 1j * math.tau * f * 0.25e-9)),
    ("nothing", "Nothing", "Antennas", lambda f, w: end(1 / (1j * math.tau * f * 40e-15 + 1e-6))),
    ("cable", "12.3 m of LMR-240, open", "Cables", lambda f, w: end(line(f, 12.3, COAX).into(None))),
    ("fault", "8 m of LMR-240 with a crushed spot", "Cables", lambda f, w: end((line(f, 3.4, COAX) * shunt(1j * math.tau * f * 1.6e-12) * line(f, 4.72, COAX)).into(None))),
    ("shorted", "5 m of RG-58, shorted", "Cables", lambda f, w: end(line(f, 5.0, cables.BY_ID["rg58"]).into(1e-3))),
    ("saw", "A 915 MHz filter", "Filters and Amplifiers", lambda f, w: bandpass(f, 915e6, 27e6, 2.1, -52)),
    ("lowpass", "A 30 MHz low pass", "Filters and Amplifiers", lambda f, w: (series(1j * math.tau * f * 164e-9) * shunt(1j * math.tau * f * 170e-12) * series(1j * math.tau * f * 531e-9) * shunt(1j * math.tau * f * 170e-12) * series(1j * math.tau * f * 164e-9)).s()),
    ("amp", "A 20 dB amplifier behind 20 dB", "Filters and Amplifiers", lambda f, w: (0.12 * cmath.exp(-1j * f / 2e8), 10 ** ((20.6 - (f / 2.2e9) ** 2 * 6 - 20) / 20) * cmath.exp(-1j * f / 1.1e8))),
    ("pad", "A 10 dB attenuator", "Filters and Amplifiers", lambda f, w: (0.02 + 0j, 10 ** (-10.05 / 20) * cmath.exp(-1j * f / 2e9))),
    ("coil", "A 100 nH coil", "Parts", lambda f, w: held(coil(f), w.fixture)),
    ("cap", "A 22 pF capacitor", "Parts", lambda f, w: held(capacitor(f), w.fixture)),
    ("xtal", "A 16 MHz crystal", "Parts", lambda f, w: held(crystal(f), "series")),
    ("open", "The open", "Calibration", lambda f, w: (1 + 0j, 0j)),
    ("short", "The short", "Calibration", lambda f, w: (-1 + 0j, 0j)),
    ("load", "The load", "Calibration", lambda f, w: (0j, 0j)),
    ("thru", "The through cable", "Calibration", lambda f, w: (0j, 1 + 0j)),
]
THING = {t[0]: t for t in THINGS}


class World:
    """The bench the made-up analyzers are on: one thing on the VNA's ports, and the air at the tinySA's."""

    def __init__(self, home: Path, pace: float = 1.0) -> None:
        self.home, self.pace = home, pace
        self.sys, self.dev = home / "sys", home / "dev"
        (self.sys / "bus/usb/devices").mkdir(parents=True)
        self.dev.mkdir(parents=True)
        self.on, self.fixture, self.length = "whip868", "end", 0.0
        self.whole = self.length = 0.25 * 0.95 * rf.C / 830e6      # the wire, a tenth too long for 915
        self.fakes: list[Fake] = []
        self.random = random.Random(7)

    def network(self, f: float) -> ONE:
        return THING[self.on][3](f, self)

    def noise(self, size: float) -> complex:
        g = self.random.gauss
        return complex(g(0, size), g(0, size))

    def add(self, fake: "Fake") -> "Fake":
        self.fakes.append(fake)
        fake.plug()
        return fake

    def close(self) -> None:
        for f in self.fakes:
            f.unplug()


# Analyzers ---------------------------------------------------------------------------------------

class Fake:
    """A USB serial device: its folder in sysfs, its pseudo-terminal, and a thread with its firmware."""

    vid, pid, maker, product, serial = "0483", "5740", "", "", ""
    count = 0

    def __init__(self, world: World, path: str = "1-1.2", tty_name: str = "ttyACM0", **more) -> None:
        self.world, self.path, self.tty = world, path, tty_name
        for k, v in more.items():
            setattr(self, k, v)
        self.master = self.slave = -1
        self.thread: threading.Thread | None = None
        self.got: list[bytes] = []
        self.after: int | None = None          # unplugged by itself after so many more bytes
        self.mute = False
        self.closing = threading.Lock()

    @property
    def port(self) -> str:
        return str(self.world.dev / self.tty)

    def plug(self) -> None:
        Fake.count += 1
        dev = self.world.sys / "bus/usb/devices" / self.path
        face = dev / f"{self.path}:1.0" / "tty" / self.tty
        face.mkdir(parents=True)
        for name, text in (("idVendor", self.vid), ("idProduct", self.pid), ("manufacturer", self.maker), ("product", self.product), ("serial", self.serial), ("devnum", str(Fake.count))):
            if text:
                (dev / name).write_text(text + "\n")
        self.master, self.slave = pty.openpty()
        tty.setraw(self.slave)
        self.wake_r, self.wake_w = os.pipe()
        link = Path(self.port)
        link.unlink(missing_ok=True)
        link.symlink_to(os.ttyname(self.slave))
        self.start()
        self.thread = threading.Thread(target=self._live, name=f"fake-{self.path}", daemon=True)
        self.thread.start()

    def unplug(self) -> None:
        shutil.rmtree(self.world.sys / "bus/usb/devices" / self.path, ignore_errors=True)
        Path(self.port).unlink(missing_ok=True)
        with self.closing:
            if self.master >= 0:
                os.write(self.wake_w, b"x")
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(3)
        self._shut()

    def _shut(self) -> None:
        with self.closing:
            if self.master >= 0:
                for fd in (self.master, self.slave, self.wake_r, self.wake_w):
                    os.close(fd)
            self.master = self.slave = -1

    def _live(self) -> None:
        while True:
            try:
                ready, _, _ = select.select([self.master, self.wake_r], [], [])
                if self.wake_r in ready:
                    return
                data = os.read(self.master, 4096)
            except OSError:
                return
            self.got.append(data)
            if not self.mute:
                try:
                    self.hear(data)
                except (OSError, ConnectionError):
                    return

    def say(self, data: bytes) -> None:
        if self.after is not None:
            data = data[:self.after]
            self.after -= len(data)
        while data:
            _, ready, _ = select.select([], [self.master], [], 5)
            stop, _, _ = select.select([self.wake_r], [], [], 0)
            if stop or not ready:
                raise ConnectionError
            data = data[os.write(self.master, data[:1024]):]
        if self.after == 0:
            self.after = None
            shutil.rmtree(self.world.sys / "bus/usb/devices" / self.path, ignore_errors=True)
            Path(self.port).unlink(missing_ok=True)
            time.sleep(0.02)
            self._shut()
            raise ConnectionError

    def rest(self, seconds: float) -> None:
        if seconds * self.world.pace > 0.0005:
            time.sleep(seconds * self.world.pace)

    def start(self) -> None:
        pass

    def hear(self, data: bytes) -> None:
        raise NotImplementedError


class FakeShell(Fake):
    """The shell of ChibiOS as these firmwares have it: each byte is echoed, and only a carriage return counts."""

    commands: dict[str, str] = {}

    def start(self) -> None:
        self.line = bytearray()

    def hear(self, data: bytes) -> None:
        for c in data:
            if c == 13:
                line, self.line = self.line.decode("ascii", "replace"), bytearray()
                self.say(b"\r\n")
                self.run(line)
                self.say(b"ch> ")
            elif c in (8, 127):
                if self.line:
                    self.line.pop()
                    self.say(b"\x08 \x08")
            elif c >= 32 and len(self.line) < 63:
                self.line.append(c)
                self.say(bytes([c]))

    def tell(self, *lines: str) -> None:
        self.say("".join(x + "\r\n" for x in lines).encode())

    def run(self, line: str) -> None:
        words = line.split()
        if not words:
            return
        if len(words) > 5:
            self.tell("too many arguments, max 4")
            return
        do = getattr(self, "do_" + words[0], None)
        if words[0] not in self.commands or do is None:
            self.tell(f"{words[0]}?")
            return
        do(*words[1:])

    def do_help(self, *a) -> None:
        self.tell("Commands: " + " ".join(self.commands))


class FakeNanoVna(FakeShell):
    """A NanoVNA-H4 with DiSlord's firmware, or older ones with fewer commands and points."""

    maker, product, serial = "nanovna.com", "NanoVNA-H4", ""
    points = 401
    mask = True                 # scan takes a mask, since firmware 0.7.1
    dislord = True
    bw, applied = 0, False      # IF bandwidth as it numbers it, and whether its own calibration is on
    info = ["Board: NanoVNA-H 4", "2019-2024 Copyright @DiSlord (based on @edy555 source)", "Licensed under GPL.", "  https://github.com/DiSlord/NanoVNA-D", "Donate support:", "  WebMoney: Z313822869119",
            "Version: 1.2.52 [p:401, IF:12k, ADC:192k, Lcd:480x320]", "Build Time: Jul  9 2026 - 20:54:06", "Architecture: ARMv7E-M Core Variant: Cortex-M4F", "Platform: STM32F303xC Analog & DSP"]
    version = "1.2.52"
    commands = dict.fromkeys("scan scan_bin data frequencies freq sweep power bandwidth saveconfig clearconfig pause resume cal save recall trace marker edelay capture vbat reset smooth threshold help info version".split(), "")

    def start(self) -> None:
        super().start()
        self.steps, self.kept, self.saved = set(), None, None
        self.f0, self.f1, self.n, self.delay, self.last = 50_000, 900_000_000, self.points, 0.0, None
        self.running = True

    # What its bridge does to a reading.
    def terms(self, f: float) -> tuple[complex, complex, complex, complex, complex]:
        g = f / 1e9
        band = 1 + sum(1 for k in (1, 3, 5, 7) if f >= 300_000_100 * k)
        e00 = (0.02 + 0.035 * g) * cmath.exp(-3j * g)
        e11 = (0.03 + 0.05 * g) * cmath.exp(2.2j * g)
        track = (0.96 - 0.09 * band * g ** 0.5) * cmath.exp(-1.35j * g * 2)
        through = (0.88 - 0.05 * band) * cmath.exp(-2.1j * g * 2)
        return e00, e11, track, through, 1e-5 * cmath.exp(5j * g)

    def measure(self, f: float) -> ONE:
        e00, e11, track, through, leak = self.terms(f)
        s11, s21 = self.world.network(f)
        size = 1.3e-4 * (1 + 4 * f / 1e9) / math.sqrt(1 + self.bw / 4)
        a = e00 + track * s11 / (1 - e11 * s11) + self.world.noise(size)
        b = leak + through * s21 / (1 - e11 * s11) + self.world.noise(size / 3)
        if self.applied:
            d = a - e00
            a = d / (track + d * e11)
            b = (b - leak) / through * (1 - e11 * a)
        return a, b

    def do_info(self) -> None:
        self.tell(*self.info)

    def do_version(self) -> None:
        self.tell(self.version)

    def do_vbat(self) -> None:
        self.tell("4012 mV")

    def do_threshold(self, *a) -> None:
        self.tell("usage: threshold {frequency in harmonic mode}", "current: 300000100")

    def do_edelay(self, *a) -> None:
        if a:
            self.delay = float(a[-1])
        else:
            self.tell(f"{self.delay:f}")

    def do_bandwidth(self, *a) -> None:
        if not self.dislord:
            if a and a[0] in ("1000", "300", "100", "30", "10"):
                self.bw = {"1000": 0, "300": 3, "100": 9, "30": 33, "10": 99}[a[0]]
            else:
                self.tell("usage: bandwidth {1000|300|100|30|10}")
            return
        if a:
            self.bw = int(a[0])
        self.tell(f"bandwidth {self.bw} ({4000 // (self.bw + 1)}Hz)")

    def do_cal(self, *a) -> None:
        names = ["load", "open", "short", "thru", "isoln"]
        if not a:
            on = [n for n in names if n in self.steps] + (["Es", "Er", "Et"] if self.kept else []) + (["cal'ed"] if self.applied else [])
            self.tell("".join(x + " " for x in on))
        elif a[0] in names:
            self.rest(0.4)
            self.steps.add(a[0])
        elif a[0] == "done":
            self.applied, self.kept = True, True
        elif a[0] in ("on", "off"):
            self.applied = a[0] == "on"
        elif a[0] == "reset":
            self.applied, self.steps, self.kept = False, set(), None
        else:
            self.tell("usage: cal [load|open|short|thru|isoln|done|on|off|reset]")

    def do_save(self, *a) -> None:
        if a and a[0].isdigit() and int(a[0]) < 5:
            self.saved = int(a[0])
        else:
            self.tell("usage: save 0..4")

    def do_sweep(self, *a) -> None:
        if a:
            self.f0, self.f1 = int(a[0]), int(a[1])
            self.n = min(self.points, int(a[2])) if len(a) > 2 else self.n
        else:
            self.tell(f"{self.f0} {self.f1} {self.n}")

    def do_resume(self) -> None:
        self.running = True

    def do_pause(self) -> None:
        self.running = False

    def do_scan(self, *a) -> None:
        if not 2 <= len(a) <= 4:
            self.tell("usage: scan {start(Hz)} {stop(Hz)} [points] [outmask]")
            return
        start, stop = int(a[0]), int(a[1])
        if not start or not stop or start > stop:
            self.tell("frequency range is invalid")
            return
        n = int(a[2]) if len(a) > 2 else self.n
        if not 0 < n <= self.points:
            self.tell(f"sweep points exceeds range {self.points}")
            return
        self.running = False
        if self.dislord:
            self.n = n                                 # it keeps these points for its own sweep too
        mask = int(a[3]) if len(a) > 3 and self.mask else 0
        was = self.applied
        if mask & 8 and self.dislord:
            self.applied = False
        span, k = stop - start, max(1, n - 1)
        freqs = [start + span // k * i + (k // 2 + span % k * i) // k for i in range(n)]
        self.last = [(f, *self.measure(f)) for f in freqs]
        self.applied = was
        self.rest(n * 0.0006 * (1 + self.bw / 6))
        if mask:
            out = []
            for f, s, t in self.last:
                out.append((f"{f} " if mask & 1 else "") + (f"{s.real:f} {s.imag:f} " if mask & 2 else "") + (f"{t.real:f} {t.imag:f} " if mask & 4 else ""))
            self.tell(*out)

    def do_frequencies(self) -> None:
        self.tell(*[str(x[0]) for x in self.last or []])

    def do_data(self, *a) -> None:
        k = int(a[0]) if a else 0
        self.tell(*[f"{x[1 + k].real:f} {x[1 + k].imag:f}" for x in self.last or []])


class FakeOldNanoVna(FakeNanoVna):
    """The original of 2019: no name on USB, 101 points, no mask."""

    maker, product, serial = "STMicroelectronics", "ChibiOS/RT Virtual COM Port", "400"
    points, mask, dislord, version = 101, False, False, "0.5.0"
    info = ["NanoVNA", "2016-2020 Copyright @edy555", "Licensed under GPL. See: https://github.com/ttrftech/NanoVNA", "Version: 0.5.0", "Build Time: Nov 12 2020 - 06:02:21"]


class FakeOther(FakeShell):
    """Some other STM32 board on the same USB id. It has a console, but it measures nothing."""

    maker, product = "STMicroelectronics", "STM32 Virtual ComPort"
    commands = {"help": "", "led": ""}

    def do_led(self, *a) -> None:
        pass

    def hear(self, data: bytes) -> None:
        if b"\r" in data:
            self.say(b"\r\nERROR: unknown command\r\n> ")


class FakeV2(Fake):
    """A NanoVNA V2 Plus4: registers, and a FIFO of 128 values that goes on filling and drops what does not fit."""

    vid, pid, maker, product, serial = "04b4", "0008", "NanoRFE", "NanoVNA_V2", "0"
    board, firmware, sums = 4, (1, 3), True

    def start(self) -> None:
        self.reg = bytearray(256)
        self.reg[0xF0], self.reg[0xF1], self.reg[0xF2] = 2, 1, self.board
        self.reg[0xF3], self.reg[0xF4] = self.firmware
        self.pending = bytearray()
        self.index = self.turn = 0
        self.fifo: list[bytes] = []
        self.usb_mode = False

    LENGTHS = {0x00: 1, 0x0D: 1, 0x10: 2, 0x11: 2, 0x12: 2, 0x18: 3, 0x20: 3, 0x21: 4, 0x22: 6, 0x23: 10}

    def hear(self, data: bytes) -> None:
        self.pending += data
        while self.pending:
            op = self.pending[0]
            need = self.LENGTHS.get(op, 1)
            if len(self.pending) < need:
                return
            cmd = bytes(self.pending[:need])
            del self.pending[:need]
            if op == 0x0D:
                self.say(b"2")
            elif op in (0x10, 0x11, 0x12):
                n = 1 << (op - 0x10)
                self.say(bytes(self.reg[cmd[1]:cmd[1] + n]))
            elif op == 0x18 and cmd[1] == 0x30:
                self.usb_mode = True
                self.read(cmd[2])
            elif op in (0x20, 0x21, 0x22, 0x23):
                at = cmd[1]
                self.reg[at:at + need - 2] = cmd[2:]
                self.usb_mode = True
                if at in (0x00, 0x10, 0x20, 0x22):
                    self.index = self.turn = 0         # a new sweep starts at its beginning
                    self.fifo.clear()
                    self.run_on(20)
                elif at == 0x30:
                    self.fifo.clear()
                    self.run_on(3)                      # by the time the host asks, the sweep has gone on
                elif at == 0x26 and cmd[2] == 2:
                    self.usb_mode = False

    def terms(self, f: float) -> tuple[complex, complex, complex, complex, complex]:
        g = f / 1e9
        return (0.015 + 0.02 * g) * cmath.exp(1j * g), (0.05 + 0.03 * g) * cmath.exp(-2j * g), (0.97 - 0.06 * g) * cmath.exp(-1.2j * g), (0.70 - 0.05 * g) * cmath.exp(5.3j * g), 2e-5 + 0j

    def value(self) -> bytes:
        start, step = struct.unpack_from("<Q", self.reg, 0)[0], struct.unpack_from("<Q", self.reg, 0x10)[0]
        points, each = struct.unpack_from("<HH", self.reg, 0x20)
        f = max(1, start + step * self.index)
        e00, e11, track, through, leak = self.terms(f)
        s11, s21 = self.world.network(f)
        a = e00 + track * s11 / (1 - e11 * s11) + self.world.noise(1e-4)
        b = leak + through * s21 / (1 - e11 * s11) + self.world.noise(3e-5)
        if self.firmware <= (1, 1) and self.index == 0:
            b = 0.3 + 0.1j                                   # the wrong first value of the early firmware
        turn = cmath.exp(1j * self.world.random.random() * math.tau) * 2 ** 28   # "at a random phase", says the manual
        parts = [v for c in (turn, a * turn, b * turn) for v in (round(c.real), round(c.imag))]
        rec = struct.pack("<iiiiiiH", *parts, self.index) + bytes(5)
        rec += bytes([checksum(rec + b"\0")]) if self.sums else b"\0"
        self.turn += 1
        if self.turn >= max(1, each):
            self.turn, self.index = 0, (self.index + 1) % max(1, points)
        return rec

    def run_on(self, n: int) -> None:
        for _ in range(n):
            v = self.value()
            if len(self.fifo) < 127:
                self.fifo.append(v)

    def read(self, count: int) -> None:
        out = bytearray()
        for _ in range(count):
            if not self.fifo:
                self.run_on(1)
            out += self.fifo.pop(0)
        self.rest(count * 0.0009)
        self.say(bytes(out))
        self.run_on(5)


class FakeLite(FakeV2):
    maker, product, board, firmware = "zeenko", "LiteVNA", 2, (2, 2)

    def start(self) -> None:
        super().start()
        struct.pack_into("<H", self.reg, 0x5C, 3985)


# What is on the air near the demo's tinySA: MHz, dBm at the plug, how wide in MHz, how often it is there.
AIR = [(88.7, -58, 0.18, 1), (91.3, -44, 0.18, 1), (93.9, -61, 0.18, 1), (95.7, -39, 0.18, 1), (99.5, -66, 0.18, 1), (101.9, -52, 0.18, 1), (106.5, -57, 0.18, 1), (162.55, -78, 0.02, 1), (462.5625, -71, 0.012, 0.3),
       (433.92, -49, 0.06, 0.35), (507, -72, 5.4, 1), (563, -66, 5.4, 1), (634, -63, 18, 1), (739, -57, 9, 1), (751, -60, 9, 1), (881, -62, 9, 1), (906.875, -54, 0.24, 0.3), (914, -60, 0.4, 0.2), (1090, -61, 1.5, 0.5),
       (1967, -64, 14, 1), (2140, -67, 18, 1), (2437, -51, 17, 0.6), (2412, -63, 17, 0.5), (2480, -58, 1.2, 0.5), (5805, -66, 70, 0.6)]


class FakeTinySa(FakeShell):
    """A tinySA Ultra, or the small one with two inputs."""

    vid, pid, maker, product, serial = "1781", "0a44", "tinysa.org", "tinySA4", "5E3A19C4"
    ultra, points = True, 450
    version = "tinySA4_v1.4-321-gd17726a"
    hardware = "HW Version:V0.5.4 max2871"
    air = True
    commands = dict.fromkeys("version reset freq data scan sweep pause resume capture vbat help info mode output level modulation rbw attenuate ultra trigger scanraw selftest".split(), "")

    def start(self) -> None:
        super().start()
        self.mode, self.out, self.f, self.db, self.mod, self.rbw_, self.wide, self.att = "low input", False, 10_000_000, -30.0, "off", 0.0, False, "auto"
        self.keypad = False
        self.running = True

    def run(self, line: str) -> None:
        if self.keypad and line.split()[:1] and line.split()[0] in ("scan", "sweep", "mode", "rbw", "attenuate", "level", "vbat"):
            self.tell("keypad active")
            return
        super().run(line)

    def do_help(self, *a) -> None:
        self.tell("commands: " + " ".join(self.commands), "Other commands: menu text")

    def do_info(self) -> None:
        self.tell("tinySA ULTRA" if self.ultra else "tinySA v0.3", "2019-2026 Copyright @Erik Kaashoek", "2016-2020 Copyright @edy555", "SW licensed under GPL. See: https://github.com/erikkaashoek/tinySA", f"Version: {self.version}")

    def do_version(self) -> None:
        self.tell(self.version, *([self.hardware] if self.ultra else []))

    def do_vbat(self) -> None:
        self.tell("3874 mV")

    def do_mode(self, *a) -> None:
        text = " ".join(a)
        if text not in ("low input", "low output") + (() if self.ultra else ("high input", "high output")):
            self.tell("usage: mode low|high input|output")
            return
        self.mode = text
        if "output" in text:
            self.out = True                       # it starts to send as soon as it is a generator

    def do_output(self, *a) -> None:
        self.out = a[0] == "on"

    def do_level(self, *a) -> None:
        self.db = float(a[0])

    def do_modulation(self, *a) -> None:
        self.mod = a[0]

    def do_rbw(self, *a) -> None:
        self.rbw_ = 0.0 if a[0] == "auto" else float(a[0])

    def do_attenuate(self, *a) -> None:
        self.att = a[0]

    def do_ultra(self, *a) -> None:
        self.wide = a[0] == "on"

    def do_resume(self) -> None:
        self.running = True

    def do_sweep(self, *a) -> None:
        if a[:1] == ("cw",):
            self.f = int(a[1])

    def do_scan(self, *a) -> None:
        start, stop = int(a[0]), int(a[1])
        n, mask = int(a[2]), int(a[3]) if len(a) > 3 else 0
        if start > stop:
            self.tell("frequency range is invalid")
            return
        if not 2 <= n <= self.points:
            self.tell(f"sweep points exceeds range {self.points}")
            return
        self.running = False
        step = (stop - start) / (n - 1)
        width = self.rbw_ * 1000 or max(3000.0, min(850_000.0, step * 1.5))
        floor = -174 + 10 * math.log10(width) + (9 if self.ultra else 14)
        r = self.world.random
        here = [x for x in AIR if r.random() < x[3]] if self.air else []
        out = []
        for i in range(n):
            f = start + step * i
            p = 10 ** ((floor + r.gauss(0, 1.8)) / 10)
            if not self.ultra or f <= 800e6 or self.wide:
                for mhz, db, wide, _ in here:
                    d = abs(f / 1e6 - mhz) - wide / 2
                    w = width / 1e6
                    if d < 6 * w + wide:
                        x = max(0.0, d) / w
                        p += 10 ** ((db - 12 * x * x if x < 2.2 else db - 58 - 4 * x) / 10) * (0.5 + r.random())
            out.append(10 * math.log10(p))
        self.rest(n * 0.0008)
        if mask:
            self.tell(*[f"{start + step * i:.0f} {self.exponent(v)} 0.000000000 " for i, v in enumerate(out)])

    @staticmethod
    def exponent(v: float) -> str:
        """Its own %e, which has no carry: a ten in front comes out as the character after 9."""
        text = f"{v:.6e}"
        return text.replace("-1.000000e+02", "-:.000000e+01")


class FakeSmallTinySa(FakeTinySa):
    vid, pid, product, serial = "0483", "5740", "tinySA", ""
    ultra, points, version = False, 290, "tinySA_v1.4-321-gd17726a"
    commands = dict.fromkeys("version reset freq data scan sweep pause resume capture vbat help info mode output level modulation rbw attenuate trigger scanraw selftest".split(), "")


# The demo ----------------------------------------------------------------------------------------

class Demo:
    """A bench of its own with a NanoVNA-H4 and a tinySA Ultra plugged in. It ends when nobody has looked for a while."""

    REST = 600.0

    def __init__(self) -> None:
        self.home = Path(tempfile.mkdtemp(prefix="antenna-demo-"))
        self.world = World(self.home)
        self.vna = self.world.add(FakeNanoVna(self.world))
        self.world.add(FakeTinySa(self.world, "1-1.3", "ttyACM1"))
        self.bench = Bench(self.home / "state", self.world.sys, self.world.dev)
        self.touched = time.monotonic()
        self._calibrated()

    def _calibrated(self) -> None:
        """Somebody calibrated it this morning, over all it reaches."""
        from . import cal
        freqs = rf.grid(1_000_000, 1_500_000_000, 801)
        raw: dict[str, list[complex]] = {}
        was = self.world.on
        for step in ("open", "short", "load", "thru"):
            self.world.on = step
            got = [self.vna.measure(f) for f in freqs]
            if step == "thru":
                raw["thru"], raw["thru_s11"] = [g[1] for g in got], [g[0] for g in got]
            else:
                raw[step] = [g[0] for g in got]
        self.world.on = was
        c = cal.Calibration(freqs, raw, id="d" * 12, name="Everything, this morning", made=time.time() - 5 * 3600, model="NanoVNA-H4", breaks=[300_000_100 * k for k in (1, 3)])
        self.bench.cals[c.id] = c

    def touch(self) -> "Demo":
        self.touched = time.monotonic()
        return self

    @property
    def old(self) -> bool:
        return time.monotonic() - self.touched > self.REST

    def about(self) -> dict:
        w = self.world
        return {"on": w.on, "name": THING[w.on][1], "analyzer": self.vna.product if self.vna.master >= 0 else "", "things": [{"id": t[0], "name": t[1], "group": t[2]} for t in THINGS],
                "length": round(w.length * 1000, 1)}

    def put(self, on: str | None = None, fixture: str | None = None, cut: float | None = None, fresh: bool = False, plug: bool | None = None, analyzer: str | None = None) -> dict:
        w = self.world
        if on in THING:
            w.on = on
        if fixture in ("end", "series", "shunt"):
            w.fixture = fixture
        if fresh:
            w.length = w.whole
        if cut:
            # A hand with a cutter: a little more or less than was asked.
            w.length = max(0.02, w.length - max(0.0, min(0.05, cut)) * (1 + 0.06 * math.sin(w.length * 9000)))
        if analyzer in ("h4", "v2", "lite") and self.vna.master >= 0:
            self.vna.unplug()
            w.fakes.remove(self.vna)
            self.vna = w.add({"h4": FakeNanoVna, "v2": FakeV2, "lite": FakeLite}[analyzer](w))
        if plug is False:
            self.vna.unplug()
        elif plug and self.vna.master < 0:
            self.vna.plug()
        return self.about()

    def close(self) -> None:
        self.bench.close()
        self.world.close()
        shutil.rmtree(self.home, ignore_errors=True)

