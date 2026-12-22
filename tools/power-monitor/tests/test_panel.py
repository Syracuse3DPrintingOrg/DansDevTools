"""The device's screen, through its API: setting sources up by touch, and leaving what is there as it was."""

import json
import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import FakeIna238, FakeSMBus
from power_monitor import drivers, find
from power_monitor.app import create_app

STATIC = Path(__file__).parent.parent / "power_monitor" / "static"
# As the tool before this one wrote it.
OLD = {"format": "power-monitor-channels/1", "channels": [
    {"id": "first-plug", "title": "Test bench", "type": "homeassistant", "enabled": True, "interval": 2.0, "base_url": "http://192.0.2.10:8123",
     "entities": [{"entity_id": "sensor.plug_a_power", "key": "power"}, {"entity_id": "sensor.plug_a_voltage", "key": "voltage"}]},
    {"id": "rail", "title": "12 V rail", "type": "ina2xx", "enabled": True, "interval": 1.0, "chip": "ina238", "bus": 1, "address": 64,
     "shunt_ohms": 0.015, "max_current": 10.0, "adc_range": 0}]}


@pytest.fixture
def chip():
    return FakeIna238(shunt_v=0.0375, bus_v=24.0)     # 2.5 A


def make(state, chip):
    app = create_app(state, ctx=drivers.Context({}, smbus_factory=lambda n: FakeSMBus({0x40: chip})), start=False)
    app.state.finder.browse = lambda types: []
    return app


@pytest.fixture
def client(tmp_path, chip):
    app = make(tmp_path / "state", chip)
    with TestClient(app) as c:
        c.s = app.state
        c.folder = tmp_path / "state"
        yield c


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


RAIL = {"type": "ina2xx", "chip": "ina238", "address": 64}


# What was there before -------------------------------------------------------------------------

def test_old_settings_and_history_go_on(tmp_path, chip):
    state = tmp_path / "state"
    state.mkdir()
    (state / "channels.json").write_text(json.dumps(OLD, indent=2))
    before = (state / "channels.json").read_bytes()
    from benchkit.store import Log
    log, now = Log(state / "power.db"), time.time()
    log.add_samples([(now - 7200 + i * 10, "rail.power", 30.0) for i in range(700)])
    log.add_event("rail", "error", {"error": "[Errno 121] Remote I/O error"}, now - 7300)
    log.close()
    app = make(state, chip)
    with TestClient(app) as c:
        got = ok(c.get("/api/now"))
        assert [(x["id"], x["title"]) for x in got["channels"]] == [("first-plug", "Test bench"), ("rail", "12 V rail")]
        app.state.history.add_up()
        s = ok(c.get("/api/stats", params={"series": "rail.power", "from": now - 86400}))["series"][0]
        assert s["average"] == 30.0 and s["sum"] == pytest.approx(30 * 6990 / 3600, rel=0.02)
        assert "Nothing answers at address 0x40" in ok(c.get("/api/log", params={"group": "source"}))["events"][0]["text"]
        ok(c.post("/api/settings", json={"price": 0.2, "total": {"rail": False}}))
        ok(c.post("/api/battery/rail", json={"battery": {"volts": "voltage", "amps": "current", "empty": 10.5}}))
        assert (state / "channels.json").read_bytes() == before       # nothing of the screen's goes in the channel file
        web = ok(c.get("/api/state"))["channels"][1]["config"]
        ok(c.post("/api/channels", json=web))                         # the web page saves it again as it got it
        assert json.loads((state / "channels.json").read_bytes()) == OLD


# The page --------------------------------------------------------------------------------------------

def test_the_screen_loads_all_its_parts(client):
    page = client.get("/panel").text
    paths = re.findall(r'(?:src|href)="(/static/[^"]+)"', page)
    assert len(paths) > 14 and any("/static/panel/setup.js" in p for p in paths)
    for path in paths:
        assert client.get(path).status_code == 200, path


def test_no_setting_sends_a_person_to_a_computer():
    for script in [*sorted((STATIC / "panel").glob("*.js")), STATIC / "panel.js"]:
        text = script.read_text()
        assert not re.search(r"on a computer|web page to|\u2014", text), script.name


def test_the_tile_and_the_first_page_answer_from_memory(client):
    ok(client.post("/api/sources", json={"title": "Rail", "config": RAIL}))
    client.s.poller.poll_now("rail")
    client.s.log.close()                                              # no database at all
    summary = ok(client.get("/api/summary"))
    assert summary["text"] == "60.0 W" and summary["tone"] == "ok" and summary["alerts"] == []
    assert ok(client.get("/api/now"))["headline"] == {"big": "60.0 W", "text": "Drawn by Rail.", "tone": "ok"}


