"""What the device's screen asks for: the live list, values, faults, previews, the search and sends."""

import json
import stat
import time

import pytest
from conftest import METER_MAP, allow_writes, wait_for
from test_app import BAD, GGA, PORT, add, running

from bus_monitor.sources.demo import DemoSource, Meters


@pytest.fixture
def demo(make, monkeypatch):
    """A client whose demo meters run fast, with a fault in every other round."""
    monkeypatch.setattr(DemoSource, "GAP", 0.005)
    client, mgr = make()
    add(client, id="demo", name="Demo Meters", type="demo", interval=0.2, fault_every=2)
    wait_for(lambda: len(mgr.faults.rows) >= 2, 15)
    return client, mgr


def get(client, url, **params):
    r = client.get(url, params=params)
    assert r.status_code == 200, r.text
    return r.json()


# The simulator ------------------------------------------------------------------------

def test_demo_meters_are_real_frames_marked_simulated(demo):
    client, mgr = demo
    rows = get(client, "/api/live", source="demo")["items"]
    lines = [r["words"] for r in rows]
    assert any(x.startswith("Unit 1: voltage 2") for x in lines) and any(x.startswith("Asked unit 5 for voltage") for x in lines)
    assert all(r["simulated"] for r in rows if r["kind"] in ("frame", "fault"))
    over = get(client, "/api/overview")
    assert over["sources"][0]["simulated"] and over["sources"][0]["traffic"]["items"] > 0


def test_the_demo_goes_through_every_trouble():
    m = Meters()
    assert [len(m.exchanges(t)) for t in ("damaged", "sag", "refused", "silent", "alarm")] == [3, 3, 4, 3, 3]
    assert m.exchanges("silent")[2][1] == b""


def test_simulated_faults_raise_no_alert(demo):
    client, _ = demo
    s = get(client, "/api/summary")
    assert s["alerts"] == [] and s["tone"] == "ok" and s["text"] == "Demo meters"


# The live list -------------------------------------------------------------------------

def test_live_filters_and_pages(make, hw):
    client, mgr = make()
    add(client, id="gps", name="Boat GPS", type="serial", port=PORT, decoder="nmea")
    running(mgr, "gps")
    hw.serial[PORT].feed((GGA + BAD) * 30)
    wait_for(lambda: mgr.sources["gps"].counts["items"] >= 60)
    mgr.drain()
    first = get(client, "/api/live", limit=20)
    assert len(first["items"]) == 20 and first["more"]
    assert first["items"][0]["id"] > first["items"][-1]["id"]
    older = get(client, "/api/live", limit=20, before=first["at"])
    assert older["items"][0]["id"] < first["items"][-1]["id"]
    assert get(client, "/api/live", since=first["items"][0]["id"])["items"] == []
    faults = get(client, "/api/live", kind="faults")["items"]
    assert len(faults) == 30 and all(f["damaged"] and "wrong checksum" in f["words"] for f in faults)
    assert len(get(client, "/api/live", q="8 satellites")["items"]) == 30
    assert get(client, "/api/live", q="no such words")["items"] == []
    assert [e["kind"] for e in get(client, "/api/live", kind="events")["items"]] == ["status"]


def test_questions_can_be_left_out(demo):
    client, _ = demo
    rows = get(client, "/api/live", questions="false")["items"]
    assert rows and not any(r["question"] or r["words"].startswith("Asked") for r in rows)


def test_one_frame_taken_apart(demo):
    client, _ = demo
    row = next(r for r in get(client, "/api/live", questions="false")["items"] if r["words"].startswith("Unit 1: voltage"))
    f = get(client, f"/api/frame/{row['id']}")
    volts = next(p for p in f["parts"] if p["label"] == "Voltage")
    assert volts["at"] == [3, 7] and f["bytes"].split()[0] == "01" and f["older"] < row["id"]
    assert client.get("/api/frame/99999999").status_code == 404


