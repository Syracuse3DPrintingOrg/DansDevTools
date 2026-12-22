"""Sensors that are not there, for the tests and for /panel?demo=1.

FakeMlx90640 is the chip as its datasheet describes it: 832 words of calibration (the shared ones are the datasheet's
own example, Table 12), a RAM that is filled one subpage at a time at the rate in the control register, a status register
whose new-data bit has to be cleared, and no protection against being read while it fills. What it measures comes from a
scene, a drawn picture of temperatures, by working the datasheet's formulas backwards. So the whole way is tested:
bytes on the bus, tearing, the calibration, the emissivity.
"""

from __future__ import annotations

import time

import numpy as np

from . import mlx90640 as m
from .i2c import NoAnswer

# Datasheet Table 12, from 0x2410 to 0x243F.
EXAMPLE = [
    0x4210, 0xFFBB, 0x0202, 0xF202, 0xF2F2, 0xE2E2, 0xD1E1, 0xB1D1, 0xF10F, 0xF00F, 0xE0EF, 0xE0EF, 0xE1E1, 0xF3F2, 0xF404, 0xE504,
    0x79A6, 0x2F44, 0xFFDD, 0x2210, 0x3333, 0x2233, 0xEF01, 0x9ACC, 0xEEDC, 0x10FF, 0x2221, 0x3333, 0x2333, 0x0112, 0xEEFF, 0xBBDD,
    0x18EF, 0x2FF1, 0x5952, 0x9D68, 0x5454, 0x0994, 0x6956, 0x5354, 0x2363, 0xE446, 0xFBB5, 0x044B, 0xF020, 0x9797, 0x9797, 0x2889]
EXAMPLE_PIXEL = 11 * 32 + 15        # (12, 16), whose word in the example is 0x08A0


def example_eeprom(seed: int = 7, broken=(), outliers=(), tgc: int | None = None) -> list[int]:
    """The datasheet's calibration, with the 768 pixels it does not print filled in with values of the usual size."""
    rng = np.random.default_rng(seed)
    head = [0x00AE, 0x499A, 0x0000, 0x2061, 0x0005, 0x0320, 0x03E0, 0x1234, 0x5678, 0x018A, 0x0000, 0x0000, 0x1901, 0x0000, 0x0000, 0xBE33]
    offset = np.clip(np.round(rng.normal(0, 4, m.PIXELS)), -30, 30).astype(int)
    alpha = np.clip(np.round(rng.normal(0, 5, m.PIXELS)), -30, 30).astype(int)
    kta = rng.integers(-1, 2, m.PIXELS)
    pixels = ((offset & 63) << 10 | (alpha & 63) << 4 | (kta & 7) << 1).astype(int)
    pixels[pixels == 0] = 0x0400
    pixels[EXAMPLE_PIXEL] = 0x08A0
    for p in broken:
        pixels[p] = 0
    for p in outliers:
        pixels[p] |= 1
    words = head + list(EXAMPLE) + [int(p) for p in pixels]
    if tgc is not None:
        words[0x3C] = words[0x3C] & 0xFF00 | tgc & 0xFF
    return words


def signal(cal: m.Calibration, scene: np.ndarray, emissivity, tr: float, ta: float, vdd: float, gain: int, chess: bool = True, cp: float = 6.0):
    """The words a sensor would hold while it looks at a scene (flat, C): datasheet 11.2 backwards, both subpages."""
    k4 = lambda t: (np.asarray(t, dtype=float) + m.KELVIN) ** 4  # noqa: E731
    words = np.zeros(m.PIXELS + m.AUX_WORDS)
    kg = cal.gain / gain
    which = np.clip(np.searchsorted(cal.corners, scene, side="right") - 1, 0, 3)
    seen = np.asarray(emissivity) * (k4(scene) - k4(tr)) + k4(tr) - k4(ta)
    heat = (1 + cal.ks_ta * (ta - 25))
    drift = lambda kta, kv: (1 + kta * (ta - 25)) * (1 + kv * (vdd - 3.3))  # noqa: E731
    alpha = cal.alpha - cal.tgc * np.array(cal.cp_alpha)[cal.subpage[chess]]
    v = alpha * heat * cal.alpha_corr[which] * (1 + cal.ks_to[which] * (scene - cal.corners[which])) * seen + cal.tgc * cp
    if chess != cal.chess:
        v = v - cal.interleaved
    words[:m.PIXELS] = (v + cal.offset * drift(cal.kta, cal.kv)) / kg
    other = 0.0 if chess == cal.chess else cal.il_chess[0]
    words[m.CP0] = (cp + cal.cp_offset[0] * drift(cal.cp_kta, cal.cp_kv)) / kg
    words[m.CP1] = (cp + (cal.cp_offset[1] + other) * drift(cal.cp_kta, cal.cp_kv)) / kg
    words[m.GAIN] = gain
    words[m.VDD] = (vdd - 3.3) * cal.k_vdd + cal.vdd_25
    # Ta comes from two readings; the first is picked as in the example, the second worked out.
    ptat = 1711.0
    art = ((ta - 25) * cal.kt_ptat + cal.ptat_25) * (1 + cal.kv_ptat * (vdd - 3.3))
    words[m.PTAT] = ptat
    words[m.VBE] = ptat * 2 ** 18 / art - ptat * cal.alpha_ptat
    return words


