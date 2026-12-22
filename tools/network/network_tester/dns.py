"""DNS, small and by hand: questions, answers in words, and the same messages for mDNS and NetBIOS.

The system's resolver hides which server answered and how long it took, which
is what a tester is asked. Replies come from strangers: names are bounded, a
compression pointer may only point back, and a record that does not parse is
left out.
"""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import random
import socket
import struct
import time

TYPES = {"A": 1, "NS": 2, "CNAME": 5, "SOA": 6, "PTR": 12, "MX": 15, "TXT": 16, "AAAA": 28, "SRV": 33, "NAPTR": 35,
         "DS": 43, "DNSKEY": 48, "TLSA": 52, "SVCB": 64, "HTTPS": 65, "CAA": 257, "ANY": 255}
NAMES = {v: k for k, v in TYPES.items()}
CODES = {0: "OK", 1: "The server could not read the question", 2: "The server failed to find out",
         3: "There is no such name", 4: "The server does not do this kind of question", 5: "The server refuses to answer"}
MAX_RECORDS = 400


class DnsError(Exception):
    pass


def pack_name(name: str) -> bytes:
    out = b""
    for label in name.rstrip(".").split(".") if name.rstrip(".") else []:
        try:
            raw = label.encode("ascii") if label.isascii() else label.encode("idna")
        except UnicodeError:
            raise DnsError("That is not a name DNS can look up") from None
        if not 1 <= len(raw) <= 63:
            raise DnsError("Each part of a name is 1 to 63 characters")
        out += bytes([len(raw)]) + raw
    if len(out) > 254:
        raise DnsError("That name is too long")
    return out + b"\0"


def question(name: str, kind: int, qid: int = 0, recurse: bool = True, unicast: bool = False,
             edns: bool = False) -> bytes:
    head = struct.pack("!6H", qid, 0x0100 if recurse else 0, 1, 0, 0, 1 if edns else 0)
    out = head + pack_name(name) + struct.pack("!HH", kind, 0x8001 if unicast else 1)
    return out + (b"\0" + struct.pack("!HHIH", 41, 1232, 0, 0) if edns else b"")


def read_name(data: bytes, at: int) -> tuple[str, int]:
    """The name at a place, and where the message goes on. Labels keep their dots escaped as spaces do in mDNS."""
    labels, end, floor, size = [], None, at, 0
    while True:
        if at >= len(data):
            raise DnsError("The answer ends early")
        n = data[at]
        if n & 0xC0 == 0xC0:
            if at + 1 >= len(data):
                raise DnsError("The answer ends early")
            to = (n & 0x3F) << 8 | data[at + 1]
            if end is None:
                end = at + 2
            if to >= floor:                 # only backwards, so a loop cannot form
                raise DnsError("The answer points at itself")
            at = floor = to
            continue
        if n & 0xC0:
            raise DnsError("The answer has a label nobody defines")
        at += 1
        if n == 0:
            break
        size += n + 1
        if size > 255 or at + n > len(data):
            raise DnsError("The answer has a name that is too long")
        labels.append(data[at:at + n].decode("utf-8", "replace"))
        at += n
    return ".".join(labels), end if end is not None else at


def _strings(raw: bytes) -> list[str]:
    out, at = [], 0
    while at < len(raw):
        n = raw[at]
        out.append(raw[at + 1:at + 1 + n].decode("utf-8", "replace"))
        at += 1 + n
    return out