# Values ----------------------------------------------------------------------------------

def test_values_and_one_with_its_trace(demo):
    client, _ = demo
    rows = get(client, "/api/values")["values"]
    names = {(r["group"], r["label"]) for r in rows}
    assert {("Unit 1", "Voltage"), ("Unit 5", "Voltage"), ("Unit 5", "Power")} <= names
    volts = next(r for r in rows if (r["group"], r["label"]) == ("Unit 1", "Voltage"))
    one = get(client, f"/api/values/{volts['id']}")
    assert len(one["t"]) == len(one["v"]) >= 2 and one["source_name"] == "Demo Meters" and one["unit"] == "V"
    assert client.get("/api/values/none").status_code == 404


# Faults ----------------------------------------------------------------------------------

def test_a_fault_with_its_meaning_and_the_frames_around_it(demo):
    client, _ = demo
    rows = get(client, "/api/faults/explained")["faults"]
    crc = next(r for r in rows if r["title"] == "Damaged Modbus frames")
    f = get(client, "/api/faults/one", source=crc["source"], fault=crc["fault"])
    assert len(f["check"]) >= 4 and f["times"][0]["event"] == f["event"] and sum(n for _, n in f["minutes"]) == f["count"]
    here = [r["id"] for r in f["around"]]
    assert f["event"] in here and here == sorted(here, reverse=True) and len(here) > 3


def test_cleared_faults_stay_cleared_after_a_restart(make, hw):
    client, mgr = make()
    add(client, id="gps", type="serial", port=PORT, decoder="nmea")
    running(mgr, "gps")
    hw.serial[PORT].feed(BAD + b"nonsense\r\n")
    wait_for(lambda: len(mgr.faults.rows) >= 2)
    one = next(f for f in get(client, "/api/faults/explained")["faults"] if "checksum" in f["fault"])
    assert client.post("/api/faults/clear", json={"source": "gps", "fault": one["fault"]}).json()["cleared"] == 1
    client.__exit__(None, None, None)
    client2, mgr2 = make()
    left = get(client2, "/api/faults/explained")["faults"]
    assert [f["fault"] for f in left] == ["not an NMEA sentence"]
    client2.post("/api/faults/clear", json={})
    assert mgr2.faults.list() == []
    client2.__exit__(None, None, None)
    _, mgr3 = make()
    assert mgr3.faults.list() == []


# The launcher's tile ----------------------------------------------------------------------

def test_summary_counts_and_alerts(make, hw):
    client, mgr = make()
    assert get(client, "/api/summary")["text"] == "Nothing set up yet"
    add(client, id="gps", name="Boat GPS", type="serial", port=PORT, decoder="nmea")
    running(mgr, "gps")
    assert get(client, "/api/summary") == {"text": "1 source", "tone": "ok", "badge": "", "alerts": []}
    hw.serial[PORT].feed(BAD * 3)
    wait_for(lambda: mgr.faults.rows and next(iter(mgr.faults.rows.values()))["count"] == 3)
    s = get(client, "/api/summary")
    assert (s["text"], s["tone"], s["badge"]) == ("1 source, 1 fault", "warn", "1")
    assert s["alerts"][0]["title"] == "Damaged GPS sentence" and s["alerts"][0]["text"] == "Boat GPS, 3 times"
    again = get(client, "/api/summary")["alerts"][0]["id"]
    assert again == s["alerts"][0]["id"]  # the same fault is the same notification


def test_a_broken_source_is_an_alert(make):
    client, mgr = make()
    add(client, id="plc", name="PLC", type="tcp-client", host="127.0.0.1", tcp_port=1)
    wait_for(lambda: mgr.sources["plc"].state == "error")
    s = get(client, "/api/summary")
    assert s["tone"] == "bad" and s["alerts"][0]["id"] == "source-plc" and "nothing listens" in s["alerts"][0]["title"]


