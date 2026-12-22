"""An MQTT broker's topics: a tree that fills as it listens, each topic's values, and Home Assistant's discovery.

It connects to the broker a person names, with the password given for that broker and no other, and only listens.
publish() is the one call that sends, and the app puts it behind the writes switch and a question.
"""

from __future__ import annotations

import json
import re
import secrets
import socket
import ssl
import threading
import time
from collections import deque

from .wire import Trouble

MOST_TOPICS, MOST_BYTES, EACH, PAST = 8000, 24 * 1024 * 1024, 8192, 240
WHY = {"Not authorized": "The broker does not accept this user and password.", "Bad user name or password": "The broker does not accept this user and password.",
       "Client identifier not valid": "The broker does not accept this device's name.", "Server unavailable": "The broker is there, but not ready. Try again in a moment.",
       "Unsupported protocol version": "The broker speaks another version of MQTT."}


class Topic:
    __slots__ = ("value", "size", "retained", "count", "first", "last", "past")

    def __init__(self) -> None:
        self.value, self.size, self.retained, self.count = b"", 0, False, 0
        self.first = self.last = 0.0
        self.past: deque = deque(maxlen=PAST)


def words(raw: bytes, most: int = 160) -> str:
    """A value to read: its text, or its bytes when it is not text."""
    try:
        t = raw.decode("utf-8")
        if all(c.isprintable() or c in "\r\n\t" for c in t):
            return t if len(t) <= most else t[:most - 3] + "..."
    except UnicodeDecodeError:
        pass
    shown = raw[:24].hex(" ")
    return f"{len(raw)} bytes: {shown}{' ...' if len(raw) > 24 else ''}"


def number(raw: bytes) -> float | None:
    t = raw[:40].strip()
    if re.fullmatch(rb"[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", t):
        return float(t)
    return {b"on": 1.0, b"true": 1.0, b"online": 1.0, b"open": 1.0, b"off": 0.0, b"false": 0.0, b"offline": 0.0, b"closed": 0.0}.get(t.lower())


def fields(raw: bytes) -> dict[str, float]:
    """The numbers in a JSON value, by where they are ("ENERGY.Power")."""
    if raw[:1] not in (b"{", b"["):
        return {}
    try:
        got = json.loads(raw)
    except (ValueError, RecursionError):
        return {}
    out: dict[str, float] = {}

    def walk(x, at: str, deep: int) -> None:
        if len(out) >= 60 or deep > 6:
            return
        if isinstance(x, dict):
            for k, v in x.items():
                walk(v, f"{at}.{k}" if at else str(k), deep + 1)
        elif isinstance(x, list):
            for i, v in enumerate(x[:10]):
                walk(v, f"{at}.{i + 1}" if at else str(i + 1), deep + 1)
        elif isinstance(x, bool):
            out[at[:80]] = float(x)
        elif isinstance(x, (int, float)):
            out[at[:80]] = float(x)
        elif isinstance(x, str) and number(x.encode()) is not None:
            out[at[:80]] = number(x.encode())
    walk(got, "", 0)
    return out