def _value(kind: int, data: bytes, at: int, size: int):
    raw = data[at:at + size]
    if kind == 1 and size == 4:
        return socket.inet_ntoa(raw)
    if kind == 28 and size == 16:
        return str(ipaddress.IPv6Address(raw))
    if kind in (2, 5, 12):
        return read_name(data, at)[0]
    if kind == 15:
        return {"priority": struct.unpack("!H", raw[:2])[0], "host": read_name(data, at + 2)[0]}
    if kind == 16:
        return _strings(raw)
    if kind == 33:
        priority, weight, port = struct.unpack("!HHH", raw[:6])
        return {"priority": priority, "weight": weight, "port": port, "host": read_name(data, at + 6)[0]}
    if kind == 6:
        server, at = read_name(data, at)
        mail, at = read_name(data, at)
        serial, refresh, _retry, _expire, least = struct.unpack("!5I", data[at:at + 20])
        return {"server": server, "mail": mail, "serial": serial, "refresh": refresh, "minimum": least}
    if kind == 257 and size > 2:
        return {"critical": bool(raw[0] & 128), "tag": raw[2:2 + raw[1]].decode("ascii", "replace"),
                "value": raw[2 + raw[1]:].decode("utf-8", "replace")}
    if kind in (64, 65):
        return {"priority": struct.unpack("!H", raw[:2])[0], "host": read_name(data, at + 2)[0]}
    if kind == 43:
        tag, algorithm, digest = struct.unpack("!HBB", raw[:4])
        return f"{tag} {algorithm} {digest} {raw[4:].hex()}"
    if kind == 48:
        flags, protocol, algorithm = struct.unpack("!HBB", raw[:4])
        return f"{flags} {protocol} {algorithm} {base64.b64encode(raw[4:]).decode()}"
    if kind == 52:
        return f"{raw[0]} {raw[1]} {raw[2]} {raw[3:].hex()}"
    if kind == 35:
        order, preference = struct.unpack("!HH", raw[:4])
        parts, p = [], 4
        for _ in range(3):
            parts.append(raw[p + 1:p + 1 + raw[p]].decode("utf-8", "replace"))
            p += 1 + raw[p]
        return f'{order} {preference} "{parts[0]}" "{parts[1]}" "{parts[2]}" {read_name(data, at + p)[0]}'
    return raw.hex()


def parse(data: bytes) -> dict:
    """{id, response, code, truncated, authoritative, questions, answers, more}: answers are {name, type, ttl, value}."""
    if len(data) < 12:
        raise DnsError("The answer ends early")
    qid, flags, qd, an, ns, ar = struct.unpack("!6H", data[:12])
    at, questions = 12, []
    for _ in range(min(qd, 64)):
        name, at = read_name(data, at)
        if at + 4 > len(data):
            raise DnsError("The answer ends early")
        questions.append({"name": name, "type": struct.unpack("!H", data[at:at + 2])[0]})
        at += 4
    sections: list[list[dict]] = [[], [], []]
    for which, count in enumerate((an, ns, ar)):
        for _ in range(min(count, MAX_RECORDS)):
            try:
                name, at = read_name(data, at)
                kind, cls, ttl, size = struct.unpack("!HHIH", data[at:at + 10])
            except (DnsError, struct.error):
                return _message(qid, flags, questions, sections)
            at += 10
            if at + size > len(data):
                return _message(qid, flags, questions, sections)
            if kind != 41 and cls & 0x7FFF == 1:
                try:
                    sections[which].append({"name": name, "type": kind, "ttl": ttl,
                                            "value": _value(kind, data, at, size)})
                except (DnsError, struct.error, IndexError, ValueError):
                    pass
            at += size
    return _message(qid, flags, questions, sections)


def _message(qid: int, flags: int, questions: list, sections: list) -> dict:
    return {"id": qid, "response": bool(flags & 0x8000), "code": flags & 15, "truncated": bool(flags & 0x200),
            "authoritative": bool(flags & 0x400), "questions": questions, "answers": sections[0],
            "authority": sections[1], "more": sections[2]}


def reverse_name(ip: str) -> str:
    return ipaddress.ip_address(ip).reverse_pointer


def is_local_name(name: str) -> bool:
    """A name that means something only on this network, which no outside service should be told."""
    n = name.rstrip(".").lower()
    return "." not in n or n.endswith((".local", ".lan", ".home", ".internal", ".localdomain", ".home.arpa",
                                       ".intranet", ".corp", ".private", ".test", ".invalid", ".localhost"))


