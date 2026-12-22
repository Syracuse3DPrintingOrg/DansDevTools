"""A password or a token goes to the address it was given for, and to no other: whatever names the address, and wherever a device points."""

import json
import time

import pytest
from fastapi.testclient import TestClient

from conftest import FakeBroker, FakeDevices
from power_monitor import channels, drivers, find, words
from power_monitor.app import create_app
from power_monitor.channels import SECRETS, ChannelError, origin
from power_monitor.drivers.mqtt import Waiting
from power_monitor.settings import SettingsError
from power_monitor.vault import FORMAT, KeptElsewhere, Vault

HTTP = {
    "homeassistant": {"entities": [{"entity_id": "sensor.bat_soc", "key": "soc"}]}, "shelly-1": {"gen": 1}, "shelly-2": {"gen": 2},
    "tasmota": {}, "esphome": {"sensors": {"power": "Power"}}, "iotawatt": {}}


def source(kind, at: FakeDevices, cid="src", host="127.0.0.1"):
    kind, extra = kind.split("-")[0], HTTP[kind]
    where = {"base_url": f"http://{host}:{at.port}"} if kind == "homeassistant" else {"host": host, "http_port": at.port}
    return channels.check({"type": kind, "id": cid, **where, **extra}, {})


def value(kind):
    return "ha-secret" if kind == "homeassistant" else "pw"


def name(kind):
    return SECRETS[kind.split("-")[0]]


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def pair():
    """Two devices alike, both wanting a password: the one it is for, and somebody else's."""
    mine, theirs = FakeDevices(), FakeDevices()
    mine.password = theirs.password = "pw"
    yield mine, theirs
    mine.server.shutdown()
    theirs.server.shutdown()


@pytest.fixture
def vault(tmp_path):
    v = Vault(tmp_path / "secrets.json")
    v.settle([])
    return v


@pytest.fixture
def start(tmp_path):
    """The whole tool on one state directory, as often as a test starts it."""
    running = []

    def go(state=tmp_path / "state"):
        for c in running:
            c.__exit__(None, None, None)
        running.clear()
        app = create_app(state, ctx=drivers.Context({}), start=False)
        app.state.finder.browse = lambda types: []
        c = TestClient(app)
        c.__enter__()
        c.s, c.state = app.state, state
        running.append(c)
        return c

    yield go
    for c in running:
        c.__exit__(None, None, None)


# What an address is --------------------------------------------------------------------------

def test_an_address_is_scheme_host_and_port():
    def at(**cfg):
        return origin(cfg)

    assert at(type="homeassistant", base_url="http://192.0.2.10:8123") == "http://192.0.2.10:8123"
    assert at(type="homeassistant", base_url="https://HA.example.com/") == "https://ha.example.com:443"
    assert at(type="homeassistant", base_url="http://ha.example.com") == "http://ha.example.com:80"
    assert at(type="shelly", host="Plug.example.com.") == at(type="tasmota", host="plug.example.com", http_port=80) == "http://plug.example.com:80"
    assert at(type="mqtt", host="2001:db8::1") == "mqtt://[2001:db8::1]:1883"
    assert at(type="ina2xx") == at(type="nut", host="192.0.2.1") == origin(None) == ""        # these send none
    for bad in ({"type": "shelly"}, {"type": "homeassistant", "base_url": "http://a@b.example.com"}, {"type": "shelly", "host": "192.0.2.1/x"}, {"type": "shelly", "host": "192.0.2.1", "http_port": 0}):
        with pytest.raises(ChannelError):
            origin(bad)


# Another address ---------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", HTTP)
def test_another_port_gets_nothing(pair, vault, kind):
    mine, theirs = pair
    ctx = drivers.Context({}, vault=vault)
    vault.set(name(kind), origin(source(kind, mine)), value(kind))
    assert drivers.make(source(kind, mine), ctx).read_sync().values and mine.sent
    with pytest.raises(KeptElsewhere):
        drivers.make(source(kind, theirs), ctx).read_sync()
    assert theirs.sent == []
    vault.set(name(kind), origin(source(kind, theirs)), value(kind))          # typed again for it, it is
    assert drivers.make(source(kind, theirs), ctx).read_sync().values and theirs.sent


@pytest.mark.parametrize("kind", HTTP)
def test_another_host_gets_nothing(pair, vault, kind):
    mine, _ = pair
    vault.set(name(kind), origin(source(kind, mine)), value(kind))
    with pytest.raises(KeptElsewhere):               # the same device by its other name is another address too
        drivers.make(source(kind, mine, host="localhost"), drivers.Context({}, vault=vault)).read_sync()
    assert mine.sent == []


