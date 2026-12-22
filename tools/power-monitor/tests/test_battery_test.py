"""Electronic loads and battery tests: both kinds of DL24, and every way a test has to end with the load off."""

import json
import struct
import time

import pytest
from fastapi.testclient import TestClient

from benchkit import gate
from power_monitor import drivers
from power_monitor.app import create_app
from power_monitor.channels import check
from power_monitor.discharge import LEASE, SILENT, check_test
from power_monitor.drivers import eload
from power_monitor.pretend import Cell, FakeDl24Serial, FakeDl24Usb, FakeSerial
from power_monitor.settings import SettingsError

SPEC = {"name": "18650 number 3", "current": 1.0, "cutoff": 3.0, "capacity": 2.45, "pack": "liion|3.7 V"}


def serial(load, **cfg):
    return eload.SerialLoad(check({"type": "eload", "id": "load", "model": "dl24-serial", "port": "/dev/ttyUSB0", **cfg}), drivers.Context({}, serial_factory=lambda p, b, t: FakeSerial(load, b)))


def usb(load, **cfg):
    return eload.HidLoad(check({"type": "eload", "id": "load", "model": "dl24-usb", **cfg}), drivers.Context({}, hid_factory=lambda *a: load))


@pytest.fixture(params=["serial", "usb"])
def pair(request):
    """A load of each kind with its driver, read by its thread."""
    load = (FakeDl24Serial if request.param == "serial" else FakeDl24Usb)(Cell(speed=1.0))
    d = (serial if request.param == "serial" else usb)(load)
    d.period = 0.05
    yield load, d
    d.close_sync()


# The loads ------------------------------------------------------------------------------------------------

def test_both_kinds_read_and_switch(pair):
    load, d = pair
    rd = d.read_sync()
    assert rd.values["voltage"]["value"] == pytest.approx(4.18, abs=0.01) and rd.values["output"]["text"] == "Off"
    d.set_up(1.23, 3.05, 95)
    assert not load.on and load.set == pytest.approx(1.23) and load.cutoff == pytest.approx(3.05) and load.limit == pytest.approx(95)
    d.on()
    time.sleep(0.5)
    now = d.read_sync().values
    assert load.on and now["current"]["value"] == pytest.approx(1.23, abs=0.01) and now["output"]["text"] == "On" and now["voltage"]["value"] < 4.15
    assert d.off() is True and not load.on


def test_the_serial_kinds_own_reports_do_not_spoil_an_answer():
    load = FakeDl24Serial(Cell(speed=1.0))
    d = serial(load)
    port = d.connect()
    for _ in range(12):                                    # a report with 6F and CA in it before every answer
        load.report_at = 0
        got = d.measure(port)
        assert got and got["v"] == pytest.approx(4.18, abs=0.01)
    report = load.report()
    assert len(report) == 36 and (sum(report[2:35]) & 0xFF) ^ 0x44 == report[35]


def test_the_serial_kinds_frames_are_the_documented_ones():
    load = FakeDl24Serial(Cell(speed=1.0))
    d = serial(load)
    port = d.connect()
    d._set_up(port, 1.23, 3.21, 60)
    assert bytes.fromhex("b1b2020117b6") in load.heard and bytes.fromhex("b1b2030315b6") in load.heard     # 1.23 A is 01 17, as its document has it
    assert bytes.fromhex("b1b2040e10b6") in load.heard and bytes.fromhex("b1b2050000b6") in load.heard     # 3600 seconds; counters to zero
    d._switch(port, True)
    assert load.heard[-1] == bytes.fromhex("b1b2010100b6")


def test_the_usb_kinds_frames_are_the_documented_ones():
    load = FakeDl24Usb(Cell(speed=1.0))
    load.mode = 2                                             # left in constant resistance
    d = usb(load)
    d._set_up(load, 3.0, 2.8, 90)
    assert b"\x55\x05\x01\x21\x40\x40\x00\x00\xee\xff" in load.written and b"\x55\x05\x01\x47" + bytes(4) + b"\xee\xff" in load.written
    assert (load.mode, load.hours, load.minutes) == (0, 1, 30)
    d._switch(load, True)
    time.sleep(0.4)
    d.measure(load)
    assert load.on                                             # the change of mode had its moment before it was switched on


