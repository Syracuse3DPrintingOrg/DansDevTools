"""AutoTest, test ports, performance, switches and captures, without a network. The kernel's part is tests/kernel."""
import asyncio
import json
import re
import socket
import stat
import struct
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import demo
from network_tester import autotest, capture, infra, lab, lookups, perf, snmp, wire, worker
from network_tester.app import create_app
from network_tester.peer import Host, PeerError
from network_tester.root import helper


@pytest.fixture
def etc(tmp_path, monkeypatch):
    d = tmp_path / "etc"
    d.mkdir()
    monkeypatch.setenv("DDT_ETC", str(d))
    return d


@pytest.fixture
def client(tmp_path, etc, monkeypatch):
    monkeypatch.setattr(perf, "trial", perf.trial)
    monkeypatch.setattr(perf, "is_direct", perf.is_direct)
    monkeypatch.setattr(lab, "helper", lab.helper)
    with TestClient(demo.make(tmp_path / "state")) as c:
        c.pro = c.app.state.tester.pro
        yield c


# Profiles ------------------------------------------------------------------------------------------------


def test_a_profile_is_checked_and_fills_in_what_is_missing():
    p = autotest.clean({"name": " Office  socket ", "targets": [{"kind": "http", "host": "example.com"}], "nonsense": 1})
    assert p["name"] == "Office socket" and p["speed"] == 1000 and p["targets"][0]["host"] == "http://example.com" and "nonsense" not in p
    for bad in ({}, {"name": "x", "speed": 7}, {"name": "x", "vlan": 5000}, {"name": "x", "address": "static"}, {"name": "x", "eap": "LEAP"}, {"name": "x", "targets": [{"kind": "tcp", "host": "a"}]},
                {"name": "x", "targets": [{"kind": "ping", "host": "-f"}]}, {"name": "x", "targets": [{"kind": "http", "host": "file:///etc/passwd"}]}, {"name": "x", "dns": ["x"]}, {"name": "x", "vlan": True}, {"name": "x" * 41}, []):
        with pytest.raises(autotest.BadProfile):
            autotest.clean(bad)


def near(**more) -> dict:
    return {"name": "Rack 1", "port": "gi1/0/7", "port_label": "", "chassis": "", "address": "192.0.2.2", "model": "", "about": "", "vlan": 10, "voice_vlan": None, "protocol": "LLDP", "does": ["Switch"], "poe": None, **more}


def test_the_wrong_switch_port_fails_and_the_right_one_passes():
    p = autotest.clean({"name": "x", "switch": "rack 1", "port": "GI1/0/7"})
    assert autotest.judge_switch([near()], p, 5)["state"] == "ok"
    assert autotest.judge_switch([near(port="gi1/0/8")], p, 5)["state"] == "bad"
    assert autotest.judge_switch([], p, 60)["state"] == "warn" and autotest.judge_switch([], autotest.clean({"name": "x"}), 60) is None


def test_poe_is_judged_by_what_the_switch_says_and_says_so():
    poe = {"class": 3, "watts": None, "on": False, "source": "LLDP"}
    assert autotest.judge_poe([near(poe=poe)], 3)["state"] == "ok" and "nothing was drawn" in autotest.judge_poe([near(poe=poe)], 3)["says"]
    assert autotest.judge_poe([near(poe=poe)], 4)["state"] == "bad" and autotest.judge_poe([near()], 3)["state"] == "warn"


def test_profiles_and_results_through_the_api(client):
    got = client.get("/api/autotest").json()
    assert [p["name"] for p in got["profiles"]] == ["Standard", "Office"] and got["ports"][0]["id"] == "own"
    assert client.post("/api/autotest", json={"op": "save", "was": "", "profile": {"name": "office"}}).status_code == 400
    assert client.post("/api/autotest", json={"op": "save", "was": "Office", "profile": {"name": "Offices"}}).json()["name"] == "Offices"
    assert [p["name"] for p in client.get("/api/autotest").json()["profiles"]] == ["Standard", "Offices"]
    rows = client.get("/api/tests").json()["items"]
    assert len(rows) == 3 and "AutoTest" in client.get(f"/api/tests/{rows[0]['id']}/report").text
    assert client.get("/api/tests.csv").text.splitlines()[0].startswith("Time,Jack,Profile,Result")
    perf_id = client.get("/api/tests?kind=perf").json()["items"][0]["id"]
    assert "1518 bytes" in client.get(f"/api/tests/{perf_id}/report").text and client.get("/api/tests.csv?kind=perf").status_code == 200


