"""The built-in tools' shared library: codecs, register maps, the writes switch, keys and the log."""

import hashlib
import os
import time

import pytest

from benchkit import codec, gate, modbus, regmap, store, web

MAP = '''format = "ddt-register-map/1"
id = "test-meter"
word_order = "little"
[registers.voltage]
address = 0
table = "input"
scale = 0.1
unit = "V"
measure = "voltage"
alarm_above = 250
[registers.power]
address = 3
table = "input"
type = "u32"
scale = 0.1
[registers.alarm]
address = 9
table = "input"
fault_bits = { 0 = "Over-voltage", 3 = "Over temperature" }
[registers.mode]
address = 20
access = "rw"
min = 0
max = 2
enum = { 0 = "Off", 1 = "Constant voltage", 2 = "Constant current" }
[registers.setpoint]
address = 21
access = "rw"
scale = 0.01
min = 0
max = 30
'''


@pytest.mark.parametrize("kind", ["u16", "s16", "u32", "s32", "u48", "s48", "u64", "s64"])
@pytest.mark.parametrize("order", ["big", "little"])
def test_every_integer_type_round_trips_in_both_orders(kind, order):
    bits = codec.WORDS[kind] * 16
    for value in ((-(1 << (bits - 1)), -1, 0, (1 << (bits - 1)) - 1) if kind[0] == "s" else (0, 1, (1 << bits) - 1)):
        assert codec.decode(codec.encode(value, kind, order), kind, order) == value


def test_floats_and_overflow():
    assert codec.decode(codec.encode(1.5, "f32"), "f32") == 1.5
    assert codec.encode(1, "u32", "little") == [1, 0] and codec.encode(1, "u32", "big") == [0, 1]
    for bad in ((70000, "u16"), (-1, "u16"), (float("nan"), "f32"), (1.5, "u16")):
        with pytest.raises(codec.CodecError):
            codec.encode(*bad)


def test_checksum_vectors():
    assert codec.crc16_modbus(b"\x01\x03\x00\x00\x00\x01") == 0x0A84
    assert codec.crc16_ccitt(b"123456789") == 0x29B1
    assert codec.crc8(b"123456789") == 0xF4
    assert codec.lrc(b"\x01\x03\x00\x00\x00\x0a") == 0xF2
    assert codec.parse_hex("0x01, 03:ff") == b"\x01\x03\xff"
    with pytest.raises(codec.CodecError):
        codec.parse_hex("zz")


def test_register_map_decodes_faults_alarms_and_names():
    m = regmap.parse(MAP)
    plan = regmap.read_plan(m)
    assert [(p["table"], p["start"], p["count"]) for p in plan] == [("holding", 20, 2), ("input", 0, 10)]
    values = regmap.decode_block(m, "input", 0, [2512, 0, 0, 10, 1, 0, 0, 0, 0, 0b1001])
    assert values["voltage"]["value"] == 251.2 and values["voltage"]["alarm"] == "above 250 V"
    assert values["power"]["raw"] == 65546 and values["power"]["value"] == 6554.6
    assert values["alarm"]["faults"] == ["Over-voltage", "Over temperature"]
    assert regmap.decode_block(m, "holding", 20, [2, 1250])["mode"]["text"] == "Constant current"


def test_writes_are_range_checked():
    m = regmap.parse(MAP)
    assert regmap.to_raw(m["registers"]["setpoint"], 12.5) == [1250]
    for name, value in (("setpoint", 31), ("setpoint", -1), ("mode", 3), ("voltage", 1), ("setpoint", float("nan"))):
        with pytest.raises(regmap.MapError):
            regmap.to_raw(m["registers"][name], value)


@pytest.mark.parametrize("change", [
    ("[registers.power]\naddress = 3", "[registers.power]\naddress = 0"),        # overlaps voltage
    ('address = 9\ntable = "input"', 'address = 9\ntable = "input"\naccess = "rw"'),  # writable input register
    ('id = "test-meter"', 'id = "../x"'),
    ('scale = 0.01', 'scale = 0'),
    ('unit = "V"', 'unit = "V"\nwat = 1'),
])
def test_bad_maps_are_refused(change):
    with pytest.raises(regmap.MapError):
        regmap.parse(MAP.replace(*change))


def test_builtin_maps_load():
    maps, problems = regmap.load_all()
    assert problems == []
    for m in maps.values():
        assert m["sources"], f"{m['id']} says where its registers come from"


def test_writes_switch_and_confirmations(tmp_path, monkeypatch):
    monkeypatch.setenv("DDT_ETC", str(tmp_path))
    assert gate.writes_state("bus-monitor")["on"] is False
    with pytest.raises(gate.WritesOff):
        gate.require_writes("bus-monitor")
    (tmp_path / "bus-monitor.allow-writes").write_text('{"on": "2026-12-17T00:00:00Z", "by": "bench"}\n')
    assert gate.writes_state("bus-monitor") == {"on": True, "since": "2026-12-17T00:00:00Z", "by": "bench"}
    gate.require_writes("bus-monitor")
    c = gate.Confirmations(ttl=60)
    action = {"port": "serial0", "bytes": "01 06 00 01 00 03"}
    token = c.issue(action)
    assert not c.redeem(token, {**action, "bytes": "01 06 00 01 00 04"})  # a different write
    token = c.issue(action)
    assert c.redeem(token, action) and not c.redeem(token, action)  # once only
    short = gate.Confirmations(ttl=0.01)
    token = short.issue(action)
    time.sleep(0.03)
    assert not short.redeem(token, action)


