"""The USB and Meter pages through their API, plugging things in, and the demo. The gear is pretend, the drivers are not."""

import json
import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from power_monitor import drivers, find, gear
from power_monitor.app import create_app
from power_monitor.pretend import FakeFnirsi, FakeSerial, FakeXdm
from test_hid import plug

STATIC = Path(__file__).parent.parent / "power_monitor" / "static"


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


class App:
    def __init__(self, folder, tester=None, meter=None):
        self.folder, self.tester, self.meter = folder, tester or FakeFnirsi(), meter or FakeXdm()
        self.boot()

    def boot(self):
        ctx = drivers.Context({}, serial_factory=lambda p, b, t: FakeSerial(self.meter, b), hid_factory=lambda *a: self.tester)
        app = create_app(self.folder, ctx=ctx, start=False)
        self.s = app.state
        self.s.finder.browse = lambda types: []
        self.s.finder.dev, self.s.finder.sys = self.folder / "dev", self.folder / "sys"
        self.client = TestClient(app)
        self.client.__enter__()

    def close(self):
        self.client.__exit__(None, None, None)

    def add(self, title, **config):
        cid = ok(self.client.post("/api/sources", json={"title": title, "config": config}))["channel"]["id"]
        self.s.poller.poll_now(cid)
        return cid

    def post(self, path, **data):
        return self.client.post(path, json=data)

    def go(self, seconds, until=None):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            time.sleep(0.05)
            self.s.usb.tick()
            self.s.meters.tick()
            if until and until():
                return True
        return False


@pytest.fixture
def app(tmp_path):
    a = App(tmp_path / "state")
    yield a
    a.close()


# USB ------------------------------------------------------------------------------------------------------

def test_a_cable_from_start_to_the_list(app):
    app.tester.circuit.pick("idle")
    cid = app.add("Tester", type="usbtester", model="fnb58")
    app.go(0.6)
    step = lambda do, **more: app.post(f"/api/usb/{cid}/cable", do=do, **more)  # noqa: E731
    assert step("take").status_code == 400
    assert ok(step("start"))["cable"]["step"] == "bare"
    assert "Too little is drawn" in step("take").json()["detail"] or "not still" in step("take").json()["detail"]
    app.tester.circuit.pick("bare")
    assert app.go(5, lambda: ok(app.client.get(f"/api/usb/{cid}"))["cable"]["enough"])
    assert ok(step("take"))["cable"]["step"] == "swap"
    app.go(1.8)
    assert "same as without the cable" in step("take").json()["detail"]                    # pressed before the cable was in
    app.tester.circuit.pick("empty")
    app.go(0.5)
    app.tester.circuit.pick("thin")
    assert app.go(5, lambda: ok(app.client.get(f"/api/usb/{cid}"))["cable"]["step"] == "done")      # it noticed by itself
    got = ok(app.client.get(f"/api/usb/{cid}"))["cable"]["result"]
    assert got["milliohms"] == pytest.approx(290, abs=8) and got["verdict"] == "Fine for 2 A, not for 3 A"
    assert step("keep", name="<b>").status_code == 400
    ok(step("keep", name="Old black one"))
    kept = ok(app.client.get("/api/usb"))["results"]["cables"]
    assert [c["name"] for c in kept] == ["Old black one"]
    assert ok(step("again"))["cable"]["step"] == "swap"
    undo = ok(app.post("/api/results/cables/remove", id=kept[0]["id"]))["undo"]
    assert ok(app.client.get("/api/usb"))["results"]["cables"] == [] and app.post("/api/results/cables/remove", id=kept[0]["id"]).status_code == 400
    ok(app.post("/api/results/cables/restore", item=undo))
    again = ok(app.client.get("/api/usb"))["results"]["cables"][0]
    assert again["name"] == "Old black one" and again["at"] == kept[0]["at"]
    ok(app.post("/api/results/cables/rename", id=again["id"], name="Bin it"))
    assert json.loads((app.folder / "gear.json").read_text())["cables"][0]["name"] == "Bin it"