def test_http_in_place_of_https_gets_nothing(pair, vault):
    mine, _ = pair
    vault.set("ha-token", mine.url.replace("http:", "https:"), "ha-secret")
    with pytest.raises(KeptElsewhere):
        drivers.make(source("homeassistant", mine), drivers.Context({}, vault=vault)).read_sync()
    assert mine.sent == [] and mine.paths == []


def test_an_mqtt_password_stays_with_its_broker(vault):
    mine, theirs = FakeBroker({"t": "5"}), FakeBroker({"t": "5"})
    mine.password = theirs.password = "broker-pw"
    ctx = drivers.Context({}, vault=vault)

    def read(broker):
        cfg = channels.check({"type": "mqtt", "id": "m", "host": "127.0.0.1", "tcp_port": broker.port, "user": "me", "topics": [{"topic": "t", "key": "power", "unit": "W"}]}, {})
        driver, says = drivers.make(cfg, ctx), ""
        try:
            for _ in range(100):
                try:
                    return driver.read_sync().values["power"]["value"]
                except Waiting as err:
                    says = str(err)
                    if "another address" in says:
                        break
                    time.sleep(0.03)
            return says
        finally:
            driver.close_sync()

    try:
        vault.set("mqtt-password", f"mqtt://127.0.0.1:{mine.port}", "broker-pw")
        assert read(mine) == 5.0
        assert "given for another address" in read(theirs)
        assert theirs.connects and not any(b"broker-pw" in c for c in theirs.connects)
    finally:
        mine.server.shutdown()
        theirs.server.shutdown()


# Redirects -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", HTTP)
def test_a_redirect_carries_nothing(pair, vault, kind):
    mine, theirs = pair
    mine.redirect_to = theirs.url
    vault.set(name(kind), origin(source(kind, mine)), value(kind))
    with pytest.raises(RuntimeError, match="redirect"):
        drivers.make(source(kind, mine), drivers.Context({}, vault=vault)).read_sync()
    assert theirs.paths == []                        # not followed at all, with or without it


def test_the_sensor_search_follows_no_redirect(pair, start):
    mine, theirs = pair
    mine.kind = theirs.kind = "ha"
    mine.redirect_to = theirs.url
    c = start()
    here = {"type": "homeassistant", "base_url": mine.url}
    ok(c.post("/api/secret", json={"name": "ha-token", "value": "ha-secret", "config": here}))
    assert ok(c.post("/api/find/home", json={"base_url": mine.url}))["ok"] is False
    assert mine.sent and theirs.paths == []


# Every way in ------------------------------------------------------------------------------------------

def test_the_sensor_search_asks_again_for_another_address(pair, start):
    mine, theirs = pair
    mine.kind = theirs.kind = "ha"
    c = start()
    ok(c.post("/api/secret", json={"name": "ha-token", "value": "ha-secret", "config": {"type": "homeassistant", "base_url": mine.url}}))
    assert ok(c.post("/api/find/home", json={"base_url": mine.url}))["ok"]
    got = ok(c.post("/api/find/home", json={"base_url": theirs.url}))
    assert got["text"] == f"The token on this device was given for another address, so it was not sent to {theirs.url}."
    assert got["todo"] == f"If {theirs.url} is right, type the token again for it." and got["fix"] == "token" and got["kept_for"] == [mine.url]
    assert theirs.sent == [] and theirs.paths == []


def test_trying_saving_and_changing_a_source_send_it_nowhere_else(pair, start):
    mine, theirs = pair
    c = start()
    cfg = {k: v for k, v in source("homeassistant", mine).items() if k not in ("id", "title")}
    ok(c.post("/api/secret", json={"name": "ha-token", "value": "ha-secret", "config": cfg}))
    ok(c.post("/api/sources", json={"title": "Plug", "config": cfg}))
    assert ok(c.post("/api/channels/plug/read"))["status"] == "ok"
    moved = {**cfg, "base_url": theirs.url}
    got = ok(c.post("/api/sources/try", json={"config": moved, "replaces": "plug"}))
    assert got["ok"] is False and got["fix"] == "token" and "another address" in got["text"]
    ok(c.post("/api/channels", json={**moved, "id": "plug", "title": "Plug"}))          # as the web page saves it
    state = ok(c.post("/api/channels/plug/read"))
    assert state["status"] == "error" and "given for another address" in state["error"]
    web = ok(c.get("/api/state"))["channels"][0]
    assert web["secret_set"] is False and web["secret_elsewhere"] is True
    card = ok(c.get("/api/now"))["channels"][0]["state"]
    assert card["fix"] == "token" and card["todo"].startswith(f"If {theirs.url} is right, type the token again")
    assert theirs.sent == []
    ok(c.post("/api/secret", json={"name": "ha-token", "value": "ha-secret", "channel": "plug", "address": theirs.url}))
    assert ok(c.post("/api/channels/plug/read"))["status"] == "ok" and theirs.sent


