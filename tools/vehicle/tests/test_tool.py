"""The whole tool on fake cars: connecting, what it refuses, and that it stops."""

import logging
import time

import pytest
from conftest import VIN

from vehicle import canlink, fake, fakeelm, isotp, opendbc, session
from vehicle import gear as real
from vehicle.car import Car
from vehicle.isotp import Unit


def asked(car):
    """Questions only: the flow control that follows a long answer is not one."""
    return [(i, bytes(d)) for _, i, d in car.asked if d[0] >> 4 == 0]


# Connecting --------------------------------------------------------------------------------------------

def test_it_listens_first_and_asks_after_the_go_ahead(tool, gear):
    car = fake.Car(vin=VIN)
    c = tool(gear(car), agreed=False)
    s = c.go("agree")
    assert asked(car) == [] and all(listen for _, listen, _ in c.gear.wires[0].ups)
    assert [x["state"] for x in s["steps"]] == ["ok", "ok", "wait"]
    c.post("/api/agree", json={})
    s = c.wait("connected")
    assert s["link"] == "500 kbit/s, 11 bit" and s["units"] == 2 and s["car"]["name"].startswith("2014") and s["faults"] == 3
    # One try per question while the speed was not certain, and the normal way after that.
    assert c.gear.wires[0].ups == [(500000, True, False), (500000, False, True), (500000, False, False)]
    c.post("/api/disconnect", json={})
    assert c.go("connected")["agreed"]        # asked once


@pytest.mark.parametrize("bitrate, chatty, link", [(500000, False, "500 kbit/s, 11 bit"), (250000, True, "250 kbit/s, 11 bit"), (250000, False, "250 kbit/s, 11 bit")])
def test_speed_is_found_by_listening_or_by_asking(tool, gear, bitrate, chatty, link):
    car = fake.Car(vin=VIN, bitrate=bitrate, chatty=chatty)
    c = tool(gear(car))
    assert c.go()["link"] == link
    # A bus that is heard at another speed is never asked at the wrong one: that would disturb it. A quiet one is, once.
    assert car.disturbed == (0 if chatty or bitrate == 500000 else 1)


def test_29_bit_cars(tool, gear):
    car = fake.Car(vin=VIN)
    for u, n in zip(car.units[:2], (0x10, 0x18)):
        u.tx, u.rx, u.ext = 0x18DA00F1 | n << 8, 0x18DAF100 | n, True
    s = tool(gear(car)).go()
    assert s["link"] == "500 kbit/s, 29 bit" and "engine and transmission" in str(s["steps"])


def test_ignition_off(tool, gear):
    car = fake.Car(vin=VIN)
    car.awake = False
    s = tool(gear(car)).go("lost")
    assert s["problem"]["title"] == "The car does not answer" and "ignition" in s["problem"]["do"][0]
    assert not s["job"]


def test_wires_that_make_no_sense(tool, gear):
    s = tool(gear(fake.Car(vin=VIN, bitrate=125000))).go("lost")
    assert "swap" in str(s["problem"]).lower() and "make no sense" in s["problem"]["title"]


def test_an_electric_car_that_keeps_to_itself(tool, gear):
    car = fake.Car(vin=VIN)
    car.units = car.units[2:]
    c = tool(gear(car))
    s = c.go("limited")
    assert s["problem"] is None
    assert c.post("/api/health", json={}).status_code == 409
    got = c.post("/api/modules", json={"deep": False}).json()["found"]
    assert got["units"] == [] and got["tone"] == "warn"


def test_bus_monitor_has_it_listen_only(tool, gear):
    g = gear(fake.Car(vin=VIN), shared={"up": True, "bitrate": 500000, "listen_only": True})
    g.monitor = True
    s = tool(g).go("lost")
    assert "Bus Monitor" in s["problem"]["title"] and s["problem"]["tool"] == "bus-monitor"
    assert g.wires[0].ups == [], "the speed and the mode are not ours to change"


def test_shared_with_another_program(tool, gear):
    g = gear(fake.Car(vin=VIN), shared={"up": True, "bitrate": 500000, "listen_only": False})
    c = tool(g)
    assert c.go()["shared"] == "Another program"
    c.post("/api/disconnect", json={})
    assert g.wires[0].ups == []


