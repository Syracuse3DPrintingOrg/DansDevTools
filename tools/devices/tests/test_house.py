"""Finding devices, telling how they do, and using one."""
import time

import pytest

from smart_devices import doctor, house, pretend, wire
from smart_devices.door import Thing
from smart_devices.kinds import DRIVERS, Cannot
from smart_devices.wire import Trouble

from conftest import run


def test_a_search_finds_every_kind_and_names_it(bench):
    async def go():
        b = bench(*pretend.house().devices)
        await b.find()
        rows = {r["title"]: r for r in b.house.listing()}
        assert len(rows) == 23 and {r["kind"] for r in rows.values()} == set(DRIVERS)
        assert rows["Coffee Machine"]["model"] == "Shelly Plus Plug US" and rows["Coffee Machine"]["newer"] == "1.7.6"
        assert rows["Office Lamp"]["locked"] and rows["Office Lamp"]["chip"] == "Password" and rows["Office Lamp"]["model"] == "Shelly Plus Plug S"
        assert rows["Garage Door"]["state"] == "Closed" and rows["Kitchen Blind"]["state"] == "55% Open"
        assert rows["Space Heater"]["careful"] and rows["Fridge"]["careful"] and not rows["Desk Strip"]["careful"]
        assert rows["Hall Motion"]["firmware"] == "2026.11.1"
        assert not b.house.new                          # the first search finds nothing new: it finds everything
        await b.find()
        assert len(b.house.things) == 23 and b.house.progress["says"] == "Nothing new."
        assert not b.changed
    run(go())


def test_two_hundred(bench):
    async def go():
        b = bench()
        b.world.devices, b.world.subnet = pretend.street(200).devices, "198.18.0.0/22"
        await b.find()
        t0 = time.perf_counter()
        rows = b.house.listing()
        assert len(rows) == 200 and time.perf_counter() - t0 < 0.5
        assert b.tool.summary()["text"].startswith("200 devices")
    run(go())


def test_an_address_given_to_another_device(bench, allow):
    """The router gives a plug's address to another plug. What is meant for the first must not reach the second."""
    async def go():
        a, z = pretend.Shelly2("192.0.2.20", "020000000001", name="Fan"), pretend.Shelly2("192.0.2.21", "020000000002", name="Freezer")
        b = bench(a, z)
        await b.find()
        fan = b.house.get("020000000001")
        a.off, z.ip = True, "192.0.2.20"
        fan.looked = 0
        with pytest.raises(Trouble, match="Freezer is at its address"):
            await b.house.act(fan, "switch:0", "off")
        assert not b.changed and z.s["state"]["switch:0"]["output"]
        assert fan.ip == "" and b.house.get("020000000002").ip == "192.0.2.20"
        a.off, a.ip = False, "192.0.2.50"
        await b.find()
        assert fan.ip == "192.0.2.50" and not fan.error
    run(go())


def test_what_it_said_is_read_back(bench, allow):
    async def go():
        plug = pretend.Shelly2("192.0.2.20", "020000000001", name="Fan", on=False)
        b = bench(plug)
        await b.find()
        t = b.at("192.0.2.20")
        assert (await b.house.act(t, "switch:0", "on"))["on"]
        plug.lies.add("switch:0")
        with pytest.raises(Trouble, match="still on"):
            await b.house.act(t, "switch:0", "off")
        plug.lies.clear()
        plug.refuse.add("switch:0")
        with pytest.raises(Exception, match="Overpower"):
            await b.house.act(t, "switch:0", "off")
    run(go())


