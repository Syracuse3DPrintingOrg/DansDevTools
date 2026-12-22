"""The verdicts, the paths, the speeds and the lookups: what the numbers are said to mean."""
import asyncio
import base64
import json

import pytest

from network_tester import icmp, lookups, qr, speed, verdicts

LINK = {"iface": "eth0", "present": True, "up": True, "speed": 1000, "duplex": "full", "mtu": 1500, "mac": "02:00:00:00:00:01", "wifi": False}
ALL = ["10baseT/Half", "10baseT/Full", "100baseT/Half", "100baseT/Full", "1000baseT/Full"]
BOTH = {"ours": ALL, "theirs": ALL}
ADDR = {"ip": "192.0.2.5", "mask": "255.255.255.0", "subnet": "192.0.2.0/24", "gateway": "192.0.2.1", "ip6": []}
DHCP = {"method": "dhcp", "server": "192.0.2.1", "seconds": 7200, "left": 3600, "domain": "", "ntp": []}
GOOD = icmp.summary([1.0, 1.2, 0.9])


def test_the_link():
    j = lambda link=LINK, modes=BOTH, errors=None, crowd=5.0: verdicts.judge_link(link, modes, errors or {}, 60, crowd)  # noqa: E731
    assert j()["state"] == "ok" and j()["value"] == "1 Gb/s full duplex"
    assert j({**LINK, "up": False})["state"] == "bad" and "cable" in j({**LINK, "up": False})["do"]
    slow = j({**LINK, "speed": 100})
    assert slow["state"] == "warn" and "both ends can do 1 Gb/s" in slow["says"] and "cable" in slow["do"]
    old = j({**LINK, "speed": 100}, {"ours": ALL, "theirs": ALL[:4]})
    assert old["state"] == "ok" and "offers no more than 100 Mb/s" in old["says"]
    assert j({**LINK, "speed": 100, "duplex": "half"})["state"] == "bad"
    assert j(errors={"damaged frames": 40})["state"] == "warn" and j(errors={"damaged frames": 2})["state"] == "ok"
    assert "storm" in j(crowd=5000)["do"] and j({**LINK, "speed": None, "duplex": ""}, {})["state"] == "ok"
    assert j({"present": False})["state"] == "bad"


def test_the_address():
    j = lambda addr=ADDR, lease=DHCP, twice=(), servers=({"server": "192.0.2.1"},): verdicts.judge_address(addr, lease, None if twice is None else list(twice), None if servers is None else list(servers), 15)  # noqa: E731
    assert j()["state"] == "ok" and ["Used Twice", "No"] in j()["facts"]
    assert ["Used Twice", "Not checked"] in j(twice=None)["facts"]
    assert "02:00:00:00:00:99" in j(twice=["02:00:00:00:00:99"])["do"] and j(twice=["x"])["state"] == "bad"
    assert j(servers=({"server": "192.0.2.1"}, {"server": "192.0.2.254"}))["state"] == "warn"
    none = {**ADDR, "ip": "", "gateway": ""}
    assert "Nothing on this cable" in j(none, servers=())["says"] and "server is there" in j(none)["says"]
    assert "for IPv4" in j({**none, "ip6": ["2001:db8::5", "fe80::5"]})["says"] and j({**none, "ip6": ["fe80::5"]})["state"] == "bad"
    assert j({**ADDR, "ip": "169.254.3.4"})["state"] == "bad" and j({**ADDR, "gateway": ""})["state"] == "warn"


def test_the_router():
    j = lambda ping, macs=("02:00:00:00:00:aa",): verdicts.judge_gateway("192.0.2.1", ping, None if macs is None else list(macs), "Example")  # noqa: E731
    dead = icmp.summary([None] * 3)
    assert j(GOOD)["state"] == "ok" and j(dead, ())["state"] == "bad" and j(dead, None)["state"] == "bad"
    assert j(dead)["state"] == "ok"                      # there by ARP, set not to answer ping
    assert j(GOOD, ("a", "b"))["state"] == "bad" and j(icmp.summary([1, None, 1, 1]))["state"] == "warn"
    assert j(icmp.summary([50, 60]))["state"] == "warn"


