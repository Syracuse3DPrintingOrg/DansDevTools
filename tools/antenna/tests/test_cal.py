"""Error correction against scikit-rf, and the guide's judgement of what is on the port."""

import cmath

import numpy as np
import pytest
import skrf
from skrf.calibration import EnhancedResponse, OnePort

from antenna_analyzer import cal, rf
from antenna_analyzer.demo import FakeNanoVna, FakeV2, World


@pytest.fixture
def box(world):
    """A NanoVNA's own errors with nothing random in them."""
    world.noise = lambda size: 0j
    return FakeNanoVna(world)


def raw_of(fake, freqs, things=("open", "short", "load", "thru")):
    out = {}
    for t in things:
        fake.world.on = t
        got = [fake.measure(f) for f in freqs]
        if t == "thru":
            out["thru"], out["thru_s11"] = [g[1] for g in got], [g[0] for g in got]
        else:
            out[t] = [g[0] for g in got]
            out.setdefault("isolation", [g[1] for g in got])
    return out


def test_three_terms_come_back_exactly(box):
    freqs = rf.grid(50e6, 1.4e9, 41)
    c = cal.Calibration(freqs, raw_of(box, freqs))
    for i, f in enumerate(freqs):
        e00, e11, track, _, _ = box.terms(f)
        assert c.e00[i] == pytest.approx(e00) and c.e11[i] == pytest.approx(e11) and c.track[i] == pytest.approx(track)


def test_one_port_agrees_with_scikit_rf_with_standards_that_are_not_ideal(box):
    freqs = rf.grid(50e6, 1.4e9, 31)
    kit = {"open_c": 60.0, "open_ps": 12.0, "short_ps": 9.0, "load_r": 51.3}
    f = skrf.Frequency.from_f(freqs, unit="hz")
    ideal, measured, raw = [], [], {}
    for step in ("short", "open", "load"):
        g = np.array([cal.standard(step, {**cal.IDEAL, **kit}, x) for x in freqs])
        m = []
        for x, s in zip(freqs, g):
            e00, e11, track, _, _ = box.terms(x)
            m.append(complex(e00 + track * s / (1 - e11 * s)))
        ideal.append(skrf.Network(frequency=f, s=g.reshape(-1, 1, 1), name=step))
        measured.append(skrf.Network(frequency=f, s=np.array(m).reshape(-1, 1, 1), name=step))
        raw[step] = m
    theirs = OnePort(ideals=ideal, measured=measured)
    ours = cal.Calibration(freqs, raw, kit)
    assert np.allclose(theirs.coefs["directivity"], ours.e00)
    assert np.allclose(theirs.coefs["source match"], ours.e11)
    assert np.allclose(theirs.coefs["reflection tracking"], ours.track)
    box.world.on = "whip868"
    m = [box.measure(x)[0] for x in freqs]
    got, _, outside = ours.apply(freqs, m, None)
    assert outside == 0
    want = theirs.apply_cal(skrf.Network(frequency=f, s=np.array(m).reshape(-1, 1, 1))).s[:, 0, 0]
    assert np.allclose(got, want)
    assert np.allclose(got, [box.world.network(x)[0] for x in freqs])


def test_enhanced_response_agrees_with_scikit_rf(box):
    freqs = rf.grid(50e6, 1.4e9, 31)
    raw = raw_of(box, freqs)
    f = skrf.Frequency.from_f(freqs, unit="hz")

    def two(s11, s21):
        s = np.zeros((len(freqs), 2, 2), complex)
        s[:, 0, 0], s[:, 1, 0] = s11, s21
        s[:, 0, 1], s[:, 1, 1] = s21, s11             # it only looks at one direction, and wants both filled in
        return skrf.Network(frequency=f, s=s)
    n = len(freqs)
    ideals = [two(-np.ones(n), np.zeros(n)), two(np.ones(n), np.zeros(n)), two(np.zeros(n), np.zeros(n)), two(np.zeros(n), np.ones(n))]
    measured = [two(raw["short"], raw["isolation"]), two(raw["open"], raw["isolation"]), two(raw["load"], raw["isolation"]), two(raw["thru_s11"], raw["thru"])]
    theirs = EnhancedResponse(measured=measured, ideals=ideals, n_thrus=1, isolation=measured[2])
    ours = cal.Calibration(freqs, raw)
    box.world.on = "saw"
    got = [box.measure(x) for x in freqs]
    s11, s21, _ = ours.apply(freqs, [g[0] for g in got], [g[1] for g in got])
    fixed = theirs.apply_cal(two([g[0] for g in got], [g[1] for g in got]))
    assert np.allclose(s11, fixed.s[:, 0, 0], atol=1e-6)
    assert np.allclose(s21, fixed.s[:, 1, 0], atol=1e-6)
    true = [box.world.network(x) for x in freqs]
    assert np.allclose(s21, [t[1] for t in true], atol=1e-9)