def test_another_sites_page_can_do_nothing(client):
    for path in ("/api/sources", "/api/sources/try", "/api/demo", "/api/secret", "/api/settings", "/api/find", "/api/find/serial", "/api/alarms/one",
                 "/api/desk/x/timer", "/api/inrush/x", "/api/battery/x"):
        assert client.post(path, json={}, headers={"origin": "http://evil.example.com"}).status_code == 403, path


# Sources ------------------------------------------------------------------------------------------------

def test_try_then_add_then_change(client, chip):
    tried = ok(client.post("/api/sources/try", json={"config": RAIL}))
    assert tried["ok"] and {v["key"]: v["text"] for v in tried["values"]}["power"] == "60.0 W" and client.s.poller.channels == []
    first = ok(client.post("/api/sources", json={"title": "12 V Rail", "config": RAIL}))["channel"]
    second = ok(client.post("/api/sources", json={"title": "12 V rail", "config": {**RAIL, "address": 65}}))["channel"]
    assert (first["id"], second["id"]) == ("12-v-rail", "12-v-rail-2")
    ok(client.post("/api/sources", json={"title": "", "replaces": first["id"], "config": {**RAIL, "shunt_ohms": 0.1, "max_current": 1.6}}))
    got = client.s.poller.channels[0]
    assert (got["id"], got["title"], got["shunt_ohms"]) == ("12-v-rail", "12 V Rail", 0.1)
    assert ok(client.post("/api/sources/12-v-rail/set", json={"title": "Main", "enabled": False}))["channel"]["shunt_ohms"] == 0.1
    assert ok(client.get("/api/now"))["channels"][0]["state"]["chip"] == "Paused"


def test_a_try_that_fails_says_why_and_what_to_do(client):
    got = ok(client.post("/api/sources/try", json={"config": {**RAIL, "address": 0x45}}))
    assert got["ok"] is False and got["text"] == "Nothing answers at address 0x45 on the I2C pins." and got["todo"] and got["fix"] == "edit"
    got = ok(client.post("/api/sources/try", json={"config": {"type": "homeassistant", "base_url": "http://192.0.2.10:8123",
                                                              "entities": [{"entity_id": "sensor.a", "key": "power"}]}}))
    assert got["fix"] == "token"


@pytest.mark.parametrize("config,says", [
    ({"type": "shelly"}, "The address is needed."), ({"type": "shelly", "host": "http://x/"}, "The address is a host name"),
    ({"type": "vedirect", "port": "/etc/passwd"}, "The USB adapter is a serial port"), ({"type": "nope"}, "Type is one of"), (None, "Choose what to read first.")])
def test_what_is_missing_is_said_in_the_screens_own_words(client, config, says):
    r = client.post("/api/sources", json={"title": "X", "config": config})
    assert r.status_code == 400 and r.json()["detail"].startswith(says), r.json()


def test_removing_can_be_undone_whole(client):
    for title in ("One", "Two", "Three"):
        ok(client.post("/api/sources", json={"title": title, "config": RAIL}))
    ok(client.post("/api/alarms/one", json={"series": "two.power", "max": 15, "for": 10}))
    ok(client.post("/api/battery/two", json={"battery": {"volts": "voltage", "amps": "current", "empty": 10.5}}))
    client.s.poller.poll_now("two")
    undo = ok(client.post("/api/sources/two/remove"))["undo"]
    assert [c["id"] for c in client.s.poller.channels] == ["one", "three"] and client.s.poller.alarms.limits == {}
    ok(client.post("/api/sources/restore", json=undo))
    assert [c["id"] for c in client.s.poller.channels] == ["one", "two", "three"]
    assert client.s.poller.alarms.limits == {"two.power": {"max": 15.0, "for": 10.0}} and "two" in client.s.settings.battery
    assert ok(client.get("/api/stats", params={"series": "two.power"}))["series"][0]["n"] == 1        # its history never left
    assert client.post("/api/sources/restore", json=undo).status_code == 409


def test_a_new_source_does_not_take_over_an_old_ones_history(client):
    ok(client.post("/api/sources", json={"title": "Rail", "config": RAIL}))
    client.s.poller.poll_now("rail")
    ok(client.post("/api/sources/rail/remove"))
    assert ok(client.post("/api/sources", json={"title": "Rail", "config": RAIL}))["channel"]["id"] == "rail-2"


