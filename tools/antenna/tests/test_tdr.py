"""The time domain on lines whose length, end and impedance are known, and beside scikit-rf's transform."""

import cmath
import math

import numpy as np
import pytest
import skrf

from antenna_analyzer import cables, measure, rf, tdr
from antenna_analyzer.demo import line, series, shunt

LMR = cables.BY_ID["lmr240"]


def sweep(chain, end, length=15, vf=0.84, high=1.5e9, most=401):
    p = tdr.plan(length, vf, 50e3, high, most)
    freqs = rf.grid(p["start"], p["stop"], p["points"])
    return freqs, [rf.reflection(chain(f).into(end)) for f in freqs]


def test_ifft_is_an_inverse_transform():
    x = [complex(math.sin(k * k), math.cos(3 * k)) for k in range(64)]
    assert np.allclose(tdr.ifft(x), np.fft.ifft(x) * 64)
    with pytest.raises(ValueError):
        tdr.ifft([0j] * 12)


def test_window_is_the_right_half_of_a_kaiser_window():
    for beta in tdr.WINDOWS.values():
        assert np.allclose(tdr.kaiser_half(100, beta), np.kaiser(201, beta)[100:])


@pytest.mark.parametrize("window", list(tdr.WINDOWS))
@pytest.mark.parametrize("end,sign", [(None, 1), (1e-9, -1)])
def test_an_ideal_end_is_an_impulse_of_one(window, end, sign):
    freqs, s = sweep(lambda f: line(f, 10.0, {"vf": 0.84, "z": 50, "k1": 0.0, "k2": 0.0}), end)
    got = tdr.echo(freqs, s, window)
    p = max(tdr.peaks(freqs, got, window, 0.84), key=lambda q: abs(q["size"]))
    assert p["m"] == pytest.approx(10.0, abs=0.003)
    assert p["size"] == pytest.approx(sign, abs=0.01)
    z = tdr.profile(got["step"])
    at = lambda m: z[round(m / tdr.metres(got["t"], 0.84))]
    assert at(5) == pytest.approx(50, abs=0.6)
    assert at(12) > 500 if sign > 0 else at(12) < 3


def test_the_echo_agrees_with_scikit_rf():
    freqs, s = sweep(lambda f: line(f, 3.0, LMR) * shunt(1j * math.tau * f * 2e-12) * line(f, 2.0, LMR), None, 6)
    n, size = len(freqs), 2048
    net = skrf.Network(frequency=skrf.Frequency.from_f(freqs, unit="hz"), s=np.array(s).reshape(-1, 1, 1))
    whole = net.extrapolate_to_dc(kind="linear", dc_sparam=[[tdr.at_zero(freqs, s)]])
    w = np.kaiser(2 * n + 1, 6.0)[n:]                       # its own window sits half a point beside 0 Hz
    whole.s = whole.s * w.reshape(-1, 1, 1)
    _, h = whole.impulse_response(window=None, n=size)
    theirs = np.fft.ifftshift(np.real(h)) * size / (1 + 2 * w[1:].sum())
    mine = tdr.echo(freqs, s, "normal", size)["impulse"]
    assert np.allclose(mine, theirs[:len(mine)], atol=1e-9)


def test_step_response_of_a_line_of_another_impedance():
    """75 ohm cable: the step rises to (75 - 50) / (75 + 50) and stays there until its end."""
    cable = {"vf": 0.82, "z": 75, "k1": 0.0, "k2": 0.0}
    freqs, s = sweep(lambda f: line(f, 8.0, cable), None, 10, 0.82)
    got = tdr.echo(freqs, s)
    r = got["step"][round(4 / tdr.metres(got["t"], 0.82))]
    assert r == pytest.approx(0.2, abs=0.01)
    a = measure.cable(freqs, s, 0.82)
    assert a["impedance"] == pytest.approx(75, abs=1.5)
    assert a["length"] == pytest.approx(8.0, abs=0.02)
    assert [p for p in a["places"] if p["m"] > 0.5] == []


def test_an_echo_from_beyond_does_not_fold_back_as_a_fault():
    """Twice there and back on a mismatched line lands inside what the sweep can see, not on top of the cable."""
    freqs, s = sweep(lambda f: line(f, 15.0, {"vf": 0.84, "z": 75, "k1": 0.1, "k2": 0.0}), None, 15)
    a = measure.cable(freqs, s, 0.84)
    assert a["length"] == pytest.approx(15.0, abs=0.03) and a["places"] == []