def test_stop_while_connecting(tool, gear, monkeypatch):
    monkeypatch.setattr(session, "LISTEN", 5)
    c = tool(gear(fake.Car(vin=VIN)))
    c.post("/api/connect", json={"id": "a"})
    start = time.monotonic()
    s = c.post("/api/disconnect", json={}).json()
    assert s["state"] == "idle" and s["problem"] is None and time.monotonic() - start < 2 and not c.gear.wires[0].set["up"]


def test_an_adapter_in_use_is_left_alone(tool, gear):
    g = gear(fake.Car(vin=VIN))
    g.busy = "Board Programmer"
    r = tool(g).post("/api/connect", json={"id": "a"})
    assert r.status_code == 409 and "in use by Board Programmer" in r.json()["detail"]


def test_over_a_copy_of_an_elm(tool, gear):
    car = fake.Car(vin=VIN)
    c = tool(gear(car, "elm", elm=fakeelm.FakeElm(car, claims="1.5", really="1.3", copy=True), sure=False))
    s = c.go()
    assert s["adapter"]["about"]["copy"] and s["faults"] == 3 and s["car"]["year"] == 2014
    r = c.post("/api/bus", json={"on": True})
    assert r.status_code == 409 and "needs the CAN adapter" in r.json()["detail"]
    r = c.post("/api/modules", json={"deep": False}).json()["found"]
    assert r["units"][0]["codes"] is None and "cannot be read" in r["says"] and r["tone"] == "warn", "not read is not healthy"
    assert c.state()["state"] == "connected"


def test_a_plug_with_no_power(tool, gear):
    car = fake.Car(vin=VIN)
    s = tool(gear(car, "elm", elm=fakeelm.FakeElm(car, volts=0.1))).go("lost")
    assert "no power" in s["problem"]["title"] and "fuse" in str(s["problem"]["do"])


@pytest.mark.parametrize("kind", ["can", "elm"])
def test_unplugged_in_the_middle(tool, gear, kind):
    car = fake.Car(vin=VIN)
    c = tool(gear(car, kind, elm=fakeelm.FakeElm(car) if kind == "elm" else None))
    c.go()
    c.post("/api/live", json={"keys": ["0C", "05"]})
    c.gear.unplug()
    s = c.wait("lost")
    assert "unplugged" in s["problem"]["says"] and s["found"] == [] or s["found"]
    r = c.post("/api/health", json={})
    assert r.status_code == 409 and "Errno" not in r.text


def test_a_car_without_a_vin_is_named_by_a_person(tool, gear):
    c = tool(gear(fake.Car(vin="")))
    s = c.go()
    assert s["who"] and s["car"] is None
    assert "which car" in c.post("/api/snapshots", json={"op": "take"}).json()["detail"].lower()
    c.post("/api/cars", json={"op": "new", "name": "1999 pickup"})
    ident = c.state()["car"]["id"]
    assert c.post("/api/snapshots", json={"op": "take"}).status_code == 200
    c.post("/api/disconnect", json={})
    c.go()
    c.post("/api/cars", json={"op": "this", "id": ident})
    assert c.state()["car"]["name"] == "1999 pickup"


# It stops ------------------------------------------------------------------------------------------------

def test_leaving_ends_the_questions_at_once(tool, gear):
    car = fake.Car(vin=VIN)
    c = tool(gear(car))
    c.go()
    c.post("/api/live", json={"keys": ["0C", "0D", "05"]})
    time.sleep(0.5)
    n = len(asked(car))
    assert n > 10
    c.post("/api/leave", json={})
    time.sleep(0.15)
    n = len(asked(car))
    time.sleep(0.5)
    assert len(asked(car)) == n


def test_a_page_that_vanishes_ends_them_too(tool, gear, monkeypatch):
    monkeypatch.setattr(session, "LEASE", 0.3)
    car = fake.Car(vin=VIN)
    c = tool(gear(car))
    c.go()
    c.post("/api/live", json={"keys": ["0C"]})
    time.sleep(0.7)
    n = len(asked(car))
    time.sleep(0.4)
    assert len(asked(car)) == n