class Book:
    """Everything heard, whoever heard it."""

    def __init__(self) -> None:
        self.topics: dict[str, Topic] = {}
        self.lock = threading.RLock()
        self.bytes, self.messages, self.left_out = 0, 0, 0
        self.rev = 0
        self.watched = ""

    def heard(self, topic: str, payload: bytes, retained: bool) -> None:
        now = time.time()
        with self.lock:
            self.messages += 1
            self.rev += 1
            t = self.topics.get(topic)
            if t is None:
                if len(self.topics) >= MOST_TOPICS or len(topic) > 400:
                    self.left_out += 1
                    return
                t = self.topics[topic] = Topic()
                t.first = now
            kept = payload[:EACH]
            t.value, t.size, t.last, t.count = kept, len(payload), now, t.count + 1
            t.retained = t.retained or retained
            if len(t.past) == PAST:
                self.bytes -= len(t.past[0][1])
            t.past.append((now, kept))
            self.bytes += len(kept)
            if self.bytes > MOST_BYTES:         # keep the newest of each, and all of the one on the screen
                for name, o in self.topics.items():
                    if name != self.watched:
                        o.past = deque(list(o.past)[-1:], maxlen=PAST)
                self.bytes = sum(len(v) for o in self.topics.values() for _, v in o.past)

    def clear(self) -> None:
        with self.lock:
            self.topics.clear()
            self.bytes = self.messages = self.left_out = 0
            self.rev += 1

    def tree(self, under: str = "", most: int = 400) -> dict:
        """One level: [{name, topic, many (topics beneath), value, last, count}]."""
        with self.lock:
            out: dict[str, dict] = {}
            start = under + "/" if under else ""
            for topic, t in self.topics.items():
                if under and not topic.startswith(start):
                    continue
                name, more, _ = topic[len(start):].partition("/")
                row = out.setdefault(name, {"name": name or "(empty)", "topic": start + name, "many": 0, "value": None, "last": 0.0, "count": 0})
                row["last"], row["count"] = max(row["last"], t.last), row["count"] + t.count
                if more:
                    row["many"] += 1
                else:
                    row["value"] = words(t.value, 120)
            items = sorted(out.values(), key=lambda r: r["name"].lower())
            t = self.topics.get(under) if under else None
            own = {"value": words(t.value, 120), "last": t.last} if t else None      # a topic can have a value and others beneath it
        return {"under": under, "own": own, "items": items[:most], "more": max(0, len(items) - most)}

    def search(self, find: str, most: int = 200) -> dict:
        find = find.lower()
        with self.lock:
            found = [(k, t) for k, t in self.topics.items() if find in k.lower()]
            items = [{"name": k, "topic": k, "many": 0, "value": words(t.value, 120), "last": t.last, "count": t.count} for k, t in sorted(found, key=lambda x: x[0])[:most]]
        return {"under": "", "own": None, "items": items, "more": max(0, len(found) - most)}

    def topic(self, name: str, field: str = "") -> dict | None:
        with self.lock:
            t = self.topics.get(name)
            if not t:
                return None
            self.watched = name
            past, value = list(t.past), t.value
            out = {"topic": name, "size": t.size, "retained": t.retained, "count": t.count, "first": t.first, "last": t.last}
        shown = words(value, EACH)
        if value[:1] in (b"{", b"["):
            try:
                shown = json.dumps(json.loads(value), indent=2, ensure_ascii=False)
            except (ValueError, RecursionError):
                pass
        inside = fields(value)
        field = field if field in inside else next(iter(inside), "")
        points = [(at, fields(raw).get(field) if field else number(raw)) for at, raw in past]
        points = [p for p in points if p[1] is not None]
        return {**out, "value": shown, "fields": list(inside), "field": field, "times": [round(p[0], 2) for p in points], "values": [p[1] for p in points],
                "recent": [{"t": at, "value": words(raw, 120)} for at, raw in past[-40:][::-1]]}


class Broker:
    """One connection at a time, kept until a person ends it."""

    def __init__(self) -> None:
        self.book = Book()
        self.client = None
        self.at = ""
        self.state, self.says = "off", ""       # off, connecting, on, lost, refused
        self.topics, self.since = "#", 0.0

    def connect(self, host: str, port: int, tls: bool, user: str, password: str, topics: str) -> None:
        import paho.mqtt.client as paho
        self.close()
        self.book.clear()
        client = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=f"ddt-devices-{secrets.token_hex(4)}")
        if user:
            client.username_pw_set(user, password or None)
        if tls:
            client.tls_set_context(ssl.create_default_context())
        client.reconnect_delay_set(2, 30)
        client.connect_timeout = 6.0

        def connected(c, _data, _flags, reason, _props) -> None:
            if c is not self.client:
                return
            if reason.is_failure:
                self.state, self.says = "refused", WHY.get(str(reason), f"The broker refused: {str(reason).lower()}.")
                c.disconnect()                  # asking again with the same password only fills its log
                return
            self.state, self.says, self.since = "on", "", time.time()
            c.subscribe(self.topics)

        def subscribed(c, _data, _mid, reasons, _props) -> None:
            if c is self.client and any(r.is_failure for r in reasons):
                self.says = "The broker does not let this user listen to these topics."

        def failed(c, _data) -> None:
            if c is self.client:
                self.state, self.says = "lost", "The broker does not answer. Check its address and port."

        def gone(c, _data, _flags, _reason, _props) -> None:
            if c is self.client and self.state == "on":
                self.state, self.says = "lost", "The connection to the broker was lost. Trying again."

        client.on_connect, client.on_subscribe, client.on_connect_fail, client.on_disconnect = connected, subscribed, failed, gone
        client.on_message = lambda c, _d, m: self.book.heard(m.topic, bytes(m.payload), bool(m.retain)) if c is self.client else None
        self.client, self.topics, self.at, self.state, self.says = client, topics, f"{host}:{port}", "connecting", ""
        try:
            socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except (OSError, UnicodeError):
            self.client, self.state, self.says = None, "refused", "The broker's name cannot be found on this network."
            return
        client.connect_async(host, port, keepalive=30)
        client.loop_start()

    def close(self) -> None:
        client, self.client = self.client, None
        self.state, self.says = "off", ""
        if client:
            client.disconnect()
            client.loop_stop()

    def publish(self, topic: str, payload: str, retain: bool) -> None:
        if not self.client or self.state != "on":
            raise Trouble("There is no connection to a broker.")
        sent = self.client.publish(topic, payload.encode(), qos=1, retain=retain)
        try:
            sent.wait_for_publish(5)
        except (RuntimeError, ValueError):
            pass
        if not sent.is_published():
            raise Trouble("The broker did not confirm the message. It may not let this user publish there.")


