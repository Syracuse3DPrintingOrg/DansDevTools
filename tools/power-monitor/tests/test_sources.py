import json
import time

import pytest

from benchkit.vedirect import make_block
from conftest import Given
from power_monitor import channels, drivers
from power_monitor.drivers import net
from power_monitor.drivers.mqtt import MqttDriver, Waiting, extract
from power_monitor.drivers.serialdev import LineError, ScpiDriver, VeDirectDriver


def ctx(**secrets):
    return drivers.Context({}, vault=Given(**secrets))


def cfg(kind, **extra):
    return channels.check({"type": kind, "id": "dev", **extra}, {})


def values(rd):
    return {k: v["value"] for k, v in rd.values.items()}


# Channel settings ------------------------------------------------------------------

def test_channel_settings_are_checked_at_the_door():
    good = cfg("shelly", host="192.0.2.10", gen=2)
    assert good["host"] == "192.0.2.10" and good["interval"] >= 1
    for bad in ({"type": "shelly", "id": "x", "host": "http://192.0.2.1/"}, {"type": "shelly", "id": "x", "host": "a b"},
                {"type": "shelly", "id": "Bad Id", "host": "192.0.2.1"}, {"type": "nope", "id": "x"},
                {"type": "ina2xx", "id": "x", "interval": 0.05}, {"type": "ina2xx", "id": "x", "address": 0x70},
                {"type": "vedirect", "id": "x", "port": "/etc/passwd"},
                {"type": "vedirect", "id": "x", "port": "/dev/ttyUSB0; rm -rf /"},
                {"type": "homeassistant", "id": "x", "base_url": "http://user:pw@192.0.2.5:8123",
                 "entities": [{"entity_id": "sensor.a", "key": "power"}]},
                {"type": "homeassistant", "id": "x", "base_url": "http://192.0.2.5:8123/api",
                 "entities": [{"entity_id": "sensor.a", "key": "power"}]},
                {"type": "homeassistant", "id": "x", "base_url": "http://192.0.2.5:8123",
                 "entities": [{"entity_id": "../../config", "key": "power"}]},
                {"type": "mqtt", "id": "x", "host": "192.0.2.5", "topics": [{"topic": "a/#", "key": "power"}]},
                {"type": "scpi", "id": "x", "port": "/dev/ttyACM0", "max_voltage": 99},
                {"type": "ads1115-ct", "id": "x", "gain": 3.0},
                {"type": "ina2xx", "id": "x", "shunt_ohms": float("nan")},
                {"type": "modbus", "id": "x", "map": "not-a-map", "port": "/dev/ttyUSB0"}):
        with pytest.raises(channels.ChannelError):
            channels.check(bad, {})
    ha = channels.check({"type": "homeassistant", "id": "ha", "base_url": "https://example.com/",
                         "entities": [{"entity_id": "sensor.plug_power", "key": "power"}]}, {})
    assert ha["base_url"] == "https://example.com"
    assert channels.check({"type": "vedirect", "id": "v", "port": "/dev/serial/by-id/usb-VictronEnergy_BV_VE_Direct_cable_VE1-if00-port0"}, {})


def test_channel_file_holds_no_secrets(tmp_path):
    store = channels.ChannelStore(tmp_path / "channels.json")
    store.save([cfg("esphome", host="192.0.2.7", password="hunter2", token="x")])
    text = (tmp_path / "channels.json").read_text()
    assert "hunter2" not in text and "token" not in text
    assert (tmp_path / "channels.json").stat().st_mode & 0o777 == 0o600
    (tmp_path / "channels.json").write_text(json.dumps({"channels": [{"type": "shelly", "id": "ok", "host": "192.0.2.1"},
                                                                      {"type": "shelly", "id": "BAD"}]}))
    loaded = store.load({})
    assert [c["id"] for c in loaded] == ["ok"] and len(store.problems) == 1


# Plugs and meters on HTTP ----------------------------------------------------------------

def test_shelly_gen1_with_basic_auth(devices):
    devices.password = "plugpw"
    c = cfg("shelly", host="127.0.0.1", http_port=devices.port, gen=1)
    with pytest.raises(net.SourceError, match="401"):
        net.Shelly(c, ctx()).read_sync()
    v = values(net.Shelly(c, ctx(plug_password="plugpw")).read_sync())
    assert v == {"power": 42.5, "energy": 100.0, "temperature": 40.1}     # 6000 watt-minutes


def test_shelly_gen2_with_sha256_digest(devices):
    devices.password = "plugpw"
    rd = net.Shelly(cfg("shelly", host="127.0.0.1", http_port=devices.port, gen=2), ctx(plug_password="plugpw")).read_sync()
    v = values(rd)
    assert v["power"] == 230.4 and v["voltage"] == 121.3 and v["energy"] == 1234.5 and v["frequency"] == 60.0
    assert v["state"] == 1 and rd.faults == ["Over temperature"]