def test_the_adapter_is_switched_off_when_nobody_looks(tool, gear, monkeypatch):
    monkeypatch.setattr(session, "AWAY", 0.3)
    car = fake.Car(vin=VIN)
    c = tool(gear(car))
    c.post("/api/connect", json={"id": "a"})
    s = c.app.state.tool.session
    end = time.monotonic() + 8
    while time.monotonic() < end and (s.thread is None or s.thread.is_alive()):
        time.sleep(0.05)
        if s.state == "connecting":
            s.seen = s.clock()
    assert not c.gear.wires[0].set["up"] and s.state == "idle"


def test_nothing_runs_without_an_adapter(tool, gear):
    g = gear(fake.Car(vin=VIN))
    g.gone = True
    c = tool(g)
    assert c.state()["found"] == [] and c.app.state.tool.session.thread is None
    assert c.get("/api/summary").json()["text"] == "No adapter"


# Health and clearing -----------------------------------------------------------------------------------------

def test_silence_is_not_health(tool, gear):
    car = fake.Car(vin=VIN)
    c = tool(gear(car))
    c.go()
    car.awake = False
    r = c.post("/api/health", json={})
    assert r.status_code == 409 and "ignition" in r.json()["detail"]
    assert c.get("/api/health").json()["scan"]["verdict"]["tone"] == "warn", "the last real answer stays"


def test_the_ignition_goes_off_while_values_are_shown(tool, gear):
    car = fake.Car(vin=VIN)
    c = tool(gear(car))
    c.go()
    c.post("/api/live", json={"keys": ["0C", "05"]})
    time.sleep(0.2)
    car.awake = False
    for _ in range(60):
        time.sleep(0.05)
        c.get("/api/live")
        if c.state()["state"] == "lost":
            break
    p = c.state()["problem"]
    assert "ignition is turned off" in p["says"] and "ignition" in p["do"][0]


def test_bus_monitor_takes_the_adapter_away(tool, gear):
    c = tool(gear(fake.Car(vin=VIN)))
    c.go()
    c.gear.wires[0].set["listen_only"] = True
    r = c.post("/api/health", json={})
    assert r.status_code == 409 and "Another program" in r.json()["detail"], "the ignition is not blamed for it"


def test_an_engine_that_keeps_its_codes_to_itself(tool, gear, monkeypatch):
    car = fake.Car(vin=VIN)
    real_handle = fake.Standard.handle
    monkeypatch.setattr(fake.Standard, "handle", lambda self, q, a, c: None if q[0] == 3 and self is car.engine else real_handle(self, q, a, c))
    c = tool(gear(car))
    c.go()
    v = c.get("/api/health").json()["scan"]["verdict"]
    assert v["answer"] == "Not sure" and "did not give" in v["says"]


def test_clearing_needs_writes(tool, gear):
    car = fake.Car(vin=VIN)
    c = tool(gear(car))
    c.go()
    for body in ({"op": "check"}, {"op": "clear", "token": "x"}):
        r = c.post("/api/clear", json=body)
        assert r.status_code == 403 and "Allow Writes" in r.json()["detail"]
    assert not [d for _, d in asked(car) if d[:2] == b"\x01\x04"]


def test_clearing(tool, gear):
    car = fake.Car(vin=VIN)
    c = tool(gear(car), writes=True)
    c.go()
    assert c.post("/api/clear", json={"op": "clear", "token": "made-up"}).status_code == 409
    r = c.post("/api/clear", json={"op": "check"}).json()
    assert r["running"] and r["speed"] == 0 and r["codes"] == ["P0171", "P0302", "P0442"] and r["kept"]
    got = c.post("/api/clear", json={"op": "clear", "token": r["token"]}).json()
    assert got["tone"] == "bad" and "engine off" in got["says"] and car.engine.stored
    assert c.post("/api/clear", json={"op": "clear", "token": r["token"]}).status_code == 409, "a confirmation is good once"
    car.rpm = 0
    r = c.post("/api/clear", json={"op": "check"}).json()
    got = c.post("/api/clear", json={"op": "clear", "token": r["token"]}).json()
    assert got["tone"] == "ok" and got["left"] == ["P0171"] and not car.engine.stored
    assert got["scan"]["verdict"]["answer"] == "Too early to say" and len(got["scan"]["readiness"]["drive"]) > 3
    whys = [s["why"] for s in c.get("/api/cars/1").json()["items"]]
    assert whys.count("Before clearing the codes") == 2


