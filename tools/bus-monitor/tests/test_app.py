import hashlib
import json
import os
import re
import socket
import time
from pathlib import Path

import pytest
from conftest import allow_writes, events, free_port, wait_for

from benchkit import web
from benchkit.codec import crc16_modbus
from bus_monitor import app as app_module
from bus_monitor import config

GGA = b"$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47\r\n"
BAD = b"$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*48\r\n"
PORT = "/dev/serial/by-id/usb-FTDI_FT232R_USB_UART_A10K1234-if00-port0"


def rtu(*body):
    b = bytes(body)
    return b + crc16_modbus(b).to_bytes(2, "little")


def add(client, **cfg):
    r = client.post("/api/sources", json=cfg)
    assert r.status_code == 200, r.text
    return r.json()["source"]


def running(mgr, sid):
    return wait_for(lambda: mgr.sources[sid].state == "running")


# Page and health --------------------------------------------------------------

def test_health_and_page(make):
    client, _ = make()
    assert client.get("/healthz").json() == {"ok": True, "version": "0.4.0"}
    client.cookies.set("ui_theme", "nord")
    client.cookies.set("ui_mode", "dark")
    desk = client.get("/").text
    assert "data-dt-desk" in desk and "data-dt-desk" not in client.get("/panel").text and "__V__" not in desk
    page = client.get("/configuration").text
    assert 'data-theme="nord" data-mode="dark"' in page and "<title>Bus Monitor Configuration</title>" in page
    for section in ("Sources", "Live", "Faults", "Register maps", "Frame definitions", "Adapters", "Writes"):
        assert f">{section}<" in page
    assert client.get("/favicon.ico").status_code == 200


def test_panel_page_and_touch_kit(make):
    client, _ = make()
    client.cookies.set("ui_theme", "nord")
    client.cookies.set("ui_mode", "light")
    r = client.get("/panel")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    page = r.text
    assert 'data-theme="nord" data-mode="light"' in page and "__V__" not in page
    assets = re.findall(r'(?:src|href)="(/static/[^"?]+)', page)
    assert {"/static/touch/touch.js", "/static/touch/touch.css", "/static/uibroker/finishes.css", "/static/panel.js",
            "/static/panel-live.js", "/static/panel-add.js"} <= set(assets)
    for asset in assets:
        assert client.get(asset).status_code == 200, asset


def panel_scripts() -> dict[str, str]:
    static = Path(app_module.__file__).parent / "static"
    return {p.name: p.read_text() for p in sorted(static.glob("panel*.js"))}


def test_only_the_send_page_sends_and_only_what_was_confirmed():
    for name, text in panel_scripts().items():
        assert ("/api/write" in text) == (name == "panel-send.js"), name
    send = panel_scripts()["panel-send.js"]
    assert send.count("/api/write/commit") == 1 and "token: p.token" in send and "BM.f.hold(" in send


def test_the_screen_never_sends_people_to_a_computer_and_has_help():
    text = "\n".join(panel_scripts().values())
    for word in ("use a computer", "web page on", "Previous", "\u2014", "Errno"):
        assert word not in text, word
    pages = re.findall(r"BM\.pages\.(\w+) = \{\n\s+label: .*\n\s+help: \{", text)
    assert sorted(pages) == ["faults", "identify", "library", "live", "send", "sources"]


def test_every_part_of_the_kit_the_screen_uses_exists():
    kit = (Path(web.TOUCH) / "touch.js").read_text()
    text = "\n".join(panel_scripts().values())
    icons = set(re.findall(r"icon: '(\w+)'", text))
    drawn = set(re.findall(r"^    (\w+): '<", kit, re.M))
    assert icons <= drawn, icons - drawn


def test_device_address(make):
    client, _ = make()
    d = client.get("/api/device").json()
    assert set(d) == {"hostname", "address", "port"} and isinstance(d["address"], str)


def test_meta_lists_types_and_decoders(make):
    client, _ = make()
    m = client.get("/api/meta").json()
    assert set(m["schema"]) >= {"serial", "modbus-sniff", "modbus-rtu", "modbus-tcp", "tcp-client", "tcp-server",
                                "udp", "can", "i2c", "spi", "one-wire", "mqtt"}
    assert "custom:balboa-style-spa" in m["decoders"]["stream"] and "j1939" in m["decoders"]["can"]


# Validation -------------------------------------------------------------------