def test_names():
    fine = {"server": "192.0.2.1", "ms": 12.0, "error": "", "lies": ""}
    dead = {"server": "192.0.2.2", "ms": None, "error": "The server did not answer", "lies": ""}
    j = verdicts.judge_dns
    assert j([fine], None)["state"] == "ok" and j([fine, dead], None)["state"] == "warn" and j([], None)["state"] == "bad"
    assert "public one does" in j([dead], {**fine, "server": "1.1.1.1"})["says"] and "public" not in j([dead], dead)["says"]
    assert j([{**fine, "lies": "it makes names up"}], None)["state"] == "warn" and j([{**fine, "ms": 900}], None)["state"] == "warn"


def test_the_internet():
    j = lambda tcp=(10.0, 11.0), ping=GOOD, state="open", v6=None: verdicts.judge_internet({"1.1.1.1": tcp[0], "8.8.8.8": tcp[1]}, ping, {"state": state, "url": "http://portal.example/"}, v6, True)  # noqa: E731
    dead = icmp.summary([None] * 3)
    assert j()["state"] == "ok" and j((None, None), dead, "blocked")["state"] == "bad"
    assert "sign-in" in j(state="portal")["says"] and j((None, None), dead, "portal")["state"] == "warn"
    assert j((None, None), dead)["value"] == "Web only" and j((20.0, None), dead)["state"] == "ok"
    assert "IPv6" in j(v6=False)["says"] and j(ping=icmp.summary([300, 310]))["state"] == "warn"


def test_the_clock():
    assert verdicts.judge_time("t", 0.004, None)["state"] == "ok" and verdicts.judge_time("t", -900, None)["state"] == "warn"
    assert "blocks NTP" in verdicts.judge_time("t", None, 0.3)["do"]


def test_the_last_sentence_names_the_first_fault_and_the_worst_first():
    s = lambda i, state: verdicts.step(i, state, i + " says", "1.0 ms", "do " + i)  # noqa: E731
    got = verdicts.overall([s("link", "ok"), s("dns", "warn"), s("gateway", "bad"), s("internet", "bad")])
    assert (got["tone"], got["step"], got["do"], got["more"]) == ("bad", "gateway", "do gateway", 2)
    fine = verdicts.overall([verdicts.step("link", "ok", "", "1 Gb/s full duplex"), s("gateway", "ok"), s("internet", "ok")])
    assert fine["says"] == "This network works." and fine["do"] == "A 1 Gb/s link, the router 1.0 ms away and the internet 1.0 ms."


def test_two_checks_beside_each_other():
    a = {"steps": [verdicts.step("link", "ok", "The cable is good.")], "figures": {"speed": 1000, "gateway_ms": 1.0, "internet_ms": 15}}
    b = {"steps": [verdicts.step("link", "warn", "It is slow.")], "figures": {"speed": 100, "gateway_ms": 1.4, "internet_ms": 90}}
    says = [c["says"] for c in verdicts.compare(a, b)]
    assert says == ["Cable and Link got worse. Before: the cable is good.", "The link speed was 1 Gb/s, and is 100 Mb/s now.", "The internet took 15 ms, and takes 90 ms now."]
    assert verdicts.compare(a, a) == [] and verdicts.compare({}, a) == []


def test_the_report_reads_as_one():
    r = {"t": 0, "says": "No link.", "do": "Try another cable.", "steps": [verdicts.step("link", "bad", "No link.", "", "Try another cable.", [["Port", "eth0"], ["Speed", ""]]), verdicts.skipped("dns", "Not checked.")]}
    text = verdicts.report(r, "Workshop", "2026-01-01 10:00")
    assert "[WRONG] Cable and Link: No link." in text and "What to do: Try another cable." in text and "Port: eth0" in text
    assert "Speed" not in text and "[NOT CHECKED] Name Lookup" in text and "Workshop" in text


# Paths and pings ------------------------------------------------------------------------------


def hop(ttl, avg, loss=0.0, sent=20):
    return {"ttl": ttl, "ip": f"198.51.100.{ttl}", "name": "", "avg": avg, "loss": loss, "sent": sent, "others": []}