def test_a_fault_that_is_still_there_comes_straight_back(tool, gear):
    car = fake.Car(vin=VIN)
    car.rpm, car.stubborn = 0, ["P0171"]
    c = tool(gear(car), writes=True)
    c.go()
    r = c.post("/api/clear", json={"op": "check"}).json()
    got = c.post("/api/clear", json={"op": "clear", "token": r["token"]}).json()
    assert got["tone"] == "warn" and "came straight back" in got["says"]


def test_a_moving_car_is_not_cleared(tool, gear):
    car = fake.Car(vin=VIN)
    c = tool(gear(car), writes=True)
    c.go()
    r = c.post("/api/clear", json={"op": "check"}).json()
    car.speed = 40
    got = c.post("/api/clear", json={"op": "clear", "token": r["token"]})
    assert got.status_code == 409 and "moving" in got.json()["detail"] and car.engine.stored
    assert "moving" in c.post("/api/clear", json={"op": "check"}).json()["detail"]
    assert c.state()["moving"]
    assert c.post("/api/modules", json={"deep": True}).status_code == 409


def test_a_car_that_does_not_say_its_speed_needs_a_word(tool, gear):
    car = fake.Car(vin=VIN)
    car.rpm = 0
    for u in car.units[:2]:
        u.pids.pop(0x0D)
    c = tool(gear(car), writes=True)
    c.go()
    r = c.post("/api/clear", json={"op": "check"}).json()
    assert r["speed"] is None
    assert c.post("/api/clear", json={"op": "clear", "token": r["token"]}).status_code == 409 and car.engine.stored
    r = c.post("/api/clear", json={"op": "check"}).json()
    assert c.post("/api/clear", json={"op": "clear", "token": r["token"], "standing": True}).json()["tone"] == "ok"


# Live ----------------------------------------------------------------------------------------------------------

def test_live_values_and_a_recording(tool, gear):
    c = tool(gear(fake.Car(vin=VIN)))
    c.go()
    keys = c.get("/api/live/keys").json()
    assert {"0C", "05", "14v", "A6"} <= {k["key"] for k in keys["keys"]} and keys["misfires"]
    c.post("/api/live", json={"keys": ["0C", "07", "06", "05"]})
    assert c.post("/api/record", json={"on": True, "keys": ["0C", "05", "03"]}).status_code == 200
    time.sleep(0.8)
    r = c.get("/api/live?view=trims").json()
    assert len(r["rows"]) >= 3 and r["now"]["05"].endswith("°F") and r["flags"]["07"][0] in ("warn", "bad") and "Lean" in r["says"]
    again = c.get(f"/api/live?since={r['last']}").json()
    assert all(x[0] > r["last"] for x in again["rows"])
    done = c.post("/api/record", json={"on": False}).json()["recorded"]
    assert done["rows"] >= 3
    text = c.get(f"/api/recordings/{done['name']}").text.splitlines()
    assert text[0] == "Time (UTC),Seconds,Engine Speed (rpm),Coolant Temperature (°F),Fuel Control" and len(text) == done["rows"] + 1
    chart = c.get(f"/api/recordings/{done['name']}/chart").json()
    assert chart["names"][0] == "Seconds" and len(chart["columns"]) == len(chart["names"])
    assert c.get("/api/recordings/..%2f..%2fvehicle.db").status_code == 404


def test_a_car_that_takes_one_question_at_a_time(tool, gear):
    car = fake.Car(vin=VIN)
    for u in car.units[:2]:
        u.one_at_a_time = True
    c = tool(gear(car))
    c.go()
    s = c.app.state.tool.session
    assert s.car.single and "0C" in s.scan["values"]


def test_metric(tool, gear):
    c = tool(gear(fake.Car(vin=VIN)))
    c.go()
    c.post("/api/settings", json={"us": False})
    assert "°C" in c.get("/api/health").json()["scan"]["frames"][0]["says"]


# Control units ---------------------------------------------------------------------------------------------------