def test_editing_lets_go_of_the_port_it_is_trying(tmp_path):
    held = []

    class Port:
        def __init__(self):
            assert not held, "opened twice"
            held.append(self)
            self.in_waiting = 0

        def read(self, n):
            return b""

        def write(self, data):
            pass

        def close(self):
            held.remove(self)

    app = create_app(tmp_path / "s", ctx=drivers.Context({}, serial_factory=lambda p, b, t: Port()), start=False)
    with TestClient(app) as c:
        cfg = {"type": "scpi", "model": "korad-ka3005p", "port": "/dev/ttyUSB0"}
        ok(c.post("/api/sources", json={"title": "PSU", "config": cfg}))
        app.state.poller.run("psu").driver.line.open()
        got = ok(c.post("/api/sources/try", json={"config": cfg, "replaces": "psu"}))
        assert got["ok"] is False and got["text"] == "The device on the USB adapter does not answer." and held == []


# Passwords ----------------------------------------------------------------------------------------------------

def test_a_token_goes_in_and_never_comes_out(client, etc):
    assert ok(client.get("/api/sources/options"))["secrets"]["ha-token"] == ""
    (etc / "power-monitor.ha-token").write_text("from-ddt\n")
    assert ok(client.get("/api/settings"))["secrets"]["ha-token"] == "device"
    home = {"type": "homeassistant", "base_url": "http://192.0.2.10:8123"}
    r = ok(client.post("/api/secret", json={"name": "ha-token", "value": "typed-here", "config": home}))
    assert r["secrets"]["ha-token"] == "screen" and r["address"] == "http://192.0.2.10:8123"
    assert client.s.vault.get("ha-token", r["address"]) == "typed-here"
    assert (client.folder / "secrets.json").stat().st_mode & 0o777 == 0o600
    for path in ("/api/settings", "/api/sources/options", "/api/state", "/api/now", "/api/meta"):
        body = client.get(path).text
        assert "typed-here" not in body and "from-ddt" not in body
    ok(client.post("/api/secret", json={"name": "ha-token", "value": "", "config": home}))
    assert client.s.vault.get("ha-token", r["address"]) == ""
    for bad in ({"name": "../x", "value": "a", "config": home}, {"name": "plug-password", "value": "a", "config": home}, {"name": "ha-token", "value": "a\nb", "config": home},
                {"name": "ha-token", "value": 5, "config": home}, {"name": "ha-token", "value": "a"}, {"name": "ha-token", "value": "a", "config": {"type": "homeassistant"}},
                {"name": "ha-token", "value": "a", "config": "x"}, {"name": "ha-token", "value": "a", "config": {"type": "ina2xx"}}):
        assert client.post("/api/secret", json=bad).status_code == 400, bad
    assert client.post("/api/secret", json={"name": "ha-token", "value": "a", "channel": "nope"}).status_code == 404


# Alarms and settings ---------------------------------------------------------------------------------------------

def test_one_alarm_at_a_time(client):
    ok(client.post("/api/sources", json={"title": "Rail", "config": RAIL}))
    ok(client.post("/api/alarms/one", json={"series": "rail.power", "max": 15}))
    ok(client.post("/api/alarms/one", json={"series": "rail.voltage", "min": 20, "max": 30, "for": 60}))
    client.s.poller.poll_now("rail")
    got = ok(client.get("/api/alarms/list"))
    assert [a["title"] for a in got["active"]] == ["Rail is over 15 W"] and len(got["limits"]) == 2
    ok(client.post("/api/alarms/one", json={"series": "rail.power"}))
    assert list(client.s.poller.alarms.limits) == ["rail.voltage"] and client.s.poller.alarms.active == {}
    r = client.post("/api/alarms/one", json={"series": "rail.power", "min": 5, "max": 1})
    assert r.status_code == 400 and r.json()["detail"] == "The low limit has to be under the high one."
    for bad in ({"series": "nope.power", "max": 1}, {"series": "../x", "max": 1}, {"max": 1}, {"series": "rail.power", "max": "lots"}):
        assert client.post("/api/alarms/one", json=bad).status_code == 400
    assert ok(client.get("/api/log", params={"group": "alarm"}))["events"][0]["title"] == "Rail went over 15 W"