def test_loss_counts_only_where_the_rest_of_the_way_has_it_too():
    busy = icmp.path_says([hop(1, 1), hop(2, 5, 80), hop(3, 12)], "example.com", True)
    assert busy["tone"] == "ok"
    real = icmp.path_says([hop(1, 1), hop(2, 5, 20), hop(3, 12, 18), hop(4, 14, 22)], "example.com", True)
    assert real["hop"] == 2 and real["tone"] == "bad"


def test_the_delay_is_at_the_jump_that_stays():
    got = icmp.path_says([hop(1, 1), hop(2, 150), hop(3, 4), hop(4, 130), hop(5, 140)], "example.com", True)
    assert got["hop"] == 4 and "126 ms" in got["says"]
    assert "Nothing after it" in icmp.path_says([hop(1, 1)], "example.com", False)["says"]
    assert "is on this network" in icmp.path_says([], "192.0.2.9", False, True)["says"]


def test_a_path_ends_at_its_target_and_forgets_the_hops_past_it():
    p = icmp.Path.__new__(icmp.Path)
    p.ip, p.length, p.sent, p.names = "203.0.113.9", icmp.MAX_HOPS, {}, {}
    p.hops = {t: {"ttl": t, "ip": "", "others": [], "sent": 10, "back": 9 if t < 4 else 0, "times": icmp.collections.deque()} for t in range(1, 9)}
    p.took(3, "203.0.113.9", 12.0)
    p.took(1, "192.0.2.1", 1.0)
    p.hops[2]["back"] = 2
    assert p.length == 3 and [h["ttl"] for h in p.table()] == [1, 2, 3] and not any(h["real"] for h in p.table())


def test_ping_figures():
    s = icmp.summary([10.0, 12.0, None, 11.0])
    assert (s["loss"], s["avg"], s["jitter"], s["lost"]) == (25.0, 11.0, 1.5, 1) and icmp.summary([])["loss"] is None


def test_pings_that_go_on():
    m = speed.Monitor()
    m.targets = [{"name": "Router", "host": "a", "ip": "a"}, {"name": "Internet", "host": "b", "ip": "b"}]
    for i in range(20):
        m.add(i, [1.0, None if 5 <= i < 9 else 15.0])
    got = m.snapshot(0, 0)
    assert got["next"] == 20 and got["outage_count"] == 1 and got["outages"][0]["end"] == 9 and got["outages"][0]["lost"] == 4
    assert m.snapshot(18, 0)["rows"] == [(18, 1.0, 15.0), (19, 1.0, 15.0)] and len(m.snapshot(18, 99)["rows"]) == 20
    assert "Internet loses 20 %" in got["says"] and "first target is clean" in got["says"]
    m.rows = speed.collections.deque(m.rows, maxlen=20)
    m.add(20, [1.0, 1.0])
    assert m.snapshot(3, 0)["from"] == 3 and m.snapshot(0, 0)["from"] == 1 and m.snapshot(0, 0)["next"] == 21


def test_what_a_run_of_pings_says():
    t = lambda name, times: {"name": name, **icmp.summary(times)}  # noqa: E731
    assert speed.ping_says([t("Router", [1, 1, 1]), t("Internet", [None] * 3)], 3)["says"] == "Internet does not answer. Router does, so the fault is beyond that."
    assert speed.ping_says([t("Router", [1, 1, 1])], 3)["tone"] == "ok" and speed.ping_says([], 0)["says"] == ""
    assert "jumps to" in speed.ping_says([t("Router", [1] * 20 + [400])], 21)["says"]


# Speeds ----------------------------------------------------------------------------------------


def test_a_line_is_rated_by_what_it_holds():
    marks = [(0.0, 0)] + [(i / 10, max(0, i - 5) * 1_250_000) for i in range(1, 40)] + [(5.0, 34 * 1_250_000)]
    assert speed.line_rate(marks) == pytest.approx(100e6, rel=0.01)       # not the slow start, nor the wait at the end
    assert speed.line_rate([(0.0, 0), (0.2, 1_000_000)]) == pytest.approx(40e6) and speed.line_rate([(0.0, 0)]) is None
    pool = speed._Pool(10, 4)
    assert [pool.take() for _ in range(4)] == [4, 4, 2, 0]