def test_every_unit_is_found_even_asleep_slow_or_on_other_addresses(bus, monkeypatch):
    car, ask = bus()
    monkeypatch.setattr(isotp, "P2", 0.05)
    monkeypatch.setattr(isotp, "MARGIN", 0.06)
    monkeypatch.setattr(Car, "ELEVEN", [*range(0x724, 0x728), *range(0x75E, 0x763), 0x768, 0x7A0, 0x7DF, 0x7E0, 0x7E1, 0x7E8])
    monkeypatch.setattr(Car, "MORE", range(0x50, 0x56))
    car.units[2].delay = 0.055           # answers while the next address is already being asked
    c = Car(ask)
    c.meet()
    heard = {(0x7A0, False)}
    found = c.look(heard, True, lambda *a: None)
    assert [(u.tx, u.rx) for u in found] == [(0x726, 0x72E), (0x760, 0x768), (0x7E0, 0x7E8), (0x7E1, 0x7E9), (0x18DA53F1, 0x18DAF153)]
    ids = {i for i, _ in asked(car)}
    assert 0x7A0 not in ids, "an identifier the car itself uses is never sent"
    # Nothing but reading: no session, no reset, no security, no write, no routine.
    services = {d[1] for _, d in asked(car)}
    assert services <= {0x01, 0x3E}
    brakes = c.unit(Unit(0x760, 0x768), "Ford")
    assert brakes["name"] == "Brakes (ABS)" and [x["code"] for x in brakes["codes"]] == ["C0035", "U0121"]
    assert {d[1] for _, d in asked(car)} <= {0x01, 0x3E, 0x22, 0x19}


def test_modules_page(tool, gear):
    c = tool(gear(fake.Car(vin=VIN)))
    c.go()
    got = c.post("/api/modules", json={"deep": False}).json()["found"]
    assert got["says"].startswith("3 faults in Engine") and got["units"][0]["codes"][0]["why"]
    assert VIN not in str(got)


def test_an_old_unit_and_a_closed_one(bus):
    car, ask = bus()

    class Closed(fake.Module):
        def handle(self, q, to_all, c):
            return bytes([0x7F, q[0], self.nrc])
    for nrc, words in ((0x11, "older kind"), (0x33, "maker's own tool")):
        m = Closed(0x700, 0x708, {})
        m.nrc = nrc
        car.units.append(m)
        got = Car(ask).unit(Unit(0x700, 0x708), "")
        assert got["codes"] is None and words in got["why"]
        car.units.remove(m)


class Modern(fake.Standard):
    """A car of 2023 or later that speaks only SAE J1979-2."""

    def handle(self, q, to_all, car):
        if q[0] == 0x22 and q[1] == 0xF4:
            got = super().handle(bytes([1, q[2]]), to_all, car)
            return b"\x62\xf4" + got[1:] if got else None
        if q[0] == 0x22 and q[1] == 0xF8 and q[2] == 2 and self.vin:
            return b"\x62\xf8\x02" + self.vin
        if q[:3] == b"\x19\x42\x33":
            rows = self.stored if q[3] == 8 else self.waiting
            return b"\x59\x42\x33\xff\xff\x04" + b"".join(b"\x20" + fake.code(x) + b"\x13\x08" for x in rows)
        if q == b"\x19\x55\x33":
            return b"\x59\x55\x33\xff\x04" + b"".join(fake.code(x) + b"\x13\x08" for x in self.permanent)
        return None


def test_a_car_that_only_speaks_obd_on_uds(tool, gear):
    car = fake.Car(vin=VIN)
    for u in car.units[:2]:
        u.__class__ = Modern
    c = tool(gear(car))
    s = c.go()
    assert s["car"]["year"] == 2014 and c.app.state.tool.session.car.modern
    got = c.get("/api/health").json()["scan"]
    assert [(x["full"], x["kinds"]) for x in got["codes"]] == [("P0171-13", ["stored", "permanent"]), ("P0302-13", ["pending"]), ("P0442-13", ["stored"])]


# The bus ----------------------------------------------------------------------------------------------------------

