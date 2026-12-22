"""The tool on a pretend scope, end to end: from the bytes on the USB to the sentence."""

import json
import struct
import time

import numpy as np
import pytest

from oscilloscope import guides, plan, rules, signals
from oscilloscope.guides import Test as Guided
from oscilloscope.mask import Mask
from oscilloscope.rules import DEFAULTS, ToolError, change, sound
from oscilloscope.shelf import ShelfError, compare, csv, keep_reference, keep_session, open_session


def unpack(body: bytes) -> dict:
    magic, n = struct.unpack_from("<4sI", body)
    assert magic == b"SCOP"
    facts, at = json.loads(body[8:8 + n]), 8 + n
    for tr in facts["traces"]:
        for name in ("lo", "hi") if tr["two"] else ("lo",):
            tr[name] = np.frombuffer(body, "<u2", tr["n"], at) * tr["k"] + tr["b"]
            at += tr["n"] * 2
    assert at == len(body)
    return facts


# Settings -------------------------------------------------------------------------------------

def test_settings_are_checked():
    s = change(DEFAULTS, {"tdiv": 1.7e-4, "ch": {"0": {"vdiv": 0.43}}})
    assert s["tdiv"] == pytest.approx(2e-4) and s["ch"][0]["vdiv"] == pytest.approx(0.5)
    s = change(s, {"ch": {"0": {"probe": 10}}})
    assert s["ch"][0]["vdiv"] == pytest.approx(5.0) and s["trigger"]["level"] == pytest.approx(5.0)
    for bad in ({}, {"tdiv": "1"}, {"tdiv": float("nan")}, {"ch": {"2": {}}}, {"ch": {"0": {"probe": 3}}}, {"ch": {"0": {"probe": True}}}, {"nope": 1}, {"trigger": {"kind": "x"}},
                {"trigger": 1}, {"averages": 5}, {"ch": {"0": {"on": False}}}, {"trigger": {"width": 0}}):
        with pytest.raises(ToolError):
            change(DEFAULTS, bad)
    assert change(change(DEFAULTS, {"ch": {"1": {"on": True}}}), {"ch": {"0": {"on": False}}})["trigger"]["source"] == 1


def test_a_damaged_settings_file_is_put_right():
    assert sound(None) == DEFAULTS and sound({"tdiv": "x", "ch": [1, {"on": 3}], "trigger": []}) == DEFAULTS
    assert sound({**DEFAULTS, "ch": [{"on": False}, {"on": False}]})["ch"][0]["on"]


def test_the_plan_never_asks_for_more_than_the_link_carries():
    for two in (False, True):
        for t in rules.TDIVS:
            s = change(DEFAULTS, {"tdiv": t, "ch": {"1": {"on": two}}})
            rate, n, burst = plan.sampling(s)
            assert rate * n <= (48e6 if burst else 24e6) and (rate * 10 * t <= 1_000_000 or rate == 1e5)
            assert burst == (t <= 2e-6)
            assert not plan.sampling(s, waiting=True)[2], "something that comes once must not fall between two bursts"
    assert plan.sampling(change(DEFAULTS, {"tdiv": 1e-3}), limit=12e6)[0] == 12e6


def test_the_range_holds_what_the_picture_shows():
    s = change(DEFAULTS, {"ch": {"0": {"vdiv": 0.1, "pos": 0.0}}, "trigger": {"level": 0.0}})
    assert plan.range_for(s, 0) == 0.5
    assert plan.range_for(change(s, {"ch": {"0": {"pos": -10}}}), 0) == 2.5, "1.0 V in the middle, and 0.4 V either way"
    assert plan.range_for(change(s, {"ch": {"0": {"probe": 10}}}), 0) == 0.5
    assert plan.range_for(change(s, {"ch": {"0": {"coupling": "nodc"}}}), 0, dc=3.3) == 5.0, "the converter still sees all of it"


# Auto, and the sentence -----------------------------------------------------------------------

@pytest.mark.parametrize("scene,kind,words,source,tdiv", [
    ("square", "square", "3.30 V high, 1.00 kHz, 50 % duty", 0, 5e-4),
    ("sine", "sine", "1.00 kHz", 0, 5e-4),
    ("uart", "uart", "115200 baud", 0, 5e-5),
    ("i2c", "i2c", "I2C traffic", 1, 5e-5),
    ("servo", "servo", "1.50 ms long", 0, 1e-2),
    ("ripple", "ripple", "at 150 kHz", 1, 2e-6),
    ("clipped", "clipped", "larger than this range", 0, None),
    ("open", "hum", "60 Hz wave", 0, 5e-3),
    ("flat", "nothing", "flat line at 0 V", 0, None),
    ("clock", "fast", "8.00 MHz", 0, 1e-7)])
