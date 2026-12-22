"""The MLX90640's arithmetic against the numbers its datasheet prints and against Melexis' own library."""

import json
from pathlib import Path

import numpy as np
import pytest

from thermal_camera import fake
from thermal_camera import mlx90640 as m

EE = fake.example_eeprom()
P = fake.EXAMPLE_PIXEL                      # (12, 16)


@pytest.fixture
def cal():
    return m.Calibration(EE)


@pytest.fixture
def words():
    """Datasheet table 11."""
    w = np.zeros(832, dtype=int)
    w[P], w[m.VBE], w[m.CP0], w[m.CP1] = 0x0261, 0x4BF2, 0xFFCA, 0xFFC8
    w[m.GAIN], w[m.PTAT], w[m.VDD] = 0x1881, 0x06AF, 0xCCC5
    return w


def test_the_constants_are_the_ones_in_table_12(cal):
    assert (cal.k_vdd, cal.vdd_25) == (-3168, -13056)
    assert cal.kv_ptat == pytest.approx(0.005371094) and cal.kt_ptat == 42.25 and cal.ptat_25 == 12273 and cal.alpha_ptat == 9
    assert cal.gain == 6383 and cal.ks_ta == -0.001953125 and cal.tgc == 1 and cal.resolution == 2
    assert cal.offset[P] == -75 and cal.kta[P] == 0.005126953125 and cal.kv[P] == 0.5
    assert cal.alpha[P] == pytest.approx(1.26223312690854e-7, rel=1e-12)
    assert cal.cp_alpha == pytest.approx((4.07453626394272e-9, 3.85171006200835e-9), rel=1e-12)
    assert cal.cp_offset == (-75, -77) and cal.cp_kta == 0.00457763671875 and cal.cp_kv == 0.5
    assert cal.il_chess == (1.25, 3, 0.125)
    assert list(cal.corners) == [-40, 0, 160, 320]
    assert cal.ks_to == pytest.approx([-0.00080108642578125] * 4)
    assert cal.alpha_corr == pytest.approx([1.033104231, 1, 0.871826172, 0.76008087418], rel=1e-8)


def test_table_12_row_and_column_corrections():
    signed = fake.EXAMPLE
    assert list(m.nibbles(signed[2:8])) == [2, 0, 2, 0, 2, 0, 2, -1, 2, -1, 2, -1, 2, -2, 2, -2, 1, -2, 1, -3, 1, -3, 1, -5]
    assert list(m.nibbles(signed[8:16]))[-8:] == [4, 0, 4, -1, 4, 0, 5, -2]
    assert list(m.nibbles(signed[18:24]))[-4:] == [-4, -4, -6, -7]


def test_supply_ambient_and_gain(cal, words):
    assert m.supply(cal, words, 0x1901) == pytest.approx(3.3186237, abs=1e-6)          # printed as 3.319
    assert m.ambient(cal, words, 0x1901) == pytest.approx(39.18440152, abs=1e-4)
    assert cal.gain / 6273 == pytest.approx(1.01753546947234)


def test_another_converter_resolution_scales_the_supply_only(cal, words):
    """11.2.2.1: at 19 bits the same supply reads twice as much."""
    fine = words.copy()
    fine[m.VDD] = (-13115 * 2) & 0xFFFF
    assert m.supply(cal, fine, 0x1901 | 0x0C00) == pytest.approx(m.supply(cal, words, 0x1901))
    assert m.ambient(cal, fine, 0x1D01) == pytest.approx(m.ambient(cal, words, 0x1901))


def test_compensation_pixels(cal, words):
    ta, vdd = m.ambient(cal, words, 0x1901), m.supply(cal, words, 0x1901)
    cp0, cp1 = m.compensation(cal, words, 0x1901, ta, vdd)
    assert cp0 == pytest.approx(25.6666575059956, abs=1e-5)
    # The datasheet prints 21.6315865670509 for this one. Its own line, -56.98 + 77 (1 + ...) (1 + ...), is 25.78.
    assert cp1 == pytest.approx(-56.9819862904511 + 77 * (1 + 0.00457763671875 * 14.18442) * (1 + 0.5 * 0.0186237), abs=1e-3) == pytest.approx(25.7813, abs=1e-3)


def test_the_example_object_is_80_degrees(cal, words):
    """80 C at an emissivity of 1 and surroundings of 31 C. Printed as 80.36 with the slip above, 80.15 without it."""
    at, to, ta, vdd = m.temperatures(cal, words, 0x1901, 0, 1.0, 31.0)
    assert to[list(at).index(P)] == pytest.approx(80.21, abs=0.01)
    slipped = m.temperatures(cal, words, 0x1901, 0, 1.0, 31.0, cp=21.6315865670509)[1][list(at).index(P)]
    assert slipped == pytest.approx(80.363312506592, abs=0.08)       # the second pass adds 0.06


def test_against_melexis_library():
    """The same words through Melexis' C code: all four ranges, both reading patterns, an emissivity under 1."""
    for case in json.loads((Path(__file__).parent / "melexis.json").read_text())["cases"]:
        four = lambda text: [int(text[i:i + 4], 16) for i in range(0, len(text), 4)]  # noqa: E731
        cal, words, want = m.Calibration(four(case["eeprom"])), np.array(four(case["words"])), np.array(case["to"])
        if case["mean_cp"]:            # the library takes the mean of the two compensation pixels' sensitivities
            cal.cp_alpha = (sum(cal.cp_alpha) / 2,) * 2
            cal.sort()
        for sub in (0, 1):
            at, to, ta, vdd = m.temperatures(cal, words, case["control"], sub, case["emissivity"], 24.0)
            assert len(at) == 384
            assert np.abs(to - want[at]).max() < 0.02, case["name"]
            assert (ta, vdd) == pytest.approx((case["ta"], case["vdd"]), abs=1e-4)


def test_the_two_patterns_measure_every_pixel_once(cal):
    for chess in (True, False):
        a, b = (set(cal._fields[chess, s][0].tolist()) for s in (0, 1))
        assert not a & b and len(a | b) == 768
    assert P in cal._fields[True, 0][0] and P in cal._fields[False, 1][0]       # 11.2.2.7: 0 in chess, 1 interleaved


def test_bad_pixels_are_known_and_mended():
    cal = m.Calibration(fake.example_eeprom(broken=(200,), outliers=(33, 0)))
    assert cal.broken == [200] and cal.outliers == [0, 33] and not cal.problem()
    picture = np.arange(768.0)
    picture[[200, 33, 0]] = 9999
    m.mend(cal, picture)
    assert picture[200] == np.median([200 - 33, 200 - 31, 200 + 31, 200 + 33])
    assert picture[33] == np.median([2, 64, 66]) and picture[0] == 9999          # its only neighbour is bad too


def test_words_that_are_no_calibration():
    assert m.Calibration([0] * 832).problem() and m.Calibration([0xFFFF] * 832).problem()
    with pytest.raises(ValueError):
        m.Calibration([0] * 10)


def test_a_missing_value_is_noticed(cal, words):
    assert not m.spoilt(words, 0)
    words[m.GAIN] = 0x7FFF
    assert m.spoilt(words, 0)
    words[m.GAIN], words[64] = 6273, 0x7FFF      # the first pixel of the third line, which is subpage 0's
    assert m.spoilt(words, 0) and not m.spoilt(words, 1)
