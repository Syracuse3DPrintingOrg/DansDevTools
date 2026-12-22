"""Settings, firmware and backups: done, read back, and said as it is."""
import json
import time

import pytest

from smart_devices import firmware, pretend, work, zones
from smart_devices.kinds import DRIVERS, Cannot

from conftest import run

ALL = {"name": "Lamp", "power_on": "last", "tz": "America/New_York", "cloud": False, "mqtt": {"on": True, "host": "broker.example.com", "port": 1883, "user": "lamp", "password": "mqtt-secret"}, "password": "device-pass",
       "address": {"mode": "static", "ip": "192.0.2.77", "mask": "255.255.255.0", "gateway": "192.0.2.1", "dns": "192.0.2.1"}}


def words(job, n=0):
    return {s["id"]: s["state"] for s in job.rows[n]["steps"]}


@pytest.mark.parametrize("make, want", [
    (lambda: pretend.Shelly1("192.0.2.20", "020000000001"), dict.fromkeys(ALL, "changed")),
    (lambda: pretend.Shelly2("192.0.2.20", "020000000001", version="1.7.6"), {**dict.fromkeys(ALL, "changed"), "power_on": "same"}),
    (lambda: pretend.Tasmota("192.0.2.20", "020000000001"), {**dict.fromkeys(ALL, "changed"), "cloud": "none", "power_on": "same"}),
    (lambda: pretend.Wled("192.0.2.20", "020000000001"), {**dict.fromkeys(ALL, "changed"), "cloud": "none", "password": "none", "power_on": "none"})])
def test_everything_at_once(bench, allow, make, want):
    """A whole recipe with a fixed address: each setting is on the device afterwards, and the report says so."""
    async def go():
        d = make()
        b = bench(d)
        await b.find()
        t = b.house.get("020000000001")
        job = await b.work(b.tool.work.setup({t.key: dict(ALL)}))
        assert words(job) == want, job.rows
        assert job.tone == "ok" and d.ip == "192.0.2.77" and t.ip == "192.0.2.77" and not t.error
        assert b.house.title(t) == "Lamp" and t.view["address"]["mode"] == "static"
        if want["password"] == "changed":       # it wants one now, and the one it was given went along
            assert d.password and t.view["password"] is True and not t.locked
            t.asks_password = False
            assert not (await b.house.look(t, deep=True)).error
        assert t.view["mqtt"]["server"] == "broker.example.com:1883" and t.view["mqtt"]["user"] == "lamp"
        again = await b.work(b.tool.work.setup({t.key: {k: v for k, v in ALL.items() if k != "password"}}))
        assert not {"refused", "kept", "changed"} & set(words(again).values()), again.rows
        said = json.dumps([job.view(), b.tool.store.history()])
        assert "mqtt-secret" not in said and "device-pass" not in said
    run(go())


@pytest.mark.parametrize("make", [lambda: pretend.Shelly1("192.0.2.20", "020000000001"), lambda: pretend.Shelly2("192.0.2.20", "020000000001"), lambda: pretend.Tasmota("192.0.2.20", "020000000001")])
def test_refusals_and_lies_are_told_apart(bench, allow, make):
    async def go():
        d = make()
        d.refuse, d.lies = {"tz"}, {"power_on", "password"}
        b = bench(d)
        await b.find()
        job = await b.work(b.tool.work.setup({"020000000001": {"name": "Lamp", "power_on": "on", "tz": "Europe/London", "password": "device-pass"}}))
        assert words(job) == {"name": "changed", "power_on": "kept", "tz": "refused", "password": "kept"}, job.rows
        assert job.tone == "bad" and job.rows[0]["says"] == "1 setting changed, 3 not"
        assert not b.tool.vault.has("020000000001:web")
    run(go())


