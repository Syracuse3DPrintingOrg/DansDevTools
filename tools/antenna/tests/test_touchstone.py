"""Touchstone files: the examples in the specification, scikit-rf's files, and files that are not."""

import cmath
import math

import numpy as np
import pytest
import skrf

from antenna_analyzer import touchstone as ts

# From the IBIS Open Forum's Touchstone specification.
ONE = """!1-port S-parameter file, single frequency point
# MHz S MA R 50
!freq magS11 angS11
2.000 0.894 -12.136
3.000 0.880 -15.0
"""
TWO = """!2-port S-parameter file with noise parameters
# GHz S MA R 50
2 .95 -26 3.57 157 .04 76 .66 -14
22 .60 -144 1.30 40 .14 40 .56 -85
!NOISE PARAMETERS
4 .7 .64 69 .38
18 2.7 .46 -33 .40
"""


def test_the_specifications_own_examples():
    got = ts.read(ONE, "a.s1p")
    assert got["freqs"] == [2e6, 3e6] and got["ports"] == 1
    assert got["s11"][0] == pytest.approx(cmath.rect(0.894, math.radians(-12.136)))
    got = ts.read(TWO, "amp.s2p")
    assert got["freqs"] == [2e9, 22e9]                                     # the noise figures are not points
    assert got["s21"][0] == pytest.approx(cmath.rect(3.57, math.radians(157)))   # S21 comes before S12
    assert ts.read(TWO)["ports"] == 2 and ts.read(ONE)["ports"] == 1       # known without the name too


@pytest.mark.parametrize("form", ["ri", "ma", "db"])
@pytest.mark.parametrize("unit", ["hz", "khz", "mhz", "ghz"])
def test_what_scikit_rf_writes_is_read(tmp_path, form, unit):
    f = skrf.Frequency(100, 1000, 21, "MHz")
    rng = np.random.default_rng(1)
    s = (rng.random((21, 2, 2)) + 1j * rng.random((21, 2, 2))) * 0.6
    net = skrf.Network(frequency=f, s=s, z0=50)
    net.frequency.unit = unit
    net.write_touchstone("x", tmp_path, form=form)
    got = ts.read((tmp_path / "x.s2p").read_text(), "x.s2p")
    assert np.allclose(got["freqs"], f.f)
    assert np.allclose(got["s11"], s[:, 0, 0], atol=1e-6) and np.allclose(got["s21"], s[:, 1, 0], atol=1e-6)


def test_another_reference_impedance_is_turned_into_50(tmp_path):
    f = skrf.Frequency(100, 1000, 11, "MHz")
    line = skrf.media.DefinedGammaZ0(f, z0=75)
    net = line.shunt_capacitor(3e-12) ** line.inductor(12e-9)
    net.write_touchstone("tv", tmp_path)
    got = ts.read((tmp_path / "tv.s2p").read_text(), "tv.s2p")
    assert got["z0"] == 75
    want = net.copy()
    want.renormalize(50)
    assert np.allclose(got["s11"], want.s[:, 0, 0], atol=1e-6) and np.allclose(got["s21"], want.s[:, 1, 0], atol=1e-6)
    one = ts.read("# HZ S RI R 75\n1e6 0 0\n2e6 0 0\n", "x.s1p")
    assert one["s11"][0] == pytest.approx(0.2)                               # 75 ohm seen from 50


def test_scikit_rf_reads_what_is_written(tmp_path):
    freqs = [1_000_000, 2_000_000, 3_000_000]
    s11, s21 = [0.1 + 0.2j, -0.3j, 0.5], [0.9, 0.8j, -0.7]
    (tmp_path / "o.s2p").write_text(ts.write(freqs, s11, s21, ["LoRa! whip", ""]))
    net = skrf.Network(str(tmp_path / "o.s2p"))
    assert np.allclose(net.f, freqs) and np.allclose(net.s[:, 0, 0], s11) and np.allclose(net.s[:, 1, 0], s21)
    text = ts.write(freqs, s11, None, ["A\nB"])
    assert "\n! AB\n" in "\n" + text and ts.read(text, "o.s1p")["s11"] == s11
    assert "not measured" in ts.write(freqs, s11, s21, [])


def test_lines_that_wrap_and_rows_out_of_order():
    got = ts.read("# GHZ S RI R 50\n1 .5 0 .6 0\n.7 0 .8 0\n2 .1 0 .2 0\n.3 0 .4 0\n", "w.s2p")
    assert got["freqs"] == [1e9, 2e9] and got["s11"] == [0.5, 0.1] and got["s21"] == [0.6, 0.2]
    got = ts.read("# GHZ S RI R 50\n2 .1 0\n1 .5 0\n2 .1 0\n", "w.s1p")
    assert got["freqs"] == [1e9, 2e9] and got["s11"] == [0.5, 0.1]


@pytest.mark.parametrize("text,name,says", [
    ("", "a.s1p", "no measurement"), ("hello there\nthis is a letter\n", "a.s1p", "no measurement"), ("# HZ S RI R 50\n1e6 0 0\nabc\n", "a.s1p", "not made of numbers"),
    ("# HZ Z RI R 50\n1e6 0 0\n2e6 0 0\n", "a.s1p", "other parameters"), ("[Version] 2.0\n# HZ S RI\n", "a.s2p", "version 2"), ("# HZ S RI R 50\n1e6 0 0\n", "a.s1p", "too few"),
    ("# HZ S RI R 50\n1e6 nan 0\n2e6 0 0\n", "a.s1p", "not finite"), ("# HZ S RI R 0\n1e6 0 0\n2e6 0 0\n", "a.s1p", "reference impedance"), ("1 2 3", "a.s4p", "one port"),
    ("# HZ S RI R 50\n1e6 1e30 0\n2e6 0 0\n", "a.s1p", "cannot be S parameters"), ("# HZ S RI R 50\n" + "\n".join(f"{i + 1} 0 0" for i in range(70000)), "a.s1p", "too many points"),
])
def test_what_is_no_touchstone_file_is_said_in_words(text, name, says):
    with pytest.raises(ts.FileError, match=says):
        ts.read(text, name)
