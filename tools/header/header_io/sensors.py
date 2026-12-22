"""Live readings from the parts in parts.py, in units.

A driver is a function taking a Dev and returning a list of readings {"id", "label", "value", "unit", "digits"}, or
{"text"} instead of a value. Dev.state lives as long as the part's page is open: calibration read once goes there,
and "restore", bytes that put the part back when the page closes.

Reading a sensor starts a measurement in it, and wakes one that sleeps. No other setting of a part is changed, and
one that was woken is put back to sleep.
"""

from __future__ import annotations

import calendar
import math
import struct
import time

from .hardware import BoardError
from .parts import crc8, words_ok

DRIVERS: dict[str, dict] = {}


class Dev:
    def __init__(self, bus, address: int, options: dict | None = None, sleep=time.sleep) -> None:
        self.bus, self.address, self.options, self.sleep = bus, address, options or {}, sleep
        self.state: dict = {}
        self.restore: list[bytes] = []

    def write(self, *data: int) -> None:
        self.bus.transfer(self.address, bytes(data))

    def read(self, register: int, count: int = 1) -> bytes:
        return self.bus.transfer(self.address, bytes([register]), count)

    def plain(self, count: int) -> bytes:
        return self.bus.transfer(self.address, b"", count)

    def u8(self, register: int) -> int:
        return self.read(register)[0]

    def u16(self, register: int, order: str = "big") -> int:
        return int.from_bytes(self.read(register, 2), order)

    def s16(self, register: int, order: str = "big") -> int:
        return int.from_bytes(self.read(register, 2), order, signed=True)

    def command(self, code: int, count: int, wait: float, size: int = 2) -> list[int]:
        """A Sensirion command and the words it answers, each with its check byte."""
        self.bus.transfer(self.address, code.to_bytes(size, "big"))
        self.sleep(wait)
        data = self.plain(count * 3)
        if not words_ok(data):
            raise BoardError("The answer came with a wrong check byte. Check the wires, and keep them short.")
        return [int.from_bytes(data[i:i + 2], "big") for i in range(0, len(data), 3)]


def reading(ident: str, label: str, value, unit: str = "", digits: int = 1, **more) -> dict:
    return {"id": ident, "label": label, "value": value, "unit": unit, "digits": digits, **more}


def celsius(value: float, digits: int = 1) -> dict:
    return reading("t", "Temperature", value, "\u00b0C", digits)


def humid(value: float) -> dict:
    return reading("rh", "Humidity", min(100.0, max(0.0, value)), "%", 1)


def hpa(value: float) -> dict:
    return reading("p", "Pressure", value, "hPa", 2)


def driver(name: str, options: list[dict] | None = None, every: float = 1.0):
    """options: what a person can set for it, as fields for the page. every: seconds between readings."""
    def keep(fn):
        DRIVERS[name] = {"read": fn, "options": options or [], "every": every}
        return fn
    return keep


# ---------- Temperature, humidity, pressure ----------

@driver("bmp280")
@driver("bme280")
def bme280(d: Dev) -> list[dict]:
    if "c" not in d.state:
        a = d.read(0x88, 26)
        d.state["wet"] = d.u8(0xD0) == 0x60
        words = [int.from_bytes(a[i:i + 2], "little", signed=i not in (0, 6)) for i in range(0, 24, 2)]
        d.state["c"] = words
        if d.state["wet"]:
            b = d.read(0xE1, 7)
            s12 = lambda v: v - 4096 if v & 0x800 else v  # noqa: E731
            d.state["h"] = [a[25], int.from_bytes(b[0:2], "little", signed=True), b[2], s12(b[3] << 4 | b[4] & 15),
                            s12(b[5] << 4 | b[4] >> 4), b[6] - 256 if b[6] > 127 else b[6]]
    if d.u8(0xF4) & 3 != 3:       # asleep: one measurement, after which it sleeps again by itself
        if d.state["wet"]:
            d.write(0xF2, 0x01)
        d.write(0xF4, 0x25)
        d.sleep(0.012)
    data = d.read(0xF7, 8 if d.state["wet"] else 6)
    c, up, ut = d.state["c"], data[0] << 12 | data[1] << 4 | data[2] >> 4, data[3] << 12 | data[4] << 4 | data[5] >> 4
    if ut == 0x80000:
        raise BoardError("The sensor has not measured yet. It shows in a moment.")
    fine = (ut / 16384 - c[0] / 1024) * c[1] + (ut / 131072 - c[0] / 8192) ** 2 * c[2]
    out = [celsius(fine / 5120, 2)]
    v1 = fine / 2 - 64000
    v2 = v1 * v1 * c[8] / 32768 + v1 * c[7] * 2
    v2 = v2 / 4 + c[6] * 65536
    v1 = (c[5] * v1 * v1 / 524288 + c[4] * v1) / 524288
    v1 = (1 + v1 / 32768) * c[3]
    if v1:
        p = (1048576 - up - v2 / 4096) * 6250 / v1
        p += (c[11] * p * p / 2147483648 + p * c[10] / 32768 + c[9]) / 16
        out.append(hpa(p / 100))
    if d.state["wet"]:
        h, x = d.state["h"], fine - 76800
        x = ((data[6] << 8 | data[7]) - (h[3] * 64 + h[4] / 16384 * x)) * (
            h[1] / 65536 * (1 + h[5] / 67108864 * x * (1 + h[2] / 67108864 * x)))
        out.insert(1, humid(x * (1 - h[0] * x / 524288)))
    return out


@driver("bmp180")
def bmp180(d: Dev) -> list[dict]:
    if "c" not in d.state:
        a = d.read(0xAA, 22)
        d.state["c"] = [int.from_bytes(a[i:i + 2], "big", signed=i not in (6, 8, 10)) for i in range(0, 22, 2)]
    ac1, ac2, ac3, ac4, ac5, ac6, b1, b2, _, mc, md = d.state["c"]
    d.write(0xF4, 0x2E)
    d.sleep(0.005)
    ut = d.u16(0xF6)
    d.write(0xF4, 0x34)
    d.sleep(0.005)
    up = d.u16(0xF6)
    x1 = (ut - ac6) * ac5 >> 15
    b5 = x1 + (mc << 11) // (x1 + md)
    b6 = b5 - 4000
    x3 = (b2 * (b6 * b6 >> 12) >> 11) + (ac2 * b6 >> 11)
    b3 = (ac1 * 4 + x3 + 2) >> 2
    x3 = ((ac3 * b6 >> 13) + (b1 * (b6 * b6 >> 12) >> 16) + 2) >> 2
    b4 = ac4 * (x3 + 32768) >> 15
    p = (up - b3) * 50000 * 2 // b4
    x1 = ((p >> 8) * (p >> 8) * 3038) >> 16
    return [celsius(((b5 + 8) >> 4) / 10), hpa((p + ((x1 + (-7357 * p >> 16) + 3791) >> 4)) / 100)]


