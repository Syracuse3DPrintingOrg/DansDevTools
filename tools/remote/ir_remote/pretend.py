"""A receiver, an LED and remotes that are not there, for the tests and the demo.

The receiver behaves as Vishay's TSOP382 data sheet says: low while it hears a carrier, marks a few periods longer or
shorter than they were sent, nothing at all from bursts under six periods. The SPI port keeps time by a core clock that
goes down when nothing has happened for a while, as a Raspberry Pi 4's does, and its light falls on the receiver.
"""

from __future__ import annotations

import random
import threading
import time

from . import codes
from .wire import PER_PERIOD, SpiSender, WireError


class PretendReceiver:
    how = "pin"

    def __init__(self, light: "Light", gpio: int) -> None:
        self.light, self.gpio = light, gpio
        self.edges: list[tuple[int, int]] = []
        self.wait = threading.Condition()
        light.receivers.append(self)

    def connected(self) -> bool:
        return self.light.connected

    def read(self, timeout: float) -> list[tuple[int, int]]:
        with self.wait:
            if not self.light.plugged:
                raise WireError(f"GPIO {self.gpio} is in use by Pins and Buses. Release it there, or pick another pin.")
            if not self.edges:
                self.wait.wait(timeout)
            out, self.edges = self.edges, []
            return out

    def add(self, edges: list[tuple[int, int]]) -> None:
        with self.wait:
            self.edges += edges
            self.wait.notify_all()

    def close(self) -> None:
        if self in self.light.receivers:
            self.light.receivers.remove(self)


class Light:
    """What is in the air: whoever sends, every receiver hears it."""

    def __init__(self, seed: int = 5) -> None:
        self.receivers: list[PretendReceiver] = []
        self.connected, self.plugged, self.mirror = True, True, True
        self.rng = random.Random(seed)

    def shine(self, times: list[int], at: int | None = None, excess: int = 55, jitter: float = 14) -> None:
        """times: mark first, µs."""
        at = at if at is not None else time.monotonic_ns() // 1000
        edges, t = [], float(at)
        for i, d in enumerate(times):
            level = 1 if i % 2 == 0 else 0
            wobble = self.rng.gauss(0, jitter)
            edges.append((round(t + (0 if level else excess) + wobble), level))
            t += d
        edges.append((round(t + excess), 0))
        for r in list(self.receivers):
            if self.connected:
                r.add(edges)


class PretendSpi:
    """SpiPort's shape. clock is the core clock now, assumed what the driver thinks it is."""

    def __init__(self, light: Light | None = None, real_time: bool = False) -> None:
        self.light, self.real_time = light, real_time
        self.assumed, self.clock, self.wakes = 500e6, 500e6, True
        self.sent: list[tuple[bytes, int, float]] = []
        self.idle = 0
        self.closed = False

    def __call__(self, data: bytes, rate: int) -> float:
        if len(data) > 4096:
            raise WireError("The signal could not be sent: SPI did not take it.")
        divide = -(-self.assumed // rate)
        divide += divide % 2
        real = self.clock / divide
        took = len(data) * (8 if len(data) >= 96 else 9) / real + 150e-6
        if self.clock < self.assumed and self.wakes:
            self.idle += 1
            if self.idle > 3:
                self.clock = self.assumed
        if any(data):
            self.sent.append((data, rate, real))
            if self.light and self.light.mirror:
                times, hz = seen(data, real)
                if times and 34000 <= hz <= 42000:
                    self.light.shine(times, excess=30, jitter=9)
            if self.real_time:
                time.sleep(len(data) * 8 / real)
        return took

    def close(self) -> None:
        self.closed = True


def seen(data: bytes, rate: float) -> tuple[list[int], float]:
    """What a receiver makes of bits: the marks and spaces in µs, and the carrier in Hz."""
    bits = "".join(f"{b:08b}" for b in data)
    ones = [i for i, b in enumerate(bits) if b == "1"]
    if not ones:
        return [], 0.0
    marks, start, last = [], ones[0], ones[0]
    for i in ones[1:]:
        if i - last > 2 * PER_PERIOD:
            marks.append((start, last + PER_PERIOD))
            start = i
        last = i
    marks.append((start, last + PER_PERIOD))
    out: list[int] = []
    end = None
    for a, b in marks:
        if (b - a) / PER_PERIOD < 6:
            continue
        if end is not None:
            out.append(round((a - end) * 1e6 / rate))
        out.append(round((b - a) * 1e6 / rate))
        end = b
    return out, rate / PER_PERIOD


class PretendHardware:
    demo = True

    def __init__(self, light: Light | None = None, real_time: bool = False) -> None:
        self.light = light or Light()
        self.spi = PretendSpi(self.light, real_time)
        self.no_spi = False

    def receiver(self, gpio: int) -> PretendReceiver:
        if not self.light.plugged:
            raise WireError(f"GPIO {gpio} is in use by Pins and Buses. Release it there, or pick another pin.")
        return PretendReceiver(self.light, gpio)

    def sender(self) -> SpiSender:
        if self.no_spi:
            raise WireError("SPI is switched off on this device, and the LED hangs on its data pin. It takes the line dtparam=spi=on in "
                            "/boot/firmware/config.txt and a restart.")
        return SpiSender(port=self.spi)


def remote_presses(light: Light, signal: dict, frames: int = 2, toggle: int = 0, **how) -> None:
    """Somebody presses a key of a remote that is not there."""
    out, n = [], 0
    for times, gap, may_end in codes.press(signal, toggle):
        out += times
        n += 1
        if may_end and n >= frames:
            break
        out.append(gap)
    light.shine(out, **how)