def test_what_a_speed_is_good_for():
    say = lambda **s: speed.internet_says({"ping": 15, "loaded": 20, "link": 1000, **s})  # noqa: E731
    assert "as much as this port" in say(down=940e6, up=1e6)["says"] and say(down=3e6, up=1e6)["tone"] == "warn"
    assert say(down=300e6, up=1e6, short=True)["says"].startswith("At least") and say(down=50e6, up=5e6, loaded=400)["tone"] == "warn"
    assert "all that" in speed.lan_says(930e6, 920e6, 1000)["says"] and speed.lan_says(930e6, 90e6, 1000)["tone"] == "warn"


def test_iperf_answers():
    good = {"end": {"sum_sent": {"retransmits": 3}, "sum_received": {"bits_per_second": 9e8}}}
    assert speed.read_iperf(json.dumps(good).encode()) == {"bits": 9e8, "retries": 3}
    assert "no iperf3 server" in speed.read_iperf(b'{"error": "unable to connect to server: Connection refused"}')["error"]
    assert "somebody else" in speed.read_iperf(b'{"error": "the server is busy running a test. try again later"}')["error"]
    assert "error" in speed.read_iperf(b"junk") and "error" in speed.read_iperf(b"[]")


def test_what_counts_as_a_host():
    assert speed.good_host(" https://example.com/x ") == "example.com" and speed.good_host("[2001:db8::1]") == "2001:db8::1"
    for bad in ("", "-oProxy", "a b", "x;y", "a..b", None, 5.5, "x" * 300, "$(id)"):
        assert speed.good_host(bad) in ("", "5.5")


# Lookups ------------------------------------------------------------------------------------------


CERT = base64.b64decode("""
MIIB/jCCAaWgAwIBAgIUCOfHP43KyAiDQEmiTok7EEx1ExIwCgYIKoZIzj0EAwIwODEZMBcGA1UECgwQRXhhbXBsZSBXb3Jrc2hvcDEbMBkGA1
UEAwwSZGV2aWNlLmV4YW1wbGUuY29tMB4XDTI2MTIyMjA2MDgwMVoXDTM2MTIxOTA2MDgwMVowODEZMBcGA1UECgwQRXhhbXBsZSBXb3Jrc2hv
cDEbMBkGA1UEAwwSZGV2aWNlLmV4YW1wbGUuY29tMFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEVHHe4WEtfrx3CqvbamKwYKP3tTXY4P7F0P
kP3q/JcbB72vanyMg9XXd4V+Gw3n6JwkShDshrM6ilsaGaPjYXMKOBjDCBiTAdBgNVHQ4EFgQUYEJETfvg/1K9NHS+9p3fXXIu4N8wHwYDVR0j
BBgwFoAUYEJETfvg/1K9NHS+9p3fXXIu4N8wDwYDVR0TAQH/BAUwAwEB/zA2BgNVHREELzAtghJkZXZpY2UuZXhhbXBsZS5jb22CESoubGFiLm
V4YW1wbGUuY29thwTAAAIHMAoGCCqGSM49BAMCA0cAMEQCIEl75dlski8TvxdX3vYp+/xsHY3SYRJHCisbvSukdJMEAiAP2ID+QyTjmkqHuXls
byYG2zHoat3wczN5TsGIlKy4TA==""")


def test_a_certificate():
    c = lookups.read_certificate(CERT)
    assert c["subject"] == {"O": "Example Workshop", "CN": "device.example.com"} and c["key"] == "ECDSA"
    assert c["names"] == ["device.example.com", "*.lab.example.com", "192.0.2.7"] and c["end"] - c["start"] == 3650 * 86400
    for n in range(0, len(CERT), 7):
        with pytest.raises((ValueError, IndexError)):
            lookups.read_certificate(CERT[:n])


