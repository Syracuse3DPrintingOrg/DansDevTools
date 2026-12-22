"""The answers in words: antennas, filters, parts, crystals and cutting to length."""

import math

import pytest

from antenna_analyzer import bands, measure, rf
from antenna_analyzer.demo import CRYSTAL, THING, World, capacitor, coil, crystal, held, quarter, series, whip

LORA = bands.BY_ID["lora915"]


def of(what, start=690e6, stop=1140e6, points=401):
    freqs = rf.grid(start, stop, points)
    return freqs, [rf.reflection(what(f)) for f in freqs]


# Antennas ------------------------------------------------------------------------------------------

def test_a_whip_for_the_wrong_band():
    a = measure.antenna(*of(lambda f: whip(f, 868e6, 46, 13)), LORA)
    assert a["grade"] == "bad" and "868" in a["title"]
    assert a["long"] == pytest.approx(915 / 868 - 1, abs=0.003)
    assert "5 % too long for 915 MHz" in a["do"] and "%" in a["says"]
    b = measure.antenna(*of(lambda f: whip(f, 960e6, 46, 13)), LORA)
    assert "too short" in b["do"] and b["long"] < 0


def test_a_good_whip():
    a = measure.antenna(*of(lambda f: whip(f, 915e6, 48, 7)), LORA)
    assert a["grade"] == "good" and a["title"].startswith("Yes") and a["do"] == "Nothing to do."
    assert a["power"] > 0.96 and a["worst"] < 2
    assert a["width"]["lo"] < 902e6 and a["width"]["hi"] > 928e6


def test_a_good_whip_that_is_too_narrow_for_the_band():
    a = measure.antenna(*of(lambda f: whip(f, 915e6, 50, 45)), LORA)
    assert a["swr"] < 1.5 and a["worst"] > 2 and "not across the band" in a["title"]


def test_tuned_right_but_badly_matched():
    a = measure.antenna(*of(lambda f: whip(f, 915e6, 11, 12)), LORA)
    assert a["title"] == "Tuned right, but a poor match" and "ground" in a["do"]


def test_nothing_a_short_and_a_dummy_load_are_not_antennas():
    assert measure.antenna(*of(lambda f: complex(1e9)), LORA)["grade"] == "nothing"
    a = measure.antenna(*of(lambda f: complex(1e-3)), LORA)
    assert a["grade"] == "nothing" and "short" in a["do"]
    a = measure.antenna(*of(lambda f: 51 + 0.4j), LORA)
    assert a["grade"] == "dummy" and "dummy load" in a["title"] and a["swr"] < 1.1       # a fine SWR, and still not a yes


def test_the_nearest_tuning_counts_on_an_antenna_with_two():
    two = THING["dual"][3]
    freqs = rf.grid(100e6, 500e6, 401)
    s = [two(f, None)[0] for f in freqs]
    assert measure.antenna(freqs, s, bands.BY_ID["ham2m"])["tuned"]["f"] == pytest.approx(146.2e6, rel=0.02)
    assert measure.antenna(freqs, s, bands.BY_ID["ham70cm"])["tuned"]["f"] == pytest.approx(441e6, rel=0.02)


def test_a_band_the_sweep_does_not_reach():
    assert measure.antenna(*of(lambda f: 50 + 0j), bands.BY_ID["wifi24"])["grade"] == "none"


def test_noise_does_not_make_dips():
    import random
    r = random.Random(1)
    freqs, s = of(lambda f: whip(f, 868e6, 46, 13))
    s = [v + complex(r.gauss(0, 0.002), r.gauss(0, 0.002)) for v in s]
    assert len(measure.dips(freqs, s)) == 1


def test_every_band_makes_sense():
    for b in bands.BANDS:
        assert b["lo"] <= b["f"] <= b["hi"], b["id"]
    assert len({b["id"] for b in bands.BANDS}) == len(bands.BANDS)
    assert bands.neighbour(95.7e6)["name"] == "FM broadcast" and bands.neighbour(162.55e6)["name"] == "NOAA weather radio"
    assert bands.neighbour(1090e6)["see"] == "sdr" and bands.neighbour(35e6)["name"] == "Nobody in particular"


