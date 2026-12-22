"""Finding what can be read, without hardware or a network: fake chips, a fake serial line, packets by hand."""

import struct

import pytest

from benchkit import regmap
from benchkit.codec import crc16_modbus
from benchkit.vedirect import make_block
from conftest import FakeAds1115, FakeIna238, FakeSMBus
from power_monitor import channels, drivers, find, mdns
from power_monitor.drivers import net

MAPS, _ = regmap.load_all()


# I2C --------------------------------------------------------------------------------------

class Regs:
    """A chip that is only its registers."""

    def __init__(self, **regs):
        self.regs = {int(k[1:], 16): v for k, v in regs.items()}
        self.writes = []

    def read(self, reg, n):
        return list(self.regs.get(reg, 0).to_bytes(n, "big"))

    def write(self, reg, data):
        self.writes.append(reg)


class IdleAds(FakeAds1115):
    def read(self, reg, n):
        return list({0x02: 0x8000, 0x03: 0x7FFF}.get(reg, 0x8583).to_bytes(n, "big"))


def test_scan_names_each_chip_and_writes_nothing():
    chips = {0x40: FakeIna238(), 0x41: Regs(r00=0x4127, rFE=0x5449, rFF=0x2260), 0x44: Regs(r00=0x399F),
             0x45: Regs(r00=0x7127, rFE=0x5449, rFF=0x3220), 0x48: IdleAds(), 0x4A: Regs(r00=0x1234)}
    got = find.scan_i2c([1], lambda n: FakeSMBus(chips))
    assert [(i["config"] or {}).get("chip", (i["config"] or {}).get("type")) for i in got] == \
        ["ina238", "ina226", "ina219", None, "ads1115-ct", None]
    assert "INA3221" in got[3]["title"] and "0x40" in got[0]["text"]
    assert all(not getattr(c, "writes", []) for c in chips.values())
    for i in got:
        if i["config"]:
            channels.check({"id": "x", **i["config"]}, MAPS)         # ready to be read as it is
    assert find.scan_i2c([1], lambda n: FakeSMBus(chips), {(1, 0x40)})[0]["config"]["chip"] == "ina226"


def test_an_empty_bus_and_no_bus(tmp_path):
    assert find.scan_i2c([1], lambda n: FakeSMBus({})) == []
    assert find.buses(tmp_path, tmp_path) == []
    for n in (1, 20, 21):
        (tmp_path / f"i2c-{n}").touch()
    assert find.buses(tmp_path, tmp_path) == [1]                     # 20 and 21 are the screen's


# USB adapters ---------------------------------------------------------------------------------

@pytest.fixture
def usb(tmp_path):
    """/dev and /sys with an RS-485 adapter and an ESP32 board plugged in."""
    dev, sys = tmp_path / "dev", tmp_path / "sys"
    folder = dev / "serial/by-id"
    folder.mkdir(parents=True)
    for tty, name, vendor in (("ttyUSB0", "usb-FTDI_USB-RS485_Cable_FT123456-if00-port0", "0403"),
                              ("ttyACM0", "usb-Espressif_USB_JTAG_serial_debug_unit_AA:BB:CC:00:11:22-if00", "303a")):
        (dev / tty).touch()
        (folder / name).symlink_to(dev / tty)
        up = sys / "devices/usb1" / tty
        up.mkdir(parents=True)
        (up / "idVendor").write_text(vendor + "\n")
        (sys / "class/tty" / tty).mkdir(parents=True)
        (sys / "class/tty" / tty / "device").symlink_to(up)
    return dev, sys


def test_adapters_are_named_without_opening_one(usb):
    esp, rs485 = find.adapters(*usb)
    assert rs485["title"] == "FTDI USB-RS485 Cable" and rs485["note"] == ""
    assert rs485["port"] == "/dev/serial/by-id/usb-FTDI_USB-RS485_Cable_FT123456-if00-port0"
    assert channels.SERIAL.match(rs485["port"])
    assert esp["title"] == "Espressif USB JTAG serial debug unit" and "ESP32" in esp["note"]


def test_an_adapter_another_tool_has_is_named_and_left_alone(usb, monkeypatch):
    monkeypatch.setattr(find, "holder", lambda path: "SDR Monitor" if str(path).endswith("ttyUSB0") else "")
    esp, rs485 = find.adapters(*usb)
    assert (esp["held"], rs485["held"]) == ("", "SDR Monitor")