@pytest.mark.parametrize("length", [1.0, 3.0, 12.3, 40.0, 90.0])
def test_length_and_loss(length):
    freqs, s = sweep(lambda f: line(f, length, LMR), None, length * 1.2)
    a = measure.cable(freqs, s, 0.84, kind=LMR, at=915e6)
    assert a["kind"] == "open"
    assert a["length"] == pytest.approx(length, rel=0.003, abs=0.01)
    if length <= 40:
        assert a["loss"]["db"] == pytest.approx(cables.loss(LMR, a["loss"]["f"], length), rel=0.05, abs=0.03)
        assert a["loss"]["book"] == pytest.approx(a["loss"]["db"], rel=0.05, abs=0.03)
    assert a["impedance"] == pytest.approx(50, abs=1)


def test_a_known_length_gives_the_velocity_factor():
    freqs, s = sweep(lambda f: line(f, 10.0, {"vf": 0.78, "z": 50, "k1": 1.0, "k2": 0.0}), None, 15, 0.66)
    a = measure.cable(freqs, s, 0.66, known=10.0)
    assert a["vf_found"] == pytest.approx(0.78, abs=0.002)


@pytest.mark.parametrize("spot,word", [(lambda f: shunt(1j * math.tau * f * 1.5e-12), "down"), (lambda f: series(1j * math.tau * f * 3.5e-9), "up")])
def test_a_spot_on_the_way_is_one_place_and_says_which_kind(spot, word):
    freqs, s = sweep(lambda f: line(f, 3.4, LMR) * spot(f) * line(f, 4.7, LMR), None)
    a = measure.cable(freqs, s, 0.84)
    assert len(a["places"]) == 1
    assert a["places"][0]["m"] == pytest.approx(3.4, abs=0.05)
    assert f"goes {word}" in a["places"][0]["says"]
    assert a["length"] == pytest.approx(8.1, abs=0.03)


def test_nothing_there_and_a_good_load():
    freqs, s = sweep(lambda f: line(f, 0.0, LMR), None)
    assert measure.cable(freqs, s, 0.84)["kind"] == "plug"
    freqs, s = sweep(lambda f: line(f, 5.0, LMR), 50)
    assert measure.cable(freqs, s, 0.84)["kind"] == "matched"


def test_noise_is_not_a_fault():
    import random
    r = random.Random(3)
    freqs, s = sweep(lambda f: line(f, 9.0, LMR), None)
    s = [v + complex(r.gauss(0, 0.004), r.gauss(0, 0.004)) for v in s]
    a = measure.cable(freqs, s, 0.84)
    assert a["places"] == [] and a["length"] == pytest.approx(9, abs=0.03)


def test_the_plan_can_see_far_enough_and_is_harmonic():
    for length in (0.3, 2, 8, 20, 100, 300):
        for vf in (0.66, 0.87):
            for most in (401, 1024):
                p = tdr.plan(length, vf, 50e3, 1.5e9, most, 915e6)
                assert p["reach"] >= 2.4 * length and p["points"] <= most and p["stop"] <= 1.5e9
                assert tdr.harmonic(rf.grid(p["start"], p["stop"], p["points"]))
    assert tdr.plan(20, 0.84, 50e3, 1.5e9, 401, 915e6)["stop"] >= 915e6
    assert not tdr.harmonic(rf.grid(100e6, 900e6, 401))
    with pytest.raises(ValueError):
        tdr.echo(rf.grid(100e6, 900e6, 401), [0j] * 401)


def test_the_value_at_zero_hertz():
    freqs = rf.grid(1e6, 100e6, 100)
    assert tdr.at_zero(freqs, [cmath.exp(-1j * math.tau * f * 9e-9) for f in freqs]) == pytest.approx(1, abs=1e-6)
    assert tdr.at_zero(freqs, [-0.8 * cmath.exp(-1j * math.tau * f * 9e-9) for f in freqs]) == pytest.approx(-0.8, abs=1e-6)


def test_cable_figures_match_the_makers():
    # Times Microwave's data sheets, dB per 100 m: LMR-240 24.8 at 900 MHz, LMR-400 12.8 at 900 MHz.
    assert cables.loss(LMR, 900e6, 100) == pytest.approx(24.8, abs=0.3)
    assert cables.loss(cables.BY_ID["lmr400"], 900e6, 100) == pytest.approx(12.8, abs=0.2)
    assert cables.loss(cables.BY_ID["rg59"], 900e6, 100) is None
    assert all(0.4 < c["vf"] <= 1 for c in cables.CABLES)