def test_auto_finds_the_signal_and_says_what_it_is(rig, scene, kind, words, source, tdiv):
    r = rig(scene)
    if signals.SCENES[scene][4]:
        r.tool.set({"ch": {"0": {"probe": 10}}})
    t = r.auto()
    assert t.said["kind"] == kind and words in t.said["title"], t.said
    assert t.settings["trigger"]["source"] == source
    if tdiv:
        assert t.settings["tdiv"] == pytest.approx(tdiv)
    facts = unpack(t.picture(0, 0)[1])
    for tr in facts["traces"]:                # all of it inside the picture
        c = t.settings["ch"][tr["ch"]]
        if kind != "clipped":
            assert np.all(np.abs(tr["lo"] / c["vdiv"] + c["pos"]) < 4.2)


def test_the_picture_hangs_on_the_trigger(rig):
    t = rig("square").auto()
    for _ in range(3):
        n = t.n
        time.sleep(0.12)
        t.look()
        got = unpack(t.picture(n, 0)[1])
        tr = got["traces"][0]
        times = tr["at"] + np.arange(tr["n"]) * tr["step"]
        assert got["state"] == "trig"
        assert tr["hi"][times < -2e-5][-3:].max() < 0.3 and tr["lo"][times > 2e-5][:3].min() > 3.0


def test_single_waits_catches_and_stops(rig):
    r = rig("flat")
    r.until(lambda t: t.n > 3)
    r.tool.set({"trigger": {"level": 1.5, "kind": "rise"}, "tdiv": 2e-4})
    r.tool.do("single")
    time.sleep(0.4)
    assert r.tool.running and r.tool.single and r.tool.state()["single"]
    r.bus.show("square")
    r.until(lambda t: not t.running)
    got = unpack(r.tool.picture(0, 0)[1])
    assert got["state"] == "stop"
    # What was caught stays, and can be looked at closely.
    r.tool.set({"tdiv": 1e-6})
    r.until(lambda t: t.facts["t1"] - t.facts["t0"] < 2e-5)
    assert r.tool.state()["capture"]["samples"] > 100_000


def test_single_goes_on_when_nobody_looks_and_tells_the_launcher(rig):
    r = rig("flat")
    r.until(lambda t: t.n > 3)
    r.tool.set({"trigger": {"level": 1.5}})
    r.tool.do("single")
    r.tool.until = 0
    time.sleep(0.5)
    assert r.tool.scope and r.tool.summary()["text"] == "Waiting for a trigger"
    r.bus.show("square")
    end = time.monotonic() + 4
    while r.tool.running and time.monotonic() < end:
        time.sleep(0.02)
    assert r.tool.summary()["alerts"][0]["title"] == "The oscilloscope caught it"
    r.tool.look()
    assert "alerts" not in r.tool.summary()


def test_a_scope_udev_has_not_handed_over_yet_is_no_trouble(rig):
    r = rig("square")
    r.until(lambda t: t.scope)
    r.tool.release()
    opens, calls = r.bus.open, []

    def not_yet(entry):
        calls.append(1)
        if len(calls) < 4:
            raise PermissionError(13, "Permission denied")
        return opens(entry)
    r.tool.met = ("", 0.0)
    r.bus.open = not_yet
    said = []
    r.until(lambda t: said.append(t.trouble) or t.scope)
    assert len(calls) == 4 and not any(said)


def test_unplugged_and_plugged_back_in(rig, firmware):
    r = rig("square")
    r.until(lambda t: t.n > 3)
    r.bus.unplug()
    r.until(lambda t: not t.found)
    assert r.tool.summary()["text"] in ("No oscilloscope connected", "The scope was unplugged.")
    r.bus.plug(cold=True)
    r.tool.next_look = 0
    n = r.tool.n
    r.until(lambda t: t.found and t.n > n + 2, 8)
    assert r.tool.trouble == ""


def test_in_use_elsewhere_is_said_and_gets_better(rig):
    r = rig("square", clock=time.monotonic)
    r.until(lambda t: t.scope)
    r.tool.release()
    r.bus.busy = True
    r.until(lambda t: "in use by" in t.trouble)
    r.bus.busy = False
    r.until(lambda t: t.scope and not t.trouble)


