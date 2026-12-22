"""Listening to a line and saying what it is. The line is bits in time (conftest.uart), so a wrong speed really is garbage."""

import json

import pytest
from conftest import Line, uart, wait_for

from benchkit import vedirect
from benchkit.codec import crc16_modbus
from bus_monitor import identify, match
from bus_monitor.sources.demo import Meters

PORT = "/dev/serial/by-id/usb-FTDI_FT232R_USB_UART_A10K1234-if00-port0"
GGA = b"$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47\r\n"


def rtu(*body):
    b = bytes(body)
    return b + crc16_modbus(b).to_bytes(2, "little")


def talk() -> list[bytes]:
    m = Meters()
    return [x for _ in range(6) for pair in m.exchanges() for x in pair]


@pytest.fixture
def listen(make, hw, monkeypatch):
    """listen(line) -> (result, status). Each setting ends when it has heard enough, not when a clock says so, so a
    busy machine changes nothing; the times only bound the settings at which hardly a byte comes through."""
    client, mgr = make()
    mgr.identify.wait_s, mgr.identify.dwell_min, mgr.identify.dwell_max, mgr.identify.can_dwell = 0.3, 0.3, 0.6, 0.1
    mgr.identify.enough = 450

    def go(line, port=PORT, **body):
        if line is not None:
            monkeypatch.setattr(hw, "open_serial", lambda cfg, timeout: line)
            mgr.openers["serial"] = lambda cfg, timeout: line
        r = client.post("/api/identify", json={"port": port, **body})
        assert r.status_code == 200, r.text
        wait_for(lambda: not client.get("/api/identify").json()["running"], 30)
        state = client.get("/api/identify").json()
        return state["result"], state

    go.client, go.mgr = client, mgr
    return go


def test_the_fake_uart_is_only_right_at_the_right_setting():
    data = b"Hello, wires" * 3
    assert uart(data, (19200, "E", 8, 1), (19200, "E", 8, 1)) == data
    assert uart(data, (9600, "N", 8, 2), (9600, "N", 8, 1)) == data
    for wrong in ((9600, "E", 8, 1), (19200, "O", 8, 1), (19200, "N", 8, 1), (38400, "E", 8, 1)):
        assert uart(data, (19200, "E", 8, 1), wrong) != data


@pytest.mark.parametrize("sent", [(19200, "E", 8, 1), (9600, "N", 8, 1), (38400, "N", 8, 1), (9600, "O", 8, 1), (2400, "N", 8, 1)])
def test_modbus_is_found_with_its_settings_units_and_maps(listen, sent):
    line = Line(talk(), sent)
    result, state = listen(line)
    cfg = result["proposals"][0]["cfg"]
    assert result["kind"] == "found" and result["sure"] == "Sure"
    assert (cfg["type"], cfg["baud"], cfg["parity"]) == ("modbus-sniff", sent[0], sent[1])
    assert "Units 1 and 5 are talking" in result["text"]
    assert cfg["unit_maps"] == {"1": "eastron-sdm120", "5": "pzem-004t-v3"}
    assert line.written == b"" and line.closed  # it only ever listened
    assert state["tries"][-1]["look"] == "Modbus RTU"
    # One button adds it as it is.
    assert listen.client.post("/api/sources", json=cfg).status_code == 200


@pytest.mark.parametrize("said, sent, decoder, extra", [
    ([GGA] * 4, (4800, "N", 8, 1), "nmea", {}),
    ([vedirect.make_block({"PID": "0xA053", "V": "12800", "I": "-120", "VPV": "33000", "CS": "3"})] * 3, (19200, "N", 8, 1), "vedirect", {}),
    ([b"0M!", b"00013\r\n", b"0D0!", b"0+3.14-2.0+7.1\r\n"], (1200, "E", 7, 1), "sdi12", {"bytesize": 7, "parity": "E"}),
    ([bytes([0] + [i % 256 for i in range(200)])] * 3, (250000, "N", 8, 2), "dmx", {"stopbits": 2}),
    ([bytes.fromhex("7E0510BF065C7E")] * 5, (115200, "N", 8, 1), "custom:balboa-style-spa", {}),
    ([b"Temp: 23.4 C\r\n", b"Humidity: 51 %\r\n"], (115200, "N", 8, 1), "lines", {}),
])
def test_other_protocols_are_found(listen, said, sent, decoder, extra):
    if decoder == "dmx":
        listen.mgr.identify.enough = 1300  # six packets
    result, _ = listen(Line(said, sent, pause=0.006))
    cfg = result["proposals"][0]["cfg"]
    assert cfg["decoder"] == decoder and cfg["baud"] == sent[0], result
    assert all(cfg[k] == v for k, v in extra.items())


