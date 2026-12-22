import json

import pytest

from benchkit import gate, regmap
from benchkit.store import Log
from power_monitor import channels, drivers
from power_monitor.poller import Poller
from power_monitor.supply import ActionError, ConfirmError, Supplies

MAPS, _ = regmap.load_all()


@pytest.fixture
def poller(tmp_path):
    p = Poller(Log(tmp_path / "p.db"), tmp_path, MAPS, drivers.Context(MAPS))
    p.ensure_loop()
    yield p
    p.stop()


def add(poller, **cfg):
    c = channels.check(cfg, MAPS)
    poller.save_channels([x for x in poller.channels if x["id"] != c["id"]] + [c])
    return c


def vals(state):
    return {k: v["value"] for k, v in state["values"].items()}


def test_pzem_over_tcp_by_map(poller, modbus_server):
    add(poller, type="modbus", id="pzem", map="pzem-004t-v3", transport="tcp", host="127.0.0.1",
        tcp_port=modbus_server.port, unit=3)
    st = poller.poll_now("pzem")
    assert st["status"] == "ok", st["error"]
    v = vals(st)
    assert v["voltage"] == 120.3 and v["current"] == 4.567 and v["power"] == 548.0
    assert v["energy"] == 0x10000 + 0x2345 and v["frequency"] == 60.0 and v["power_factor"] == 0.95
    assert poller.log.series() and "pzem.power" in poller.log.series()


def test_sunspec_103_with_scale_factors_and_events(poller, modbus_server):
    add(poller, type="sunspec", id="inv", host="127.0.0.1", tcp_port=modbus_server.port, unit=1)
    st = poller.poll_now("inv")
    assert st["status"] == "ok", st["error"]
    v = vals(st)
    assert v["current"] == pytest.approx(21.53) and v["voltage"] == pytest.approx(240.1)
    assert v["power"] == 5120 and v["frequency"] == pytest.approx(60.01) and v["energy"] == 123456
    assert v["power-factor"] == pytest.approx(-0.985)
    assert v["dc-current"] is None                           # 0xFFFF: not implemented
    assert v["dc-voltage"] == pytest.approx(380.5) and v["dc-power"] == 5300 and v["temperature"] == pytest.approx(45.2)
    assert v["state"] == 4 and st["values"]["state"]["text"] == "Tracking power point (MPPT)"
    assert set(st["faults"]) == {"Over temperature", "DC over voltage"}
    assert v["mppt1-voltage"] == pytest.approx(380.1) and v["mppt2-power"] == 2470
    assert st["info"]["manufacturer"] == "Example Solar" and st["info"]["serial"] == "SN0042"
    assert st["info"]["models"] == "1, 103, 160" and st["info"]["base"] == "40000"
    # The fault events are logged once each.
    kinds = [e["kind"] for e in poller.log.events()]
    assert kinds.count("fault") == 2
    poller.poll_now("inv")
    assert [e["kind"] for e in poller.log.events()].count("fault") == 2


def test_sunspec_float_model_at_base_zero(poller, modbus_server):
    add(poller, type="sunspec", id="inv2", host="127.0.0.1", tcp_port=modbus_server.port, unit=4)
    st = poller.poll_now("inv2")
    assert st["status"] == "ok", st["error"]
    v = vals(st)
    assert st["info"]["base"] == "0" and st["info"]["models"] == "1, 113"
    assert v["power"] == pytest.approx(5120) and v["dc-current"] == pytest.approx(13.9, abs=1e-5)
    assert v["power-factor"] == pytest.approx(0.985)


def test_a_dead_bus_backs_off_and_says_so(poller):
    add(poller, type="modbus", id="gone", map="pzem-004t-v3", transport="tcp", host="127.0.0.1", tcp_port=1, unit=1)
    st = poller.poll_now("gone")
    assert st["status"] == "error"
    st = poller.poll_now("gone")
    assert "next attempt in" in st["error"]
    assert [e["kind"] for e in poller.log.events()] == ["error", "error"]


def test_identify_refuses_the_wrong_model(poller, modbus_server):
    add(poller, type="modbus", id="wrong", map="riden-rd6006", transport="tcp", host="127.0.0.1",
        tcp_port=modbus_server.port, unit=5)
    st = poller.poll_now("wrong")
    assert st["status"] == "error" and "60182" in st["error"]


