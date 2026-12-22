"""The sensors themselves: each reads its pictures its own way and hands over the same thing, a Frame.

A picture is a height x width array of temperatures in C, the way a person behind the camera sees the scene.
"""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass

import numpy as np

from . import mlx90640 as m40
from . import mlx90641 as m41
from .i2c import BusError, NoAnswer, read_words, write_word
from .radiometry import reemit


class SensorError(Exception):
    """The sensor cannot be used. Its text is for the person."""


class Silent(SensorError):
    """The sensor answers, and sends no new picture."""


@dataclass
class Frame:
    t: float                     # unix seconds
    picture: np.ndarray          # C, height x width
    fresh: np.ndarray | None     # which points this frame measured, or None for all of them
    ambient: float               # the sensor itself, C
    reflected: float             # what the surroundings were taken to be, C


class Sensor:
    kind = title = ""
    width = height = 1
    lenses: dict[str, tuple[float, float]] = {}      # name: field of view, degrees across and down
    lens_help = ""
    low, high = -40.0, 300.0                         # what it can measure
    accuracy = ""
    noise = 0.15                                     # C at one picture a second
    flicker = None                                   # how much more or less than that each point has, as a picture
    band = None                                      # B and F of Planck's formula, when the sensor says them (radiometry.reemit)
    warmup = 0.0                                     # seconds after power before it is as good as it gets
    bus = ""

    rate = 1.0                                       # updates a second, now
    limit = ""                                       # what holds the rate back, in words

    def open(self) -> None: ...
    def close(self) -> None: ...
    def set_speed(self, speed: str) -> None: ...
    def read(self, emissivity: float, reflected: float | None, stop) -> Frame | None: ...

    def facts(self) -> dict:
        return {"kind": self.kind, "title": self.title, "width": self.width, "height": self.height, "lenses": list(self.lenses),
                "lens_help": self.lens_help, "low": self.low, "high": self.high, "accuracy": self.accuracy, "bus": self.bus}


# How many subpages a second each choice asks for. More of them are noisier: the noise grows with the root of the rate.
SPEEDS = {"steady": 2.0, "normal": 8.0, "fast": 16.0}