@pytest.mark.parametrize("item", [None, {"name": "x", "deep": {"a": 1}}, {"name": "<script>"}, {"name": "x", "text": "y" * 400}, {f"k{i}": 1 for i in range(40)}])
def test_what_is_put_back_is_checked(app, item):
    assert app.post("/api/results/cables/restore", item=item).status_code == 400
    assert app.post("/api/results/secrets/restore", item={"name": "x"}).status_code == 404


def test_a_count_goes_on_after_a_restart(tmp_path):
    a = App(tmp_path / "state")
    a.tester.circuit.pick("bare")
    cid = a.add("Tester", type="usbtester", model="fnb58")
    assert a.post(f"/api/usb/{cid}/count", do="start", kind="charge", name="").status_code == 400
    assert a.post(f"/api/usb/{cid}/count", do="start", kind="bank", name="Bank", label=5).status_code == 400
    ok(a.post(f"/api/usb/{cid}/count", do="start", kind="charge", name="Phone"))
    assert a.go(5, lambda: ok(a.client.get(f"/api/usb/{cid}"))["count"]["seconds"] > 2)
    assert a.s.shelf.of("counting")[cid]["name"] == "Phone"
    a.s.usb.watches[cid].saved = 0
    a.go(0.3)
    was = a.s.shelf.of("counting")[cid]
    a.close()
    a.boot()
    a.s.poller.poll_now(cid)
    a.go(1.5)
    now = ok(a.client.get(f"/api/usb/{cid}"))["count"]
    assert now["state"] == "running" and now["wh"] > was["wh"] > 0
    got = ok(a.post(f"/api/usb/{cid}/count", do="stop"))["count"]
    assert got["why"] == "Stopped here." and a.s.shelf.of("counting") == {}
    a.close()


def test_chargers_are_kept_with_what_they_showed(app):
    app.tester.circuit.pick("empty")
    cid = app.add("Tester", type="usbtester", model="fnb58")
    app.go(0.3)
    assert "Plug a charger in" in app.post(f"/api/usb/{cid}/charger", name="A").json()["detail"]
    app.tester.circuit.pick("phone")
    app.go(2.2)
    got = ok(app.post(f"/api/usb/{cid}/charger", name="White 20 W"))["charger"]
    assert got["watts"] > 17 and 9 in got["levels"] and got["kind"].startswith("USB Power Delivery")


def test_the_live_chart_has_every_sample_and_thins_a_long_one(app):
    cid = app.add("Tester", type="usbtester", model="fnb58")
    app.go(1.2)
    d = ok(app.client.get(f"/api/usb/{cid}/scope", params={"seconds": 1}))
    assert d["every"] and 90 <= len(d["x"]) <= 105 and len(d["volts"]) == len(d["amps"]) == len(d["x"])
    ring = app.s.usb.driver(cid).ring
    now = time.time()
    ring.clear()
    for i in range(60000):
        ring.add(now - 600 + i / 100, (5.0, 1.0, 0, 0))
    app.s.usb.driver(cid).close_sync()
    began = time.monotonic()
    d = ok(app.client.get(f"/api/usb/{cid}/scope", params={"seconds": 600}))
    assert not d["every"] and len(d["x"]) <= 1000 and time.monotonic() - began < 2
    assert app.client.get(f"/api/usb/{cid}/scope", params={"from": 5, "to": 1}).status_code == 400
    text = app.client.get(f"/api/usb/{cid}/scope.csv").text.splitlines()
    assert text[0].startswith("time_utc,volts") and len(text) > 59000


def test_a_hundred_samples_a_second_do_not_fill_the_log(app):
    app.tester.circuit.pick("empty")
    cid = app.add("Tester", type="usbtester", model="fnb58")
    for _ in range(8):
        time.sleep(0.06)
        app.s.poller.poll_now(cid)
    counts = {s: len(app.s.log.samples([s], 0)[s]) for s in app.s.log.series()}
    assert counts[f"{cid}.voltage"] == 1 and sum(counts.values()) < 12                   # nothing moved, so it is written once


# A meter -----------------------------------------------------------------------------------------------------