def test_a_packet_cut_short_is_got_over_and_many_are_said(rig):
    r = rig("square")
    r.until(lambda t: t.n > 3)
    r.bus.stumbles = 1
    r.until(lambda t: t.stumbles)
    n = r.tool.n
    r.until(lambda t: t.n > n + 3 and t.said["kind"] == "square")
    assert r.tool.trouble == ""
    r.bus.stumbles = 50
    r.until(lambda t: "another cable" in t.trouble)
    r.bus.stumbles = 0
    r.until(lambda t: t.scope and not t.trouble, 8)


def test_nobody_looking_lets_the_scope_go(rig):
    r = rig("square")
    r.until(lambda t: t.scope)
    r.tool.until = 0
    end = time.monotonic() + 3
    while r.tool.scope and time.monotonic() < end:
        time.sleep(0.02)
    assert r.tool.scope is None and r.tool.found


def test_a_slow_link_makes_it_sample_slower(rig):
    r = rig("square", clock=time.monotonic)
    r.until(lambda t: t.n > 2)
    r.bus.link = 10e6
    r.tool.set({"tdiv": 1e-3})
    r.until(lambda t: t.limit < 24e6, 8)
    r.until(lambda t: t.limit <= 10e6 and t.stream and t.stream.scope.now.flow <= 10e6, 12)
    assert r.tool.state()["limit_low"]


# Calibration ----------------------------------------------------------------------------------

def test_calibration_takes_out_what_the_scope_does_wrong(rig):
    r = rig("flat")
    r.bus.perfect = False
    r.until(lambda t: t.scope)
    r.tool.begin("zero", guides.zero)
    r.until(lambda t: not t.job, 10)
    assert r.tool.job_error.startswith("Done")
    r.until(lambda t: t.measured and abs(t.measured["ch"]["0"]["v"]["mean"]) < 0.01)
    r.bus.show("square")
    with pytest.raises(AssertionError):       # the square wave is not a steady voltage
        r.tool.begin("gain", guides.gain(0, 3.3))
        r.until(lambda t: not t.job, 10)
        assert r.tool.job_error.startswith("Done")
    r.bus.show("uart")                        # channel 2 of it rests at 3.3 V
    r.tool.set({"ch": {"1": {"on": True}}})
    r.tool.begin("gain", guides.gain(1, 3.3))
    r.until(lambda t: not t.job, 10)
    assert r.tool.job_error.startswith("Done"), r.tool.job_error
    r.tool.stats = None
    n = r.tool.mv
    r.until(lambda t: t.mv > n + 1 and "1" in t.measured["ch"])
    assert r.tool.measured["ch"]["1"]["v"]["mean"] == pytest.approx(3.3, abs=0.03)
    assert json.loads((r.tool.folder / "calibration.json").read_text())["6022be"]["zero"]


def test_zero_refuses_a_probe_that_is_not_on_ground(rig):
    r = rig("square")
    r.until(lambda t: t.scope)
    r.tool.begin("zero", guides.zero)
    r.until(lambda t: not t.job, 10)
    assert "ground" in r.tool.job_error and "zero" not in r.tool.cal.get("6022be", {})


# Guided tests ---------------------------------------------------------------------------------

@pytest.mark.parametrize("test,options,scene,tone,words", [
    ("clock", {"hz": 8e6}, "clock", "ok", "Running at 8.00"),
    ("clock", {"hz": 12e6}, "clock", "bad", "Running, but at"),
    ("clock", {}, "flat", "bad", "No clock"),
    ("baud", {}, "uart", "ok", "115200 baud, 8N1"),
    ("baud", {}, "flat", "warn", "Quiet"),
    ("pwm", {"part": "fan"}, "pwm", "ok", "Good for a fan"),
    ("pwm", {"part": "servo"}, "pwm", "bad", "Wrong for a servo"),
    ("pwm", {"part": "servo"}, "servo", "ok", "1.50 ms"),
    ("pwm", {"part": "fan"}, "servo", "bad", "Wrong for a four-wire fan"),
    ("hum", {}, "open", "bad", "Hum at 60 Hz"),
    ("hum", {}, "flat", "ok", "No hum"),
    ("probe", {}, "over", "warn", "Too much"),
    ("probe", {}, "under", "warn", "Too little"),
    ("probe", {}, "flat", "warn", "No square wave"),
    ("ripple", {"rail": 5, "limit": 0.05, "how": "cap"}, "ripple", "warn", "the spikes do not"),
    ("ripple", {"rail": 5, "limit": 0.02, "how": "cap"}, "ripple", "bad", "Fail"),
    ("ripple", {"rail": 5, "limit": 0.2, "how": "cap"}, "ripple", "ok", "Pass"),
    ("ripple", {"rail": 5, "how": "direct"}, "ripple", "warn", "cannot tell"),
    ("ripple", {"rail": 5, "limit": 0.05, "how": "cap"}, "flat", "warn", "scope's own noise")])
