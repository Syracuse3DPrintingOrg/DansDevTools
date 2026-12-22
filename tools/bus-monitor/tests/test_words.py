"""Frames in words, frames taken apart, and what a fault means."""

import pytest

from benchkit import regmap, vedirect
from benchkit.codec import crc16_modbus
from bus_monitor import explain, faulthelp, plain, words
from bus_monitor.decoders import build_can, build_stream, custom
from bus_monitor.readout import Meter, Trace, Values

MAPS, _ = regmap.load_all()
FRAMES, _ = custom.load_all()
CFG = {"type": "modbus-sniff", "unit_maps": {"5": "pzem-004t-v3"}}
GGA = b"$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47\r\n"


def rtu(*body):
    b = bytes(body)
    return b + crc16_modbus(b).to_bytes(2, "little")


def meter_reply(*regs):
    return rtu(5, 4, 2 * len(regs), *(b for r in regs for b in (r >> 8, r & 0xFF)))


PZEM = (2301, 1200, 0, 2700, 0, 1234, 0, 500, 98, 0)


def sniff(*data):
    d = build_stream("modbus-rtu", MAPS, {5: "pzem-004t-v3"})
    return [i for chunk in data for i in d.feed(chunk)] + d.idle()


def say(item, cfg=CFG):
    return words.line(item, "fault" if item["faults"] or not item["ok"] else "frame", cfg, MAPS)


def test_modbus_in_words():
    ask, reply = sniff(rtu(5, 4, 0, 0, 0, 10), meter_reply(*PZEM))
    assert say(ask) == "Asked unit 5 for voltage, current, power, energy and 3 more"
    assert say(reply).startswith("Unit 5: voltage 230.1 V, current 1.2 A, power 270 W")
    _, no = sniff(rtu(5, 4, 0, 200, 0, 1), rtu(5, 0x84, 2))
    assert say(no) == "Unit 5 refused input register 200: that register does not exist"
    assert say(sniff(b"\x55\xaa\x13")[0]) == "3 damaged bytes that make no Modbus frame"
    raw = sniff(rtu(7, 3, 0, 100, 0, 2), rtu(7, 3, 4, 0, 42, 0, 7))[1]
    assert say(raw) == "Unit 7: holding register 100 is 42, 101 is 7"
    assert say(sniff(rtu(7, 6, 0, 1, 0, 9))[0]) == "Unit 7: holding register 1 set to 9"


@pytest.mark.parametrize("decoder, msg, line", [
    ("j1939", (0x0CF00400, True, "F07D7D401F00F07D"), "Engine: driver demand torque 0 %, actual torque 0 %, engine speed 1000 rpm"),
    ("j1939", (0x18FECA00, True, "04FF6E000301FFFF"), "Engine: 1 trouble code, engine coolant temperature voltage too high"),
    ("obd2", (0x7DF, False, "02010C0000000000"), "Scan tool asks for engine speed"),
    ("obd2", (0x7E8, False, "04410C1AF8000000"), "Engine module: engine speed 1726 rpm"),
    ("canopen", (0x705, False, "05"), "Node 5 is operational"),
    ("canopen", (0x85, False, "1032040000000000"), "Node 5 reports: voltage inside the device"),
    ("can-raw", (0x123, False, "010203"), "ID 123: 01 02 03"),
])
def test_can_in_words(decoder, msg, line):
    item = build_can(decoder).feed_can({"id": msg[0], "ext": msg[1], "data": bytes.fromhex(msg[2])})[0]
    assert say(item, None) == line


def test_other_protocols_in_words():
    assert say(build_stream("nmea").feed(GGA)[0]) == "GPS fix, 8 satellites, 48.11730° N, 11.51667° E"
    block = vedirect.make_block({"V": "12800", "I": "-120", "CS": "3"})
    assert say(build_stream("vedirect").feed(block)[0]) == "Voltage 12.8 V, current -0.12 A, state Bulk"
    assert say(build_stream("sdi12").feed(b"0M!")[0]) == "Asked sensor 0 to start measurement"