def test_an_address_changed_while_somebody_types_gets_nothing(pair, start):
    mine, theirs = pair
    c = start()
    ok(c.post("/api/channels", json=source("tasmota", mine)))
    shown = ok(c.get("/api/now"))["channels"][0]["address"]
    assert shown == mine.url
    ok(c.post("/api/channels", json=source("tasmota", theirs)))
    for said in ({"address": shown}, {}):
        r = c.post("/api/secret", json={"name": "plug-password", "value": "pw", "channel": "src", **said})
        assert r.status_code == 409 and "address was changed" in r.json()["detail"]
    ok(c.post("/api/channels/src/read"))
    assert theirs.sent == [] and c.s.vault.typed == {}


def test_a_channel_file_changed_by_hand_sends_it_nowhere_else(pair, start, etc):
    mine, theirs = pair
    (etc / "power-monitor.ha-token").write_text("ha-secret\n")
    c = start()
    ok(c.post("/api/channels", json=source("homeassistant", mine)))
    assert ok(c.post("/api/channels/src/read"))["status"] == "ok"
    path = c.state / "channels.json"
    path.write_text(path.read_text().replace(mine.url, theirs.url))
    c = start()
    assert ok(c.post("/api/channels/src/read"))["status"] == "error" and theirs.sent == []


# An install from before --------------------------------------------------------------------------------------

def old_state(tmp_path, *cfgs, flat=None):
    state = tmp_path / "state"
    state.mkdir()
    (state / "channels.json").write_text(json.dumps({"format": "power-monitor-channels/1", "channels": list(cfgs)}))
    if flat:
        (state / "secrets.json").write_text(json.dumps(flat))
    return state


def test_an_old_state_directory_goes_on_and_is_bound_once(pair, start, etc, tmp_path):
    mine, theirs = pair
    (etc / "power-monitor.ha-token").write_text("ha-secret\n")
    (etc / "power-monitor.plug-password").write_text("pw\n")
    old_state(tmp_path, source("homeassistant", mine, "ha"), source("shelly-1", mine, "one"), source("tasmota", mine, "two", "localhost"))
    c = start()
    for cid in ("ha", "one", "two"):
        assert ok(c.post(f"/api/channels/{cid}/read"))["status"] == "ok", cid
    kept = json.loads((c.state / "secrets.json").read_text())
    assert kept["device"] == {"ha-token": [mine.url], "plug-password": [mine.url, mine.url.replace("127.0.0.1", "localhost")]}
    assert "ha-secret" not in json.dumps(kept) and (c.state / "secrets.json").stat().st_mode & 0o777 == 0o600
    for moved in (source("homeassistant", theirs, "ha"), source("shelly-1", theirs, "one")):
        ok(c.post("/api/channels", json=moved))
    for _ in range(2):                                  # and a restart does not bind the new addresses
        for cid in ("ha", "one"):
            assert "another address" in ok(c.post(f"/api/channels/{cid}/read"))["error"]
        c = start()
    assert theirs.sent == []


def test_a_password_typed_before_addresses_were_kept(pair, start, tmp_path):
    mine, theirs = pair
    old_state(tmp_path, source("shelly-2", mine), flat={"plug-password": "pw", "ha-token": "for-nobody"})
    c = start()
    assert ok(c.post("/api/channels/src/read"))["status"] == "ok"
    assert json.loads((c.state / "secrets.json").read_text()) == {"format": FORMAT, "typed": {"plug-password": {mine.url: "pw"}}, "device": {}}
    ok(c.post("/api/channels", json=source("shelly-2", theirs)))
    assert ok(c.post("/api/channels/src/read"))["status"] == "error" and theirs.sent == []


def test_a_damaged_file_sends_nothing_rather_than_guess(pair, start, etc, tmp_path):
    mine, _ = pair
    (etc / "power-monitor.ha-token").write_text("ha-secret\n")
    state = old_state(tmp_path, source("homeassistant", mine))
    (state / "secrets.json").write_text("{half")
    c = start()
    assert c.s.vault.get("ha-token", mine.url) == "" and c.s.vault.device == {}