def test_the_password_for_a_port_is_never_kept(client, tmp_path):
    client.pro.lab.ports["a"] = demo.Port(["a"])
    client.post("/api/autotest", json={"op": "start", "port": "a", "profile": "Office", "password": "very-secret-word"})
    client.get("/api/autotest")
    for path in (tmp_path / "state").rglob("*"):
        assert path.is_dir() or b"very-secret-word" not in path.read_bytes()


# Test ports ------------------------------------------------------------------------------------------------


def test_only_a_usb_adapter_nobody_uses_is_taken(tmp_path, monkeypatch):
    net = tmp_path / "net"
    for name, where in (("eth0", "platform/fd580000.ethernet"), ("eth1", "pci0/usb2/2-1/2-1:1.0"), ("wlan1", "pci0/usb1/1-1/1-1:1.0")):
        dev = tmp_path / "devices" / where
        dev.mkdir(parents=True)
        (net / name).mkdir(parents=True)
        (net / name / "device").symlink_to(dev)
        (net / name / "type").write_text("1")
    (tmp_path / "devices/pci0/usb2/2-1/idVendor").write_text("0bda")
    (tmp_path / "devices/pci0/usb1/1-1/idVendor").write_text("0bda")
    (net / "wlan1" / "phy80211").mkdir()
    monkeypatch.setattr(helper, "SYS", net)
    monkeypatch.setattr(helper, "talking", lambda n: False)
    ways = ["eth0"]
    monkeypatch.setattr(helper, "default_ports", lambda: ways)
    assert helper.why_not("eth1") == "" and "built in" in helper.why_not("eth0") and "Only Ethernet" in helper.why_not("wlan1")
    assert "not here" in helper.why_not("eth9") and "not here" in helper.why_not("../eth1")
    ways[:] = ["eth1"]
    assert "reached through" in helper.why_not("eth1")
    ways[:] = ["eth0", "eth1"]
    assert helper.why_not("eth1") == ""
    monkeypatch.setattr(helper, "talking", lambda n: True)
    assert "connected" in helper.why_not("eth1")


def test_the_way_out_is_read_from_the_routes(tmp_path):
    t = tmp_path / "route"
    t.write_text("Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT\neth1 00000000 010200C0 0003 0 0 200 00000000 0 0 0\neth0 00000000 010200C0 0003 0 0 100 00000000 0 0 0\neth0 000200C0 00000000 0001 0 0 100 00FFFFFF 0 0 0\n")
    assert helper.default_ports(str(t)) == ["eth0", "eth1"]


def test_the_helper_service_has_what_the_helper_needs():
    deploy = Path(__file__).parent.parent / "deploy"
    unit, page = (deploy / "network-helper.service").read_text(), (deploy / "network.service").read_text()
    caps = set(re.search(r"CapabilityBoundingSet=(.*)", unit)[1].split())
    assert caps == {f"CAP_{c}" for c in "SYS_ADMIN NET_ADMIN NET_RAW SETUID SETGID SETPCAP CHOWN KILL".split()}
    assert "CapabilityBoundingSet=CAP_NET_RAW\n" in page and "network-helper.service" in page and "ProtectKernelTunables" not in re.sub(r"#.*", "", unit)


def test_cable_test_answers():
    good = "Cable test started for device eth1.\nCable test completed for device eth1.\n" + "".join(f"Pair {p} code OK\n" for p in "ABCD")
    assert worker.read_cable(good)["tone"] == "ok"
    bad = worker.read_cable("Pair A code OK\nPair B code Open Circuit\nPair B, fault length: 14.40m\n")
    assert bad["tone"] == "bad" and bad["pairs"][1]["metres"] == 14.4 and "14.4 m" in bad["says"]
    assert worker.read_cable("netlink error: Operation not supported")["can"] is False


def test_ports_through_the_api_and_what_needs_writes(client, etc):
    post = lambda **b: client.post("/api/lab", json=b)  # noqa: E731
    a = post(op="take", ports=["enx020000000011"]).json()["id"]
    got = post(op="join", id=a, vlan=0).json()
    assert got["step"]["state"] == "ok" and got["address"]["ip"] == "192.0.2.77"
    assert post(op="tune", id=a, speed=100).status_code == 200 and post(op="tune", id=a, mac="02:00:00:00:00:77").status_code == 403
    (etc / "network.allow-writes").write_text("")
    ask = post(op="tune", id=a, mac="02:00:00:00:00:77").json()
    assert ask["confirm"] and "confirm" not in post(op="tune", id=a, mac="02:00:00:00:00:77", confirm=ask["confirm"]).json()
    assert post(op="give", id=a).status_code == 200 and post(op="cable", id=a).status_code == 409