def test_tasmota_and_esphome(devices):
    t = values(net.Tasmota(cfg("tasmota", host="127.0.0.1", http_port=devices.port), ctx()).read_sync())
    assert t == {"power": 15.0, "voltage": 120.0, "current": 0.13, "power-factor": 0.9, "energy": 3210.0}
    devices.password = "pw"
    e = net.EspHome(cfg("esphome", host="127.0.0.1", http_port=devices.port), ctx(plug_password="pw")).read_sync()
    assert values(e) == {"power": 60.5, "voltage": 119.9, "energy": 1500.0}   # Current is absent: skipped
    assert e.values["energy"]["unit"] == "Wh"


def test_iotawatt_status_and_query_with_digest(devices):
    devices.password = "iota"
    c = cfg("iotawatt", host="127.0.0.1", http_port=devices.port, series=["Main"])
    v = values(net.IoTaWatt(c, ctx(iotawatt_password="iota")).read_sync())
    assert v == {"voltage": 121.1, "frequency": 59.98, "input1-power": 512.3, "heat-pump-power": 1500.2,
                 "main-power": 710.5}


def test_home_assistant_is_read_only_and_converts_units(devices):
    c = cfg("homeassistant", base_url=devices.url, entities=[
        {"entity_id": "sensor.plug_power", "key": "power"}, {"entity_id": "sensor.plug_energy", "key": "energy"},
        {"entity_id": "sensor.missing", "key": "other-power"}, {"entity_id": "sensor.bat_soc", "key": "soc"}])
    with pytest.raises(net.SourceError, match="token"):
        net.HomeAssistant(c, ctx()).read_sync()
    rd = net.HomeAssistant(c, ctx(ha_token="ha-secret")).read_sync()
    v = values(rd)
    assert v["power"] == 1250.0 and v["energy"] is None and v["soc"] == 88.0
    assert "sensor.plug_energy is unavailable" in rd.faults
    assert "sensor.missing does not exist in Home Assistant" in rd.faults
    assert devices.ha_methods == []
    assert all(p.startswith("/api/states/") for p in devices.paths)


def test_redirects_are_not_followed(devices):
    with pytest.raises(net.SourceError, match="redirect"):
        net.get_json(devices.url + "/redirect")


def test_a_driver_on_its_own_has_no_secrets(devices, etc):
    (etc / "power-monitor.ha-token").write_text("ha-secret\n")
    c = cfg("homeassistant", base_url=devices.url, entities=[{"entity_id": "sensor.bat_soc", "key": "soc"}])
    with pytest.raises(net.SourceError, match="No Home Assistant token"):
        net.HomeAssistant(c, drivers.Context({})).read_sync()
    assert devices.sent == []


# Kasa, NUT, MQTT ------------------------------------------------------------------------

def test_kasa_local_protocol(kasa):
    rd = net.Kasa(cfg("kasa", host="127.0.0.1", tcp_port=kasa.port), ctx()).read_sync()
    v = values(rd)
    assert v == {"power": pytest.approx(98.7), "voltage": pytest.approx(120.5), "current": pytest.approx(0.83),
                 "energy": 4321.0, "state": 1.0}
    assert rd.info["model"] == "KP115(US)"
    assert kasa.requests[0] == {"system": {"get_sysinfo": {}}, "emeter": {"get_realtime": {}}}


def test_kasa_down_names_the_newer_protocol():
    with pytest.raises(net.SourceError, match="Home Assistant"):
        net.Kasa(cfg("kasa", host="127.0.0.1", tcp_port=1), ctx()).read_sync()


def test_nut(nut):
    rd = net.Nut(cfg("nut", tcp_port=nut.port), ctx()).read_sync()
    v = values(rd)
    assert v["battery-voltage"] == 27.3 and v["soc"] == 97 and v["power"] == 180 and v["state"] == 1
    assert rd.faults == ["On battery", "Low battery"]
    assert rd.info["ups"] == "rack"
    with pytest.raises(net.SourceError, match="UNKNOWN-UPS"):
        net.Nut(cfg("nut", tcp_port=nut.port, ups="other"), ctx()).read_sync()


def test_mqtt_extract():
    assert extract(b'{"ENERGY":{"Power":12.5}}', "ENERGY.Power") == 12.5
    assert extract(b'{"v":[1,2,3]}', "v.2") == 3
    assert extract(b"13.2", "") == 13.2
    assert extract(b'{"state":"ON"}', "state") == 1.0
    assert extract(b"not a number", "") is None
    assert extract(b'{"a":1}', "b") is None