@pytest.mark.parametrize("cfg, field", [
    ({"type": "serial", "port": "/etc/passwd"}, "port"),
    ({"type": "serial", "port": "/dev/serial/by-id/../../sda"}, "port"),
    ({"type": "serial", "port": "/dev/ttyUSB0", "baud": 12345}, "baud"),
    ({"type": "serial", "port": "/dev/ttyUSB0", "decoder": "custom:none"}, "decoder"),
    ({"type": "modbus-tcp", "host": "bad host;rm", "tcp_port": 502}, "host"),
    ({"type": "modbus-tcp", "host": "192.0.2.10", "tcp_port": 70000}, "tcp_port"),
    ({"type": "modbus-tcp", "host": "192.0.2.10", "map": "no-such-map"}, "map"),
    ({"type": "modbus-rtu", "port": "/dev/ttyUSB0", "unit": 0}, "unit"),
    ({"type": "can", "interface": "eth0"}, "interface"),
    ({"type": "i2c", "bus": "/dev/i2c-x"}, "bus"),
    ({"type": "spi", "device": "/dev/spidev0"}, "device"),
    ({"type": "mqtt", "host": "broker.example.com", "topic": "a/#/b"}, "topic"),
    ({"type": "mqtt", "host": "broker.example.com", "topic": "x" * 201}, "topic"),
    ({"type": "modbus-sniff", "port": "/dev/ttyUSB0", "unit_maps": {"300": "x"}}, "unit_maps"),
    ({"type": "serial", "port": "/dev/ttyUSB0", "name": "x" * 61}, "name"),
    ({"type": "tcp-server", "bind": "example.com", "tcp_port": 5020}, "bind"),
])
def test_sources_are_checked_at_the_door(make, cfg, field):
    client, _ = make()
    r = client.post("/api/sources", json=cfg)
    assert r.status_code == 400 and field in r.json()["fields"], r.text


def test_unknown_type_and_hostnames():
    with pytest.raises(config.ConfigError):
        config.check({"type": "bluetooth"}, {})
    ok = config.check({"type": "modbus-tcp", "host": "gateway.example.com"}, {"maps": {}})
    assert ok["host"] == "gateway.example.com" and ok["tcp_port"] == 502 and ok["unit"] == 1
    assert config.check_field({"kind": "byte", "default": 0, "min": 3, "max": 0x77}, "0x48", {}) == 0x48


def test_two_sources_cannot_share_a_port(make):
    client, _ = make()
    add(client, id="a", type="serial", port=PORT)
    r = client.post("/api/sources", json={"id": "b", "type": "modbus-sniff", "port": PORT})
    assert r.status_code == 400 and "already open" in r.text


# Serial -----------------------------------------------------------------------

def test_serial_nmea_items_faults_and_filter(make, hw):
    client, mgr = make()
    add(client, id="gps", type="serial", port=PORT, baud=4800, decoder="nmea")
    running(mgr, "gps")
    hw.serial[PORT].feed(GGA + BAD)
    wait_for(lambda: mgr.sources["gps"].counts["items"] >= 2)
    rows = [e for e in events(client, mgr, source="gps") if e["kind"] in ("frame", "fault")]
    assert [e["kind"] for e in rows] == ["frame", "fault"]
    item = rows[0]["data"]
    assert set(item) >= {"time", "source", "summary", "bytes", "fields", "faults", "ok"}
    assert item["fields"]["satellites"] == 8 and item["source"] == "gps"
    assert [e["kind"] for e in events(client, mgr, kind="fault")] == ["fault"]
    faults = client.get("/api/faults").json()
    assert faults["counts"] == {"gps": 1} and "checksum" in faults["faults"][0]["fault"]
    st = client.get("/api/state").json()
    assert st["sources"][0]["fault_total"] == 1 and st["sources"][0]["state"] == "running"


def test_serial_capture_is_kept_and_capped(make, hw):
    client, mgr = make()
    add(client, id="cap", type="serial", port=PORT, capture=True, capture_mb=1)
    running(mgr, "cap")
    hw.serial[PORT].feed(b"\x01\x02\x03")
    wait_for(lambda: mgr.sources["cap"].counts["bytes"] == 3)
    files = client.get("/api/captures").json()["captures"]
    assert files[0]["name"] == "cap.bin"
    assert client.get("/api/captures/cap.bin").content == b"\x01\x02\x03"
    assert client.get("/api/captures/..%2Fbus.db").status_code == 404