@driver("bmp390")
@driver("bmp388")
def bmp388(d: Dev) -> list[dict]:
    if "c" not in d.state:
        a = d.read(0x31, 21)
        s8 = lambda v: v - 256 if v > 127 else v  # noqa: E731
        u, s = (lambda i: a[i] | a[i + 1] << 8), (lambda i: int.from_bytes(a[i:i + 2], "little", signed=True))
        d.state["c"] = [u(0) * 256.0, u(2) / 2**30, s8(a[4]) / 2**48, (s(5) - 16384) / 2**20, (s(7) - 16384) / 2**29,
                        s8(a[9]) / 2**32, s8(a[10]) / 2**37, u(11) * 8.0, u(13) / 64, s8(a[15]) / 256, s8(a[16]) / 2**15,
                        s(17) / 2**48, s8(a[19]) / 2**48, s8(a[20]) / 2**65]
    if d.u8(0x1B) & 0x30 != 0x30:
        d.write(0x1B, 0x13)
        d.sleep(0.02)
    a = d.read(0x04, 6)
    up, ut = int.from_bytes(a[:3], "little"), int.from_bytes(a[3:], "little")
    t1, t2, t3, p1, p2, p3, p4, p5, p6, p7, p8, p9, p10, p11 = d.state["c"]
    x = ut - t1
    t = x * t2 + x * x * t3
    p = p5 + p6 * t + p7 * t**2 + p8 * t**3 + up * (p1 + p2 * t + p3 * t**2 + p4 * t**3) + up**2 * (p9 + p10 * t) + up**3 * p11
    return [celsius(t, 2), hpa(p / 100)]


@driver("lps22")
def lps22(d: Dev) -> list[dict]:
    d.write(0x11, d.u8(0x11) | 0x01)   # one measurement
    d.sleep(0.02)
    a = d.read(0x28, 5)
    return [celsius(int.from_bytes(a[3:], "little", signed=True) / 100, 2), hpa(int.from_bytes(a[:3], "little", signed=True) / 4096)]


@driver("mpl3115", every=1.5)
def mpl3115(d: Dev) -> list[dict]:
    if not d.u8(0x26) & 1:
        d.write(0x26, 0x02 | 0x18)     # one measurement, averaged over 8, in pressure mode
        d.sleep(0.05)
    a = d.read(0x01, 5)
    return [celsius(int.from_bytes(a[3:], "big", signed=True) / 256, 1), hpa((a[0] << 16 | a[1] << 8 | a[2]) / 6400)]


@driver("sht3x")
def sht3x(d: Dev) -> list[dict]:
    t, h = d.command(0x2400, 2, 0.016)
    return [celsius(-45 + 175 * t / 65535, 2), humid(100 * h / 65535)]


@driver("sht4x")
def sht4x(d: Dev) -> list[dict]:
    t, h = d.command(0xFD, 2, 0.01, 1)
    return [celsius(-45 + 175 * t / 65535, 2), humid(-6 + 125 * h / 65535)]


@driver("shtc3")
def shtc3(d: Dev) -> list[dict]:
    d.write(0x35, 0x17)
    d.sleep(0.001)
    t, h = d.command(0x7866, 2, 0.013)
    d.write(0xB0, 0x98)
    return [celsius(-45 + 175 * t / 65536, 2), humid(100 * h / 65536)]


@driver("aht20", every=2.0)
def aht20(d: Dev) -> list[dict]:
    if not d.plain(1)[0] & 0x08:
        d.write(0xBE, 0x08, 0x00)
        d.sleep(0.01)
    d.write(0xAC, 0x33, 0x00)
    d.sleep(0.085)
    a = d.plain(6)
    if a[0] & 0x80:
        raise BoardError("The sensor is still measuring. It shows in a moment.")
    return [celsius((((a[3] & 15) << 16 | a[4] << 8 | a[5]) / 2**20) * 200 - 50, 2),
            humid((a[1] << 12 | a[2] << 4 | a[3] >> 4) / 2**20 * 100)]


@driver("htu21")
def htu21(d: Dev) -> list[dict]:
    def one(code: int) -> int:
        d.write(code)
        d.sleep(0.055)
        a = d.plain(2)
        return (a[0] << 8 | a[1]) & 0xFFFC
    t, h = one(0xF3), one(0xF5)
    return [celsius(-46.85 + 175.72 * t / 65536, 2), humid(-6 + 125 * h / 65536)]


@driver("hdc1080")
def hdc1080(d: Dev) -> list[dict]:
    def one(register: int) -> int:
        d.write(register)
        d.sleep(0.008)
        return int.from_bytes(d.plain(2), "big")
    return [celsius(one(0) / 65536 * 165 - 40, 2), humid(one(1) / 65536 * 100)]


@driver("mcp9808")
def mcp9808(d: Dev) -> list[dict]:
    raw = d.u16(0x05) & 0x1FFF
    return [celsius((raw - 0x2000 if raw & 0x1000 else raw) / 16, 2)]


@driver("tmp117")
def tmp117(d: Dev) -> list[dict]:
    raw = d.s16(0x00)
    if raw == -32768:
        raise BoardError("The sensor has not measured yet. It shows in a moment.")
    return [celsius(raw / 128, 2)]


@driver("tmp102")
def tmp102(d: Dev) -> list[dict]:
    return [celsius((d.s16(0x00) >> 4) / 16, 2)]


@driver("lm75")
def lm75(d: Dev) -> list[dict]:
    return [celsius((d.s16(0x00) >> 5) / 8, 2)]


@driver("adt7410")
def adt7410(d: Dev) -> list[dict]:
    raw = d.s16(0x00)
    return [celsius(raw / 128 if d.u8(0x03) & 0x80 else (raw >> 3) / 16, 2)]


@driver("mcp9600")
def mcp9600(d: Dev) -> list[dict]:
    return [reading("hot", "Probe", d.s16(0x00) / 16, "\u00b0C", 1), reading("cold", "Board", d.s16(0x02) / 16, "\u00b0C", 1)]


