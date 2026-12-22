"""Finding, connecting, sweeping, calibrating and losing an analyzer."""

import subprocess
import sys
import threading
import time

import pytest
from conftest import calibrated, connect, sweep, wait_for

from antenna_analyzer import bench as module
from antenna_analyzer import cal, rf
from antenna_analyzer.bench import Bench, Plan, Refused, answer, pieces
from antenna_analyzer.demo import FakeNanoVna, FakeOldNanoVna, FakeOther, FakeTinySa, FakeV2


def threads():
    return [t for t in threading.enumerate() if t.name == "analyzer"]


def test_nothing_runs_while_nothing_is_plugged_in(bench):
    assert bench.state("vna")["devices"] == [] and threads() == []
    assert bench.summary() == {"text": "No analyzer plugged in", "tone": ""}
    with pytest.raises(Refused, match="not connected"):
        bench.plan(Plan("sweep", 1_000_000, 2_000_000, 101))


def test_plugged_in_it_connects_only_when_a_page_needs_it(world, bench):
    fake = world.add(FakeNanoVna(world))
    bench.look(True)
    assert bench.state("")["devices"][0]["state"] == "free" and bench.state("sa")["vna"] is None
    assert not fake.got and bench.summary()["text"] == "NanoVNA-H4 plugged in"
    assert connect(bench, "vna")["model"] == "NanoVNA-H4"


def test_a_board_nobody_can_name_is_asked_only_on_request(world, bench):
    old, other = world.add(FakeOldNanoVna(world)), world.add(FakeOther(world, "1-1.4", "ttyACM4"))
    for _ in range(3):
        bench.look(True)
        got = bench.state("vna")
    assert [d["sure"] for d in got["devices"]] == [False, False] and not old.got and not other.got
    assert bench.ask(got["devices"][0]["id"])["model"] == "NanoVNA"
    assert bench.state("vna")["vna"]["most"] == 101
    with pytest.raises(Refused, match="answers like"):
        bench.ask(got["devices"][1]["id"])
    bench.look(True)
    row = next(d for d in bench.state("vna")["devices"] if d["id"] == got["devices"][1]["id"])
    assert "answers like" in row["problem"]


def test_a_port_another_tool_has_is_left_alone(world, bench, tmp_path):
    fake = world.add(FakeNanoVna(world))
    code = "import fcntl,os,sys,time\nf=os.open(sys.argv[1],os.O_RDWR|os.O_NOCTTY)\nfcntl.flock(f,fcntl.LOCK_EX)\nprint('held',flush=True)\ntime.sleep(20)"
    p = subprocess.Popen([sys.executable, "-c", code, fake.port], stdout=subprocess.PIPE)
    try:
        p.stdout.readline()
        bench.look(True)
        got = bench.state("vna")["devices"][0]
        assert got["state"] == "used" and got["by"] == "another program" and threads() == []
        with pytest.raises(Refused, match="using this port"):
            bench.ask(got["id"])
        assert not fake.got
    finally:
        p.kill()
        p.wait()
    assert connect(bench, "vna")


def test_pieces_cover_everything_once():
    for points, most in ((401, 101), (401, 401), (2001, 290), (51, 1024), (102, 101)):
        got = pieces(points, most)
        assert [i for a, n in got for i in range(a, a + n)] == list(range(points)) and max(n for _, n in got) <= most


def test_several_scans_joined(vna):
    bench, fake = vna
    fake.points = 101
    bench.session("vna").inst.most = 101
    s, live = sweep(bench, points=1001)
    assert len(live.freqs) == 1001 and live.freqs == sorted(live.freqs) and None not in live.a
    assert live.freqs == [float(f) for f in rf.grid(100e6, 1000e6, 1001)]


def test_it_learns_that_it_takes_fewer_points(vna):
    bench, fake = vna
    fake.points = 201
    s, live = sweep(bench, points=401)
    assert s.inst.most == 201 and None not in live.a and s.state == "ready"


