"""Ethernet frames, built and read by hand: ARP, LLDP, CDP and DHCP, and the filters that pick them out.

Everything here is a pure function over bytes from strangers: a frame that
ends early or lies about a length gives None or fewer facts, never an exception.
"""

from __future__ import annotations

import ipaddress
import socket
import struct

ETH_ALL, ETH_IP, ETH_ARP, ETH_LLDP, ETH_BLINK = 0x0003, 0x0800, 0x0806, 0x88CC, 0x88B5   # 88B5: for local experiments
BROADCAST = b"\xff" * 6
LLDP_MAC = bytes.fromhex("0180c200000e")
CDP_MAC = bytes.fromhex("01000ccccccc")
CDP_SNAP = bytes.fromhex("aaaa0300000c2000")

SOL_PACKET, PACKET_ADD_MEMBERSHIP, PACKET_AUXDATA, PACKET_MR_MULTICAST = 263, 1, 8, 0
SO_ATTACH_FILTER = 26
TP_STATUS_VLAN_VALID = 0x10

LLDP_CAPABILITIES = {0: "Other", 1: "Repeater", 2: "Switch", 3: "Access point", 4: "Router", 5: "Phone",
                     6: "Cable modem", 7: "Station"}
CDP_CAPABILITIES = {0: "Router", 1: "Switch", 2: "Switch", 3: "Switch", 4: "Host", 6: "Repeater", 7: "Phone"}
POE_CLASS_WATTS = {0: 15.4, 1: 4.0, 2: 7.0, 3: 15.4, 4: 30.0, 5: 45.0, 6: 60.0, 7: 75.0, 8: 90.0}


def mac_text(raw: bytes) -> str:
    return ":".join(f"{b:02x}" for b in raw)


def mac_bytes(text: str) -> bytes:
    raw = bytes.fromhex(text.replace(":", "").replace("-", "").replace(".", ""))
    if len(raw) != 6:
        raise ValueError("not a MAC address")
    return raw


def text(raw: bytes, limit: int = 200) -> str:
    """Text a device sent about itself: printable, on one line, and no longer than it needs to be."""
    out = raw.split(b"\0", 1)[0].decode("utf-8", "replace")
    return " ".join("".join(c if c.isprintable() else " " for c in out).split())[:limit]


# Frames ------------------------------------------------------------------------------


def arp_request(mac: bytes, ip: str, target: str, to: bytes = BROADCAST) -> bytes:
    """Who has target? With 0.0.0.0 as ip it is a probe, which changes nobody's table. Sent to one device, not to
    everybody, it is repeated by Wi-Fi until it arrives."""
    return (to + mac + struct.pack("!HHHBBH", ETH_ARP, 1, ETH_IP, 6, 4, 1)
            + mac + socket.inet_aton(ip) + b"\0" * 6 + socket.inet_aton(target)).ljust(60, b"\0")


def parse_arp(frame: bytes) -> dict | None:
    if len(frame) < 42 or frame[12:22] != struct.pack("!HHHBBH", ETH_ARP, 1, ETH_IP, 6, 4, frame[21])[:10]:
        return None
    op = struct.unpack("!H", frame[20:22])[0]
    mac, ip = frame[22:28], socket.inet_ntoa(frame[28:32])
    if op not in (1, 2) or mac == b"\0" * 6 or mac[0] & 1:
        return None
    return {"op": op, "mac": mac_text(mac), "ip": ip, "target": socket.inet_ntoa(frame[38:42])}


def blink_frame(mac: bytes) -> bytes:
    """A frame that lights this port and no other: a switch keeps the 01-80-C2-00-00-0x addresses to itself."""
    return LLDP_MAC + mac + struct.pack("!H", ETH_BLINK) + b"port light".ljust(46, b"\0")


def wake_packet(mac: str) -> bytes:
    return b"\xff" * 6 + mac_bytes(mac) * 16


def lldp_announce(mac: bytes, port: str, name: str, about: str, ip: str = "") -> bytes:
    def tlv(kind: int, body: bytes) -> bytes:
        return struct.pack("!H", kind << 9 | len(body)) + body
    out = tlv(1, b"\x04" + mac) + tlv(2, b"\x05" + port.encode()[:60]) + tlv(3, struct.pack("!H", 30))
    out += tlv(5, name.encode()[:80]) + tlv(6, about.encode()[:120]) + tlv(7, struct.pack("!HH", 0x80, 0x80))
    if ip:
        out += tlv(8, b"\x05\x01" + socket.inet_aton(ip) + b"\x02" + struct.pack("!I", 1) + b"\0")
    return (LLDP_MAC + mac + struct.pack("!H", ETH_LLDP) + out + tlv(0, b"")).ljust(60, b"\0")


