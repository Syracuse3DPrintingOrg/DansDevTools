"""Two made-up Modbus meters on a made-up RS-485 line, for trying the tool with nothing plugged in.

A pretend master asks unit 1 (an Eastron SDM120, always healthy) and unit 5 (a
PZEM-004T, which goes wrong now and then) for their readings. The frames are
real Modbus RTU bytes and go through the same decoder as a real line. Every
item is marked simulated, and its faults raise no alert on the launcher.
"""

from __future__ import annotations

import math
import random

from benchkit.codec import crc16_modbus, encode

from ..decoders import build_stream
from .base import Sink, Source

# What unit 5 does on its bad turns, in this order.
TROUBLES = ("damaged", "sag", "refused", "silent", "alarm")


def frame(*body: int) -> bytes:
    data = bytes(body)
    return data + crc16_modbus(data).to_bytes(2, "little")


def question(unit: int, address: int, count: int) -> bytes:
    return frame(unit, 4, address >> 8, address & 0xFF, count >> 8, count & 0xFF)


def answer(unit: int, words: list[int]) -> bytes:
    return frame(unit, 4, 2 * len(words), *(b for w in words for b in (w >> 8, w & 0xFF)))


class Meters:
    """The two loads: a heat pump behind unit 1, a kettle and a fridge behind unit 5."""

    def __init__(self, seed: int = 7) -> None:
        self.random = random.Random(seed)
        self.turn = 0
        self.energy = [1523.4, 40212.0]

    def _load(self, unit: int) -> tuple[float, float, float]:
        t, wobble = self.turn, self.random.uniform
        volts = 230.4 + 1.6 * math.sin(t / 37) + wobble(-0.3, 0.3)
        if unit == 1:
            amps, pf = 4.1 + 1.8 * math.sin(t / 55) + wobble(-0.05, 0.05), 0.94
        else:
            amps, pf = (8.7 if t % 90 < 25 else 0.62) + wobble(-0.03, 0.03), 0.98
        return volts, amps, pf

    def exchanges(self, trouble: str = "") -> list[tuple[bytes, bytes]]:
        """One round of the master: [(question, answer)], unit 5's with something wrong in it when asked."""
        self.turn += 1
        volts, amps, pf = self._load(1)
        watts, hz = volts * amps * pf, 50 + 0.03 * math.sin(self.turn / 11)
        self.energy[0] += watts / 3.6e6
        regs = [0] * 32
        for at, value in ((0, volts), (6, amps), (12, watts), (18, volts * amps), (24, watts * 0.31), (30, pf)):
            regs[at:at + 2] = encode(value, "f32")
        more = encode(hz, "f32") + encode(self.energy[0], "f32") + encode(0.0, "f32")
        out = [(question(1, 0, 32), answer(1, regs)), (question(1, 0x46, 6), answer(1, more))]
        volts, amps, pf = self._load(5)
        if trouble == "sag":
            volts = 92.5
        watts = volts * amps * pf
        self.energy[1] += watts / 3600
        regs = [round(volts * 10), *encode(round(amps * 1000), "u32", "little"), *encode(round(watts * 10), "u32", "little"),
                *encode(round(self.energy[1]), "u32", "little"), round(hz * 10), round(pf * 100),
                0xFFFF if trouble == "alarm" else 0]
        reply = answer(5, regs)
        if trouble == "damaged":
            # Two bytes changed on the way, as noise on a long cable does it.
            hurt = bytearray(reply)
            hurt[7] ^= 0x10
            hurt[8] ^= 0x03
            reply = bytes(hurt)
        out.append((question(5, 0, 10), b"" if trouble == "silent" else reply))
        if trouble == "refused":
            out.append((question(5, 200, 1), frame(5, 0x84, 2)))
        return out


class DemoSource(Source):
    GAP = 0.06  # seconds between frames, about what a meter takes to answer

    def run(self) -> None:
        maps = {int(u): m for u, m in self.cfg["unit_maps"].items()}
        sink = Sink(self, build_stream("modbus-rtu", self.ctx.maps, maps), 0)
        meters = Meters()
        self.running("started two simulated meters")
        every, bad = self.cfg.get("fault_every", 12), 0
        while not self.stopping.is_set():
            trouble = ""
            if every and meters.turn % every == every - 1:
                trouble, bad = TROUBLES[bad % len(TROUBLES)], bad + 1
            for asked, answered in meters.exchanges(trouble):
                for data in (asked, answered):
                    if data:
                        sink.got(data)
                        sink.tick(force=True)
                    if self.stopping.wait(self.GAP):
                        return
            if self.stopping.wait(max(0.05, self.cfg["interval"])):
                return

    def emit(self, item: dict) -> None:
        super().emit({**item, "simulated": True})
