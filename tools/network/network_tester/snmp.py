"""Asking switches and routers about themselves with SNMP: versions 1, 2c and 3, reading only.

The messages are BER, written and read by hand here because only four kinds of request are needed. Version 3 signs with
MD5, SHA-1 or SHA-2 and encrypts with AES-128 (RFC 3414, 3826, 7860); older DES is not offered. An answer is bounded
and checked before anything in it is used: whoever answers is not trusted to be the switch."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import itertools
import os
import socket
import struct
import time

GET, NEXT, RESPONSE, BULK, REPORT = 0xA0, 0xA1, 0xA2, 0xA5, 0xA8
AUTHS = {"MD5": ("md5", 12, 64), "SHA": ("sha1", 12, 64), "SHA-224": ("sha224", 16, 64), "SHA-256": ("sha256", 24, 64), "SHA-384": ("sha384", 32, 128), "SHA-512": ("sha512", 48, 128)}
ERRORS = {1: "The answer is too big.", 2: "It does not have that.", 5: "It reported an error.", 6: "It does not allow that.", 16: "It does not allow that."}
REPORTS = {"1.3.6.1.6.3.15.1.1.1.0": "It does not offer that level of security.", "1.3.6.1.6.3.15.1.1.3.0": "It does not know that user name.", "1.3.6.1.6.3.15.1.1.4.0": "It did not recognise itself in the request.",
           "1.3.6.1.6.3.15.1.1.5.0": "The authentication password or method is wrong.", "1.3.6.1.6.3.15.1.1.6.0": "The privacy password or method is wrong."}
MOST_ROWS = 20000


class SnmpError(Exception):
    """What to tell the person."""


class NoAnswer(SnmpError):
    pass


# BER -------------------------------------------------------------------------------------------------------


def tlv(tag: int, body: bytes) -> bytes:
    n = len(body)
    if n < 128:
        return bytes((tag, n)) + body
    size = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes((tag, 0x80 | len(size))) + size + body


def integer(n: int, tag: int = 2) -> bytes:
    return tlv(tag, n.to_bytes(n.bit_length() // 8 + 1, "big", signed=True))


def oid(text: str) -> bytes:
    p = [int(x) for x in text.strip(".").split(".")]
    out = bytearray()
    for n in [p[0] * 40 + p[1], *p[2:]]:
        part = [n & 127]
        while n := n >> 7:
            part.append(n & 127 | 128)
        out += bytes(reversed(part))
    return tlv(6, bytes(out))


def take(data: bytes, at: int = 0) -> tuple[int, bytes, int]:
    """(tag, body, where the next one starts)"""
    if at + 2 > len(data):
        raise ValueError("short")
    tag, n, at = data[at], data[at + 1], at + 2
    if n & 128:
        k = n & 127
        if not 1 <= k <= 4 or at + k > len(data):
            raise ValueError("length")
        n, at = int.from_bytes(data[at:at + k], "big"), at + k
    if at + n > len(data):
        raise ValueError("short")
    return tag, data[at:at + n], at + n


def parts(data: bytes) -> list[tuple[int, bytes]]:
    out, at = [], 0
    while at < len(data):
        tag, body, at = take(data, at)
        out.append((tag, body))
    return out


def oid_text(body: bytes) -> str:
    nums, n = [], 0
    for b in body:
        n = n << 7 | b & 127
        if n > 1 << 40:
            raise ValueError("oid")
        if not b & 128:
            nums.append(n)
            n = 0
    if not nums:
        raise ValueError("oid")
    first = min(nums[0] // 40, 2)
    return ".".join(map(str, [first, nums[0] - 40 * first, *nums[1:]]))


def value(tag: int, body: bytes):
    """int, bytes, an OID as text, an address as text, or None for "there is no such thing"."""
    if tag == 2:
        return int.from_bytes(body, "big", signed=True)
    if tag in (0x41, 0x42, 0x43, 0x46, 0x47):
        return int.from_bytes(body, "big")
    if tag == 6:
        return oid_text(body)
    if tag == 0x40 and len(body) == 4:
        return socket.inet_ntoa(body)
    if tag in (5, 0x80, 0x81, 0x82):
        return None
    return bytes(body)


def pdu(kind: int, ident: int, oids: list[str], repeat: int = 0) -> bytes:
    binds = b"".join(tlv(0x30, oid(o) + b"\x05\x00") for o in oids)
    return tlv(kind, integer(ident) + integer(0) + integer(repeat if kind == BULK else 0) + tlv(0x30, binds))


def read_pdu(tag: int, body: bytes) -> dict:
    ident, status, index, binds = parts(body)[:4]
    out = []
    for _, one in parts(binds[1]):
        (t, name), (vt, raw) = parts(one)[:2]
        out.append((oid_text(name), value(vt, raw), vt))
    return {"kind": tag, "id": value(*ident), "error": value(*status), "index": value(*index), "binds": out}


# Version 3 ----------------------------------------------------------------------------------------------------


def key_of(password: str, engine: bytes, auth: str) -> bytes:
    """The password made into this device's key (RFC 3414, A.2)."""
    name, raw = AUTHS[auth][0], password.encode()
    whole = hashlib.new(name, (raw * (1048576 // len(raw) + 1))[:1048576]).digest()
    return hashlib.new(name, whole + engine + whole).digest()


def _aes(key: bytes, iv: bytes, data: bytes, back: bool) -> bytes:
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        try:
            from cryptography.hazmat.decrepit.ciphers.modes import CFB
        except ImportError:
            CFB = modes.CFB  # noqa: N806
    except ImportError:
        raise SnmpError("Encryption is not on this device. Install the tool again from the DDT console.") from None
    c = Cipher(algorithms.AES(key[:16]), CFB(iv))
    way = c.decryptor() if back else c.encryptor()
    return way.update(data) + way.finalize()


class Client:
    """One device. login: {"version": "1" | "2c" | "3", "community"} or {"user", "auth", "auth_password", "privacy", "privacy_password"}."""

    def __init__(self, host: str, login: dict, port: int = 161, timeout: float = 1.5, tries: int = 3) -> None:
        self.host, self.login, self.port, self.timeout, self.tries = host, login, port, timeout, tries
        self.version = login.get("version", "2c")
        self.ids = itertools.count(int.from_bytes(os.urandom(3), "big") + 1)
        self.engine, self.boots, self.engine_time, self.at = b"", 0, 0, 0.0
        self.sock: socket.socket | None = None
        self.keys: tuple[bytes, bytes] = (b"", b"")

    async def __aenter__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setblocking(False)
        self.sock.connect((self.host, self.port))
        try:
            if self.version == "3":
                await self._meet()
        except BaseException:
            self.sock.close()
            raise
        return self

    async def __aexit__(self, *_) -> None:
        self.sock.close()

    async def _exchange(self, make, ident: int) -> dict:
        """Send, and wait for the answer to this very request."""
        loop = asyncio.get_running_loop()
        for _ in range(self.tries):
            try:
                await loop.sock_sendall(self.sock, make())
                end = loop.time() + self.timeout
                while (left := end - loop.time()) > 0:
                    raw = await asyncio.wait_for(loop.sock_recv(self.sock, 65535), left)
                    try:
                        got = self._open(raw)
                    except (ValueError, IndexError, TypeError):
                        continue
                    if got and (got["id"] == ident or got["kind"] == REPORT):
                        return got
            except asyncio.TimeoutError:
                continue
            except ConnectionRefusedError:
                raise NoAnswer("SNMP is off on this device: it refuses the port.") from None
            except OSError:
                raise NoAnswer("This device cannot be reached.") from None
        raise NoAnswer("It does not answer SNMP. It may be off, set for other addresses only, or the community is wrong." if self.version != "3" else "It does not answer SNMP version 3.")

    def _open(self, raw: bytes) -> dict | None:
        tag, body, _ = take(raw)
        p = parts(body)
        if self.version != "3":
            return read_pdu(*p[2]) if p[2][0] == RESPONSE and value(*p[0]) == (0 if self.version == "1" else 1) else None
        head, security, data = parts(p[1][1]), parts(take(p[2][1])[1]), p[3]
        flags = head[2][1][0]
        engine, boots, when, user, signature, salt = security[0][1], value(*security[1]), value(*security[2]), security[3][1], security[4][1], security[5][1]
        auth, privacy = self.login.get("auth"), self.login.get("privacy")
        if flags & 1:
            size = AUTHS[auth][1] if auth else 0
            if not auth or len(signature) != size or user != self.login["user"].encode():
                return None
            at = raw.find(signature)
            if at < 0 or not hmac.compare_digest(hmac.new(self.keys[0], raw[:at] + bytes(size) + raw[at + size:], AUTHS[auth][0]).digest()[:size], signature):
                return None
        plain = data[1]
        if flags & 2:
            if not privacy or len(salt) != 8:
                return None
            plain = _aes(self.keys[1], struct.pack("!II", boots, when) + salt, data[1], True)
            plain = take(plain)[1]
        scoped = parts(plain) if data[0] == 0x30 or flags & 2 else []
        got = read_pdu(*scoped[2])
        if got["kind"] != REPORT and auth and not flags & 1:           # an answer that is not signed when we asked for signatures
            return None
        if not self.engine or got["kind"] == REPORT:
            self.engine = self.engine or engine
            if boots or when:
                self.boots, self.engine_time, self.at = boots, when, time.monotonic()
        return got

    def _wrap(self, kind: int, ident: int, oids: list[str], repeat: int) -> bytes:
        data = pdu(kind, ident, oids, repeat)
        if self.version != "3":
            return tlv(0x30, integer(0 if self.version == "1" else 1) + tlv(4, str(self.login.get("community") or "public").encode()) + data)
        auth = self.login.get("auth") if self.keys[0] else None
        privacy = self.login.get("privacy") if self.keys[1] else None
        flags = 4 | bool(auth) | (2 if privacy else 0)
        when = self.engine_time + int(time.monotonic() - self.at) if self.at else 0
        scoped, salt = tlv(0x30, tlv(4, self.engine) + tlv(4, b"") + data), b""
        if privacy:
            salt = os.urandom(8)
            scoped = tlv(4, _aes(self.keys[1], struct.pack("!II", self.boots, when) + salt, scoped, False))
        size = AUTHS[auth][1] if auth else 0
        user = self.login["user"].encode() if self.engine else b""

        def whole(signature: bytes) -> bytes:
            security = tlv(0x30, tlv(4, self.engine) + integer(self.boots) + integer(when) + tlv(4, user) + tlv(4, signature) + tlv(4, salt))
            return tlv(0x30, integer(3) + tlv(0x30, integer(ident) + integer(65507) + tlv(4, bytes((flags,))) + integer(3)) + tlv(4, security) + scoped)
        if not auth:
            return whole(b"")
        blank = whole(bytes(size))
        return whole(hmac.new(self.keys[0], blank, AUTHS[auth][0]).digest()[:size])

    async def _meet(self) -> None:
        """Version 3 starts by asking who the device is and what time it thinks it is."""
        ident = next(self.ids)
        await self._exchange(lambda: self._wrap(GET, ident, [], 0), ident)
        if not 5 <= len(self.engine) <= 32:
            raise SnmpError("It answers version 3 in a way that makes no sense.")
        auth, privacy = self.login.get("auth"), self.login.get("privacy")
        if auth:
            both = await asyncio.to_thread(lambda: (key_of(self.login["auth_password"], self.engine, auth), key_of(self.login["privacy_password"], self.engine, auth) if privacy else b""))
            self.keys = both

    async def ask(self, kind: int, oids: list[str], repeat: int = 0) -> dict:
        for again in range(3):
            ident = next(self.ids)
            got = await self._exchange(lambda i=ident: self._wrap(kind, i, oids, repeat), ident)
            if got["kind"] != REPORT:
                return got
            why = got["binds"][0][0] if got["binds"] else ""
            if why == "1.3.6.1.6.3.15.1.1.2.0" and again < 2:            # its clock moved on: it said the right time, ask again
                continue
            raise SnmpError(REPORTS.get(why, "It refuses the request."))
        raise SnmpError("Its clock and ours do not agree.")

    async def get(self, *oids: str) -> list:
        got = await self.ask(GET, list(oids))
        if got["error"]:
            if self.version == "1" and got["error"] == 2 and len(oids) > 1:     # version 1 refuses the lot when one is missing
                return [(await self.get(o))[0] for o in oids]
            if got["error"] == 2:
                return [None] * len(oids)
            raise SnmpError(ERRORS.get(got["error"], "It reported an error."))
        by = {name: v for name, v, _ in got["binds"]}
        return [by.get(o) for o in oids]

    async def walk(self, root: str, most: int = MOST_ROWS) -> dict[str, object]:
        """Everything under one place, as {what follows the root: value}."""
        out: dict[str, object] = {}
        at, under = root, root + "."
        last = tuple(map(int, root.split(".")))
        while len(out) < most:
            got = await self.ask(NEXT if self.version == "1" else BULK, [at], 25)
            if got["error"]:
                break
            for name, v, tag in got["binds"]:
                here = tuple(map(int, name.split(".")))
                if not name.startswith(under) or tag == 0x82 or here <= last:       # the end, or a device that goes in circles
                    return out
                out[name[len(under):]], at, last = v, name, here
            if not got["binds"]:
                break
        return out

    async def table(self, root: str, *columns: int) -> dict[str, dict[int, object]]:
        """Some columns of a table, by row."""
        out: dict[str, dict[int, object]] = {}
        for c in columns:
            for row, v in (await self.walk(f"{root}.{c}")).items():
                out.setdefault(row, {})[c] = v
        return out


def text(v) -> str:
    if v is None:
        return ""
    raw = v if isinstance(v, bytes) else str(v).encode()
    return " ".join("".join(c if c.isprintable() else " " for c in raw.rstrip(b"\0").decode("utf-8", "replace")).split())[:200]


def mac(v) -> str:
    return v.hex(":") if isinstance(v, bytes) and len(v) == 6 else ""
