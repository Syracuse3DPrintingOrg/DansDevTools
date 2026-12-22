"""The MLX90641's arithmetic: the MLX90640's smaller and quieter relation, 16 x 12 points, on the same address.

Written from Melexis' datasheet 3901090641, revision 5, chapter 11, and checked against its worked example and Melexis'
library (github.com/melexis/mlx90641-library, Apache 2.0). The example prints Ta as 42.02 C, which leaves out the supply's
share in its own formula; with it Ta is 42.10 C, as in the library, and the object 80.24 C instead of 80.12 C. It differs from the MLX90640 in three ways that
matter: every word of calibration carries a Hamming code, both subpages measure every pixel (each with an offset of its
own), and there are eight ranges of temperature instead of four.
"""

from __future__ import annotations

import numpy as np

from .mlx90640 import EEPROM, EEPROM_WORDS, KELVIN, radiation, signed

WIDTH, HEIGHT = 16, 12
PIXELS = WIDTH * HEIGHT
AUX, AUX_WORDS = 0x0580, 48
VBE, CP, GAIN, PTAT, VDD = 192, 200, 202, 224, 234     # offsets into the pixels followed by the 48 shared words
REFLECTED_BELOW = 5.0                                    # 11.2.2.9: Tr is about Ta - 5

# Datasheet figure 15: which data bits each check bit covers. P4, the top bit, covers everything below it.
CHECKS = ((0, 1, 3, 4, 6, 8, 10, 11), (0, 2, 3, 5, 6, 9, 10, 12), (1, 2, 3, 7, 8, 9, 10, 13), (4, 5, 6, 7, 8, 9, 10, 14), tuple(range(16)))
# What a single flipped bit does to the five sums, and so which bit it was.
FLIPPED = {sum(1 << k for k, bits in enumerate(CHECKS) if bit in bits): bit for bit in range(16)}


def syndrome(word: int) -> int:
    return sum((sum(word >> bit & 1 for bit in bits) & 1) << k for k, bits in enumerate(CHECKS))


def encode(value: int) -> int:
    """An 11-bit value with its Hamming code, as it stands in the EEPROM."""
    word = value & 0x7FF
    for k, bits in enumerate(CHECKS):
        word |= (sum(word >> b & 1 for b in bits[:-1]) & 1) << bits[-1]
    return word


def decode(words) -> tuple[np.ndarray, int]:
    """(the words with their code checked and taken off, how many could not be put right)."""
    out, lost = np.array(words, dtype=np.int64), 0
    for i in range(16, len(out)):
        wrong = syndrome(int(out[i]))
        if wrong in FLIPPED:
            out[i] ^= 1 << FLIPPED[wrong]
        elif wrong:
            lost += 1
        out[i] &= 0x7FF
    return out, lost


class Calibration:
    def __init__(self, words) -> None:
        if len(words) != EEPROM_WORDS:
            raise ValueError("an MLX90641 has 832 words of calibration")
        ee, self.lost = decode(words)
        w = lambda address: int(ee[address - EEPROM])  # noqa: E731
        s = lambda address: int(signed(w(address), 11))  # noqa: E731
        long = lambda high, low: w(high) * 32 + w(low)  # noqa: E731
        self.k_vdd, self.vdd_25 = s(0x2427) * 32, s(0x2426) * 32                        # 11.1.1
        self.kv_ptat, self.kt_ptat = s(0x242B) / 4096, s(0x242A) / 8                    # 11.1.2
        self.ptat_25, self.alpha_ptat = long(0x2428, 0x2429), w(0x242C) / 128
        average, scale = int(signed(long(0x2411, 0x2412), 16)), 1 << (w(0x2410) >> 5)   # 11.1.3
        self.offset = np.array([average + signed(ee[at:at + PIXELS], 11) * scale for at in (0x40, 0x280)], dtype=float)
        scales = [part + 20 for a in (0x2419, 0x241A, 0x241B) for part in (w(a) >> 5, w(a) & 31)]     # 11.1.4
        tops = np.array([w(0x241C + i) / 2.0 ** scales[i] for i in range(6)])
        self.alpha = ee[0x100:0x100 + PIXELS] / 2047 * np.repeat(tops, 32)
        both = ee[0x1C0:0x1C0 + PIXELS]
        self.kta = (signed(both >> 5, 6) * 2.0 ** (w(0x2416) & 31) + s(0x2415)) / 2.0 ** (w(0x2416) >> 5)   # 11.1.5
        self.kv = (signed(both, 5) * 2.0 ** (w(0x2418) & 31) + s(0x2417)) / 2.0 ** (w(0x2418) >> 5)         # 11.1.6
        self.gain = long(0x2424, 0x2425)                                                # 11.1.7
        self.ks_ta = s(0x2422) / 2 ** 15                                                # 11.1.8
        self.corners = np.array([-40.0, -20.0, 0.0, 80.0, 120.0, w(0x243A), w(0x243C), w(0x243E)])          # 11.1.9
        slopes = (0x2435, 0x2436, 0x2437, 0x2438, 0x2439, 0x243B, 0x243D, 0x243F)
        self.ks_to = np.array([s(a) for a in slopes]) / 2.0 ** w(0x2434)                # 11.1.10
        k, c = self.ks_to, self.corners                                                 # 11.1.11
        corr = np.ones(8)
        corr[1] = 1 / (1 + k[1] * 20)
        corr[0] = corr[1] / (1 + k[0] * 20)
        for i in range(3, 8):
            corr[i] = corr[i - 1] * (1 + k[i - 1] * (c[i] - c[i - 1]))
        self.alpha_corr = corr
        self.cp_alpha = w(0x242D) / 2.0 ** w(0x242E)                                    # 11.1.13
        self.cp_offset = int(signed(long(0x242F, 0x2430), 16))                          # 11.1.14
        self.cp_kv = int(signed(w(0x2432), 6)) / 2.0 ** (w(0x2432) >> 6)                # 11.1.15
        self.cp_kta = int(signed(w(0x2431), 6)) / 2.0 ** (w(0x2431) >> 6)               # 11.1.16
        self.tgc = int(signed(w(0x2433), 9)) / 64                                       # 11.1.17
        self.resolution = w(0x2433) >> 9 & 3                                            # 11.1.18
        blank = (ee[0x40:0x100] == 0) & (ee[0x100:0x1C0] == 0) & (both == 0) & (ee[0x280:0x340] == 0)       # table 9, note 1
        self.broken, self.outliers = [int(p) for p in np.flatnonzero(blank)], []
        self.alpha[blank] = np.median(self.alpha)

    def problem(self) -> str:
        if self.lost > 4:
            return "the calibration did not pass its own check"
        if self.gain <= 0 or self.k_vdd == 0 or self.kt_ptat == 0 or not np.all(self.alpha > 0):
            return "the calibration makes no sense"
        return "too many points are marked as bad" if len(self.broken) > 8 else ""