def test_average_and_held_range(vna):
    bench, fake = vna
    fake.world.on = "load"
    s, live = sweep(bench, points=101, count=1)
    one = rf.median([abs(v) for v in live.b])
    s, live = sweep(bench, points=101, count=20, average=16)
    assert rf.median([abs(v) for v in live.b]) < one
    assert all(lo <= hi for lo, hi in zip(live.low, live.high)) and max(h - l for l, h in zip(live.low, live.high)) > 0
    got = module.held(["swr", "gain", "phase"], live, 101)
    assert set(got) == {"swr", "gain"} and all(a <= b for a, b in zip(*got["swr"]))


def test_calibration_in_use_and_outside(vna):
    bench, fake = vna
    calibrated(bench, fake, 700e6, 1100e6)
    fake.world.on = "whip868"
    s, live = sweep(bench, "antenna", 800e6, 1000e6, opts={"band": "lora915"})
    assert live.cal["use"] == "ours" and live.cal["covers"] and live.outside == 0
    assert max(abs(a - fake.world.network(f)[0]) for f, a in zip(live.freqs, live.a)) < 0.01
    assert "868" in bench.answer(s)["title"]
    s, live = sweep(bench, "antenna", 600e6, 1000e6, opts={"band": "lora915"})
    assert live.cal["use"] == "ours" and not live.cal["covers"] and live.outside > 40
    s, live = sweep(bench, start=100e6, stop=200e6)
    assert live.cal["use"] == "none"


def test_which_calibration_is_chosen(vna):
    bench, fake = vna
    calibrated(bench, fake, 1e6, 1.5e9, id="1" * 12)
    calibrated(bench, fake, 800e6, 1000e6, 101, id="2" * 12)
    calibrated(bench, fake, 800e6, 1000e6, 101, id="3" * 12, model="LiteVNA")
    s = bench.session("vna")
    pick = lambda a, b: bench.calibration_for(s, int(a), int(b))[1].get("id", "")[:1]
    assert pick(850e6, 950e6) == "2" and pick(100e6, 950e6) == "1"
    bench.set(use="1" * 12)
    assert pick(850e6, 950e6) == "1"
    bench.set(use="none")
    assert bench.calibration_for(s, 850_000_000, 950_000_000)[1]["use"] == "none"
    bench.set(use="3" * 12)
    assert pick(850e6, 950e6) == "2"                    # made with another analyzer: not used for this one


def test_the_analyzers_own_calibration_is_used_when_there_is_no_other(world, bench):
    fake = world.add(FakeNanoVna(world, applied=True))
    connect(bench, "vna")
    world.on = "short"
    s, live = sweep(bench)
    assert live.cal["use"] == "own" and max(abs(a + 1) for a in live.a) < 0.01
    fake.applied = False                                # the guide measures without it
    calibrated(bench, fake)
    fake.applied = True
    s, live = sweep(bench, points=203)
    assert live.cal["use"] == "ours" and not fake.applied and max(abs(a + 1) for a in live.a) < 0.02


def take(bench, world, step, thing=None, sure=False):
    world.on = thing or step
    bench.step(step, sure)
    return wait_for(lambda: bench.guide and not bench.guide.busy and bench.guide.said, 10)


@pytest.mark.parametrize("make", [FakeNanoVna, FakeV2])
def test_the_guide_from_the_open_to_a_reading(world, bench, make):
    world.add(make(world))
    connect(bench, "vna")
    bench.begin(500_000_000, 1_400_000_000, 201, dict(cal.IDEAL))
    assert not take(bench, world, "open", "load")["ok"] and "open" not in bench.guide.raw
    assert take(bench, world, "open")["ok"]
    said = take(bench, world, "short", "open")
    assert not said["ok"] and "still reads like the open" in said["says"]
    with pytest.raises(Refused, match="first"):
        bench.finish("x")
    assert take(bench, world, "short")["ok"]
    assert not take(bench, world, "load", "short")["ok"]
    assert take(bench, world, "load")["ok"]
    assert not take(bench, world, "thru", "nothing")["ok"]
    assert take(bench, world, "thru")["ok"]
    about = bench.finish("Bench")
    assert about["two"] and about["points"] == 201 and bench.guide is None
    world.on = "saw"
    s, live = sweep(bench, "filter", 800e6, 1050e6, opts={"pad": 0.0})
    assert live.cal["use"] == "ours" and live.cal["two"]
    assert max(abs(b - world.network(f)[1]) for f, b in zip(live.freqs, live.b)) < 0.02
    assert bench.answer(s)["kind"] == "band"
    # And it is there after a restart.
    again = Bench(bench.dir, world.sys, world.dev)
    assert [c.name for c in again.cals.values()] == ["Bench"]


