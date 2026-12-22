"""Asking a network who is on it: mDNS, SSDP, WS-Discovery and NetBIOS.

One question to the group each, a few seconds of listening, and then nothing:
no socket stays open between sweeps. A network that repeats mDNS between its
VLANs can carry hundreds of copies a second, so a packet already read is
skipped by its hash. Everything here is text from strangers.
"""

from __future__ import annotations

import asyncio
import html
import ipaddress
import re
import socket
import struct
import time
from urllib.parse import unquote, urlsplit

from . import dns
from .wire import text

MDNS, SSDP, WSD = ("224.0.0.251", 5353), ("239.255.255.250", 1900), ("239.255.255.250", 3702)
# What to ask for by name; _services finds the rest.
SERVICES = ("_services._dns-sd._udp", "_http._tcp", "_esphomelib._tcp", "_shelly._tcp", "_wled._tcp",
            "_home-assistant._tcp", "_googlecast._tcp", "_hap._tcp", "_airplay._tcp", "_raop._tcp", "_sonos._tcp",
            "_ipp._tcp", "_ipps._tcp", "_printer._tcp", "_pdl-datastream._tcp", "_smb._tcp", "_ssh._tcp",
            "_workstation._tcp", "_device-info._tcp", "_hue._tcp", "_matter._tcp", "_matterc._udp", "_meshcop._udp",
            "_axis-video._tcp", "_nvstream._tcp", "_companion-link._tcp", "_spotify-connect._tcp", "_mqtt._tcp",
            "_octoprint._tcp", "_androidtvremote2._tcp", "_plexmediasvr._tcp", "_iperf3._tcp", "_afpovertcp._tcp",
            "_nut._tcp", "_adisk._tcp")
MSEARCH = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 2\r\n"
           "ST: ssdp:all\r\n\r\n").encode()
WSD_PROBE = ('<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
             'xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
             'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery"><s:Header>'
             '<a:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</a:Action>'
             '<a:MessageID>urn:uuid:{id}</a:MessageID>'
             '<a:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</a:To></s:Header>'
             '<s:Body><d:Probe/></s:Body></s:Envelope>')


def _questions(names: tuple[str, ...]) -> bytes:
    body = b"".join(dns.pack_name(f"{n}.local") + struct.pack("!HH", 12, 1) for n in names)
    return struct.pack("!6H", 0, 0, len(names), 0, 0, 0) + body


def txt_table(strings: list[str]) -> dict[str, str]:
    out = {}
    for s in strings[:40]:
        k, _, v = s.partition("=")
        if k:
            out[text(k.encode(), 40).lower()] = text(v.encode(), 160)
    return out


