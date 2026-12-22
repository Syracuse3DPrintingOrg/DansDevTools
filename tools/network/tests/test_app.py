"""The parts that talk and the parts that remember, against fakes and this machine's loopback."""
import asyncio
import json
import struct
import time

import pytest
from fastapi.testclient import TestClient

from network_tester import check, devices, dns, ear, fetch, icmp, identify, system, watch
from network_tester.app import create_app
from network_tester.store import KEEP_CHECKS, Store

OWN, OWN_MAC, ROUTER = "192.0.2.5", "02:00:00:00:00:05", "192.0.2.1"
NET = {"iface": "eth0", "ip": OWN, "mac": OWN_MAC, "subnet": "192.0.2.0/24", "gateway": ROUTER}
ADDR = {"ip": OWN, "mask": "255.255.255.0", "subnet": "192.0.2.0/24", "gateway": ROUTER, "ip6": [], "gateway6": ""}


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "n.db")
    yield s
    s.close()


@pytest.fixture
def etc(tmp_path, monkeypatch):
    d = tmp_path / "etc"
    d.mkdir()
    monkeypatch.setenv("DDT_ETC", str(d))
    return d


@pytest.fixture
def client(tmp_path, etc):
    with TestClient(create_app(tmp_path / "state", watch=False)) as c:
        t = c.app.state.tester
        t.watcher.iface, t.watcher.link = "eth0", {"up": True, "present": True, "speed": 1000, "duplex": "full", "wifi": False, "mac": OWN_MAC, "changes": 1}
        t.watcher.addr, t.watcher.network = ADDR, "net1"
        t.store.network("net1", NET["subnet"], ROUTER)
        t.devices.attach("net1", NET)
        yield c


# Devices ---------------------------------------------------------------------------------------


def test_typed_ranges_are_private_and_small():
    assert devices.parse_range("192.168.7.0/30") == ("192.168.7.0/30", ["192.168.7.1", "192.168.7.2"])
    for typed in ("10.0.0.5 - 7", "10.0.0.5-10.0.0.7", "10.0.0.5 to 10.0.0.7"):
        assert devices.parse_range(typed) == ("10.0.0.5-10.0.0.7", ["10.0.0.5", "10.0.0.6", "10.0.0.7"])
    assert len(devices.parse_range("172.16.0.0/22")[1]) == 1022 and devices.parse_range("10.9.9.9")[1] == ["10.9.9.9"]
    for bad in ("8.8.8.0/24", "10.0.0.0/8", "127.0.0.1", "224.0.0.0/28", "169.254.1.0/24", "x", "", "10.0.0.9-3", "192.168.0.0-8.8.8.8", "::/64"):
        with pytest.raises(devices.BadRange):
            devices.parse_range(bad)


def test_a_large_network_is_not_swept_whole():
    few, said = devices.targets_of("10.0.0.0/16", "10.0.3.4")
    assert len(few) == 253 and "10.0.3.9" in few and "10.0.3.4" not in few and "254" in said
    assert devices.targets_of("192.0.2.0/24", OWN)[1] == ""


def table(store):
    return devices.Table(store, "net", "192.0.2.0/24", OWN, OWN_MAC, ROUTER)


def table_of(store, ident):
    return devices.Table(store, ident, NET["subnet"])


def test_only_a_device_first_seen_after_the_first_sweep_is_new(store):
    t = table(store)
    t.saw("192.0.2.10", "02:00:00:00:00:10")
    t.first_time = False
    assert t.saw("192.0.2.11", "02:00:00:00:00:11") and t.saw("192.0.2.11", "02:00:00:00:00:11") is None
    assert [r["new"] for r in t.listing()] == [False, True]
    t.save()
    again = table(store)
    assert [r["new"] for r in again.listing()] == [False, True] and len(again.rows) == 2