ALL = [(say_, item) for say_, item in (
    [("rtu", i) for i in sniff(rtu(5, 4, 0, 0, 0, 10), meter_reply(*PZEM), rtu(5, 4, 0, 200, 0, 1), rtu(5, 0x84, 2), b"\x55\xaa\x13",
                               rtu(7, 1, 0, 3, 0, 10), rtu(7, 1, 2, 5, 1), rtu(9, 16, 0, 1, 0, 2, 4, 0, 1, 0, 2))]
    + [("nmea", i) for i in build_stream("nmea").feed(GGA + b"$GPGSV,2,1,08,01,40,083,46,02,17,308,41,12,07,344,39,14,22,228,45*75\r\nnonsense\r\n")]
    + [("custom", i) for i in build_stream("custom:balboa-style-spa", None, None, FRAMES).feed(bytes.fromhex("7E0510BF065C7E7E0510BF065D7E"))]
    + [("sdi", i) for i in build_stream("sdi12").feed(b"0M!00013\r\n0D0!0+3.14-2.0\r\n0I!013METER   ABC123100SN1\r\n?!")]
    + [("ve", i) for i in build_stream("vedirect").feed(vedirect.make_block({"V": "12800", "ERR": "33"}))]
    + [("mbap", i) for i in build_stream("mbap").feed(bytes.fromhex("0001000000060103000000020001000000070103040001ffff"))]
)]


@pytest.mark.parametrize("name, item", ALL, ids=[f"{n}-{i}" for i, (n, _) in enumerate(ALL)])
def test_parts_lie_inside_the_frame_and_never_overlap(name, item):
    data = explain.raw_bytes(item)
    taken = set()
    parts = explain.parts(item, CFG, MAPS, FRAMES)
    assert parts and words.line(item, "frame", CFG, MAPS)
    for p in parts:
        assert p["label"] and "_" not in p["label"], p
        if p["at"]:
            a, b = p["at"]
            assert 0 <= a < b <= len(data), p
            assert not taken & set(range(a, b)), p
            taken |= set(range(a, b))
    if name in ("rtu", "mbap", "custom"):
        assert taken == set(range(len(data)))  # every byte is accounted for


def test_a_damaged_answer_is_still_read_as_what_it_was_meant_to_be():
    hurt = bytearray(meter_reply(*PZEM))
    hurt[7] ^= 0x10
    item = sniff(rtu(5, 4, 0, 0, 0, 10), bytes(hurt))[1]
    assert say(item) == "Damaged answer from unit 5: wrong CRC"
    parts = explain.parts(item, CFG, MAPS, FRAMES)
    assert [p["label"] for p in parts][:4] == ["Unit", "Function", "Byte count", "Input register 0"]
    assert parts[-1]["label"] == "CRC" and parts[-1]["tone"] == "bad"
    assert words.readings(item) == []  # and none of it counts as a reading


def test_registers_the_map_lacks_are_shown_together():
    cfg = {"unit_maps": {"1": "eastron-sdm120"}}
    d = build_stream("modbus-rtu", MAPS, {1: "eastron-sdm120"})
    reply = d.feed(rtu(1, 4, 0, 0, 0, 8) + rtu(1, 4, 16, 0x43, 0x66, 0, 0, *([0] * 8), 0x40, 0x80, 0, 0))[1]
    assert [(p["label"], p["value"]) for p in explain.parts(reply, cfg, MAPS, FRAMES)][3:6] == [
        ("Voltage", "230 V"), ("Input registers 2 to 5", "0, 0, 0, 0"), ("Current", "4 A")]


def test_a_reply_is_taken_apart_by_its_map():
    reply = sniff(rtu(5, 4, 0, 0, 0, 10), meter_reply(*PZEM))[1]
    parts = {p["label"]: p for p in explain.parts(reply, CFG, MAPS, FRAMES)}
    assert parts["Voltage"]["value"] == "230.1 V" and parts["Voltage"]["at"] == [3, 5]
    assert parts["Current"]["means"] == "Input registers 1 to 2, u32 times 0.001"
    assert parts["CRC"]["tone"] == "ok"


