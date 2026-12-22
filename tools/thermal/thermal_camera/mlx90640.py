"""The MLX90640's arithmetic: 832 words of calibration and 834 of measurement in, 768 temperatures out.

Written from Melexis' datasheet 3901090640, revision 13, chapter 11 (the section is named at each step), and checked
against its worked example and against Melexis' own C library (github.com/melexis/mlx90640-library, Apache 2.0,
February 2023). tests/test_mlx90640.py has both. Where they do not agree, this is what is done here and why:

- Emissivity. The datasheet divides the pixel by the emissivity and then takes the compensation pixel away; the library
  takes it away first, and so does the datasheet of the newer MLX90641. The compensation pixel sees the package, not the
  object, so it goes first here too. It is the same thing on parts whose TGC is 0 (the third letter of the type an A).
- The compensation pixel's sensitivity. The datasheet takes that of the subpage at hand, the library the mean of the two.
  The datasheet's is used. They are 0.05 C apart in the middle of a picture at 80 C, and up to 1 C in a corner at 400 C.
- The datasheet's result for the compensation pixel of subpage 1 (21.63) does not follow from the line above it, which
  comes to 25.78, and so does the library's. Its final 80.36 C carries that slip; without it the example gives 80.15 C.
- The second pass (11.2.2.9.1.3) is done in every range, as the library does. In the basic range it moves the result
  by less than 0.1 C.
"""

from __future__ import annotations

import numpy as np

WIDTH, HEIGHT = 32, 24
PIXELS = WIDTH * HEIGHT
KELVIN = 273.15
# Addresses, datasheet 10.7. RAM and EEPROM are read as 16-bit words.
EEPROM, EEPROM_WORDS = 0x2400, 832
RAM, AUX, AUX_WORDS = 0x0400, 0x0700, 64
STATUS, CONTROL = 0x8000, 0x800D
NEW_DATA, CLEAR = 0x0008, 0x0030            # what the library writes to take a picture as read
RATES = (0.5, 1, 2, 4, 8, 16, 32, 64)       # subpages a second, by the three bits of the control register
# Where a measurement keeps the shared values, as offsets into the words from RAM on: datasheet figure 14.
VBE, CP0, GAIN, PTAT, CP1, VDD = 768, 776, 778, 800, 808, 810
REFLECTED_BELOW = 8.0                       # 11.2.2.9: with nothing better known, Tr is about Ta - 8


def signed(value, bits: int):
    """Two's complement of a field already moved to the bottom."""
    half = 1 << (bits - 1)
    return (np.asarray(value, dtype=np.int64) & ((1 << bits) - 1) ^ half) - half


def nibbles(words) -> np.ndarray:
    """Four signed 4-bit numbers from each word, the lowest first."""
    return np.array([signed(w >> s, 4) for w in np.asarray(words, dtype=np.int64) for s in (0, 4, 8, 12)])