@pytest.mark.parametrize("raw", ["Could not open /dev/ttyUSB0: port in use by SDR Monitor", "Not connected to /dev/ttyUSB0 (port in use by SDR Monitor); next attempt in 1.5 s"])
def test_who_has_an_adapter_is_said(raw):
    from power_monitor.words import plain
    assert "SDR Monitor is using that adapter." in str(plain({"type": "scpi", "port": "/dev/ttyUSB0"}, raw))


class Line:
    """A serial port with one device on it, which answers only at its own speed."""

    opened = []

    def __init__(self, baud, device):
        Line.opened.append(baud)
        self.baudrate, self.device, self.buf = baud, device if device.baud == baud else None, b""

    @property
    def in_waiting(self):
        return len(self.buf)

    def write(self, data):
        if self.device:
            self.buf += self.device.answer(data)

    def read(self, n):
        if self.device and not self.buf:
            self.buf += self.device.speaks()
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def close(self):
        pass


class Rtu:
    def __init__(self, baud, regs, unit=1):
        self.baud, self.regs, self.unit, self.asked = baud, regs, unit, []

    def speaks(self):
        return b""

    def answer(self, data):
        self.asked.append(data)
        if len(data) != 8 or crc16_modbus(data[:-2]) != int.from_bytes(data[-2:], "little") or data[0] != self.unit:
            return b""
        fc, start, count = data[1], *struct.unpack(">HH", data[2:6])
        body = bytes([self.unit, fc, count * 2]) + b"".join(self.regs.get((fc, start + i), 0).to_bytes(2, "big") for i in range(count))
        return body + crc16_modbus(body).to_bytes(2, "little")


class Talks:
    def __init__(self, baud, reply=b"", says=b""):
        self.baud, self.reply, self.says, self.asked = baud, reply, says, []

    def speaks(self):
        return self.says

    def answer(self, data):
        self.asked.append(data)
        return self.reply if data.startswith(b"*IDN?") else b""


def tried(device):
    Line.opened = []
    tries = find.Tries(drivers.Context(MAPS, serial_factory=lambda port, baud, timeout: Line(baud, device)))
    tries.job = {"state": "trying", "port": "/dev/ttyUSB0", "step": 0, "of": 0, "trying": "", "found": [], "error": ""}
    tries._gather = lambda dev, seconds, want=0, limit=1024: dev.read(1024)      # no waiting for a quiet line
    tries._go("/dev/ttyUSB0", tries.job)
    return tries.job


@pytest.fixture(autouse=True)
def hurry(monkeypatch):
    """The tries wait on a real line. Here nothing does."""
    clock = {"t": 0.0}

    def tick():
        clock["t"] += 0.05
        return clock["t"]

    monkeypatch.setattr(find.time, "monotonic", tick)
    monkeypatch.setattr(find.time, "sleep", lambda s: None)


def test_tries_finds_the_meter_that_is_there():
    pzem = Rtu(9600, {(4, 0): 1213, (4, 1): 523, (4, 3): 612, (4, 7): 600, (4, 8): 97})
    job = tried(pzem)
    assert job["state"] == "done" and [f["config"]["map"] for f in job["found"]] == ["pzem-004t-v3"], job
    assert "121.3 V" in job["found"][0]["text"]
    assert all(a[1] in (3, 4) or a.startswith(b"*IDN?") for a in pzem.asked)     # reads, and nothing else


def test_tries_knows_a_supply_by_its_model_number():
    riden = Rtu(115200, {(3, 0): 60062, (3, 8): 1200, (3, 9): 1000, (3, 14): 2400})
    assert [f["config"]["map"] for f in tried(riden)["found"]] == ["riden-rd6006"]
    finer = Rtu(115200, {(3, 0): 60065})                 # the P model, which that map must not fit
    assert tried(finer)["found"] == []


def test_tries_hears_victron_and_korad():
    block = make_block({"PID": "0xA053", "V": "12800", "I": "1500", "VPV": "18000", "PPV": "20", "CS": "3"})
    assert tried(Talks(19200, says=block))["found"][0]["config"]["type"] == "vedirect"
    korad = tried(Talks(9600, reply=b"KORAD KA3005P V5.8"))["found"]
    assert korad[0]["config"] == {"type": "scpi", "model": "korad-ka3005p", "port": "/dev/ttyUSB0"}


def test_tries_says_so_when_nothing_answers_or_the_port_is_busy():
    job = tried(Talks(300))
    assert job["state"] == "done" and job["found"] == [] and job["step"] == job["of"]

    def busy(port, baud, timeout):
        raise OSError(16, "Resource busy")

    tries = find.Tries(drivers.Context(MAPS, serial_factory=busy))
    tries.job = {"state": "trying", "port": "/dev/ttyUSB0"}
    tries._go("/dev/ttyUSB0", tries.job)
    assert tries.job["state"] == "failed"