@driver("mlx90614")
def mlx90614(d: Dev) -> list[dict]:
    out = []
    for ident, label, register in (("obj", "Surface", 0x07), ("t", "Sensor", 0x06)):
        raw = int.from_bytes(d.read(register, 3)[:2], "little")
        if raw & 0x8000:
            raise BoardError("The sensor reports a fault.")
        out.append(reading(ident, label, raw * 0.02 - 273.15, "\u00b0C", 1))
    return out


@driver("amg8833")
def amg8833(d: Dev) -> list[dict]:
    a = b"".join(d.read(0x80 + i, 32) for i in range(0, 128, 32))
    grid = []
    for i in range(0, 128, 2):
        raw = (a[i] | a[i + 1] << 8) & 0xFFF
        grid.append((raw - 4096 if raw & 0x800 else raw) / 4)
    return [reading("max", "Warmest Spot", max(grid), "\u00b0C", 1), reading("min", "Coldest Spot", min(grid), "\u00b0C", 1),
            reading("mean", "Average", sum(grid) / 64, "\u00b0C", 1)]


# ---------- Air ----------

@driver("scd4x", every=5.0)
def scd4x(d: Dev) -> list[dict]:
    if not d.state.get("on"):
        try:
            d.command(0xE4B8, 1, 0.001)
        except BoardError:
            pass
        try:
            d.write(0x21, 0xB1)              # measure every 5 s; refused, harmlessly, when it already does
            d.restore = [b"\x3f\x86"]
        except BoardError:
            pass
        d.state["on"] = True
    if d.command(0xE4B8, 1, 0.001)[0] & 0x07FF == 0:
        if "last" in d.state:
            return d.state["last"]
        raise BoardError("The first measurement takes five seconds.")
    co2, t, h = d.command(0xEC05, 3, 0.001)
    d.state["last"] = [reading("co2", "Carbon Dioxide", co2, "ppm", 0), celsius(-45 + 175 * t / 65535, 1), humid(100 * h / 65535)]
    return d.state["last"]


@driver("scd30", every=2.0)
def scd30(d: Dev) -> list[dict]:
    if not d.command(0x0202, 1, 0.004)[0]:
        if "last" in d.state:
            return d.state["last"]
        if not d.state.get("on"):
            d.bus.transfer(d.address, b"\x00\x10\x00\x00" + bytes([crc8(b"\x00\x00")]))
            d.restore, d.state["on"] = [b"\x01\x04"], True
        raise BoardError("The first measurement takes a few seconds.")
    w = d.command(0x0300, 6, 0.004)
    co2, t, h = struct.unpack(">3f", b"".join(x.to_bytes(2, "big") for x in w))
    d.state["last"] = [reading("co2", "Carbon Dioxide", co2, "ppm", 0), celsius(t), humid(h)]
    return d.state["last"]


@driver("sgp30")
def sgp30(d: Dev) -> list[dict]:
    if not d.state.get("on"):
        d.write(0x20, 0x03)
        d.sleep(0.01)
        d.state["on"] = time.monotonic()
    co2, voc = d.command(0x2008, 2, 0.012)
    note = {"note": "The first 15 s always read 400 and 0."} if time.monotonic() - d.state["on"] < 20 else {}
    return [reading("eco2", "CO2, Estimated", co2, "ppm", 0, **note), reading("voc", "VOC", voc, "ppb", 0)]


@driver("ccs811")
def ccs811(d: Dev) -> list[dict]:
    if not d.u8(0x00) & 0x80:
        d.write(0xF4)            # from its loader into its program
        d.sleep(0.002)
    if d.u8(0x01) & 0x70 == 0:
        d.write(0x01, 0x10)
        d.restore = [b"\x01\x00"]
        raise BoardError("The sensor is warming up. The first figures take a few seconds, good ones 20 minutes.")
    a = d.read(0x02, 4)
    return [reading("eco2", "CO2, Estimated", a[0] << 8 | a[1], "ppm", 0), reading("voc", "VOC", a[2] << 8 | a[3], "ppb", 0)]


@driver("ens160")
def ens160(d: Dev) -> list[dict]:
    if d.u8(0x10) != 2:
        d.write(0x10, 0x02)
        d.restore = [b"\x10\x00"]
        d.sleep(0.05)
    state = {0: "", 1: "Warming up, about 3 minutes.", 2: "First start, which takes an hour.", 3: "No valid figures yet."}[d.u8(0x20) >> 2 & 3]
    a = d.read(0x21, 5)
    return [reading("aqi", "Air Quality, 1 Good to 5 Bad", a[0] & 7, "", 0, note=state),
            reading("voc", "VOC", a[1] | a[2] << 8, "ppb", 0), reading("eco2", "CO2, Estimated", a[3] | a[4] << 8, "ppm", 0)]


@driver("pmsa003")
def pmsa003(d: Dev) -> list[dict]:
    a = d.plain(32)
    if a[:2] != b"\x42\x4d" or sum(a[:30]) & 0xFFFF != a[30] << 8 | a[31]:
        raise BoardError("The answer came with a wrong check sum. It shows in a moment.")
    return [reading(i, l, a[k] << 8 | a[k + 1], "\u00b5g/m\u00b3", 0) for i, l, k in
            (("pm1", "PM1.0", 10), ("pm25", "PM2.5", 12), ("pm10", "PM10", 14))]


# ---------- Light and distance ----------

@driver("bh1750")
def bh1750(d: Dev) -> list[dict]:
    d.write(0x20)
    d.sleep(0.18)
    a = d.plain(2)
    return [reading("lux", "Light", (a[0] << 8 | a[1]) / 1.2, "lx", 0)]


@driver("veml7700")
def veml7700(d: Dev) -> list[dict]:
    config = d.u16(0x00, "little")
    if config & 1:
        d.write(0x00, 0x00, 0x10)      # awake, gain 1/8, 100 ms: up to 60,000 lx
        d.restore, config = [bytes([0x00, config & 255, config >> 8])], 0x1000
        d.sleep(0.12)
    gain = {0: 1, 1: 2, 2: 0.125, 3: 0.25}[config >> 11 & 3]
    ms = {0: 100, 1: 200, 2: 400, 3: 800, 8: 50, 12: 25}.get(config >> 6 & 15, 100)
    lux = d.u16(0x04, "little") * 0.0042 * (800 / ms) * (2 / gain)
    if gain < 1:
        lux = 6.0135e-13 * lux**4 - 9.3924e-9 * lux**3 + 8.1488e-5 * lux**2 + 1.0023 * lux
    return [reading("lux", "Light", lux, "lx", 1)]


