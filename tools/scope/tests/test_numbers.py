"""The arithmetic: measurements and their doubts, the trigger, the picture, the spectrum. Wrong numbers here would look right."""

import math

import numpy as np
import pytest
from conftest import codes, scale

from oscilloscope import signals, spectrum, trigger
from oscilloscope.capture import Kept
from oscilloscope.measure import Statistics, measure, phase
from oscilloscope.picture import between, draw, on_grid


def of(scene, rate, span=5.0, ch=0, probe=1, count=None):
    return measure(codes(scene, rate, span, ch, probe, count), rate, *scale(span, probe))


def test_square_wave():
    m = of("square", 4e6)
    v = m["v"]
    assert v["freq"] == pytest.approx(1000, rel=1e-4) and v["duty"] == pytest.approx(50, abs=0.1)
    assert v["high"] == pytest.approx(3.3, abs=0.02) and v["low"] == pytest.approx(0, abs=0.02)
    assert m["steady"] and m["rests"] and not m["quiet"]
    assert v["rms"] == pytest.approx(3.3 / math.sqrt(2), rel=0.01) and v["mean"] == pytest.approx(1.65, rel=0.01)


def test_ringing_counts_as_overshoot_and_not_as_height():
    m = of("square", 24e6)
    assert m["v"]["high"] == pytest.approx(3.3, abs=0.02)
    assert m["v"]["vpp"] > 3.8 and m["v"]["over"] > 8 and m["ring"] > 0.25


def test_sine_is_not_taken_for_a_square():
    m = of("sine", 1e6, 2.5)
    assert not m["rests"] and m["crest"] == pytest.approx(1.5, abs=0.12)
    assert m["v"]["acrms"] == pytest.approx(1.2 / math.sqrt(2), rel=0.02)


def test_duty_and_servo():
    m = of("servo", 1e6, 5.0, probe=10)
    assert m["v"]["width"] == pytest.approx(1.5e-3, rel=0.01) and m["v"]["freq"] == pytest.approx(50, rel=0.001)


@pytest.mark.parametrize("hz", [8e6, 12e6, 5e6])
def test_fast_clock_is_measured_from_few_samples(hz):
    t = np.arange(4096) / 48e6
    x = np.rint(128 + 60 * np.sin(2 * np.pi * hz * t + 0.3)).astype(np.uint8)
    m = measure(x, 48e6, *scale())
    assert m["v"]["freq"] == pytest.approx(hz, rel=3e-4)
    assert not m["rests"], "a few samples on the same places are not two levels"


def test_a_number_says_when_it_cannot_be_trusted():
    assert "cut off" in of("clipped", 1e6)["doubt"]["vpp"] and of("clipped", 1e6)["clipped"]
    assert "sample" in of("square", 1e6)["doubt"]["rise"]
    assert "scope itself" in of("square", 48e6)["doubt"]["rise"]
    assert "average" in of("uart", 4e6)["doubt"]["freq"]
    few = codes("open", 1e6, 5.0)
    assert "few steps" in measure(few, 1e6, *scale())["doubt"]["vpp"]
    part = codes("sine", 1e6, 2.5)[:700]
    assert "freq" not in measure(part, 1e6, *scale(2.5))["v"]


def test_quiet_line_gives_no_frequency():
    m = of("flat", 1e6, 0.5)
    assert m["quiet"] and "freq" not in m["v"]


def test_a_clock_that_pauses_is_not_steady():
    assert not of("i2c", 4e6)["steady"]


def test_phase_and_its_sign():
    a, b = codes("sine", 1e6, 2.5), codes("sine", 1e6, 2.5, 1)
    one, two = (measure(x, 1e6, *scale(2.5)) for x in (a, b))
    assert phase(a, b, one, two)["deg"] == pytest.approx(45, abs=2)
    assert phase(b, a, two, one)["deg"] == pytest.approx(-45, abs=2)
    c = codes("open", 1e6, 0.5)
    assert phase(a, c, one, measure(c, 1e6, *scale(0.5))) is None


def test_statistics():
    s = Statistics()
    for v in (1.0, 2.0, 3.0, 4.0):
        s.add({"v": {"a": v}})
    assert s.view()["a"] == {"n": 4, "min": 1.0, "max": 4.0, "mean": 2.5, "sd": pytest.approx(1.2909944)}


# The trigger ----------------------------------------------------------------------------------