def topic_ok(topic: str, wild: bool = False) -> bool:
    if not isinstance(topic, str) or not 1 <= len(topic) <= 250 or re.search(r"[\x00-\x1f\x7f]", topic):
        return False
    parts = topic.split("/")
    if not wild:
        return not re.search(r"[#+]", topic)
    return all((p == "#" and i == len(parts) - 1) or p == "+" or not re.search(r"[#+]", p) for i, p in enumerate(parts))


# Home Assistant's discovery ----------------------------------------------------------------------------------------

SHORT = {"stat_t": "state_topic", "cmd_t": "command_topic", "avty": "availability", "avty_t": "availability_topic", "uniq_id": "unique_id", "obj_id": "object_id", "def_ent_id": "default_entity_id",
         "dev": "device", "o": "origin", "cmps": "components", "p": "platform", "ops": "options", "evt_typ": "event_types", "t": "topic", "atype": "automation_type", "stype": "subtype",
         "hum_cmd_t": "target_humidity_command_topic", "pl_avail": "payload_available", "pl_not_avail": "payload_not_available", "cmd_on_tpl": "command_on_template", "cmd_off_tpl": "command_off_template",
         "schm": "schema", "ids": "identifiers", "cns": "connections", "mdl": "model", "mf": "manufacturer", "img_t": "image_topic", "url_t": "url_topic"}
NEEDS = {"sensor": ("state_topic",), "binary_sensor": ("state_topic",), "event": ("state_topic", "event_types"), "update": (), "switch": ("command_topic",), "light": ("command_topic",), "button": ("command_topic",),
         "number": ("command_topic",), "select": ("command_topic", "options"), "text": ("command_topic",), "lock": ("command_topic",), "siren": ("command_topic",), "fan": ("command_topic",),
         "humidifier": ("command_topic", "target_humidity_command_topic"), "scene": ("command_topic",), "notify": ("command_topic",), "alarm_control_panel": ("command_topic", "state_topic"), "camera": ("topic",),
         "tag": ("topic",), "device_automation": ("automation_type", "topic", "type", "subtype", "device"), "image": (), "cover": (), "valve": (), "climate": (), "water_heater": (), "vacuum": (), "lawn_mower": (),
         "device_tracker": ()}
SAID = {"state_topic": "a state topic", "command_topic": "a command topic", "options": "its options", "event_types": "its event types", "topic": "a topic", "target_humidity_command_topic": "a topic for the wanted humidity",
        "automation_type": "automation_type", "type": "a type", "subtype": "a subtype", "device": "a device"}


def _long(d: dict) -> dict:
    """With the short names written out and ~ filled in, as Home Assistant reads it."""
    base = d.get("~")
    out = {}
    for k, v in d.items():
        k = SHORT.get(k, k)
        if isinstance(base, str) and isinstance(v, str) and k.endswith("topic"):
            v = base + v[1:] if v.startswith("~") else v[:-1] + base if v.endswith("~") else v
        if k in ("device", "origin") and isinstance(v, dict):
            v = {SHORT.get(a, a): b for a, b in v.items()}
        out[k] = v
    return out


