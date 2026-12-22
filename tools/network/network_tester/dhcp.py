"""Getting an address by DHCP, step by step, with the time of each and everything the server said.

The system's own client says at the end that it worked or not. Here the four messages are sent and read one by one, so
that the page can say which one is missing. Pure functions over bytes, and one exchange over a raw socket."""

from __future__ import annotations

import asyncio
import secrets
import socket
import struct
import time

from . import wire

DISCOVER, OFFER, REQUEST, DECLINE, ACK, NAK, RELEASE = 1, 2, 3, 4, 5, 6, 7
WANT = bytes([1, 3, 6, 15, 26, 28, 42, 43, 51, 54, 58, 59, 66, 67, 119, 121, 150])
NAMES = {1: "Subnet Mask", 3: "Router", 6: "DNS Servers", 15: "Domain", 26: "Largest Packet", 28: "Broadcast", 42: "Time Servers", 43: "Vendor Options", 51: "Lease", 54: "DHCP Server", 66: "Boot Server",
         67: "Boot File", 119: "Search Domains", 121: "Routes", 150: "Phone Configuration Server"}


def message(kind: int, mac: bytes, xid: int, options: dict[int, bytes] | None = None, client: str = "0.0.0.0", server_mac: bytes = wire.BROADCAST, to: str = "255.255.255.255") -> bytes:  # noqa: S104
    more = b"".join(bytes([k, len(v)]) + v for k, v in (options or {}).items())
    bootp = struct.pack("!BBBBIHH", 1, 1, 6, 0, xid, 0, 0x8000 if client == "0.0.0.0" else 0) + socket.inet_aton(client) + b"\0" * 12 + mac.ljust(16, b"\0") + b"\0" * 192  # noqa: S104
    bootp += b"\x63\x82\x53\x63" + bytes([53, 1, kind]) + bytes([61, 7, 1]) + mac + more
    if kind in (DISCOVER, REQUEST):
        bootp += bytes([55, len(WANT)]) + WANT + bytes([60, 3]) + b"DDT"
    bootp = (bootp + b"\xff").ljust(300, b"\0")
    udp = struct.pack("!HHHH", 68, 67, 8 + len(bootp), 0) + bootp
    head = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), xid & 0xFFFF, 0, 64, 17, 0, socket.inet_aton(client), socket.inet_aton(to))
    head = head[:10] + struct.pack("!H", wire._checksum(head)) + head[12:]
    return server_mac + mac + struct.pack("!H", wire.ETH_IP) + head + udp


def parse(frame: bytes, xid: int) -> dict | None:
    """An answer to our question: {"kind", "address", "server", "mac", "options": {number: bytes}}."""
    if len(frame) < 14 + 28 + 240 or frame[12:14] != b"\x08\x00" or frame[23] != 17:
        return None
    b = frame[14 + (frame[14] & 15) * 4 + 8:]
    if len(b) < 240 or b[0] != 2 or struct.unpack("!I", b[4:8])[0] != xid or b[236:240] != b"\x63\x82\x53\x63":
        return None
    options, at = {}, 240
    while at + 1 < len(b) and b[at] != 255:
        if not b[at]:
            at += 1
            continue
        body = b[at + 2:at + 2 + b[at + 1]]
        if len(body) < b[at + 1]:
            break
        options[b[at]] = options.get(b[at], b"") + body
        at += 2 + b[at + 1]
    if len(options.get(53, b"")) != 1:
        return None
    server = addresses(options.get(54, b"")) or [socket.inet_ntoa(frame[26:30])]
    return {"kind": options[53][0], "address": socket.inet_ntoa(b[16:20]), "server": server[0], "mac": wire.mac_text(frame[6:12]), "relay": socket.inet_ntoa(b[24:28]).replace("0.0.0.0", ""), "options": options}  # noqa: S104


def addresses(raw: bytes) -> list[str]:
    return [socket.inet_ntoa(raw[i:i + 4]) for i in range(0, len(raw) - 3, 4)][:8]


def seconds(raw: bytes) -> int | None:
    return struct.unpack("!I", raw)[0] if len(raw) == 4 else None


def lease(got: dict) -> dict:
    """What was handed out, as values."""
    o = got["options"]
    mask = (addresses(o.get(1, b"")) or ["255.255.255.0"])[0]
    prefix = bin(struct.unpack("!I", socket.inet_aton(mask))[0]).count("1")
    return {"ip": got["address"], "mask": mask, "prefix": prefix, "gateway": (addresses(o.get(3, b"")) or [""])[0], "dns": addresses(o.get(6, b"")), "server": got["server"], "server_mac": got["mac"], "relay": got["relay"],
            "seconds": seconds(o.get(51, b"")), "domain": wire.text(o.get(15, b""), 80), "ntp": addresses(o.get(42, b"")), "mtu": struct.unpack("!H", o[26])[0] if len(o.get(26, b"")) == 2 else None, "rows": rows(o)}