@driver("tsl2591")
def tsl2591(d: Dev) -> list[dict]:
    if d.u8(0xA0) & 3 != 3:
        d.write(0xA0, 0x03)
        d.restore = [b"\xa0\x00"]
        d.sleep(0.12)
    control, a = d.u8(0xA1), d.read(0xB4, 4)
    full, ir = a[0] | a[1] << 8, a[2] | a[3] << 8
    ms, gain = 100 * ((control & 7) + 1), {0: 1, 1: 25, 2: 428, 3: 9876}[control >> 4 & 3]
    if full >= (36863 if ms == 100 else 65535):
        return [reading("lux", "Light", None, "lx", 1, note="Too bright for the gain it is set to.")]
    lux = (full - ir) * (1 - ir / full) / (ms * gain / 408) if full else 0
    return [reading("lux", "Light", max(0, lux), "lx", 1), reading("ir", "Infrared Share", 100 * ir / full if full else 0, "%", 0)]


@driver("tsl2561")
def tsl2561(d: Dev) -> list[dict]:
    if d.u8(0x80) & 3 != 3:
        d.write(0x80, 0x03)
        d.restore = [b"\x80\x00"]
        d.sleep(0.42)
    a, timing = d.read(0xAC, 4), d.u8(0x81)
    scale = {0: 402 / 13.7, 1: 402 / 101}.get(timing & 3, 1) * (1 if timing & 0x10 else 16)
    ch0, ch1 = (a[0] | a[1] << 8) * scale, (a[2] | a[3] << 8) * scale
    r = ch1 / ch0 if ch0 else 9
    lux = (0.0304 * ch0 - 0.062 * ch0 * r**1.4 if r <= 0.5 else 0.0224 * ch0 - 0.031 * ch1 if r <= 0.61 else
           0.0128 * ch0 - 0.0153 * ch1 if r <= 0.8 else 0.00146 * ch0 - 0.00112 * ch1 if r <= 1.3 else 0)
    return [reading("lux", "Light", max(0, lux), "lx", 1)]


@driver("max44009")
def max44009(d: Dev) -> list[dict]:
    hi, lo = d.u8(0x03), d.u8(0x04)
    return [reading("lux", "Light", 2 ** (hi >> 4) * ((hi & 15) << 4 | lo & 15) * 0.045, "lx", 1)]


@driver("opt3001")
def opt3001(d: Dev) -> list[dict]:
    config = d.u16(0x01)
    if config & 0x0600 == 0:
        d.write(0x01, 0xCA, 0x10)      # one measurement, any range
        d.sleep(0.12)
    raw = d.u16(0x00)
    return [reading("lux", "Light", 0.01 * 2 ** (raw >> 12) * (raw & 0xFFF), "lx", 1)]


@driver("ltr390")
def ltr390(d: Dev) -> list[dict]:
    if not d.u8(0x00) & 0x02:
        d.write(0x00, 0x02)
        d.restore = [b"\x00\x00"]
        d.sleep(0.12)
    gain = {0: 1, 1: 3, 2: 6, 3: 9, 4: 18}.get(d.u8(0x05) & 7, 3)
    return [reading("lux", "Light", 0.6 * (int.from_bytes(d.read(0x0D, 3), "little") & 0xFFFFF) / gain, "lx", 1)]


@driver("tcs34725")
def tcs34725(d: Dev) -> list[dict]:
    if d.u8(0x80) & 3 != 3:
        d.write(0x80, 0x01)
        d.sleep(0.003)
        d.write(0x80, 0x03)
        d.restore = [b"\x80\x00"]
        d.sleep(0.05)
    a = d.read(0xB4, 8)
    c, r, g, b = (a[i] | a[i + 1] << 8 for i in range(0, 8, 2))
    top = max(r, g, b, 1)
    return [reading("clear", "Brightness", c, "counts", 0)] + [
        reading(i, l, 100 * v / top, "%", 0) for i, l, v in (("r", "Red", r), ("g", "Green", g), ("b", "Blue", b))]


@driver("apds9960")
def apds9960(d: Dev) -> list[dict]:
    was = d.u8(0x80)
    if was & 7 != 7:
        d.write(0x80, was | 7)
        d.restore = [bytes([0x80, was])]
        d.sleep(0.02)
    a = d.read(0x94, 9)
    return [reading("near", "Nearness", 100 * a[8] / 255, "%", 0), reading("clear", "Brightness", a[0] | a[1] << 8, "counts", 0)]


@driver("vl53l0x", every=0.3)
def vl53l0x(d: Dev) -> list[dict]:
    if "stop" not in d.state:
        for pair in ((0x80, 1), (0xFF, 1), (0x00, 0)):
            d.write(*pair)
        d.state["stop"] = d.u8(0x91)
        for pair in ((0x00, 1), (0xFF, 0), (0x80, 0)):
            d.write(*pair)
    for pair in ((0x80, 1), (0xFF, 1), (0x00, 0), (0x91, d.state["stop"]), (0x00, 1), (0xFF, 0), (0x80, 0), (0x00, 1)):
        d.write(*pair)
    for _ in range(30):
        d.sleep(0.005)
        if d.u8(0x13) & 7:
            break
    else:
        raise BoardError("The sensor did not finish its measurement. Unplug it and plug it in again.")
    a = d.read(0x14, 12)
    d.write(0x0B, 0x01)
    mm, status = a[10] << 8 | a[11], a[0] >> 3 & 15
    if status != 11 or mm >= 8190:
        return [reading("mm", "Distance", None, "mm", 0, note="Nothing in range, or too much light.")]
    return [reading("mm", "Distance", mm, "mm", 0)]


@driver("vl6180", every=0.3)
def vl6180(d: Dev) -> list[dict]:
    d.bus.transfer(d.address, b"\x00\x18\x01")
    d.sleep(0.03)
    mm, status = d.bus.transfer(d.address, b"\x00\x62", 1)[0], d.bus.transfer(d.address, b"\x00\x4d", 1)[0] >> 4
    d.bus.transfer(d.address, b"\x00\x15\x07")
    if status or mm == 255:
        return [reading("mm", "Distance", None, "mm", 0, note="Nothing within 20 cm.")]
    return [reading("mm", "Distance", mm, "mm", 0)]


# ---------- Power and voltages ----------

def shunt(value: float) -> list[dict]:
    return [{"id": "shunt", "label": "Shunt", "unit": "m\u03a9", "value": value, "min": 0.1, "max": 10000, "digits": 3,
             "help": "The resistor marked R on the board: R100 is 100 m\u03a9, R015 is 15 m\u03a9."}]