class MdnsBook:
    """What the mDNS answers of one sweep add up to, by address."""

    def __init__(self, subnet: str, router: str = "") -> None:
        self.net = ipaddress.ip_network(subnet, strict=False)
        self.router = router            # it may repeat what devices on its other networks say
        self.elsewhere: set[str] = set()
        self.a: dict[str, str] = {}
        self.srv: dict[str, dict] = {}
        self.txt: dict[str, dict] = {}
        self.source: dict[str, str] = {}
        self.types: set[str] = set()
        self.seen: set[int] = set()

    def _here(self, ip: str) -> bool:
        try:
            return ipaddress.ip_address(ip) in self.net
        except ValueError:
            return False

    def packet(self, data: bytes, source: str) -> None:
        mark = hash((data, source))
        if mark in self.seen or len(self.seen) > 20000:
            return
        self.seen.add(mark)
        if len(data) < 12 or not data[2] & 0x80:          # somebody else's question
            return
        try:
            message = dns.parse(data)
        except dns.DnsError:
            return
        for r in message["answers"] + message["more"]:
            name, kind, value = r["name"], r["type"], r["value"]
            if len(self.srv) + len(self.a) + len(self.txt) > 6000:
                return
            if kind == 1 and self._here(value):
                self.a[name.lower()] = value
            elif kind == 1 and len(self.elsewhere) < 2000:
                self.elsewhere.add(name.lower())
            elif kind == 33 and isinstance(value, dict):
                self.srv[name] = value
                self.source.setdefault(name, source)
            elif kind == 16 and isinstance(value, list):
                self.txt[name] = txt_table(value)
                self.source.setdefault(name, source)
            elif kind == 12 and name.lower().startswith("_services._dns-sd.") and len(self.types) < 200:
                self.types.add(str(value))

    def by_address(self) -> dict[str, dict]:
        """{ip: {"host": name, "services": [{type, name, port, txt}]}}"""
        out: dict[str, dict] = {}
        for host, ip in self.a.items():
            out.setdefault(ip, {"host": "", "services": []})["host"] = text(host.removesuffix(".local").encode(), 63)
        for full in {**self.srv, **self.txt}:
            m = re.match(r"^(?:(.*)\.)?(_[A-Za-z0-9-]+\._(?:tcp|udp))\.local$", full, re.S)
            if not m or not m.group(1):
                continue
            srv = self.srv.get(full)
            ip = self.a.get(srv["host"].lower()) if srv else None
            told = self.source.get(full, "")
            if not ip and told != self.router and self._here(told) and not (srv and srv["host"].lower() in self.elsewhere):
                ip = told
            if not ip:
                continue
            here = out.setdefault(ip, {"host": "", "services": []})
            if len(here["services"]) < 40:
                here["services"].append({"type": m.group(2).lower(), "name": text(m.group(1).encode(), 80),
                                         "port": srv["port"] if srv else None, "txt": self.txt.get(full, {})})
        for v in out.values():
            v["services"].sort(key=lambda s: (s["type"], s["name"]))
        return out


class _Listen(asyncio.DatagramProtocol):
    def __init__(self, took) -> None:
        self.took = took

    def datagram_received(self, data, addr):
        self.took(data[:9000], addr[0])

    def error_received(self, exc):
        pass


def _group_socket(ip: str, group: str = "", port: int = 0) -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setblocking(False)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 0)
        if group:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
            s.bind((group, port))
            s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(group) + socket.inet_aton(ip))
        else:
            s.bind((ip, 0))
    except BaseException:
        s.close()
        raise
    return s


async def _heard(sock: socket.socket, took, sends: list[tuple[float, bytes, tuple]], seconds: float) -> None:
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(lambda: _Listen(took), sock=sock)
    try:
        t0 = loop.time()
        for at, data, to in sends:
            await asyncio.sleep(max(0.0, at - (loop.time() - t0)))
            transport.sendto(data, to)
        await asyncio.sleep(max(0.0, seconds - (loop.time() - t0)))
    finally:
        transport.close()


async def mdns(ip: str, subnet: str, router: str = "", seconds: float = 6.0) -> dict[str, dict]:
    book = MdnsBook(subnet, router)
    asks = [_questions(SERVICES[i:i + 12]) for i in range(0, len(SERVICES), 12)]
    # Three times: a question or its answer is easily lost on Wi-Fi, and nobody repeats either.
    sends = [(at + 0.15 * i, q, MDNS) for at in (0.0, 1.2, 3.4) for i, q in enumerate(asks)]
    socks = []
    # The group socket hears what is said to everyone. Answers to a question from another
    # port come straight back, which some devices do better. Bound to the group's address,
    # it never takes a packet meant for the system's own mDNS service.
    for group, port in ((MDNS[0], MDNS[1]), ("", 0)):
        try:
            socks.append(_group_socket(ip, group, port))
        except OSError:
            pass
    await asyncio.gather(*(_heard(s, book.packet, sends if i == len(socks) - 1 else [], seconds)
                           for i, s in enumerate(socks)), return_exceptions=True)
    return book.by_address()


def parse_ssdp(data: bytes) -> dict | None:
    lines = data.decode("utf-8", "replace").split("\r\n")
    if not lines[0].startswith("HTTP/1.1 200"):
        return None
    head = {}
    for line in lines[1:40]:
        k, _, v = line.partition(":")
        head[k.strip().lower()] = v.strip()
    return {"location": head.get("location", "")[:300], "server": text(head.get("server", "").encode(), 120),
            "kind": text(head.get("st", "").encode(), 120)}


