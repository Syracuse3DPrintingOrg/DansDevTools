"""Readings that arrive over MQTT (paho-mqtt 2): an ESPHome or Tasmota board, Zigbee2MQTT, a script.

Each topic gives one value: the payload itself when it is a number, or a
value inside a JSON payload named by a dotted path (ENERGY.Power, or
values.0 for a list). The client subscribes only; it never publishes.
"""

from __future__ import annotations

import json
import os
import threading
import time

from ..channels import origin
from ..units import Reading
from ..vault import KeptElsewhere


class Waiting(RuntimeError):
    """Connected, but nothing has arrived yet."""


def extract(payload: bytes, path: str) -> float | None:
    """The number in a payload, at a dotted JSON path when one is given."""
    if len(payload) > 65536:
        return None
    text = payload.decode("utf-8", "replace").strip()
    if not path:
        try:
            value = json.loads(text)
        except ValueError:
            return None
        if isinstance(value, bool):
            return float(value)
        return float(value) if isinstance(value, (int, float)) else None
    try:
        node = json.loads(text)
    except ValueError:
        return None
    for part in path.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return None
    if isinstance(node, bool):
        return float(node)
    if isinstance(node, (int, float)):
        return float(node)
    if isinstance(node, str):
        try:
            return float(node)
        except ValueError:
            return 1.0 if node.upper() == "ON" else 0.0 if node.upper() == "OFF" else None
    return None


class MqttDriver:
    blocking = True

    def __init__(self, cfg: dict, ctx, client_factory=None) -> None:
        self.cfg = cfg
        self.ctx = ctx
        self.client = None
        self.lock = threading.Lock()
        self.last: dict[str, tuple[float, float | None]] = {}
        self.connected = False
        self.error = ""
        self.at = origin(cfg)
        self.kept = ""          # what to say when the password here belongs to another broker
        self.client_factory = client_factory

    def _start(self) -> None:
        if self.client is not None:
            return
        import paho.mqtt.client as mqtt  # imported here so the tool runs without it until MQTT is used
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                             client_id=f"power-monitor-{self.cfg['id']}-{os.urandom(3).hex()}")
        if self.cfg["user"]:
            # MQTT sends it with the first packet, before the broker has asked. Only a source with a user name does.
            vault = self.ctx.vault
            password = vault.get("mqtt-password", self.at) or vault.first("mqtt-password", self.at)
            self.kept = str(KeptElsewhere("mqtt-password")) if not password and vault.elsewhere("mqtt-password", self.at) else ""
            client.username_pw_set(self.cfg["user"], password or None)
        client.reconnect_delay_set(1, 30)
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        client.connect_async(self.cfg["host"], self.cfg["tcp_port"], keepalive=30)
        client.loop_start()
        self.client = client

    def _on_connect(self, client, userdata, flags, reason_code, properties=None) -> None:
        if getattr(reason_code, "is_failure", False):
            self.connected = False
            self.error = self.kept or f"The broker refused the connection: {reason_code}"
            self.ctx.vault.release("mqtt-password", self.at)
            return
        if self.cfg["user"]:
            self.ctx.vault.worked("mqtt-password", self.at)
        self.connected = True
        self.error = ""
        for item in self.cfg["topics"]:
            client.subscribe(item["topic"], qos=0)

    def _on_disconnect(self, client, userdata, flags, reason_code, properties=None) -> None:
        self.connected = False
        if not self.error:
            self.error = f"Disconnected from the broker ({reason_code})"

    def _on_message(self, client, userdata, msg) -> None:
        now = time.time()
        with self.lock:
            for item in self.cfg["topics"]:
                if msg.topic == item["topic"]:
                    self.last[item["key"]] = (now, extract(msg.payload, item["path"]))

    def read_sync(self) -> Reading:
        self._start()
        if not self.connected:
            raise Waiting(self.error or f"Connecting to {self.cfg['host']}:{self.cfg['tcp_port']}")
        with self.lock:
            last = dict(self.last)
        if not last:
            raise Waiting("Connected; no message yet on the topics given")
        rd = Reading()
        stale = max(60.0, self.cfg["interval"] * 10)
        now = time.time()
        for item in self.cfg["topics"]:
            got = last.get(item["key"])
            if got is None:
                rd.add(item["key"], None, item["unit"])
                continue
            ts, value = got
            if now - ts > stale:
                rd.fault(f"No message on {item['topic']} for {now - ts:.0f} s")
                value = None
            elif value is None:
                rd.fault(f"No number at {item['path'] or 'the payload'} on {item['topic']}")
            rd.add(item["key"], value, item["unit"])
        return rd

    def close_sync(self) -> None:
        self.ctx.vault.release("mqtt-password", self.at)
        if self.client is not None:
            try:
                self.client.disconnect()
                self.client.loop_stop()
            except Exception:  # noqa: BLE001 - closing must not raise
                pass
            self.client = None