def heard_at(said, sent, read, every=0.03):
    """[(time, bytes)] as a port set to `read` hears bursts sent at `sent`."""
    return [(n * every, got) for n, x in enumerate(said) if (got := uart(x, sent, read))]


@pytest.mark.parametrize("baud", [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200])
@pytest.mark.parametrize("what", ["question", "talk", "swapped"])
def test_a_slow_line_read_fast_is_not_called_lighting(baud, what):
    """At 250000 baud a slower line is mostly zeros, in bursts as regular as the master that asks."""
    said = {"question": [], "talk": talk(), "swapped": [bytes(b ^ 0xFF for b in x) for x in talk()]}[what]
    for unit in ((1, 4, 16, 32, 64, 128) if what == "question" else (0,)):
        if unit:
            said = [rtu(unit, 3, 0, 0, 0, 10)] * 12
        looks = identify.score(heard_at(said, (baud, "N", 8, 1), (250000, "N", 8, 1)), 250000, "N")
        assert not [x for x in looks if x["decoder"] == "dmx"], (unit, looks)


def test_two_bursts_that_happen_to_start_with_zero_are_not_lighting():
    """Caught on a busy machine: 38400 baud read at 250000, where two of six bursts began with a 0."""
    said = [bytes.fromhex(x) * 14 for x in ("00c0c0c0c000", "c000000000c0", "00c0c0000000", "c00000c0c000", "c0c0000000c0", "c000c0c00000")]
    assert not [x for x in identify.score([(n * 0.03, x) for n, x in enumerate(said)], 250000, "N") if x["decoder"] == "dmx"]


@pytest.mark.parametrize("channels", [[i % 256 for i in range(200)], [255, 0, 128] * 60, [0] * 512, [255] * 512, [0] * 24 + [77] + [0] * 487])
def test_lighting_is_still_found(channels):
    looks = identify.score([(n * 0.03, bytes([0, *channels])) for n in range(8)], 250000, "N")
    assert looks[0]["decoder"] == "dmx" and looks[0]["score"] >= 0.4


def test_silence_is_not_called_a_wrong_speed(listen):
    result, _ = listen(Line([]))
    assert result["kind"] == "silent" and result["proposals"] == [] and "A, B and ground" in result["text"]


def test_swapped_wires_are_mentioned_when_nothing_fits(listen):
    upside_down = [bytes(b ^ 0xFF for b in x) for x in talk()]
    result, _ = listen(Line(upside_down, (9600, "N", 8, 1)))
    assert result["kind"] == "unknown" and "swap" in result["text"]
    assert result["proposals"][0]["cfg"]["decoder"] == "raw"


def test_an_unknown_protocol_is_placed_by_the_ports_own_error_counts(listen, monkeypatch):
    """No decoder fits, but the port says at which speed the bits come out right."""
    line = Line([bytes((i * 37 + j * 11 + 5) % 251 for j in range(30)) for i in range(9)], (38400, "N", 8, 1))
    wrong = {"n": 0}

    def errors(port):
        wrong["n"] += 0 if (port.baudrate, port.parity) == (38400, "N") else 7
        return wrong["n"], 0

    calls = []
    monkeypatch.setattr(identify, "line_errors", lambda port: calls.append(1) or errors(port))
    result, _ = listen(line)
    cfg = result["proposals"][0]["cfg"]
    assert (cfg["decoder"], cfg["baud"]) == ("raw", 38400) and result["sure"] == "A guess"
    assert "no protocol this tool knows" in result["text"]


def test_a_port_that_never_counts_errors_proves_nothing(listen, monkeypatch):
    monkeypatch.setattr(identify, "line_errors", lambda port: (0, 0))
    result, _ = listen(Line([bytes((i * 37 + j * 11 + 5) % 251 for j in range(30)) for i in range(9)], (38400, "N", 8, 1)))
    assert result["kind"] == "unknown"


def test_an_error_is_a_sentence(listen):
    def broken(cfg, timeout):
        raise OSError(2, "could not open port: No such file or directory")

    listen.mgr.openers["serial"] = broken
    result, _ = listen(None)
    assert result["title"] == "The adapter is not plugged in" and "Errno" not in json.dumps(result)


def test_a_port_in_use_is_lent_and_given_back(listen, hw):
    client, mgr = listen.client, listen.mgr
    client.post("/api/sources", json={"id": "gps", "name": "Boat GPS", "type": "serial", "port": PORT, "decoder": "nmea"})
    wait_for(lambda: mgr.sources["gps"].state == "running")
    r = client.post("/api/identify", json={"port": PORT})
    assert r.status_code == 409 and r.json()["detail"] == "Boat GPS uses this port. Pause it for a moment?"
    listen(Line([GGA] * 4, (4800, "N", 8, 1)), pause=True)
    wait_for(lambda: "gps" in mgr.sources and mgr.sources["gps"].state == "running")
    assert not mgr.lent