def test_serial_over_a_real_pty(tmp_path, hw, root):
    """pyserial itself, on a pseudo terminal: the path the device uses, minus the adapter."""
    import pty

    from bus_monitor.manager import Manager
    from bus_monitor.sources.streams import SerialSource

    master, slave = pty.openpty()
    mgr = Manager(tmp_path / "s", root=root)
    mgr.start()
    try:
        cfg = config.check({"type": "serial", "port": "/dev/ttyS0", "decoder": "lines"}, mgr.check_ctx())
        cfg["port"] = os.ttyname(slave)  # past the check: a pty is not a port the page offers
        src = SerialSource(cfg, mgr)
        mgr.sources[cfg["id"]] = src
        src.start()
        wait_for(lambda: src.state == "running")
        os.write(master, b"hello bench\r\n")
        wait_for(lambda: src.counts["items"] >= 1)
        src.send(b"ping")
        assert os.read(master, 4) == b"ping"
        src.stop()
    finally:
        mgr.stop()
        os.close(master)
        os.close(slave)


def test_error_is_shown_once_and_retried(make, hw):
    client, mgr = make()

    def broken(cfg, timeout):
        raise OSError(2, "No such file or directory", cfg["port"])

    mgr.openers["serial"] = broken
    add(client, id="gone", type="serial", port="/dev/ttyUSB3")
    wait_for(lambda: mgr.sources["gone"].state == "error")
    time.sleep(1.2)  # one retry
    errors = [e for e in events(client, mgr, source="gone") if e["kind"] == "error"]
    assert len(errors) == 1 and "No such file" in errors[0]["data"]["summary"]
    assert client.get("/api/state").json()["sources"][0]["error"]


def test_stop_and_start(make, hw):
    client, mgr = make()
    add(client, id="s1", type="serial", port=PORT)
    running(mgr, "s1")
    assert client.post("/api/sources/s1/stop").json() == {"ok": True}
    assert "s1" not in mgr.sources and not mgr.config_of("s1")["enabled"]
    client.post("/api/sources/s1/start")
    running(mgr, "s1")
    assert client.delete("/api/sources/s1").json() == {"ok": True}
    assert client.get("/api/sources").json()["sources"] == []


# Modbus RTU sniff ---------------------------------------------------------------

def test_modbus_sniff_with_a_map_per_unit(make, hw, meter_map):
    client, mgr = make()
    assert client.post("/api/maps", content=meter_map).status_code == 200
    add(client, id="sniff", type="modbus-sniff", port=PORT, baud=9600, unit_maps="1=bench-meter")
    running(mgr, "sniff")
    hw.serial[PORT].feed(rtu(1, 3, 0, 0, 0, 2) + rtu(1, 3, 4, 0x09, 0x0A, 0, 4) + rtu(2, 0x83, 2))
    wait_for(lambda: mgr.sources["sniff"].counts["items"] >= 3)
    rows = [e["data"] for e in events(client, mgr, source="sniff") if e["kind"] != "status"]
    assert rows[1]["fields"]["voltage"] == 231.4 and rows[1]["faults"] == ["status: Over temperature"]
    assert "Illegal data address" in rows[2]["faults"][0]


# Modbus TCP poll ------------------------------------------------------------------

def test_modbus_tcp_poll_with_map(make, modbus_server, meter_map):
    client, mgr = make()
    client.post("/api/maps", content=meter_map)
    add(client, id="meter", type="modbus-tcp", host="127.0.0.1", tcp_port=modbus_server.port, unit=1,
        map="bench-meter", interval=0.2)
    wait_for(lambda: mgr.sources["meter"].counts["items"] >= 1)
    item = [e for e in events(client, mgr, source="meter") if e["kind"] in ("frame", "fault")][0]["data"]
    assert item["fields"]["voltage"] == 231.4 and item["units"]["voltage"] == "V"
    assert item["faults"] == ["status: Over temperature"]
    assert item["bytes"].startswith("09 0a 00 04")


def test_modbus_tcp_raw_range_and_exception(make, modbus_server):
    client, mgr = make()
    add(client, id="raw", type="modbus-tcp", host="127.0.0.1", tcp_port=modbus_server.port, unit=1,
        address=150, count=2, interval=0.2)
    wait_for(lambda: mgr.sources["raw"].counts["faults"] >= 1)
    item = [e for e in events(client, mgr, source="raw") if e["kind"] == "fault"][0]["data"]
    assert "Illegal data address" in item["faults"][0]


def test_modbus_tcp_down_backs_off_and_says_so_once(make):
    client, mgr = make()
    add(client, id="dead", type="modbus-tcp", host="127.0.0.1", tcp_port=free_port(), interval=0.2, timeout=0.2)
    wait_for(lambda: mgr.sources["dead"].state == "error")
    time.sleep(1.5)
    errors = [e for e in events(client, mgr, source="dead") if e["kind"] == "error"]
    assert 1 <= len(errors) <= 2  # "could not connect", then possibly "next attempt in" once