def test_the_bus_page_only_listens(tool, gear):
    car = fake.Car(vin=VIN)
    c = tool(gear(car))
    c.go()
    n = len(car.asked)
    c.post("/api/bus", json={"on": True})
    time.sleep(0.6)
    got = c.get("/api/bus").json()
    assert {"0C9", "120", "1A0"} <= {r["id"] for r in got["rows"]} and got["rate"] >= 0
    assert c.post("/api/dbc", json={"name": "demo.dbc"}).json()["known"] >= 3
    assert c.get("/api/bus/120").json()["signals"][0] == {"name": "BrakePedal", "value": "Released", "unit": ""}
    assert "no CAN messages" in c.post("/api/dbc", json={"name": "broken.dbc"}).json()["detail"]
    assert c.get("/api/bus/zzz").status_code == 400 and c.get("/api/bus/7AA").status_code == 404
    c.post("/api/bus", json={"on": False})
    assert len(car.asked) == n and not c.get("/api/bus").json()["on"]


def test_names_from_opendbc_and_from_a_computer(tool, gear):
    c = tool(gear(fake.Car(vin=VIN)))
    assert c.get("/api/dbc/web").json()["files"][0]["title"] == "Demo 2014 Powertrain"
    assert c.post("/api/dbc/web", json={"name": "demo_2014_pt.dbc"}).json()["messages"] == 5 and c.state()["dbc"] == "demo_2014_pt.dbc"
    assert c.post("/api/dbc/web", json={"name": "../secret"}).status_code == 409
    assert c.post("/api/dbc/upload?name=..%2F..%2Fmine.dbc", content=fake.DBC.encode()).json()["messages"] == 5 and c.state()["dbc"] == "mine.dbc"
    assert c.post("/api/dbc/upload?name=x.dbc", content=b"not a database").status_code == 409 and c.state()["dbc"] == "mine.dbc"
    c.post("/api/dbc", json={"name": ""})
    assert c.state()["dbc"] == "" and not (c.app.state.tool.folder / "database.dbc").exists()


def test_opendbc_is_asked_for_a_public_list_and_file_only():
    urls = []

    class Reply:
        def __init__(self, data):
            self.data = data

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def read(self, n):
            return self.data

    def opener(request, timeout):
        urls.append(request.full_url)
        return Reply(b'[{"name": "toyota_prius_2010_pt.dbc", "size": 7330}, {"name": "../x.dbc"}, {"name": "generator"}]' if request.full_url == opendbc.LIST else b"BO_ 1 A: 8 X")
    shelf = opendbc.Shelf(opener)
    assert shelf.listing() == [{"name": "toyota_prius_2010_pt.dbc", "size": 7330, "title": "Toyota Prius 2010 Powertrain"}]
    assert shelf.read("toyota_prius_2010_pt.dbc") == b"BO_ 1 A: 8 X"
    with pytest.raises(ValueError, match="not on opendbc's list"):
        shelf.read("../x.dbc")
    assert urls == [opendbc.LIST, opendbc.FILE + "toyota_prius_2010_pt.dbc"]

    def broken(request, timeout):
        raise OSError("no route")
    with pytest.raises(ValueError, match="has the internet"):
        opendbc.Shelf(broken).listing()


# History, the report and the VIN ----------------------------------------------------------------------------------

def test_the_vin_stays_here(tool, gear, caplog):
    caplog.set_level(logging.DEBUG)
    c = tool(gear(fake.Car(vin=VIN)))
    c.go()
    snap = c.post("/api/snapshots", json={"op": "take"}).json()["id"]
    c.post("/api/modules", json={"deep": False})
    for path in ("/api/state", "/api/cars", "/api/cars/1", "/api/health", "/api/summary", "/api/modules", f"/api/snapshots/{snap}", f"/api/report/{snap}", f"/api/report/{snap}?form=html"):
        text = c.get(path).text
        assert VIN not in text and VIN[-6:] not in text, path
    assert c.post("/api/cars", json={"op": "vin", "id": 1}).json() == {"vin": VIN}
    assert VIN in c.get(f"/api/report/{snap}?vin=1").text
    assert VIN not in caplog.text