def test_limits_zero_and_sorting_on_the_page(app, etc):
    cid = app.add("Bench Meter", type="dmm", model="owon-xdm", port="/dev/ttyUSB0")
    app.s.usb  # noqa: B018
    v = ok(app.client.get(f"/api/meters/{cid}"))
    assert v["title"] == "DC Voltage" and v["digits"][1] == "V" and v["can_set"] and v["allowed"] is False
    assert app.post(f"/api/meters/{cid}/function", function="ohm").status_code == 403 and app.meter.func == "dcv"      # only with writes on
    v = ok(app.post(f"/api/meters/{cid}", limits={"lo": 11, "hi": 13}))
    assert v["side"] == "ok" and v["limits"] == {"lo": 11, "hi": 13}
    assert ok(app.post(f"/api/meters/{cid}", limits={"lo": 13, "hi": None}))["side"] == "low"
    v = ok(app.post(f"/api/meters/{cid}", zero=True, limits=None))
    assert abs(v["value"]) < 0.1 and v["zero"][1] == "V" and v["limits"] is None
    for bad in ({"limits": {"lo": 5, "hi": 1}}, {"sort": {}}, {"limits": "x"}, {"sort": {"lo": "a"}}):
        assert app.post(f"/api/meters/{cid}", **bad).status_code == 400, bad
    (etc / "power-monitor.allow-writes").write_text("{}")
    ok(app.post(f"/api/meters/{cid}/function", function="ohm"))
    assert app.post(f"/api/meters/{cid}/function", function="*RST").status_code == 400 and app.meter.func == "ohm" and not app.meter.locked
    assert app.go(8, lambda: ok(app.client.get(f"/api/meters/{cid}"))["function"] == "ohm")
    v = ok(app.client.get(f"/api/meters/{cid}"))
    assert v["zero"] is None and v["limits"] is None                                        # they were for volts
    ok(app.post(f"/api/meters/{cid}", sort={"lo": 990, "hi": 1010}))
    assert app.go(12, lambda: (ok(app.client.get(f"/api/meters/{cid}"))["sort"] or {}).get("last"))
    part = ok(app.client.get(f"/api/meters/{cid}"))["sort"]
    assert part["good"] + part["bad"] == 1 and part["last"]["ok"] == (990 <= part["last"]["value"] <= 1010)
    assert len(ok(app.client.get(f"/api/meters/{cid}", params={"trace": 60}))["trace"]["x"]) > 3


def test_a_multimeters_reading_is_a_source_like_the_others(app):
    cid = app.add("Bench Meter", type="dmm", model="owon-xdm", port="/dev/ttyUSB0")
    card = next(c for c in ok(app.client.get("/api/now"))["channels"] if c["id"] == cid)
    assert card["main"] == "voltage" and card["state"]["says"] == "Set to DC Voltage." and not card["counted"]
    ok(app.post("/api/alarms/one", series=f"{cid}.voltage", max=10))
    app.s.poller.poll_now(cid)
    assert ok(app.client.get("/api/alarms/list"))["active"][0]["title"].endswith("is over 10 V")
    assert f"{cid}.voltage" in app.s.log.series()


# Plugged in ---------------------------------------------------------------------------------------------------------

def test_what_is_plugged_in_shows_by_itself(app):
    sys, dev = app.folder / "sys", app.folder / "dev"
    ok(app.client.post("/api/find", json={}))
    assert app.go(5, lambda: not ok(app.client.get("/api/find"))["looking"])
    assert ok(app.client.get("/api/find"))["groups"]["gear"]["items"] == []
    plug(sys, dev, 0, 0x2E3C, 0x5558, "FNIRSI FNB-58", "A1")
    items = ok(app.client.get("/api/find"))["groups"]["gear"]["items"]                          # the page is open already
    assert [i["title"] for i in items] == ["FNIRSI FNB58"] and not items[0]["used"]
    app.s.finder.gear_at = 0
    assert ok(app.client.get("/api/now"))["plugged"][0]["title"] == "FNIRSI FNB58"               # and the first page offers it
    app.add("My tester", **items[0]["config"])
    app.s.finder.gear_at = 0
    assert ok(app.client.get("/api/now"))["plugged"] == [] and ok(app.client.get("/api/find"))["groups"]["gear"]["items"][0]["used"] == "My tester"


