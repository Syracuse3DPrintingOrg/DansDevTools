"""A header that is not there: pins with signals on them, sensors, a flash chip and two temperature probes.

`python -m header_io --demo` runs the whole tool on it, for a look at the pages without a Raspberry Pi. The tests
use the same parts. The page says Demo in its status bar while it does.
"""

from __future__ import annotations

import json
import math
import random
import subprocess
import sys
import threading
import time

from . import waves
from .capture import Channel
from .hardware import CONSUMER, EVENT, BoardError
from .i2c import NoAnswer
from .onewire import OneWire
from .waves import Wire, scratchpad

ALTS = {0: "SDA0", 1: "SCL0", 2: "SDA1", 3: "SCL1", 4: "GPCLK0", 7: "SPI0_CE1_N", 8: "SPI0_CE0_N", 9: "SPI0_MISO", 10: "SPI0_MOSI",
        11: "SPI0_SCLK", 12: "PWM0_0", 13: "PWM0_1", 14: "TXD0", 15: "RXD0", 16: "CTS0", 17: "RTS0", 18: "PCM_CLK", 19: "PCM_FS", 20: "PCM_DIN", 21: "PCM_DOUT"}


class Loop:
    """A signal that repeats: a channel over a period."""

    def __init__(self, ch: Channel, period: float) -> None:
        self.ch, self.period = ch, round(period)

    def at(self, t: int) -> int:
        return self.ch.at(t % self.period)

    def between(self, a: int, b: int) -> list[tuple[int, int]]:
        """(time, level after) for every change in (a, b]."""
        out, start = [], a - a % self.period
        if not self.ch.edges:
            return out
        while start <= b:
            for i, e in enumerate(self.ch.edges):
                if a < start + e <= b:
                    out.append((start + e, self.ch.first ^ (i & 1) ^ 1))
            start += self.period
        return out


def signals() -> dict[int, Loop]:
    pwm, tx, scl, sda = Wire("pwm", 0), Wire("tx"), Wire("scl"), Wire("sda")
    waves.pwm(pwm, 100_000, 1000, 30, 1)
    end = waves.uart(tx, 1e6, b"$GPGGA,120000,,,,,0,00,,,M,,M,,*66\r\n", 9600)
    t = 5e5
    for reg in (0xFA, 0xF7):
        t = waves.i2c(scl, sda, t, 0x76, [reg], [0x81, 0x4C, 0x00]) + 4e5
    return {23: Loop(pwm.ch, 1_000_000), 24: Loop(tx.ch, end + 6e7), 5: Loop(sda.ch, t + 6e6), 6: Loop(scl.ch, t + 6e6)}


class DemoEdges:
    def __init__(self, board: "DemoBoard", gpios: list[int]) -> None:
        self.board, self.gpios, self.at, self.count = board, gpios, time.monotonic_ns(), 0
        self.extra: list[tuple[int, int, int]] = []

    def raw(self, timeout: float) -> bytes:
        time.sleep(min(timeout, 0.02) if timeout else 0)
        now, found = time.monotonic_ns(), []
        for g in self.gpios:
            loop = self.board.loops.get(g)
            if loop:
                found += [(t, level, g) for t, level in loop.between(self.at, now)]
        found += self.extra
        self.extra, self.at = [], now
        out = b""
        for t, level, g in sorted(found)[-1024:]:
            self.count += 1
            out += EVENT.pack(t, 1 if level else 2, g, self.count, self.count)
        return out

    def level(self, gpio: int) -> int:
        return self.board.level(gpio)

    def pull(self, gpio: int, pull: str) -> None:
        was = self.level(gpio)
        self.board.pins[gpio]["pull"] = pull or self.board.pins[gpio]["pull"]
        if self.level(gpio) != was:
            self.extra.append((time.monotonic_ns() + 1500, 1 - was, gpio))

    def close(self) -> None:
        for g in self.gpios:
            self.board.pins[g]["consumer"] = ""


class DemoOutput:
    def __init__(self, board: "DemoBoard", gpio: int) -> None:
        self.board, self.gpio = board, gpio

    def set(self, level: int) -> None:
        self.board.pins[self.gpio]["out"] = level

    def close(self) -> None:
        self.board.pins[self.gpio].update(function="input", consumer="")