# Performance -------------------------------------------------------------------------------------------------


def test_only_a_small_stream_goes_through_a_network_without_asking(client, etc, monkeypatch):
    p = client.pro
    for n in "ab":
        p.lab.ports[n] = demo.Port([n])
    body = {"op": "start", "a": "a", "b": "b", "kind": "service", "rate": 50, "seconds": 5}
    monkeypatch.setattr(perf, "is_direct", lambda a, b: asyncio.sleep(0, False))
    assert client.post("/api/perf", json=body).status_code == 403
    assert client.post("/api/perf", json={**body, "kind": "cable", "seconds": 10}).status_code == 403
    (etc / "network.allow-writes").write_text("")
    assert client.post("/api/perf", json=body).json()["confirm"]
    (etc / "network.allow-writes").unlink()
    assert client.post("/api/perf", json={**body, "rate": 5}).json() == {"ok": True, "direct": False}
    client.post("/api/perf", json={"op": "stop"})
    monkeypatch.setattr(perf, "is_direct", lambda a, b: asyncio.sleep(0, True))
    for _ in range(20):
        if not p.perf.busy():
            break
        client.get("/api/perf")
    assert client.post("/api/perf", json={**body, "kind": "capacity", "sizes": [64], "seconds": 2}).json()["direct"] is True


def way(sent: int, lost: int, own: int = 0, ms: float = 1.0, jitter: float = 0.1, mbits: float = 100.0) -> dict:
    return {**demo.way(sent - lost, lost), "own": own, "ms": {"min": ms, "avg": ms, "max": ms}, "jitter": jitter, "mbits": mbits, "sent_mbits": mbits}


def test_what_the_tester_dropped_itself_is_not_the_networks_fault():
    v = {"got": 90, "late": 0, "doubled": 0, "damaged": 0, "gaps": 1, "longest": 10, "jitter": 0.1, "ms": None}
    assert perf.settle(100, {"streams": {"3": v}, "own": 10}, 3)["lost"] == 0 and perf.settle(100, {"streams": {"3": v}, "own": 4}, 3)["lost"] == 6
    assert perf.settle(100, {"streams": {}, "own": 0}, 3)["loss"] == 100


def test_two_clocks_do_not_make_a_negative_delay():
    ms = lambda low, avg, top: {**way(100, 0), "ms": {"min": low, "avg": avg, "p99": avg, "max": top}}  # noqa: E731
    up, down = ms(-7.979, -7.892, 16.7), ms(8.113, 8.156, 31.9)
    assert perf.one_clock(up, down) == "split" and up["ms"]["min"] == down["ms"]["min"] == pytest.approx(0.067) and 0 < up["ms"]["avg"] < 1
    up = ms(-7.9, -7.8, 1)
    assert perf.one_clock(up, None) == "none" and up["ms"] is None
    assert perf.service_says({"up": up, "down": None}, perf.options({"kind": "service"}))["tone"] == "ok"


def test_service_limits():
    o = perf.options({"kind": "service", "rate": 100})
    assert o["loss"] == 0.3 and o["delay"] == 100 and o["jitter"] == 20
    assert perf.service_says({"up": way(1000, 0), "down": None}, o)["tone"] == "ok"
    for w in (way(1000, 10), way(1000, 0, ms=150), way(1000, 0, jitter=30)):
        assert perf.service_says({"up": w, "down": None}, o)["tone"] == "bad"
    assert perf.service_says({"up": way(1000, 0, mbits=60), "down": None}, o)["tone"] == "warn"


def test_a_clean_cable_says_how_sure_it_is():
    got = perf.cable_says({"up": way(5_000_000, 0), "down": None}, 0, 1000, 60)
    assert got["tone"] == "ok" and "20.2 billion" in got["says"]
    assert perf.cable_says({"up": way(5_000_000, 2), "down": None}, 0, 1000, 60)["tone"] == "warn"
    assert perf.cable_says({"up": way(5_000_000, 200), "down": None}, 0, 1000, 60)["tone"] == "bad"