def test_a_tester_pulled_out_is_looked_for_every_few_seconds(app):
    cid = app.add("Tester", type="usbtester", model="fnb58")
    run = app.s.poller.run(cid)
    assert run.driver.retry == 5.0
    app.tester.unplugged = True
    app.go(0.3)
    card = lambda: next(c for c in ok(app.client.get("/api/now"))["channels"] if c["id"] == cid)["state"]  # noqa: E731
    app.s.poller.poll_now(cid)
    assert card()["says"].startswith("The USB tester was unplugged.") and "by itself" in card()["todo"]
    app.tester.unplugged, app.tester.started, app.tester.said = False, False, []
    app.s.poller.poll_now(cid)
    assert run.status == "ok"


# Tries on a serial adapter ----------------------------------------------------------------------------------------------

def test_tries_tells_a_meter_from_a_supply_and_hears_a_load():
    from power_monitor.pretend import Cell, FakeDl24Serial
    for device, want in ((FakeXdm(), "owon-xdm"), (FakeDl24Serial(Cell(speed=1.0)), "dl24-serial")):
        tries = find.Tries(drivers.Context({}, serial_factory=lambda p, b, t, d=device: FakeSerial(d, b)))
        tries.start("/dev/ttyUSB0")
        end = time.monotonic() + 15
        while tries.job["state"] == "trying" and time.monotonic() < end:
            time.sleep(0.05)
        assert [f["config"]["model"] for f in tries.job["found"]] == [want], tries.job


# The demo and the words ----------------------------------------------------------------------------------------------------

def test_the_demo_runs_the_real_drivers(app):
    ok(app.post("/api/demo", on=True))
    for cid in ("demo-usb", "demo-meter", "demo-cell"):
        app.s.poller.poll_now(cid)
    assert ok(app.client.get("/api/usb/demo-usb"))["simulated"] and ok(app.client.get("/api/meters/demo-meter"))["allowed"]
    assert app.post("/api/pretend/demo-usb", scene="thin").status_code == 200 and app.post("/api/pretend/demo-usb", scene="x").status_code == 400
    got = ok(app.post("/api/loads/demo-cell/prepare", test={"name": "Cell", "current": 1, "cutoff": 3.3}))         # no writes switch: nothing real
    ok(app.post("/api/loads/demo-cell/start", test=got["spec"], token=got["token"]))
    ok(app.post("/api/loads/demo-cell/stop", finish=True))
    app.s.discharge.clear("demo-cell")
    ok(app.post("/api/demo", on=False))
    assert app.s.poller.channels == []


def test_a_real_device_cannot_be_pretended(app):
    cid = app.add("Tester", type="usbtester", model="fnb58")
    assert app.post(f"/api/pretend/{cid}", scene="phone").status_code == 400


def test_what_to_get_is_complete():
    assert re.fullmatch(r"[A-Z][a-z]+ 20\d\d", gear.PRICES_FROM)
    for kind, items in gear.GEAR.items():
        assert sum(1 for g in items if g.get("best")) == 1, kind
        for g in items:
            assert g["name"] and g["for"] and g["which"] and (g["price"] or g["name"].startswith("A SCPI"))
            assert not re.search(r"http|www|\.com|affiliate", json.dumps(g))
    notes = (Path(__file__).parent.parent / "tool.toml").read_text()
    assert gear.PRICES_FROM in notes


def test_no_page_leaks_a_dash_or_a_pill():
    for path in [*sorted((STATIC / "panel").glob("*.js")), STATIC / "panel.js", STATIC / "panel.css"]:
        text = path.read_text()
        assert "\u2014" not in text and "999px" not in text, path.name


def test_two_hundred_results_stay_within_bounds(app):
    for i in range(80):
        app.s.shelf.put("cables", {"name": f"Cable {i}", "milliohms": i})
    kept = ok(app.client.get("/api/usb"))["results"]["cables"]
    assert len(kept) == 60 and kept[0]["name"] == "Cable 79" and len({c["id"] for c in kept}) == 60