def test_modbus_scan_finds_only_present_units(make, modbus_server):
    client, mgr = make()
    add(client, id="scanbus", type="modbus-tcp", host="127.0.0.1", tcp_port=modbus_server.port, unit=1,
        address=0, count=1, interval=30, timeout=0.2)
    wait_for(lambda: mgr.sources["scanbus"].counts["items"] >= 1)
    assert client.post("/api/sources/scanbus/scan", json={"first": 1, "last": 4}).json()["units"] == 4
    src = mgr.sources["scanbus"]
    wait_for(lambda: src.scan.get("finished"), timeout=10)
    assert [f["unit"] for f in src.scan["found"]] == [1, 3]
    assert modbus_server.writes == []  # read only
    assert client.post("/api/sources/scanbus/scan", json={"first": 5, "last": 2}).status_code == 400


def test_two_polls_share_one_client(make, modbus_server):
    client, mgr = make()
    for sid, unit in (("u1", 1), ("u3", 3)):
        add(client, id=sid, type="modbus-tcp", host="127.0.0.1", tcp_port=modbus_server.port, unit=unit,
            count=1, interval=0.2)
    wait_for(lambda: all(mgr.sources[s].counts["items"] >= 2 for s in ("u1", "u3")))
    assert len(mgr.buses) == 1 and next(iter(mgr.buses.values())).users == 2


# Writes -------------------------------------------------------------------------

def test_writes_are_off_by_default(make, hw):
    client, mgr = make()
    add(client, id="w", type="serial", port=PORT)
    running(mgr, "w")
    r = client.post("/api/write/prepare", json={"action": {"type": "serial-send", "source": "w", "hex": "01 02"}})
    assert r.status_code == 403 and "Writes are off" in r.json()["detail"]
    assert client.get("/api/state").json()["writes"]["on"] is False


def test_serial_send_needs_a_matching_one_time_token(make, hw, etc):
    client, mgr = make()
    add(client, id="w", type="serial", port=PORT)
    running(mgr, "w")
    allow_writes(etc)
    p = client.post("/api/write/prepare", json={"action": {"type": "serial-send", "source": "w", "hex": "0x01,0x02"}})
    assert p.status_code == 200
    plan = p.json()
    assert plan["summary"] == f"Send 2 bytes to {PORT} (w): 01 02"
    other = dict(plan["action"], hex="ff")
    assert client.post("/api/write/commit", json={"token": plan["token"], "action": other}).status_code == 400
    # A token is spent by any commit attempt, matched or not: prepare again.
    p = client.post("/api/write/prepare", json={"action": plan["action"]}).json()
    ok = client.post("/api/write/commit", json={"token": p["token"], "action": p["action"]})
    assert ok.status_code == 200 and ok.json()["result"] == "sent 2 bytes"
    assert bytes(hw.serial[PORT].written) == b"\x01\x02"
    again = client.post("/api/write/commit", json={"token": p["token"], "action": p["action"]})
    assert again.status_code == 400
    assert any(e["kind"] == "write" for e in events(client, mgr, source="w"))


def test_writes_turned_off_between_prepare_and_commit(make, hw, etc):
    client, mgr = make()
    add(client, id="w", type="serial", port=PORT)
    running(mgr, "w")
    allow_writes(etc)
    p = client.post("/api/write/prepare", json={"action": {"type": "serial-send", "source": "w", "hex": "01"}}).json()
    (etc / "bus-monitor.allow-writes").unlink()
    assert client.post("/api/write/commit", json=p).status_code == 403
    assert hw.serial[PORT].written == b""


def test_modbus_write_is_range_checked_with_the_map(make, modbus_server, meter_map, etc):
    client, mgr = make()
    client.post("/api/maps", content=meter_map)
    add(client, id="meter", type="modbus-tcp", host="127.0.0.1", tcp_port=modbus_server.port, map="bench-meter",
        interval=5)
    wait_for(lambda: mgr.sources["meter"].state == "running")
    allow_writes(etc)
    too_high = client.post("/api/write/prepare", json={"action": {"type": "modbus-write", "source": "meter", "unit": 1,
                                                                  "register": "setpoint", "value": 75}})
    assert too_high.status_code == 400 and "above its maximum" in too_high.json()["detail"]
    read_only = client.post("/api/write/prepare", json={"action": {"type": "modbus-write", "source": "meter",
                                                                   "unit": 1, "register": "voltage", "value": 1}})
    assert "read only" in read_only.json()["detail"]
    p = client.post("/api/write/prepare", json={"action": {"type": "modbus-write", "source": "meter", "unit": 1,
                                                           "register": "setpoint", "value": 48}}).json()
    assert "setpoint = 48 V, function 6 at holding 2: 0030" in p["summary"]
    r = client.post("/api/write/commit", json=p)
    assert r.status_code == 200, r.text
    assert (6, 2, [48]) in modbus_server.writes


