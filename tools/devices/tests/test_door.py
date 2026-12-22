"""Nothing that changes a device goes out without the writes switch, and by one way only."""
import ast
import asyncio
import json
from pathlib import Path

import pytest

import smart_devices
from benchkit import gate
from smart_devices import pretend
from smart_devices.asks import Ask, reads
from smart_devices.door import NotARead
from smart_devices.kinds import DRIVERS, Cannot
from smart_devices.wire import At, Trouble

from conftest import run

HERE = Path(smart_devices.__file__).parent
ANY = {"name": "Lamp", "power_on": "off", "tz": "America/New_York", "mqtt": {"on": True, "host": "broker.example.com", "port": 1883, "user": "lamp", "password": "secret-one"}, "cloud": False, "password": "device-pass",
       "address": {"mode": "static", "ip": "192.0.2.77", "mask": "255.255.255.0", "gateway": "192.0.2.1", "dns": "192.0.2.1"}}
VERBS = {"switch": [("on", None), ("off", None)], "light": [("on", None), ("off", None), ("level", 40), ("rgb", [1, 2, 3]), ("kelvin", 3000)], "cover": [("open", None), ("close", None), ("stop", None), ("position", 30)],
         "button": [("press", None)], "number": [("set", 20)], "select": [("pick", None)]}


def every_change(t):
    """Every request a driver can make for a device, other than to read it."""
    d, v, out = DRIVERS[t.kind], t.view, []

    def add(make):
        try:
            got = make()
        except Cannot:
            return
        out.extend(got if isinstance(got, list) else [got])
    for c in v["controls"]:
        for verb, value in VERBS[c["type"]]:
            add(lambda: d.act(v, c, verb, c["options"][0] if verb == "pick" else value))
    for s, value in ANY.items():
        add(lambda: d.put(v, s, value))
    add(lambda: d.put(v, "address", {"mode": "dhcp"}))
    add(lambda: d.put(v, "mqtt", {"on": False}))
    add(lambda: d.restart(v))
    add(lambda: d.update(v))
    add(lambda: d.upload(v, t, "firmware.bin", b"\xe9" * 100))
    if hasattr(d, "log_on"):
        out += [d.log_on(True), d.log_on(False)]
    return out


def test_no_change_is_taken_for_a_read(bench):
    async def go():
        b = bench(*pretend.house().devices)
        await b.find()
        kinds, n = set(), 0
        for t in list(b.house.things.values()):
            if t.locked or not t.view:
                continue
            for ask in every_change(t):
                assert not reads(ask), ask
                assert ask.says, ask                    # the history says what it was
                kinds.add(ask.kind)
                n += 1
                with pytest.raises(NotARead):
                    await b.door.read(t, ask)
        assert kinds >= set(DRIVERS) and n > 150
        assert not b.changed
    run(go())


@pytest.mark.parametrize("ask", [
    Ask("shelly1", "/relay/0", (("turn", "on"),)), Ask("shelly1", "/reboot"), Ask("shelly1", "/ota", (("update", "true"),)), Ask("shelly1", "/settings", (("name", "x"),)), Ask("shelly1", "/ota/check"),
    Ask("shelly1", "/relay/0?turn=on"), Ask("shelly1", "/settings/../reboot"), Ask("shelly1", "/status", method="POST"),
    Ask("shelly2", "/relay/0", (("turn", "on"),)), Ask("shelly2", "/rpc/Switch.Toggle", (("id", "0"),)), Ask("shelly2", "/rpc/Shelly.Reboot"), Ask("shelly2", "/rpc/Shelly.GetStatus", (("id", "0&on=true"),)),
    Ask("shelly2", "/rpc", method="POST", body=b'{"method":"Shelly.GetStatus"}'), Ask("shelly2", "/rpc/Script.GetCode", (("id", "1"), ("code", "x"))),
    Ask("tasmota", "/cm", (("cmnd", "Power"),)), Ask("tasmota", "/cm", (("cmnd", "Power Toggle"),)), Ask("tasmota", "/cm", (("cmnd", "Status 0;Restart 1"),)), Ask("tasmota", "/cm", (("cmnd", "Backlog Status 0; Power On"),)),
    Ask("tasmota", "/cm", (("cmnd", "PowerOnState 0"),)), Ask("tasmota", "/cm", (("cmnd", "WebPassword"),)), Ask("tasmota", "/cm", (("cmnd", "Status 0"), ("cmnd", "Power On"))), Ask("tasmota", "/cs", (("c2", "0"), ("c1", "Power On"))),
    Ask("tasmota", "/up"), Ask("tasmota", "/rs"), Ask("tasmota", "/rt"), Ask("tasmota", "/u1"), Ask("tasmota", "/", (("o", "1"),)),
    Ask("wled", "/win", (("T", "1"),)), Ask("wled", "/win&T=1"), Ask("wled", "/json/state", method="POST", body=b"{}"), Ask("wled", "/reset"), Ask("wled", "/json", (("on", "1"),)),
    Ask("esphome", "/switch/Relay/turn_on", method="POST"), Ask("esphome", "/switch/Relay/turn_on"), Ask("esphome", "/update"), Ask("web", "/json/state"), Ask("web", "/", (("turn", "on"),)), Ask("nobody", "/"),
    Ask("espota", "3232", body=b"x"), Ask("kasa", data='{"system":{"set_relay_state":{"state":1}}}'), Ask("kasa", data='{"system":{"get_sysinfo":{},"reboot":{"delay":1}}}'), Ask("kasa", data='{"system":{"get_sysinfo":{"x":1}}}'),
    Ask("kasa", data="nonsense"), Ask("kasa", data="{}"), Ask("govee", data='{"msg":{"cmd":"turn","data":{"value":1}}}'), Ask("govee", data='{"msg":{"cmd":"scan"},"x":1}')])