# Asking ---------------------------------------------------------------------------------


class _Datagrams(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.got: asyncio.Queue = asyncio.Queue(maxsize=64)

    def datagram_received(self, data, addr):
        if not self.got.full():
            self.got.put_nowait((data, addr))

    def error_received(self, exc):
        if not self.got.full():
            self.got.put_nowait((exc, None))


def udp_socket(family: int = socket.AF_INET, device: str = "") -> socket.socket:
    s = socket.socket(family, socket.SOCK_DGRAM)
    s.setblocking(False)
    if device:
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, device.encode())
        except OSError:
            pass
    return s


async def ask(server: str, name: str, kind: int, timeout: float = 2.5, device: str = "", tries: int = 2,
              port: int = 53) -> dict:
    """One question to one server: its parsed answer with "ms", or DnsError in words."""
    family = socket.AF_INET6 if ":" in server else socket.AF_INET
    loop = asyncio.get_running_loop()
    qid = random.SystemRandom().randrange(65536)
    message = question(name, kind, qid, edns=True)
    s = udp_socket(family, device)
    protocol = _Datagrams()
    try:
        s.connect((server, port))           # the kernel then drops answers from anyone else
        transport, _ = await loop.create_datagram_endpoint(lambda: protocol, sock=s)
    except OSError:
        s.close()
        raise DnsError("There is no way to reach that server from here") from None
    try:
        for _ in range(tries):
            t0 = time.perf_counter()
            transport.sendto(message)
            left = timeout
            while left > 0:
                try:
                    data, _addr = await asyncio.wait_for(protocol.got.get(), left)
                except asyncio.TimeoutError:
                    break
                ms = (time.perf_counter() - t0) * 1000
                left = timeout - ms / 1000
                if isinstance(data, Exception):
                    raise DnsError("Nothing answers DNS at that address")
                try:
                    got = parse(data)
                except DnsError:
                    continue
                if got["id"] != qid or not got["response"]:
                    continue
                if got["truncated"]:
                    got = await _ask_tcp(server, question(name, kind, qid), timeout, port) or got
                return {**got, "ms": round(ms, 1)}
        raise DnsError("The server did not answer")
    finally:
        transport.close()


async def _ask_tcp(server: str, message: bytes, timeout: float, port: int) -> dict | None:
    writer = None
    try:
        async with asyncio.timeout(timeout):
            reader, writer = await asyncio.open_connection(server, port)
            writer.write(struct.pack("!H", len(message)) + message)
            size = struct.unpack("!H", await reader.readexactly(2))[0]
            return parse(await reader.readexactly(size))
    except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, DnsError):
        return None
    finally:
        if writer:
            writer.close()


def values(answer: dict, kind: int) -> list:
    return [r["value"] for r in answer["answers"] if r["type"] == kind]


# NetBIOS ----------------------------------------------------------------------------------


NBSTAT = struct.pack("!6H", 0, 0, 1, 0, 0, 0) + b"\x20CK" + b"A" * 30 + b"\0" + struct.pack("!HH", 0x21, 1)


def parse_nbstat(data: bytes) -> dict | None:
    """A Windows or Samba machine's own name and workgroup, from its answer to a status question."""
    at = 12 + 34 + 10
    if len(data) < at + 1 or not data[2] & 0x80:
        return None
    count, at, name, group = data[at], at + 1, "", ""
    for _ in range(min(count, 32)):
        row = data[at:at + 18]
        if len(row) < 18:
            break
        at += 18
        words = "".join(chr(c) if 32 <= c < 127 else "" for c in row[:15]).strip()
        is_group = bool(row[16] & 0x80)
        if row[15] == 0 and not is_group and not name:
            name = words
        elif row[15] == 0 and is_group and not group:
            group = words
    return {"name": name, "group": group} if name else None