class DemoBoard:
    demo = True

    def __init__(self) -> None:
        self.loops = signals()
        self.held: dict[int, int] = {}      # pins something outside holds: {gpio: level}
        self.pins = {n: {"function": "input", "alt": "", "pull": "up" if n <= 8 else "down", "consumer": "", "out": 0}
                     for n in range(28)}
        for n, name in ((2, "SDA1"), (3, "SCL1")):
            self.pins[n].update(function=name, alt="a0", consumer="kernel")
            self.held[n] = 1
        for n, name in ((9, "SPI0_MISO"), (10, "SPI0_MOSI"), (11, "SPI0_SCLK")):
            self.pins[n].update(function=name, alt="a0", consumer="kernel")
        for n in (7, 8):
            self.pins[n].update(function="output", consumer=f"spi0 CS{8 - n}", out=1)
        self.pins[4].update(consumer="onewire@0")
        self.pins[14].update(function="TXD1", alt="a5", pull="none")
        self.pins[15].update(function="RXD1", alt="a5", pull="up")
        self.held[14] = 1

    def info(self) -> dict:
        return {"model": "Raspberry Pi 4 Model B (demo)", "ok": True, "why": "", "console": True, "sees_functions": True,
                "fast": True}

    def functions(self) -> dict[int, list[str]]:
        return {g: [a, *(["TXD3", "SDA3"] if g == 4 else ["PWM0_0"] if g == 18 else ["PWM0_1"] if g == 19 else [])]
                for g, a in ALTS.items()}

    def level(self, gpio: int) -> int:
        pin = self.pins[gpio]
        if pin["function"] == "output":
            loop = self.loops.get(gpio)
            return loop.at(time.monotonic_ns()) if loop and pin.get("signal") else pin["out"]
        if gpio in self.loops:
            return self.loops[gpio].at(time.monotonic_ns())
        return self.held.get(gpio, 1 if pin["pull"] == "up" else 0)

    def levels(self) -> int:
        return sum(self.level(g) << g for g in range(28))

    def read(self) -> dict[int, dict]:
        return {n: {k: p[k] for k in ("function", "alt", "pull", "consumer")} | {"level": self.level(n)}
                for n, p in self.pins.items()}

    def _take(self, gpio: int) -> dict:
        if self.pins[gpio]["consumer"]:
            raise BoardError(f"GPIO {gpio} is in use by another program on this device.")
        return self.pins[gpio]

    def set_input(self, gpio: int, pull: str = "") -> None:
        pin = self._take(gpio)
        pin.update(function="input", alt="", pull=pull or pin["pull"])

    def drive(self, gpio: int, level: int) -> DemoOutput:
        self._take(gpio).update(function="output", alt="", consumer=CONSUMER, out=level)
        return DemoOutput(self, gpio)

    def edges(self, gpios: list[int]) -> DemoEdges:
        for g in gpios:
            self._take(g).update(function="input", alt="", consumer=CONSUMER)
        return DemoEdges(self, gpios)

    def put_back(self, gpio: int, alt: str, pull: str) -> None:
        self.pins[gpio].update(function={14: "TXD1", 15: "RXD1"}.get(gpio, ALTS.get(gpio, "input")), alt=alt, pull=pull)

    def burst(self, spec: dict, stop=None, force=None) -> dict:
        gpios, start = [g for g in range(28) if spec["mask"] >> g & 1], time.monotonic_ns()
        ns, trigger, end = spec["ns"], spec.get("trigger"), start + int(spec.get("wait", 0) * 1e9)

        def word(t: int) -> int:
            return sum((self.loops[g].at(t) if g in self.loops else self.level(g)) << g for g in gpios)

        def moves(a: int, b: int) -> list[int]:
            return sorted({t for g in gpios if g in self.loops for t, _ in self.loops[g].between(a, b)})
        hit, was, at = None, word(start), start
        if trigger:
            care, want = trigger["care"], trigger["want"]
            if want is not None and not trigger.get("edge") and was & care == want:
                trigger = None
        while trigger and hit is None and not (force and force.is_set()):
            if (stop and stop.is_set()) or at > end:
                return {"triggered": False}
            time.sleep(0.02)
            for t in moves(at, at := time.monotonic_ns()):
                now = word(t)
                if (now ^ was) & care and (want is None or now & care == want):
                    hit = t
                    break
                was = now
        begin = hit - ns // 10 if hit else at
        time.sleep(min(0.2, ns / 1e9))
        changes = [[0, word(begin)]] + [[t - begin, word(t)] for t in moves(begin, (hit or begin) + ns)]
        return {"triggered": True, "changes": changes, "ns": (hit or begin) + ns - begin, "at": hit - begin if hit else None,
                "step_ns": 250, "worst_ns": 21_000, "full": False}

    def pulser(self, spec: dict) -> subprocess.Popen:
        proc = subprocess.Popen([sys.executable, "-m", "header_io.rt", "pulse", json.dumps({**spec, "chip": "demo"})],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        for g in [spec["gpio"]] + ([spec["dir_gpio"]] if spec.get("dir_gpio") is not None else []):
            self.pins[g].update(function="output", alt="", consumer=CONSUMER, signal=g == spec["gpio"], out=spec.get("dir", 0))
        kept, w = self.loops.get(spec["gpio"]), Wire("out", 0)
        hz = spec.get("hz") or spec.get("speed") or (50 if spec["mode"] == "servo" else 1e6 / spec.get("period_us", 1000))
        waves.pwm(w, 0, hz, spec.get("duty", 5 if spec["mode"] != "servo" else spec["us"] / 200), 1)
        self.loops[spec["gpio"]] = Loop(w.ch, 1e9 / hz)

        def tidy() -> None:
            proc.wait()
            for g in [spec["gpio"]] + ([spec["dir_gpio"]] if spec.get("dir_gpio") is not None else []):
                self.pins[g].update(function="input", consumer="", signal=False)
            if kept:
                self.loops[spec["gpio"]] = kept
            else:
                self.loops.pop(spec["gpio"], None)
        threading.Thread(target=tidy, daemon=True).start()
        return proc


# ---------- I2C ----------

class RegPart:
    """A part with numbered registers. width 2 is a part whose registers are 16 bits, high byte first."""

    def __init__(self, regs: dict[int, int] | None = None, width: int = 1, live=None) -> None:
        self.width, self.live, self.at, self.written = width, live, 0, []
        self.regs = dict(regs or {})

    def transfer(self, write: bytes, read: int) -> bytes:
        if write:
            self.at = write[0]
            data = write[1:]
            if data:
                self.written.append(bytes(write))
                if self.width == 1:
                    for i, b in enumerate(data):
                        self.regs[self.at + i] = b
                elif len(data) >= 2:
                    self.regs[self.at] = data[0] << 8 | data[1]
        if self.live:
            self.live(self.regs)
        if self.width == 1:
            return bytes(self.regs.get(self.at + i & 0xFF, 0) for i in range(read))
        out = b"".join(self.regs.get(self.at + i, 0xFFFF).to_bytes(2, "big") for i in range((read + 1) // 2))
        return out[:read]


class Memory:
    """An AT24C32: two bytes of address, 4 kB."""

    def __init__(self, data: bytes) -> None:
        self.data, self.at = bytearray(data), 0

    def transfer(self, write: bytes, read: int) -> bytes:
        if len(write) >= 2:
            self.at = (write[0] << 8 | write[1]) % len(self.data)
        elif write:
            self.at = write[0]
        out = bytes(self.data[(self.at + i) % len(self.data)] for i in range(read))
        self.at += read
        return out


class Pins8:
    """A PCF8574: whatever is written is its pins."""

    def __init__(self) -> None:
        self.value = 0xFF

    def transfer(self, write: bytes, read: int) -> bytes:
        if write:
            self.value = write[-1]
        return bytes([self.value]) * read


# The worked example of the BMP280's datasheet, with humidity calibration from a real BME280.
BME = {0xD0: 0x60, 0xF4: 0x27}
for _i, _v in enumerate((27504, 26435, -1000, 36477, -10685, 3024, 2855, 140, -7, 15500, -14600, 6000)):
    BME[0x88 + 2 * _i], BME[0x89 + 2 * _i] = _v & 255, _v >> 8 & 255
BME |= dict(zip((0xA1, 0xE1, 0xE2, 0xE3, 0xE4, 0xE5, 0xE6, 0xE7), (75, 0x6A, 0x01, 0, 0x13, 0x29, 0x03, 0x1E)))


def _bme_live(r: dict) -> None:
    t = time.time()
    ut, up = 519888 + int(6000 * math.sin(t / 40)), 415148 + int(900 * math.sin(t / 25))
    r[0xF7], r[0xF8], r[0xF9] = up >> 12, up >> 4 & 255, (up & 15) << 4
    r[0xFA], r[0xFB], r[0xFC] = ut >> 12, ut >> 4 & 255, (ut & 15) << 4
    uh = 27000 + int(900 * math.sin(t / 30))
    r[0xFD], r[0xFE] = uh >> 8, uh & 255


def _clock_live(r: dict) -> None:
    n = time.gmtime()
    bcd = lambda v: v // 10 << 4 | v % 10  # noqa: E731
    r.update({0: bcd(n.tm_sec), 1: bcd(n.tm_min), 2: bcd(n.tm_hour), 3: n.tm_wday + 1, 4: bcd(n.tm_mday), 5: bcd(n.tm_mon),
              6: bcd(n.tm_year % 100), 0x0E: 0x1C, 0x0F: 0, 0x11: 23, 0x12: 0x40})


def _ina_live(r: dict) -> None:
    r[1] = 4200 + random.randint(-40, 40)                      # 42 mV over 100 mOhm
    r[2] = 3060 + random.randint(-1, 1) << 3 | 2


def parts_on_the_bus() -> dict:
    return {0x20: RegPart({0x00: 0xF0, 0x01: 0xFF, 0x12: 0x35, 0x13: 0x02, 0x14: 0x05}),
            0x27: Pins8(),
            0x3C: RegPart(),
            0x40: RegPart({0: 0x399F}, 2, _ina_live),
            0x57: Memory(b"DDT demo memory\x00" + bytes(range(256)) * 15 + b"\xff" * 240),
            0x68: RegPart({}, 1, _clock_live),
            0x76: RegPart(BME, 1, _bme_live)}


class DemoBus:
    def __init__(self, number: int = 1, parts: dict | None = None) -> None:
        self.number, self.lock, self.parts = number, threading.RLock(), parts if parts is not None else parts_on_the_bus()

    def transfer(self, address: int, write: bytes = b"", read: int = 0) -> bytes:
        part = self.parts.get(address)
        if part is None:
            raise NoAnswer(f"Nothing answers at 0x{address:02X} on bus {self.number}. Check its power and its wires.")
        return part.transfer(bytes(write), read)

    def answers(self, address: int) -> bool:
        return address in self.parts

    def close(self) -> None:
        pass


def demo_buses() -> list[dict]:
    return [{"n": 1, "name": "I2C bus 1", "where": "GPIO 2 and 3", "open": True, "taken": {}}]


# ---------- SPI and 1-Wire ----------

class DemoSpi:
    """A W25Q80, 1 MB, about a third of it written."""

    def __init__(self) -> None:
        rng = random.Random(7)
        self.data = bytes(rng.randbytes(340_000)) + b"\xff" * (1048576 - 340_000)
        self.sfdp = bytearray(b"\xff" * 256)
        self.sfdp[0:16] = b"SFDP\x05\x01\x00\xff\x00\x05\x01\x10\x80\x00\x00\xff"
        self.sfdp[0x80:0x88] = b"\xe5\x20\xf9\xff" + (8 * 1048576 - 1).to_bytes(4, "little")

    def transfer(self, data: bytes, hz: int = 1_000_000, mode: int = 0) -> bytes:
        n, at = len(data), int.from_bytes(data[1:4], "big")
        if data[0] == 0x9F:
            return (b"\x00\xef\x40\x14" + b"\x00" * n)[:n]
        if data[0] == 0x5A:
            return b"\x00" * 5 + bytes(self.sfdp[at:at + n - 5])
        if data[0] == 0x03:
            time.sleep(0.0004)
            return b"\x00" * 4 + self.data[at:at + n - 4]
        return b"\x00" * n

    def close(self) -> None:
        pass


def fill_w1(root) -> None:
    """The kernel's 1-Wire folder with two DS18B20."""
    (root / "w1_bus_master1").mkdir(parents=True, exist_ok=True)
    for ident, t in (("28-0b2391f1c07e", 21.5), ("28-0b2392a4d911", 4.25)):
        (root / ident).mkdir(exist_ok=True)
        hexed = " ".join(f"{b:02x}" for b in scratchpad(t))
        (root / ident / "w1_slave").write_text(f"{hexed} : crc={scratchpad(t)[8]:02x} YES\n{hexed} t={int(t * 1000)}\n")


class Demo:
    """In the place of app.Real."""

    def __init__(self, bus: DemoBus | None = None) -> None:
        self.board, self.bus, self.on = DemoBoard(), bus or DemoBus(), True

    def onewire(self, state_dir):
        fill_w1(state_dir / "w1")
        return OneWire(state_dir, str(state_dir / "w1"))

    def i2c_buses(self) -> list[dict]:
        return demo_buses() if self.on else []

    def i2c_open(self, n: int) -> DemoBus:
        return self.bus

    def spi_ports(self) -> list[dict]:
        return [{"id": "0.0", "name": "SPI 0, chip select 0", "where": "chip select on GPIO 8", "path": "demo"},
                {"id": "0.1", "name": "SPI 0, chip select 1", "where": "chip select on GPIO 7", "path": "demo"}] if self.on else []

    def spi_open(self, path: str) -> DemoSpi:
        return DemoSpi()