@pytest.mark.parametrize("make, control, verb, value, look", [
    (lambda: pretend.Shelly1("192.0.2.20", "020000000001", outputs=0, lights=1, type="SHDM-2"), "light:0", "level", 25, lambda d: d.s["lights"][0]["brightness"] == 25),
    (lambda: pretend.Shelly1("192.0.2.20", "020000000001", mode="roller", outputs=2, type="SHSW-25"), "roller:0", "position", 70, lambda d: d.s["roller"]["current_pos"] == 70),
    (lambda: pretend.Shelly2("192.0.2.20", "020000000001", parts=("rgbw:0",)), "rgbw:0", "rgb", [9, 8, 7], lambda d: d.s["state"]["rgbw:0"]["rgb"] == [9, 8, 7]),
    (lambda: pretend.Shelly2("192.0.2.20", "020000000001", parts=("cover:0",)), "cover:0", "open", None, lambda d: d.s["state"]["cover:0"]["current_pos"] == 100),
    (lambda: pretend.Tasmota("192.0.2.20", "020000000001", power=("ON", "OFF")), "power:2", "on", None, lambda d: d.s["power"] == ["ON", "ON"]),
    (lambda: pretend.Tasmota("192.0.2.20", "020000000001", light={"dimmer": 60, "color2": [1, 2, 3], "ct": 300}), "power:", "kelvin", 4000, lambda d: d.s["light"]["ct"] == 250),
    (lambda: pretend.Wled("192.0.2.20", "020000000001"), "light", "level", 40, lambda d: d.s["state"]["bri"] == 102),
    (lambda: pretend.Wled("192.0.2.20", "020000000001"), "effect", "pick", "Rainbow", lambda d: d.s["state"]["seg"][0]["fx"] == 4),
    (lambda: pretend.Kasa("192.0.2.20", "020000000001", outlets=("A", "B")), "child:8001", "on", None, lambda d: [k["state"] for k in d.s["kids"]] == [1, 1]),
    (lambda: pretend.Govee("192.0.2.20", "020000000001"), "light", "rgb", [5, 6, 7], lambda d: d.s["color"] == {"r": 5, "g": 6, "b": 7}),
    (lambda: pretend.Esphome("192.0.2.20", "020000000001", entities=[pretend.entity("switch/Desk Lamp", "OFF", False)]), "switch/Desk Lamp", "on", None, lambda d: d.s["entities"]["switch/Desk Lamp"]["value"]),
    (lambda: pretend.Esphome("192.0.2.20", "020000000001", old=True, entities=[pretend.entity("switch/Desk Lamp", "OFF", False)]), "switch-desk_lamp", "on", None, lambda d: d.s["entities"]["switch/Desk Lamp"]["value"]),
    (lambda: pretend.Esphome("192.0.2.20", "020000000001", entities=[pretend.entity("number/Run Time", "10.50", "10.50", "s", min_value="1", max_value="60", step="0.5")]), "number/Run Time", "set", 12.5, lambda d: d.s["entities"]["number/Run Time"]["value"] == "12.5")])
def test_each_kind_does_as_it_is_told(bench, allow, make, control, verb, value, look):
    async def go():
        d = make()
        b = bench(d)
        await b.find()
        await b.house.act(b.at("192.0.2.20"), control, verb, value)
        assert look(d) and len(b.changed) == 1
    run(go())


def test_nonsense_is_refused_before_it_is_sent(bench, allow):
    async def go():
        b = bench(*pretend.house().devices)
        await b.find()
        for t in b.house.things.values():
            for c in t.view.get("controls", []):
                for verb, value in (("explode", None), ("level", 900), ("level", "50"), ("rgb", [1, 2]), ("rgb", [1, 2, 999]), ("position", -4), ("pick", "../x"), ("set", float("nan")), ("kelvin", 10)):
                    if (c["type"], verb) in (("light", "level"),) and value == "50":
                        continue
                    with pytest.raises(Cannot):
                        DRIVERS[t.kind].act(t.view, c, verb, value)
        assert not b.changed
    run(go())


def test_which_controls_are_asked_about(bench):
    async def go():
        b = bench(*pretend.house().devices)
        await b.find()
        ask = lambda title, verb: b.house.question(*(lambda t: (t, t.view["controls"][0]))(next(t for t in b.house.things.values() if b.house.title(t) == title)), verb, None)    # noqa: E731
        assert "1,2" in ask("Space Heater", "off") and "heat" in ask("Space Heater", "off").lower()
        assert ask("Garage Door", "open").startswith("Open Garage Door?") and ask("Garage Door", "stop") == ""
        assert ask("Desk Strip", "off") == ""
        fan = next(t for t in b.house.things.values() if b.house.title(t) == "Box Fan")
        assert not b.house.question(fan, fan.view["controls"][0], "off", None)
        fan.careful = True
        assert "Turn off Box Fan?" in b.house.question(fan, fan.view["controls"][0], "off", None)
        heater = next(t for t in b.house.things.values() if b.house.title(t) == "Space Heater")
        heater.careful = False                          # a person's word goes before the guess, but a big load still asks
        assert "drawing" in b.house.question(heater, heater.view["controls"][0], "off", None)
        green = next(t for t in b.house.things.values() if b.house.title(t) == "Greenhouse")
        reset = next(c for c in green.view["controls"] if c["name"] == "Factory Reset")
        assert "erase" in b.house.question(green, reset, "press", None)
    run(go())


def test_passwords_stay_with_their_address(bench):
    async def go():
        d = pretend.Shelly2("192.0.2.20", "020000000001", name="Lamp", password="right-one")
        b = bench(d)
        await b.find()
        t = b.house.get("020000000001")
        assert t.locked
        b.tool.vault.set(f"{t.key}:web", t.at.origin, "right-one")
        await b.house.look(t, deep=True)
        assert not t.error and t.view["password"] is True
        sent = []
        real = b.world.carry

        async def spy(at, ask, auth=None, told=None):
            sent.append((at.ip, auth))
            return await real(at, ask, auth, told)
        b.world.carry = spy
        d.ip = "192.0.2.99"
        await b.find()
        assert t.ip == "192.0.2.99" and t.locked
        assert not [x for x in sent if x[1] and x[0] != "192.0.2.20"]       # the password did not follow by itself
        b.tool.vault.move(f"{t.key}:web", t.at.origin)
        await b.house.look(t, deep=True)
        assert not t.locked
    run(go())