def test_the_search_finds_what_gets_through(monkeypatch):
    async def line(a, b, frame, mbits, seconds, both, tos=0, beat=None):
        lost = 0 if mbits <= 400 else 50
        return {"up": {**way(1000, lost, mbits=min(mbits, 400)), "sent_mbits": mbits}, "down": None}
    monkeypatch.setattr(perf, "trial", line)

    async def go():
        p, end = perf.Performance(), perf.End(None, "", 1000, "x")
        p.start(end, end, perf.options({"kind": "capacity", "sizes": [1518], "seconds": 2}))
        await p.task
        return p.now
    r = asyncio.run(go())
    assert 385 < r["rows"][0]["mbits"] <= 400 and r["tone"] == "warn"


def test_the_other_end_serves_only_when_told_to_and_only_who_asks():
    async def go():
        h, sent = Host(), []

        async def start(way_, o):
            sent.append((way_, o))
            return {"id": 1}
        h.streams.start = start
        tx = {"op": "start", "way": "tx", "frame": 512, "port": 5000, "stream": 1, "pps": 100.0, "seconds": 5, "tos": 0, "to": "203.0.113.9"}
        with pytest.raises(PeerError):
            await h.do("10.0.0.5", 1000, tx)
        await h.turn(True)
        await h.do("10.0.0.5", 1000, tx)
        assert sent == [("tx", {"frame": 512, "port": 5000, "stream": 1, "pps": 100.0, "seconds": 5, "tos": 0, "to": "10.0.0.5"})]
        for who, body in (("8.8.8.8", tx), ("10.0.0.5", {**tx, "port": 53}), ("10.0.0.5", {**tx, "frame": True}), ("10.0.0.5", {"op": "x"}), ("testclient", tx)):
            with pytest.raises(PeerError):
                await h.do(who, 1000, body)
    asyncio.run(go())


# SNMP ------------------------------------------------------------------------------------------------------------


def test_ber_both_ways_and_damaged_answers():
    for n in (0, 127, 128, -1, 65535, 1 << 40):
        assert snmp.value(*snmp.take(snmp.integer(n))[:2]) == n
    for o in ("1.3.6.1.2.1.1.5.0", "1.0.8802.1.1.2", "2.999.3"):
        assert snmp.value(*snmp.take(snmp.oid(o))[:2]) == o
    for bad in (b"", b"\x30", b"\x30\x05\x01", b"\x30\x89\x01", b"\x30\x80"):
        with pytest.raises(ValueError):
            snmp.take(bad)


def test_the_key_from_the_standards_example():
    engine = bytes.fromhex("000000000000000000000002")                          # RFC 3414, A.3
    assert snmp.key_of("maplesyrup", engine, "MD5").hex() == "526f5eed9fcce26f8964c2930787d82b"
    assert snmp.key_of("maplesyrup", engine, "SHA").hex() == "6695febc9288e36282235fc7151f128497b38f3f"


def agent(tree: dict[str, bytes], loops: bool = False):
    """A tiny version 2c switch on loopback."""
    key = lambda o: tuple(map(int, o.split(".")))  # noqa: E731
    names = sorted(tree, key=key)

    class Agent(asyncio.DatagramProtocol):
        def connection_made(self, t):
            self.t = t

        def datagram_received(self, data, who):
            version, community, (kind, body) = snmp.parts(snmp.take(data)[1])[:3]
            p = snmp.parts(body)
            asked = [snmp.oid_text(snmp.parts(b)[0][1]) for _, b in snmp.parts(p[3][1])]
            if community[1] != b"example":
                return
            if kind == snmp.GET:
                binds = [(o, tree.get(o, b"\x80\x00")) for o in asked]
            else:
                after = names if loops else [n for n in names if key(n) > key(asked[0])]
                binds = [(n, tree[n]) for n in after[:25]] or [(asked[0], b"\x82\x00")]
            self.t.sendto(snmp.tlv(0x30, snmp.integer(1) + snmp.tlv(4, community[1]) + snmp.tlv(snmp.RESPONSE, snmp.tlv(2, p[0][1]) + snmp.integer(0) + snmp.integer(0) + snmp.tlv(0x30, b"".join(snmp.tlv(0x30, snmp.oid(o) + v) for o, v in binds)))), who)
    return Agent