def test_settings_are_checked_and_kept(client, tmp_path):
    ok(client.post("/api/settings", json={"price": 0.1834, "currency": "EUR", "presets": [{"volts": 5, "amps": 2, "name": "Router"}]}))
    from power_monitor.settings import Settings
    s = Settings(client.folder / "panel.json")
    assert (s.price, s.currency, s.presets) == (0.1834, "EUR", [{"volts": 5.0, "amps": 2.0, "name": "Router"}])
    for bad in ({"price": -1}, {"price": "x"}, {"currency": "<b>"}, {"presets": [{"volts": 5}]}, {"presets": [{"volts": 5, "amps": 1}] * 13}, {"total": {"../x": True}}):
        assert client.post("/api/settings", json=bad).status_code == 400, bad
    (client.folder / "panel.json").write_text('{"price": "x", "currency": "kr", "presets": 5}')
    s = Settings(client.folder / "panel.json")
    assert s.price is None and s.currency == "kr" and len(s.presets) == 4          # what is wrong falls back, alone


def test_zero_is_a_limit_and_a_price(client):
    ok(client.post("/api/sources", json={"title": "Rail", "config": RAIL}))
    ok(client.post("/api/alarms/one", json={"series": "rail.current", "min": 0}))
    assert client.s.poller.alarms.limits["rail.current"] == {"min": 0.0}
    ok(client.post("/api/settings", json={"price": 0}))
    assert ok(client.get("/api/now"))["price"] == 0.0


# Charts --------------------------------------------------------------------------------------------------------------

def test_chart_and_table_over_any_time(client):
    now = time.time()
    client.s.log.add_samples([(now - 3600 + i * 10, "rail.power", 10.0) for i in range(360)])
    d = ok(client.get("/api/chart", params={"series": "rail.power", "from": now - 1800, "to": now - 900}))
    assert min(d["x"]) >= now - 1800.01 and max(d["x"]) <= now - 899.99 and set(d["y"][0]) == {10.0}
    table = client.get("/api/chart.csv", params={"series": "rail.power", "from": now - 600})
    assert table.text.splitlines()[0] == "time_utc,rail power (W)" and 55 <= len(table.text.splitlines()) <= 62
    assert ok(client.get("/api/chart", params={"series": "rail.power", "from": 0}))["from"] > now - 32 * 86400
    for bad in ("x;drop", "", ",".join(f"a{i}.power" for i in range(9))):
        assert client.get("/api/chart", params={"series": bad}).status_code == 400
    assert client.get("/api/chart", params={"series": "rail.power", "from": "nan"}).status_code == 200


# Demo -------------------------------------------------------------------------------------------------------------------

def test_demo_readings_come_with_a_day_and_go_without_a_trace(client):
    ok(client.post("/api/sources", json={"title": "Rail", "config": RAIL}))
    client.s.poller.poll_now("rail")
    ok(client.post("/api/demo", json={"on": True}))
    for cid in ("demo-bench", "demo-battery", "demo-supply", "demo-usb", "demo-meter", "demo-cell"):
        client.s.poller.poll_now(cid)
    client.s.live.slow()
    got = {c["id"]: c for c in ok(client.get("/api/now"))["channels"]}
    assert all(got[c]["simulated"] and got[c]["state"]["chip"] == "Simulated" for c in got if c != "rail") and not got["rail"]["simulated"]
    assert got["demo-battery"]["battery"]["state"] in ("discharging", "charging", "empty", "resting")
    assert ok(client.get("/api/now"))["headline"]["big"] == "60.0 W"                  # the real one alone
    s = ok(client.get("/api/stats", params={"series": "demo-bench.power", "from": time.time() - 86400}))["series"][0]
    assert s["covered"] > 80000 and 30 < s["average"] < 120
    ok(client.post("/api/demo", json={"on": True}))
    assert len(client.s.poller.channels) == 7                                           # twice is once
    ok(client.post("/api/demo", json={"on": False}))
    assert [c["id"] for c in client.s.poller.channels] == ["rail"] and client.s.settings.battery == {}
    assert client.s.history.series() == ["rail.current", "rail.power", "rail.shunt-voltage", "rail.temperature", "rail.voltage"]


# Finding ---------------------------------------------------------------------------------------------------------------------

def wait_for(client):
    for _ in range(100):
        got = ok(client.get("/api/find"))
        if not got["looking"]:
            return got["groups"]
        time.sleep(0.05)
    raise AssertionError("still looking")


def test_found_things_are_marked_when_they_are_read_already(client, monkeypatch):
    monkeypatch.setattr(find, "ask_nut", lambda host: [])
    client.post("/api/find")
    chip = wait_for(client)["i2c"]["items"][0]
    assert chip["title"] == "INA238 current sensor" and chip["used"] == ""
    assert ok(client.post("/api/sources/try", json={"config": chip["config"]}))["ok"]
    ok(client.post("/api/sources", json={"title": "Rail", "config": chip["config"]}))
    assert ok(client.get("/api/find"))["groups"]["i2c"]["items"][0]["used"] == "Rail"
    client.post("/api/find")
    assert wait_for(client)["i2c"]["items"] == []                                     # and is left alone the next time