class Calibration:
    """What the EEPROM says about one sensor (datasheet 11.1)."""

    def __init__(self, words) -> None:
        ee = np.asarray(words, dtype=np.int64)
        if ee.shape != (EEPROM_WORDS,):
            raise ValueError("an MLX90640 has 832 words of calibration")
        w = lambda address: int(ee[address - EEPROM])  # noqa: E731
        s = lambda address, shift, bits: int(signed(w(address) >> shift, bits))  # noqa: E731
        rows, cols = np.divmod(np.arange(PIXELS), WIDTH)
        odd_row, odd_col = rows % 2 == 0, cols % 2 == 0       # the datasheet counts from 1
        pixel = ee[0x40:]

        self.k_vdd = s(0x2433, 8, 8) * 32                                               # 11.1.1
        self.vdd_25 = ((w(0x2433) & 0xFF) - 256) * 32 - 8192
        self.kv_ptat = s(0x2432, 10, 6) / 4096                                          # 11.1.2
        self.kt_ptat = s(0x2432, 0, 10) / 8
        self.ptat_25 = s(0x2431, 0, 16)
        self.alpha_ptat = (w(0x2410) >> 12) / 4 + 8
        scale = w(0x2410)                                                               # 11.1.3
        self.offset = (s(0x2411, 0, 16) + (nibbles(ee[0x12:0x18])[rows] << (scale >> 8 & 15))
                       + (nibbles(ee[0x18:0x20])[cols] << (scale >> 4 & 15)) + (signed(pixel >> 10, 6) << (scale & 15))).astype(float)
        self.il_chess = (s(0x2435, 0, 6) / 16, s(0x2435, 6, 5) / 2, s(0x2435, 11, 5) / 8)   # 11.1.3.1
        scale = w(0x2420)                                                               # 11.1.4
        self.alpha = (w(0x2421) + (nibbles(ee[0x22:0x28])[rows] << (scale >> 8 & 15))
                      + (nibbles(ee[0x28:0x30])[cols] << (scale >> 4 & 15)) + (signed(pixel >> 4, 6) << (scale & 15))) / 2.0 ** ((scale >> 12) + 30)
        kv_scale, kta_1, kta_2 = w(0x2438) >> 8 & 15, (w(0x2438) >> 4 & 15) + 8, w(0x2438) & 15
        by_place = lambda oo, eo, oe, ee_: np.where(odd_row, np.where(odd_col, oo, oe), np.where(odd_col, eo, ee_))  # noqa: E731
        self.kv = by_place(s(0x2434, 12, 4), s(0x2434, 8, 4), s(0x2434, 4, 4), s(0x2434, 0, 4)) / 2.0 ** kv_scale    # 11.1.5
        self.kta = (by_place(s(0x2436, 8, 8), s(0x2436, 0, 8), s(0x2437, 8, 8), s(0x2437, 0, 8))                    # 11.1.6
                    + (signed(pixel >> 1, 3) << kta_2)) / 2.0 ** kta_1
        self.gain = s(0x2430, 0, 16)                                                    # 11.1.7
        self.ks_ta = s(0x243C, 8, 8) / 8192                                             # 11.1.8
        step = (w(0x243F) >> 12 & 3) * 10                                               # 11.1.9
        ct3 = (w(0x243F) >> 4 & 15) * step
        self.corners = np.array([-40.0, 0.0, ct3, ct3 + (w(0x243F) >> 8 & 15) * step])
        ks_scale = 2.0 ** ((w(0x243F) & 15) + 8)                                        # 11.1.10
        self.ks_to = np.array([s(0x243D, 0, 8), s(0x243D, 8, 8), s(0x243E, 0, 8), s(0x243E, 8, 8)]) / ks_scale
        k, c = self.ks_to, self.corners                                                 # 11.1.11
        self.alpha_corr = np.array([1 / (1 + k[0] * 40), 1.0, 1 + k[1] * c[2], (1 + k[1] * c[2]) * (1 + k[2] * (c[3] - c[2]))])
        cp0 = (w(0x2439) & 0x3FF) / 2.0 ** ((w(0x2420) >> 12) + 27)                     # 11.1.12
        self.cp_alpha = (cp0, cp0 * (1 + s(0x2439, 10, 6) / 128))
        off = s(0x243A, 0, 10)                                                          # 11.1.13
        self.cp_offset = (off, off + s(0x243A, 10, 6))
        self.cp_kv = s(0x243B, 8, 8) / 2.0 ** kv_scale                                  # 11.1.14
        self.cp_kta = s(0x243B, 0, 8) / 2.0 ** kta_1                                    # 11.1.15
        self.tgc = s(0x243C, 0, 8) / 32                                                 # 11.1.16
        self.resolution = w(0x2438) >> 12 & 3                                           # 11.1.17
        self.chess = not w(0x240A) & 0x0800     # the pattern it was calibrated in: the library, not in the datasheet

        # Table 10, notes 1 and 2: a pixel whose word is 0 has failed, one with the lowest bit set is out of tolerance.
        self.broken = [int(p) for p in np.flatnonzero(pixel == 0)]
        self.outliers = [int(p) for p in np.flatnonzero((pixel & 1 == 1) & (pixel != 0))]
        # Which subpage measures which pixel, by reading pattern (11.2.2.7), and the interleaved correction.
        self.subpage = {False: rows % 2, True: (rows + cols) % 2}
        n = np.arange(1, PIXELS + 1)
        turn = 1 - 2 * (rows % 2)
        conversion = ((n + 1) // 4 - (n + 2) // 4 + n // 4 - (n - 1) // 4) * turn
        self.interleaved = self.il_chess[2] * (2 * (rows % 2) - 1) - self.il_chess[1] * conversion
        self._mend = {chess: self._neighbours(chess) for chess in (False, True)}
        self.sort()

    def sort(self) -> None:
        """What each subpage needs, picked out once, so that a picture costs a few additions and two roots."""
        self._fields = {}
        for chess in (False, True):
            for sub in (0, 1):
                at = np.flatnonzero(self.subpage[chess] == sub)
                self._fields[chess, sub] = (at, self.offset[at], self.kta[at], self.kv[at],
                                            self.alpha[at] - self.tgc * self.cp_alpha[sub], self.interleaved[at])

    def _neighbours(self, chess: bool) -> list[tuple[int, list[int]]]:
        """For each bad pixel the good ones measured in the same subpage beside it, to stand in for it."""
        bad = set(self.broken) | set(self.outliers)
        out = []
        for p in sorted(bad):
            r, c = divmod(p, WIDTH)
            steps = ((-1, -1), (-1, 1), (1, -1), (1, 1)) if chess else ((0, -1), (0, 1))
            near = [(r + i) * WIDTH + c + j for i, j in steps if 0 <= r + i < HEIGHT and 0 <= c + j < WIDTH]
            out.append((p, [q for q in near if q not in bad]))
        return out

    def problem(self) -> str:
        """Why these words cannot be an MLX90640's calibration, or ""."""
        if self.gain <= 0 or self.k_vdd == 0 or self.kt_ptat == 0 or self.ptat_25 <= 0 or not np.all(self.alpha > 0):
            return "the calibration makes no sense"
        # Table 10, note 4: at most 4 deviating pixels. More means that the words were not read right.
        if len(self.broken) + len(self.outliers) > 32:
            return "too many points are marked as bad"
        return ""


def supply(cal: Calibration, words, control: int) -> float:
    """The sensor's own supply, in volts (11.2.2.2), whatever resolution the converter is set to (11.2.2.1)."""
    correction = 2.0 ** (cal.resolution - (control >> 10 & 3))
    return (correction * float(signed(words[VDD], 16)) - cal.vdd_25) / cal.k_vdd + 3.3


def ambient(cal: Calibration, words, control: int) -> float:
    """The temperature of the sensor itself, Ta (11.2.2.3). It runs about 8 C over the room."""
    dv = supply(cal, words, control) - 3.3
    ptat, vbe = float(signed(words[PTAT], 16)), float(signed(words[VBE], 16))
    art = ptat / (ptat * cal.alpha_ptat + vbe) * 2 ** 18
    return (art / (1 + cal.kv_ptat * dv) - cal.ptat_25) / cal.kt_ptat + 25


def compensation(cal: Calibration, words, control: int, ta: float, vdd: float) -> tuple[float, float]:
    """The two compensation pixels, without gain, offset, heat and supply (11.2.2.6)."""
    gain = cal.gain / float(signed(words[GAIN], 16))
    drift = (1 + cal.cp_kta * (ta - 25)) * (1 + cal.cp_kv * (vdd - 3.3))
    other = 0.0 if bool(control & 0x1000) == cal.chess else cal.il_chess[0]
    return (float(signed(words[CP0], 16)) * gain - cal.cp_offset[0] * drift,
            float(signed(words[CP1], 16)) * gain - (cal.cp_offset[1] + other) * drift)


def radiation(tr: float, ta: float, emissivity: float) -> float:
    """Ta-r (11.2.2.9): what the sensor radiates itself and what the object only reflects."""
    tr4 = (tr + KELVIN) ** 4
    return tr4 - (tr4 - (ta + KELVIN) ** 4) / emissivity


def temperatures(cal: Calibration, words, control: int, subpage: int, emissivity: float = 1.0, tr: float | None = None,
                 cp: float | None = None) -> tuple[np.ndarray, np.ndarray, float, float]:
    """(which pixels, their temperatures in C, Ta, Vdd) of one subpage. cp: the compensation pixel, averaged over time."""
    chess = bool(control & 0x1000)
    at, offset, kta, kv, alpha, interleaved = cal._fields[chess, subpage]
    vdd, ta = supply(cal, words, control), ambient(cal, words, control)
    if tr is None:
        tr = ta - REFLECTED_BELOW
    raw = np.asarray(words)[at].astype(np.uint16).view(np.int16).astype(float)
    pixel = raw * (cal.gain / float(signed(words[GAIN], 16)))                                      # 11.2.2.5.1
    pixel -= offset * (1 + kta * (ta - 25)) * (1 + kv * (vdd - 3.3))                               # 11.2.2.5.3
    if chess != cal.chess:
        pixel += interleaved                                                                       # 11.1.3.1
    if cal.tgc:
        pixel -= cal.tgc * (compensation(cal, words, control, ta, vdd)[subpage] if cp is None else cp)   # 11.2.2.7
    pixel /= emissivity                                                                            # 11.2.2.5.4
    a = alpha * (1 + cal.ks_ta * (ta - 25))                                                        # 11.2.2.8
    around = radiation(tr, ta, emissivity)
    slope = cal.ks_to[1]                                                                           # 11.2.2.9
    root = lambda x: np.sqrt(np.sqrt(np.maximum(x, 1.0)))  # noqa: E731
    sx = slope * np.sqrt(np.sqrt(np.maximum(a ** 3 * pixel + a ** 4 * around, 0.0)))
    first = root(pixel / (a * (1 - slope * KELVIN) + sx) + around) - KELVIN
    which = np.clip(np.searchsorted(cal.corners, first, side="right") - 1, 0, 3)                   # 11.2.2.9.1.3
    to = root(pixel / (a * cal.alpha_corr[which] * (1 + cal.ks_to[which] * (first - cal.corners[which]))) + around) - KELVIN
    return at, to, ta, vdd


def mend(cal: Calibration, picture: np.ndarray, chess: bool = True) -> None:
    """Put the median of the good neighbours in the place of a pixel the maker marked as bad. picture is flat."""
    for p, near in cal._mend[chess]:
        if near:
            picture[p] = np.median(picture[near])


def spoilt(words, subpage: int, chess: bool = True) -> bool:
    """Whether a value that should have been measured is missing (0x7FFF), as the library checks it."""
    words = np.asarray(words)
    firsts = words[:PIXELS:WIDTH][subpage::2]
    return bool(np.any(firsts == 0x7FFF)) or any(int(words[i]) == 0x7FFF for i in (VBE, CP0, GAIN, PTAT, CP1, VDD))