def tree() -> dict[str, bytes]:
    s, i = lambda t: snmp.tlv(4, t.encode() if isinstance(t, str) else t), snmp.integer
    t = {"1.3.6.1.2.1.1.1.0": s("Example switch"), "1.3.6.1.2.1.1.3.0": snmp.integer(360000, 0x43), "1.3.6.1.2.1.1.5.0": s("Rack 1"), "1.3.6.1.2.1.1.7.0": i(2)}
    for n in (1, 2):
        for c, v in ((2, s(f"gi{n}")), (3, i(6)), (4, i(1500)), (5, snmp.integer(1000000000, 0x42)), (6, s(bytes((2, 0, 0, 0, 0, n)))), (7, i(1)), (8, i(1 if n == 1 else 2)), (10, snmp.integer(5, 0x41)), (16, snmp.integer(5, 0x41))):
            t[f"{infra.IF}.{c}.{n}"] = v
    t[f"{infra.BRIDGE_PORT}.1"] = i(1)
    t[f"{infra.QFDB}.2.10.2.0.0.0.0.170"], t[f"{infra.QFDB}.3.10.2.0.0.0.0.170"] = i(1), i(3)
    t[f"{infra.LLDP_LOCAL}.2.1"], t[f"{infra.LLDP_LOCAL}.3.1"] = i(5), s("gi1")
    t[f"{infra.LLDP_FAR}.9.0.1.1"], t[f"{infra.LLDP_FAR}.7.0.1.1"] = s("Workshop"), s("gi8")
    return t


async def with_agent(made, use):
    loop = asyncio.get_running_loop()
    t, _ = await loop.create_datagram_endpoint(made, local_addr=("127.0.0.1", 0))
    try:
        return await use(t.get_extra_info("sockname")[1])
    finally:
        t.close()


def test_a_switch_is_read_whole():
    login = {"version": "2c", "community": "example"}
    d = asyncio.run(with_agent(agent(tree()), lambda port: infra.read("127.0.0.1", login, {"02:00:00:00:00:aa": "Printer"}, gap=0.6, port=port)))
    p = d["ports"][0]
    assert d["name"] == "Rack 1" and d["kind"] == "Switch" and [x["up"] for x in d["ports"]] == [True, False] and p["speed"] == 1000
    assert p["devices"] == [{"mac": "02:00:00:00:00:aa", "vlan": 10, "ip": "", "name": "Printer", "maker": ""}] and p["neighbours"][0]["name"] == "Workshop"
    json.dumps(d)


def test_a_device_that_goes_in_circles_does_not_hold_the_tool():
    async def use(port):
        async with snmp.Client("127.0.0.1", {"version": "2c", "community": "example"}, port, 0.3, 1) as c:
            return await asyncio.wait_for(c.walk("1.3.6.1.2.1.2.2.1"), 5)
    asyncio.run(with_agent(agent(tree(), loops=True), use))


def test_a_wrong_community_is_a_sentence():
    async def use(port):
        with pytest.raises(snmp.NoAnswer, match="community"):
            async with snmp.Client("127.0.0.1", {"version": "2c", "community": "x"}, port, 0.1, 1) as c:
                await c.get("1.3.6.1.2.1.1.5.0")
    asyncio.run(with_agent(agent(tree()), use))


def test_counters_that_went_round():
    base = {k: 0 for k in infra.KEYS}
    got = infra.rates({1: {**base, "in": (1 << 32) - 100, "out": 500, "wide": False}}, {1: {**base, "in": 900, "out": 100, "wide": False}}, 1.0)
    assert got[1]["in"] == 1000 and got[1]["out"] == 0


def test_where_a_device_hangs_and_the_way_between_two():
    d = [demo.switch("192.0.2.2", "Rack 1", ("Workshop", "gi1/0/1", "192.0.2.3"), 8, 2), demo.switch("192.0.2.3", "Workshop", ("Rack 1", "gi1/0/1", "192.0.2.2"), 8, 6)]
    a, b = "02:00:00:02:01:05", "02:00:00:06:01:07"
    d[1]["ports"][0]["devices"] = [{"mac": a, "vlan": 10, "ip": "", "name": "", "maker": ""}, {"mac": "02:00:00:00:00:01", "vlan": 10, "ip": "", "name": "", "maker": ""}]
    assert [(w["switch"], w["direct"]) for w in infra.where(d, a)] == [("Rack 1", True), ("Workshop", False)]
    assert [(h["name"], h["in"], h["out"]) for h in infra.path(d, a, b)] == [("Rack 1", "gi1/0/5", "gi1/0/1"), ("Workshop", "gi1/0/1", "gi1/0/7")]
    g = infra.graph(d)
    assert len(g["nodes"]) == 2 and len(g["links"]) == 1 and infra.path(d, a, "02:00:00:00:00:ff") is None