def test_mqtt_against_a_broker(broker):
    c = cfg("mqtt", host="127.0.0.1", tcp_port=broker.port, topics=[
        {"topic": "tele/plug/SENSOR", "path": "ENERGY.Power", "key": "power", "unit": "W"},
        {"topic": "bench/volts", "path": "", "key": "voltage", "unit": "V"}])
    d = MqttDriver(c, ctx())
    try:
        deadline = time.time() + 5
        while True:
            try:
                rd = d.read_sync()
                if all(x["value"] is not None for x in rd.values.values()):
                    break
            except Waiting:
                pass
            assert time.time() < deadline, "no MQTT message"
            time.sleep(0.05)
        assert values(rd) == {"power": 75.5, "voltage": 13.2}
        assert sorted(broker.subscribed) == ["bench/volts", "tele/plug/SENSOR"]
        assert broker.published == []
    finally:
        d.close_sync()


# SCPI supplies and VE.Direct --------------------------------------------------------------

def scpi(fake, model, **extra):
    return ScpiDriver(cfg("scpi", model=model, transport="tcp", host="127.0.0.1", tcp_port=fake.port, **extra), ctx())


def test_korad_reads_and_writes_with_readback(korad):
    d = scpi(korad, "korad-ka3005p", max_voltage=15)
    v = values(d.read_sync())
    assert v == {"voltage": 0.0, "current": 0.0, "power": 0.0, "voltage-setpoint": 5.0, "current-setpoint": 1.0,
                 "output": 0.0}
    assert d.idn.startswith("KORAD")
    assert d.plan_write("set_voltage", 12.0)["command"] == "VSET1:12.00"
    with pytest.raises(ValueError):
        d.plan_write("set_voltage", 16.0)          # above the channel's own limit
    with pytest.raises(ValueError):
        d.plan_write("set_voltage", float("nan"))
    r = d.write_sync("set_voltage", 12.0)
    assert r["ok"] and r["readback"] == 12.0 and korad.vset == 12.0
    korad.ignore_vset = True
    r = d.write_sync("set_voltage", 9.0)
    assert not r["ok"] and "Mismatch" in r["message"]
    korad.ignore_vset = False
    r = d.write_sync("output_on", None, {"voltage_set": 12.0, "current_set": 1.0})
    assert r["ok"] and korad.on
    assert d.write_sync("output_on", None, {"voltage_set": 12.0, "current_set": 1.0})["written"] is False
    assert d.write_sync("output_off", None)["ok"] and not korad.on
    d.close_sync()


def test_output_on_refused_when_setpoint_changed(korad):
    d = scpi(korad, "korad-ka3005p")
    korad.vset = 7.5   # turned on the front panel after the confirmation was shown
    with pytest.raises(ValueError, match="changed"):
        d.write_sync("output_on", None, {"voltage_set": 5.0, "current_set": 1.0})
    assert not korad.on
    d.close_sync()


def test_owon(owon):
    d = scpi(owon, "owon-spe")
    assert values(d.read_sync())["voltage-setpoint"] == 5.0
    assert d.write_sync("set_current", 2.5)["ok"] and owon.iset == 2.5
    assert d.write_sync("output_on", None)["ok"] and owon.on
    assert "OUTP ON" in owon.commands
    d.close_sync()


class FakeSerial:
    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.closed = False

    @property
    def in_waiting(self):
        return len(self.chunks[0]) if self.chunks else 0

    def read(self, n):
        if not self.chunks:
            time.sleep(0.01)
            return b""
        return self.chunks.pop(0)

    def close(self):
        self.closed = True


def test_vedirect_driver_keeps_the_newest_good_block():
    blocks = [make_block({"V": "12500", "I": "1000", "VPV": "17000", "PPV": "12", "CS": "5", "ERR": "0"}),
              make_block({"V": "12600", "I": "1500", "VPV": "17100", "PPV": "19", "CS": "3", "ERR": "2"})]
    made = []

    def factory(port, baud, timeout):
        made.append((port, baud))
        return FakeSerial([blocks[0][:30], blocks[0][30:], blocks[1]])

    c = drivers.Context({}, serial_factory=factory)
    d = VeDirectDriver(cfg("vedirect", port="/dev/ttyUSB0"), c)
    rd = d.read_sync()
    assert made == [("/dev/ttyUSB0", 19200)]
    assert values(rd)["voltage"] == 12.6 and values(rd)["pv-power"] == 19
    assert rd.values["state"]["text"] == "Bulk"
    assert rd.faults == ["Error 2: Battery voltage too high"]


def test_vedirect_driver_reports_silence():
    c = drivers.Context({}, serial_factory=lambda p, b, t: FakeSerial([]))
    d = VeDirectDriver(cfg("vedirect", port="/dev/ttyUSB1"), c)
    d.line.open()
    start = time.time()
    with pytest.raises(LineError, match="No complete VE.Direct block"):
        d.read_sync()
    assert time.time() - start < 4
