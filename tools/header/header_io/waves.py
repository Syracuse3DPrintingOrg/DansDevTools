"""Signals made from numbers: for the example capture, the demo and the tests."""

from __future__ import annotations

from .capture import Capture, Channel
from .decode import crc8


class Wire:
    """A line that is told its level at a time, and remembers only the changes."""

    def __init__(self, name: str, level: int = 1, gpio: int | None = None) -> None:
        self.ch, self.now = Channel(name, level, [], gpio), level

    def set(self, t: float, level: int) -> None:
        if level != self.now:
            self.ch.edges.append(round(t))
            self.now = level


def uart(wire: Wire, t: float, data: bytes, baud: float = 9600, fmt: str = "8N1", idle: int = 1) -> float:
    bit = 1e9 / baud
    for byte in data:
        n = int(fmt[0])
        bits = [0] + [byte >> i & 1 for i in range(n)]
        if fmt[1] != "N":
            ones = sum(bits)
            bits.append(ones % 2 if fmt[1] == "E" else 1 - ones % 2)
        for b in bits:
            wire.set(t, b if idle else 1 - b)
            t += bit
        wire.set(t, idle)
        t += bit * float(fmt[2:])
    return t


def i2c(scl: Wire, sda: Wire, t: float, address: int, write: list[int] | None = None, read: list[int] | None = None,
        hz: float = 100_000, answers: bool = True) -> float:
    """A write, a read, or a write and a repeated start for the read."""
    q = 1e9 / hz / 4

    def byte(t: float, value: int, ack: int) -> float:
        for b in [value >> (7 - i) & 1 for i in range(8)] + [ack]:
            sda.set(t + q * 0.5, b)
            scl.set(t + q, 1)
            scl.set(t + 3 * q, 0)
            t += 4 * q
        return t
    parts = ([(0, write)] if write is not None else []) + ([(1, read)] if read is not None else [])
    for n, (rw, data) in enumerate(parts or [(0, [])]):
        if n:
            sda.set(t + q * 0.5, 1)
            scl.set(t + q, 1)
            t += 2 * q
        sda.set(t, 0)
        scl.set(t + q, 0)
        t = byte(t + q, address << 1 | rw, 0 if answers else 1)
        if not answers:
            break
        for k, value in enumerate(data):
            t = byte(t, value, 1 if rw and k == len(data) - 1 else 0)
    sda.set(t + q * 0.5, 0)
    scl.set(t + q, 1)
    sda.set(t + 2 * q, 1)
    return t + 8 * q


def spi(clk: Wire, mosi: Wire, miso: Wire | None, cs: Wire | None, t: float, out: bytes, back: bytes = b"",
        hz: float = 1_000_000, mode: int = 0) -> float:
    half, cpol, cpha = 5e8 / hz, mode >> 1, mode & 1
    if cs:
        cs.set(t, 0)
    t += half
    for n, byte in enumerate(out):
        answer = back[n] if n < len(back) else 0
        for i in range(7, -1, -1):
            at = t + (half if cpha else 0)
            if cpha:
                clk.set(t, 1 - cpol)
            mosi.set(at if not cpha else t + half * 0.1, byte >> i & 1)
            if miso:
                miso.set(at if not cpha else t + half * 0.1, answer >> i & 1)
            if cpha:
                clk.set(t + half, cpol)
            else:
                clk.set(t + half, 1 - cpol)
                clk.set(t + 2 * half, cpol)
            t += 2 * half
        t += half
    if cs:
        cs.set(t + half, 1)
    return t + 4 * half


def onewire(wire: Wire, t: float, data: list[int], present: bool = True) -> float:
    """A reset, the answer, and bytes in either direction, in microseconds a 1-Wire master keeps to."""
    us = 1000
    wire.set(t, 0)
    wire.set(t + 480 * us, 1)
    if present:
        wire.set(t + 510 * us, 0)
        wire.set(t + 630 * us, 1)
    t += 960 * us
    for byte in data:
        for i in range(8):
            wire.set(t, 0)
            wire.set(t + (6 if byte >> i & 1 else 60) * us, 1)
            t += 70 * us
    return t + 100 * us


def pwm(wire: Wire, t: float, hz: float, duty: float, count: int) -> float:
    for _ in range(count):
        wire.set(t, 1)
        wire.set(t + 1e9 / hz * duty / 100, 0)
        t += 1e9 / hz
    return t


def capture(wires: list[Wire], ns: float, title: str = "", source: str = "example") -> Capture:
    return Capture([w.ch for w in wires], round(ns), source, title=title)


def example() -> Capture:
    """What a sensor board might say: I2C to a temperature sensor, a serial line, and a servo."""
    scl, sda, tx, servo = Wire("SCL"), Wire("SDA"), Wire("TXD"), Wire("Servo", 0)
    t = 2e6
    for raw in (0x0BB8, 0x0BC0, 0x0BD0):
        t = i2c(scl, sda, t, 0x76, [0xFA], [raw >> 8, raw & 255, 0x00]) + 6e6
    i2c(scl, sda, t, 0x48, [0x00], None, answers=False)
    uart(tx, 1e6, b"T=21.4 C  RH=48 %\r\n", 9600)
    pwm(servo, 3e6, 50, 7.5, 2)
    return capture([scl, sda, tx, servo], 30e6, "Example: a sensor, a serial line and a servo")


def scratchpad(celsius: float) -> list[int]:
    raw = round(celsius * 16) & 0xFFFF
    data = [raw & 255, raw >> 8, 0x4B, 0x46, 0x7F, 0xFF, 0x0C, 0x10]
    return data + [crc8(data)]
