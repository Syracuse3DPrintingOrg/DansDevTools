"""The topic browser, against a small broker on this machine's loopback, and what it says of discovery messages."""
import json
import socket
import struct
import threading
import time

import pytest

from smart_devices import mqtt
from smart_devices.wire import Trouble


class TinyBroker:
    """MQTT 3.1.1, as much as one client needs: sign in, subscribe to #, retained messages, publish."""

    def __init__(self, user="", password="", retained=()) -> None:
        self.user, self.password, self.kept = user, password, dict(retained)
        self.signed: list[tuple] = []
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.open: list[socket.socket] = []
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self):
        for s in (self.sock, *self.open):
            s.close()

    def _serve(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            self.open.append(c)
            threading.Thread(target=self._one, args=(c,), daemon=True).start()

    @staticmethod
    def _packet(kind, body):
        n, size = len(body), b""
        while True:
            n, d = n >> 7, n & 127
            size += bytes([d | (128 if n else 0)])
            if not n:
                return bytes([kind]) + size + body

    def say(self, c, topic, value, retain=False):
        t = topic.encode()
        c.sendall(self._packet(0x30 | retain, struct.pack("!H", len(t)) + t + value))

    def _one(self, c):
        def exactly(n):
            out = b""
            while len(out) < n:
                part = c.recv(n - len(out))
                if not part:
                    raise OSError
                out += part
            return out
        try:
            while True:
                kind, size, shift = exactly(1)[0], 0, 0
                while True:
                    d = exactly(1)[0]
                    size |= (d & 127) << shift
                    shift += 7
                    if not d & 128:
                        break
                body = exactly(size) if size else b""
                if kind == 0x10:
                    flags, at, words = body[7], 10, []
                    for _ in range(1 + bool(flags & 128) + bool(flags & 64)):
                        n = struct.unpack("!H", body[at:at + 2])[0]
                        words.append(body[at + 2:at + 2 + n].decode())
                        at += 2 + n
                    who = tuple(words[1:])
                    self.signed.append(who)
                    good = not self.user or who == (self.user, self.password)
                    c.sendall(b"\x20\x02\x00" + (b"\x00" if good else b"\x05"))
                elif kind == 0x82:
                    c.sendall(b"\x90\x03" + body[:2] + b"\x00")
                    for t, v in self.kept.items():
                        self.say(c, t, v, True)
                elif kind & 0xF0 == 0x30:
                    n = struct.unpack("!H", body[:2])[0]
                    topic, rest = body[2:2 + n].decode(), body[2 + n:]
                    if kind & 6:
                        c.sendall(b"\x40\x02" + rest[:2])
                        rest = rest[2:]
                    if kind & 1:
                        self.kept[topic] = rest
                    self.say(c, topic, rest)
                elif kind == 0xC0:
                    c.sendall(b"\xd0\x00")
                elif kind == 0xE0:
                    return
        except OSError:
            pass


def until(what, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.02)
    raise AssertionError("it never came")


@pytest.fixture
def broker():
    made = []

    def make(**more):
        made.append(TinyBroker(**more))
        return made[-1]
    yield make
    for b in made:
        b.close()


def test_listen_and_publish(broker):
    far, near = broker(retained={"home/lamp/state": b"ON", "home/meter": b'{"ENERGY":{"Power":12}}'}), mqtt.Broker()
    try:
        near.connect("127.0.0.1", far.port, False, "", "", "#")
        until(lambda: len(near.book.topics) == 2)
        assert near.state == "on" and near.book.topics["home/lamp/state"].retained and far.signed == [()]
        near.publish("home/lamp/state", "OFF", False)
        until(lambda: near.book.topics["home/lamp/state"].count == 2)
        assert near.book.topic("home/lamp/state")["values"] == [1.0, 0.0]
    finally:
        near.close()
    with pytest.raises(Trouble):
        near.publish("a", "b", False)


def test_a_broker_that_says_no(broker):
    far, near = broker(user="lamp", password="right"), mqtt.Broker()
    near.connect("127.0.0.1", far.port, False, "lamp", "wrong", "#")
    until(lambda: near.state == "refused")
    assert "does not accept this user and password" in near.says
    time.sleep(0.3)
    assert len(far.signed) == 1                         # it does not go on trying
    near.connect("127.0.0.1", far.port, False, "lamp", "right", "#")
    until(lambda: near.state == "on")
    near.close()
    near.connect("127.0.0.1", 1, False, "", "", "#")
    until(lambda: near.state == "lost")
    assert "does not answer" in near.says
    near.close()


def test_the_tree():
    b = mqtt.Book()
    for t, v in (("a/b/c", b"1"), ("a/b/d", b"2"), ("a/b", b"on"), ("a/x", b"\x00\xff\x10"), ("z", b"{}")):
        b.heard(t, v, False)
    top = b.tree()["items"]
    assert [(r["name"], r["many"], r["value"]) for r in top] == [("a", 4, None), ("z", 0, "{}")]
    assert [(r["name"], r["many"], r["value"]) for r in b.tree("a")["items"]] == [("b", 2, "on"), ("x", 0, "3 bytes: 00 ff 10")]
    assert [r["topic"] for r in b.tree("a/b")["items"]] == ["a/b/c", "a/b/d"] and b.tree("a/b")["own"]["value"] == "on" and b.tree("a")["own"] is None
    assert [r["topic"] for r in b.search("B/")["items"]] == ["a/b/c", "a/b/d"]


def test_values_to_chart():
    b = mqtt.Book()
    for i in range(300):
        b.heard("meter", json.dumps({"ENERGY": {"Power": i, "Name": "x"}, "ok": True}).encode(), False)
    got = b.topic("meter")
    assert got["fields"] == ["ENERGY.Power", "ok"] and got["values"][-1] == 299 and len(got["values"]) == mqtt.PAST and got["count"] == 300
    assert b.topic("meter", "ok")["values"][0] == 1.0 and b.topic("nothing") is None


def test_it_does_not_grow_without_end(monkeypatch):
    monkeypatch.setattr(mqtt, "MOST_TOPICS", 50)
    monkeypatch.setattr(mqtt, "MOST_BYTES", 200_000)
    b = mqtt.Book()
    for i in range(4000):
        b.heard(f"t/{i % 80}", b"x" * 20000, False)
    assert len(b.topics) == 50 and b.left_out > 0
    assert sum(len(v) for t in b.topics.values() for _, v in t.past) <= 50 * mqtt.EACH + 200_000 and b.topics["t/1"].size == 20000


def found(topics: dict, whole=True):
    b = mqtt.Book()
    for k, v in topics.items():
        b.heard(k, v if isinstance(v, bytes) else json.dumps(v).encode(), True)
    return {r["topic"].removeprefix("homeassistant/"): r for r in mqtt.discovery(b, whole=whole)["items"]}


def test_discovery():
    dev = {"ids": ["x"], "name": "Box"}
    rows = found({
        "homeassistant/sensor/box/temp/config": {"~": "box", "name": "Temperature", "stat_t": "~/temp", "uniq_id": "box_t", "dev": dev, "avty_t": "~/status"}, "box/temp": b"21", "box/status": b"online",
        "homeassistant/switch/box/pump/config": {"name": "Pump", "stat_t": "box/pump", "uniq_id": "box_p", "dev": dev}, "box/pump": b"OFF",
        "homeassistant/sensor/two/config": {"stat_t": "box/temp", "uniq_id": "box_t"}, "homeassistant/sensor/bad/config": b"{'a': 1}", "homeassistant/sensor/gone/config": b"",
        "homeassistant/sensor/quiet/config": {"stat_t": "never/said", "uniq_id": "q", "obj_id": "quiet"}, "homeassistant/toaster/x/config": {"stat_t": "box/temp"},
        "homeassistant/light/no_ids/config": {"cmd_t": "a", "uniq_id": "l", "dev": {"name": "Nobody"}}, "homeassistant/sensor/off/config": {"stat_t": "box/temp", "uniq_id": "o", "avty": [{"t": "other/status"}]}, "other/status": b"offline",
        "homeassistant/select/box/mode/config": {"cmd_t": "a", "uniq_id": "m"},
        "homeassistant/device/box/config": {"dev": dev, "o": {"name": "App"}, "cmps": {"a": {"p": "sensor", "stat_t": "box/temp", "uniq_id": "c1"}, "b": {"p": "button", "uniq_id": "c2"}, "old": {"p": "sensor"}, "c": {"p": "sensor", "stat_t": "box/temp"}}}})
    say = lambda k: " ".join(p[1] for p in rows[k]["problems"])    # noqa: E731
    assert rows["sensor/box/temp/config"]["tone"] == "ok" and rows["sensor/box/temp/config"]["device"] == "Box"
    assert "lacks a command topic" in say("switch/box/pump/config") and "Home Assistant refuses it" in say("switch/box/pump/config")
    assert "also used by" in say("sensor/two/config") and "not valid JSON" in say("sensor/bad/config") and rows["sensor/gone/config"]["tone"] == ""
    assert rows["sensor/quiet/config"]["tone"] == "warn" and "never/said" in say("sensor/quiet/config") and "default_entity_id" in say("sensor/quiet/config")
    assert "no kind of entity called toaster" in say("toaster/x/config") and "no identifiers" in say("light/no_ids/config")
    assert "it is offline" in say("sensor/off/config").lower() and "its options" in say("select/box/mode/config")
    whole = say("device/box/config")
    assert rows["device/box/config"]["entities"] == 4 and "b: it lacks a command topic" in whole and "c: it has no unique_id" in whole and "old:" not in whole and "a:" not in whole
    assert not found({"homeassistant/sensor/quiet/config": {"stat_t": "never/said", "uniq_id": "q"}}, whole=False)["sensor/quiet/config"]["problems"]


def test_topics_as_typed():
    assert mqtt.topic_ok("a/b c/d") and not mqtt.topic_ok("a/#") and not mqtt.topic_ok("") and not mqtt.topic_ok("a\n")
    assert mqtt.topic_ok("#", True) and mqtt.topic_ok("a/+/b/#", True) and not mqtt.topic_ok("a/#/b", True) and not mqtt.topic_ok("a+/b", True)
