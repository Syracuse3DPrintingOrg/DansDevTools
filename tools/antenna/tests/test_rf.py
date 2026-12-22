"""The arithmetic against networks whose answers are known, and against scikit-rf."""

import cmath
import math

import numpy as np
import pytest
import skrf

from antenna_analyzer import measure, rf


def test_swr_at_both_ends():
    assert rf.swr(0) == 1
    assert rf.swr(1 / 3) == pytest.approx(2)
    assert rf.swr(-0.5j) == pytest.approx(3)
    # Return loss near zero: the formula goes to infinity and then turns negative. It must do neither.
    assert rf.swr(0.99) == pytest.approx(199)
    for g in (0.99999, 1.0, 1.0001, -1.02, 1.5j):
        assert rf.swr(g) == rf.MOST_SWR
    assert rf.return_loss(1.001) == pytest.approx(-0.00868, abs=1e-4)
    assert rf.delivered(1.05) == 0
    assert rf.db(0) == -rf.MOST_DB


@pytest.mark.parametrize("db,swr", [(1, 17.39), (3, 5.85), (6, 3.01), (9.54, 2.0), (10, 1.92), (14, 1.50), (20, 1.22), (26.44, 1.10), (40, 1.02)])
def test_return_loss_and_swr_agree_with_the_published_table(db, swr):
    g = 10 ** (-db / 20)
    assert rf.swr(g) == pytest.approx(swr, rel=0.004)
    assert rf.return_loss(g) == pytest.approx(db)


def test_impedance_there_and_back():
    for z in (50, 25, 100, 12 + 30j, 200 - 75j, 0.5 + 0.1j):
        assert rf.impedance(rf.reflection(complex(z))) == pytest.approx(complex(z))
    assert abs(rf.impedance(1 + 0j)) > 1e9           # an open is large, not a division by zero
    assert rf.reflection(complex(math.inf)) == 1


def test_series_rlc_is_tuned_where_it_should_be():
    r, l, c = 42.0, 80e-9, 0.4e-12
    f0 = 1 / (math.tau * math.sqrt(l * c))
    freqs = rf.grid(700e6, 1100e6, 201)
    s11 = [rf.reflection(r + 1j * math.tau * f * l + 1 / (1j * math.tau * f * c)) for f in freqs]
    dip = measure.dips(freqs, s11)
    assert len(dip) == 1
    assert dip[0]["f"] == pytest.approx(f0, rel=2e-5)              # far finer than the 2 MHz of the sweep
    assert dip[0]["swr"] == pytest.approx(50 / 42, rel=0.01)
    w = measure.width(freqs, s11, dip[0]["f"])
    # On the edge |G| = 1/3: X^2 = ((r+50)^2 - 9 (r-50)^2) / 8, and the width follows from the slope 4 pi L.
    x = math.sqrt(((r + 50) ** 2 - 9 * (r - 50) ** 2) / 8)
    assert w["hi"] - w["lo"] == pytest.approx(2 * x / (4 * math.pi * l), rel=0.002)


def test_quarter_wave_line_turns_an_open_into_a_short():
    length, vf = 0.1, 0.66
    f = rf.C * vf / (4 * length)
    g = cmath.exp(-2j * math.tau * f / (rf.C * vf) * length)          # an open at the end of the line
    assert rf.impedance(g) == pytest.approx(0, abs=1e-6)
    # And 25 ohm behind a quarter wave of 50 is 100.
    g = rf.reflection(25) * g
    assert rf.impedance(g) == pytest.approx(100)


def test_series_and_shunt_fixtures_against_scikit_rf():
    f = skrf.Frequency(1, 500, 21, "MHz")
    line = skrf.media.DefinedGammaZ0(f, z0=50)
    for part, z in ((line.inductor(100e-9), 1j * f.w * 100e-9), (line.capacitor(22e-12), 1 / (1j * f.w * 22e-12)), (line.resistor(75), 75 + 0j * f.w)):
        assert np.allclose([rf.series_part(complex(v)) for v in part.s[:, 1, 0]], z, rtol=1e-6)
    shunt = line.shunt_capacitor(100e-12)
    assert np.allclose([rf.shunt_part(complex(v)) for v in shunt.s[:, 1, 0]], 1 / (1j * f.w * 100e-12), rtol=1e-6)


def test_group_delay_of_a_line_through_the_phase_jumps():
    freqs = rf.grid(100e6, 900e6, 401)
    s = [cmath.exp(-1j * math.tau * f * 7e-9) for f in freqs]
    assert all(d == pytest.approx(7e-9, rel=1e-6) for d in rf.group_delay(freqs, s))
    p = rf.unwrapped(s)
    assert max(abs(b - a) for a, b in zip(p, p[1:])) < math.pi


def test_a_grid_has_both_ends_and_whole_hertz():
    g = rf.grid(1_000_000, 1_500_000_000, 401)
    assert (g[0], g[-1], len(g)) == (1_000_000, 1_500_000_000, 401)
    assert all(isinstance(f, int) for f in g)


def test_crossing_walks_both_ways():
    xs, ys = [0, 1, 2, 3, 4], [10, 0, 0, 0, 10]
    assert rf.crossing(xs, ys, 5, 2, 1) == pytest.approx(3.5)
    assert rf.crossing(xs, ys, 5, 2, -1) == pytest.approx(0.5)
    assert rf.crossing(xs, ys, 20, 2, 1) is None


def test_values_between_points_and_outside():
    assert rf.at([1e6, 2e6], [0, 1 + 1j], 1.5e6) == pytest.approx(0.5 + 0.5j)
    assert rf.at([1e6, 2e6], [0, 1], 3e6) is None


@pytest.mark.parametrize("f,text", [(915e6, "915 MHz"), (162.55e6, "162.55 MHz"), (2.44e9, "2.44 GHz"), (433.92e6, "433.9 MHz"), (27.185e6, "27.185 MHz"), (50e3, "50 kHz"), (1.5e9, "1.5 GHz")])
def test_frequencies_as_people_say_them(f, text):
    assert rf.hertz(f) == text


def test_sizes():
    assert rf.si(4.7e-9, "F") == "4.70 nF"
    assert rf.si(100e-9, "H") == "100 nH"
    assert rf.about(26_828_502) == "26.8 MHz"