def power(volts: float, amps: float) -> list[dict]:
    return [reading("v", "Voltage", volts, "V", 3), reading("a", "Current", amps, "A", 3), reading("w", "Power", volts * amps, "W", 3)]


@driver("ina219", shunt(100))
def ina219(d: Dev) -> list[dict]:
    bus = d.u16(0x02)
    out = power((bus >> 3) * 0.004, d.s16(0x01) * 1e-5 / (d.options.get("shunt", 100) / 1000))
    # Its settings hold the widest range it is told to measure; at the end of it the current is higher than shown.
    limit = 0.04 * 2 ** (d.u16(0x00) >> 11 & 3)
    if abs(d.s16(0x01)) * 1e-5 >= limit * 0.999:
        out[1]["note"] = "At the end of its range. The current may be higher."
    return out


@driver("ina226", shunt(100))
def ina226(d: Dev) -> list[dict]:
    return power(d.u16(0x02) * 0.00125, d.s16(0x01) * 2.5e-6 / (d.options.get("shunt", 100) / 1000))


@driver("ina260")
def ina260(d: Dev) -> list[dict]:
    return power(d.u16(0x02) * 0.00125, d.s16(0x01) * 0.00125)


@driver("ina238", shunt(15))
def ina238(d: Dev) -> list[dict]:
    fine = 1.25e-6 if d.u16(0x00) & 0x10 else 5e-6
    return power(d.s16(0x05) * 0.003125, d.s16(0x04) * fine / (d.options.get("shunt", 15) / 1000)) + [
        reading("t", "Chip Temperature", (d.s16(0x06) >> 4) * 0.125, "\u00b0C", 1)]


@driver("ina228", shunt(15))
def ina228(d: Dev) -> list[dict]:
    fine = 78.125e-9 if d.u16(0x00) & 0x10 else 312.5e-9
    s20 = lambda r: int.from_bytes(d.read(r, 3), "big", signed=True) >> 4  # noqa: E731
    return power(s20(0x05) * 195.3125e-6, s20(0x04) * fine / (d.options.get("shunt", 15) / 1000)) + [
        reading("t", "Chip Temperature", d.s16(0x06) * 0.0078125, "\u00b0C", 1)]


@driver("ina3221", shunt(100))
def ina3221(d: Dev) -> list[dict]:
    out, ohms = [], d.options.get("shunt", 100) / 1000
    for n in range(3):
        out += [reading(f"v{n + 1}", f"Voltage {n + 1}", (d.s16(0x02 + 2 * n) >> 3) * 0.008, "V", 3),
                reading(f"a{n + 1}", f"Current {n + 1}", (d.s16(0x01 + 2 * n) >> 3) * 40e-6 / ohms, "A", 3)]
    return out


@driver("ads1115", [{"id": "range", "label": "Range", "value": 1, "choices": [[0, "6.144 V"], [1, "4.096 V"], [2, "2.048 V"],
                                                                                 [3, "1.024 V"], [4, "0.512 V"], [5, "0.256 V"]],
                     "help": "The widest voltage it can measure. An input must never go above the chip's own supply."}])
def ads1115(d: Dev) -> list[dict]:
    if not d.restore:
        d.restore = [b"\x01" + d.read(0x01, 2)]
    pick = int(d.options.get("range", 1))
    full, out = (6.144, 4.096, 2.048, 1.024, 0.512, 0.256)[pick], []
    for n in range(4):
        d.write(0x01, 0xC1 | n << 4 | pick << 1, 0x83)
        for _ in range(20):
            d.sleep(0.004)
            if d.u8(0x01) & 0x80:
                break
        raw = d.s16(0x00)
        out.append(reading(f"a{n}", f"Input A{n}", raw * full / 32768, "V", 4,
                           **({"note": "Above its range."} if raw == 32767 else {})))
    return out


@driver("ads7830", [{"id": "vref", "label": "Reference", "unit": "V", "value": 3.3, "min": 0.05, "max": 5, "digits": 3,
                     "help": "The voltage that reads full: the supply, on most boards."}])
def ads7830(d: Dev) -> list[dict]:
    order, out = (0, 4, 1, 5, 2, 6, 3, 7), []
    for n in range(8):
        out.append(reading(f"a{n}", f"Input {n}", d.u8(0x84 | order[n] << 4) / 255 * d.options.get("vref", 3.3), "V", 2))
    return out


@driver("pcf8591", [{"id": "vref", "label": "Reference", "unit": "V", "value": 3.3, "min": 0.05, "max": 6, "digits": 3,
                     "help": "The voltage that reads full: the supply, on most boards."}])
def pcf8591(d: Dev) -> list[dict]:
    out = []
    for n in range(4):   # the first byte back is the measurement before this one
        out.append(reading(f"a{n}", f"Input {n}", d.read(n, 2)[1] / 255 * d.options.get("vref", 3.3), "V", 2))
    return out


@driver("mcp3421")
def mcp3421(d: Dev) -> list[dict]:
    a = d.plain(4)
    # At 18 bits it sends three bytes and its settings, otherwise two bytes and the settings, repeated.
    if a[3] & 0x0C == 0x0C:
        raw, config, lsb = int.from_bytes(a[:3], "big", signed=True), a[3], 15.625e-6
    else:
        raw, config = int.from_bytes(a[:2], "big", signed=True), a[2]
        lsb = {0: 1e-3, 1: 250e-6, 2: 62.5e-6}.get(config >> 2 & 3, 62.5e-6)
    return [reading("v", f"Input {(config >> 5 & 3) + 1}", raw * lsb / 2 ** (config & 3), "V", 5)]


@driver("mcp4725", [{"id": "vref", "label": "Supply", "unit": "V", "value": 3.3, "min": 2.5, "max": 5.5, "digits": 3,
                     "help": "The chip's own supply is its highest output."}])
def mcp4725(d: Dev) -> list[dict]:
    a, supply = d.plain(5), d.options.get("vref", 3.3)
    return [reading("v", "Output Now", (a[1] << 4 | a[2] >> 4) / 4096 * supply, "V", 3),
            reading("boot", "Output at Power-Up", ((a[3] & 15) << 8 | a[4]) / 4096 * supply, "V", 3)]


@driver("max17048", every=2.0)
def max17048(d: Dev) -> list[dict]:
    out = [reading("v", "Cell Voltage", d.u16(0x02) * 78.125e-6, "V", 3), reading("soc", "Charge", d.u16(0x04) / 256, "%", 1)]
    if d.u16(0x08) & 0xFFF0 == 0x0010:
        out.append(reading("rate", "Charge Rate", d.s16(0x16) * 0.208, "%/h", 1))
    return out