def test_another_device_is_seldom_mistaken():
    assert not find.plausible({"voltage": {"measure": "voltage", "value": 3.1e8}}, False)
    assert not find.plausible({"voltage": {"measure": "voltage", "value": 120.0}, "frequency": {"measure": "frequency", "value": 0.0}}, False)
    assert not find.plausible({"battery_voltage": {"measure": "voltage", "value": 0.0}, "soc": {"measure": "soc", "value": 40}}, False)
    assert find.plausible({"voltage": {"measure": "voltage", "value": 12.6}, "current": {"measure": "current", "value": 1.0}}, False)


# mDNS ----------------------------------------------------------------------------------------------

def name(text):
    return b"".join(bytes([len(p)]) + p.encode() for p in text.split(".")) + b"\0"


def record(owner, kind, body):
    return owner + struct.pack(">HHIH", kind, 0x8001, 120, len(body)) + body


def packet(*records):
    return struct.pack(">6H", 0, 0x8400, 0, len(records), 0, 0) + b"".join(records)


def test_a_service_is_put_together_from_its_records():
    kind = "_shelly._tcp.local"
    ptr = record(name(kind), mdns.PTR, b"\x08my-plug1" + b"\xc0\x0c")               # compressed: points at the owner
    srv = record(name("my-plug1." + kind), mdns.SRV, struct.pack(">HHH", 0, 0, 80) + name("plug.local"))
    txt = record(name("my-plug1." + kind), mdns.TXT, b"\x05gen=2\x0bapp=Plus1PM")
    addr = record(name("plug.local"), mdns.A, bytes([192, 0, 2, 7]))
    heard = mdns.Heard([kind])
    heard.take(packet(ptr))
    assert heard.missing() == [("my-plug1." + kind, mdns.SRV)] and heard.services() == []
    heard.take(packet(srv, txt, addr))
    assert heard.services() == [{"type": "_shelly", "name": "my-plug1", "host": "plug.local", "port": 80, "address": "192.0.2.7",
                                 "txt": {"gen": "2", "app": "Plus1PM"}}]


def test_a_broken_packet_harms_nothing():
    loop = struct.pack(">6H", 0, 0x8400, 0, 1, 0, 0) + b"\xc0\x0c" + b"\0" * 10       # a name that points at itself
    good = packet(record(name("a.local"), mdns.A, bytes([192, 0, 2, 1])))
    assert mdns.parse(loop) == [] and mdns.parse(b"") == [] and mdns.parse(b"\xff" * 40) == []
    assert mdns.parse(good) == [("a.local", mdns.A, "192.0.2.1")]
    for cut in range(len(good)):
        mdns.parse(good[:cut])


def test_a_question_reads_back():
    q = mdns.question([("_http._tcp.local", mdns.PTR)])
    assert mdns._name(q, 12)[0] == "_http._tcp.local" and q[-4:] == struct.pack(">HH", mdns.PTR, 1)


# Plugs, and one address ------------------------------------------------------------------------------

def configs(items):
    return [channels.check({"id": "x", **i["config"]}, MAPS) for i in items if i["config"]]


def test_shelly_says_which_it_is(devices):
    devices.kind = "gen2"
    got = find.ask_shelly("127.0.0.1", devices.port)
    assert [i["title"] for i in got] == ["Shelly Plus 1PM, switch 1", "Shelly Plus 1PM, switch 2"]
    assert [c["index"] for c in configs(got)] == [0, 1] and "12.5 W" in got[0]["text"]
    devices.kind = "gen1"
    got = find.ask_shelly("127.0.0.1", devices.port)
    assert configs(got)[0]["gen"] == 1 and drivers.make(configs(got)[0], drivers.Context({})).read_sync().values["power"]["value"] == 42.5
    devices.password = "pw"
    assert find.ask_shelly("127.0.0.1", devices.port)[0]["needs"] == "password"


def test_esphome_fills_in_its_own_sensor_names(devices):
    devices.kind = "esphome"
    got = find.ask_esphome("127.0.0.1", devices.port)
    assert got[0]["title"] == "Bench Plug" and "60.5 W" in got[0]["text"]
    assert got[0]["config"]["sensors"] == {"power": "Plug Watts", "voltage": "Plug Volts", "current": "", "energy": ""}
    assert configs(got)[0]["sensors"] == {"power": "Plug Watts", "voltage": "Plug Volts"}