# Filters --------------------------------------------------------------------------------------------

def thing(name, start, stop, points=401):
    w = World.__new__(World)
    w.fixture, w.length = "end", 0.1
    freqs = rf.grid(start, stop, points)
    return freqs, [THING[name][3](f, w)[1] for f in freqs]


def test_a_band_pass_filter():
    a = measure.filtered(*thing("saw", 700e6, 1100e6))
    assert a["kind"] == "band" and a["peak"] == pytest.approx(-2.1, abs=0.1)
    assert a["bandwidth"] == pytest.approx(27e6, rel=0.02) and a["centre"] == pytest.approx(915e6, rel=0.001)
    assert a["stop"] == pytest.approx(48, abs=4) and a["points"][1]["lo"] < a["lo"]


def test_a_low_pass_filter():
    a = measure.filtered(*thing("lowpass", 1e6, 200e6))
    assert a["kind"] == "low" and a["hi"] == pytest.approx(30e6, rel=0.03) and a["lo"] is None
    # A Butterworth of the fifth order is 30 dB down at twice its edge.
    assert a["stop"] == pytest.approx(30, abs=1)


def test_a_notch_an_attenuator_a_cable_and_nothing():
    freqs = rf.grid(10e6, 200e6, 401)
    trap = [series(1 / (1 / (1j * math.tau * f * 100e-9) + 1j * math.tau * f * 25e-12 + 1 / 8000)).s()[1] for f in freqs]
    a = measure.filtered(freqs, trap)
    assert a["kind"] == "notch" and a["centre"] == pytest.approx(1 / (math.tau * math.sqrt(100e-9 * 25e-12)), rel=0.005)
    assert "10.1 dB" in measure.filtered(*thing("pad", 50e6, 1.4e9))["title"]
    assert measure.filtered(*thing("thru", 50e6, 1.4e9))["kind"] == "through"
    assert measure.filtered(*thing("nothing", 50e6, 1.4e9))["kind"] == "nothing"


def test_an_amplifier_with_the_attenuator_put_back():
    a = measure.filtered(*thing("amp", 50e6, 1.4e9), pad=20)
    assert a["kind"] == "amplifier" and a["peak"] == pytest.approx(20.6, abs=0.1)


def test_power_into_port_two():
    assert measure.headroom(-9, 20, 20, 10)["ok"]
    a = measure.headroom(-9, 30, 0, 10)
    assert not a["ok"] and a["level"] == 21 and "30 dB more" in a["says"]
    assert measure.headroom(-9, 30, 30, 10)["ok"]


# Parts -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("fixture", list(measure.FIXTURES))
def test_a_coil_and_a_capacitor_in_every_fixture(fixture):
    freqs = rf.grid(1e6, 1.5e9, 401)

    def look(z):
        got = [held(z(f), fixture) for f in freqs]
        return measure.part(freqs, measure.across(fixture, [g[0] for g in got], [g[1] for g in got]))
    a = look(coil)
    assert a["kind"] == "inductor" and a["value"] == pytest.approx(100e-9, rel=0.01)
    assert a["srf"] == pytest.approx(1.05e9, rel=0.002)
    assert a["q"] == pytest.approx(45 * math.sqrt(a["f"] / 250e6), rel=0.05)
    b = look(capacitor)
    assert b["kind"] == "capacitor" and b["value"] == pytest.approx(22e-12, rel=0.01) and b["srf"] == pytest.approx(1.3e9, rel=0.002)
    assert b["q"] is None                                    # a Q of 200 is more than this can tell, so it does not say one


@pytest.mark.parametrize("value,test", [(2.2e-9, coil), (4.7e-6, coil), (1e-12, capacitor), (100e-9, capacitor)])
def test_small_and_big_parts(value, test):
    freqs = rf.grid(1e6, 1.5e9, 401)
    srf = 6e9 if value < 1e-8 and test is coil else 30e6 if value > 1e-8 else 5e9
    a = measure.part(freqs, [test(f, value, srf=srf) if test is coil else test(f, value, srf=srf) for f in freqs])
    assert a["value"] == pytest.approx(value, rel=0.08)