def test_known_traps_are_changes(ask):
    assert not reads(ask)


def test_off_means_off(bench):
    """With writes off, the one way there is refuses every change there is, and no fake hears of it."""
    async def go():
        b = bench(*pretend.house().devices)
        await b.find()
        for t in list(b.house.things.values()):
            for ask in every_change(t) if t.view and not t.locked else ():
                with pytest.raises(gate.WritesOff):
                    await b.door.change(t, ask)
        assert not b.changed and not b.tool.store.history()
    run(go())


def test_the_switch_is_read_for_every_request(bench, etc):
    async def go():
        b = bench(pretend.Tasmota("192.0.2.20", "020000000001", name="Lamp"))
        await b.find()
        t = b.at("192.0.2.20")
        off, on = (DRIVERS["tasmota"].act(t.view, t.view["controls"][0], v, None)[0] for v in ("off", "on"))
        switch = etc / "devices.allow-writes"
        switch.write_text("{}")
        await b.door.change(t, off)
        switch.unlink()
        with pytest.raises(gate.WritesOff):
            await b.door.change(t, on)
        assert len(b.changed) == 1 and b.world.devices[0].s["power"] == ["OFF"]
        assert [h["says"] for h in b.tool.store.history()] == ["Lamp off"]
    run(go())


def test_only_the_door_has_the_network():
    """No other module opens a socket to a device, calls the wire, or sends a request of its own."""
    allowed = {"wire.py": {"socket", "ssl", "asyncio.open_connection"}, "mqtt.py": {"socket", "ssl"}, "label.py": {"socket", "ssl", "http.client"}, "firmware.py": {"urllib.request"}, "app.py": {"urllib.request"}, "dns.py": {"socket"}}
    for path in HERE.rglob("*.py"):
        tree, name = ast.parse(path.read_text()), path.name
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                found = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                for m in found:
                    if m.split(".")[0] in ("socket", "ssl", "http", "httpx", "requests", "paho", "aiohttp") or m == "urllib.request":
                        assert name == "mqtt.py" and m.startswith("paho") or m in allowed.get(name, ()), (name, m)
            if isinstance(node, ast.Attribute):
                if node.attr in ("open_connection", "create_datagram_endpoint", "create_connection", "sock_connect"):
                    assert name == "wire.py", (name, node.attr)
                if node.attr == "carry":
                    assert name in ("wire.py", "door.py", "pretend.py"), name
                if node.attr == "_wire":
                    assert name == "door.py", name
                if node.attr == "_send" and name not in ("door.py", "pretend.py"):
                    raise AssertionError(name)
    door = ast.parse((HERE / "door.py").read_text())
    sends = [f.name for f in ast.walk(door) if isinstance(f, ast.AsyncFunctionDef) for n in ast.walk(f) if isinstance(n, ast.Attribute) and n.attr == "_send"]
    assert sorted(sends) == ["change", "read"]          # and read() refuses what is not one


def test_a_page_of_the_tool_changes_nothing_with_writes_off(bench):
    """Every address of the tool, called with bodies that would work, leaves every device as it was."""
    from fastapi.testclient import TestClient

    from smart_devices.app import create_app
    b = bench(*pretend.house().devices)
    with TestClient(create_app(tool=b.tool, run=False)) as c:
        c.portal.call(b.find)
        rows = c.get("/api/devices").json()["items"]
        keys = [r["key"] for r in rows if not r["locked"]]
        for k in keys:
            d = c.get("/api/device", params={"key": k}).json()
            for x in d["controls"]:
                for verb, value in VERBS[x["type"]]:
                    r = c.post("/api/device/act", json={"key": k, "control": x["id"], "verb": verb, "value": value})
                    assert r.status_code == 403
            for path in ("restart", "log"):
                assert c.post(f"/api/device/{path}", json={"key": k, "on": True}).status_code == 403
        body = {"devices": [{"key": k, "name": "New Name"} for k in keys], "settings": {"power_on": "off", "tz": "Europe/London", "cloud": False, "password": "some-password", "mqtt": {"on": True, "host": "b.example.com", "port": 1883}}}
        plan = c.post("/api/setup/plan", json=body)
        assert plan.status_code == 200 and not plan.json()["confirm"]
        assert c.post("/api/setup/apply", json=body).status_code == 403
        assert c.post("/api/updates/run", json={"keys": keys[:2]}).status_code == 403
        ident = c.post("/api/backup", json={"keys": [keys[0]]}).json()["id"]
        assert c.post("/api/backup/restore", json={"id": ident}).status_code == 403
        assert c.post("/api/mqtt/publish", json={"topic": "a/b", "payload": "1"}).status_code == 403
        assert c.post("/api/label/print", json={"name": "x"}).status_code == 403
        assert b.changed == []
        c.portal.call(asyncio.sleep, 0)


def test_addresses_outside_the_house_are_refused():
    from smart_devices.wire import Wire

    async def go():
        for ip in ("8.8.8.8", "127.0.0.1", "169.254.169.254", "224.0.0.1", "0.0.0.0", "example.com", "::1"):
            with pytest.raises(Trouble):
                await Wire().carry(At(ip), Ask("web", "/"))
    run(go())


def test_the_json_of_a_packet_is_what_is_judged():
    assert reads(Ask("kasa", data=json.dumps({"context": {"child_ids": ["01"]}, "emeter": {"get_realtime": {}}})))
    assert reads(Ask("govee", data='{"msg":{"cmd":"devStatus","data":{}}}'))