def test_a_device_that_moved_keeps_its_name_and_one_missed_sweep_is_not_an_absence(store):
    t = table(store)
    t.saw("192.0.2.10", "02:00:00:00:00:10", now=100.0)
    t.rows["02:00:00:00:00:10"]["name"] = "Bench Printer"
    t.saw("192.0.2.77", "02:00:00:00:00:10", now=200.0)
    row = t.listing()[0]
    assert row["title"] == "Bench Printer" and row["ip"] == "192.0.2.77" and t.detail("02:00:00:00:00:10")["ips"] == ["192.0.2.10", "192.0.2.77"]
    for sweep, here in ((300.0, True), (400.0, False)):
        t.last_sweep = sweep
        t.count()
        assert t.listing()[0]["here"] is here
    t.saw("192.0.2.77", "02:00:00:00:00:10", now=500.0)
    assert t.listing()[0]["here"] is True


def test_two_that_answer_for_one_address_are_pointed_out(store):
    t = table(store)
    t.saw("192.0.2.10", "02:00:00:00:00:10")
    t.saw("192.0.2.10", "02:00:00:00:00:99")
    assert {r["shared"] for r in t.listing()} == {"02:00:00:00:00:99", "02:00:00:00:00:10"}


def test_another_network_gets_a_list_of_its_own(store):
    async def go():
        d = devices.Devices(store, ear.Ear())
        d.attach("a", NET)
        d.arp("192.0.2.9", "02:00:00:00:00:09")
        d.arp("198.51.100.9", "02:00:00:00:00:19")       # not an address of this network
        assert len(d.here.rows) == 2
        d.attach("b", {**NET, "gateway": "192.0.2.254"})
        assert len(d.here.rows) == 1
        d.attach("a", NET)
        assert len(d.here.rows) == 2
    asyncio.run(go())
    store.network("a", NET["subnet"], ROUTER)
    assert table_of(store, "a").first_time and store.swept("a") is None and not table_of(store, "a").first_time
    assert watch.network_id("192.0.2.0/24", "02:00:00:00:00:01") != watch.network_id("192.0.2.0/24", "02:00:00:00:00:02")


def service(kind, name="x", **txt):
    return {"type": kind, "name": name, "port": 80, "txt": txt}


@pytest.mark.parametrize("facts, kind, what", [
    ({"services": [service("_esphomelib._tcp", version="1")], "maker": "Espressif Inc."}, "esp", "ESPHome device"),
    ({"maker": "TP-Link Systems Inc.", "gateway": True}, "router", "TP-Link router"),
    ({"maker": "Reolink Innovation Limited", "ports": [80, 554]}, "camera", "Reolink camera"),
    ({"ports": [9100, 515]}, "printer", "Printer"), ({"mac": "52:54:00:00:00:01", "private": True, "ports": [22]}, "vm", "Virtual machine"),
    ({"private": True}, "phone", "Phone or tablet"), ({}, "unknown", "Not recognised"), ({"ports": [62078], "maker": "Apple, Inc."}, "phone", "Apple phone or tablet"),
    ({"web": {"title": "Home Assistant"}, "ports": [8123]}, "hub", "Home Assistant"), ({"wsd": {"onvif": True, "types": ""}}, "camera", "Camera"),
    ({"services": [service("_smb._tcp"), service("_ipp._tcp", ty="Label Maker"), service("_workstation._tcp")], "ports": [445, 3389]}, "computer", "Computer"),
    ({"maker": "Shenzhen Example Technology Co.,Ltd", "ports": [22, 3389]}, "computer", "Example computer"),
])
def test_what_a_device_probably_is(facts, kind, what):
    got = identify.guess(facts)
    assert (got["kind"], got["what"]) == (kind, what) and got["why"]


def test_names_a_device_would_rather_not_have():
    assert identify.best_name({"host": "none-7"}) == "" and identify.best_name({"host": "android-2", "dns": "hall.lan"}) == "hall"
    shares = {"services": [service("_ipp._tcp", "Shared Printer")], "host": "desk"}
    assert identify.best_name(shares, "computer") == "desk" and identify.best_name(shares, "printer") == "Shared Printer"


