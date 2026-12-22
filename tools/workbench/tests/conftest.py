"""A fake Home Assistant WebSocket API on localhost, and a private /etc/ddt for each test."""

import asyncio
import json
import socket
import threading

import pytest
from websockets.asyncio.server import serve

LAYOUT = '''
title = "Test bench"

[home_assistant]
url = "http://127.0.0.1:PORT"

[header]
readings = [{ entity = "sensor.bench_power", label = "Power" }]
kill = ["switch.iron", "switch.hot_air"]

[[section]]
title = "Rework"
column = 1

[[section.item]]
entity = "switch.iron"
name = "Iron"
icon = "iron"
timer = "timer.iron"
power = "sensor.iron_power"

[[section.item]]
entity = "switch.hot_air"
name = "Hot air"

[[section]]
title = "Supply"
column = 2

[section.supply]
name = "RD6006"
output = "switch.psu_output"
voltage = "sensor.psu_voltage"
set_voltage = "number.psu_voltage_set"
set_current = "number.psu_current_set"
max_voltage = 30
max_current = 5

[[section]]
title = "Lights"
column = 3

[[section.item]]
entity = "light.bench"
name = "Bench"

[[section.item]]
entity = "scene.bright"
name = "Bright"

[[section.item]]
entity = "automation.iron_timer"
name = "Iron timer"
'''

STATES = {
    "sensor.bench_power": {"s": "309.6", "a": {"unit_of_measurement": "W", "friendly_name": "Office"}, "lc": 1000.0},
    "switch.iron": {"s": "on", "a": {"friendly_name": "Iron"}, "lc": 1000.0},
    "switch.hot_air": {"s": "off", "a": {}, "lc": 1000.0},
    "timer.iron": {"s": "active", "a": {"duration": "1:00:00", "finishes_at": "2026-12-19T18:00:00+00:00",
                                        "friendly_name": "Bench Iron", "icon": "mdi:soldering-iron", "restore": True},
                   "lc": 1000.0},
    "sensor.iron_power": {"s": "68", "a": {"unit_of_measurement": "W"}, "lc": 1000.0},
    "switch.psu_output": {"s": "off", "a": {}, "lc": 1000.0},
    "sensor.psu_voltage": {"s": "12.00", "a": {"unit_of_measurement": "V"}, "lc": 1000.0},
    "number.psu_voltage_set": {"s": "12.0", "a": {"min": 0, "max": 60, "step": 0.01}, "lc": 1000.0},
    "number.psu_current_set": {"s": "2.5", "a": {"min": 0, "max": 6, "step": 0.001}, "lc": 1000.0},
    "light.bench": {"s": "on", "a": {"brightness": 255, "supported_color_modes": ["rgb"], "secret_attr": "x"}, "lc": 1000.0},
    "scene.bright": {"s": "2026-12-18T23:11:15+00:00", "a": {}, "lc": 1000.0},
    "automation.iron_timer": {"s": "on", "a": {"last_triggered": None}, "lc": 1000.0},
}


class FakeHA:
    """Home Assistant's auth handshake, subscribe_entities and call_service, in a thread of its own."""

    def __init__(self, token="good-token"):
        self.token = token
        self.calls = []
        self.subscribed = []
        self.admin = False
        self.clients = set()
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.port = s.getsockname()[1]
        s.close()
        self.loop = asyncio.new_event_loop()
        self.ready = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()
        self.ready.wait(5)

    def _run(self):
        asyncio.set_event_loop(self.loop)

        async def handler(ws):
            await ws.send(json.dumps({"type": "auth_required", "ha_version": "2026.12.2"}))
            auth = json.loads(await ws.recv())
            if auth.get("access_token") != self.token:
                await ws.send(json.dumps({"type": "auth_invalid", "message": "Invalid access token"}))
                return
            await ws.send(json.dumps({"type": "auth_ok", "ha_version": "2026.12.2"}))
            self.clients.add(ws)
            try:
                async for raw in ws:
                    msg = json.loads(raw)
                    if msg["type"] == "subscribe_entities":
                        self.sub_id = msg["id"]
                        self.subscribed.append(msg["entity_ids"])
                        await ws.send(json.dumps({"id": msg["id"], "type": "result", "success": True, "result": None}))
                        wanted = {e: STATES[e] for e in msg["entity_ids"] if e in STATES}
                        await ws.send(json.dumps({"id": msg["id"], "type": "event", "event": {"a": wanted}}))
                    elif msg["type"] == "call_service":
                        self.calls.append(msg)
                        ok = msg["domain"] != "broken"
                        await ws.send(json.dumps({"id": msg["id"], "type": "result", "success": ok,
                                                  "result": {"context": {}} if ok else None,
                                                  "error": None if ok else {"code": "x", "message": "nope"}}))
                    elif msg["type"] in ("history/history_during_period", "recorder/statistics_during_period"):
                        self.calls.append(msg)
                        key = (msg.get("entity_ids") or msg.get("statistic_ids"))[0]
                        rows = ([{"s": "60", "lu": 1000.0}, {"s": "68", "lu": 1060.0}]
                                if msg["type"].startswith("history") else [{"start": 1000000, "mean": 64.0}])
                        await ws.send(json.dumps({"id": msg["id"], "type": "result", "success": True,
                                                  "result": {key: rows}}))
                    elif msg["type"] == "timer/update":
                        self.calls.append(msg)
                        ok = self.admin
                        await ws.send(json.dumps({"id": msg["id"], "type": "result", "success": ok, "result": None,
                                                  "error": None if ok else {"code": "unauthorized",
                                                                            "message": "Unauthorized"}}))
                    elif msg["type"] == "get_states":
                        await ws.send(json.dumps({"id": msg["id"], "type": "result", "success": True,
                                                  "result": [{"entity_id": e} for e in STATES]}))
            finally:
                self.clients.discard(ws)

        async def main():
            async with serve(handler, "127.0.0.1", self.port, process_request=None):
                self.ready.set()
                await asyncio.Future()

        self.loop.run_until_complete(main())

    def push(self, event: dict):
        async def send():
            for ws in list(self.clients):
                await ws.send(json.dumps({"id": self.sub_id, "type": "event", "event": event}))
        asyncio.run_coroutine_threadsafe(send(), self.loop).result(5)

    def drop_clients(self):
        async def close():
            for ws in list(self.clients):
                await ws.close()
        asyncio.run_coroutine_threadsafe(close(), self.loop).result(5)


@pytest.fixture
def fake_ha():
    return FakeHA()


@pytest.fixture(autouse=True)
def etc(tmp_path, monkeypatch):
    d = tmp_path / "etc"
    d.mkdir()
    monkeypatch.setenv("DDT_ETC", str(d))
    monkeypatch.delenv("WORKBENCH_HA_URL", raising=False)
    return d


@pytest.fixture
def writes_on(etc):
    (etc / "workbench.allow-writes").write_text('{"on": "2026-12-19", "by": "test"}')
    return etc


@pytest.fixture
def token(etc):
    (etc / "workbench.ha-token").write_text("good-token\n")
    return "good-token"


def layout(port: int) -> str:
    return LAYOUT.replace("PORT", str(port))