def test_a_wrong_password_is_tried_once(bench):
    async def go():
        d = pretend.Tasmota("192.0.2.20", "020000000001", name="Lamp", password="right-one")
        b = bench(d)
        await b.find()
        t = b.at("192.0.2.20")
        b.tool.vault.set(f"{t.key}:web", t.at.origin, "wrong-one")
        t.locked = False
        tries = []
        real = b.world._sign
        b.world._sign = lambda dev, ask, auth: tries.append(auth) or real(dev, ask, auth)
        await b.house.look(t, deep=True)
        assert t.locked and len([x for x in tries if x]) == 1 and "wrong" in t.error
        for _ in range(3):
            await b.house.look(t)
        assert len([x for x in tries if x]) == 1 and "wrong" in t.error             # and not again until somebody types another
    run(go())


def thing(**view):
    t = Thing("020000000001", "shelly2", "192.0.2.20")
    from smart_devices.kinds import view as empty
    t.view = empty(**view)
    return t


def test_restarts_are_counted_and_ours_are_not():
    t, now = thing(uptime=5000), time.time()
    house.House._started(t, now)
    assert not doctor.restarts(t)                       # when it was first seen is not a restart
    for i in range(1, 4):
        t.view["uptime"] = 10
        house.House._started(t, now + i * 600)
    assert len(doctor.restarts(t, now + 2000)) == 3
    t.expected = now + 2990
    t.view["uptime"] = 5
    house.House._started(t, now + 3000)
    assert len(doctor.restarts(t, now + 3000)) == 3     # this tool did that one
    found = doctor.findings(t, "", True)
    assert "restarted 3 times" in found[0]["title"]
    t = thing(uptime=1000, boots=10)                    # Tasmota counts them itself
    house.House._started(t, now)
    t.view.update(uptime=30, boots=14)
    house.House._started(t, now + 3600)
    assert len(doctor.restarts(t, now + 3600)) == 4


def test_versions_and_words():
    assert doctor.older("1.4.4", "1.7.6") and doctor.older("2026.9.1", "2026.12.0") and doctor.older("16.0.0-beta1", "16.0.0")
    assert not doctor.older("1.7.6", "1.7.6") and not doctor.older("", "1") and not doctor.older("16.1.0", "16.0.9")
    assert doctor.signal(-83) == ("Very Weak", "bad") and doctor.signal(None) == ("", "")
    t = thing(signal=-83, faults=["It is too hot and has switched off."], cloud="connected", password=False, web=True, offers=["password"], clock=False)
    t.signals = [-68.0, -71.0, -69.0]                   # one reading past the limit is no fault
    assert not [f for f in doctor.findings(t, "", True) if f["chip"] == "Weak Signal"]
    t.signals = []
    found = doctor.findings(t, "2.0.0", True)
    assert [f["tone"] for f in found] == ["bad", "bad", "warn", "power", "", ""]
    assert doctor.says(t, found) == ("bad", "It is too hot and has switched off.", "2 more things below")


def test_ranges():
    assert wire.parse_range("192.168.1.40") == ["192.168.1.40"] and len(wire.parse_range("10.0.0.0/24")) == 254
    assert wire.parse_range("192.168.1.10-12") == ["192.168.1.10", "192.168.1.11", "192.168.1.12"]
    for bad in ("8.8.8.0/24", "10.0.0.0/8", "192.168.1.9-192.168.1.2", "192.167.255.250-192.168.0.4", "169.254.1.1", "0.0.0.1", "240.0.0.1", "example.com", "", "192.168.1.1; reboot", "127.0.0.1"):
        with pytest.raises(Trouble):
            wire.parse_range(bad)


def test_what_a_real_house_taught(bench):
    """Answers seen from real devices that the documents do not mention."""
    async def go():
        strip = pretend.Wled("192.0.2.22", "020000000003")
        strip.s["cfg"]["def"] = {"ps": 4, "on": False, "bri": 128}
        strip.s["presets"]["4"] = {"on": False, "n": "Boot off"}
        b = bench(pretend.Shelly1("192.0.2.20", "020000000001", type="SHSW-1"), pretend.Tasmota("192.0.2.21", "020000000002"), strip)
        await b.find()
        one, tas, wled = (b.at(f"192.0.2.2{i}").view for i in range(3))
        assert one["watts"] is None and not [r for r in one["readings"] if r["name"] == "Power"]     # a Shelly 1 gives a meter it does not have
        assert tas["address"] == {"mode": "dhcp"}                                                    # "(IP unset) (192.0.2.21)"
        assert wled["settings"]["power_on"] == "off" and not wled["notes"] and wled["clock"] is None    # a boot preset that keeps it dark
        strip.s["presets"]["4"]["on"] = True
        await b.house.look(b.at("192.0.2.22"), deep=True)
        assert b.at("192.0.2.22").view["settings"]["power_on"] == "preset"
    run(go())
