import asyncio
import struct

import pytest

from network_tester import dns, ear, wire
from network_tester.discover import MdnsBook, local_part, parse_ssdp, parse_wsd, xml_words

MAC = bytes.fromhex("020000000001")
SWITCH = bytes.fromhex("0200000000aa")


def tlv(kind, body):
    return struct.pack("!H", kind << 9 | len(body)) + body


def org(oui, kind, body):
    return tlv(127, bytes.fromhex(oui) + bytes([kind]) + body)


def lldp(*more, port=b"\x05Gi1/0/7"):
    return (wire.LLDP_MAC + SWITCH + b"\x88\xcc" + tlv(1, b"\x04" + SWITCH) + tlv(2, port) + tlv(3, b"\0\x78")
            + b"".join(more) + tlv(0, b""))


FULL = lldp(tlv(4, b"Desk 7"), tlv(5, b"core-switch"), tlv(6, b"A managed\nswitch"), tlv(7, b"\0\x14\0\x04"),
            tlv(8, b"\x05\x01" + bytes([192, 0, 2, 2]) + b"\x02" + b"\0\0\0\1\0"), org("0080c2", 1, b"\0\x14"),
            org("0080c2", 3, b"\0\x14\x06Office"), org("00120f", 1, b"\x03\xec\x03\0\x1e"),
            org("00120f", 2, b"\x07\x01\x05\x01" + struct.pack("!HH", 255, 240)), org("0012bb", 2, b"\x01" + struct.pack("!I", 0x40 << 9)[1:]))


def test_a_switch_says_which_port_it_is():
    n = wire.parse_lldp(FULL)
    assert (n["name"], n["port"], n["port_label"], n["address"]) == ("core-switch", "Gi1/0/7", "Desk 7", "192.0.2.2")
    assert n["about"] == "A managed switch" and n["does"] == ["Switch"] and n["vlan"] == 20
    assert n["vlans"] == [{"id": 20, "name": "Office"}] and n["speed"] == "1000 Mb/s full duplex"
    assert n["poe"] == {"class": 4, "watts": 24.0, "on": True, "source": "LLDP"} and n["voice_vlan"] == 64


def test_poe_is_only_said_by_a_port_that_gives_power():
    assert wire.parse_lldp(lldp(org("00120f", 2, b"\x06\x01\x05")))["poe"] is None       # the device's end
    off = wire.parse_lldp(lldp(org("00120f", 2, b"\x03\x01\x01")))["poe"]
    assert off["on"] is False and off["class"] == 0
    bt = b"\x07\x01\x05\x01" + b"\0" * 12 + b"\0\x06" + b"\0" * 8                        # 802.3bt says class 6 again
    assert wire.parse_lldp(lldp(org("00120f", 2, bt)))["poe"]["class"] == 6


def cdp(*tlvs):
    body = b"\x02\xb4\0\0" + b"".join(struct.pack("!HH", k, len(b) + 4) + b for k, b in tlvs)
    return wire.CDP_MAC + SWITCH + struct.pack("!H", len(body) + 8) + wire.CDP_SNAP + body


CDP = cdp((1, b"sw2.example.com"), (2, struct.pack("!I", 1) + b"\x01\x01\xcc\0\x04" + bytes([192, 0, 2, 3])),
          (3, b"GigabitEthernet0/3"), (4, struct.pack("!I", 0x28)), (6, b"WS-C2960"), (0x0A, b"\0\x05"),
          (0x0E, b"\x01\0\x32"), (0x1A, struct.pack("!HHI", 1, 1, 15400)))


def test_cdp():
    n = wire.parse_cdp(CDP)
    assert (n["name"], n["port"], n["address"], n["model"], n["vlan"]) == ("sw2.example.com", "GigabitEthernet0/3", "192.0.2.3", "WS-C2960", 5)
    assert n["does"] == ["Switch"] and n["voice_vlan"] == 50 and n["poe"]["watts"] == 15.4 and n["ttl"] == 180