# LLDP ----------------------------------------------------------------------------------


def _address(family: int, raw: bytes) -> str:
    if family == 1 and len(raw) == 4:
        return socket.inet_ntoa(raw)
    if family == 2 and len(raw) == 16:
        return str(ipaddress.IPv6Address(raw))
    return ""


def _identity(kind: int, raw: bytes, mac_kind: int, net_kind: int) -> str:
    if kind == mac_kind and len(raw) == 6:
        return mac_text(raw)
    if kind == net_kind and len(raw) > 1:
        return _address(raw[0], raw[1:])
    return text(raw)


def _neighbour(protocol: str, source: bytes) -> dict:
    return {"protocol": protocol, "mac": mac_text(source), "name": "", "port": "", "port_label": "", "about": "",
            "model": "", "address": "", "does": [], "vlan": None, "vlans": [], "voice_vlan": None, "poe": None,
            "speed": "", "mtu": None, "ttl": 120, "chassis": ""}


def parse_lldp(frame: bytes) -> dict | None:
    if len(frame) < 16 or frame[12:14] != b"\x88\xcc":
        return None
    n, at, seen = _neighbour("LLDP", frame[6:12]), 14, set()
    while at + 2 <= len(frame):
        head = struct.unpack("!H", frame[at:at + 2])[0]
        kind, size = head >> 9, head & 0x1FF
        body = frame[at + 2:at + 2 + size]
        at += 2 + size
        if kind == 0 or len(body) < size:
            break
        seen.add(kind)
        if kind == 1 and size > 1:
            n["chassis"] = _identity(body[0], body[1:], 4, 5)
        elif kind == 2 and size > 1:
            n["port"] = _identity(body[0], body[1:], 3, 4)
        elif kind == 3 and size >= 2:
            n["ttl"] = struct.unpack("!H", body[:2])[0]
        elif kind == 4:
            n["port_label"] = text(body)
        elif kind == 5:
            n["name"] = text(body)
        elif kind == 6:
            n["about"] = text(body, 400)
        elif kind == 7 and size >= 4:
            enabled = struct.unpack("!H", body[2:4])[0]
            n["does"] = [name for bit, name in LLDP_CAPABILITIES.items() if enabled >> bit & 1]
        elif kind == 8 and size > 2 and not n["address"]:
            n["address"] = _address(body[1], body[2:1 + body[0]])
        elif kind == 127 and size >= 4:
            _lldp_more(n, body[:3], body[3], body[4:])
    return n if {1, 2, 3} <= seen else None


def _lldp_more(n: dict, oui: bytes, kind: int, body: bytes) -> None:
    if oui == b"\x00\x80\xc2":                       # IEEE 802.1: VLANs
        if kind == 1 and len(body) >= 2:
            n["vlan"] = struct.unpack("!H", body[:2])[0] or None
        elif kind == 3 and len(body) >= 3 and len(n["vlans"]) < 64:
            n["vlans"].append({"id": struct.unpack("!H", body[:2])[0], "name": text(body[3:3 + body[2]], 40)})
    elif oui == b"\x00\x12\x0f":                     # IEEE 802.3: the port itself
        if kind == 1 and len(body) >= 5:
            n["speed"] = MAU.get(struct.unpack("!H", body[3:5])[0], "")
        elif kind == 2 and len(body) >= 3:
            n["poe"] = _poe_dot3(body)
        elif kind == 4 and len(body) >= 2:
            n["mtu"] = struct.unpack("!H", body[:2])[0]
    elif oui == b"\x00\x12\xbb":                     # LLDP-MED: phones and power
        if kind == 2 and len(body) >= 4:
            policy = struct.unpack("!I", body[:4])[0]
            if body[0] == 1 and not policy >> 23 & 1:
                n["voice_vlan"] = policy >> 9 & 0xFFF or None
        elif kind == 4 and len(body) >= 3 and not n["poe"]:
            n["poe"] = {"class": None, "watts": struct.unpack("!H", body[1:3])[0] / 10, "on": True, "source": "LLDP-MED"}
        elif kind == 10:
            n["model"] = text(body, 80)