def supply(cal: Calibration, words, control: int) -> float:
    correction = 2.0 ** (cal.resolution - (control >> 10 & 3))
    return (correction * float(signed(words[VDD], 16)) - cal.vdd_25) / cal.k_vdd + 3.3


def ambient(cal: Calibration, words, control: int) -> float:
    dv = supply(cal, words, control) - 3.3
    ptat, vbe = float(signed(words[PTAT], 16)), float(signed(words[VBE], 16))
    art = ptat / (ptat * cal.alpha_ptat + vbe) * 2 ** 18
    return (art / (1 + cal.kv_ptat * dv) - cal.ptat_25) / cal.kt_ptat + 25


def compensation(cal: Calibration, words, ta: float, vdd: float) -> float:
    gain = cal.gain / float(signed(words[GAIN], 16))
    return float(signed(words[CP], 16)) * gain - cal.cp_offset * (1 + cal.cp_kta * (ta - 25)) * (1 + cal.cp_kv * (vdd - 3.3))


def temperatures(cal: Calibration, words, control: int, subpage: int, emissivity: float = 1.0, tr: float | None = None,
                 cp: float | None = None) -> tuple[np.ndarray, float, float]:
    """(all 192 temperatures, Ta, Vdd). words: the pixels of this subpage, then the 48 shared words."""
    vdd, ta = supply(cal, words, control), ambient(cal, words, control)
    if tr is None:
        tr = ta - REFLECTED_BELOW
    raw = np.asarray(words)[:PIXELS].astype(np.uint16).view(np.int16).astype(float)
    pixel = raw * (cal.gain / float(signed(words[GAIN], 16)))
    pixel -= cal.offset[subpage] * (1 + cal.kta * (ta - 25)) * (1 + cal.kv * (vdd - 3.3))
    if cal.tgc:
        pixel -= cal.tgc * (compensation(cal, words, ta, vdd) if cp is None else cp)
    pixel /= emissivity
    a = (cal.alpha - cal.tgc * cal.cp_alpha) * (1 + cal.ks_ta * (ta - 25))
    around, slope = radiation(tr, ta, emissivity), cal.ks_to[2]
    root = lambda x: np.sqrt(np.sqrt(np.maximum(x, 1.0)))  # noqa: E731
    sx = slope * np.sqrt(np.sqrt(np.maximum(a ** 3 * pixel + a ** 4 * around, 0.0)))
    first = root(pixel / (a * (1 - slope * KELVIN) + sx) + around) - KELVIN
    which = np.clip(np.searchsorted(cal.corners, first, side="right") - 1, 0, 7)
    to = root(pixel / (a * cal.alpha_corr[which] * (1 + cal.ks_to[which] * (first - cal.corners[which]))) + around) - KELVIN
    return to, ta, vdd


def mend(cal: Calibration, picture: np.ndarray) -> None:
    for p in cal.broken:
        r, c = divmod(p, WIDTH)
        near = [r * WIDTH + x for x in (c - 1, c + 1) if 0 <= x < WIDTH]
        picture[p] = np.mean(picture[near])


def spoilt(words) -> bool:
    words = np.asarray(words)
    return bool(np.any(words[:PIXELS:WIDTH] == 0x7FFF)) or any(int(words[i]) == 0x7FFF for i in (VBE, CP, GAIN, PTAT, VDD))