def test_logins_are_kept_shut_and_never_shown(client, tmp_path):
    r = client.post("/api/switches", json={"op": "login", "name": "Core", "version": "3", "user": "reader", "auth": "SHA-256", "auth_password": "hidden-one", "privacy": "AES", "privacy_password": "hidden-two"})
    assert r.status_code == 200 and "hidden" not in r.text and "hidden" not in client.get("/api/switches").text
    path = tmp_path / "state" / "snmp.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    client.post("/api/switches", json={"op": "login", "was": "Core", "name": "Core 2", "version": "3", "user": "reader", "auth": "SHA-256", "auth_password": "", "privacy": "AES", "privacy_password": ""})
    assert json.loads(path.read_text())[1] == {"name": "Core 2", "version": "3", "user": "reader", "auth": "SHA-256", "auth_password": "hidden-one", "privacy": "AES", "privacy_password": "hidden-two"}
    assert client.post("/api/switches", json={"op": "add", "host": "8.8.8.8", "login": "Core 2"}).status_code == 400


# Captures -----------------------------------------------------------------------------------------------------------


def test_filters_are_made_here_and_nothing_typed_gets_through():
    assert capture.expression({"host": "192.0.2.0/24", "port": 80, "vlan": 10, "protocol": "tcp"}) == "vlan 10 and net 192.0.2.0/24 and port 80 and tcp"
    for bad in ({"host": "1.1.1.1 or tcp"}, {"host": "-w /tmp/x"}, {"port": "80"}, {"protocol": "tcp or udp"}, {"vlan": 4095}, {"without": "x"}, {"port": True}):
        with pytest.raises(capture.BadFilter):
            capture.expression(bad)


def test_a_capture_is_summed_up_and_paged(client):
    c = client.get("/api/captures").json()["items"][0]["id"]
    s = client.get(f"/api/capture?id={c}").json()
    assert s["packets"] == 900 and s["protocols"][0][0] == "HTTPS" and s["vlans"][0][0] == 10
    r = client.get(f"/api/capture/rows?id={c}&start=200").json()
    assert len(r["rows"]) == 200 and r["rows"][0][0] == 201
    assert client.get(f"/api/capture/rows?id={c}&find=who has").json()["matched"] == 82
    assert "0000 " in client.get(f"/api/capture/packet?id={c}&n=1").json()["bytes"] and client.get(f"/api/capture/file?id={c}").content[:4] == b"\xd4\xc3\xb2\xa1"
    for bad in ("../network.db", "x", ""):
        assert client.get(f"/api/capture?id={bad}").status_code == 404


def test_damaged_frames_and_files_do_no_harm(tmp_path):
    whole = wire.arp_request(bytes.fromhex("020000000005"), "192.0.2.5", "192.0.2.1")
    tcp = whole[:12] + b"\x08\x00" + bytes((0x4F,)) + bytes(8) + bytes((6,)) + bytes(10) + b"\x00\x50"
    for frame in (whole, tcp, whole[:12] + b"\x81\x00\x00\x0a\x86\xdd" + bytes(44)):
        for n in range(len(frame)):
            capture.read(frame[:n])
    f = tmp_path / "x.pcap"
    head = struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 262144, 1)
    for data in (b"", head[:10], head + b"\x01", head + struct.pack("<IIII", 1, 1, 1 << 31, 9), head + struct.pack("<IIII", 1, 1, 60, 60) + b"x"):
        f.write_bytes(data)
        assert capture.summary(f)["packets"] == 0


def test_a_port_scan_finds_what_is_open_and_stays_private(tmp_path, etc, monkeypatch):
    real = lookups._address

    async def address(host):                       # the tool refuses to look at itself, and this test has nothing else
        return "127.0.0.1" if host == "door.example" else await real(host)
    monkeypatch.setattr(lookups, "_address", address)
    with TestClient(create_app(tmp_path / "s", watch=False)) as c, socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
        r = c.post("/api/lookup/scan", json={"host": "door.example", "first": port, "last": port}).json()
        assert r["says"].startswith("1 of 1") and c.post("/api/lookup/scan", json={"host": "8.8.8.8", "first": 1, "last": 9}).status_code == 400
        assert c.post("/api/lookup/scan", json={"host": "door.example", "first": 1, "last": 5000}).status_code == 400
