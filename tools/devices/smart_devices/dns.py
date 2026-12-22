"""mDNS, as much of it as asking a network for its smart devices takes.

Answers come from strangers: names are bounded, a compression pointer may only point back, and a record that
does not parse is left out.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import struct

SERVICES = ("_shelly._tcp", "_esphomelib._tcp", "_wled._tcp", "_http._tcp", "_tasmota._tcp", "_mqtt._tcp")


class DnsError(Exception):
    pass


def words(raw: bytes | str, most: int) -> str:
    t = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
    return " ".join("".join(c if c.isprintable() else " " for c in t).split())[:most]


def questions(names=SERVICES) -> bytes:
    body = b"".join(b"".join(bytes([len(p)]) + p.encode() for p in f"{n}.local".split(".")) + b"\0" + struct.pack("!HH", 12, 1) for n in names)
    return struct.pack("!6H", 0, 0, len(names), 0, 0, 0) + body


def read_name(data: bytes, at: int) -> tuple[str, int]:
    labels, end, floor, size = [], None, at, 0
    while True:
        if at >= len(data):
            raise DnsError
        n = data[at]
        if n & 0xC0 == 0xC0:
            if at + 1 >= len(data):
                raise DnsError
            to = (n & 0x3F) << 8 | data[at + 1]
            end = at + 2 if end is None else end
            if to >= floor:                     # only backwards, so a loop cannot form
                raise DnsError
            at = floor = to
            continue
        if n & 0xC0:
            raise DnsError
        at += 1
        if n == 0:
            return ".".join(labels), end if end is not None else at
        size += n + 1
        if size > 255 or at + n > len(data):
            raise DnsError
        labels.append(data[at:at + n].decode("utf-8", "replace"))
        at += n


def records(data: bytes) -> list[tuple[str, int, object]]:
    """The records of an answer that are of use here: (name, type, value)."""
    if len(data) < 12 or not data[2] & 0x80:    # a question, not an answer
        return []
    counts, at, out = struct.unpack("!4H", data[4:12]), 12, []
    try:
        for _ in range(min(counts[0], 64)):
            at = read_name(data, at)[1] + 4
        for _ in range(min(sum(counts[1:]), 400)):
            name, at = read_name(data, at)
            kind, _cls, _ttl, size = struct.unpack("!HHIH", data[at:at + 10])
            at += 10
            raw = data[at:at + size]
            if len(raw) < size:
                break
            if kind == 1 and size == 4:
                out.append((name, kind, socket.inet_ntoa(raw)))
            elif kind == 33 and size > 6:
                out.append((name, kind, (struct.unpack("!H", raw[4:6])[0], read_name(data, at + 6)[0])))
            elif kind == 16:
                table, p = {}, 0
                while p < len(raw) and len(table) < 40:
                    k, _, v = raw[p + 1:p + 1 + raw[p]].partition(b"=")
                    if k:
                        table[words(k, 40).lower()] = words(v, 160)
                    p += 1 + raw[p]
                out.append((name, kind, table))
            at += size
    except (DnsError, struct.error):
        pass
    return out


def private(a: ipaddress.IPv4Address) -> bool:
    """An address that belongs to no one outside a network of its own. The documentation's networks count, which
    the demo's devices live in and no house has."""
    return a.is_private and not (a.is_loopback or a.is_link_local or a.is_multicast or a.is_unspecified or a.is_reserved) and int(a) >> 24 != 0


def is_lan(ip: str) -> bool:
    """An address a device in a house can have: a private one, and not a network's first or last."""
    try:
        a = ipaddress.IPv4Address(ip)
    except ValueError:
        return False
    return private(a) and int(a) & 0xFF not in (0, 255)


class Book:
    """What the answers of one search add up to, by address."""

    def __init__(self, router: str = "") -> None:
        self.router = router                    # it may repeat what devices on its other networks say
        self.a: dict[str, str] = {}
        self.srv: dict[str, tuple[int, str]] = {}
        self.txt: dict[str, dict] = {}
        self.source: dict[str, str] = {}
        self.seen: set[int] = set()

    def packet(self, data: bytes, source: str) -> None:
        mark = hash((data, source))
        if mark in self.seen or len(self.seen) > 20000:
            return
        self.seen.add(mark)
        for name, kind, value in records(data):
            if len(self.a) + len(self.srv) + len(self.txt) > 6000:
                return
            if kind == 1 and is_lan(value):
                self.a[name.lower()] = value
            elif kind == 33:
                self.srv[name] = value
                self.source.setdefault(name, source)
            elif kind == 16:
                self.txt[name] = value
                self.source.setdefault(name, source)

    def by_address(self) -> dict[str, dict]:
        """{ip: {"host": name, "services": {type: {"name", "port", "txt"}}}}, from a device's own address record or,
        without one, from who sent the answer."""
        out: dict[str, dict] = {}
        for full in {**self.srv, **self.txt}:
            m = re.match(r"^(.+)\.(_[A-Za-z0-9-]+\._tcp)\.local$", full, re.S)
            if not m:
                continue
            srv = self.srv.get(full)
            ip = self.a.get(srv[1].lower()) if srv else None
            if not ip and not (srv and srv[1].lower() in self.a) and is_lan(self.source.get(full, "")) and self.source[full] != self.router:
                ip = self.source[full]
            if not ip:
                continue
            here = out.setdefault(ip, {"host": words(srv[1].removesuffix(".local"), 63) if srv else "", "services": {}})
            here["services"][m.group(2).lower()] = {"name": words(m.group(1), 80), "port": srv[0] if srv else 0, "txt": self.txt.get(full, {})}
        return out