async def ssdp(ip: str, seconds: float = 3.0) -> dict[str, dict]:
    """{ip: {"server", "kinds", "locations"}}"""
    out: dict[str, dict] = {}

    def took(data: bytes, source: str) -> None:
        got = parse_ssdp(data)
        if not got or len(out) > 1000:
            return
        d = out.setdefault(source, {"server": "", "kinds": [], "locations": []})
        d["server"] = d["server"] or got["server"]
        if got["kind"] and got["kind"] not in d["kinds"] and len(d["kinds"]) < 30:
            d["kinds"].append(got["kind"])
        if got["location"] and got["location"] not in d["locations"] and len(d["locations"]) < 3:
            d["locations"].append(got["location"])
    try:
        await _heard(_group_socket(ip), took, [(0, MSEARCH, SSDP), (0.4, MSEARCH, SSDP)], seconds)
    except OSError:
        pass
    return out


def local_part(url: str) -> tuple[int, str] | None:
    """The port and path of an address a device gave for itself. Its host is not used: it may name anyone."""
    try:
        parts = urlsplit(url)
        port = parts.port or 80
    except ValueError:
        return None
    if parts.scheme != "http" or not 1 <= port <= 65535:
        return None
    return port, (parts.path or "/") + (f"?{parts.query}" if parts.query else "")


def xml_words(body: str, *tags: str) -> dict[str, str]:
    """The first of each tag, whatever its prefix. No XML parser: this is a stranger's document."""
    out = {}
    for tag in tags:
        m = re.search(rf"<(?:[A-Za-z0-9_]+:)?{tag}(?:\s[^>]{{0,200}})?>([^<]{{1,300}})<", body)
        if m:
            out[tag] = text(html.unescape(m.group(1)).encode(), 120)
    return out


def parse_wsd(data: bytes) -> dict | None:
    body = data.decode("utf-8", "replace")
    if "ProbeMatch" not in body:
        return None
    words = xml_words(body, "Types", "Scopes", "XAddrs")
    scopes = re.findall(r"onvif://www\.onvif\.org/(name|hardware|type|location)/(\S{1,120})", body)
    said: dict[str, str] = {}
    for k, v in scopes:
        said.setdefault(k, text(unquote(v.split("<")[0]).encode(), 80))
    return {"types": words.get("Types", ""), "name": said.get("name", ""), "model": said.get("hardware", ""),
            "onvif": "NetworkVideo" in words.get("Types", "") or bool(scopes)}


async def wsd(ip: str, seconds: float = 2.5) -> dict[str, dict]:
    import uuid
    out: dict[str, dict] = {}

    def took(data: bytes, source: str) -> None:
        got = parse_wsd(data)
        if got and len(out) < 1000:
            out.setdefault(source, got)
    try:
        await _heard(_group_socket(ip), took, [(0, WSD_PROBE.format(id=uuid.uuid4()).encode(), WSD)], seconds)
    except OSError:
        pass
    return out


async def netbios(ip: str, targets: list[str], seconds: float = 1.5) -> dict[str, dict]:
    out: dict[str, dict] = {}

    def took(data: bytes, source: str) -> None:
        got = dns.parse_nbstat(data)
        if got and source in wanted:
            out[source] = got
    wanted = set(targets[:1024])
    try:
        s = _group_socket(ip)
        await _heard(s, took, [(0.004 * i, dns.NBSTAT, (t, 137)) for i, t in enumerate(sorted(wanted))],
                     seconds + 0.004 * len(wanted))
    except OSError:
        pass
    return out


# ARP without a raw socket ---------------------------------------------------------------


async def nudge(ip: str, targets: list[str], rate: float = 400.0) -> None:
    """One empty packet to each address makes the kernel ask who has it; its own table then holds the answers."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setblocking(False)
    try:
        s.bind((ip, 0))
        t0 = time.monotonic()
        for i, t in enumerate(targets):
            try:
                s.sendto(b"", (t, 9))
            except OSError:
                pass
            ahead = i / rate - (time.monotonic() - t0)
            if ahead > 0.02:
                await asyncio.sleep(ahead)
    except OSError:
        pass
    finally:
        s.close()