class _Melexis(Sensor):
    """What the MLX90640 and the MLX90641 share: the registers, the subpages and the timing."""

    lenses = {"55": (55.0, 35.0), "110": (110.0, 75.0)}
    lens_help = "The third letter on the metal can tells: B is the 55 degree lens, A the 110 degree one."
    warmup = 240.0
    module = m40

    def __init__(self, bus, address: int = 0x33, clock_hz: int = 100_000, sleep=time.sleep, clock=time.monotonic, wall=time.time) -> None:
        self.line, self.address, self.clock_hz = bus, address, clock_hz
        self.sleep, self.clock, self.wall = sleep, clock, wall
        self.speed, self.rate, self.next = "normal", 4.0, 0.0
        self.took: list[float] = []
        self.torn, self.good, self.recent = 0, 0, []
        self.flat: np.ndarray | None = None
        self.seen: set[int] = set()
        self.cp: dict[int, float] = {}
        self.cal = None

    # Setting up ------------------------------------------------------------------------------

    def calibration(self) -> list[int]:
        began = self.clock()
        raw = read_words(self.line, self.address, m40.EEPROM, m40.EEPROM_WORDS)
        self.took = [self.clock() - began]
        return [int.from_bytes(raw[i:i + 2], "big") for i in range(0, len(raw), 2)]

    def open(self) -> None:
        words = self.calibration()
        if self.clock_hz > 400_000 and self.calibration() != words:
            # Datasheet table 5, note 5: the calibration memory is good for 400 kHz only.
            raise SensorError("The calibration of the sensor reads differently each time. The I2C bus is too fast for it: set it to 400000.")
        self.cal = self.module.Calibration(words)
        why = self.cal.problem()
        if why:
            raise SensorError(f"This looks like a Melexis sensor, but {why}. Check that the wires are short and the supply is 3.3 V.")
        # The flicker of a point goes against its sensitivity, which falls towards the corners.
        share = np.median(self.cal.alpha) / np.maximum(self.cal.alpha, np.median(self.cal.alpha) / 8)
        self.flicker = np.fliplr(share.reshape(self.height, self.width)).astype(np.float32)
        self.set_speed(self.speed)

    def fastest(self) -> float:
        """The highest rate at which a picture is read before the next one lands on it."""
        need = statistics.median(self.took) * 1.25 + 0.004
        return max((r for r in m40.RATES if r <= 32 and 1 / r > need), default=0.5)

    def set_speed(self, speed: str) -> None:
        self.speed = speed if speed in SPEEDS else "normal"
        want, can = SPEEDS[self.speed], self.fastest()
        self.set_rate(min(want, can))
        self.limit = "bus" if can < want else ""

    def set_rate(self, rate: float) -> None:
        self.rate = rate
        raw = self.line.transfer(self.address, m40.CONTROL.to_bytes(2, "big"), 2)
        # Subpages on, no holding back, 18 bits, and the reading pattern it was calibrated in (figure 12). This is a
        # register: it is gone when the sensor loses its power. Its memory is never written.
        value = int.from_bytes(raw, "big") & 0xE000 | self.pattern() | 2 << 10 | m40.RATES.index(rate) << 7 | 1
        write_word(self.line, self.address, m40.CONTROL, value)
        write_word(self.line, self.address, m40.STATUS, m40.CLEAR)
        self.next, self.seen, self.recent = self.clock() + 0.5 / rate, set(), []

    def pattern(self) -> int:
        return 0x1000 if self.cal.chess else 0

    def status(self) -> int:
        return int.from_bytes(self.line.transfer(self.address, m40.STATUS.to_bytes(2, "big"), 2), "big")

    # Pictures ----------------------------------------------------------------------------------

    def read(self, emissivity: float, reflected: float | None, stop) -> Frame | None:
        """The next picture, waited for. None when stop is set, or when what came was spoilt."""
        end = self.clock() + 2.5 / self.rate + 0.6
        while not stop():
            wait = self.next - self.clock()
            if wait > 0:
                self.sleep(min(wait, 0.25))
                continue
            status = self.status()
            if status & m40.NEW_DATA:
                return self.fetch(status & 7, emissivity, reflected)
            if self.clock() > end:
                raise Silent("The sensor answers, but it has stopped measuring. Unplug it and plug it in again.")
            self.next = self.clock() + min(0.02, 0.08 / self.rate)
        return None

    def fetch(self, subpage: int, emissivity: float, reflected: float | None) -> Frame | None:
        write_word(self.line, self.address, m40.STATUS, m40.CLEAR)
        began = self.clock()
        words = self.words(subpage)
        control = int.from_bytes(self.line.transfer(self.address, m40.CONTROL.to_bytes(2, "big"), 2), "big")
        self.took = (self.took + [self.clock() - began])[-9:]
        # A picture that arrives while the last one is being read lands on top of it, and nothing says so but the bit
        # that was just cleared. What was read is then half of one and half of the other.
        torn = bool(self.status() & m40.NEW_DATA) or subpage > 1 or self.module.spoilt(*self.whole(words, subpage))
        self.next = began + (0.1 if torn else 0.85) / self.rate
        self.recent = (self.recent + [torn])[-12:]
        if torn:
            self.torn += 1
            if sum(self.recent) >= 4 and self.rate > 1:
                self.set_rate(self.rate / 2)
                self.limit = "bus"
            return None
        self.good += 1
        return self.work_out(words, control, subpage, emissivity, reflected)

    def smooth_cp(self, subpage: int, value: float) -> float:
        # 11.2.2.6.1: the compensation pixel is one noisy reading that would move the whole picture. Averaged over 16.
        was = self.cp.get(subpage)
        self.cp[subpage] = value if was is None else was + (value - was) / 16
        return self.cp[subpage]


class Mlx90640(_Melexis):
    kind, title = "mlx90640", "MLX90640"
    width, height = m40.WIDTH, m40.HEIGHT
    low, high = -40.0, 300.0
    accuracy = "Within 1 to 2 \u00b0C in the middle of the picture, more in the corners"
    noise = 0.14

    def words(self, subpage: int) -> np.ndarray:
        raw = read_words(self.line, self.address, m40.RAM, m40.PIXELS + m40.AUX_WORDS)
        return np.frombuffer(raw, dtype=">u2").astype(np.int64)

    def whole(self, words, subpage):
        return words, subpage

    def work_out(self, words, control, subpage, emissivity, reflected) -> Frame | None:
        cal, cp = self.cal, None
        if cal.tgc:
            ta, vdd = m40.ambient(cal, words, control), m40.supply(cal, words, control)
            cp = self.smooth_cp(subpage, m40.compensation(cal, words, control, ta, vdd)[subpage])
        at, to, ta, _ = m40.temperatures(cal, words, control, subpage, emissivity, reflected, cp)
        if self.flat is None:
            self.flat = np.full(m40.PIXELS, 25.0)
        self.flat[at] = to
        m40.mend(cal, self.flat, bool(control & 0x1000))
        self.seen.add(subpage)
        if len(self.seen) < 2:
            return None                              # half a picture yet
        fresh = np.zeros(m40.PIXELS, dtype=bool)
        fresh[at] = True
        shape = (m40.HEIGHT, m40.WIDTH)
        # Datasheet figure 3: seen from behind the sensor, column 1 is on the right.
        return Frame(self.wall(), np.fliplr(self.flat.reshape(shape)).astype(np.float32), np.fliplr(fresh.reshape(shape)), ta,
                     ta - m40.REFLECTED_BELOW if reflected is None else reflected)


