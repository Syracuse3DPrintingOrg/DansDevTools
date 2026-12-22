"""Naming a bare register on the screen: the ways to read it, and the map that comes of it."""

import pytest
from conftest import wait_for
from test_app import PORT, add, rtu, running

from benchkit.codec import encode


@pytest.fixture
def meter(make, hw):
    """A sniffed line where unit 7 answers with a float in registers 0 and 1, then a plain 2305."""
    client, mgr = make()
    add(client, id="line", name="Cabinet", type="modbus-sniff", port=PORT, capture=False)
    running(mgr, "line")

    def talk():
        volts = encode(230.5, "f32")
        words = [*volts, 2305, 65535]
        hw.serial[PORT].feed(rtu(7, 3, 0, 0, 0, 4) + rtu(7, 3, 8, *(b for w in words for b in (w >> 8, w & 0xFF))))

    def value(label):
        return next((v for v in client.get("/api/values").json()["values"] if v["label"] == label), None)

    talk()
    wait_for(lambda: value("Holding register 3"))
    return client, mgr, talk, value


def test_the_ways_a_register_can_be_read(meter):
    client, _, _, value = meter
    got = client.get(f"/api/values/{value('Holding register 0')['id']}/ways").json()
    assert got["where"] == "Holding register 0" and not got["named"]
    shown = {(w["type"], w["order"]): w["value"] for w in got["ways"]}
    assert shown[("f32", "big")] == "230.5" and shown[("u16", "big")] == str(encode(230.5, "f32")[0])
    last = client.get(f"/api/values/{value('Holding register 3')['id']}/ways").json()
    assert {(w["type"], w["value"]) for w in last["ways"]} == {("u16", "65535"), ("s16", "-1")}  # nothing after it


def test_a_named_register_reads_by_name_and_the_rest_stay(meter):
    client, mgr, talk, value = meter
    r = client.post(f"/api/values/{value('Holding register 0')['id']}/name", json={"name": "Line voltage", "type": "f32", "order": "big", "scale": 1, "unit": "V"})
    assert r.status_code == 200, r.text
    assert mgr.config_of("line")["unit_maps"] == {"7": "own-line-7"}
    running(mgr, "line")
    talk()
    volts = wait_for(lambda: value("Line voltage"))
    assert volts["shown"] == "230.5" and volts["unit"] == "V"
    assert value("Holding register 2")["value"] == 2305 and value("Holding register 1") is None
    # A second one, with a factor, in the same map.
    client.post(f"/api/values/{value('Holding register 2')['id']}/name", json={"name": "Other phase", "type": "u16", "order": "big", "scale": 0.1, "unit": "V"})
    running(mgr, "line")
    talk()
    assert wait_for(lambda: value("Other phase"))["shown"] == "230.5" and value("Line voltage")
    # And back to a number.
    client.post(f"/api/values/{value('Line voltage')['id']}/name", json={"name": ""})
    running(mgr, "line")
    talk()
    assert wait_for(lambda: value("Holding register 1")) and value("Line voltage") is None


@pytest.mark.parametrize("body, says", [
    ({"name": "7 volts"}, "starts with a letter"), ({"name": "x" * 41}, "at most 40"),
    ({"name": "volts", "type": "f64"}, "Pick one"), ({"name": "volts", "scale": 0}, "factor"),
    ({"name": "volts", "unit": "\"\nid = 1"}, "unit is short"),
])
def test_names_are_checked(meter, body, says):
    client, _, _, value = meter
    r = client.post(f"/api/values/{value('Holding register 2')['id']}/name", json=body)
    assert r.status_code == 400 and says in r.json()["detail"]


def test_a_name_cannot_swallow_another_register(meter):
    client, mgr, talk, value = meter
    client.post(f"/api/values/{value('Holding register 3')['id']}/name", json={"name": "Status", "type": "u16"})
    running(mgr, "line")
    talk()
    wait_for(lambda: value("Status"))
    r = client.post(f"/api/values/{value('Holding register 2')['id']}/name", json={"name": "Power", "type": "u32"})
    assert r.status_code == 400 and "already Status" in r.json()["detail"]


def test_a_map_in_use_is_not_deleted(meter):
    client, _, _, value = meter
    client.post(f"/api/values/{value('Holding register 2')['id']}/name", json={"name": "Phase", "type": "u16"})
    r = client.delete("/api/maps/own-line-7")
    assert r.status_code == 409 and "Cabinet uses this map" in r.json()["detail"]
    client.delete("/api/sources/line")
    assert client.delete("/api/maps/own-line-7").status_code == 200


def test_a_value_with_a_map_of_its_own_already_is_left_alone(make):
    client, _ = make()
    add(client, id="demo", type="demo", interval=0.2)
    volts = wait_for(lambda: next((v for v in client.get("/api/values").json()["values"] if v["label"] == "Voltage"), None))
    assert client.get(f"/api/values/{volts['id']}").json()["can_name"] is False