# The ones DDT sets ---------------------------------------------------------------------------------------------

def test_a_ddt_secret_belongs_to_the_first_address_it_works_with(pair, vault, etc):
    mine, theirs = pair
    (etc / "power-monitor.ha-token").write_text("ha-secret\n")
    ctx = drivers.Context({}, vault=vault)
    mine.ha_token = "something-else"                    # refused there: not the one it works with
    with pytest.raises(RuntimeError, match="401"):
        drivers.make(source("homeassistant", mine), ctx).read_sync()
    assert vault.device == {}
    mine.ha_token = "ha-secret"
    assert drivers.make(source("homeassistant", mine), ctx).read_sync().values
    with pytest.raises(KeptElsewhere):
        drivers.make(source("homeassistant", theirs), ctx).read_sync()
    assert theirs.sent == []
    (etc / "power-monitor.ha-token").write_text("a-new-one\n")          # a new value keeps the address
    with pytest.raises(KeptElsewhere):
        drivers.make(source("homeassistant", theirs), ctx).read_sync()
    assert theirs.sent == [] and vault.get("ha-token", mine.url) == "a-new-one"
    again = Vault(vault.path)
    assert again.get("ha-token", mine.url) == "a-new-one" and again.get("ha-token", theirs.url) == ""


def test_a_plug_that_wants_no_password_is_not_sent_one(pair, vault, etc):
    mine, theirs = pair
    (etc / "power-monitor.plug-password").write_text("pw\n")
    theirs.password = ""
    ctx = drivers.Context({}, vault=vault)
    for kind in ("shelly-1", "tasmota", "esphome", "shelly-2"):
        assert drivers.make(source(kind, theirs), ctx).read_sync().values
    assert theirs.sent == [] and vault.device == {}
    assert drivers.make(source("tasmota", mine), ctx).read_sync().values and vault.device == {"plug-password": [mine.url]}


def test_one_address_at_a_time_tries_it(vault, etc):
    (etc / "power-monitor.ha-token").write_text("x\n")
    assert vault.first("ha-token", "http://a:80") == "x" and vault.first("ha-token", "http://b:80") == ""
    vault.worked("ha-token", "http://b:80")
    assert vault.device == {}
    vault.release("ha-token", "http://a:80")
    assert vault.first("ha-token", "http://b:80") == "x"
    vault.worked("ha-token", "http://b:80")
    assert vault.device == {"ha-token": ["http://b:80"]} and vault.first("ha-token", "http://a:80") == ""


# Words, and what may be stored ----------------------------------------------------------------------------------------

def test_the_person_is_asked_in_words():
    said = words.plain({"type": "shelly", "host": "192.0.2.5"}, str(KeptElsewhere("plug-password")))
    assert said == {"text": "The password on this device was given for another address, so it was not sent to 192.0.2.5.",
                    "todo": "If 192.0.2.5 is right, type the password again for it.", "fix": "password"}
    assert words.plain({"type": "homeassistant", "base_url": "http://192.0.2.5:8123"}, "(401)")["fix"] == "token"


def test_a_secret_needs_a_name_and_an_address(vault):
    for args in (("ha-token", "", "x"), ("nope", "http://a:80", "x"), ("ha-token", "http://a:80", "x\ny"), ("ha-token", "http://a:80", None)):
        with pytest.raises(SettingsError):
            vault.set(*args)
    vault.set("ha-token", "http://a:80", " x ")
    vault.set("ha-token", "http://b:80", "y")
    vault.set("ha-token", "http://a:80", "")
    assert vault.typed == {"ha-token": {"http://b:80": "y"}} and vault.elsewhere("ha-token", "http://a:80") == ["http://b:80"]


def test_looking_for_devices_sends_no_password(pair, start, etc):
    """What answers at an address is asked before anybody has said it is theirs."""
    _, theirs = pair
    for n in ("ha-token", "plug-password", "iotawatt-password", "mqtt-password"):
        (etc / f"power-monitor.{n}").write_text("pw\n")
    start()
    for kind in ("gen1", "gen2", "tasmota", "esphome", "iotawatt", "ha"):
        theirs.kind = kind
        for ask in (find.ask_shelly, find.ask_tasmota, find.ask_esphome, find.ask_iotawatt, find.ask_home):
            try:
                ask("127.0.0.1", theirs.port)
            except RuntimeError:
                pass
    assert theirs.paths and theirs.sent == []