def test_smart_devices_on_the_network(client, devices, monkeypatch):
    monkeypatch.setattr(find, "ask_nut", lambda host: [])
    devices.kind = "gen2"

    def service(kind, name, port, **txt):
        return {"type": kind, "name": name, "host": name + ".local", "port": port, "address": "127.0.0.1", "txt": txt}

    client.s.finder.browse = lambda types: [service("_shelly", "shellyplus1pm-1", devices.port), service("_home-assistant", "Home", 8123),
                                            {**service("_esphomelib", "lamp", 6053), "address": "192.0.2.77"}]
    client.post("/api/find")
    got = wait_for(client)
    assert [i["config"]["type"] for i in got["network"]["items"]] == ["shelly", "shelly"]
    assert got["network"]["says"] == "1 ESPHome device has no local web page. Read it through Home Assistant."
    assert got["home"]["items"][0]["base_url"] == "http://127.0.0.1:8123"


def test_an_adapter_is_only_opened_when_it_was_offered(client):
    for port in ("/dev/ttyUSB0", "/etc/passwd", None, "/dev/serial/by-id/../../sda"):
        assert client.post("/api/find/serial", json={"port": port}).status_code == 400


def test_home_assistant_without_and_with_a_token(client, devices):
    devices.kind = "ha"
    here = {"type": "homeassistant", "base_url": devices.url}
    got = ok(client.post("/api/find/home", json={"base_url": devices.url}))
    assert got["ok"] is False and got["fix"] == "token" and devices.paths == []        # nothing was even asked
    ok(client.post("/api/secret", json={"name": "ha-token", "value": "wrong", "config": here}))
    assert ok(client.post("/api/find/home", json={"base_url": devices.url}))["text"] == "Home Assistant refused the access token."
    ok(client.post("/api/secret", json={"name": "ha-token", "value": "ha-secret", "config": here}))
    got = ok(client.post("/api/find/home", json={"base_url": devices.url}))
    assert got["ok"] and got["devices"][0]["readings"][0]["entity_id"] == "sensor.plug_power"
    assert client.post("/api/find/home", json={"base_url": "ftp://x"}).status_code == 400


# The supply and inrush --------------------------------------------------------------------------------------------------------------

def test_the_supply_page_from_a_preset_to_the_run_log(client):
    ok(client.post("/api/demo", json={"on": True}))
    client.s.poller.poll_now("demo-supply")
    act = {"channel": "demo-supply", "op": "output_on"}
    p = ok(client.post("/api/write/prepare", json={"action": act}))
    ok(client.post("/api/write/commit", json={"token": p["token"], "action": act}))
    client.s.poller.poll_now("demo-supply")
    desk = ok(client.get("/api/desk"))
    assert desk["writes"] is False and desk["supplies"][0]["on"] is True and desk["supplies"][0]["mode"] == "Constant voltage"
    assert ok(client.post("/api/desk/demo-supply/timer", json={"timer": {"until": time.time() + 60}}))["timer"]
    assert 55 < ok(client.get("/api/desk"))["supplies"][0]["timer"]["left"] <= 60
    ok(client.post("/api/write/commit", json={"token": None, "action": {"channel": "demo-supply", "op": "output_off"}}))
    client.s.poller.poll_now("demo-supply")
    runs = ok(client.get("/api/desk/demo-supply/log"))["runs"]
    assert runs[0]["why"] == "Switched off here." and ok(client.get("/api/desk"))["supplies"][0]["timer"] is None
    assert client.post("/api/desk/demo-bench/timer", json={"timer": {"until": 1}}).status_code == 400
    assert client.get("/api/desk/nope/log").status_code == 404


def test_inrush_only_where_it_can_be_caught(client):
    ok(client.post("/api/sources", json={"title": "Plug", "config": {"type": "shelly", "host": "192.0.2.9"}}))
    r = client.post("/api/inrush/plug", json={})
    assert r.status_code == 400 and "current sensor on the I2C pins" in r.json()["detail"]
    ok(client.post("/api/demo", json={"on": True}))
    assert ok(client.post("/api/inrush/demo-bench", json={}))["state"] in ("starting", "waiting")
    for _ in range(100):
        got = ok(client.get("/api/inrush/demo-bench"))
        if got["state"] == "caught":
            break
        time.sleep(0.05)
    assert got["peak"] > 6 and got["settled"] == pytest.approx(1.4, abs=0.1) and len(got["rows"]) <= 1201