def test_a_load_that_does_not_take_its_settings_is_not_started():
    load = FakeDl24Usb(Cell(speed=1.0))
    load.refuses = True
    with pytest.raises(eload.LoadError, match="did not take"):
        usb(load)._set_up(load, 1.0, 3.0, 60)
    deaf = FakeDl24Serial(Cell(speed=1.0))
    d = serial(deaf)
    port = d.connect()
    deaf.deaf = True
    with pytest.raises(eload.LoadError):
        d._set_up(port, 1.0, 3.0, 60)


def test_what_it_can_take():
    assert [eload.most_watts(v) for v in (3.7, 35.9, 48, 120)] == [150, 150, 60, 45]
    assert check({"type": "eload", "id": "x", "port": "/dev/ttyUSB0"})["max_current"] == 10.0


# What a test may be -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("change,says", [({"name": ""}, "a name"), ({"current": 12}, "10.00 A at most"), ({"current": float("nan")}, "is a number"), ({"cutoff": None}, "is needed"),
                                         ({"cutoff": 0.1}, "from 0.5"), ({"minutes": 2000}, "from 1"), ({"current": True}, "is a number")])
def test_a_test_is_checked(change, says):
    with pytest.raises(SettingsError, match=says):
        check_test({**SPEC, **change}, {"amps": 10.0, "watts": 100.0})


def test_a_time_limit_comes_from_the_label():
    assert check_test(SPEC, {"amps": 10, "watts": 100})["minutes"] == 221                      # half again as long as 2.45 Ah at 1 A
    assert check_test({**SPEC, "capacity": None}, {"amps": 10, "watts": 100})["minutes"] == 1080


# A test from start to end --------------------------------------------------------------------------------------

class Bench:
    """The app with a load on it, and time for the lease that moves when it is told."""

    def __init__(self, tmp_path, load, model="dl24-usb"):
        self.load, self.model, self.folder = load, model, tmp_path / "state"
        self.boot()

    def boot(self):
        ctx = drivers.Context({}, serial_factory=lambda p, b, t: FakeSerial(self.load, b), hid_factory=lambda *a: self.load)
        self.app = create_app(self.folder, ctx=ctx, start=False)
        self.app.state.finder.browse = lambda types: []
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.s = self.app.state
        if not self.s.poller.channels:
            cfg = {"type": "eload", "model": self.model, **({"port": "/dev/ttyUSB0"} if self.model == "dl24-serial" else {})}
            assert self.client.post("/api/sources", json={"title": "Load", "config": cfg}).status_code == 200
        self.driver.period = 0.03
        self.s.poller.poll_now("load")
        self.skip = 0.0
        self.s.discharge.mono = lambda: time.monotonic() + self.skip

    def pass_time(self, seconds):
        """Time goes by, with the load answering all the while."""
        self.skip += seconds
        for job in self.s.discharge.jobs.values():
            job["_heard"] = time.monotonic() + self.skip

    @property
    def driver(self):
        return self.s.poller.run("load").driver

    def post(self, path, data=None):
        return self.client.post(path, json=data or {})

    def start(self, spec=SPEC):
        got = self.post("/api/loads/load/prepare", {"test": spec})
        assert got.status_code == 200, got.text
        r = self.post("/api/loads/load/start", {"test": got.json()["spec"], "token": got.json()["token"]})
        assert r.status_code == 200, r.text
        return got.json()

    def go(self, seconds, until=None):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            time.sleep(0.05)
            self.s.discharge.tick()
            if until and until():
                return True
        return False

    @property
    def job(self):
        return self.client.get("/api/loads/load").json()["job"]

    def close(self):
        self.client.__exit__(None, None, None)


@pytest.fixture
def writes(etc):
    (etc / "power-monitor.allow-writes").write_text("{}")
    return etc / "power-monitor.allow-writes"