# Faults ---------------------------------------------------------------------------

@pytest.mark.parametrize("text, title, has", [
    ("CRC: bytes that fit no Modbus frame (noise, wrong baud, or a collision)", "Damaged Modbus frames", "termination"),
    ("unit 5: Illegal data address: That register or coil does not exist", "Unit 5 has no such register", "40001"),
    ("unit 3 holding 150: Illegal data address: That register", "Unit 3 has no such register", "register map"),
    ("voltage below 100 V", "Voltage is below 100 V", "meter"),
    ("SPN 110 (Engine coolant temperature) FMI 5: Current below normal or open circuit", "Engine coolant temperature: open circuit", "broken wire"),
    ("Trouble code P0301 (stored)", "Trouble code P0301", "misfire"),
    ("CAN error frame: bus off", "Bus off", "60 ohms"),
    ("I2C 0x48: no answer (NACK)", "Device 0x48 does not answer", "pull-up"),
    ("Node 5 EMCY 3210: Voltage inside the device", "Node 5: Voltage inside the device", "3210"),
])
def test_faults_are_explained(text, title, has):
    got = faulthelp.explain(text)
    assert got["title"] == title
    assert has in " ".join([got["means"], *got["check"]]) and got["check"]


def test_every_fault_the_decoders_make_has_a_real_explanation():
    generic = faulthelp.explain("nothing knows this one")["means"]
    seen = [f for _, i in ALL for f in i["faults"]]
    seen += build_stream("nmea").feed(GGA.replace(b"*47", b"*48"))[0]["faults"]
    assert len(seen) >= 5
    for text in seen:
        got = faulthelp.explain(text)
        assert got["means"] != generic and "{" not in got["title"] + got["means"] + "".join(got["check"]), text


def test_nothing_in_the_explanations_reads_like_code():
    for entry in faulthelp.ENTRIES:
        for text in entry[1:3] + tuple(entry[3]):
            assert "\u2014" not in text and "None" not in text and "errno" not in text.lower()


# Verdicts and errors ------------------------------------------------------------------

@pytest.mark.parametrize("cfg, text, title", [
    ({"type": "serial"}, "[Errno 2] could not open port /dev/ttyUSB0: [Errno 2] No such file or directory: '/dev/ttyUSB0'", "The adapter is not plugged in"),
    ({"type": "serial"}, "OSError: port in use by SDR Monitor", "SDR Monitor is using this port"),
    ({"type": "serial"}, "[Errno 11] Could not exclusively lock port /dev/ttyUSB0: [Errno 11] Resource temporarily unavailable", "Another program is using this port"),
    ({"type": "serial"}, "device reports readiness to read but returned no data (device disconnected?)", "The adapter was unplugged or lost power"),
    ({"type": "modbus-rtu", "unit": 7}, "Modbus Error: [Input/Output] No response received after 0 retries, continue with next request", "Unit 7 does not answer"),
    ({"type": "modbus-tcp", "host": "192.0.2.9", "tcp_port": 502, "unit": 1}, "192.0.2.9:502: could not connect", "192.0.2.9 does not answer"),
    ({"type": "tcp-client", "host": "192.0.2.9", "tcp_port": 4001}, "[Errno 111] Connection refused", "192.0.2.9 is there, but nothing listens on port 4001"),
    ({"type": "mqtt", "host": "broker.example.com", "tcp_port": 1883}, "broker refused the connection: Not authorized", "The broker refused to let this tool in"),
    ({"type": "mqtt", "host": "broker.example.com", "tcp_port": 1883}, "[Errno -2] Name or service not known", "The name broker.example.com is not known here"),
    ({"type": "tcp-server", "tcp_port": 5020, "bind": "0.0.0.0"}, "[Errno 98] Address already in use", "Port 5020 is taken on this device"),
    ({"type": "can", "interface": "can0"}, "can0 is down. Bring it up first: ip link set can0 up", "can0 is switched off"),
])
def test_errors_say_what_happened_and_what_to_do(cfg, text, title):
    got = plain.error(cfg, text)
    assert got["title"] == title and len(got["text"]) > 20
    assert "Errno" not in got["text"] and "/dev/" not in got["text"]