def test_the_source_match_matters_for_s21(box):
    """Without the enhanced part, a filter that reflects reads wrong by the source's own mismatch."""
    freqs = rf.grid(850e6, 980e6, 21)
    raw = raw_of(box, freqs)
    c = cal.Calibration(freqs, raw)
    box.world.on = "saw"
    got = [box.measure(x) for x in freqs]
    _, s21, _ = c.apply(freqs, [g[0] for g in got], [g[1] for g in got])
    plain = [(g[1] - i) / (t - i) for g, i, t in zip(got, raw["isolation"], raw["thru"])]
    true = [box.world.network(x)[1] for x in freqs]
    assert max(abs(a - b) for a, b in zip(s21, true)) < 1e-9
    assert max(abs(a - b) for a, b in zip(plain, true)) > 1e-3


def test_between_the_calibrated_points_and_across_a_change_of_harmonic(box):
    coarse = rf.grid(1e6, 1.5e9, 401)
    c = cal.Calibration(coarse, raw_of(box, coarse), breaks=[300_000_100, 900_000_300])
    fine = rf.grid(250e6, 350e6, 501)
    box.world.on = "whip868"
    m = [box.measure(x)[0] for x in fine]
    got, _, _ = c.apply(fine, m, None)
    true = [box.world.network(x)[0] for x in fine]
    assert max(abs(a - b) for a, b in zip(got, true)) < 0.008
    blind = cal.Calibration(coarse, raw_of(box, coarse))              # not told where the harmonic changes
    box.world.on = "whip868"
    wrong, _, _ = blind.apply(fine, m, None)
    assert max(abs(a - b) for a, b in zip(wrong, true)) > 2 * max(abs(a - b) for a, b in zip(got, true))


def test_points_outside_are_left_as_measured_and_counted(box):
    freqs = rf.grid(100e6, 200e6, 11)
    c = cal.Calibration(freqs, raw_of(box, freqs))
    got, _, outside = c.apply([90e6, 150e6, 210e6], [0.5, 0.5, 0.5], None)
    assert outside == 2 and got[0] == 0.5 and got[2] == 0.5 and got[1] != 0.5
    assert c.covers(100e6, 200e6) and not c.covers(99e6, 200e6)


def test_kept_and_read_again(box):
    freqs = rf.grid(100e6, 200e6, 11)
    c = cal.Calibration(freqs, raw_of(box, freqs), {"load_r": 49.8, "name": "Mine"}, id="a" * 12, name="Bench", device="123", model="NanoVNA-H4", made=1000.0, breaks=[1.5e8])
    d = cal.Calibration.load(c.dump())
    assert (d.name, d.device, d.model, d.made, d.breaks, d.kit["load_r"]) == ("Bench", "123", "NanoVNA-H4", 1000.0, [1.5e8], 49.8)
    assert all(a == pytest.approx(b, abs=1e-6) for a, b in zip(c.e11, d.e11))
    broken = c.dump()
    broken["raw"]["open"] = broken["raw"]["open"][:-1]
    with pytest.raises(ValueError):
        cal.Calibration.load(broken)


def test_standards_that_are_all_the_same_are_refused():
    with pytest.raises(ValueError):
        cal.Calibration([1, 2], {k: [1 + 0j, 1 + 0j] for k in ("open", "short", "load")})


