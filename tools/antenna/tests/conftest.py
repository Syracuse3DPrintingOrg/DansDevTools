import json
import time

import pytest
from fastapi.testclient import TestClient

from antenna_analyzer import cal, rf
from antenna_analyzer.app import create_app
from antenna_analyzer.bench import Bench, Plan
from antenna_analyzer.demo import FakeNanoVna, FakeTinySa, World


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path / "w", pace=0)
    yield w
    w.close()


@pytest.fixture
def bench(world, tmp_path):
    b = Bench(tmp_path / "state", world.sys, world.dev)
    yield b
    b.close()


@pytest.fixture
def vna(world, bench):
    """A bench with a NanoVNA-H4 connected: (bench, the fake)."""
    fake = world.add(FakeNanoVna(world))
    connect(bench, "vna")
    return bench, fake


@pytest.fixture
def sa(world, bench):
    fake = world.add(FakeTinySa(world))
    connect(bench, "sa")
    return bench, fake


@pytest.fixture
def client(world, bench, tmp_path, monkeypatch):
    """client() is the web app on the fakes. client(writes=True) with its switch on."""
    etc = tmp_path / "etc"
    etc.mkdir()
    monkeypatch.setenv("DDT_ETC", str(etc))
    made = []

    def run(writes=False):
        if writes:
            (etc / "antenna.allow-writes").write_text(json.dumps({"on": "today"}))
        c = TestClient(create_app(tmp_path / "state", bench))
        c.__enter__()
        made.append(c)
        return c
    yield run
    for c in made:
        c.__exit__(None, None, None)


def wait_for(what, seconds=8.0, says="it never came"):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        got = what()
        if got:
            return got
        time.sleep(0.01)
    raise AssertionError(says)


def connect(bench, kind):
    def look():
        bench.look(True)
        return bench.state(kind)[kind]
    return wait_for(look, says=f"no {kind} was connected: {bench.state(kind)}")


def sweep(bench, page="sweep", start=100e6, stop=1000e6, points=201, opts=None, kind="vna", count=1, **more):
    """Ask for a sweep and wait until it has gone round count times. Returns (session, live)."""
    bench.plan(Plan(page, int(start), int(stop), points, opts=opts or {}, **more), kind)

    def whole():
        s = bench.wait(kind, -1, 0)
        return s if s.live and s.live.count >= count else None
    s = wait_for(whole, 10)
    return s, s.live


def calibrated(bench, fake, start=1e6, stop=1.5e9, points=401, thru=True, **about):
    """Give the bench a calibration of this fake, as a guide would have made it."""
    world, freqs = fake.world, rf.grid(start, stop, points)
    was, raw = world.on, {}
    for step in ("open", "short", "load", "thru") if thru else ("open", "short", "load"):
        world.on = step
        got = [fake.measure(f) for f in freqs]
        if step == "thru":
            raw["thru"], raw["thru_s11"] = [g[1] for g in got], [g[0] for g in got]
        else:
            raw[step] = [g[0] for g in got]
    world.on = was
    more = {"id": "c" * 12, "name": "All of it", "model": bench.session("vna").inst.model, "breaks": bench.session("vna").inst.breaks, **about}
    c = cal.Calibration(freqs, raw, **more)
    bench.cals[c.id] = c
    return c
