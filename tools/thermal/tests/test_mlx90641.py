import json
from pathlib import Path

import numpy as np
import pytest

from thermal_camera import fake
from thermal_camera import mlx90641 as n


def test_the_hamming_code_fits_every_word_the_datasheet_prints():
    assert [hex(w) for w in fake.EXAMPLE_41 if n.syndrome(w)] == []
    assert all(n.encode(w & 0x7FF) == w for w in fake.EXAMPLE_41)


def test_one_wrong_bit_is_put_right_and_two_are_noticed():
    good = fake.example_eeprom_41()
    for bit in range(16):
        bad = list(good)
        bad[0x24] ^= 1 << bit
        words, lost = n.decode(bad)
        assert words[0x24] == good[0x24] & 0x7FF and lost == 0
    bad = list(good)
    bad[0x24] ^= 0b11
    assert n.decode(bad)[1] == 1


def test_the_worked_example():
    """Datasheet 11.2, pixel (6, 9), an object at 80 C. It prints Ta as 42.02, leaving out the supply's share."""
    cal = n.Calibration(fake.example_eeprom_41())
    assert (cal.k_vdd, cal.vdd_25, cal.gain, cal.ptat_25, cal.cp_offset) == (-3136, -13568, 9972, 12280, -119)
    assert cal.offset[0][88] == -673 and cal.offset[1][88] == -746 + 71        # printed as -671, a slip of the pen
    assert cal.kta[88] == pytest.approx(0.003101349, abs=1e-8) and cal.kv[88] == pytest.approx(0.3251953)
    assert cal.alpha[88] == pytest.approx(3.45520675182343e-7) and cal.cp_alpha == pytest.approx(3.01952240988612e-9)
    assert cal.alpha_corr == pytest.approx([1.028599, 1.014198721, 1, 0.94400024, 0.917568347, 0.86618474, 0.744919396, 0.640631128], rel=1e-6)
    w = np.zeros(240, dtype=int)
    w[88], w[n.VBE], w[n.CP], w[n.GAIN], w[n.PTAT], w[n.VDD] = 0x03CC, 0x4C54, 0xFF97, 0x2606, 0x06D8, 0xCB8A
    to, ta, vdd = n.temperatures(cal, w, 0x0901, 0, 486 / 512, 37.0)
    assert vdd == pytest.approx(3.25599, abs=1e-5) and ta == pytest.approx(42.0977, abs=1e-3)
    assert to[88] == pytest.approx(80.12, abs=0.15)


def test_against_melexis_library():
    for case in json.loads((Path(__file__).parent / "melexis41.json").read_text())["cases"]:
        four = lambda text: [int(text[i:i + 4], 16) for i in range(0, len(text), 4)]  # noqa: E731
        cal = n.Calibration(four(case["eeprom"]))
        to, ta, vdd = n.temperatures(cal, np.array(four(case["words"])), case["control"], case["subpage"], case["emissivity"], 24.0)
        assert np.abs(to - np.array(case["to"])).max() < 0.02
        assert (ta, vdd) == pytest.approx((case["ta"], case["vdd"]), abs=1e-4)


def test_a_dead_pixel_takes_its_neighbours_value():
    cal = n.Calibration(fake.example_eeprom_41(broken=(20,)))
    assert cal.broken == [20] and not cal.problem()
    picture = np.arange(192.0)
    picture[20] = -273
    n.mend(cal, picture)
    assert picture[20] == 20