def discovery(book: Book, prefix: str = "homeassistant", whole: bool = True) -> dict:
    """Every discovery message there is, with what Home Assistant would say to it. whole: every topic is listened
    to, so a topic that has not been heard has said nothing."""
    with book.lock:
        found = [(k, t.value, t.size, t.retained) for k, t in book.topics.items() if k.startswith(prefix + "/") and k.endswith("/config")]
        now = {k: words(t.value, 60) for k, t in book.topics.items()}
    items, seen = [], {}
    for topic, raw, size, retained in sorted(found):
        parts = topic[len(prefix) + 1:-len("/config")].split("/")
        kind, ident = parts[0], parts[-1]
        row = {"topic": topic, "kind": kind, "name": ident, "device": "", "entities": 1, "problems": []}
        bad = lambda text, tone="bad": row["problems"].append([tone, text])    # noqa: E731, B023
        items.append(row)
        if not raw:
            row["name"], row["entities"] = ident, 0
            bad("It is empty: whatever was there has been removed.", "")
            continue
        if len(parts) not in (2, 3) or not all(re.fullmatch(r"[A-Za-z0-9_-]+", p) for p in parts[1:]):
            bad("Its topic is not one Home Assistant reads: the parts may hold only letters, digits, _ and -.")
        if size > len(raw):
            bad("It is too long to check here.", "")
            continue
        try:
            d = json.loads(raw)
        except (ValueError, RecursionError):
            d = None
        if not isinstance(d, dict):
            bad("It is not valid JSON, so Home Assistant ignores it.")
            continue
        d = _long(d)
        device = d.get("device") if isinstance(d.get("device"), dict) else {}
        row["device"] = str(device.get("name") or "")[:80]
        if "device" in d and not device.get("identifiers") and not device.get("connections"):
            bad("Its device has no identifiers and no connections, so Home Assistant refuses it.")
        if not retained:
            bad("It came while this tool listened. Connect again to see whether the broker keeps it: without that, it is gone when Home Assistant restarts.", "")
        if kind == "device":
            parts_ = d.get("components")
            if not device:
                bad("It has no device, which this kind of message needs.")
            if not isinstance(d.get("origin"), dict) or not d["origin"].get("name"):
                bad("It does not say who made it (origin with a name), which this kind of message needs.")
            if not isinstance(parts_, dict) or not parts_:
                bad("It has no components.")
                parts_ = {}
            row["entities"], row["name"] = len(parts_), row["device"] or ident
            for name, c in list(parts_.items())[:300]:
                if isinstance(c, dict):
                    c = _long(c)
                    if set(c) != {"platform"}:  # that alone is how one is removed
                        _entity(str(c.get("platform", "")), {**{k: d[k] for k in ("availability", "availability_topic", "state_topic", "command_topic") if k in d}, **c}, f"{name}: ", bad, now, seen, topic, True, whole)
        else:
            row["name"] = str(d.get("name") or ident)[:80]
            _entity(kind, d, "", bad, now, seen, topic, bool(device), whole)
    for row in items:
        tones = [p[0] for p in row["problems"]]
        row["tone"] = "bad" if "bad" in tones else "warn" if "warn" in tones else "" if not row["entities"] else "ok"
    return {"items": items[:1500], "bad": sum(r["tone"] == "bad" for r in items), "warn": sum(r["tone"] == "warn" for r in items), "entities": sum(r["entities"] for r in items)}


def _entity(kind: str, d: dict, who: str, bad, now: dict, seen: dict, topic: str, device: bool, whole: bool) -> None:
    if kind not in NEEDS:
        bad(f"{who}Home Assistant has no kind of entity called {kind[:30] or 'nothing'}.")
        return
    missing = [SAID[k] for k in NEEDS[kind] if not d.get(k)]
    if kind == "light" and d.get("schema") == "template":
        missing += [k for k in ("command_on_template", "command_off_template") if not d.get(k)]
    if kind == "image" and not d.get("image_topic") and not d.get("url_topic"):
        missing.append("a topic for its picture")
    say = lambda t, tone="bad": bad(who + t if who else t[0].upper() + t[1:], tone)    # noqa: E731
    if missing:
        say(f"it lacks {' and '.join(missing)}, so Home Assistant refuses it.")
    uid = d.get("unique_id")
    if device and not uid and kind not in ("device_automation", "tag"):
        say("it has no unique_id, so it cannot belong to its device.")
    if isinstance(uid, str) and uid:
        other = seen.setdefault((kind, uid), topic)
        if other != topic:
            say(f"its unique_id is also used by {other}. Home Assistant takes only the first.")
    if d.get("object_id") and not d.get("default_entity_id"):
        say("the setting object_id does nothing any more. default_entity_id took its place.", "warn")
    state = d.get("state_topic")
    if whole and isinstance(state, str) and state and state not in now:
        say(f"nothing has been said on {state} yet, so its state is unknown.", "warn")
    ways = [d["availability_topic"]] if isinstance(d.get("availability_topic"), str) else []
    listed = d.get("availability")
    entries = [_long(a) for a in (listed if isinstance(listed, list) else [listed]) if isinstance(a, dict)]
    ways += [a["topic"] for a in entries if isinstance(a.get("topic"), str)]
    off = str(d.get("payload_not_available", "offline"))
    for a in ways:
        if a not in now:
            if not whole:
                continue
            say(f"nothing has been said on {a}, so it shows as unavailable.", "warn")
        elif now[a] == off:
            say("it says that it is offline.", "warn")