@pytest.fixture
def bench(request, tmp_path, writes):
    """The app with a load: the USB kind, or the one the test asks for."""
    model = getattr(request, "param", "dl24-usb")
    load = (FakeDl24Usb if model == "dl24-usb" else FakeDl24Serial)(Cell(ah=0.0005, ohms=0.055, speed=1.0))      # empty in two seconds
    b = Bench(tmp_path, load, model)
    yield b
    b.close()


both = pytest.mark.parametrize("bench", ["dl24-usb", "dl24-serial"], indirect=True)


@both
def test_a_battery_is_emptied_to_its_cut_off_and_no_further(bench):
    bench.load.obeys_cutoff = False                                       # as the USB kind: only this tool ends it
    bench.start({**SPEC, "capacity": None, "minutes": 5})
    assert bench.load.on and bench.job["state"] == "running"
    assert bench.go(20, lambda: bench.job["state"] == "done")
    job = bench.job
    assert not bench.load.on and "Down to 3" in job["why"]
    assert job["ah"] == pytest.approx(bench.load.mah / 1000, rel=0.1) and job["rest"] == pytest.approx(4.18, abs=0.01)
    tests = bench.client.get("/api/battery-tests").json()["tests"]
    assert tests[0]["empty"] is True and len(tests) == 1 and tests[0]["name"] == "18650 number 3" and 0.05 < tests[0]["ohms"] < 1
    full = bench.client.get(f"/api/battery-tests/{tests[0]['id']}").json()
    assert full["before"] is None and len(full["test"]["curve"]) >= 2 and not (bench.folder / "battery-tests/running.json").exists()


def test_the_second_test_of_a_battery_is_put_beside_the_first(bench):
    bench.load.put_in(Cell(ah=2.45, speed=1.0))
    for seconds, empty in ((0.8, True), (0.5, False), (0.3, True)):
        time.sleep(0.1)
        bench.start()
        bench.go(seconds)
        if empty:                                                # as if it had got there
            bench.s.discharge.jobs["load"]["_low"] = 1.0
            bench.driver.now["v"] = 2.9
            bench.s.discharge._halt("load", "Down to 3.00 V.", True, True)
        else:
            assert bench.post("/api/loads/load/stop", {"finish": True}).json()["job"]["state"] == "done"
    tests = bench.client.get("/api/battery-tests").json()["tests"]
    assert [t["empty"] for t in tests] == [True, False, True]
    tests.pop(1)                                                  # one that was ended early says nothing about the battery
    got = bench.client.get(f"/api/battery-tests/{tests[0]['id']}").json()
    assert got["before"]["id"] == tests[1]["id"] and got["test"]["ah"] < got["before"]["ah"]
    undo = bench.post(f"/api/battery-tests/{tests[1]['id']}/remove").json()["undo"]
    assert bench.client.get(f"/api/battery-tests/{tests[0]['id']}").json()["before"] is None
    assert bench.post("/api/battery-tests/restore", {"test": undo}).status_code == 200
    assert len(bench.client.get("/api/battery-tests").json()["tests"]) == 3
    for bad in ({}, {"test": {**undo, "id": "../../x"}}, {"test": {**undo, "curve": "x"}}, {"test": {**undo, "why": "x" * 300_000}}):
        assert bench.post("/api/battery-tests/restore", bad).status_code == 400
    assert bench.client.get("/api/battery-tests/running").status_code == 400


def big(bench):
    bench.load.put_in(Cell(ah=2.45, speed=1.0))


def paused(bench, why):
    job = bench.job
    assert not bench.load.on, "the load is still on"
    assert job["state"] == "paused" and why in job["why"], job["why"]