def test_guided_tests_give_the_right_verdict(rig, test, options, scene, tone, words):
    r = rig(scene)
    r.bus.capacitor = options.get("how") == "cap"
    r.until(lambda t: t.scope)
    t = r.tool
    with t.lock:
        t.test = Guided(test, options, t)
        t.settings = t.test.settings(t.settings)
        t._touched()
    r.until(lambda t: words in t.test.verdict["title"], 8)
    assert t.test.verdict["tone"] == tone and t.test.verdict["text"]


def test_a_guided_test_checks_what_it_is_asked(rig):
    t = rig("flat").tool
    for bad in (("nope", {}), ("ripple", {"rail": -1}), ("ripple", {"how": "x"}), ("clock", {"hz": "8M"}), ("probe", {"probe": 5})):
        with pytest.raises(ToolError):
            Guided(*bad, t)


# Masks, sessions, references ------------------------------------------------------------------

def test_a_mask_passes_the_same_and_fails_another(rig):
    r = rig("square")
    t = r.auto()
    with t.lock:
        t.mask = Mask(t.facts["traces"], t.traces, (t.facts["t0"], t.facts["t1"]), 0.1 * t.settings["tdiv"], {0: 0.6, 1: 0.6}, 0.0)
    r.until(lambda t: t.mask.passes > 5)
    assert t.mask.fails == 0
    t.mask.halt = True
    r.bus.show("servo")
    r.until(lambda t: t.mask.fails)
    r.until(lambda t: not t.running)
    assert t.mask.view()["where"] and t.summary()["tone"] == "bad"


def test_a_session_comes_back_as_it_was(rig):
    t = rig("uart").auto()
    t.do("stop")
    time.sleep(0.2)
    before = unpack(t.picture(0, 0)[1])
    ident = keep_session(t, "Boot message")
    t.set({"tdiv": 1e-3, "ch": {"0": {"vdiv": 5}}})
    t.do("run")
    time.sleep(0.4)
    open_session(t, ident)
    time.sleep(0.5)
    after = unpack(t.picture(0, 0)[1])
    a, b = before["traces"][0], after["traces"][0]
    assert after["t0"] == pytest.approx(before["t0"]) and np.interp(0, np.arange(b["n"]) * b["step"] + b["at"], b["lo"]) == pytest.approx(np.interp(0, np.arange(a["n"]) * a["step"] + a["at"], a["lo"]), abs=0.4)
    assert t.said["kind"] == "uart"
    t.shelf.delete(ident)
    with pytest.raises(ShelfError):
        open_session(t, ident)
    t.shelf.restore(ident)
    assert t.shelf.get(ident)["name"] == "Boot message"
    # A tool started again on the same folder has it too, and a damaged file is not a crash.
    from oscilloscope.shelf import Shelf
    again = Shelf(t.folder / "kept")
    assert again.get(ident)["says"].startswith("Serial")
    (t.folder / "kept" / f"{ident}.bin").write_bytes(b"short")
    with pytest.raises(ShelfError, match="damaged"):
        open_session(t, ident)


def test_references_and_csv(rig):
    r = rig("square")
    t = r.auto()
    ident = keep_reference(t, "Good board")
    f, raw = t.shelf.get(ident), t.shelf.data(ident)
    assert compare(f, raw, t)["0"]["mean"] == pytest.approx(0, abs=0.05)
    t.do("stop")
    time.sleep(0.2)
    lines = "".join(csv(t)).splitlines()
    assert lines[0] == "time_s,Channel 1_V,Channel 2_V" and len(lines) > 10_000
    first, last = lines[1].split(","), lines[-1].split(",")
    assert float(first[0]) == pytest.approx(t.facts["t0"], rel=1e-3) and float(last[0]) == pytest.approx(t.facts["t1"], rel=1e-2)
    t.settings["ch"][0]["name"] = "=1+1"
    assert next(csv(t)).startswith("time_s,'=1+1_V")