# Adding a source ---------------------------------------------------------------------------

def test_what_is_plugged_in(make):
    client, _ = make()
    add(client, id="gps", name="Boat GPS", type="serial", port=PORT, decoder="nmea")
    f = get(client, "/api/found")
    assert f["serial"][0]["title"] == "USB serial or RS-485 adapter (FTDI FT232R)" and f["serial"][0]["used_by"] == "Boat GPS"
    assert f["serial"][1]["title"] == "Serial pins on this device" and f["can_switch"] is False


def test_preview_shows_what_a_source_would_hear_and_saves_nothing(make, hw):
    client, mgr = make()
    cfg = {"type": "serial", "port": PORT, "decoder": "nmea", "capture": True}
    assert client.post("/api/preview", json=cfg).json()["running"]
    wait_for(lambda: PORT in hw.serial)
    hw.serial[PORT].feed(GGA * 5)
    p = wait_for(lambda: (lambda x: x if x["count"] >= 6 else None)(get(client, "/api/preview")))
    assert p["items"][0]["words"].startswith("GPS fix, 8 satellites") and p["verdict"]["tone"] == "ok"
    assert any(v["label"] == "Latitude" for v in p["values"])
    assert mgr.configs == [] and get(client, "/api/live")["items"] == [] and not list((mgr.state_dir / "captures").iterdir())
    client.post("/api/preview/stop")
    assert get(client, "/api/preview") == {"running": False} and hw.serial[PORT].closed


def test_preview_of_a_change_pauses_the_source_and_gives_back(make, hw):
    client, mgr = make()
    cfg = add(client, id="gps", name="Boat GPS", type="serial", port=PORT, decoder="nmea")
    running(mgr, "gps")
    r = client.post("/api/preview", json={**cfg, "baud": 4800})
    assert r.status_code == 409 and "Boat GPS uses this port" in r.json()["detail"]
    assert client.post("/api/preview", json={**cfg, "baud": 4800, "pause": True}).status_code == 200
    assert "gps" not in mgr.sources and get(client, "/api/overview")["sources"][0]["verdict"]["title"] == "Lent out"
    # Saving the change ends the preview and starts the source with it.
    assert client.post("/api/sources", json={**cfg, "baud": 4800}).status_code == 200
    running(mgr, "gps")
    assert not mgr.lent and mgr.config_of("gps")["baud"] == 4800


def test_a_forgotten_preview_ends_by_itself(make, monkeypatch):
    from bus_monitor import preview

    monkeypatch.setattr(preview, "LEFT_ALONE", 0.2)
    client, mgr = make()
    add(client, id="gps", type="serial", port=PORT, decoder="nmea")
    running(mgr, "gps")
    client.post("/api/preview", json={"type": "serial", "port": PORT, "decoder": "raw", "pause": True})
    running(mgr, "gps") if "gps" in mgr.sources else wait_for(lambda: "gps" in mgr.sources, 5)
    assert mgr.preview.source is None


def test_wrong_settings_come_back_as_sentences(make):
    client, _ = make()
    r = client.post("/api/sources", json={"type": "modbus-tcp", "host": "not a host"}).json()
    assert r["says"]["host"] == "This takes an IP address or a host name." and r["detail"] == r["says"]["host"]
    assert "one of" in client.post("/api/preview", json={"type": "serial", "port": PORT, "baud": 5}).json()["says"]["baud"]


def test_a_port_that_is_taken_says_by_whom(make):
    client, _ = make()
    add(client, id="a", name="Meter Cabinet", type="modbus-sniff", port=PORT)
    r = client.post("/api/sources", json={"type": "serial", "port": PORT}).json()
    assert r["detail"] == "Meter Cabinet already uses this one. Pause that source first, or choose another."