def test_an_address_that_does_not_take(bench, allow):
    async def go():
        d = pretend.Shelly2("192.0.2.20", "020000000001", name="Lamp")
        d.lies = {"address"}
        b = bench(d)
        await b.find()
        real = b.house.back

        async def back(t, ip="", seconds=1, went=None):         # not a minute and a half
            return await real(t, ip, 0.2, went)
        b.house.back = back
        job = await b.work(b.tool.work.setup({"020000000001": {"address": ALL["address"]}}))
        step = job.rows[0]["steps"][0]
        assert step["state"] == "kept" and "still answers at its old address" in step["says"]
        assert b.house.get("020000000001").ip == "192.0.2.20"
    run(go())


def test_the_report_names_what_was_there_before(bench, allow):
    async def go():
        b = bench(pretend.Shelly2("192.0.2.20", "020000000001", name="Old"))
        await b.find()
        t = b.at("192.0.2.20")
        plan = work.plan(b.house, t, {"name": "New", "cloud": False, "power_on": "last"})
        assert [(p["id"], p["was"], p["want"], p["state"]) for p in plan] == [("name", "Old", "New", "change"), ("power_on", "Goes back to how it was", "Goes back to how it was", "same"), ("cloud", "On", "Off", "change")]
        assert not b.changed
    run(go())


# Firmware ------------------------------------------------------------------------------------------------------


def three():
    return [pretend.Shelly2(f"192.0.2.2{i}", f"02000000000{i}", name=f"Plug {i}", newer="1.7.6") for i in (1, 2, 3)]


def test_updates_go_one_after_another(bench, allow):
    async def go():
        b = bench(*three())
        await b.find()
        job = await b.work(b.tool.work.update([f"02000000000{i}" for i in (1, 2, 3)]))
        assert [r["state"] for r in job.rows] == ["ok"] * 3 and job.says == "3 of 3 updated."
        assert [r["now"] for r in job.rows] == ["1.7.6"] * 3 and [d.version for d in b.world.devices] == ["1.7.6"] * 3
        assert b.house.get("020000000001").flashed == time.strftime("%Y-%m-%d")
        from smart_devices import doctor
        assert not doctor.restarts(b.house.get("020000000001"))
    run(go())


@pytest.mark.parametrize("trouble, says", [("stays_down", "has not come back"), ("old_again", "came back with the old firmware")])
def test_updates_stop_at_the_first_that_goes_wrong(bench, allow, trouble, says):
    async def go():
        plugs = three()
        setattr(plugs[1], trouble, True)
        b = bench(*plugs)
        await b.find()
        job = await b.work(b.tool.work.update([f"02000000000{i}" for i in (1, 2, 3)]))
        assert [r["state"] for r in job.rows] == ["ok", "bad", "skip"], job.rows
        assert says in job.rows[1]["says"] and "Plug 2" in job.rows[2]["says"]
        assert plugs[2].version == "1.4.4" and not [c for c in b.changed if c[0] == "192.0.2.23"]
        assert b.tool.summary()["alerts"][0]["title"] == "A firmware update stopped"
    run(go())


def test_firmware_files(bench, allow):
    async def go():
        tas, node, strip = pretend.Tasmota("192.0.2.20", "020000000001", name="Lamp"), pretend.Esphome("192.0.2.21", "020000000002", host="greenhouse", web=False, ota="node-pass"), pretend.Wled("192.0.2.22", "020000000003", version="0.15.0")
        b = bench(tas, node, strip)
        await b.find()
        job = await b.work(b.tool.work.update(["020000000001"], "tasmota.bin"))
        assert job.tone == "ok" and tas.version == "16.1.0", job.rows
        job = await b.work(b.tool.work.update(["020000000002"], "greenhouse.ota.bin"))
        assert job.tone == "bad" and "password" in job.rows[0]["says"] and not node.flashed
        t = b.house.get("020000000002")
        b.tool.vault.set(f"{t.key}:ota", t.at.origin, "node-pass")
        job = await b.work(b.tool.work.update(["020000000002"], "greenhouse.ota.bin"))
        assert job.tone == "ok" and node.flashed and job.rows[0]["now"] == "2026.12.2", job.rows
        job = await b.work(b.tool.work.update(["020000000003"]))        # this one the tool fetches and hands over
        assert job.tone == "ok" and strip.version == "16.0.1", job.rows
    run(go())