MAU = {10: "10 Mb/s half duplex", 11: "10 Mb/s full duplex", 15: "100 Mb/s half duplex", 16: "100 Mb/s full duplex",
       29: "1000 Mb/s half duplex", 30: "1000 Mb/s full duplex", 54: "10 Gb/s full duplex",
       109: "2.5 Gb/s full duplex", 110: "5 Gb/s full duplex"}


def _poe_dot3(body: bytes) -> dict | None:
    support = body[0]
    if not support & 1 or not support & 2:           # not a port that gives power
        return None
    poe = {"class": body[2] - 1 if 1 <= body[2] <= 5 else None, "watts": None, "on": bool(support & 4),
           "source": "LLDP"}
    if len(body) >= 8:
        poe["watts"] = struct.unpack("!H", body[6:8])[0] / 10 or None
    if len(body) >= 18 and 1 <= body[17] & 15 <= 8:  # 802.3bt says the class again, past 4
        poe["class"] = body[17] & 15
    return poe


# CDP -----------------------------------------------------------------------------------


def parse_cdp(frame: bytes) -> dict | None:
    if len(frame) < 26 or frame[14:22] != CDP_SNAP:
        return None
    n, at = _neighbour("CDP", frame[6:12]), 26
    n["ttl"] = frame[23]
    while at + 4 <= len(frame):
        kind, size = struct.unpack("!HH", frame[at:at + 4])
        if size < 4:
            break
        body = frame[at + 4:at + size]
        if len(body) < size - 4:
            break
        at += size
        if kind == 1:
            n["name"] = n["chassis"] = text(body)
        elif kind in (2, 0x16) and not n["address"] and len(body) >= 13:
            # A count, then for each: the protocol's kind, its length and value, the address's length and value.
            skip = 4 + 2 + body[5]
            size_ = struct.unpack("!H", body[skip:skip + 2])[0] if len(body) >= skip + 2 else 0
            if size_ == 4 and len(body) >= skip + 6:
                n["address"] = socket.inet_ntoa(body[skip + 2:skip + 6])
        elif kind == 3:
            n["port"] = text(body)
        elif kind == 4 and len(body) >= 4:
            bits = struct.unpack("!I", body[:4])[0]
            n["does"] = list(dict.fromkeys(name for bit, name in CDP_CAPABILITIES.items() if bits >> bit & 1))
        elif kind == 5:
            n["about"] = text(body, 400)
        elif kind == 6:
            n["model"] = text(body, 80)
        elif kind == 0x0A and len(body) >= 2:
            n["vlan"] = struct.unpack("!H", body[:2])[0] or None
        elif kind == 0x0B and body:
            n["speed"] = "Full duplex" if body[0] else "Half duplex"
        elif kind == 0x0E and len(body) >= 3:
            n["voice_vlan"] = struct.unpack("!H", body[1:3])[0] or None
        elif kind == 0x1A and len(body) >= 8:
            watts = struct.unpack("!I", body[4:8])[0] / 1000
            if 0 < watts < 200:
                n["poe"] = {"class": None, "watts": watts, "on": True, "source": "CDP"}
    return n if n["name"] or n["port"] else None


# DHCP ------------------------------------------------------------------------------------


def _checksum(data: bytes) -> int:
    if len(data) % 2:
        data += b"\0"
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def dhcp_discover(mac: bytes, xid: int) -> bytes:
    """Asks which DHCP servers there are. Nothing is requested afterwards, so no lease is taken."""
    bootp = struct.pack("!BBBBIHH", 1, 1, 6, 0, xid, 0, 0x8000) + b"\0" * 16 + mac.ljust(16, b"\0") + b"\0" * 192
    bootp += b"\x63\x82\x53\x63" + b"\x35\x01\x01" + b"\x37\x06\x01\x03\x06\x0f\x33\x36" + b"\xff"
    bootp = bootp.ljust(300, b"\0")
    udp = struct.pack("!HHHH", 68, 67, 8 + len(bootp), 0) + bootp
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), xid & 0xFFFF, 0, 64, 17, 0, b"\0" * 4, b"\xff" * 4)
    ip = ip[:10] + struct.pack("!H", _checksum(ip)) + ip[12:]
    return BROADCAST + mac + struct.pack("!H", ETH_IP) + ip + udp