def test_a_search_on_the_network_pauses_who_is_connected_there(make, modbus_server):
    client, mgr = make()
    add(client, id="m", name="Boiler", type="modbus-tcp", host="127.0.0.1", tcp_port=modbus_server.port, count=2, interval=0.2)
    running(mgr, "m")
    want = {"host": "127.0.0.1", "tcp_port": modbus_server.port, "first": 1, "last": 1}
    r = client.post("/api/scan", json=want)
    assert r.status_code == 409 and "Boiler uses this port" in r.json()["detail"]
    assert client.post("/api/scan", json={**want, "pause": True}).status_code == 200
    wait_for(lambda: not get(client, "/api/scan")["running"], 20)
    running(mgr, "m")


def test_mqtt_password_is_kept_apart_and_never_shown(make):
    client, mgr = make()
    cfg = {"id": "broker", "type": "mqtt", "host": "192.0.2.5", "username": "bench", "enabled": False, "password": "s3cret"}
    r = client.post("/api/sources", json=cfg)
    assert "s3cret" not in r.text and mgr.password("broker") == "s3cret"
    path = mgr.state_dir / "passwords.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    for url in ("/api/sources", "/api/state", "/api/overview", "/api/meta"):
        assert "s3cret" not in client.get(url).text
    client.post("/api/sources", json={k: v for k, v in cfg.items() if k != "password"})
    assert mgr.password("broker") == "s3cret"  # saving without one keeps it
    client.post("/api/sources", json={**cfg, "password": ""})
    assert mgr.password("broker") == ""


def test_a_changed_source_keeps_its_place(make):
    client, mgr = make()
    for sid in ("a", "b", "c"):
        add(client, id=sid, type="demo", enabled=False)
    add(client, id="b", type="demo", name="Middle", enabled=False)
    assert [c["id"] for c in mgr.configs] == ["a", "b", "c"]


# The Modbus search ---------------------------------------------------------------------------

def test_search_finds_devices_and_offers_them_as_sources(make, modbus_server):
    client, mgr = make()
    want = {"host": "127.0.0.1", "tcp_port": modbus_server.port, "first": 1, "last": 4}
    assert client.post("/api/scan", json=want).status_code == 200
    s = wait_for(lambda: (lambda x: None if x["running"] else x)(get(client, "/api/scan")), 30)
    assert [f["unit"] for f in s["found"]] == [1, 3] and s["says"] == "Found 2 devices."
    assert modbus_server.writes == []
    cfg = s["found"][0]["cfg"]
    assert cfg["type"] == "modbus-tcp" and cfg["unit"] == 1
    add(client, **cfg)
    wait_for(lambda: any(src.state == "running" for src in mgr.sources.values()))


class Bench:
    """A pymodbus client on a line with one device, which answers only at its own settings."""

    asked: list = []
    MODEL = 60062  # a Riden RD6006

    def __init__(self, key, cfg):
        self.cfg, self.connected = cfg, False

    async def connect(self):
        self.connected = True
        return True

    def close(self):
        self.connected = False

    def _answer(self, table, address, count, unit):
        from pymodbus.exceptions import ModbusIOException

        Bench.asked.append((self.cfg["baud"], self.cfg["parity"], unit, table, address))
        if (self.cfg["baud"], self.cfg["parity"], unit) != (19200, "E", 9):
            raise ModbusIOException("No response received after 0 retries")

        class Reply:
            registers, exception_code = [Bench.MODEL + i if address + i == 0 else 0 for i in range(count)], 2

            def isError(self):
                return table == "input" or address + count > 200

        return Reply()

    async def read_holding_registers(self, address, count, device_id):
        return self._answer("holding", address, count, device_id)

    async def read_input_registers(self, address, count, device_id):
        return self._answer("input", address, count, device_id)

    async def write_register(self, address, value, device_id):
        return self._answer("holding", address, 1, device_id)