# What is on the port ------------------------------------------------------------------------------

@pytest.mark.parametrize("make", [FakeNanoVna, FakeV2])
def test_every_right_standard_is_taken_and_every_wrong_one_refused(tmp_path, make):
    world = World(tmp_path / "x", pace=0)
    fake = make(world)
    if make is FakeV2:                                       # its readings, without its registers
        def measure(f):
            e00, e11, track, through, leak = fake.terms(f)
            a, b = world.network(f)
            return e00 + track * a / (1 - e11 * a) + world.noise(1e-4), leak + through * b / (1 - e11 * a) + world.noise(1e-4)
        fake.measure = measure
    for lo, hi in ((1e6, 1.5e9), (400e6, 500e6), (1e6, 30e6)):
        freqs, taken = rf.grid(lo, hi, 101), {}
        for step in ("open", "short", "load", "thru"):
            def look(thing):
                world.on = thing
                got = [fake.measure(f) for f in freqs]
                return [g[0] for g in got], [g[1] for g in got]
            for wrong in {"open": ("load",), "short": ("open", "load"), "load": ("open", "short"), "thru": ("open", "load")}[step]:
                a, b = look(wrong)
                said = cal.judge(step, a, b, taken, look(wrong)[0], None, freqs)
                assert said["kind"] == "refuse", (step, wrong, lo)
                assert cal.NAMES[wrong] in said["says"] or step == "thru"
            a, b = look(step)
            assert cal.judge(step, a, b, taken, look(step)[0], None, freqs)["ok"], (step, lo, hi)
            if step == "thru":
                taken["thru"] = b
            else:
                taken[step] = a
                if step == "load":
                    taken["load_s21"] = b


def test_short_and_open_swapped_is_asked_about(box):
    freqs = rf.grid(1e6, 900e6, 101)
    raw = raw_of(box, freqs)
    assert cal.judge("open", raw["short"], raw["thru"], {}, None, None, freqs)["kind"] == "ask"
    before = cal.Calibration(freqs, raw)
    high = rf.grid(400e6, 500e6, 51)                          # too high up to follow the phase down to 0 Hz
    box.world.on = "short"
    a = [box.measure(f)[0] for f in high]
    assert cal.judge("open", a, a, {}, None, None, high)["ok"]          # nothing to tell it by
    said = cal.judge("open", a, a, {}, None, before, high)              # the last calibration tells
    assert said["kind"] == "ask" and "short" in said["says"]


def test_a_loose_plug_is_refused(box):
    freqs = rf.grid(1e6, 900e6, 101)
    box.world.on = "open"
    a = [box.measure(f)[0] for f in freqs]
    b = [v * cmath.exp(0.15j) for v in a]
    assert "Tighten" in cal.judge("open", a, a, {}, b, None, freqs)["says"]


def test_isolation_with_the_cable_still_on(box):
    freqs = rf.grid(1e6, 900e6, 101)
    raw = raw_of(box, freqs)
    assert "still joined" in cal.judge("isolation", raw["load"], raw["thru"], raw)["says"]


def test_checking_a_calibration_later(box):
    freqs = rf.grid(1e6, 900e6, 101)
    c = cal.Calibration(freqs, raw_of(box, freqs))
    box.world.on = "load"
    m = [box.measure(f)[0] for f in freqs]
    assert cal.check(c, "load", freqs, m, None)["ok"]
    drifted = [v + 0.02 for v in m]
    assert cal.check(c, "load", freqs, drifted, None)["ok"]             # 34 dB: still useful
    assert not cal.check(c, "load", freqs, [v + 0.2 for v in m], None)["ok"]
    assert "outside" in cal.check(c, "load", [1e6, 950e6], [0, 0], None)["says"]


def test_age_is_said_in_words():
    assert cal.aged(600) == ""
    assert "temperature" in cal.aged(6 * 3600)
    assert "day" in cal.aged(3 * 86400)
    assert "month" in cal.aged(90 * 86400)