def test_only_a_likely_maker_is_asked(monkeypatch):
    asked = []
    pages = {"/shelly": {"mac": "x", "type": "SHSW-1", "fw": "2023/v1.14.0-gcb84623", "auth": False}, "/status": {"relays": [{"ison": True}], "meters": [{"power": 12.5}]},
             "/cm?cmnd=Status%200": {"Status": {"DeviceName": "Fan"}, "StatusFWR": {"Version": "14.1.0(tasmota)"}, "StatusSTS": {"POWER": "ON"}},
             "/json/info": {"ver": "0.15", "name": "Shelf", "leds": {"count": 60}}, "/json/state": {"on": False, "bri": 128}}

    async def get(ip, port, path="/", **more):
        asked.append(path)
        return fetch.Reply(200 if path in pages else 404, {}, json.dumps(pages.get(path)).encode())
    monkeypatch.setattr(fetch, "get", get)
    ask = lambda **facts: asyncio.run(identify.ask_maker("192.0.2.9", {"ports": [80], **facts}))  # noqa: E731
    assert ask(maker="Example Corp") == {} and asked == []
    shelly = ask(host="shelly1-aa")
    assert shelly["version"] == "1.14.0" and ["Relay", "On"] in shelly["live"] and ["Power", "12.5 W"] in shelly["live"]
    assert ask(web={"title": "Tasmota"})["name"] == "Fan" and ask(services=[service("_wled._tcp")])["live"][:2] == [["Light", "Off"], ["Brightness", "50 %"]]
    pages["/shelly"]["auth"] = True
    asked.clear()
    assert ["State", "Behind a password"] in ask(host="shelly1-aa")["live"] and asked == ["/shelly"]
    pages["/json/info"] = [1]
    assert ask(web={"title": "WLED"}) == {}


# Talking to a server ------------------------------------------------------------------------------