def test_machine_key_and_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("DDT_ETC", str(tmp_path))
    monkeypatch.delenv("DDT_KEY_SHA256", raising=False)
    assert web.key_ok("power-monitor", "Bearer x") is None
    (tmp_path / "power-monitor.keyhash").write_text(hashlib.sha256(b"right").hexdigest() + "\n")
    assert web.key_ok("power-monitor", "Bearer right") is True
    assert web.key_ok("power-monitor", "Bearer wrong") is False and web.key_ok("power-monitor", None) is False
    (tmp_path / "power-monitor.ha-token").write_text("abc\n")
    assert web.secret("power-monitor", "ha-token") == "abc" and web.secret("power-monitor", "../x") == ""
    assert web.same_origin("POST", "http://bench:8740", "bench:8740")
    assert not web.same_origin("POST", "http://evil.example", "bench:8740")


def test_rtu_frames_off_a_bus():
    s = modbus.RtuSplitter()
    request = modbus.rtu_request(1, 3, 0, 2)
    reply = bytes([1, 3, 4, 0, 10, 0, 20])
    reply += codec.crc16_modbus(reply).to_bytes(2, "little")
    refused = bytes([1, 0x83, 2])
    refused += codec.crc16_modbus(refused).to_bytes(2, "little")
    frames = s.feed(request + reply + refused)
    assert [f.get("role") for f in frames[:2]] == ["request", "response"]
    assert frames[1]["registers"] == [10, 20]
    assert frames[2]["exception"] == 2 and "does not exist" in frames[2]["fault"]
    noisy = s.feed(b"\x00" + request)
    assert noisy[0]["kind"] == "noise" and noisy[-1]["role"] == "request"


def test_log_downsamples_and_exports(tmp_path):
    log = store.Log(tmp_path / "log.db")
    now = time.time()
    log.add_samples([(now - 100 + i, "ina.voltage", float(i)) for i in range(100)])
    full = log.samples(["ina.voltage"], now - 200, points=5000)["ina.voltage"]
    small = log.samples(["ina.voltage"], now - 200, points=10)["ina.voltage"]
    assert len(full) == 100 and len(small) <= 11
    event = log.add_event("serial0", "fault", {"summary": "CRC error"})
    assert log.events(since_id=event - 1)[0]["data"]["summary"] == "CRC error"
    assert log.samples_csv(["ina.voltage"], now - 200).splitlines()[0] == "time_utc,series,value"
    log.close()


def test_a_port_another_tool_has_is_named_without_opening_it(tmp_path, monkeypatch):
    from benchkit import ports

    port, proc, etc = tmp_path / "ttyUSB0", tmp_path / "proc", tmp_path / "etc"
    port.write_text("")
    node = port.stat()
    place = f"{os.major(node.st_dev):02x}:{os.minor(node.st_dev):02x}:{node.st_ino}"
    (proc / "4242").mkdir(parents=True)
    (proc / "4242" / "cgroup").write_text("0::/system.slice/ddt-sdr-monitor.service\n")
    etc.mkdir()
    (proc / "locks").write_text("")
    assert ports.holder(port, proc, etc) == ""
    (proc / "locks").write_text(f"1: POSIX  ADVISORY  READ 7 {place} 0 EOF\n3: FLOCK  ADVISORY  WRITE 4242 {place} 0 EOF\n")
    assert ports.holder(port, proc, etc) == "sdr-monitor"          # no install record: the unit's name
    (etc / "sdr-monitor.json").write_text('{"title": "SDR Monitor"}')
    assert ports.holder(port, proc, etc) == "SDR Monitor"
    (proc / "4242" / "cgroup").write_text("0::/user.slice\n")
    assert ports.holder(port, proc, etc) == "another program"
    (proc / "locks").write_text(f"9: POSIX  ADVISORY  WRITE 4242 {place} 0 EOF\n")   # lockf, as stm32flash takes it
    assert ports.holder(port, proc, etc) == "another program"
    (proc / "locks").write_text(f"3: FLOCK  ADVISORY  WRITE {os.getpid()} {place} 0 EOF\n")
    assert ports.holder(port, proc, etc) == ""                     # our own
    assert ports.holder(tmp_path / "gone", proc, etc) == ""


def test_a_real_lock_is_seen(tmp_path):
    """The kernel's own list, with a lock held by another process as pyserial takes it."""
    import subprocess
    import sys

    from benchkit import ports

    port = tmp_path / "ttyUSB1"
    port.write_text("")
    hold = "import fcntl,sys; f=open(sys.argv[1]); fcntl.flock(f, fcntl.LOCK_EX); print('held', flush=True); sys.stdin.read()"
    with subprocess.Popen([sys.executable, "-c", hold, str(port)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        assert proc.stdout.readline() == "held\n"
        try:
            assert ports.holder(port)
        finally:
            proc.stdin.close()
    assert ports.holder(port) == ""