@pytest.mark.parametrize("frame", [FULL, CDP, wire.arp_request(MAC, "192.0.2.5", "192.0.2.6")])
def test_a_frame_cut_short_or_spoiled_never_raises(frame):
    for n in range(len(frame)):
        for f in (frame[:n], frame[:n] + b"\xff" + frame[n + 1:], frame[:n] + b"\0" + frame[n + 1:]):
            wire.parse_lldp(f), wire.parse_cdp(f), wire.parse_arp(f), wire.parse_offer(f, 1)


def test_arp():
    got = wire.parse_arp(wire.arp_request(MAC, "192.0.2.5", "192.0.2.6"))
    assert got == {"op": 1, "mac": "02:00:00:00:00:01", "ip": "192.0.2.5", "target": "192.0.2.6"}
    assert len(wire.arp_request(MAC, "192.0.2.5", "192.0.2.6")) == 60
    assert wire.arp_request(MAC, "192.0.2.5", "192.0.2.6", SWITCH)[:6] == SWITCH


def offer(xid, kind=2, port=68, server="192.0.2.1"):
    b = struct.pack("!BBBBIHH", 2, 1, 6, 0, xid, 0, 0x8000) + b"\0" * 4 + bytes([192, 0, 2, 50]) + b"\0" * 216
    b = b[:236] + b"\x63\x82\x53\x63" + bytes([53, 1, kind]) + b"\x36\x04" + bytes(map(int, server.split("."))) + b"\x03\x04\xc0\0\2\1\xff"
    return b"\xff" * 6 + SWITCH + b"\x08\0" + b"\x45\0\0\0\0\0\0\0\x40\x11\0\0" + bytes([192, 0, 2, 1]) + b"\xff" * 4 + struct.pack("!HHHH", 67, port, 0, 0) + b


def test_dhcp_servers_are_heard_and_nothing_is_requested():
    ask = wire.dhcp_discover(MAC, 0x1234)
    assert wire._checksum(ask[14:34]) == 0 and b"\x35\x01\x01" in ask and b"\x35\x01\x03" not in ask
    got = wire.parse_offer(offer(7), 7)
    assert got["server"] == "192.0.2.1" and got["offers"] == "192.0.2.50" and got["routers"] == ["192.0.2.1"]
    assert wire.parse_offer(offer(7), 8) is None and wire.parse_offer(offer(7, kind=5), 7) is None


def bpf(code, frame, vlan=False):
    """The kernel's filter machine, as much of it as the filters use. How many bytes are let through."""
    a = pc = 0
    while True:
        op, jt, jf, k = code[pc]
        pc += 1
        if op == wire.RET:
            return k
        if op == wire.JEQ:
            pc += jt if a == k else jf
        elif k == wire.AD_VLAN_PRESENT:
            a = int(vlan)
        else:
            size = {wire.LDH: 2, wire.LDB: 1, wire.LDW: 4}[op]
            if k + size > len(frame):
                return 0
            a = int.from_bytes(frame[k:k + size], "big")


def test_the_kernel_filters_let_through_what_is_wanted_and_nothing_else():
    ip = b"\xff" * 6 + SWITCH + b"\x08\0" + b"\x45" + b"\0" * 60
    for good in (FULL, CDP, wire.arp_request(MAC, "192.0.2.5", "192.0.2.6")):
        assert bpf(wire.HEAR, good) == 1600
    assert bpf(wire.HEAR, ip) == bpf(wire.HEAR, bytes.fromhex("01005e0000fb") + ip[6:]) == 0
    assert bpf(wire.TAGGED, ip, True) == 64 and bpf(wire.TAGGED, ip) == 0
    assert bpf(wire.OFFERS, offer(1)) == 1600 and bpf(wire.OFFERS, offer(1, port=67)) == 0 and bpf(wire.OFFERS, FULL) == 0


def test_the_port_light_frame_stays_on_this_cable():
    assert wire.blink_frame(MAC)[:6].hex().startswith("0180c200000") and len(wire.blink_frame(MAC)) == 60