# ---------- Clocks ----------

def bcd(value: int) -> int:
    return (value >> 4) * 10 + (value & 15)


def clock(a: bytes, order: tuple[int, ...], stopped: bool, extra: list[dict] | None = None) -> list[dict]:
    """order: where seconds, minutes, hours, day, month and year are in the bytes."""
    s, m, h, day, month, year = (a[i] for i in order)
    hour = bcd(h & 0x1F) % 12 + (12 if h & 0x20 else 0) if h & 0x40 else bcd(h & 0x3F)
    text = f"20{bcd(year):02d}-{bcd(month & 0x1F):02d}-{bcd(day & 0x3F):02d} {hour:02d}:{bcd(m & 0x7F):02d}:{bcd(s & 0x7F):02d}"
    out = [{"id": "time", "label": "Date and Time", "text": text}]
    if stopped:
        out[0]["note"] = "It says its battery ran out or it was stopped, so this time is not to be trusted."
    try:
        when = time.strptime(text, "%Y-%m-%d %H:%M:%S")
        # A clock chip holds UTC or local time. The nearer of the two is the one meant.
        off, utc = time.mktime(when) - time.time(), calendar.timegm(when) - time.time()
        out.append(reading("off", "Ahead By", round(off if abs(off) < abs(utc) else utc), "s", 0, plain=True,
                           note="Compared with this device's own clock."))
    except (ValueError, OverflowError):
        out[0]["note"] = "This is not a date. The clock has not been set."
    return out + (extra or [])


@driver("ds3231")
def ds3231(d: Dev) -> list[dict]:
    a = d.read(0x00, 0x13)
    t = int.from_bytes(a[0x11:0x13], "big", signed=True) / 256
    return clock(a, (0, 1, 2, 4, 5, 6), bool(a[0x0F] & 0x80), [celsius(t, 2)])


@driver("ds1307")
def ds1307(d: Dev) -> list[dict]:
    a = d.read(0x00, 7)
    return clock(a, (0, 1, 2, 4, 5, 6), bool(a[0] & 0x80))


@driver("pcf8523")
def pcf8523(d: Dev) -> list[dict]:
    a = d.read(0x03, 7)
    return clock(a, (0, 1, 2, 3, 5, 6), bool(a[0] & 0x80))


@driver("pcf8563")
def pcf8563(d: Dev) -> list[dict]:
    a = d.read(0x02, 7)
    return clock(a, (0, 1, 2, 3, 5, 6), bool(a[0] & 0x80))


# ---------- Movement ----------

def axes(prefix: str, label: str, values, unit: str, digits: int) -> list[dict]:
    return [reading(prefix + a, f"{label} {a.upper()}", v, unit, digits) for a, v in zip("xyz", values)]


def three(a: bytes, order: str) -> list[int]:
    return [int.from_bytes(a[i:i + 2], order, signed=True) for i in (0, 2, 4)]


@driver("mpu6050", every=0.25)
def mpu6050(d: Dev) -> list[dict]:
    if d.u8(0x6B) & 0x40:
        d.write(0x6B, 0x01)
        d.restore = [b"\x6b\x40"]
        d.sleep(0.05)
    a, ga, gg = d.read(0x3B, 14), 2 ** (d.u8(0x1C) >> 3 & 3), 2 ** (d.u8(0x1B) >> 3 & 3)
    who = d.state.setdefault("who", d.u8(0x75))
    raw = int.from_bytes(a[6:8], "big", signed=True)
    t = raw / 340 + 36.53 if who == 0x68 else raw / (333.87 if who in (0x70, 0x71, 0x73) else 326.8) + (21 if who < 0x80 else 25)
    return axes("a", "Acceleration", [v * ga / 16384 for v in three(a, "big")], "g", 2) + axes(
        "g", "Rotation", [v * gg / 131 for v in three(a[8:], "big")], "\u00b0/s", 1) + [celsius(t)]


@driver("icm20948", every=0.25)
def icm20948(d: Dev) -> list[dict]:
    d.write(0x7F, 0x00)
    if d.u8(0x06) & 0x40:
        d.write(0x06, 0x01)
        d.restore = [b"\x7f\x00", b"\x06\x41"]
        d.sleep(0.05)
    a = d.read(0x2D, 12)
    d.write(0x7F, 0x20)
    gg, ga = 2 ** (d.u8(0x01) >> 1 & 3), 2 ** (d.u8(0x14) >> 1 & 3)
    d.write(0x7F, 0x00)
    return axes("a", "Acceleration", [v * ga / 16384 for v in three(a, "big")], "g", 2) + axes(
        "g", "Rotation", [v * gg / 131 for v in three(a[6:], "big")], "\u00b0/s", 1)


@driver("lsm6ds", every=0.25)
def lsm6ds(d: Dev) -> list[dict]:
    if not d.u8(0x10) & 0xF0:
        d.write(0x10, 0x40)
        d.write(0x11, 0x40)
        d.restore = [b"\x10\x00", b"\x11\x00"]
        d.sleep(0.05)
    a = d.read(0x20, 14)
    ga = {0: 1, 1: 8, 2: 2, 3: 4}[d.u8(0x10) >> 2 & 3]
    control = d.u8(0x11)
    gg = 0.5 if control & 2 else 2 ** (control >> 2 & 3)
    return axes("a", "Acceleration", [v * ga * 0.061e-3 for v in three(a[8:], "little")], "g", 2) + axes(
        "g", "Rotation", [v * gg * 8.75e-3 for v in three(a[2:], "little")], "\u00b0/s", 1)


@driver("lis3dh", every=0.25)
def lis3dh(d: Dev) -> list[dict]:
    if not d.u8(0x20) & 0xF0:
        d.write(0x20, 0x57)
        d.restore = [b"\x20\x07"]
        d.sleep(0.03)
    scale = {0: 2, 1: 4, 2: 8, 3: 24}[d.u8(0x23) >> 4 & 3]
    return axes("a", "Acceleration", [v * scale / 32768 for v in three(d.read(0xA8, 6), "little")], "g", 2)


@driver("adxl345", every=0.25)
def adxl345(d: Dev) -> list[dict]:
    if not d.u8(0x2D) & 0x08:
        d.write(0x2D, 0x08)
        d.restore = [b"\x2d\x00"]
        d.sleep(0.02)
    form = d.u8(0x31)
    scale = 1 / 256 if form & 0x08 else 2 ** (form & 3) / 256
    return axes("a", "Acceleration", [v * scale for v in three(d.read(0x32, 6), "little")], "g", 2)


