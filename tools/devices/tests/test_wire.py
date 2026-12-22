"""The real sockets, against small servers on this machine's loopback that speak as the devices do."""
import asyncio
import base64
import gzip
import hashlib
import json
import re
import struct

import pytest

from smart_devices import dns, wire
from smart_devices.asks import Ask
from smart_devices.door import Door, Thing
from smart_devices.vault import Vault
from smart_devices.wire import At, Closed, Moved, NeedsPassword, NoAnswer, Trouble, Wire

from conftest import run


class Server:
    """Answers each connection with what `answer(head, body)` returns, and remembers what was asked."""

    def __init__(self, answer) -> None:
        self.answer, self.heads = answer, []

    async def __aenter__(self):
        self.server = await asyncio.start_server(self._one, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        self.at = At("127.0.0.1", self.port)
        return self

    async def __aexit__(self, *_):
        self.server.close()

    async def _one(self, r, w):
        head = (await r.readuntil(b"\r\n\r\n")).decode()
        m = re.search(r"Content-Length: (\d+)", head)
        body = await r.readexactly(int(m.group(1))) if m else b""
        self.heads.append(head)
        got = self.answer(head, body)
        for part in got if isinstance(got, list) else [got]:
            w.write(part)
            await w.drain()
            await asyncio.sleep(0)
        w.close()


def http(body=b"", status="200 OK", **headers):
    lines = [f"HTTP/1.1 {status}", f"Content-Length: {len(body)}", *(f"{k.replace('_', '-')}: {v}" for k, v in headers.items())]
    return "\r\n".join(lines).encode() + b"\r\n\r\n" + body


def digest_server(user, password, algorithm):
    """A device that signs people in as RFC 7616 says, which checks every part of the answer."""
    h = lambda t: (hashlib.sha256 if algorithm == "SHA-256" else hashlib.md5)(t.encode()).hexdigest()    # noqa: E731
    seen = set()

    def answer(head, body):
        m = re.search(r"Authorization: Digest (.*)", head)
        if m:
            d = dict(re.findall(r'(\w+)="?([^",\r]+)"?', m.group(1)))
            method, uri = head.split(" ")[:2]
            want = h(f"{h(f'{user}:thing-1:{password}')}:n0nce:{d['nc']}:{d['cnonce']}:auth:{h(f'{method}:{uri}')}")
            if d["response"] == want and d["uri"] == uri and d["username"] == user and d["nc"] not in seen:
                seen.add(d["nc"])
                return http(b'{"ok":true}')
        return http(b"", "401 Unauthorized", WWW_Authenticate=f'Digest qop="auth", realm="thing-1", nonce="n0nce", algorithm={algorithm}')
    return answer


@pytest.mark.parametrize("algorithm", ["SHA-256", "MD5"])
def test_digest(algorithm):
    async def go():
        async with Server(digest_server("admin", "right", algorithm)) as s:
            door = Door(Wire(loopback=True), Vault(None), allowed=lambda: None)
            t = Thing("020000000001", "shelly2", "127.0.0.1", s.port)
            with pytest.raises(NeedsPassword) as err:
                await door.read(t, Ask("shelly2", "/rpc/Shelly.GetStatus"))
            assert not err.value.wrong and "Authorization" not in "".join(s.heads)
            door.vault.set("020000000001:web", t.at.origin, "right")
            t.locked = False
            for _ in range(3):
                assert (await door.read(t, Ask("shelly2", "/rpc/Shelly.GetStatus"))).json() == {"ok": True}
            assert (await door.change(t, Ask("shelly2", "/rpc", method="POST", body=b"{}", says="x"))).json() == {"ok": True}
            door.vault.set("020000000001:web", t.at.origin, "wrong")
            with pytest.raises(NeedsPassword) as err:
                await door.read(t, Ask("shelly2", "/rpc/Shelly.GetStatus"))
            assert err.value.wrong and "right" not in "".join(s.heads)
    run(go())


def test_basic_and_the_way_of_tasmota():
    async def go():
        def answer(head, _):
            if "/cm?" in head:
                return http(b'{"Status":{}}') if "user=admin&password=p%26ss" in head else http(b'{"WARNING":"Need user=<username>&password=<password>"}', "401 Unauthorized")
            return http(b"fine") if "Basic " + base64.b64encode(b"admin:p&ss").decode() in head else http(b"", "401 Unauthorized", WWW_Authenticate='Basic realm="x"')
        async with Server(answer) as s:
            w = Wire(loopback=True)
            assert (await w.carry(s.at, Ask("tasmota", "/dl"), ("admin", "p&ss"))).body == b"fine"
            assert (await w.carry(s.at, Ask("tasmota", "/cm", (("cmnd", "Status 0"),)), ("admin", "p&ss"))).status == 200
            with pytest.raises(NeedsPassword):
                await w.carry(s.at, Ask("tasmota", "/cm", (("cmnd", "Status 0"),)))
    run(go())


def test_bodies():
    async def go():
        big = b"x" * 5000
        answers = {"/a": http(gzip.compress(b'{"a":1}'), Content_Encoding="gzip"), "/b": [b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n", b"6;x=1\r\n world\r\n0\r\n\r\n"], "/c": b"HTTP/1.0 200 OK\r\n\r\n" + big, "/d": b"SSH-2.0-x\r\n\r\n",
                   "/e": b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\nshort", "/f": http(b"", "302 Found", Location="https://127.0.0.1/shelly"), "/g": http(b"", "302 Found", Location="https://example.com/"),
                   "/h": b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nFFFFFFFF\r\n"}
        async with Server(lambda head, _: answers[head.split(" ")[1]]) as s:
            w = Wire(loopback=True)
            get = lambda p, **k: w.carry(s.at, Ask("web", p, **k))    # noqa: E731
            assert (await get("/a")).json() == {"a": 1}
            assert (await get("/b")).body == b"hello world"
            assert (await get("/c", limit=100)).body == big[:100]
            assert (await get("/e")).body == b"short"
            for p in ("/d", "/h"):
                with pytest.raises(NoAnswer):
                    await get(p)
            with pytest.raises(Moved) as err:
                await get("/f")
            assert err.value.port == 443
            assert (await get("/g")).status == 302 and len(s.heads) == 8      # and nobody followed it
    run(go())


def test_uploads_are_counted():
    async def go():
        async with Server(lambda head, body: http(str(len(body)).encode())) as s:
            told = []
            got = await Wire(loopback=True).carry(s.at, Ask("wled", "/update", method="POST", body=b"z" * 20000, mime="a/b"), None, lambda n, of: told.append((n, of)))
            assert got.body == b"20000" and told == [(8192, 20000), (16384, 20000), (20000, 20000)]
    run(go())


def test_an_event_stream_and_a_socket():
    async def go():
        def answer(head, _):
            if "Upgrade: websocket" in head:
                return [b"HTTP/1.1 101 Switching Protocols\r\n\r\n", b"\x89\x02hi", b"\x01\x03abc", b"\x80\x03def", b"\x81\x7e\x00\x80" + b"q" * 128, b"\x88\x00"]
            return [b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n", b"retry: 30000\r\nid: 1\r\nevent: ping\r\ndata: {\"title\":\"x\"}\r\n\r\nevent: st", b"ate\r\ndata: one\r\ndata: two\r\n\r\n: note\r\n\r\n"]
        async with Server(answer) as s:
            w = Wire(loopback=True)
            assert [x async for x in w.listen(s.at, Ask("esphome", "/events"))] == [("ping", '{"title":"x"}'), ("state", "one\ntwo")]
            assert [x async for x in w.listen(s.at, Ask("shelly2", "/debug/log"))] == [("text", "abcdef"), ("text", "q" * 128)]
        async with Server(lambda head, _: http(b"", "404 Not Found")) as s:
            with pytest.raises(Closed):
                async for _ in Wire(loopback=True).listen(s.at, Ask("shelly2", "/debug/log")):
                    pass
        with pytest.raises(Closed):
            await Wire(loopback=True).carry(s.at, Ask("web", "/"))
    run(go())


def test_the_scrambling_of_tp_link(monkeypatch):
    assert wire.unscramble(wire.scramble('{"system":{}}')) == '{"system":{}}'
    assert wire.scramble("{")[0] == 171 ^ ord("{")

    async def go():
        async def one(r, w):
            size = struct.unpack("!I", await r.readexactly(4))[0]
            asked = json.loads(wire.unscramble(await r.readexactly(size)))
            raw = wire.scramble(json.dumps({"asked": asked}))
            w.write(struct.pack("!I", len(raw)) + raw)
        server = await asyncio.start_server(one, "127.0.0.1", 0)
        monkeypatch.setattr(wire, "KASA_PORT", server.sockets[0].getsockname()[1])
        got = await Wire(loopback=True).carry(At("127.0.0.1"), Ask("kasa", data='{"system":{"get_sysinfo":{}}}'))
        assert got.json() == {"asked": {"system": {"get_sysinfo": {}}}}
        server.close()
    run(go())


@pytest.mark.parametrize("version, sha, password, given", [(1, False, "", ""), (2, True, "pass-one", "pass-one"), (2, False, "pass-one", "pass-one"), (2, True, "pass-one", "wrong"), (2, True, "pass-one", "")])
def test_the_update_protocol_of_esphome(version, sha, password, given):
    """A device's end of espota, from ESPHome's own esphome/espota2.py."""
    image = bytes(range(256)) * 80
    got = {}

    async def device(r, w):
        assert await r.readexactly(5) == bytes([0x6C, 0x26, 0xF7, 0x5C, 0x45])
        w.write(bytes([0, version]))
        features = (await r.readexactly(1))[0]
        w.write(b"\x40")
        if password:
            h, n = (hashlib.sha256, 64) if sha and features & 2 else (hashlib.md5, 32)
            nonce = "ab" * (n // 2)
            w.write((b"\x02" if n == 64 else b"\x01") + nonce.encode())
            mine, answer = (await r.readexactly(n)).decode(), (await r.readexactly(n)).decode()
            if answer != h((password + nonce + mine).encode()).hexdigest():
                w.write(b"\x82")
                w.close()
                return
        w.write(b"\x41")
        size = struct.unpack("!I", await r.readexactly(4))[0]
        w.write(b"\x42")
        md5 = (await r.readexactly(32)).decode()
        w.write(b"\x43")
        data = b""
        while len(data) < size:
            data += await r.readexactly(min(8192, size - len(data)))
            if version == 2:
                w.write(b"\x47")
        got.update(data=data, md5=md5 == hashlib.md5(data).hexdigest())
        w.write(b"\x44\x45")
        assert await r.readexactly(1) == b"\0"
        w.close()

    async def go():
        server = await asyncio.start_server(device, "127.0.0.1", 0)
        ask = Ask("espota", str(server.sockets[0].getsockname()[1]), method="POST", body=image)
        send = Wire(loopback=True).carry(At("127.0.0.1"), ask, ("admin", given) if given else None)
        if password and given != password:
            with pytest.raises(NeedsPassword) as err:
                await send
            assert err.value.wrong is bool(given) and not got
        else:
            await send
            assert got == {"data": image, "md5": True}
        server.close()
    run(go())


def test_a_refusal_during_an_update_is_a_sentence():
    async def go():
        async def device(r, w):
            await r.readexactly(5)
            w.write(b"\x00\x02")
            await r.readexactly(1)
            w.write(b"\x40\x41")
            await r.readexactly(4)
            w.write(b"\x88")
        server = await asyncio.start_server(device, "127.0.0.1", 0)
        with pytest.raises(Trouble, match="does not fit"):
            await Wire(loopback=True).carry(At("127.0.0.1"), Ask("espota", str(server.sockets[0].getsockname()[1]), body=b"\xe9" * 100))
        server.close()
    run(go())


# mDNS ---------------------------------------------------------------------------------------------------------------


def record(name, kind, data):
    return b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0" + struct.pack("!HHIH", kind, 1, 120, len(data)) + data


def packet(*records):
    return struct.pack("!6H", 0, 0x8400, 0, len(records), 0, 0) + b"".join(records)


def pack(name):
    return b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"


def test_introductions():
    book = dns.Book(router="192.168.1.1")
    srv = lambda host: struct.pack("!3H", 0, 0, 6053) + pack(host)    # noqa: E731
    txt = b"".join(bytes([len(s)]) + s for s in (b"version=2026.12.1", b"mac=020000000001"))
    # The router repeats what it hears on another of its networks: the device's own address record decides.
    book.packet(packet(record("lamp._esphomelib._tcp.local", 33, srv("lamp.local")), record("lamp._esphomelib._tcp.local", 16, txt), record("lamp.local", 1, bytes([10, 9, 0, 7]))), "192.168.1.1")
    book.packet(packet(record("lost._shelly._tcp.local", 33, srv("lost.local"))), "192.168.1.1")
    book.packet(packet(record("plug._shelly._tcp.local", 33, srv("plug.local"))), "192.168.1.30")
    book.packet(packet(record("evil.local", 1, bytes([8, 8, 8, 8]))), "192.168.1.66")
    got = book.by_address()
    assert set(got) == {"10.9.0.7", "192.168.1.30"}
    assert got["10.9.0.7"]["services"]["_esphomelib._tcp"]["txt"] == {"version": "2026.12.1", "mac": "020000000001"}


def test_hostile_packets():
    loop = struct.pack("!6H", 0, 0x8400, 0, 1, 0, 0) + b"\xc0\x0c" + bytes(10)
    for raw in (b"", b"\0" * 11, loop, packet(record("a.local", 16, b"\xff\x01")), packet(record("a.local", 33, b"\0")), struct.pack("!6H", 0, 0x8400, 65535, 65535, 65535, 65535) + b"\x3f" * 50):
        book = dns.Book()
        book.packet(raw, "192.168.1.9")
        assert book.by_address() == {}
    import random
    rng = random.Random(4)
    good = packet(record("lamp._shelly._tcp.local", 33, struct.pack("!3H", 0, 0, 80) + pack("lamp.local")), record("lamp.local", 1, bytes([10, 9, 0, 7])))
    for _ in range(3000):
        raw = bytearray(good)
        for _ in range(3):
            raw[rng.randrange(len(raw))] = rng.randrange(256)
        dns.Book().packet(bytes(raw), "192.168.1.9")
