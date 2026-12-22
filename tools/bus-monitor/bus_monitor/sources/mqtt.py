"""MQTT subscriber (paho-mqtt 2). The password is never one of the source's settings.

It is typed on the device's screen and kept in a file of its own that no page
can read back, or it is the tool's secret `mqtt-password`, which DDT writes to
/etc/ddt/bus-monitor.mqtt-password with `ddt secret`. It is read each time the
source connects.
"""

from __future__ import annotations

import json
import secrets

from benchkit.web import secret

from ..decoders.base import make_item
from .base import Source

TOOL = "bus-monitor"


def message_item(topic: str, payload: bytes, decoder: str, retained: bool = False) -> dict:
    fields: dict = {"topic": topic}
    if retained:
        fields["retained"] = True
    faults: list[str] = []
    if decoder == "raw":
        return make_item(f"{topic}: {len(payload)} bytes", payload, fields, [], decoder="mqtt")
    text = payload.decode("utf-8", errors="replace")
    if decoder == "json":
        try:
            value = json.loads(text)
        except ValueError:
            faults.append(f"{topic}: payload is not JSON")
            fields["text"] = text[:1000]
        else:
            if isinstance(value, dict):
                fields.update({str(k)[:60]: v for k, v in list(value.items())[:60]})
            else:
                fields["value"] = value
    else:
        fields["text"] = text[:1000]
        if "\ufffd" in text:
            faults.append(f"{topic}: payload is not UTF-8 text")
    return make_item(f"{topic}: {text[:160]}", payload, fields, faults, ok=not faults or decoder == "json",
                     decoder="mqtt")


class MqttSource(Source):
    def __init__(self, cfg: dict, ctx) -> None:
        super().__init__(cfg, ctx)
        self.client = None

    def on_message(self, client, userdata, msg) -> None:
        self.counts["bytes"] += len(msg.payload)
        self.emit(message_item(msg.topic, bytes(msg.payload), self.cfg["decoder"], bool(msg.retain)))

    def run(self) -> None:
        import paho.mqtt.client as mqtt  # lazy

        cfg = self.cfg
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"bus-monitor-{secrets.token_hex(4)}")
        if cfg["username"]:
            client.username_pw_set(cfg["username"], self.ctx.password(self.id) or secret(TOOL, "mqtt-password") or None)
        if cfg["tls"]:
            client.tls_set()
        client.on_message = self.on_message
        client.on_connect = lambda c, u, flags, reason, props: c.subscribe(cfg["topic"]) if not reason.is_failure \
            else self.fail(f"broker refused the connection: {reason}")
        self.client = client
        client.connect(cfg["host"], cfg["tcp_port"], keepalive=30)
        self.running(f"connected to {cfg['host']}:{cfg['tcp_port']}, topic {cfg['topic']}")
        while not self.stopping.is_set():
            rc = client.loop(timeout=0.5)
            if rc != mqtt.MQTT_ERR_SUCCESS:
                raise ConnectionError(f"lost the broker: {mqtt.error_string(rc)}")

    def cleanup(self) -> None:
        client, self.client = self.client, None
        if client is not None:
            try:
                client.disconnect()
            except Exception:  # noqa: BLE001
                pass