@pytest.mark.parametrize("kind,width,high", [("rise", 0, True), ("fall", 0, True), ("either", 0, True), ("longer", 300, True), ("shorter", 300, True), ("shorter", 50, False)])
def test_trigger_finds_the_same_in_pieces_as_in_one(kind, width, high):
    rng = np.random.default_rng(3)
    x = np.clip(np.rint(128 + 60 * np.sin(2 * np.pi * np.arange(120_000) / 777) + rng.normal(0, 3, 120_000)), 0, 255).astype(np.uint8)
    x[5000:5003], x[70_001] = 250, 0
    whole = trigger.find(x, 128, 8, kind, width, high)
    hunter, got, at = trigger.Hunter(128, 8, kind, width, high), [], 0
    while at < x.size:
        n = int(rng.integers(2, 3000))
        got.append(hunter.feed(x[at:at + n], at))
        at += n
    assert whole.size and np.array_equal(np.concatenate(got), whole)


def test_noise_on_a_slow_edge_triggers_once():
    rng = np.random.default_rng(5)
    x = np.clip(np.linspace(20, 230, 20_000) + rng.normal(0, 4, 20_000), 0, 255).astype(np.uint8)
    assert trigger.find(x, 128, 16).size == 1


def test_crossing_between_two_samples():
    x = np.array([100, 100, 100, 180, 200, 200], np.uint8)
    at, rising = trigger.edges(x, 140, 5)
    assert trigger.exact(x, at, rising, 140)[0] == pytest.approx(2.5)


# The picture ----------------------------------------------------------------------------------

def kept(x, rate=1e6, trig=0.0):
    return Kept([x, None], 0, rate=rate, k=[1.0, 1.0], b=[0.0, 0.0], channels=[True, False], trig=trig)


def test_a_spike_of_one_sample_is_in_the_picture():
    x = np.full(1_000_000, 100, np.uint8)
    x[456_789] = 240
    got = draw(kept(x), 0, 0, 1_000_000)
    assert got["hi"].max() == 240 and got["lo"].size <= 1000
    place = got["at"] + int(got["hi"].argmax()) * got["step"]
    assert place <= 456_789 < place + got["step"]
    assert draw(kept(x), 0, 0, 1_000_000, "smooth")["lo"].max() < 101


def test_the_curve_between_samples_is_the_signal_s():
    t = np.arange(400)
    x = np.rint(128 + 60 * np.sin(2 * np.pi * t / 4.3)).astype(np.uint8)
    y = between(x, 8)
    true = 128 + 60 * np.sin(2 * np.pi * np.arange(y.size) / 8 / 4.3)
    assert np.abs(y - true)[100:-100].max() < 1.0


def test_pictures_to_average_line_up():
    """The trigger falls between samples, differently each time. Laid over each other the pictures must agree."""
    rows = []
    for shift in (0.0, 0.31, 0.77):
        x = np.rint(128 + 60 * np.sin(2 * np.pi * (np.arange(3000) - shift) / 20)).astype(np.uint8)
        rows.append(on_grid(kept(x), 0, 1000 + shift, 1200 + shift)[0])
    assert np.abs(rows[0] - rows[1]).max() < 1.5 and np.abs(rows[0] - rows[2]).max() < 1.5


# The spectrum ---------------------------------------------------------------------------------

def test_a_tone_reads_its_rms():
    t = np.arange(65536) / 1e5
    rms, step = spectrum.amounts((1.414 * np.sin(2 * np.pi * 1234.5 * t)).astype(np.float32), 1e5)
    top = spectrum.peaks(rms, step)[0]
    assert top["hz"] == pytest.approx(1234.5, abs=0.3) and top["rms"] == pytest.approx(1.0, rel=0.02)


def test_peaks_are_named():
    k, b = scale()
    x = codes("square", 4e6).astype(np.float32) * k + b
    found = spectrum.named(spectrum.peaks(*spectrum.amounts(x, 4e6, 3e4)), 30.0)
    assert [p.get("harmonic") for p in found[1:4]] == [3, 5, 7]
    hum = signals.table("open", 1e5)[0]
    named = spectrum.named(spectrum.peaks(*spectrum.amounts(hum, 1e5, 500)), 1.0)
    assert named[0]["name"] == "Mains, 60 Hz" and spectrum.named([dict(p) for p in named], 1.0, mains=False)[0]["name"] == "Strongest"


def test_a_small_span_does_not_fold_what_lies_above_into_it():
    t = np.arange(400_000) / 1e6
    x = (np.sin(2 * np.pi * 100 * t) + np.sin(2 * np.pi * 90_100 * t)).astype(np.float32)
    rms, step = spectrum.amounts(x, 1e6, 1000)
    found = spectrum.peaks(rms, step)
    assert found[0]["hz"] == pytest.approx(100, abs=2) and (len(found) == 1 or found[1]["rms"] < 0.05)