def test_raw_modbus_write_without_a_map(make, modbus_server, etc):
    client, mgr = make()
    add(client, id="m", type="modbus-tcp", host="127.0.0.1", tcp_port=modbus_server.port, interval=5)
    wait_for(lambda: mgr.sources["m"].state == "running")
    allow_writes(etc)
    p = client.post("/api/write/prepare", json={"action": {"type": "modbus-write", "source": "m", "unit": 1,
                                                           "address": 10, "values": "1, 2, 65535"}}).json()
    assert "function 16 at holding 10: 0001 0002 FFFF" in p["summary"]
    assert client.post("/api/write/commit", json=p).status_code == 200
    bad = client.post("/api/write/prepare", json={"action": {"type": "modbus-write", "source": "m", "unit": 1,
                                                             "address": 10, "values": [70000]}})
    assert bad.status_code == 400


def test_foreign_origin_is_refused(make):
    client, _ = make()
    r = client.post("/api/sources", json={"type": "serial", "port": PORT}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    same = client.post("/api/faults/clear", headers={"origin": "http://bench.example.com"})
    assert same.status_code == 200


# Network sources ----------------------------------------------------------------

def test_tcp_client_reads_and_sends(make, etc):
    client, mgr = make()
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    add(client, id="tc", type="tcp-client", host="127.0.0.1", tcp_port=port, decoder="lines")
    conn, _ = srv.accept()
    running(mgr, "tc")
    conn.sendall(b"temp=21.5\n")
    wait_for(lambda: mgr.sources["tc"].counts["items"] >= 1)
    allow_writes(etc)
    p = client.post("/api/write/prepare", json={"action": {"type": "tcp-send", "source": "tc", "hex": "41 42"}}).json()
    assert client.post("/api/write/commit", json=p).status_code == 200
    conn.settimeout(2)
    assert conn.recv(2) == b"AB"
    conn.close()
    srv.close()


def test_tcp_server_decodes_mbap_per_client(make):
    client, mgr = make()
    port = free_port()
    add(client, id="ts", type="tcp-server", bind="127.0.0.1", tcp_port=port, decoder="mbap")
    running(mgr, "ts")
    with socket.create_connection(("127.0.0.1", port)) as s:
        s.sendall(bytes.fromhex("0001 0000 0006 01 03 0000 0002"))
        wait_for(lambda: mgr.sources["ts"].counts["items"] >= 1)
    item = [e for e in events(client, mgr, source="ts") if e["kind"] == "frame"][0]["data"]
    assert item["fields"]["transaction"] == 1 and item["fields"]["peer"].startswith("127.0.0.1:")


def test_udp_datagrams(make):
    client, mgr = make()
    port = free_port()
    add(client, id="u", type="udp", bind="127.0.0.1", tcp_port=port, decoder="raw")
    running(mgr, "u")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(b"\x10\x20", ("127.0.0.1", port))
        wait_for(lambda: mgr.sources["u"].counts["items"] >= 1)
    item = [e for e in events(client, mgr, source="u") if e["kind"] == "frame"][0]["data"]
    assert item["bytes"] == "10 20"


# CAN ------------------------------------------------------------------------------

def test_can_j1939_over_a_virtual_bus_and_send(make, hw, etc):
    import can

    client, mgr = make()
    add(client, id="truck", type="can", interface="can0", decoder="j1939")
    running(mgr, "truck")
    other = can.Bus(interface="virtual", channel=hw.can_channel)
    try:
        other.send(can.Message(arbitration_id=0x18FECA00, data=bytes.fromhex("04FF6E000301FFFF"), is_extended_id=True))
        wait_for(lambda: mgr.sources["truck"].counts["faults"] >= 1)
        item = [e for e in events(client, mgr, source="truck") if e["kind"] == "fault"][0]["data"]
        assert item["fields"]["codes"][0]["spn"] == 110
        allow_writes(etc)
        p = client.post("/api/write/prepare", json={"action": {"type": "obd-request", "source": "truck", "mode": "01",
                                                               "pid": "0C"}}).json()
        assert p["summary"].startswith("Ask every OBD-II module on can0: 7DF [8] 02 01 0c")
        assert client.post("/api/write/commit", json=p).status_code == 200
        msg = other.recv(2)
        assert msg.arbitration_id == 0x7DF and bytes(msg.data[:3]) == b"\x02\x01\x0c"
        bad = client.post("/api/write/prepare", json={"action": {"type": "can-send", "source": "truck", "id": "800",
                                                                 "hex": "00"}})
        assert bad.status_code == 400
    finally:
        other.shutdown()


def test_can_missing_interface_is_explained(tmp_path, root):
    from bus_monitor.sources.can import open_can

    with pytest.raises(OSError, match="does not exist. Bring it up first"):
        open_can({"interface": "can7"}, root)


# Board buses ----------------------------------------------------------------------

def test_i2c_scan_skips_reserved_ranges(make, hw):
    client, mgr = make()
    add(client, id="i2c", type="i2c", bus="/dev/i2c-1", mode="scan", interval=5)
    wait_for(lambda: mgr.sources["i2c"].counts["items"] >= 1)
    assert mgr.sources["i2c"].present == [0x48, 0x76]
    assert not set(hw.i2c.probed) & (set(range(0x30, 0x38)) | set(range(0x50, 0x60)))


def test_i2c_poll_raw_and_nack(make, hw):
    client, mgr = make()
    add(client, id="tmp", type="i2c", bus="/dev/i2c-1", mode="poll", i2c_address="0x48", register=0, count=2,
        interval=0.2)
    wait_for(lambda: mgr.sources["tmp"].counts["items"] >= 1)
    item = [e for e in events(client, mgr, source="tmp") if e["kind"] == "frame"][0]["data"]
    assert item["fields"] == {"address": "0x48", "reg_00": 0x19, "reg_01": 0x80}
    del hw.i2c.devices[0x48]
    wait_for(lambda: mgr.sources["tmp"].counts["faults"] >= 1)
    fault = [e for e in events(client, mgr, source="tmp") if e["kind"] == "fault"][0]["data"]
    assert fault["faults"] == ["I2C 0x48: no answer (NACK)"]


def test_spi_register_read(make, hw):
    client, mgr = make()
    add(client, id="spi", type="spi", device="/dev/spidev0.0", register=4, count=3, interval=0.2)
    wait_for(lambda: mgr.sources["spi"].counts["items"] >= 1)
    assert hw.spi.sent[0] == [0x84, 0, 0, 0]
    item = [e for e in events(client, mgr, source="spi") if e["kind"] == "frame"][0]["data"]
    assert item["bytes"] == "04 05 06"


def test_one_wire_reads_and_flags_bad_crc(make):
    client, mgr = make()
    add(client, id="w1", type="one-wire", interval=5)
    wait_for(lambda: mgr.sources["w1"].counts["items"] >= 2)
    rows = {e["data"]["fields"]["device"]: e["data"] for e in events(client, mgr, source="w1")
            if e["kind"] in ("frame", "fault")}
    assert rows["28-0000075a1b2c"]["fields"]["temperature"] == 23.125
    bad = rows["28-00000bad0001"]
    assert not bad["ok"] and any("CRC" in f for f in bad["faults"]) and any("85.0" in f for f in bad["faults"])


def test_mqtt_message_items():
    from bus_monitor.sources.mqtt import message_item

    j = message_item("bench/meter", b'{"volts": 12.1}', "json")
    assert j["fields"] == {"topic": "bench/meter", "volts": 12.1} and j["ok"]
    bad = message_item("bench/meter", b"not json", "json")
    assert bad["faults"] == ["bench/meter: payload is not JSON"]
    assert message_item("t", b"\x00\x01", "raw")["bytes"] == "00 01"


def test_mqtt_password_comes_from_the_secret_file(etc):
    from benchkit.web import secret

    (etc / "bus-monitor.mqtt-password").write_text("s3cret\n")
    assert secret("bus-monitor", "mqtt-password") == "s3cret"


# Replay, export, maps, frames ------------------------------------------------------

def test_replay_hex_binary_and_candump(make):
    client, mgr = make()
    r = client.post("/api/replay", params={"decoder": "custom:balboa-style-spa", "format": "hex", "name": "Spa 1"},
                    content=b"7E 05 10 BF 06 5C 7E\n7E 05 10 BF 06 5D 7E\n")
    assert r.json() == {"source": "replay-spa-1", "items": 2, "faults": 1, "skipped_lines": 0}
    r = client.post("/api/replay", params={"decoder": "nmea"}, content=GGA * 3)
    assert r.json()["items"] == 3
    dump = b"(1700000000.000000) can0 18FECA00#04FF6E000301FFFF\ncan0  0CF00400   [8]  F0 7D 7D 40 1F 00 F0 7D\njunk\n"
    r = client.post("/api/replay", params={"decoder": "j1939", "format": "candump"}, content=dump)
    assert r.json()["items"] == 3 and r.json()["faults"] == 1 and r.json()["skipped_lines"] == 1
    assert client.post("/api/replay", params={"decoder": "nmea", "format": "candump"}, content=b"").status_code == 400
    big = client.post("/api/replay", params={"decoder": "raw"}, content=b"\0" * (8 * 1024 * 1024 + 1))
    assert big.status_code == 413


def test_export_csv_and_jsonl_for_a_time_range(make, hw):
    client, mgr = make()
    add(client, id="gps", type="serial", port=PORT, decoder="nmea")
    running(mgr, "gps")
    hw.serial[PORT].feed(GGA + BAD)
    wait_for(lambda: mgr.sources["gps"].counts["items"] >= 2)
    mgr.drain()
    now = time.time()
    csv_text = client.get("/api/export.csv", params={"since": now - 60, "source": "gps"}).text
    lines = csv_text.strip().splitlines()
    assert lines[0].startswith("time_utc,source,kind,summary") and len(lines) >= 3
    jl = client.get("/api/export.jsonl", params={"since": "2020-01-01T00:00:00Z", "faults": "true"}).text
    rows = [json.loads(x) for x in jl.strip().splitlines()]
    assert len(rows) == 1 and rows[0]["kind"] == "fault"
    empty = client.get("/api/export.jsonl", params={"since": now - 60, "until": now - 30}).text
    assert empty == ""
    assert client.get("/api/export.csv", params={"since": "yesterday"}).status_code == 400


def test_an_export_goes_on_when_another_thread_reads_it(make):
    """The web server hands each row of a download to whichever worker is free.

    Both workers stay alive throughout: a thread that has ended gives its id to the next one, and SQLite, which
    goes by the id, would not notice the change."""
    from concurrent.futures import ThreadPoolExecutor

    _, mgr = make()
    for n in range(6):
        mgr.record("x", {"summary": f"row {n}", "bytes": "", "fields": {}, "faults": [], "ok": True})
    mgr.drain()
    rows = mgr.read_events(0, None)
    with ThreadPoolExecutor(1) as first, ThreadPoolExecutor(1) as second:
        got = [(first, second)[n % 2].submit(next, rows).result()["data"]["summary"] for n in range(6)]
        second.submit(rows.close).result()
    assert got == [f"row {n}" for n in range(6)]


def test_register_map_upload_list_and_delete(make, meter_map):
    client, mgr = make()
    assert client.post("/api/maps", content="format = 'nope'").status_code == 400
    assert client.post("/api/maps", content=meter_map).json() == {"id": "bench-meter", "registers": 3}
    listed = {m["id"]: m for m in client.get("/api/maps").json()["maps"]}
    assert listed["bench-meter"]["writable"] == 1 and not listed["bench-meter"]["builtin"]
    assert client.get("/api/maps/bench-meter").json()["registers"]["setpoint"]["max"] == 60
    assert client.delete("/api/maps/bench-meter").json() == {"ok": True}
    assert client.delete("/api/maps/..").status_code in (404, 405)
    assert client.post("/api/maps", content=b"#" * (256 * 1024 + 1)).status_code == 413


def test_frame_definition_upload(make):
    client, mgr = make()
    text = client.get("/api/frames/balboa-style-spa").text
    assert "crc8" in text
    mine = text.replace('id = "balboa-style-spa"', 'id = "my-spa"')
    assert client.post("/api/frames", content=mine).json() == {"id": "my-spa"}
    ids = {f["id"]: f for f in client.get("/api/frames").json()["frames"]}
    assert ids["balboa-style-spa"]["builtin"] and not ids["my-spa"]["builtin"]
    assert "custom:my-spa" in client.get("/api/meta").json()["decoders"]["stream"]
    assert client.post("/api/frames", content="format = 1").status_code == 400
    assert client.delete("/api/frames/balboa-style-spa").status_code == 404
    assert client.delete("/api/frames/my-spa").json() == {"ok": True}


# Hardware hints -------------------------------------------------------------------

def test_ports_list_usb_ids(make):
    client, _ = make()
    p = client.get("/api/ports").json()
    first = p["serial"][0]
    assert first["path"] == PORT and first["usb"] == "0403:6001" and first["product"] == "FT232R USB UART"
    assert {s["path"] for s in p["serial"]} == {PORT, "/dev/ttyAMA0"}
    assert p["i2c"] == ["/dev/i2c-1"] and p["can"] == [{"name": "can0", "state": "up"}]
    assert p["one_wire"] == ["28-0000075a1b2c", "28-00000bad0001"]


def test_a_pin_with_nothing_on_it_is_not_a_sensor(make, root):
    (root / "sys/bus/w1/devices/00-0c0000000000").mkdir()
    (root / "dev/i2c-0").write_text("")
    client, mgr = make()
    f = client.get("/api/found").json()
    assert f["one_wire"] == ["28-0000075a1b2c", "28-00000bad0001"] and f["i2c"] == ["/dev/i2c-1", "/dev/i2c-0"]
    add(client, id="w1", type="one-wire", interval=5)
    wait_for(lambda: mgr.sources["w1"].counts["items"] >= 2)
    assert not [e for e in events(client, mgr, source="w1") if "00-0c" in json.dumps(e)]


def test_adapter_hints_for_this_tester(make):
    client, _ = make()
    a = client.get("/api/adapters").json()
    assert a["tester"] == "pi5"
    rs485 = next(p for p in a["types"]["modbus-sniff"] if p["id"] == "rs485")
    ftdi = next(x for x in rs485["adapters"] if x["id"] == "usb-rs485-ftdi")
    assert ftdi["plugged"] is True
    assert {p["id"] for p in a["types"]["can"]} >= {"can", "j1939", "obd2", "canopen"}


@pytest.mark.parametrize("model, tid", [("Raspberry Pi 4 Model B Rev 1.5", "pi4"),
                                        ("Raspberry Pi Compute Module 5 Rev 1.0", "cm5"),
                                        ("Raspberry Pi Zero 2 W Rev 1.0", "pi-zero-2w"), ("", "linux-pc")])
def test_tester_ids(tmp_path, model, tid):
    from bus_monitor.system import tester_id

    (tmp_path / "proc/device-tree").mkdir(parents=True)
    if model:
        (tmp_path / "proc/device-tree/model").write_text(model + "\x00")
    assert tester_id(tmp_path)[0] == tid


# Machine API ----------------------------------------------------------------------

def test_machine_api_needs_the_key(make, etc):
    client, _ = make()
    assert client.get("/api/v1/status").status_code == 503
    (etc / "bus-monitor.keyhash").write_text(hashlib.sha256(b"bench-key").hexdigest())
    assert client.get("/api/v1/status").status_code == 401
    assert client.get("/api/v1/status", headers={"authorization": "Bearer wrong"}).status_code == 401
    ok = client.get("/api/v1/status", headers={"authorization": "Bearer bench-key"})
    assert ok.status_code == 200 and ok.json()["writes"]["on"] is False
    assert client.get("/api/v1/events", headers={"authorization": "Bearer bench-key"}).status_code == 200


# Persistence ---------------------------------------------------------------------

def test_sources_and_fault_counts_survive_a_restart(make, hw, tmp_path):
    client, mgr = make()
    add(client, id="gps", type="serial", port=PORT, decoder="nmea")
    running(mgr, "gps")
    hw.serial[PORT].feed(BAD)
    wait_for(lambda: mgr.sources["gps"].counts["faults"] >= 1)
    mgr.drain()
    client.__exit__(None, None, None)
    client2, mgr2 = make()
    assert mgr2.config_of("gps")["decoder"] == "nmea"
    assert client2.get("/api/faults").json()["counts"] == {"gps": 1}


def test_rate_cap_keeps_faults(make, hw, monkeypatch):
    monkeypatch.setenv("BUS_MAX_PER_SECOND", "3")
    client, mgr = make()
    add(client, id="gps", type="serial", port=PORT, decoder="nmea")
    running(mgr, "gps")
    hw.serial[PORT].feed(GGA * 10 + BAD)
    wait_for(lambda: mgr.sources["gps"].counts["items"] >= 11)
    kinds = [e["kind"] for e in events(client, mgr, source="gps") if e["kind"] in ("frame", "fault")]
    assert kinds.count("fault") == 1 and kinds.count("frame") <= 4
    assert mgr.sources["gps"].counts["not_logged"] >= 6