def test_a_resistor_a_short_and_nothing():
    freqs = rf.grid(1e6, 1.5e9, 101)
    a = measure.part(freqs, [100 + 1j * math.tau * f * 1e-9 for f in freqs])
    assert a["kind"] == "resistor" and a["value"] == pytest.approx(100)
    assert measure.part(freqs, [0.02 + 1j * math.tau * f * 5e-11 for f in freqs])["kind"] == "short"
    assert measure.part(freqs, [1 / (1j * math.tau * f * 4e-14) for f in freqs])["kind"] == "open"


def test_a_crystal_in_two_looks():
    freqs = rf.grid(16e6 * 0.985, 16e6 * 1.015, 401)
    s = lambda fs: [series(crystal(f)).s()[1] for f in fs]
    a = measure.crystal(freqs, s(freqs))
    looks = 1
    while a.get("wants") and looks < 4:
        freqs = rf.grid(a["wants"]["start"], a["wants"]["stop"], 401)
        a, looks = measure.crystal(freqs, s(freqs)), looks + 1
    assert looks <= 3 and "wants" not in a
    assert a["fs"] == pytest.approx(CRYSTAL["fs"], abs=20)
    assert a["rm"] == pytest.approx(CRYSTAL["rm"], rel=0.05) and a["lm"] == pytest.approx(CRYSTAL["lm"], rel=0.03)
    assert a["c0"] == pytest.approx(CRYSTAL["c0"], rel=0.05)
    assert a["q"] == pytest.approx(math.tau * CRYSTAL["fs"] * CRYSTAL["lm"] / CRYSTAL["rm"], rel=0.05)


def test_no_crystal():
    freqs = rf.grid(15e6, 17e6, 101)
    assert measure.crystal(freqs, [1 + 0j] * 101)["kind"] == "none"


# Cutting to length -------------------------------------------------------------------------------------

@pytest.mark.parametrize("target", [146e6, 433.92e6, 915e6, 2440e6])
@pytest.mark.parametrize("stretch", [1.03, 1.10, 1.25])
@pytest.mark.parametrize("bend", [1.0, 0.7, 1.35])
def test_the_loop_gets_there_and_never_cuts_too_much(target, stretch, bend):
    """bend: a wire that moves less or more for each millimetre than a straight quarter wave would."""
    right = quarter(1) / target
    length, history = right * stretch, []
    for turn in range(12):
        tuned = target * (right / length) ** bend
        a = measure.trim(target, tuned, 1.4, "whip", None, history)
        if a["done"]:
            break
        assert a["cut"] > 0, a["title"]
        assert length - a["cut"] > right * 0.994, "cut too short"
        history.append({"f": tuned, "cut": a["cut"]})
        length -= a["cut"]
    assert a["done"] and turn <= 6
    assert abs(length / right - 1) < 0.02


def test_too_short_is_not_cut():
    a = measure.trim(915e6, 940e6, 1.8, "whip", 0.080, [])
    assert a["cut"] == 0 and "do not cut" in a["title"] and "2 mm too short" in a["says"]


def test_inches_for_those_who_think_in_them():
    a = measure.trim(915e6, 850e6, 3, "whip", 0.090, [], inches=True)
    assert a["title"] == "Cut 0.16 in" and "0.24 in too long" in a["says"] and "mm" not in a["says"]


def test_a_cut_that_changed_nothing():
    a = measure.trim(915e6, 850e6, 3, "whip", 0.080, [{"f": 850.1e6, "cut": 0.003}])
    assert a["cut"] == 0 and "changed nothing" in a["title"]


def test_a_length_that_was_measured_is_used():
    a = measure.trim(915e6, 850e6, 3, "whip", 0.090, [])
    assert a["whole"] == pytest.approx(0.090 * (1 - 850 / 915)) and a["cut"] < a["whole"]