def test_also_into_the_analyzer(vna):
    bench, fake = vna
    bench.begin(1_000_000, 900_000_000, 101, dict(cal.IDEAL), 2, True)
    for step in ("open", "short", "load", "thru"):
        assert take(bench, fake.world, step)["ok"]
    assert "still joined" in take(bench, fake.world, "isolation", "thru")["says"]
    assert take(bench, fake.world, "isolation", "load")["ok"]
    bench.finish("Both")
    assert fake.saved == 2 and fake.steps == {"open", "short", "load", "thru", "isoln"} and bench.session("vna").inst.own
    assert max(abs(v) for v in next(iter(bench.cals.values())).leak) > 0


def test_a_v2_cannot_be_given_one(world, bench):
    world.add(FakeV2(world))
    connect(bench, "vna")
    with pytest.raises(Refused, match="cannot be given"):
        bench.begin(1_000_000, 900_000_000, 101, dict(cal.IDEAL), 0)


def test_checking_a_calibration(vna):
    bench, fake = vna
    c = calibrated(bench, fake)
    fake.world.on = "load"
    assert bench.check(c.id, "load")["ok"]
    fake.world.on = "nothing"
    assert not bench.check(c.id, "load")["ok"]


def test_unplugged_and_plugged_in_again(vna):
    bench, fake = vna
    sweep(bench)
    fake.unplug()
    wait_for(lambda: bench.session("vna") is None)
    bench.look(True)
    assert bench.state("vna")["devices"] == []
    with pytest.raises(Refused, match="not connected"):
        bench.wait("vna", 0, 0)
    fake.plug()
    connect(bench, "vna")
    assert sweep(bench)[1].whole


def test_unplugged_during_a_calibration(vna):
    bench, fake = vna
    bench.begin(1_000_000, 900_000_000, 101, dict(cal.IDEAL))
    fake.world.on = "open"
    fake.after = 1500
    bench.step("open")
    wait_for(lambda: not bench.guide.busy)
    assert not bench.guide.said["ok"] and "unplugged" in bench.guide.said["says"]


def test_a_garbled_answer_is_got_over(vna):
    bench, fake = vna
    real, bad = fake.do_scan, [1, 1]

    def scan(*a):
        if bad:
            bad.pop()
            fake.tell("12 0.3 garb")
        else:
            real(*a)
    fake.do_scan = scan
    s, live = sweep(bench)
    assert live.whole and s.state == "ready"


def test_a_keypad_left_open_is_said_and_got_over(sa, monkeypatch):
    bench, fake = sa
    monkeypatch.setattr(module, "TRY_AGAIN", 0.1)
    fake.keypad = True
    bench.plan(Plan("spectrum", 88_000_000, 108_000_000, 101), "sa")
    s = wait_for(lambda: (lambda x: x if x.problem else None)(bench.wait("sa", -1, 0)))
    assert "keypad is open" in s.problem
    fake.keypad = False
    assert wait_for(lambda: bench.wait("sa", -1, 0).live.whole) and s.problem == ""


def test_let_go_after_a_while_and_on_request(vna, monkeypatch):
    bench, fake = vna
    monkeypatch.setattr(module, "SWEEP_FOR", 0.1)
    sweep(bench)
    monkeypatch.setattr(module, "RELEASE", 0.2)
    wait_for(lambda: bench.session("vna") is None, 5)
    wait_for(lambda: fake.running)
    connect(bench, "vna")
    monkeypatch.setattr(module, "RELEASE", 45)
    bench.let_go()
    bench.look(True)
    got = bench.state("vna")
    assert got["vna"] is None and got["devices"][0]["state"] == "off"        # and it is not taken back by itself
    assert bench.ask(got["devices"][0]["id"])["model"] == "NanoVNA-H4"