def writes_on(etc):
    (etc / "power-monitor.allow-writes").write_text(json.dumps({"on": "2026-12-17T10:00:00Z", "by": "bench"}))


def test_riden_writes_are_gated_confirmed_and_read_back(poller, modbus_server, etc):
    add(poller, type="modbus", id="psu", map="riden-rd6006", transport="tcp", host="127.0.0.1",
        tcp_port=modbus_server.port, unit=2)
    assert poller.poll_now("psu")["status"] == "ok"
    s = Supplies(poller)
    action = {"channel": "psu", "op": "set_voltage", "value": 12.34}
    with pytest.raises(gate.WritesOff):
        s.prepare(action)
    with pytest.raises(gate.WritesOff):
        s.commit("x", {"channel": "psu", "op": "output_off"})
    writes_on(etc)
    with pytest.raises(ActionError, match="above its maximum"):
        s.prepare({**action, "value": 61})
    with pytest.raises(ActionError):
        s.prepare({**action, "value": float("nan")})
    p = s.prepare(action)
    assert p["confirm"] and "holding register 8 (voltage_set)" in p["summary"] and "1234" in p["summary"]
    with pytest.raises(ConfirmError):
        s.commit(p["token"], {**action, "value": 12.35})       # a different value than confirmed
    p = s.prepare(action)
    r = s.commit(p["token"], action, "test")
    assert r["ok"] and r["readback"] == 12.34
    assert (8, [1234]) in modbus_server.writes
    with pytest.raises(ConfirmError):
        s.commit(p["token"], action)                          # used once
    # Output on: the summary names the setpoints it will come on at.
    on = {"channel": "psu", "op": "output_on"}
    p = s.prepare(on)
    assert "12.34 V with a 1 A limit" in p["summary"]
    r = s.commit(p["token"], on)
    assert r["ok"] and r["was_on"] is False and (18, [1]) in modbus_server.writes
    # Output off needs no token, only the switch.
    p = s.prepare({"channel": "psu", "op": "output_off"})
    assert p["confirm"] is False and p["token"] is None
    r = s.commit(None, {"channel": "psu", "op": "output_off"})
    assert r["ok"] and (18, [0]) in modbus_server.writes
    kinds = [e["kind"] for e in poller.log.events()]
    assert kinds.count("write") == 3


def test_output_on_refused_if_setpoint_changed_after_confirmation(poller, modbus_server, etc):
    add(poller, type="modbus", id="psu2", map="riden-rd6006", transport="tcp", host="127.0.0.1",
        tcp_port=modbus_server.port, unit=2)
    writes_on(etc)
    s = Supplies(poller)
    on = {"channel": "psu2", "op": "output_on"}
    p = s.prepare(on)
    # Someone turns the knob: the voltage setpoint changes between the confirmation and the commit.
    v = {"channel": "psu2", "op": "set_voltage", "value": 3.3}
    s.commit(s.prepare(v)["token"], v)
    with pytest.raises(ActionError, match="changed"):
        s.commit(p["token"], on)


def test_meters_and_inverters_cannot_be_written(poller, modbus_server, etc):
    writes_on(etc)
    add(poller, type="modbus", id="meter", map="pzem-004t-v3", transport="tcp", host="127.0.0.1",
        tcp_port=modbus_server.port, unit=3)
    add(poller, type="sunspec", id="inv3", host="127.0.0.1", tcp_port=modbus_server.port, unit=1)
    s = Supplies(poller)
    for cid in ("meter", "inv3", "nope"):
        with pytest.raises(ActionError, match="not a supply"):
            s.prepare({"channel": cid, "op": "output_off"})


def test_one_rtu_port_one_line_setting():
    c = drivers.Context(MAPS)
    a = channels.check({"type": "modbus", "id": "a", "map": "pzem-004t-v3", "port": "/dev/ttyUSB0"}, MAPS)
    b = channels.check({"type": "modbus", "id": "b", "map": "pzem-017", "port": "/dev/ttyUSB0"}, MAPS)
    assert c.modbus_bus(a) is c.modbus_bus(dict(a, unit=2))
    with pytest.raises(drivers.ContextError, match="line settings"):
        c.modbus_bus(b)                                       # 8N2 against the PZEM-004T's 8N1