def test_search_sweeps_the_settings_and_stops_at_the_right_one(make):
    Bench.asked = []
    client, _ = make(modbus_factory=Bench)
    client.post("/api/scan", json={"port": PORT, "first": 8, "last": 10})
    s = wait_for(lambda: (lambda x: None if x["running"] else x)(get(client, "/api/scan")), 30)
    assert [(f["unit"], f["baud"], f["parity"]) for f in s["found"]] == [(9, 19200, "E")]
    assert s["found"][0]["map"]["id"] == "riden-rd6006" and s["found"][0]["map"]["sure"]
    assert s["found"][0]["cfg"]["map"] == "riden-rd6006" and "It is a Riden" in s["found"][0]["says"]
    tried = list(dict.fromkeys(a[:2] for a in Bench.asked))
    assert tried == [(9600, "N"), (9600, "E"), (19200, "N"), (19200, "E")]  # nothing after the setting that answered


def test_search_says_when_nothing_answers(make):
    client, _ = make(modbus_factory=Bench)
    client.post("/api/scan", json={"port": PORT, "first": 1, "last": 2, "baud": 9600, "parity": "N"})
    s = wait_for(lambda: (lambda x: None if x["running"] else x)(get(client, "/api/scan")), 30)
    assert s["found"] == [] and s["says"].startswith("Nothing answered. Check the power")


@pytest.mark.parametrize("body", [{"port": "/etc/passwd"}, {"port": PORT, "first": 9, "last": 2}, {"port": PORT, "last": 300},
                                  {"host": "a b", "first": 1}, {"port": PORT, "baud": 12}, {"port": PORT, "first": "1"}])
def test_search_requests_are_checked(make, body):
    client, mgr = make()
    r = client.post("/api/scan", json=body)
    assert r.status_code == 400 and r.json()["detail"].endswith(".")
    assert not mgr.scan.running()


# Sending ---------------------------------------------------------------------------------------

def test_what_would_go_out_is_shown_with_writes_off(make, modbus_server):
    client, mgr = make()
    client.post("/api/maps", content=METER_MAP)
    add(client, id="m", name="Bench meter", type="modbus-tcp", host="127.0.0.1", tcp_port=modbus_server.port, map="bench-meter", interval=0.2)
    running(mgr, "m")
    action = {"type": "modbus-write", "source": "m", "unit": 1, "register": "setpoint", "value": 12}
    d = client.post("/api/write/check", json={"action": action}).json()
    assert d["words"] == "Set setpoint of unit 1 to 12 V" and d["bytes"] == "01 06 00 02 00 0C" and d["now"] == "50 V"
    assert "token" not in d and modbus_server.writes == []
    assert client.post("/api/write/prepare", json={"action": action}).status_code == 403


def test_a_failed_send_is_a_sentence(make, modbus_server, etc):
    client, mgr = make()
    allow_writes(etc)
    add(client, id="m", type="modbus-tcp", host="127.0.0.1", tcp_port=modbus_server.port, address=0, count=2, interval=0.2)
    running(mgr, "m")
    p = client.post("/api/write/prepare", json={"action": {"type": "modbus-write", "source": "m", "unit": 1, "address": 170, "values": [1]}}).json()
    r = client.post("/api/write/commit", json=p)
    assert r.status_code == 502 and r.json()["detail"].startswith("Unit 1 refused it: illegal data address")


def test_an_identifier_somebody_else_sends_takes_a_second_yes(make, hw, etc):
    import can

    client, mgr = make()
    allow_writes(etc)
    add(client, id="car", type="can", interface="can0", decoder="can-raw")
    running(mgr, "car")
    other = can.Bus(interface="virtual", channel=hw.can_channel)
    try:
        other.send(can.Message(arbitration_id=0x5C6, data=b"\x00\x04", is_extended_id=False))
        wait_for(lambda: mgr.sources["car"].counts["items"] >= 1)
        action = {"type": "can-send", "source": "car", "id": "5C6", "hex": "00 00"}
        r = client.post("/api/write/prepare", json={"action": action})
        assert r.status_code == 409 and "Another device is sending 5C6" in r.json()["detail"]
        assert client.post("/api/write/prepare", json={"action": {**action, "id": "5C7"}}).status_code == 200
        p = client.post("/api/write/prepare", json={"action": {**action, "anyway": True}}).json()
        assert client.post("/api/write/commit", json=p).status_code == 200
        assert other.recv(2).arbitration_id == 0x5C6
    finally:
        other.shutdown()