def test_an_address_answers_as_one_thing_only(devices, monkeypatch):
    monkeypatch.setattr(find, "ask_kasa", lambda host: [])
    monkeypatch.setattr(find, "ask_modbus", lambda host, maps: [])
    monkeypatch.setattr(find, "ask_scpi", lambda host: [])
    ports = {"http": devices.port, "nut": 1, "home": devices.port}
    for kind, want in (("gen1", "shelly"), ("gen2", "shelly"), ("tasmota", "tasmota"), ("esphome", "esphome"), ("iotawatt", "iotawatt")):
        devices.kind = kind
        assert {i["config"]["type"] for i in find.identify("127.0.0.1", MAPS, ports)} == {want}, kind
    devices.kind = "ha"
    got = find.identify("127.0.0.1", MAPS, ports)
    assert [i["title"] for i in got] == ["Home Assistant"] and got[0]["base_url"] == devices.url


def test_a_sunspec_inverter_by_its_marker(modbus_server, monkeypatch):
    real = find.socket.create_connection
    monkeypatch.setattr(find.socket, "create_connection", lambda at, timeout=None: real((at[0], modbus_server.port), timeout=timeout))
    assert find.ask_modbus("127.0.0.1", MAPS)[0]["config"] == {"type": "sunspec", "host": "127.0.0.1"}


def test_the_same_source_is_known_again():
    same = find.same_source
    assert same({"type": "nut", "host": "127.0.0.1", "ups": ""}, {"type": "nut", "host": "127.0.0.1", "ups": "rack"})
    assert not same({"type": "nut", "host": "127.0.0.1", "ups": "a"}, {"type": "nut", "host": "127.0.0.1", "ups": "b"})
    assert same({"type": "shelly", "host": "192.0.2.1", "index": 0}, {"type": "shelly", "host": "192.0.2.1"})
    assert not same({"type": "shelly", "host": "192.0.2.1", "index": 0}, {"type": "shelly", "host": "192.0.2.1", "index": 1})
    assert not same({"type": "ina2xx", "bus": 1, "address": 0x40}, {"type": "ina2xx", "bus": 1, "address": 0x41})
    assert not same({"type": "shelly", "host": "192.0.2.1"}, {"type": "tasmota", "host": "192.0.2.1"})


def test_ups_from_nut(nut):
    got = find.ask_nut("127.0.0.1", nut.port)
    assert got[0]["title"] == "Test UPS" and got[0]["config"]["ups"] == "rack"


# Home Assistant ----------------------------------------------------------------------------------------

def test_home_assistant_sensors_by_device(devices):
    def s(value, unit, label, **attrs):
        return {"state": value, "attributes": {"unit_of_measurement": unit, "friendly_name": label, **attrs}}

    devices.kind = "ha"
    devices.ha_states = {
        "sensor.desk_energy_power": s("48.2", "W", "Desk Energy Power"), "sensor.desk_energy_voltage": s("121", "V", "Desk Energy Voltage"),
        "sensor.desk_energy_current": s("410", "mA", "Desk Energy Current"), "sensor.desk_energy_total": s("3.1", "kWh", "Desk Energy Total"),
        "sensor.desk_energy_today": s("0.2", "kWh", "Desk Energy Today"),
        "sensor.kasa_current_consumption": s("1.5", "kW", "Kasa Current Consumption"),       # watts, whatever it is called
        "sensor.shed_power": s("unavailable", "W", "Shed Power"), "sensor.phone_battery": s("80", "%", "Phone Battery", device_class="battery"),
        "sensor.outside_temperature": s("3", "°C", "Outside"), "light.desk": {"state": "on", "attributes": {}}}
    got = find.ha_sensors(devices.url, "ha-secret")
    assert [g["title"] for g in got] == ["Desk", "Kasa", "Shed"]
    desk = got[0]
    assert desk["picked"] == ["sensor.desk_energy_power", "sensor.desk_energy_voltage", "sensor.desk_energy_current", "sensor.desk_energy_today"]
    assert [r["key"] for r in desk["readings"]] == ["power", "voltage", "current", "energy", "energy-2"]
    assert desk["text"] == "48.2 W, 121.0 V, 0.41 A" and got[2]["text"] == "No reading now"
    cfg = channels.check({"type": "homeassistant", "id": "x", "base_url": devices.url,
                          "entities": [{"entity_id": r["entity_id"], "key": r["key"]} for r in desk["readings"]]}, {})
    assert len(cfg["entities"]) == 5 and devices.ha_methods == []
    with pytest.raises(net.SourceError, match="401"):
        find.ha_sensors(devices.url, "wrong")
    with pytest.raises(channels.ChannelError):
        find.ha_sensors("http://192.0.2.1:8123/api?x=1", "ha-secret")