class Mlx90641(_Melexis):
    kind, title = "mlx90641", "MLX90641"
    width, height = m41.WIDTH, m41.HEIGHT
    low, high = -40.0, 300.0
    accuracy = "Within 1 to 2 \u00b0C in the middle of the picture"
    noise = 0.1
    module = m41

    def pattern(self) -> int:
        return 0                                     # its default, and what it is calibrated in: rows in turn

    def words(self, subpage: int) -> np.ndarray:
        rows = [read_words(self.line, self.address, m40.RAM + 0x40 * i + 0x20 * (subpage & 1), 32) for i in range(6)]    # figure 13
        raw = b"".join(rows) + read_words(self.line, self.address, m41.AUX, m41.AUX_WORDS)
        return np.frombuffer(raw, dtype=">u2").astype(np.int64)

    def whole(self, words, subpage):
        return (words,)

    def work_out(self, words, control, subpage, emissivity, reflected) -> Frame | None:
        cal, cp = self.cal, None
        if cal.tgc:
            cp = self.smooth_cp(0, m41.compensation(cal, words, m41.ambient(cal, words, control), m41.supply(cal, words, control)))
        to, ta, _ = m41.temperatures(cal, words, control, subpage, emissivity, reflected, cp)
        m41.mend(cal, to)
        return Frame(self.wall(), np.fliplr(to.reshape(m41.HEIGHT, m41.WIDTH)).astype(np.float32), None, ta,
                     ta - m41.REFLECTED_BELOW if reflected is None else reflected)


class Amg8833(Sensor):
    """Panasonic's Grid-EYE, 8 x 8. Registers and number formats from its specification, sections 4-8 (9) and (11)."""

    kind, title = "amg8833", "AMG8833 Grid-EYE"
    width = height = 8
    lenses = {"60": (60.0, 60.0)}
    low, high = 0.0, 80.0
    accuracy = "Within 2.5 \u00b0C"
    noise, warmup = 0.1, 15.0

    def __init__(self, bus, address: int = 0x69, sleep=time.sleep, clock=time.monotonic, wall=time.time) -> None:
        self.line, self.address, self.sleep, self.clock, self.wall = bus, address, sleep, clock, wall
        self.next, self.rate = 0.0, 8.0

    def open(self) -> None:
        if self.line.transfer(self.address, b"\x00", 1)[0] not in (0x00,):
            raise SensorError("The Grid-EYE is asleep. Unplug it and plug it in again.")

    def set_speed(self, speed: str) -> None:
        self.rate = {"steady": 2.0, "normal": 8.0, "fast": 10.0}.get(speed, 8.0)

    def read(self, emissivity: float, reflected: float | None, stop) -> Frame | None:
        while self.clock() < self.next:
            if stop():
                return None
            self.sleep(min(0.25, max(0.0, self.next - self.clock())))
        self.next = self.clock() + 1 / self.rate
        ambient = thermistor(self.line.transfer(self.address, b"\x0e", 2))
        picture = grid(self.line.transfer(self.address, b"\x80", 128))
        around = ambient if reflected is None else reflected
        return Frame(self.wall(), reemit(picture, 1.0, around, emissivity, around).astype(np.float32), None, ambient, around)


def thermistor(raw: bytes) -> float:
    """12 bits, a sign and a size (not two's complement), 1/16 C each."""
    word = raw[0] | raw[1] << 8
    return (word & 0x7FF) * (-0.0625 if word & 0x800 else 0.0625)


