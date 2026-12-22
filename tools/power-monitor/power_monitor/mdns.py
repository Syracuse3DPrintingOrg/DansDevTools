"""Asks the network which smart plugs are on it: a small mDNS (RFC 6762) browser, standard library only.

Two sockets on each interface: one on port 5353, shared with avahi, for
devices that answer everybody, and one of its own for those that answer
whoever asked. Everything heard is untrusted: packets are parsed with bounds,
and names are only ever shown or matched, never run.
"""

from __future__ import annotations

import fcntl
import re
import select
import socket
import struct
import time
from pathlib import Path

GROUP, PORT = "224.0.0.251", 5353
A, PTR, TXT, SRV = 1, 12, 16, 33
SKIP = re.compile(r"^(lo|docker|veth|br-|virbr|tun|tap|wg|tailscale|zt)")


def _name(data: bytes, at: int) -> tuple[str, int]:
    """A name at an offset, following compression, and where the reading goes on."""
    labels, end, hops = [], None, 0
    while True:
        if at >= len(data):
            raise ValueError("name runs past the packet")
        n = data[at]
        if n & 0xC0 == 0xC0:
            if at + 1 >= len(data) or hops > 20:
                raise ValueError("bad pointer")
            end = end if end is not None else at + 2
            at, hops = (n & 0x3F) << 8 | data[at + 1], hops + 1
            continue
        if n & 0xC0 or len(labels) > 40:
            raise ValueError("bad label")
        at += 1
        if not n:
            return ".".join(labels), end if end is not None else at
        labels.append(data[at:at + n].decode("utf-8", "replace").replace(".", "\\."))
        at += n


def parse(data: bytes) -> list[tuple[str, int, object]]:
    """The answers in a packet: [(name, type, value)]. A broken packet gives what came before the break."""
    out: list[tuple[str, int, object]] = []
    try:
        _id, flags, questions, answers, authority, extra = struct.unpack(">6H", data[:12])
        if not flags & 0x8000:
            return out
        at = 12
        for _ in range(min(questions, 50)):
            _q, at = _name(data, at)
            at += 4
        for _ in range(min(answers + authority + extra, 300)):
            name, at = _name(data, at)
            kind, _cls, _ttl, size = struct.unpack(">HHIH", data[at:at + 10])
            at += 10
            body = data[at:at + size]
            if len(body) < size:
                break
            if kind == A and size == 4:
                out.append((name, A, socket.inet_ntoa(body)))
            elif kind == PTR:
                out.append((name, PTR, _name(data, at)[0]))
            elif kind == SRV and size > 6:
                out.append((name, SRV, (_name(data, at + 6)[0], struct.unpack(">H", body[4:6])[0])))
            elif kind == TXT:
                txt, i = {}, 0
                while i < size and len(txt) < 40:
                    n = body[i]
                    key, _, value = body[i + 1:i + 1 + n].decode("utf-8", "replace").partition("=")
                    if key:
                        txt[key.lower()[:40]] = value[:200]
                    i += 1 + n
                out.append((name, TXT, txt))
            at += size
    except (ValueError, struct.error, IndexError):
        pass
    return out


def question(names: list[tuple[str, int]]) -> bytes:
    out = struct.pack(">6H", 0, 0, len(names), 0, 0, 0)
    for name, kind in names:
        for label in re.split(r"(?<!\\)\.", name):
            raw = label.replace("\\.", ".").encode()[:63]
            out += bytes([len(raw)]) + raw
        out += b"\0" + struct.pack(">HH", kind, 1)
    return out


def addresses(root: Path = Path("/sys/class/net")) -> list[str]:
    """This machine's own IPv4 addresses on real interfaces."""
    out = []
    try:
        names = sorted(p.name for p in root.iterdir() if not SKIP.match(p.name))
    except OSError:
        return out
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        for name in names:
            try:
                got = fcntl.ioctl(sock.fileno(), 0x8915, struct.pack("256s", name.encode()[:15]))    # SIOCGIFADDR
                out.append(socket.inet_ntoa(got[20:24]))
            except OSError:
                pass          # no address: not in use
    return out


def _sockets() -> tuple[list[socket.socket], list[socket.socket]]:
    own, shared = [], []
    for addr in addresses():
        for port, into in ((0, own), (PORT, shared)):
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                if port:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                    sock.bind(("", port))
                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(GROUP) + socket.inet_aton(addr))
                else:
                    sock.bind((addr, 0))
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(addr))
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
                sock.setblocking(False)
                into.append(sock)
            except OSError:
                sock.close()
    return own, shared


class Heard:
    """What has been heard, put together into services."""

    def __init__(self, types: list[str]) -> None:
        self.types = [t.rstrip(".") for t in types]
        self.names: dict[str, str] = {}       # instance -> type
        self.srv: dict[str, tuple[str, int]] = {}
        self.txt: dict[str, dict] = {}
        self.a: dict[str, str] = {}

    def take(self, data: bytes) -> None:
        for name, kind, value in parse(data[:9000]):
            if kind == PTR and name in self.types and len(self.names) < 300:
                self.names[value] = name
            elif kind == SRV:
                self.srv[name] = value
            elif kind == TXT:
                self.txt[name] = value
            elif kind == A and len(self.a) < 600:
                self.a[name.lower()] = value

    def missing(self) -> list[tuple[str, int]]:
        ask = [(n, SRV) for n in self.names if n not in self.srv]
        ask += [(host, A) for host, _port in (self.srv[n] for n in self.names if n in self.srv) if host.lower() not in self.a]
        return ask[:20]

    def services(self) -> list[dict]:
        out = []
        for full, kind in sorted(self.names.items()):
            host, port = self.srv.get(full, ("", 0))
            address = self.a.get(host.lower(), "")
            if address:
                out.append({"type": kind.split(".")[0], "name": full[:-len(kind) - 1].replace("\\.", ".")[:80], "host": host.rstrip("."),
                            "port": port, "address": address, "txt": self.txt.get(full, {})})
        return out


def browse(types: list[str], seconds: float = 4.0) -> list[dict]:
    """[{"type", "name", "host", "port", "address", "txt"}] for services such as _shelly._tcp.local.

    Small devices miss a question on Wi-Fi, and answer only the first of several in a packet. So each
    type is asked about in a packet of its own, and all of them again a few times.
    """
    heard = Heard(types)
    own, shared = _sockets()
    socks = own + shared
    if not socks:
        return []
    try:
        start = time.monotonic()
        asks = [start + seconds * part for part in (0, 0.12, 0.3, 0.52, 0.75)]
        while (now := time.monotonic()) < start + seconds:
            if asks and now >= asks[0]:
                asks.pop(0)
                packet = [question([(t, PTR)]) for t in heard.types]
                if heard.missing():
                    packet.append(question(heard.missing()))
                for sock in socks:
                    for data in packet:
                        try:
                            sock.sendto(data, (GROUP, PORT))
                        except OSError:
                            pass
            for sock in select.select(socks, [], [], 0.1)[0]:
                try:
                    heard.take(sock.recv(9000))
                except OSError:
                    pass
        return heard.services()
    finally:
        for sock in socks:
            sock.close()