class FakeMlx90640:
    """The chip on a bus. scene(t) gives (temperatures, emissivities), 24 x 32 each, as the person sees them."""

    address = 0x33

    def __init__(self, scene, eeprom=None, clock=time.monotonic, sleep=time.sleep, bus_hz: float = 400_000, noise: float = 0.0,
                 ta: float = 33.0, tr: float = 24.0, seed: int = 3) -> None:
        self.scene, self.clock, self.sleep, self.bus_hz = scene, clock, sleep, bus_hz
        self.eeprom = list(eeprom or example_eeprom())
        self.cal = m.Calibration(self.eeprom)
        self.ta, self.tr, self.noise, self.rng = ta, tr, noise, np.random.default_rng(seed)
        self.ram = np.full(m.PIXELS + m.AUX_WORDS, 0x7FFF, dtype=np.int64)
        self.control, self.status = self.eeprom[0x0C], 0
        self.sub, self.next = 1, clock() + 0.04 + self.period()
        self.gone, self.frozen, self.reads = False, False, 0

    def period(self) -> float:
        return 1 / m.RATES[self.control >> 7 & 7]

    def advance(self) -> None:
        now = self.clock()
        if self.frozen or now < self.next:
            return
        done = int((now - self.next) / self.period()) + 1
        for i in range(done):
            self.sub ^= 1
            if i >= done - 2:                             # what an older one left behind has been written over
                self.measure(self.next + i * self.period())
        self.next += done * self.period()

    def measure(self, t: float) -> None:
        chess = bool(self.control & 0x1000)
        temps, emissivity = self.scene(t)
        flat = np.fliplr(temps).reshape(-1), np.fliplr(emissivity).reshape(-1)    # column 1 is on the right (figure 3)
        words = signal(self.cal, flat[0], flat[1], self.tr, self.ta, 3.28, 6273, chess)
        if self.noise:
            # 0.1 C a second of averaging in the middle of the picture (Table 14), more where the lens gives less.
            spread = self.noise * np.sqrt(1 / self.period()) * np.median(self.cal.alpha) * 4 * (296.0 ** 3)
            words[:m.PIXELS] += self.rng.normal(0, spread, m.PIXELS)
        mine = np.flatnonzero(self.cal.subpage[chess] == self.sub)
        value = np.clip(np.round(words), -32768, 32766).astype(np.int64) & 0xFFFF
        broken = self.cal.broken
        self.ram[mine] = value[mine]
        if broken:
            self.ram[broken] = 0
        self.ram[m.PIXELS:] = value[m.PIXELS:]
        self.status = self.sub | m.NEW_DATA | self.status & 0x30

    def _word(self, address: int) -> int:
        if m.EEPROM <= address < m.EEPROM + m.EEPROM_WORDS:
            return self.eeprom[address - m.EEPROM]
        if m.RAM <= address < m.RAM + len(self.ram):
            return int(self.ram[address - m.RAM])
        return {m.STATUS: self.status, m.CONTROL: self.control}.get(address, 0)

    def transfer(self, address: int, write: bytes = b"", read: int = 0) -> bytes:
        if self.gone or address != self.address:
            raise NoAnswer("The sensor does not answer. Check its power and its wires.")
        self.reads += 1
        self.advance()
        if len(write) == 4:
            register, value = int.from_bytes(write[:2], "big"), int.from_bytes(write[2:], "big")
            if register == m.STATUS:
                self.status = self.status & 7 | value & 0x38
            elif register == m.CONTROL:
                self.control = value & 0x1FFF
        self.sleep((len(write) + 1) * 9 / self.bus_hz)
        start, out = int.from_bytes(write[:2], "big"), b""
        for at in range(0, read // 2, 16):                # the chip goes on measuring while it is being read
            self.advance()
            out += b"".join(self._word(start + i).to_bytes(2, "big") for i in range(at, min(at + 16, read // 2)))
            self.sleep(32 * 9 / self.bus_hz)
        return out

    def answers(self, address: int) -> bool:
        return not self.gone and address == self.address

    def close(self) -> None:
        pass


# Datasheet of the MLX90641, table 11, from 0x2410 to 0x243F, each word with its Hamming code.
EXAMPLE_41 = [
    0x0000, 0xB7E8, 0xD016, 0x0000, 0x0000, 0xC2FD, 0x1A43, 0xCA9A, 0x5164, 0x018C, 0x018C, 0x018C, 0x9CB1, 0x956C, 0xA5CC, 0x7DD1,
    0x6D7F, 0x3CD4, 0x27B8, 0x19E6, 0xF137, 0x7814, 0x2658, 0xEF9E, 0x917F, 0xF018, 0xE156, 0x4817, 0x1C80, 0x233E, 0xC826, 0xCFFC,
    0xA009, 0xBB53, 0xF194, 0xFC00, 0x7814, 0xED22, 0xED22, 0xED22, 0xED22, 0xED22, 0x80C8, 0xED22, 0x4190, 0xED22, 0xDA58, 0xED22]


def example_eeprom_41(seed: int = 5, broken=()) -> list[int]:
    from .mlx90641 import PIXELS, encode
    rng = np.random.default_rng(seed)
    offset = np.round(rng.normal(60, 12, PIXELS)).astype(int)
    alpha = np.clip(np.round(rng.normal(1900, 60, PIXELS)), 1500, 2047).astype(int)
    both = rng.integers(0, 8, PIXELS) << 5 | rng.integers(-2, 3, PIXELS) & 31
    second = offset + rng.integers(-3, 4, PIXELS)
    offset[88], second[88], alpha[88], both[88] = 73, 71, 2047, 0xC0          # pixel (6, 9) of the example
    for p in broken:
        offset[p] = second[p] = alpha[p] = both[p] = 0
    body = [encode(int(v)) for part in (offset, alpha, both, second) for v in part]
    head = [0, 0, 0, 0, 0, 0, 0, 0x4321, 0x8765, 0x0A11, 0x0040, 0, 0x0901, 0, 0, 0xBE33]
    return head + list(EXAMPLE_41) + body


def signal_41(cal, scene: np.ndarray, emissivity, tr: float, ta: float, vdd: float, gain: int, subpage: int, cp: float = 14.0):
    from . import mlx90641 as n
    k4 = lambda t: (np.asarray(t, dtype=float) + m.KELVIN) ** 4  # noqa: E731
    words, kg = np.zeros(n.PIXELS + n.AUX_WORDS), cal.gain / gain
    which = np.clip(np.searchsorted(cal.corners, scene, side="right") - 1, 0, 7)
    seen = np.asarray(emissivity) * (k4(scene) - k4(tr)) + k4(tr) - k4(ta)
    alpha = (cal.alpha - cal.tgc * cal.cp_alpha) * (1 + cal.ks_ta * (ta - 25))
    v = alpha * cal.alpha_corr[which] * (1 + cal.ks_to[which] * (scene - cal.corners[which])) * seen + cal.tgc * cp
    words[:n.PIXELS] = (v + cal.offset[subpage] * (1 + cal.kta * (ta - 25)) * (1 + cal.kv * (vdd - 3.3))) / kg
    words[n.CP] = (cp + cal.cp_offset * (1 + cal.cp_kta * (ta - 25)) * (1 + cal.cp_kv * (vdd - 3.3))) / kg
    words[n.GAIN], words[n.PTAT] = gain, 1752.0
    words[n.VDD] = (vdd - 3.3) * cal.k_vdd + cal.vdd_25
    art = ((ta - 25) * cal.kt_ptat + cal.ptat_25) * (1 + cal.kv_ptat * (vdd - 3.3))
    words[n.VBE] = 1752.0 * 2 ** 18 / art - 1752.0 * cal.alpha_ptat
    return words