def test_a_sweep_stops_when_nobody_looks(vna, monkeypatch):
    bench, fake = vna
    monkeypatch.setattr(module, "SWEEP_FOR", 0.15)
    s, live = sweep(bench)
    time.sleep(0.5)
    n = live.count
    time.sleep(0.3)
    assert live.count == n and s.state == "ready"
    bench.wait("vna", s.seq, 1)
    assert live.count > n


def test_two_pages_do_not_mix_their_sweeps(vna):
    bench, _ = vna
    s, live = sweep(bench, "antenna", opts={"band": "lora915"})
    a = s.plan.id
    s, live = sweep(bench, "sweep", start=200e6)
    assert s.plan.page == "sweep" and s.plan.id != a and live.plan is s.plan


def test_the_spectrum(sa):
    bench, fake = sa
    s, live = sweep(bench, "spectrum", 88e6, 108e6, 450, kind="sa")
    got = module.peaks(live.freqs, live.a)
    assert got[0]["f"] == pytest.approx(95.7e6, abs=0.2e6) and got[0]["name"] == "FM broadcast" and got[0]["see"] == "stations"
    assert 5 <= len(got) <= 9 and got == sorted(got, key=lambda p: -p["db"])
    fake.air = False
    s, live = sweep(bench, "spectrum", 88e6, 109e6, 450, kind="sa")
    assert module.peaks(live.freqs, live.a) == []


def test_the_generator_stops_without_its_page(sa, monkeypatch):
    bench, fake = sa
    s = bench.session("sa")
    s.sent_at = time.monotonic()
    s.give(module.Job(lambda i: i.send(10_000_000, -30))).wait(5)
    assert fake.out and bench.summary()["tone"] == "warn"
    monkeypatch.setattr(module, "SEND_FOR", 0.2)
    wait_for(lambda: not fake.out, 4)
    assert s.state == "ready" and not s.inst.sending


def test_a_broken_answer_is_a_sentence():
    got = answer(Plan("cable", 1, 2, 3, opts={"vf": 0.66}), [1e6, 5e6, 7e6], [0j] * 3, None, False)
    assert got["title"] and "cannot be read" in got["title"]


def test_hundreds_of_traces(bench, monkeypatch):
    monkeypatch.setattr(module, "KEEP_TRACES", 5)
    for i in range(5):
        bench.keep(f"T{i}", [1e6, 2e6], [0.1, 0.2j], None, "test")
    with pytest.raises(Refused, match="most"):
        bench.keep("one more", [1e6, 2e6], [0.1, 0.2j], None, "test")
    names = [t["name"] for t in bench.traces()]
    assert len(names) == 5
    (bench.dir / "traces" / ("f" * 12 + ".json")).write_text("{broken")
    assert len(bench.traces()) == 5
    for bad in ("../settings", "x", "F" * 12):
        with pytest.raises(Refused):
            bench.trace(bad)


def test_a_broken_calibration_file_does_not_stop_the_tool(tmp_path):
    (tmp_path / "s/calibrations").mkdir(parents=True)
    (tmp_path / "s/calibrations" / ("a" * 12 + ".json")).write_text('{"freqs": [1]}')
    (tmp_path / "s/settings.json").write_text("[1, 2")
    assert Bench(tmp_path / "s", tmp_path, tmp_path).cals == {}


def test_both_analyzers_at_once(world, bench):
    world.add(FakeNanoVna(world))
    world.add(FakeTinySa(world, "1-1.3", "ttyACM1"))
    connect(bench, "vna")
    connect(bench, "sa")
    assert sweep(bench)[1].whole and sweep(bench, "spectrum", 88e6, 108e6, 101, kind="sa")[1].whole