def test_an_unknown_error_loses_its_number():
    got = plain.error({"type": "udp", "tcp_port": 1, "bind": "x"}, "[Errno 71] Protocol error")
    assert got["text"] == "Protocol error. It tries again by itself."


def verdict(items=0, damaged=0, faults=0, **row):
    n = {"items": items, "damaged": damaged, "faults": faults, "rate": items / 60, "share": damaged / items if items else 0}
    base = {"state": "running", "since": 1000 - 60, "last_item": 999, "counts": {"items": items, "bytes": 10 * items}, "error": ""}
    return plain.verdict({"type": "modbus-sniff", "enabled": True}, {**base, **row}, n, 1000)


def test_verdicts():
    assert verdict()["title"] == "Connected, but the line is silent"
    assert verdict(items=30, damaged=30, faults=30)["action"] == "identify"
    assert verdict(items=100, damaged=30, faults=30)["tone"] == "bad"
    assert verdict(items=100, damaged=3, faults=3)["title"] == "Some frames are damaged"
    assert verdict(items=100, faults=3)["title"] == "It reads well, and reports faults"
    assert verdict(items=120) == {"tone": "ok", "title": "It reads well", "text": "2 frames a second.", "action": ""}
    assert verdict(items=5, last_item=700)["title"] == "It has gone quiet"
    assert verdict(state="stopped")["action"] == "resume"


# Rates and values --------------------------------------------------------------------

def test_meter_rate_and_share():
    m = Meter()
    for i in range(60):
        for _ in range(4):
            m.add("a", i % 10 == 0, i % 10 == 0, 1000 + i)
    got = m.read("a", now=1060)
    assert got["rate"] == 4 and got["share"] == 0.1 and got["items"] == 240
    assert m.read("a", now=1200) == {"rate": 0, "items": 0, "damaged": 0, "faults": 0, "share": 0}
    assert m.read("nobody", now=1060)["items"] == 0


def test_a_trace_keeps_the_last_while_whole_and_the_past_coarse():
    t = Trace()
    for i in range(20000):
        t.add(i, i)
    assert len(t.t) <= 2048 and t.t[0] == 0 and list(t.t[-900:]) == list(range(19100, 20000))
    assert all(a < b for a, b in zip(t.t, t.t[1:]))


def test_values_hold_each_quantity_once():
    v = Values()
    for n in range(5):
        for item in sniff(rtu(5, 4, 0, 0, 0, 10), meter_reply(2300 + n, *PZEM[1:])):
            v.add("bench", item, 100 + n)
    rows, total = v.list()
    volts = next(r for r in rows if r["label"] == "Voltage")
    assert total == 7 and volts["shown"] == "230.4" and volts["group"] == "Unit 5" and volts["count"] == 5
    assert volts["low"] == "230.0" and volts["high"] == "230.4" and len(volts["spark"]) == 5
    full = v.one(volts["id"])
    assert full["t"][0] == 100 and full["v"][-1] == 230.4
    state = next(r for r in rows if r["label"] == "Alarm")
    assert not state["numeric"] and v.one(state["id"])["changes"] == [{"ts": 100, "text": "No alarm"}]
    assert v.list(q="unit volt")[1] == 1
    v.forget("bench")
    assert v.list() == ([], 0)


def test_a_position_keeps_the_places_that_move():
    v = Values()
    v.add("gps", build_stream("nmea").feed(GGA)[0], 1)
    assert {r["name"]: r["shown"] for r in v.list()[0]}["lat"] == "48.11730"


def test_values_from_a_board_that_prints_text():
    item = build_stream("lines").feed(b"Temp: 23.4 C, Humidity=51 %\n")[0]
    assert [(r["label"], r["value"], r["unit"]) for r in words.readings(item)] == [("Temp", 23.4, "C"), ("Humidity", 51, "%")]