@driver("mma8451", every=0.25)
def mma8451(d: Dev) -> list[dict]:
    if not d.u8(0x2A) & 1:
        d.write(0x2A, 0x01)
        d.restore = [b"\x2a\x00"]
        d.sleep(0.02)
    scale = 2 * 2 ** (d.u8(0x0E) & 3)
    return axes("a", "Acceleration", [v * scale / 32768 for v in three(d.read(0x01, 6), "big")], "g", 2)


@driver("bno055", every=0.25)
def bno055(d: Dev) -> list[dict]:
    if d.u8(0x3D) & 15 == 0:
        d.write(0x3D, 0x0C)
        d.restore = [b"\x3d\x00"]
        d.sleep(0.03)
    h, r, p = three(d.read(0x1A, 6), "little")
    level = d.u8(0x35) >> 6
    return [reading("h", "Heading", h / 16, "\u00b0", 1, note="" if level == 3 else "Turn it about every way to calibrate it."),
            reading("p", "Pitch", p / 16, "\u00b0", 1), reading("r", "Roll", r / 16, "\u00b0", 1)]


def compass(values: list[float]) -> list[dict]:
    return [reading("h", "Heading, Lying Flat", math.degrees(math.atan2(values[1], values[0])) % 360, "\u00b0", 0)] + axes(
        "m", "Field", values, "\u00b5T", 1)


@driver("lis3mdl", every=0.25)
def lis3mdl(d: Dev) -> list[dict]:
    if d.u8(0x22) & 3:
        d.write(0x22, 0x00)
        d.restore = [b"\x22\x03"]
        d.sleep(0.12)
    per = 6842 / (d.u8(0x21) >> 5 & 3 or 1)
    return compass([v * 100 / per for v in three(d.read(0xA8, 6), "little")])


@driver("qmc5883", every=0.25)
def qmc5883(d: Dev) -> list[dict]:
    if d.u8(0x09) & 3 != 1:
        d.write(0x0B, 0x01)
        d.write(0x09, 0x01)
        d.restore = [b"\x09\x00"]
        d.sleep(0.12)
    per = 3000 if d.u8(0x09) & 0x10 else 12000
    return compass([v * 100 / per for v in three(d.read(0x00, 6), "little")])


@driver("as5600", every=0.25)
def as5600(d: Dev) -> list[dict]:
    status = d.u8(0x0B)
    says = "" if status & 0x20 else "No magnet is seen."
    says = says or ("The magnet is too weak or too far away." if status & 0x10 else "The magnet is too strong or too near." if status & 8
                    else "")
    return [reading("deg", "Angle", (d.u16(0x0C) & 0xFFF) * 360 / 4096, "\u00b0", 1, note=says)]


@driver("seesaw", every=0.25)
def seesaw(d: Dev) -> list[dict]:
    def ask(base: int, function: int, count: int) -> bytes:
        d.write(base, function)
        d.sleep(0.0008)      # without the pause it sends the end of the answer before
        return d.plain(count)
    if "id" not in d.state:
        d.state["id"], d.state["has"] = ask(0, 1, 1)[0], int.from_bytes(ask(0, 3, 4), "big")
    out = [{"id": "chip", "label": "Helper Chip", "text": {0x55: "ATSAMD09"}.get(d.state["id"], f"ATtiny (0x{d.state['id']:02X})")}]
    if d.state["has"] >> 17 & 1:
        raw = int.from_bytes(ask(0x11, 0x30, 4), "big", signed=True)
        if raw != -(2**31):     # a busy chip answers this now and then
            d.state["at"] = raw
        out.append(reading("pos", "Knob Position", d.state.get("at"), "steps", 0))
    if d.address == 0x36 and d.state["has"] >> 15 & 1:
        d.write(0x0F, 0x10)
        d.sleep(0.005)
        out.append(reading("moist", "Moisture, 200 Dry to 2000 Wet", int.from_bytes(d.plain(2), "big"), "", 0))
    raw = int.from_bytes(ask(0, 4, 4), "big") / 65536
    if -40 < raw < 125:
        out.append(celsius(raw))
    return out


# ---------- Pins, drivers and memory ----------

def bits(value: int, count: int) -> list[int]:
    return [value >> i & 1 for i in range(count)]


@driver("pcf8574", every=0.5)
def pcf8574(d: Dev) -> list[dict]:
    return [{"id": "pins", "label": "Pins P0 to P7", "bits": bits(d.plain(1)[0], 8), "names": [f"P{i}" for i in range(8)]}]


def expander(d: Dev, levels: int, directions: int, names: str, input_is: int = 1) -> list[dict]:
    a, way = d.read(levels, 2), d.read(directions, 2)
    return [{"id": f"p{n}", "label": f"Port {names[n]}", "bits": bits(a[n], 8), "names": [f"{names[n]}{i}" for i in range(8)],
             "outputs": [b != input_is for b in bits(way[n], 8)]} for n in range(2)]


@driver("mcp23017", every=0.5)
def mcp23017(d: Dev) -> list[dict]:
    out = expander(d, 0x12, 0x00, "AB")
    out[1]["note"] = "A7 and B7 are outputs only on chips made since 2022, whatever the board's label says."
    return out


@driver("mcp23008", every=0.5)
def mcp23008(d: Dev) -> list[dict]:
    way = d.u8(0x00)
    return [{"id": "p", "label": "Pins", "bits": bits(d.u8(0x09), 8), "names": [f"GP{i}" for i in range(8)],
             "outputs": [not b for b in bits(way, 8)]}]


@driver("tca9555", every=0.5)
def tca9555(d: Dev) -> list[dict]:
    return expander(d, 0x00, 0x06, "01")


@driver("pca9685")
def pca9685(d: Dev) -> list[dict]:
    hz = 25_000_000 / 4096 / (d.u8(0xFE) + 1)
    out = [reading("hz", "Pulse Rate", hz, "Hz", 1, note="Asleep: every output is off." if d.u8(0x00) & 0x10 else "")]
    a = d.read(0x06, 32) + d.read(0x26, 32) if d.u8(0x00) & 0x20 else b"".join(bytes(d.read(0x06 + i)) for i in range(64))
    on = []
    for n in range(16):
        b = a[n * 4:n * 4 + 4]
        start, stop = (b[1] & 15) << 8 | b[0], (b[3] & 15) << 8 | b[2]
        on.append(0 if b[3] & 0x10 else 100 if b[1] & 0x10 else ((stop - start) % 4096) / 40.96)
    return out + [reading(f"c{n}", f"Output {n}", v, "%", 1) for n, v in enumerate(on)]