def test_what_a_certificate_means():
    c = {"subject": {"CN": "a.example.com"}, "issuer": {"O": "Example CA"}, "names": ["a.example.com", "*.example.com"], "start": 0, "end": 100 * 86400}
    say = lambda host="a.example.com", trust="", now=0.0: lookups.certificate_says(c, host, trust, now)  # noqa: E731
    assert say()["tone"] == "ok" and "100 days" in say()["says"] and say(now=95 * 86400)["tone"] == "warn"
    assert say(now=101 * 86400)["tone"] == "bad" and say("other.example.net")["tone"] == "warn"
    assert "signed its own" in say(trust="self-signed certificate")["says"] and "Example CA" in say(trust="unable to get local issuer")["says"]
    assert lookups.covers(["*.example.com"], "b.example.com") and not lookups.covers(["*.example.com"], "a.b.example.com")
    assert not lookups.covers(["*.example.com"], "example.com")


def test_owners_and_what_is_never_asked_outside():
    asked = []

    async def ask(path):
        asked.append(path)
        if path != "domain/example.com":
            return 404, None
        return 200, {"events": [{"eventAction": "expiration", "eventDate": "2099-01-01T00:00:00Z"}], "nameservers": [{"ldhName": "NS1.EXAMPLE.COM"}],
                     "entities": [{"roles": ["registrar"], "vcardArray": ["vcard", [["version", {}, "text", "4.0"], ["fn", {}, "text", "Example Registrar"]]]}]}
    run = lambda what: asyncio.run(lookups.whois(what, ask))  # noqa: E731
    lookups._rdap.clear()
    for private in ("192.168.1.1", "10.0.0.1", "nas.local", "printer", "fe80::1", "router.lan"):
        assert run(private)["tone"] == "warn"
    assert asked == []
    got = run("www.example.com")
    assert got["says"] == "example.com is registered through Example Registrar, and paid until 2099-01-01." and asked[-1] == "domain/example.com"
    assert "Nobody has registered" in run("nothing-here.net")["says"]
    with pytest.raises(lookups.Wrong):
        run("not a name")


def test_subnets():
    got = lookups.subnet("192.0.2.77/26", "192.0.2.90")
    assert got["says"] == "Yes, 192.0.2.90 is in 192.0.2.64/26." and ["Broadcast", "192.0.2.127"] in got["facts"]
    assert "254 devices, from 192.0.2.1 to 192.0.2.254" in lookups.subnet("192.0.2.0 255.255.255.0")["says"]
    assert "2 devices" in lookups.subnet("192.0.2.0/31")["says"] and lookups.subnet("192.0.2.0/24", "198.51.100.1")["tone"] == "warn"
    for bad in ("", "192.0.2.0/40", "hello", None):
        with pytest.raises(lookups.Wrong):
            lookups.subnet(bad)


def test_makers():
    assert "Raspberry Pi" in lookups.mac("28-CD-C1-00-00-01")["says"] and lookups.mac("02:00:00:00:00:01")["tone"] == "warn"
    assert "group address" in lookups.mac("01005e0000fb")["says"]
    with pytest.raises(lookups.Wrong):
        lookups.mac("xyz")


def test_a_wifi_code_says_what_was_typed(monkeypatch):
    said = []
    monkeypatch.setattr(lookups, "code", lambda words: said.append(words) or "<svg/>")
    lookups.wifi_code("Shop; 2", 'a"b:c\\d,e', "WPA", True)
    assert said == ['WIFI:T:WPA;S:Shop\\; 2;P:a\\"b\\:c\\\\d\\,e;H:true;;']
    for bad in (("", "12345678", "WPA"), ("x", "short", "WPA"), ("x" * 33, "12345678", "WPA"), ("x", "12345678", "WPA9")):
        with pytest.raises(lookups.Wrong):
            lookups.wifi_code(*bad, False)


def test_the_qr_encoder():
    assert qr.ec_codewords([0x10, 0x20, 0x0C, 0x56, 0x61, 0x80] + [0xEC, 0x11] * 5, 10) == [0xA5, 0x24, 0xD4, 0xC1, 0xED, 0x36, 0xC7, 0x87, 0x2C, 0x55]
    for words, level in (("http://192.0.2.1/", "M"), ("WIFI:T:WPA;S:x;P:12345678;;", "L"), ("x" * 200, "M")):
        grid = qr.matrix(words, level)
        version = (len(grid) - 17) // 4
        got_level, _mask, placed = qr.read_back(grid)
        assert got_level == level and placed == qr.interleaved(qr.codewords(words, version, level), version, level)