def test_history_keeps_itself(tool, gear):
    car = fake.Car(vin=VIN)
    c = tool(gear(car))
    c.go()
    assert [s["why"] for s in c.get("/api/cars/1").json()["items"]] == ["First check"]
    c.post("/api/health", json={})
    assert len(c.get("/api/cars/1").json()["items"]) == 1, "nothing changed, so nothing more is kept"
    car.engine.stored.append("P0420")
    c.post("/api/health", json={})
    items = c.get("/api/cars/1").json()["items"]
    assert len(items) == 2
    got = c.get(f"/api/snapshots/{items[0]['id']}").json()
    assert got["change"]["says"].startswith("One new code") and "P0420" in str(got["change"]["rows"])
    page = c.get(f"/api/report/{items[0]['id']}?form=html")
    assert "P0420" in page.text and "script-src" not in page.headers["content-security-policy"] and "default-src 'none'" in page.headers["content-security-policy"]


def test_a_name_with_tags_in_it_stays_a_name(tool, gear):
    c = tool(gear(fake.Car(vin=VIN)))
    c.go()
    c.post("/api/cars", json={"op": "name", "id": 1, "name": "<script>alert(1)</script>"})
    ident = c.get("/api/cars/1").json()["items"][0]["id"]
    assert "<script>" not in c.get(f"/api/report/{ident}?form=html").text


def test_a_note_on_a_code_stays_with_the_car(tool, gear):
    c = tool(gear(fake.Car(vin=VIN)))
    c.go()
    c.post("/api/code", json={"code": "P0171", "note": "Split hose behind the air box"})
    assert c.get("/api/health").json()["scan"]["notes"] == {"P0171": "Split hose behind the air box"}
    assert c.get("/api/code/p0171").json()["note"].startswith("Split") and c.get("/api/code/C0035-13").json()["kind"] == "open circuit"
    assert c.get("/api/code/XYZ").status_code == 400


def test_forgetting_a_car(tool, gear):
    c = tool(gear(fake.Car(vin=VIN)))
    c.go()
    assert c.post("/api/cars", json={"op": "forget", "id": 1}).status_code == 409
    c.post("/api/disconnect", json={})
    c.post("/api/cars", json={"op": "forget", "id": 1})
    assert c.get("/api/cars").json()["cars"] == []


# At the door --------------------------------------------------------------------------------------------------------

def test_another_sites_page_cannot_act(tool, gear):
    c = tool(gear(fake.Car(vin=VIN)), writes=True)
    r = c.post("/api/connect", json={"id": "a"}, headers={"origin": "https://example.com"})
    assert r.status_code == 403 and c.state()["state"] == "idle"


@pytest.mark.parametrize("path, body", [
    ("/api/connect", {"id": 5}), ("/api/connect", {}), ("/api/live", {"keys": "0C"}), ("/api/live", {"keys": ["zz"]}), ("/api/cars", {"op": "name", "id": "1"}), ("/api/cars", {"op": "name", "id": True}), ("/api/snapshots", {"op": "note", "id": -1}),
    ("/api/dbc", {"name": "../../etc/passwd"}), ("/api/settings", {"us": "yes"}), ("/api/clear", {"op": "boom"}), ("/api/recordings/delete", {"name": "../vehicle.db"}), ("/api/code", {"code": "P01", "note": "x"}), ("/api/engine", {"on": True}),
])
def test_bad_input(tool, gear, path, body):
    r = tool(gear(fake.Car(vin=VIN)), writes=True).post(path, json=body)
    assert 400 <= r.status_code < 500 and "Traceback" not in r.text


def test_pages_and_the_demo(tool, gear):
    c = tool(gear(fake.Car(vin=VIN)))
    for path in ("/", "/panel", "/panel?demo=1"):
        assert "panel-base.js" in c.get(path).text
    s = c.get("/demo/api/state").json()
    assert s["demo"] and s["writes"] and len(s["found"]) == 2
    assert [x["name"] for x in c.get("/demo/api/cars").json()["cars"]][-1] == "The Old Toyota"
    assert c.get("/api/cars").json()["cars"] == [], "the demo's cars are not mine"
    assert c.get("/api/shop").json()["items"][0]["best"]


# What is plugged in ---------------------------------------------------------------------------------------------------