@both
def test_the_load_goes_off_when_the_screen_goes_away(bench):
    big(bench)
    bench.start()
    bench.go(0.5)
    bench.pass_time(LEASE - 5)
    assert bench.post("/api/loads/load/here").status_code == 200            # a page is still there
    bench.go(0.3)
    bench.pass_time(LEASE - 10)
    bench.go(0.3)
    assert bench.load.on and bench.job["state"] == "running"
    bench.pass_time(16)                                               # and now it is not
    bench.go(0.3)
    paused(bench, "This screen was left")
    # It goes on from where it was, after another confirmation.
    ah = bench.job["ah"]
    assert ah > 0 and bench.post("/api/loads/load/start", {"resume": True, "token": "x"}).status_code == 409
    token = bench.post("/api/loads/load/prepare", {"resume": True}).json()["token"]
    assert bench.post("/api/loads/load/start", {"resume": True, "token": token}).status_code == 200
    bench.go(0.6)
    assert bench.load.on and bench.job["ah"] > ah and bench.job["pauses"] == 1


def test_reading_the_state_does_not_keep_a_test_alive(bench):
    big(bench)
    bench.start()
    bench.pass_time(LEASE + 1)
    for path in ("/api/now", "/api/summary", "/api/loads/load", "/api/battery-tests"):       # the launcher and scripts ask these too
        bench.client.get(path)
    bench.go(0.3)
    paused(bench, "This screen was left")


@both
def test_the_load_goes_off_when_the_tool_stops(bench):
    big(bench)
    bench.start()
    bench.go(0.4)
    bench.client.__exit__(None, None, None)
    assert not bench.load.on
    bench.boot()
    paused(bench, "The tool was stopped")


@both
def test_the_load_goes_off_after_a_crash(bench):
    """Killed without a word, the load goes on. The next start switches it off first."""
    big(bench)
    bench.start()
    bench.go(0.4)
    saved = (bench.folder / "battery-tests/running.json").read_bytes()
    bench.client.__exit__(None, None, None)
    (bench.folder / "battery-tests/running.json").write_bytes(saved)          # as it was, and the load as well
    bench.load.switch(True)
    if bench.model == "dl24-usb":
        bench.load.closed = False
    bench.boot()
    assert bench.s.discharge.active
    bench.go(3, lambda: not bench.load.on)
    paused(bench, "The tool was restarted")
    bench.go(2, lambda: not bench.s.discharge.owed)
    assert bench.job["may_go_on"]


@both
def test_the_load_goes_off_when_writes_do(bench, writes):
    """Ending a test that writes allowed is not a new write: a battery must not be left on a load."""
    big(bench)
    bench.start()
    bench.go(0.3)
    writes.unlink()
    bench.go(0.4)
    paused(bench, "Writes were switched off")
    assert bench.post("/api/loads/load/prepare", {"resume": True}).status_code == 403
    assert bench.post("/api/loads/load/prepare", {"test": SPEC}).status_code == 403


def test_the_time_limit_ends_it(bench):
    big(bench)
    bench.start({**SPEC, "minutes": 1})
    bench.go(0.3)
    bench.s.discharge.jobs["load"]["seconds"] = 60.0
    bench.go(0.4)
    assert bench.job["state"] == "done" and "time limit" in bench.job["why"] and bench.job["empty"] is False and not bench.load.on


def test_a_load_that_draws_something_else_is_stopped(bench):
    big(bench)
    bench.start()
    bench.load.draws = 0.3                                                   # in another mode, or the battery cannot
    bench.go(0.4)
    bench.pass_time(5)
    bench.go(0.3)
    bench.pass_time(9)
    bench.go(0.4)
    paused(bench, "constant current")


def test_a_hot_load_is_stopped(tmp_path, writes):
    b = Bench(tmp_path, FakeDl24Usb(Cell(speed=1.0)))
    b.start()
    b.load.temp = 91.0
    b.go(0.5)
    paused(b, "91 \u00b0C")
    b.close()