def test_our_own_introduction_and_the_wake_packet():
    n = wire.parse_lldp(wire.lldp_announce(MAC, "eth0", "tester", "Network Tester", "192.0.2.9"))
    assert (n["name"], n["port"], n["address"], n["does"], n["ttl"]) == ("tester", "eth0", "192.0.2.9", ["Station"], 30)
    packet = wire.wake_packet("02-00-00-00-00-AA")
    assert len(packet) == 102 and packet[:6] == b"\xff" * 6 and packet[6:12] == packet[-6:] == SWITCH


# What the ear makes of it --------------------------------------------------------------------


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def listening():
    e = ear.Ear(clock=Clock())
    e.ok, e.mac, e.since = True, MAC, 1000.0
    return e


def test_neighbours_go_when_they_fall_silent_and_with_the_cable():
    e = listening()
    e.heard(FULL)
    e.heard(CDP)
    assert [n["protocol"] for n in e.current()] == ["LLDP", "CDP"]
    e.clock.t += 130
    assert [n["protocol"] for n in e.current()] == ["CDP"]
    e.forget()
    assert e.current() == []


def test_frames_from_other_vlans_and_our_own_are_not_this_network():
    seen = []
    e = listening()
    e.on_arp = lambda ip, mac: seen.append(ip)
    ask = wire.arp_request(SWITCH, "192.0.2.5", "192.0.2.6")
    e.heard(ask, vlan=20)
    assert seen == []
    e.heard(ask)
    e.heard(wire.arp_request(SWITCH, "0.0.0.0", "192.0.2.6"))
    assert seen == ["192.0.2.5"]
    e.heard(wire.lldp_announce(MAC, "eth0", "me", ""))
    assert e.current() == []


def test_two_devices_with_one_address_are_both_named():
    async def go():
        e = listening()
        waiting = asyncio.create_task(e.who_has("0.0.0.0", "192.0.2.6", 0.05))
        await asyncio.sleep(0.01)
        for mac in (SWITCH, bytes.fromhex("0200000000bb"), MAC):
            e.heard(wire.arp_request(mac, "192.0.2.6", "192.0.2.1"))
        return await waiting
    assert asyncio.run(go()) == ["02:00:00:00:00:aa", "02:00:00:00:00:bb"]


def test_the_large_line_on_the_port_page():
    say = lambda near, waited=0, up=True, ok=True: ear.port_says(near, up, ok, "Why.", waited, [])  # noqa: E731
    n = wire.parse_lldp(FULL)
    assert say([], up=False)["state"] == "down" and say([], ok=False)["text"] == "Why."
    assert say([], 10)["state"] == "wait" and say([], 70)["state"] == "silent"
    assert say([n])["title"] == "Gi1/0/7" and say([n])["text"] == "on core-switch" and say([n])["label"] == "Desk 7"
    other = {**n, "chassis": "x", "name": "attic"}
    assert "2 switches" in say([n, other])["text"]
    assert say([{**n, "does": ["Phone"]}])["state"] == "other"
    assert say([{**n, "port": "02:00:00:00:00:07"}])["title"] == "Desk 7"      # a MAC address is not a port to look for


# DNS and discovery ------------------------------------------------------------------------------


def answer(name, kind, data, ttl=60, code=0, qid=1):
    return struct.pack("!6H", qid, 0x8180 | code, 0, 1, 0, 0) + dns.pack_name(name) + struct.pack("!HHIH", kind, 1, ttl, len(data)) + data


def test_dns_records():
    got = dns.parse(answer("example.com", 15, b"\0\x0a" + dns.pack_name("mail.example.com")))
    assert got["answers"] == [{"name": "example.com", "type": 15, "ttl": 60, "value": {"priority": 10, "host": "mail.example.com"}}]
    assert dns.values(dns.parse(answer("a.example", 1, bytes([192, 0, 2, 1]))), 1) == ["192.0.2.1"]
    assert dns.parse(dns.question("b\u00fccher.example", 1, 5))["questions"][0]["name"] == "xn--bcher-kva.example"