def test_the_upgrade_page_comes_first(bench, allow):
    """Tasmota says yes to a file it was not ready for, and drops it."""
    async def go():
        tas = pretend.Tasmota("192.0.2.20", "020000000001")
        b = bench(tas)
        await b.find()
        asks = DRIVERS["tasmota"].upload(b.at("192.0.2.20").view, b.at("192.0.2.20"), "f.bin", b"\xe9" * 9000)
        assert [a.path for a in asks] == ["/up", "/u2"]
        await b.door.change(b.at("192.0.2.20"), asks[1])
        assert tas.version == "13.4.0"
    run(go())


def esp(chip=0, entry=0x40081234, project=b"kitchen", mark=b"esphome", table=False):
    data = bytearray(b"\xe9\x03\x02\x20" + entry.to_bytes(4, "little") + bytes(4) + chip.to_bytes(2, "little") + bytes(18) + (0xABCD5432).to_bytes(4, "little") + bytes(12) + b"2026.12.2".ljust(32, b"\0") + project.ljust(32, b"\0") + mark + bytes(90000))
    if table:
        data[0x8000:0x8002] = b"\xaa\x50"
    return bytes(data)


def test_what_a_file_is():
    f = firmware.read("a.bin", esp(5))
    assert (f["chip"], f["program"], f["project"], f["version"]) == ("ESP32-C3", "ESPHome", "kitchen", "2026.12.2")
    assert firmware.read("a.bin", esp(entry=0x40100154, mark=b"Tasmota"))["chip"] == "ESP8266"
    for bad in (b"", b"PK\x03\x04" + bytes(90000), b"\xff" * 0x1000 + b"\xe9" + bytes(90000), esp(table=True), b"\x1f\x8b" + bytes(90000)):
        with pytest.raises(Cannot):
            firmware.read("a.bin", bad)


def test_a_file_for_another_device(bench):
    async def go():
        b = bench(pretend.Tasmota("192.0.2.20", "020000000001"), pretend.Esphome("192.0.2.21", "020000000002", host="greenhouse", platform="ESP32", web=False), pretend.Wled("192.0.2.22", "020000000003", arch="ESP32-S3"))
        await b.find()
        small, node, strip = (b.at(f"192.0.2.2{i}") for i in range(3))
        for f, t in ((esp(mark=b"Tasmota"), small), (esp(entry=0x40100154), node), (esp(0, mark=b"WLED"), strip)):
            with pytest.raises(Cannot, match="This file is for an"):
                firmware.suits(firmware.read("a.bin", f), t)
        assert "built for kitchen" in firmware.suits(firmware.read("a.bin", esp()), node)[0]
        assert not firmware.suits(firmware.read("a.bin", esp(project=b"greenhouse")), node)
        assert "lose its settings" in firmware.suits(firmware.read("a.bin", esp(mark=b"WLED")), node)[0]
    run(go())


def test_firmware_comes_from_known_places_only():
    import urllib.error
    for url in ("http://github.com/x", "https://github.com.example.com/x", "https://user@github.com/x", "https://192.0.2.1/x", "https://github.com:8443/x"):
        with pytest.raises(urllib.error.URLError):
            firmware.fetch(url)


def test_a_damaged_download_is_not_used(bench):
    async def go():
        b = bench()
        b.tool.releases.kept["wled"]["files"]["WLED_16.0.1_ESP32.bin"]["sha256"] = "00" * 32
        with pytest.raises(Exception, match="did not arrive whole"):
            await b.tool.releases.wled("ESP32")
        with pytest.raises(Cannot):
            await b.tool.releases.wled("ESP32_Nonsense")
    run(go())