def parse_offer(frame: bytes, xid: int) -> dict | None:
    """A DHCP offer for our question: which server, and what it would hand out."""
    if len(frame) < 14 + 20 + 8 + 240 or frame[12:14] != b"\x08\x00" or frame[23] != 17:
        return None
    ihl = (frame[14] & 15) * 4
    udp = 14 + ihl
    if frame[udp + 2:udp + 4] != b"\x00\x44":
        return None
    b = frame[udp + 8:]
    if len(b) < 240 or b[0] != 2 or struct.unpack("!I", b[4:8])[0] != xid or b[236:240] != b"\x63\x82\x53\x63":
        return None
    options, at = {}, 240
    while at + 1 < len(b) and b[at] != 255:
        if b[at] == 0:
            at += 1
            continue
        options[b[at]] = b[at + 2:at + 2 + b[at + 1]]
        at += 2 + b[at + 1]
    if options.get(53) != b"\x02":
        return None

    def addresses(code: int) -> list[str]:
        raw = options.get(code, b"")
        return [socket.inet_ntoa(raw[i:i + 4]) for i in range(0, len(raw) - 3, 4)][:4]
    server = (addresses(54) or [socket.inet_ntoa(frame[26:30])])[0]
    return {"server": server, "mac": mac_text(frame[6:12]), "offers": socket.inet_ntoa(b[16:20]),
            "routers": addresses(3), "dns": addresses(6)}


# Filters ----------------------------------------------------------------------------------


def _filter(*code: tuple[int, int, int, int]) -> list[tuple[int, int, int, int]]:
    return list(code)


LDH, LDB, LDW, JEQ, RET = 0x28, 0x30, 0x20, 0x15, 0x06
AD_VLAN_PRESENT = 0xFFFFF000 + 48     # the kernel takes the tag off and says here that there was one

# LLDP, ARP and CDP: a few frames a second at most, on any network.
HEAR = _filter((LDH, 0, 0, 12), (JEQ, 4, 0, ETH_LLDP), (JEQ, 3, 0, ETH_ARP),
               (LDW, 0, 0, 0), (JEQ, 1, 0, 0x01000CCC), (RET, 0, 0, 0), (RET, 0, 0, 1600))
# Only the start of a tagged frame: the tag is all that is wanted.
TAGGED = _filter((LDB, 0, 0, AD_VLAN_PRESENT), (JEQ, 1, 0, 0), (RET, 0, 0, 64), (RET, 0, 0, 0))
# UDP to port 68 without IP options.
OFFERS = _filter((LDH, 0, 0, 12), (JEQ, 0, 5, ETH_IP), (LDB, 0, 0, 23), (JEQ, 0, 3, 17), (LDH, 0, 0, 36),
                 (JEQ, 0, 1, 68), (RET, 0, 0, 1600), (RET, 0, 0, 0))


def attach(sock: socket.socket, code: list[tuple[int, int, int, int]]) -> None:
    import ctypes
    raw = ctypes.create_string_buffer(b"".join(struct.pack("HBBI", *c) for c in code))
    sock.setsockopt(socket.SOL_SOCKET, SO_ATTACH_FILTER, struct.pack("HL", len(code), ctypes.addressof(raw)))


def open_raw(iface: str, code: list[tuple[int, int, int, int]], groups: tuple[bytes, ...] = ()) -> socket.socket:
    """A raw socket on one interface. Needs CAP_NET_RAW: PermissionError without it."""
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, 0)      # protocol 0: nothing arrives until the filter is on
    try:
        attach(s, code)
        s.setsockopt(SOL_PACKET, PACKET_AUXDATA, 1)
        s.bind((iface, ETH_ALL))
        index = socket.if_nametoindex(iface)
        for group in groups:
            s.setsockopt(SOL_PACKET, PACKET_ADD_MEMBERSHIP, struct.pack("iHH8s", index, PACKET_MR_MULTICAST, 6, group))
        s.setblocking(False)
    except BaseException:
        s.close()
        raise
    return s


def receive(sock: socket.socket) -> tuple[bytes, int | None, int]:
    """The next frame, the VLAN it was tagged with (None for no tag) and the kind the kernel gave it."""
    data, extra, _flags, address = sock.recvmsg(2048, 256)
    vlan = None
    for level, kind, raw in extra:
        if level == SOL_PACKET and kind == PACKET_AUXDATA and len(raw) >= 20:
            status, _len, _snap, _mac, _net, tci, _tpid = struct.unpack("IIIHHHH", raw[:20])
            if status & TP_STATUS_VLAN_VALID:
                vlan = tci & 0xFFF
    return data, vlan, address[2] if len(address) > 2 else 0