async def serve(reply):
    async def one(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        writer.write(reply)
        await writer.drain()
        writer.close()
    s = await asyncio.start_server(one, "127.0.0.1", 0)
    return s, s.sockets[0].getsockname()[1]


def fetched(reply, **more):
    async def go():
        s, port = await serve(reply)
        async with s:
            return await fetch.get("127.0.0.1", port, timeout=2, **more)
    return asyncio.run(go())


def test_the_small_http_client():
    assert fetched(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n4\r\nWiki\r\n5\r\npedia\r\n0\r\n\r\n").text() == "Wikipedia"
    assert len(fetched(b"HTTP/1.1 200 OK\r\n\r\n" + b"x" * 5000, limit=100).body) == 100
    assert len(fetched(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nfff\r\n" + b"x" * 4095 + b"\r\n0\r\n\r\n", limit=100).body) == 100
    assert fetched(b"HTTP/1.1 302 Found\r\nLocation: http://198.51.100.1/\r\n\r\n").status == 302       # not followed
    for bad in (b"SSH-2.0-x\r\n", b"", b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\n"):
        with pytest.raises(fetch.FetchError):
            fetched(bad)
    with pytest.raises(fetch.FetchError):
        asyncio.run(fetch.get("127.0.0.1", 1, "/a b"))


def test_a_public_service_that_points_inside_is_left_alone(monkeypatch):
    async def go(address):
        async def info(*a, **k):
            return [(2, 1, 6, "", (address, 443))]
        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", info)
        return await fetch.public_address("rdap.example")
    assert asyncio.run(go("1.1.1.1")) == "1.1.1.1"
    for inside in ("192.168.1.1", "127.0.0.1", "169.254.169.254", "100.64.0.1"):
        with pytest.raises(fetch.FetchError):
            asyncio.run(go(inside))


class Udp(asyncio.DatagramProtocol):
    def __init__(self, replies):
        self.replies = replies

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        for r in self.replies(data):
            self.transport.sendto(r, addr)


async def udp(replies):
    transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(lambda: Udp(replies), local_addr=("127.0.0.1", 0))
    return transport, transport.get_extra_info("sockname")[1]


def test_an_answer_must_be_to_the_question():
    def replies(q):
        a = b"\x81\x80\0\0\0\1\0\0\0\0" + dns.pack_name("a.example") + struct.pack("!HHIH", 1, 1, 60, 4)
        return [b"junk", bytes([q[0] ^ 1, q[1]]) + a + bytes([198, 51, 100, 66]), q[:2] + a + bytes([192, 0, 2, 8])]

    async def go():
        t, port = await udp(replies)
        good = await dns.ask("127.0.0.1", "a.example", 1, 1.0, port=port)
        t.close()
        with pytest.raises(dns.DnsError):
            await dns.ask("127.0.0.1", "a.example", 1, 0.1, tries=1, port=port)
        return dns.values(good, 1)
    assert asyncio.run(go()) == ["192.0.2.8"]


def test_the_clock_is_compared_with_a_time_server():
    def server(ahead, echo=True):
        def replies(q):
            now = time.time() + ahead
            stamp = struct.pack("!II", int(now) + check.NTP_EPOCH, int(now % 1 * 2**32))
            return [b"\x24\x02" + b"\0" * 22 + (q[40:48] if echo else b"\0" * 8) + stamp + stamp]
        return replies

    async def go(replies):
        t, port = await udp(replies)
        try:
            return await check.ntp("127.0.0.1", "", 0.3, port)
        finally:
            t.close()
    assert asyncio.run(go(server(-30))) == pytest.approx(30, abs=0.2) and asyncio.run(go(server(30))) == pytest.approx(-30, abs=0.2)
    assert asyncio.run(go(server(0, echo=False))) is None
    assert check.http_offset("nonsense") is None and check.http_offset("Wed, 01 Jan 2098 00:00:00 GMT") < 0


# The check, step after step ---------------------------------------------------------------------------


class World:
    """A network to check, with faults to switch on."""

    def __init__(self, monkeypatch):
        monkeypatch.setattr(check, "COUNT_FOR", 0.01)
        monkeypatch.setattr(check, "ADDRESS_WAIT", 0.0)
        self.up, self.addr, self.gateway, self.dns, self.net, self.portal = True, dict(ADDR), True, True, True, "open"
        async def nothing(*a, **k): return {}
        async def lease(*a): return {"method": "dhcp", "ntp": []}
        async def ping(ip, *a, **k): return icmp.summary([1.0] * 3 if (self.gateway if ip == ROUTER else self.net) else [None] * 3)
        async def ask_dns(server, dev): return {"server": server, "ms": 9.0 if self.dns else None, "error": "" if self.dns else "The server did not answer", "lies": ""}
        async def tcp(*a, **k): return 12.0 if self.net else None
        async def portal(servers, dev): return {"state": self.portal if servers and self.net else "blocked", "url": "", "date": ""}
        async def clock(*a, **k): return 0.01
        async def ask(*a, **k): return {"answers": [{"type": 1, "value": "203.0.113.5"}]}
        link = lambda name: {"iface": name, "present": True, "up": self.up, "speed": 1000, "duplex": "full", "mtu": 1500, "mac": OWN_MAC, "wifi": False}
        for where, name, value in ((system, "modes", nothing), (system, "lease", lease), (system, "link", link), (system, "address", lambda n: self.addr),
                                   (system, "counters", lambda n: dict.fromkeys(("multicast", *system.ERRORS), 0)), (system, "resolvers", lambda: [ROUTER]),
                                   (system, "neighbours", lambda n: {}), (icmp, "ping", ping), (check, "ask_dns", ask_dns), (check, "tcp_time", tcp),
                                   (check, "portal", portal), (check, "ntp", clock), (dns, "ask", ask)):
            monkeypatch.setattr(where, name, value)


def run_check(client):
    t = client.app.state.tester
    t.watcher.look = lambda: None
    client.portal.call(t.checker.start)
    for _ in range(300):
        got = client.get("/api/state").json()["check"]
        if not got["running"]:
            return got
        time.sleep(0.02)
    raise AssertionError("the check did not end")


def test_a_good_network_and_then_a_dead_one(client, monkeypatch):
    w = World(monkeypatch)
    got = run_check(client)
    assert got["tone"] == "ok" and [s["state"] for s in got["steps"]] == ["ok"] * 6 and got["says"] == "This network works."
    w.up = False
    got = run_check(client)
    assert got["step"] == "link" and [s["state"] for s in got["steps"]] == ["bad"] + ["skip"] * 5 and "no link" in got["steps"][3]["says"]
    assert any("Cable and Link got worse" in c["says"] for c in got["changes"])
    assert [c["tone"] for c in client.get("/api/checks").json()["items"]] == ["bad", "ok"]
    text = client.get(f"/api/checks/{got['id']}/report").text
    assert "[WRONG] Cable and Link" in text and "Since the check before" in text
    assert client.get("/api/checks/999").status_code == 404


def test_each_fault_is_named_where_it_is(client, monkeypatch):
    w = World(monkeypatch)
    w.net = False
    got = run_check(client)
    assert got["step"] == "internet" and got["steps"][-1]["state"] == "skip"
    w.net, w.portal = True, "portal"
    assert run_check(client)["says"].startswith("This network wants a sign-in")
    w.portal, w.dns = "open", False
    assert run_check(client)["step"] == "dns"
    w.dns, w.gateway = True, False
    assert run_check(client)["step"] == "gateway"
    summary = client.get("/api/summary").json()
    assert summary["alerts"][0]["tone"] == "bad" and summary["text"].startswith("Router fault")
    w.addr = {**ADDR, "ip": "", "gateway": "", "subnet": ""}
    assert run_check(client)["step"] == "address"


def test_errors_are_counted_from_the_plug_in(store, tmp_path, monkeypatch):
    counts = {"rx_crc_errors": 100, "rx_frame_errors": 0, "rx_errors": 100, "tx_errors": 0, "collisions": 0, "tx_carrier_errors": 0}
    monkeypatch.setattr(system, "counters", lambda n: dict(counts))
    monkeypatch.setattr(system, "boot_id", lambda: "boot")

    def watcher():
        w = watch.Watcher(store, None, None, tmp_path)
        w.iface, w.link = "eth0", {"present": True, "changes": 3}
        return w
    w = watcher()
    w._baseline(fresh=True)
    counts.update(rx_crc_errors=104, rx_errors=105)
    assert w.errors()[0]["damaged frames"] == 4 and w.errors()[0]["receive errors"] == 1
    again = watcher()
    again._baseline(fresh=False)                       # the tool was restarted, the cable was not touched
    assert again.errors()[0]["damaged frames"] == 4
    again.link["changes"] = 5
    again._baseline(fresh=False)
    assert again.errors()[0]["damaged frames"] == 0


def test_old_checks_are_let_go(store):
    for i in range(KEEP_CHECKS + 5):
        store.add_check("n", {"t": i, "tone": "ok", "says": "x"})
    assert len(store.checks()) == KEEP_CHECKS and store.checks()[-1]["t"] == 5


# The pages' requests -------------------------------------------------------------------------------------


def test_the_page_and_the_door(client):
    desk, panel = client.get("/").text, client.get("/panel").text
    assert "touch.js" in panel and "data-dt-desk" not in panel and "data-dt-desk" in desk and "touch/desk.css" in desk
    assert client.get("/healthz").json()["ok"] and client.get("/api/state").json()["address"] == OWN
    assert client.post("/api/check", json={"op": "start"}, headers={"origin": "http://elsewhere.example"}).status_code == 403
    for path, body in (("/api/check", {"op": "x"}), ("/api/devices/sweep", {"range": "8.8.8.8"}), ("/api/devices/sweep", {"range": 5}),
                       ("/api/ping", {"targets": []}), ("/api/ping", {"targets": ["-f"]}), ("/api/ping", {"targets": ["gateway"], "gap": 0.001}),
                       ("/api/path", {"host": "$(id)"}), ("/api/internet", {"size": "all"}), ("/api/internet", {"size": []}),
                       ("/api/lookup/dns", {"name": "a b"}), ("/api/lookup/port", {"host": "example.com", "port": 70000}),
                       ("/api/lookup/port", {"host": "127.0.0.1", "port": 22}), ("/api/lookup/tls", {"host": "::1"}), ("/api/settings", {"iface": "../x"}),
                       ("/api/settings", {"watch": "yes"})):
        r = client.post(path, json=body)
        assert r.status_code == 400 and r.json()["detail"], path
    assert client.post("/api/lookup/shell", json={}).status_code == 404
    assert client.get("/api/qr", params={"text": "javascript:1"}).status_code == 400
    assert client.get("/api/qr", params={"text": "http://192.0.2.1/"}).text.startswith("<svg")


def test_a_device_can_be_named_and_forgotten(client):
    d = client.app.state.tester.devices
    d.arp("192.0.2.9", "02:00:00:00:00:09")
    key = {"key": "02:00:00:00:00:09"}
    assert client.post("/api/device", json={**key, "op": "edit", "name": " Label  Printer ", "note": "by the door"}).json()["ok"]
    got = client.get("/api/devices").json()
    assert [i["title"] for i in got["items"]] == ["This Tester", "Label Printer"] and "items" not in client.get("/api/devices", params={"rev": got["rev"]}).json()
    assert client.get("/api/device", params=key).json()["note"] == "by the door"
    assert client.post("/api/device", json={**key, "op": "edit", "name": "x" * 61}).status_code == 400
    assert client.post("/api/device", json={**key, "op": "forget"}).json()["ok"]
    assert client.get("/api/device", params=key).status_code == 404


def test_waking_and_announcing_need_writes_and_a_yes(client, etc, monkeypatch):
    t, sent, woke = client.app.state.tester, [], []
    monkeypatch.setattr(devices, "wake", lambda *a: woke.append(a))
    t.ear.ok, t.ear.mac, t.ear.send = True, b"\2\0\0\0\0\5", lambda frame: sent.append(frame) or True
    t.devices.arp("192.0.2.9", "02:00:00:00:00:09")
    t.devices.arp("192.0.2.10", "02:00:00:00:00:10")
    wake, announce = {"key": "02:00:00:00:00:09", "op": "wake"}, {"op": "announce"}
    assert client.post("/api/device", json=wake).status_code == client.post("/api/port", json=announce).status_code == 403
    (etc / "network.allow-writes").write_text("{}")
    asked = client.post("/api/device", json=wake).json()
    assert "Wake" in asked["says"] and not woke
    assert "confirm" in client.post("/api/device", json={**wake, "key": "02:00:00:00:00:10", "confirm": asked["confirm"]}).json()   # for that one only
    asked = client.post("/api/device", json=wake).json()
    assert client.post("/api/device", json={**wake, "confirm": asked["confirm"]}).json()["ok"] and woke == [("02:00:00:00:00:09", OWN, "192.0.2.0/24")]
    assert "confirm" in client.post("/api/device", json={**wake, "confirm": asked["confirm"]}).json() and len(woke) == 1            # and once
    asked = client.post("/api/port", json=announce).json()
    assert not sent and client.post("/api/port", json={**announce, "confirm": asked["confirm"]}).json()["ok"] and len(sent) == 3


def test_the_port_light_leaves_the_link_alone_and_stops(client):
    t, sent = client.app.state.tester, []
    assert client.post("/api/port", json={"op": "blink", "on": True}).status_code == 409          # nothing to blink with
    t.ear.ok, t.ear.mac, t.ear.send = True, b"\2\0\0\0\0\5", lambda frame: sent.append(frame) or True
    assert client.post("/api/port", json={"op": "blink", "on": True}).json()["ok"] and client.get("/api/port").json()["blinking"]
    time.sleep(0.1)
    assert client.post("/api/port", json={"op": "blink", "on": False}).json()["ok"] and not client.get("/api/port").json()["blinking"]
    assert 1 <= len(sent) < 20 and {f[:6].hex() for f in sent} == {"0180c200000e"}


def test_what_the_tile_says(client):
    t = client.app.state.tester
    assert client.get("/api/summary").json() == {"text": "1 Gb/s", "tone": "", "badge": "", "alerts": []}
    t.devices.here.first_time = False
    t.devices.arp("192.0.2.9", "02:00:00:00:00:09")
    assert client.get("/api/summary").json()["badge"] == "1" and client.get("/api/summary").json()["alerts"] == []
    client.post("/api/settings", json={"watch": True, "network_name": "Workshop"})
    assert client.get("/api/summary").json()["alerts"][0]["title"] == "1 new device on this network"
    assert client.get("/api/state").json()["network_name"] == "Workshop"
    t.watcher.link = {"up": False}
    assert client.get("/api/summary").json()["text"] == "No cable"


def test_one_speed_test_at_a_time(client, monkeypatch):
    t = client.app.state.tester
    monkeypatch.setattr(t.internet, "busy", lambda: True)
    assert client.post("/api/internet", json={"size": "quick"}).status_code == 409
    assert "spoil" in client.post("/api/check", json={"op": "start"}).json()["detail"]