def rows(options: dict[int, bytes]) -> list[list[str]]:
    """Every option that means something to a person."""
    out = []
    for k, name in NAMES.items():
        raw = options.get(k)
        if not raw:
            continue
        if k in (1, 3, 6, 28, 42, 54, 150):
            value = ", ".join(addresses(raw))
        elif k == 51:
            value = duration(seconds(raw))
        elif k == 26 and len(raw) == 2:
            value = f"{struct.unpack('!H', raw)[0]} bytes"
        elif k == 121:
            value = ", ".join(routes(raw))
        elif k in (43, 119):
            value = raw[:32].hex(" ")
        else:
            value = wire.text(raw, 120)
        if value:
            out.append([name, value])
    return out


def routes(raw: bytes) -> list[str]:
    """Option 121 (RFC 3442): a prefix, as many bytes of the network as it needs, and the router."""
    out, at = [], 0
    while at < len(raw) and len(out) < 12:
        prefix = raw[at]
        n = (prefix + 7) // 8
        if prefix > 32 or at + 1 + n + 4 > len(raw):
            break
        out.append(f"{socket.inet_ntoa(raw[at + 1:at + 1 + n].ljust(4, bytes(1)))}/{prefix} by {socket.inet_ntoa(raw[at + 1 + n:at + 5 + n])}")
        at += 5 + n
    return out


def duration(s: int | None) -> str:
    if s is None:
        return ""
    if s == 0xFFFFFFFF:
        return "For ever"
    return f"{s // 86400} days" if s >= 172800 else f"{s / 3600:g} hours" if s >= 7200 and not s % 1800 else f"{s // 60} minutes" if s >= 120 else f"{s} seconds"


async def ask(iface: str, mac: bytes, wait: float = 10.0) -> dict:
    """The whole exchange: {"ok", "lease", "offers", "offer_ms", "ack_ms", "stage", "says"}. Sets nothing."""
    out = {"ok": False, "lease": None, "offers": [], "offer_ms": None, "ack_ms": None, "stage": "discover", "says": ""}
    s = wire.open_raw(iface, wire.OFFERS)
    loop, xid = asyncio.get_running_loop(), secrets.randbits(32)

    async def until(kinds: tuple[int, ...], end: float, server: str = "") -> dict | None:
        while loop.time() < end:
            try:
                frame, vlan, _ = wire.receive(s)
            except BlockingIOError:
                await asyncio.sleep(0.003)
                continue
            got = None if vlan else parse(frame, xid)
            if got and got["kind"] in kinds and (not server or got["server"] == server):
                return got
        return None
    try:
        t0, offer = time.perf_counter(), None
        for pause in (2.0, 3.0, wait):                     # asked again when nothing comes: a new port may still be closed by the switch
            s.send(message(DISCOVER, mac, xid))
            sent = time.perf_counter()
            offer = await until((OFFER,), min(loop.time() + pause, loop.time() + wait - (sent - t0)))
            if offer or time.perf_counter() - t0 >= wait:
                break
        if not offer:
            out["says"] = "No DHCP server answers."
            return out
        out.update(offer_ms=round((time.perf_counter() - sent) * 1000, 1), stage="request")
        out["offers"] = [{"server": offer["server"], "mac": offer["mac"], "address": offer["address"]}]
        t1, answer = time.perf_counter(), None
        want = {50: socket.inet_aton(offer["address"]), 54: socket.inet_aton(offer["server"])}
        for _ in range(3):
            s.send(message(REQUEST, mac, xid, want))
            answer = await until((ACK, NAK), loop.time() + 2, offer["server"])
            if answer:
                break
        if not answer:
            out["says"] = f"The server at {offer['server']} offers an address and then does not confirm it."
        elif answer["kind"] == NAK:
            out["says"] = f"The server at {offer['server']} took its offer back."
        else:
            out.update(ok=True, stage="", ack_ms=round((time.perf_counter() - t1) * 1000, 1), lease=lease(answer), says=f"{answer['address']} from {answer['server']}")
        return out
    finally:
        s.close()


def release(iface: str, mac: bytes, got: dict) -> None:
    """Give the address back, so that a test does not use up a small range."""
    try:
        with wire.open_raw(iface, wire.OFFERS) as s:
            s.send(message(RELEASE, mac, secrets.randbits(32), {54: socket.inet_aton(got["server"])}, got["ip"], wire.mac_bytes(got["server_mac"]), got["server"]))
    except (OSError, ValueError, KeyError):
        pass