def test_a_load_that_stops_answering_raises_an_alarm_until_it_is_off(tmp_path, writes):
    load = FakeDl24Serial(Cell(speed=1.0))
    b = Bench(tmp_path, load, "dl24-serial")
    b.start()
    b.go(0.4)
    load.deaf = True
    b.skip = SILENT + 5
    b.go(4.0, lambda: b.job["state"] != "running")
    assert b.job["state"] == "paused" and "stopped answering" in b.job["why"] and load.on and not b.job["may_go_on"]
    b.s.discharge.owed["load"] -= 10
    b.skip += 5
    b.s.discharge.tick()
    alerts = b.client.get("/api/summary").json()["alerts"]
    assert any("may still be on" in a["title"] and "Take the battery off" in a["text"] and a["tone"] == "bad" for a in alerts)
    load.deaf = False
    b.skip += 5
    b.go(4, lambda: not b.s.discharge.owed)
    assert not load.on and not [a for a in b.client.get("/api/summary").json()["alerts"] if "may still" in a["title"]]
    b.s.discharge.owed["load"] = time.time() - 5
    assert b.s.discharge.busy("load")
    b.s.discharge.owed["load"] = time.time() - 90                                                 # gone for good: its source may be removed
    assert not b.s.discharge.busy("load")
    b.close()


def test_what_it_refuses_to_start(bench, writes):
    big(bench)
    def says(spec, **more):
        r = bench.post("/api/loads/load/prepare", {"test": {**SPEC, **spec}, **more})
        return r.status_code, r.json()["detail"]
    assert "under the cut-off" in says({"cutoff": 4.3})[1]
    bench.load.cell.CURVE = ((0.0, 47.0), (1.0, 48.0))
    time.sleep(0.2)
    assert "too much for a 3.7 V Li-ion" in says({})[1]
    code, text = says({"pack": "", "current": 2.0, "cutoff": 40})
    assert code == 400 and "this load may take 60.0 W" in text                                       # 96 W at 48 V
    bench.load.cell.CURVE = ((0.0, 0.0), (1.0, 0.0))
    time.sleep(0.2)
    assert "no battery on the load" in says({})[1]
    assert not bench.load.on
    writes.unlink()
    assert says({})[0] == 403


def test_a_confirmation_is_for_one_test_once(bench):
    big(bench)
    got = bench.post("/api/loads/load/prepare", {"test": SPEC}).json()
    other = {**got["spec"], "current": 5.0}
    assert bench.post("/api/loads/load/start", {"test": other, "token": got["token"]}).status_code == 409 and not bench.load.on
    bench.start()
    assert bench.post("/api/loads/load/prepare", {"test": SPEC}).status_code == 400                     # one at a time


def test_a_source_with_a_test_on_it_is_left_alone(bench):
    big(bench)
    bench.start()
    for path, data in (("/api/sources/load/remove", {}), ("/api/sources/load/set", {"enabled": False}), ("/api/sources/load/set", {"title": "Other"}), ("/api/channels/load/delete", {})):
        r = bench.post(path, data)
        assert r.status_code == 400 and "battery test is running" in r.json()["detail"], path
    assert bench.post("/api/sources/try", {"config": {"type": "eload", "model": "dl24-usb"}, "replaces": "load"}).status_code == 409
    assert bench.load.on
    assert bench.post("/api/loads/load/stop", {"finish": False}).status_code == 200
    assert not bench.load.on and bench.job["state"] == "paused"
    assert bench.post("/api/sources/load/set", {"title": "Other"}).status_code == 200


def test_another_sites_page_and_a_stray_get_can_do_nothing(bench):
    for path in ("/api/loads/load/start", "/api/loads/load/stop", "/api/loads/load/here", "/api/usb/x/cable", "/api/meters/x/function", "/api/results/cables/remove", "/api/pretend/x", "/api/battery-tests/restore"):
        assert bench.client.post(path, json={}, headers={"origin": "http://evil.example.com"}).status_code == 403, path
        assert bench.client.get(path).status_code in (404, 405, 400), path


def test_a_damaged_state_file_starts_nothing(tmp_path, writes):
    folder = tmp_path / "state/battery-tests"
    folder.mkdir(parents=True)
    for text in ("{", "[]", json.dumps({"jobs": {"load": {"state": "running"}}}), json.dumps({"jobs": [1]})):
        (folder / "running.json").write_text(text)
        b = Bench(tmp_path, FakeDl24Usb(Cell(speed=1.0)))
        assert b.job is None and not b.load.on
        b.close()
    assert gate.writes_state("power-monitor")["on"] and struct.calcsize("<14I") == 56