@driver("tca9548")
def tca9548(d: Dev) -> list[dict]:
    joined = d.plain(1)[0]
    which = [str(i) for i in range(8) if joined >> i & 1]
    return [{"id": "ch", "label": "Buses Joined Now", "text": ", ".join(which) or "None"}]


@driver("mpr121", every=0.25)
def mpr121(d: Dev) -> list[dict]:
    if not d.u8(0x5E) & 15:
        for i in range(12):
            d.write(0x41 + 2 * i, 12)
            d.write(0x42 + 2 * i, 6)
        d.write(0x5E, 0x8F)
        d.restore = [b"\x5e\x00"]
        d.sleep(0.05)
    return [{"id": "pads", "label": "Pads Touched", "bits": bits(d.u16(0x00, "little"), 12), "names": [str(i) for i in range(12)]}]


@driver("ssd1306")
def ssd1306(d: Dev) -> list[dict]:
    status = d.plain(1)[0]
    return [{"id": "on", "label": "Display", "text": "Off" if status & 0x40 else "On"}]


@driver("ht16k33")
def ht16k33(d: Dev) -> list[dict]:
    lit = sum(bin(b).count("1") for b in d.read(0x00, 16))
    return [reading("lit", "Lights On", lit, "of 128", 0)]


@driver("si5351")
def si5351(d: Dev) -> list[dict]:
    status = d.u8(0x00)
    off = d.u8(0x03)
    return [{"id": "state", "label": "State", "text": "Starting" if status & 0x80 else "Ready",
             "note": "No crystal or clock is seen." if status & 0x08 else ""}] + [
        {"id": f"c{n}", "label": f"Clock {n}", "text": "Off" if off >> n & 1 else "On"} for n in range(3)]


@driver("at24")
def at24(d: Dev) -> list[dict]:
    return [{"id": "mem", "label": "Memory", "text": "Not read yet"}]


# ---------- Asking one ----------

def options_for(name: str) -> list[dict]:
    return DRIVERS[name]["options"] if name in DRIVERS else []


def clean_options(name: str, given: dict) -> dict:
    """What a page may set for a driver, checked against what the driver asks for."""
    out = {}
    for o in options_for(name):
        value = (given or {}).get(o["id"], o["value"])
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise BoardError(f"{o['label']} is a number.")
        if "choices" in o:
            if value not in [c[0] for c in o["choices"]]:
                raise BoardError(f"{o['label']} is one of the values in the list.")
        elif not o["min"] <= value <= o["max"]:
            raise BoardError(f"{o['label']} is {o['min']:g} to {o['max']:g} {o.get('unit', '')}.".replace(" .", "."))
        out[o["id"]] = value
    return out


class Session:
    """A part whose page is open: its calibration stays, and it is put back as it was at the end."""

    def __init__(self, bus, address: int, name: str, options: dict) -> None:
        if name not in DRIVERS:
            raise BoardError("This tool cannot read that part by itself. Use its registers.")
        self.name, self.dev, self.options = name, Dev(bus, address, clean_options(name, options)), options
        self.used = time.monotonic()

    def read(self) -> dict:
        self.used = time.monotonic()
        try:
            with self.dev.bus.lock:
                values = DRIVERS[self.name]["read"](self.dev)
        except (ArithmeticError, ValueError, LookupError):
            raise BoardError("The answers make no sense for this part. It may be another one, or a wire is loose.") from None
        return {"values": values, "every": DRIVERS[self.name]["every"]}

    def close(self) -> None:
        for data in self.dev.restore:
            try:
                self.dev.bus.transfer(self.dev.address, data)
            except BoardError:
                return


# ---------- Doing something with a part: all of it behind the writes switch ----------

def set_pin(session: Session, number: int, level: int) -> None:
    """One pin of an expander as an output, high or low."""
    d, name = session.dev, session.name
    port, bit = divmod(number, 8)
    if name == "pcf8574" and port == 0:
        # It has no registers to read back, so what was last written is remembered. The first time it is what the pins
        # read, which keeps every output as it is.
        now = d.state.setdefault("out", d.plain(1)[0])
        d.state["out"] = now = now | 1 << bit if level else now & ~(1 << bit)
        d.write(now)
        return
    where = {"mcp23017": (0x14, 0x00, 2), "tca9555": (0x02, 0x06, 2), "mcp23008": (0x0A, 0x00, 1)}.get(name)
    if not where or port >= where[2]:
        raise BoardError("That part has no such pin.")
    latch, way = where[0] + port, where[1] + port
    now = d.u8(latch)
    d.write(latch, now | 1 << bit if level else now & ~(1 << bit))   # the level first, so it does not glitch
    d.write(way, d.u8(way) & ~(1 << bit))


def show_pattern(dev: Dev, rows: int = 64) -> None:
    """A frame and a checkerboard on an SSD1306, to see that every part of it lights."""
    for command in (0xAE, 0xD5, 0x80, 0xA8, rows - 1, 0xD3, 0, 0x40, 0x8D, 0x14, 0x20, 0, 0xA1, 0xC8, 0xDA,
                    0x12 if rows == 64 else 0x02, 0x81, 0x8F, 0xD9, 0xF1, 0xDB, 0x40, 0xA4, 0xA6, 0x2E, 0x21, 0, 127, 0x22, 0,
                    rows // 8 - 1, 0xAF):
        dev.write(0x00, command)
    for page in range(rows // 8):
        line = bytearray((0xF0 if (x // 4) % 2 else 0x0F) for x in range(128))
        line[0] = line[127] = 0xFF
        if page == 0:
            line = bytearray(b | 0x01 for b in line)
        if page == rows // 8 - 1:
            line = bytearray(b | 0x80 for b in line)
        for at in range(0, 128, 16):
            dev.bus.transfer(dev.address, b"\x40" + bytes(line[at:at + 16]))


def behind(bus, address: int, scan, taken: dict) -> list[dict]:
    """What is on each channel of a multiplexer, and on no other: it is put back as it was."""
    with bus.lock:
        was = bus.transfer(address, b"", 1)
        out = []
        try:
            bus.transfer(address, b"\x00")
            front = {d["address"] for d in scan(bus, taken)}
            for channel in range(8):
                bus.transfer(address, bytes([1 << channel]))
                found = [d["address"] for d in scan(bus, taken)]
                out.append({"channel": channel, "found": [a for a in found if a not in front],
                            "front": sorted(front - {address})})
        finally:
            bus.transfer(address, was)
    return out