def test_finding_adapters(tmp_path):
    def usb(where, ident, product=""):
        where.mkdir(parents=True)
        for name, text in zip(("idVendor", "idProduct", "product"), (*ident.split(":"), product)):
            (where / name).write_text(text + "\n")
    for iface, kind in (("can0", "280"), ("eth0", "1")):
        (tmp_path / "sys/class/net" / iface).mkdir(parents=True)
        (tmp_path / "sys/class/net" / iface / "type").write_text(kind + "\n")
    usb(tmp_path / "usb/can", "1d50:606f")
    (tmp_path / "sys/class/net/can0/device").symlink_to(tmp_path / "usb/can")
    (tmp_path / "dev").mkdir()
    for tty, ident, product in (("ttyACM0", "16d0:117e", "CANable2 b158aa7"), ("ttyUSB0", "1a86:7523", "USB Serial"), ("ttyUSB1", "0403:6015", "OBDLink SX"), ("ttyACM1", "2341:0043", "Uno")):
        usb(tmp_path / "usb" / tty, ident, product)
        (tmp_path / "sys/class/tty" / tty).mkdir(parents=True)
        (tmp_path / "sys/class/tty" / tty / "device").symlink_to(tmp_path / "usb" / tty)
        (tmp_path / "dev" / tty).write_text("")
    got = [(a["id"], a["kind"], a["sure"]) for a in real.Gear(root=tmp_path).found()]
    assert got == [("can0", "can", True), ("ttyACM0", "slcan", True), ("ttyUSB1", "elm", True), ("ttyUSB0", "elm", False)]
    assert real.Gear(root=tmp_path / "nothing").found() == []


def test_the_helper_does_two_fixed_things():
    ways = canlink.commands({"op": "up", "iface": "can0", "bitrate": 500000, "listen_only": False, "one_shot": True})
    assert ways[0][0] == ["ip", "link", "set", "can0", "down"] and ways[0][2] == ["ip", "link", "set", "can0", "up"]
    first = ways[0][1]
    assert first[first.index("sample-point") + 1] == "0.800" and first[first.index("listen-only") + 1] == "off" and first[first.index("one-shot") + 1] == "on" and first[first.index("restart-ms") + 1] == "0"
    assert all("listen-only" in w[1] for w in ways), "no way of doing it forgets to only listen"
    assert canlink.commands({"op": "down", "iface": "can0"}) == [[["ip", "link", "set", "can0", "down"]]]


@pytest.mark.parametrize("request_", [{"op": "up", "iface": "eth0", "bitrate": 500000}, {"op": "down", "iface": "can0;reboot"}, {"op": "down", "iface": "can0\n"}, {"op": "up", "iface": "can0", "bitrate": 12345}, {"op": "delete", "iface": "can0"}, {}])
def test_everything_else_is_refused(request_, tmp_path):
    ran = []
    assert "error" in canlink.act(request_, run=lambda *a, **k: ran.append(a), root=tmp_path) and ran == []


def test_an_adapter_that_cannot_do_one_shot_still_works(tmp_path):
    import subprocess
    (tmp_path / "sys/class/net/can0").mkdir(parents=True)
    (tmp_path / "sys/class/net/can0/type").write_text("280\n")

    def run(argv, **kw):
        bad = "one-shot" in argv or "sample-point" in argv
        return subprocess.CompletedProcess(argv, 2 if bad else 0, "", "RTNETLINK answers: Operation not supported\n" if bad else "")
    assert canlink.act({"op": "up", "iface": "can0", "bitrate": 500000}, run=run, root=tmp_path) == {"ok": True}


def test_reading_what_an_interface_is_set_to():
    import json
    import subprocess
    row = [{"ifname": "can0", "flags": ["NOARP", "UP", "LOWER_UP"], "linkinfo": {"info_kind": "can", "info_data": {"ctrlmode": ["LISTEN-ONLY"], "state": "ERROR-ACTIVE", "berr_counter": {"tx": 0, "rx": 3}, "restart_ms": 0, "bittiming": {"bitrate": 500000, "sample_point": "0.800"}}}}]
    got = canlink.state("can0", run=lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps(row), ""))
    assert got == {"up": True, "bitrate": 500000, "listen_only": True, "state": "ERROR-ACTIVE", "tx": 0, "rx": 3}
    assert canlink.state("can0", run=lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "no")) == {} and canlink.state("eth0") == {}