def grid(raw: bytes) -> np.ndarray:
    """64 numbers of 12 bits, two's complement, 1/4 C each. Pixel 64 is at the top left, pixel 1 at the bottom right."""
    words = np.frombuffer(raw, dtype="<u2").astype(np.int32)
    return (((words & 0xFFF) ^ 0x800) - 0x800)[::-1].reshape(8, 8) * 0.25


def is_grid_eye(bus, address: int) -> bool:
    """Whether the part at 0x68 or 0x69 is a Grid-EYE, by reading only. It has no register with a name in it, and clocks
    and motion sensors live at the same addresses, so what is asked is whether everything it says could be true: 64
    temperatures with the four unused bits at 0, close to one another and to its own thermometer."""
    try:
        raw, own = bus.transfer(address, b"\x80", 128), bus.transfer(address, b"\x0e", 2)
    except BusError:
        return False
    if any(high & 0xF0 for high in raw[1::2]) or own[1] & 0xF0:
        return False
    own_t, seen = thermistor(own), grid(raw)
    return -20 <= own_t <= 85 and own_t != 0 and bool(np.any(seen)) and abs(float(np.median(seen)) - own_t) < 45 and float(np.ptp(seen)) > 0


class Mlx90614(Sensor):
    """One point, already in C. Datasheet 3901090614, revision 21: RAM 0x06 and 0x07, 0.02 K a step, the top bit an error."""

    kind, title = "mlx90614", "MLX90614"
    lenses = {"90": (90.0, 90.0), "35": (35.0, 35.0), "10": (10.0, 10.0), "5": (5.0, 5.0)}
    lens_help = "The last letters of its type tell: AA sees 90 degrees, CC 35, CF 10 and CI 5. The bare board sold as GY-906 sees 90."
    low, high = -70.0, 380.0
    accuracy = "Within 0.5 \u00b0C near room temperature"
    noise = 0.05

    def __init__(self, bus, address: int = 0x5A, sleep=time.sleep, clock=time.monotonic, wall=time.time) -> None:
        self.line, self.address, self.sleep, self.clock, self.wall = bus, address, sleep, clock, wall
        self.next, self.rate, self.own = 0.0, 4.0, 1.0

    def open(self) -> None:
        self.own = max(0.1, smbus_word(self.line, self.address, 0x24) / 65535)     # the emissivity it works with itself

    def read(self, emissivity: float, reflected: float | None, stop) -> Frame | None:
        while self.clock() < self.next:
            if stop():
                return None
            self.sleep(min(0.25, max(0.0, self.next - self.clock())))
        self.next = self.clock() + 1 / self.rate
        ambient, seen = smbus_word(self.line, self.address, 0x06), smbus_word(self.line, self.address, 0x07)
        if (ambient | seen) & 0x8000:
            return None
        ambient, seen = ambient * 0.02 - 273.15, seen * 0.02 - 273.15
        around = ambient if reflected is None else reflected
        # It takes the surroundings to be its own temperature.
        value = reemit(np.array([[seen]]), self.own, ambient, emissivity, around)
        return Frame(self.wall(), value.astype(np.float32), None, ambient, around)


def crc8(data: bytes) -> int:
    """SMBus' check byte: x8 + x2 + x + 1."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc << 1 ^ 0x07) & 0xFF if crc & 0x80 else crc << 1
    return crc


def smbus_word(bus, address: int, command: int) -> int:
    raw = bus.transfer(address, bytes([command]), 3)
    if crc8(bytes([address << 1, command, address << 1 | 1]) + raw[:2]) != raw[2]:
        raise NoAnswer("The sensor's answer came with a wrong check byte. Check its wires.")
    return raw[0] | raw[1] << 8


def is_mlx90614(bus, address: int = 0x5A) -> bool:
    """Its answers carry a check byte that covers the address too, so nothing else passes for one."""
    try:
        smbus_word(bus, address, 0x06)
        return smbus_word(bus, address, 0x07) not in (0, 0xFFFF)
    except BusError:
        return False


def melexis_kind(bus, address: int = 0x33) -> str:
    """mlx90640, mlx90641 or "" by the calibration: the option word at 0x240A (bit 6, in the MLX90641's library) and the
    I2C address the sensor keeps in its own memory."""
    try:
        raw = read_words(bus, address, m40.EEPROM + 0x0A, 6)
    except BusError:
        return ""
    if raw[-1] != address or raw in (b"\x00" * 12, b"\xff" * 12):
        return ""
    return "mlx90641" if raw[1] & 0x40 else "mlx90640"