# Backups ----------------------------------------------------------------------------------------------------------


def test_save_compare_and_put_back(bench, allow):
    async def go():
        plug, strip, tas, node = pretend.Shelly2("192.0.2.20", "020000000001", name="Lamp", cloud=False), pretend.Wled("192.0.2.21", "020000000002", name="Strip"), pretend.Tasmota("192.0.2.22", "020000000003", name="Fridge"), \
            pretend.Esphome("192.0.2.23", "020000000004", entities=[pretend.entity("number/Run Time", "10", "10", "s", min_value="1", max_value="60", step="1"), pretend.entity("switch/Relay", "ON", True)])
        old = pretend.Shelly1("192.0.2.24", "020000000005", name="Heater")
        b = bench(plug, strip, tas, node, old)
        await b.find()
        job = await b.work(b.tool.work.backup([t.key for t in b.house.things.values()]))
        assert job.tone == "ok" and len(b.tool.store.backups()) == 5 and not b.changed
        plug.s["config"]["sys"]["device"]["name"] = "Changed"
        plug.s["config"]["switch:0"]["initial_state"] = "on"
        strip.s["cfg"]["def"]["on"], strip.s["presets"]["1"]["n"] = False, "Gone"
        node.s["entities"]["number/Run Time"].update(value="55", state="55")
        old.s["relays"][0]["default_state"] = "on"
        for key, d in (("020000000001", plug), ("020000000002", strip), ("020000000003", tas), ("020000000004", node), ("020000000005", old)):
            t = await b.house.look(b.house.get(key), deep=True)
            saved = b.tool.store.backup(b.tool.store.backups(key)[0]["id"])
            now = json.loads(json.dumps(await DRIVERS[t.kind].backup(b.door, t)))
            loud = [x for x in work.differences(saved["config"], now) if not x["quiet"]]
            assert loud if key != "020000000003" else not loud, (key, loud)
            job = await b.work(b.tool.work.restore(t, saved))
            assert job.tone == "ok", job.rows
        assert plug.s["config"]["sys"]["device"]["name"] == "Lamp" and plug.s["config"]["switch:0"]["initial_state"] == "restore_last"
        assert strip.s["cfg"]["def"]["on"] is True and strip.s["uploaded"] and "restored" in tas.s
        assert node.s["entities"]["number/Run Time"]["value"] == "10" and node.s["entities"]["switch/Relay"]["value"] is True      # a switch is never thrown by a restore
        assert old.s["relays"][0]["default_state"] == "off"
    run(go())


def test_no_secret_in_a_backup_of_the_first_generation(bench):
    async def go():
        b = bench(pretend.Shelly1("192.0.2.20", "020000000001"))
        await b.find()
        got = await DRIVERS["shelly1"].backup(b.door, b.at("192.0.2.20"))
        assert "pin_code" not in got and "key" not in got["wifi_ap"]
    run(go())


def test_time_zones():
    assert zones.tasmota("EST5EDT,M3.2.0,M11.1.0") == ["TimeStd 0,1,11,1,2,-300", "TimeDst 0,2,3,1,2,-240", "Timezone 99"]
    assert zones.tasmota("AEST-10AEDT,M10.1.0,M4.1.0/3") == ["TimeStd 1,1,4,1,3,600", "TimeDst 1,1,10,1,2,660", "Timezone 99"]
    assert zones.tasmota("CET-1CEST,M3.5.0,M10.5.0/3") == ["TimeStd 0,0,10,1,3,60", "TimeDst 0,0,3,1,2,120", "Timezone 99"]
    assert zones.tasmota("IST-5:30") == ["Timezone +05:30"] and zones.tasmota("<-02>2<-01>,M3.5.0/-1,M10.5.0/0") == [] and zones.tasmota("nonsense; Reset 1") == []
    for bad in ("../../etc/passwd", "America/Nowhere", "", "/etc/localtime"):
        assert not zones.known(bad)