def test_a_name_that_points_at_itself_is_refused():
    head = struct.pack("!6H", 1, 0x8180, 0, 1, 0, 0)
    with pytest.raises(dns.DnsError):
        dns.read_name(head + b"\xc0\x0c", 12)
    assert dns.parse(head + b"\xc0\x0c" + b"\0" * 10)["answers"] == []
    good = answer("example.com", 33, b"\0\0\0\0\0\x50" + dns.pack_name("host.example.com"))
    for n in range(12, len(good)):
        dns.parse(good[:n] + b"\xc0" + good[n + 1:]) if good[n] != 0xC0 else None


def test_names_kept_inside():
    assert all(dns.is_local_name(n) for n in ("printer", "nas.local", "router.lan.", "x.home.arpa"))
    assert not dns.is_local_name("example.com")


def record(name, kind, data):
    return dns.pack_name(name) + struct.pack("!HHIH", kind, 1, 120, len(data)) + data


def mdns(*records):
    return struct.pack("!6H", 0, 0x8400, 0, len(records), 0, 0) + b"".join(records)


def service(instance, host, ip, txt=b"\x0bversion=1.2"):
    kind = "_esphomelib._tcp.local"
    return mdns(record(kind, 12, dns.pack_name(f"{instance}.{kind}")), record(f"{instance}.{kind}", 33, b"\0\0\0\0\x17\xa5" + dns.pack_name(f"{host}.local")),
                record(f"{instance}.{kind}", 16, txt), record(f"{host}.local", 1, bytes(map(int, ip.split(".")))))


def test_mdns_goes_to_the_device_it_is_about_not_to_the_router_that_repeats_it():
    book = MdnsBook("192.0.2.0/24", router="192.0.2.1")
    book.packet(service("lamp", "lamp", "192.0.2.30"), "192.0.2.30")
    book.packet(service("shed", "shed", "198.51.100.9"), "192.0.2.1")
    book.packet(service("shed2", "shed2", "198.51.100.9"), "192.0.2.77")
    got = book.by_address()
    assert list(got) == ["192.0.2.30"] and got["192.0.2.30"]["host"] == "lamp"
    assert got["192.0.2.30"]["services"] == [{"type": "_esphomelib._tcp", "name": "lamp", "port": 6053, "txt": {"version": "1.2"}}]
    book.packet(b"\0" * 5, "192.0.2.4")
    book.packet(dns.question("x.local", 1), "192.0.2.4")


def test_what_devices_say_is_text_and_never_an_address_to_go_to():
    got = parse_ssdp(b"HTTP/1.1 200 OK\r\nST: upnp:rootdevice\r\nLOCATION: http://198.51.100.1:49152/d.xml\r\nSERVER: x\r\n\r\n")
    assert local_part(got["location"]) == (49152, "/d.xml")
    assert local_part("file:///etc/passwd") is None and local_part("http://h:99999/") is None
    assert parse_ssdp(b"NOTIFY * HTTP/1.1\r\n\r\n") is None
    assert xml_words("<a:friendlyName>Hall &amp; stairs</a:friendlyName><modelName/>", "friendlyName", "modelName") == {"friendlyName": "Hall & stairs"}
    w = parse_wsd(b"<d:ProbeMatches><d:Types>dn:NetworkVideoTransmitter</d:Types><d:Scopes>onvif://www.onvif.org/name/Front%20Door onvif://www.onvif.org/hardware/C1</d:Scopes>")
    assert w["onvif"] and w["name"] == "Front Door" and w["model"] == "C1"


def test_netbios():
    row = lambda name, kind, flags: name.ljust(15).encode() + bytes([kind]) + struct.pack("!H", flags)  # noqa: E731
    data = b"\0\0\x84\0" + b"\0" * 8 + b"\0" * 44 + b"\3" + row("DESK", 0, 0x400) + row("WORKGROUP", 0, 0x8400) + row("DESK", 0x20, 0x400)
    assert dns.parse_nbstat(data) == {"name": "DESK", "group": "WORKGROUP"}
    assert dns.parse_nbstat(data[:50]) is None