def test_only_ports_from_the_list(listen):
    for port in ("/etc/passwd", "/dev/serial/by-id/../../sda", "eth0", ""):
        assert listen.client.post("/api/identify", json={"port": port}).status_code == 400


def test_stop_ends_it_early(listen):
    line = Line([b"\x55"], (9600, "N", 8, 1))
    listen.mgr.openers["serial"] = lambda cfg, timeout: line
    listen.client.post("/api/identify", json={"port": PORT})
    wait_for(lambda: listen.client.get("/api/identify").json()["phase"] in ("rhythm", "trying"))
    assert listen.client.post("/api/identify/stop").json()["running"] is False


# CAN ------------------------------------------------------------------------------

class Bus:
    def __init__(self, msgs):
        self.msgs = list(msgs)

    def recv(self, timeout):
        import can

        if not self.msgs:
            return None
        ident, ext, data = self.msgs.pop(0)
        if ident is None:
            return can.Message(arbitration_id=0x20000008, is_error_frame=True, data=bytes(8))
        return can.Message(arbitration_id=ident, is_extended_id=ext, data=data)

    def shutdown(self):
        pass


class FakeLink:
    def __init__(self):
        self.calls = []

    def up(self, iface, bitrate, listen_only=True, data_bitrate=0):
        self.calls.append((iface, bitrate, listen_only))


def test_can_bitrate_and_protocol(listen):
    link = listen.mgr.canlink = FakeLink()
    truck = [(0x0CF00400, True, bytes.fromhex("F07D7D401F00F07D")), (0x18FEEE00, True, bytes(8)), (0x18FEF100, True, bytes(8))] * 3

    listen.mgr.openers["can"] = lambda cfg: Bus(truck if link.calls[-1][1] == 250000 else [(None, True, b"")] * 5)
    result, state = listen(None, port="can0")
    assert "250 kbit/s" in result["title"] and "trucks" in result["text"] and "engine" in result["text"]
    assert all(c[2] is True for c in link.calls)  # listen-only at every bitrate
    assert result["proposals"][0]["cfg"] == {"type": "can", "name": "Truck Bus", "interface": "can0", "bitrate": 250000,
                                             "listen_only": True, "decoder": "j1939"}
    assert state["tries"][0]["look"] == "Only errors"


@pytest.mark.parametrize("msgs, kind", [
    ([{"id": 0x7DF, "ext": False, "data": b"\x02\x01\x0c"}, {"id": 0x7E8, "ext": False, "data": b"\x04\x41\x0c\x1a\xf8"}], "obd2"),
    ([{"id": 0x705, "ext": False, "data": b"\x05"}, {"id": 0x702, "ext": False, "data": b"\x7f"}, {"id": 0x185, "ext": False, "data": b"\x01"}], "canopen"),
    ([{"id": 0x123, "ext": False, "data": b"\x01\x02"}, {"id": 0x3E8, "ext": False, "data": b"\x05"}], "can-raw"),
])
def test_can_protocols_by_their_identifiers(msgs, kind):
    assert identify.classify_can(msgs)[0] == kind


# Register maps -----------------------------------------------------------------------

def test_a_wrong_map_does_not_fit(make):
    _, mgr = make()
    m = Meters()
    reply = m.exchanges()[2][1]
    words = [reply[i] << 8 | reply[i + 1] for i in range(3, len(reply) - 2, 2)]
    fits = match.from_blocks(mgr.maps, [("input", 0, words)], "rtu")
    assert [f["id"] for f in fits] == ["pzem-004t-v3"] and not fits[0]["sure"]
    assert match.from_blocks(mgr.maps, [("input", 0, [0] * 10)], "rtu") == []  # zeros say nothing
    assert match.from_blocks(mgr.maps, [("input", 0, [7, 65535, 12, 9, 41000, 3, 8, 1, 60000, 5])], "rtu") == []


def test_the_model_register_settles_it(make):
    _, mgr = make()
    m = mgr.maps["riden-rd6006"]
    reg = match.model_register(m)
    assert match.is_model(m, 60062) and not match.is_model(m, 60120) and not match.is_model(m, 60065)
    fits = match.from_blocks(mgr.maps, [("holding", reg["address"], [60062])], "rtu")
    assert fits == [{"id": "riden-rd6006", "title": m["title"], "score": 1.0, "sure": True, "why": ["model_id"]}]