def test_a_source_that_only_listens_does_not_send(make, etc):
    client, mgr = make()
    allow_writes(etc)
    calls = []
    mgr.canlink = type("L", (), {"up": lambda self, *a: calls.append(a)})()
    add(client, id="car", name="Car", type="can", interface="can0", decoder="obd2", bitrate=500000)
    running(mgr, "car")
    assert calls == [("can0", 500000, True, 0)]
    r = client.post("/api/write/prepare", json={"action": {"type": "obd-request", "source": "car", "mode": "03"}})
    assert r.status_code == 400 and "Turn Listen Only off" in r.json()["detail"]


def test_talking_on_a_can_bus_needs_writes(make):
    client, mgr = make()
    mgr.canlink = type("L", (), {"up": lambda self, *a: pytest.fail("switched on")})()
    add(client, id="car", type="can", interface="can0", decoder="obd2", bitrate=500000, listen_only=False)
    wait_for(lambda: mgr.sources["car"].state == "error")
    assert get(client, "/api/overview")["sources"][0]["verdict"]["title"] == "This source would talk on the bus"


# Registers and recordings ------------------------------------------------------------------------

def test_registers_can_be_searched(make):
    client, _ = make()
    r = get(client, "/api/registers", q="voltage sdm120")
    assert r["registers"][0]["label"] == "Voltage" and r["registers"][0]["map"] == "eastron-sdm120"
    assert get(client, "/api/registers", q="")["total"] == 0


def test_a_kept_capture_can_be_decoded_again(make, hw):
    client, mgr = make()
    add(client, id="gps", type="serial", port=PORT, decoder="raw", capture=True)
    running(mgr, "gps")
    hw.serial[PORT].feed(GGA * 4)
    wait_for(lambda: mgr.sources["gps"].counts["bytes"] >= 4 * len(GGA))
    r = client.post("/api/captures/gps.bin/replay", params={"decoder": "nmea"})
    assert r.json()["items"] == 4 and r.json()["source"] == "replay-gps"
    assert client.post("/api/captures/..%2Fbus.db/replay", params={"decoder": "nmea"}).status_code == 404
    mgr.drain()
    assert get(client, "/api/live", source="replay-gps")["items"][0]["name"] == "Recording gps"


def test_every_action_refuses_another_sites_page(make):
    client, _ = make()
    for url in ("/api/preview", "/api/identify", "/api/scan", "/api/faults/clear", "/api/write/check", "/api/captures/x.bin/replay"):
        r = client.post(url, json={}, headers={"origin": "http://evil.example.com"})
        assert r.status_code == 403, url


def test_the_polled_answers_do_not_wait_for_a_stuck_source(demo):
    client, _ = demo
    for url in ("/api/overview", "/api/summary", "/api/values"):
        t0 = time.monotonic()
        client.get(url)
        assert time.monotonic() - t0 < 0.5, url


def test_no_answer_holds_a_raw_error(make):
    """Nothing an endpoint of the screen says carries an errno or a Python exception."""
    client, mgr = make()
    add(client, id="x", type="tcp-client", host="127.0.0.1", tcp_port=1)
    wait_for(lambda: mgr.sources["x"].state == "error")
    text = json.dumps([get(client, "/api/overview")["sources"][0]["verdict"], get(client, "/api/summary")])
    assert "Errno" not in text and "Error" not in text and "Traceback" not in text
