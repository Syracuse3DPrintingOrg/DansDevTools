"""Every socket this tool opens to a smart device.

carry() takes one request there and back; it does not judge it. Only door.py calls it, and door.py is where a
request that changes something is let through or not (tests/test_door.py holds both to that). Addresses are the
literal private ones a device was found at, never a name out of an answer, and a redirect is never followed.
"""

from __future__ import annotations

import asyncio
import base64
import fcntl
import hashlib
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import struct
import zlib
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote

from . import dns
from .asks import Ask

PROC = Path("/proc")
AGENT = "ddt-smart-devices"
KASA_PORT, KASA_NEW, GOVEE_ASK, GOVEE_HEAR, GOVEE_DO = 9999, 20002, 4001, 4002, 4003
GOVEE_SCAN = json.dumps({"msg": {"cmd": "scan", "data": {"account_topic": "reserve"}}}, separators=(",", ":"))


class At(NamedTuple):
    ip: str
    port: int = 80
    tls: bool = False

    @property
    def origin(self) -> str:
        return f"{'https' if self.tls else 'http'}://{self.ip}:{self.port}"

    @property
    def page(self) -> str:
        port = "" if self.port == (443 if self.tls else 80) else f":{self.port}"
        return f"{'https' if self.tls else 'http'}://{self.ip}{port}/"


class Trouble(Exception):
    """With a sentence to show."""


class NoAnswer(Trouble):
    pass


class Closed(NoAnswer):
    """Nothing listens there, though the address answers."""


class NeedsPassword(Trouble):
    def __init__(self, wrong: bool = False, server: str = "") -> None:
        super().__init__("The password this tool has for it is wrong. Type it again." if wrong else "It asks for a password.")
        self.wrong, self.server = wrong, server


class Moved(Trouble):
    """It sends plain requests on to its encrypted port."""

    def __init__(self, port: int) -> None:
        super().__init__("It answers only over an encrypted connection.")
        self.port = port


class Reply(NamedTuple):
    status: int
    headers: dict
    body: bytes

    def text(self) -> str:
        return self.body.decode("utf-8", "replace")

    def json(self):
        try:
            return json.loads(self.body)
        except (ValueError, RecursionError):
            return None


# Signing in ---------------------------------------------------------------------------------------


class Signer:
    """HTTP Basic and Digest (MD5 and SHA-256), whichever the device asks for, remembered for its address."""

    def __init__(self) -> None:
        self.asked: dict[str, dict] = {}

    def challenge(self, origin: str, header: str) -> None:
        scheme, _, rest = header.partition(" ")
        if scheme.lower() == "digest":
            got = {k.lower(): a or b for k, a, b in re.findall(r'([A-Za-z]+)\s*=\s*(?:"([^"]*)"|([^\s,]+))', rest[:2000])}
            if got.get("nonce") is not None and got.get("algorithm", "MD5").upper() in ("MD5", "SHA-256"):
                self.asked[origin] = {"how": "digest", "nc": 0, **got}
                return
        self.asked[origin] = {"how": "basic"}

    def header(self, origin: str, ask: Ask, user: str, secret: str) -> str:
        c = self.asked.get(origin)
        if not c:
            return ""
        if c["how"] == "basic":
            return "Basic " + base64.b64encode(f"{user}:{secret}".encode()).decode()
        c["nc"] += 1
        h = lambda t: (hashlib.sha256 if c.get("algorithm", "").upper() == "SHA-256" else hashlib.md5)(t.encode()).hexdigest()    # noqa: E731
        realm, nonce, uri, nc, cn = c.get("realm", ""), c["nonce"], ask.target(), f"{c['nc']:08x}", secrets.token_hex(8)
        one, two = h(f"{user}:{realm}:{secret}"), h(f"{ask.method}:{uri}")
        qop = "auth" if "auth" in c.get("qop", "") else ""
        answer = h(f"{one}:{nonce}:{nc}:{cn}:auth:{two}") if qop else h(f"{one}:{nonce}:{two}")
        out = f'Digest username="{user}", realm="{realm}", nonce="{nonce}", uri="{uri}", response="{answer}"'
        out += f', algorithm={c["algorithm"]}' if c.get("algorithm") else ""
        out += f', opaque="{c["opaque"]}"' if c.get("opaque") else ""
        return out + (f', qop=auth, nc={nc}, cnonce="{cn}"' if qop else "")


# This device's own network --------------------------------------------------------------------------


def _read(path: Path) -> str:
    try:
        return path.read_text()
    except (OSError, UnicodeDecodeError):
        return ""


def network() -> dict:
    """The network this device is in: {iface, ip, subnet, router}, empty without one. The one with the way out."""
    best = None
    for line in _read(PROC / "net/route").splitlines()[1:]:
        f = line.split()
        if len(f) > 7 and f[1] == "00000000" and int(f[3], 16) & 2 and (best is None or int(f[6]) < best[0]):
            best = (int(f[6]), f[0], socket.inet_ntoa(struct.pack("=I", int(f[2], 16))))
    if not best:
        return {}

    def ask(code: int) -> str:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                return socket.inet_ntoa(fcntl.ioctl(s.fileno(), code, struct.pack("256s", best[1].encode()[:15]))[20:24])
            except OSError:
                return ""
    ip, mask = ask(0x8915), ask(0x891B)
    if not ip or not mask:
        return {}
    return {"iface": best[1], "ip": ip, "subnet": str(ipaddress.ip_network(f"{ip}/{mask}", strict=False)), "router": best[2]}


def macs() -> dict[str, str]:
    """The kernel's own table: address to MAC, for those that answered."""
    out = {}
    for line in _read(PROC / "net/arp").splitlines()[1:]:
        f = line.split()
        if len(f) == 6 and int(f[2], 16) & 2 and f[3] != "00:00:00:00:00:00":
            out[f[0]] = f[3].replace(":", "").lower()
    return out


# TP-Link's scrambling ------------------------------------------------------------------------------


def scramble(text: str) -> bytes:
    key, out = 171, bytearray()
    for b in text.encode():
        key ^= b
        out.append(key)
    return bytes(out)


def unscramble(raw: bytes) -> str:
    key, out = 171, bytearray()
    for b in raw:
        out.append(key ^ b)
        key = b
    return out.decode("utf-8", "replace")


class _Hear(asyncio.DatagramProtocol):
    def __init__(self, took) -> None:
        self.took = took

    def datagram_received(self, data, addr):
        self.took(data[:9000], addr[0])

    def error_received(self, exc):
        pass


def _socket(ip: str, port: int = 0, group: str = "", broadcast: bool = False) -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setblocking(False)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if broadcast:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 0)
        # Bound to the group's address, it never takes a packet meant for the system's own mDNS service.
        s.bind((group or ip, port))
        if group:
            s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(group) + socket.inet_aton(ip))
    except BaseException:
        s.close()
        raise
    return s


async def _talk(sock: socket.socket, took, sends: list[tuple[float, bytes, tuple]], seconds: float) -> None:
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(lambda: _Hear(took), sock=sock)
    try:
        t0 = loop.time()
        for at, data, to in sends:
            await asyncio.sleep(max(0.0, at - (loop.time() - t0)))
            transport.sendto(data, to)
        await asyncio.sleep(max(0.0, seconds - (loop.time() - t0)))
    finally:
        transport.close()


class Wire:
    """The real network. pretend.World answers the same calls with devices that are made up."""

    def __init__(self, loopback: bool = False) -> None:
        self.loopback = loopback                # tests only: fakes that listen on this machine
        self.signer = Signer()
        self.govee_lock = asyncio.Lock()        # its answers all come to one port

    def network(self) -> dict:
        return network()

    def macs(self) -> dict[str, str]:
        return macs()

    def _fits(self, ip: str) -> None:
        if not dns.is_lan(ip) and not (self.loopback and ip == "127.0.0.1"):
            raise Trouble("Only an address on a private network can be a smart device.")

    # One request ------------------------------------------------------------------------------------

    async def carry(self, at: At, ask: Ask, auth: tuple[str, str] | None = None, told=None) -> Reply:
        """One request and its answer. told(done, of) hears how an upload gets on."""
        self._fits(at.ip)
        if ask.kind == "kasa":
            return await self._kasa(at.ip, ask)
        if ask.kind == "govee":
            return await self._govee(at.ip, ask)
        if ask.kind == "espota":
            return await self._espota(at, ask, auth, told)
        got = await self._http(at, ask, auth, told)
        if got.status == 401 and auth and got.headers.get("www-authenticate"):
            old = self.signer.asked.get(at.origin)
            self.signer.challenge(at.origin, got.headers["www-authenticate"])
            fresh = self.signer.asked[at.origin]
            # Once more when the device had not been asked yet or its challenge had run out, never to guess again.
            if not old or fresh["how"] == "digest":
                got = await self._http(at, ask, auth, told)
        if got.status == 401 or ask.kind == "tasmota" and b"Need user=" in got.body[:200]:
            raise NeedsPassword(bool(auth), got.headers.get("server", ""))
        return got

    async def _open(self, at: At, timeout: float) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        context = None
        if at.tls:                              # a device's own certificate, which nobody signed
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        try:
            async with asyncio.timeout(min(timeout, 5.0)):
                return await asyncio.open_connection(at.ip, at.port, ssl=context, limit=65536)
        except (TimeoutError, asyncio.TimeoutError):
            raise NoAnswer("It does not answer.") from None
        except ConnectionRefusedError:
            raise Closed("Its address answers, but not to this kind of request.") from None
        except (OSError, ssl.SSLError):
            raise NoAnswer("It does not answer.") from None

    def _head(self, at: At, ask: Ask, auth: tuple[str, str] | None, more: list[str]) -> bytes:
        target = ask.target()
        lines = [f"Host: {at.ip}" + ("" if at.port in (80, 443) else f":{at.port}"), f"User-Agent: {AGENT}", "Accept: */*", *more]
        if auth:
            if ask.kind == "tasmota" and ask.path == "/cm":     # the way every version of it knows
                target += "&" + "&".join(f"{k}={quote(v, safe='')}" for k, v in (("user", auth[0]), ("password", auth[1])))
            elif sign := self.signer.header(at.origin, ask, *auth):
                lines.append(f"Authorization: {sign}")
        return "\r\n".join([f"{ask.method} {target} HTTP/1.1", *lines, "", ""]).encode("latin-1")

    async def _http(self, at: At, ask: Ask, auth, told) -> Reply:
        body = ask.body
        more = ["Connection: close"]
        if body is not None:
            more += [f"Content-Type: {ask.mime or 'application/octet-stream'}", f"Content-Length: {len(body)}"]
        elif ask.method != "GET":
            more.append("Content-Length: 0")
        reader, writer = await self._open(at, ask.timeout)
        try:
            async with asyncio.timeout(ask.timeout):
                writer.write(self._head(at, ask, auth, more))
                for i in range(0, len(body or b""), 8192):
                    writer.write(body[i:i + 8192])
                    await writer.drain()
                    if told:
                        told(min(i + 8192, len(body)), len(body))
                status, headers = await _status(reader)
                if status in (301, 302, 307, 308):
                    m = re.match(r"https://([0-9.]+)(?::([0-9]{1,5}))?(?:/|$)", headers.get("location", ""))
                    if m and m.group(1) == at.ip and not at.tls:
                        raise Moved(int(m.group(2) or 443))
                return Reply(status, headers, await _body(reader, headers, ask.limit))
        except (TimeoutError, asyncio.TimeoutError):
            raise NoAnswer("It took too long to answer.") from None
        except (OSError, ssl.SSLError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError, UnicodeEncodeError):
            raise NoAnswer("It stopped answering part way.") from None
        finally:
            writer.close()

    # What goes on ------------------------------------------------------------------------------------

    async def listen(self, at: At, ask: Ask, auth: tuple[str, str] | None = None):
        """What a device goes on saying: (kind, text) from an event stream, or ("text", text) from a WebSocket."""
        self._fits(at.ip)
        if auth and at.origin not in self.signer.asked:
            await self.carry(at, Ask(ask.kind, "/"), auth)     # so that it can say how it wants to be signed in to
        socketed = ask.kind == "shelly2"
        key = base64.b64encode(secrets.token_bytes(16)).decode()
        more = ["Connection: Upgrade", "Upgrade: websocket", "Sec-WebSocket-Version: 13", f"Sec-WebSocket-Key: {key}"] if socketed else ["Accept: text/event-stream"]
        reader, writer = await self._open(at, ask.timeout)
        try:
            async with asyncio.timeout(ask.timeout):
                writer.write(self._head(at, ask, auth, more))
                status, headers = await _status(reader)
            if status == 401:
                raise NeedsPassword(bool(auth))
            if status != (101 if socketed else 200):
                raise Closed("It does not offer this.")
            async for item in (_frames(reader, writer) if socketed else _events(reader, "chunked" in headers.get("transfer-encoding", "").lower())):
                yield item
        except (TimeoutError, asyncio.TimeoutError):
            raise NoAnswer("It went quiet.") from None
        except (OSError, ssl.SSLError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError):
            raise NoAnswer("The connection to it was lost.") from None
        finally:
            writer.close()

    # The two that do not speak HTTP -------------------------------------------------------------------

    async def _kasa(self, ip: str, ask: Ask) -> Reply:
        reader, writer = await self._open(At(ip, KASA_PORT), ask.timeout)
        try:
            async with asyncio.timeout(ask.timeout):
                raw = scramble(ask.data)
                writer.write(struct.pack("!I", len(raw)) + raw)
                size = struct.unpack("!I", await reader.readexactly(4))[0]
                if size > ask.limit:
                    raise NoAnswer("Its answer makes no sense.")
                return Reply(200, {}, unscramble(await reader.readexactly(size)).encode())
        except (TimeoutError, asyncio.TimeoutError, OSError, asyncio.IncompleteReadError):
            raise NoAnswer("It does not answer.") from None
        finally:
            writer.close()

    async def _govee(self, ip: str, ask: Ask) -> Reply:
        got: list[bytes] = []
        here = "127.0.0.1" if self.loopback else self.network().get("ip", "")
        want = json.loads(ask.data)["msg"]["cmd"] in ("scan", "devStatus")
        async with self.govee_lock:
            try:
                s = _socket(here, GOVEE_HEAR)
            except OSError:
                raise NoAnswer("Another program on this device listens for Govee devices.") from None
            task = asyncio.ensure_future(_talk(s, lambda d, source: got.append(d) if source == ip else None,
                                               [(0, ask.data.encode(), (ip, GOVEE_DO)), *([(0.6, ask.data.encode(), (ip, GOVEE_DO))] if want else [])], 1.6 if want else 0.1))
            try:
                while not task.done() and not (want and got):
                    await asyncio.sleep(0.02)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        if want and not got:
            raise NoAnswer("It does not answer. Check that LAN Control is on in the Govee app.")
        return Reply(200, {}, got[0] if got else b"{}")

    async def _espota(self, at: At, ask: Ask, auth, told) -> Reply:
        """ESPHome's own update protocol, as its espota2.py speaks it: versions 1 and 2, without compression."""
        image, port = ask.body or b"", int(ask.path)
        reader, writer = await self._open(At(at.ip, port), 10.0)

        async def answer(good: tuple[int, ...], seconds: float = 20.0) -> int:
            async with asyncio.timeout(seconds):
                code = (await reader.readexactly(1))[0]
            if code >= 0x80:
                raise Trouble(ESPOTA.get(code, "The device refused the firmware without saying why."))
            if good and code not in good:
                raise Trouble("The device answers this kind of update in a way this tool does not know.")
            return code
        try:
            writer.write(bytes([0x6C, 0x26, 0xF7, 0x5C, 0x45]))
            await answer((0x00,), 60.0)         # an old build can take most of a minute to notice
            async with asyncio.timeout(20):
                version = (await reader.readexactly(1))[0]
            if version not in (1, 2):
                raise Trouble("The device speaks a newer update protocol than this tool. Update it from ESPHome.")
            writer.write(b"\x02")               # what this end can do: a SHA-256 password, and nothing else
            await answer(())
            code = await answer((0x41, 0x01, 0x02))
            if code != 0x41:
                if not auth:
                    raise NeedsPassword()
                h, size = (hashlib.sha256, 64) if code == 0x02 else (hashlib.md5, 32)
                async with asyncio.timeout(20):
                    nonce = (await reader.readexactly(size)).decode("latin-1")
                mine = secrets.token_hex(size // 2)
                writer.write(mine.encode())
                writer.write(h((auth[1] + nonce + mine).encode()).hexdigest().encode())
                try:
                    await answer((0x41,))
                except Trouble:
                    raise NeedsPassword(True) from None
            writer.write(struct.pack("!I", len(image)))
            await answer((0x42,), 40.0)         # it erases its flash first
            writer.write(hashlib.md5(image).hexdigest().encode())
            await answer((0x43,))
            for i in range(0, len(image), 8192):
                writer.write(image[i:i + 8192])
                await writer.drain()
                if version == 2:
                    await answer((0x47,), 90.0)
                if told:
                    told(min(i + 8192, len(image)), len(image))
            await answer((0x44,), 90.0)
            await answer((0x45,), 90.0)
            writer.write(b"\x00")
            await writer.drain()
            return Reply(200, {}, b"{}")
        except (TimeoutError, asyncio.TimeoutError):
            raise NoAnswer("It stopped answering during the update.") from None
        except (OSError, asyncio.IncompleteReadError):
            raise NoAnswer("It closed the connection during the update.") from None
        finally:
            writer.close()

    # Finding them -------------------------------------------------------------------------------------

    async def announced(self, seconds: float = 5.0) -> dict[str, dict]:
        """Who answers an mDNS question. Asked three times: Wi-Fi loses a question easily, and nobody repeats one."""
        net = self.network()
        if not net:
            return {}
        book, ask, socks = dns.Book(net["router"]), dns.questions(), []
        for args in ((net["ip"], 5353, "224.0.0.251"), (net["ip"],)):
            try:
                socks.append(_socket(*args))
            except OSError:
                pass
        sends = [(t, ask, ("224.0.0.251", 5353)) for t in (0.0, 1.0, 2.6)]
        await asyncio.gather(*(_talk(s, book.packet, sends if i == len(socks) - 1 else [], seconds) for i, s in enumerate(socks)), return_exceptions=True)
        return book.by_address()

    async def shouted(self, seconds: float = 2.0) -> list[tuple[str, str, dict]]:
        """TP-Link and Govee devices, which answer a question to everyone: (kind, ip, what it said)."""
        net, out = self.network(), []
        if not net:
            return []

        def kasa(data: bytes, ip: str) -> None:
            got = _object(unscramble(data))
            if got and dns.is_lan(ip):
                out.append(("kasa", ip, got))

        def kasa_new(data: bytes, ip: str) -> None:
            got = _object(data[16:].decode("utf-8", "replace"))
            if got and dns.is_lan(ip):
                out.append(("kasa-new", ip, got))

        def govee(data: bytes, ip: str) -> None:
            got = _object(data.decode("utf-8", "replace"))
            if got and dns.is_lan(ip):
                out.append(("govee", ip, got))
        everyone = str(ipaddress.ip_network(net["subnet"]).broadcast_address)
        asked = scramble('{"system":{"get_sysinfo":{}}}')
        jobs = []
        for took, args, more, sends in (
                (kasa, (net["ip"],), {"broadcast": True}, [(t, asked, (everyone, KASA_PORT)) for t in (0.0, 0.7)]),
                (kasa_new, (net["ip"],), {"broadcast": True}, [(t, bytes.fromhex("020000010000000000000000463cb5d3"), (everyone, KASA_NEW)) for t in (0.0, 0.7)]),
                (govee, (net["ip"], GOVEE_HEAR), {}, [(t, GOVEE_SCAN.encode(), ("239.255.255.250", GOVEE_ASK)) for t in (0.0, 0.7)])):
            try:
                jobs.append(_talk(_socket(*args, **more), took, sends, seconds))
            except OSError:
                continue
        async with self.govee_lock:
            await asyncio.gather(*jobs, return_exceptions=True)
        return out

    async def open_ports(self, targets: list[str], ports=(80, 6053), told=None, wait: float = 1.0) -> dict[str, list[int]]:
        """Which of these addresses take a connection on which of these ports. Nothing is sent."""
        slots, out, done = asyncio.Semaphore(64), {}, 0

        async def one(ip: str) -> None:
            nonlocal done
            async with slots:
                for port in ports:
                    try:
                        _, w = await asyncio.wait_for(asyncio.open_connection(ip, port), wait)
                        w.close()
                        out.setdefault(ip, []).append(port)
                    except (OSError, asyncio.TimeoutError):
                        pass
            done += 1
            if told:
                told(done, len(targets))
        for ip in targets:
            self._fits(ip)
        await asyncio.gather(*(one(ip) for ip in targets))
        return out


ESPOTA = {0x80: "Whatever listens there is not an ESPHome device.", 0x81: "The device could not make room for the firmware. Restart it and try again.",
          0x82: "The update password is wrong.", 0x83: "The device could not write the firmware to its memory.",
          0x84: "The device says the firmware did not arrive whole. Try again nearer to its access point.",
          0x86: "Its flash memory is set up differently from what this firmware expects.", 0x87: "This firmware is for a chip with another amount of flash memory.",
          0x88: "The firmware does not fit. This chip has no room for it beside the one that runs.", 0x89: "The firmware does not fit in the space the device keeps for updates.",
          0x8A: "The device has no space set aside for updates. It has to be flashed over a cable.", 0x8B: "The firmware was damaged on the way. Try again.",
          0x8C: "The firmware does not fit. This chip has no room for it beside the one that runs.", 0x8D: "The device takes only firmware signed with its own key.",
          0x93: "The device does not go back to an older version.", 0x94: "The device takes only encrypted updates, which come from ESPHome itself.",
          0x95: "The device is busy with another update."}


def _object(text: str) -> dict | None:
    try:
        got = json.loads(text)
    except (ValueError, RecursionError):
        return None
    return got if isinstance(got, dict) else None


async def _status(reader: asyncio.StreamReader) -> tuple[int, dict]:
    parts = (await reader.readline()).split(None, 2)
    if len(parts) < 2 or not parts[0].startswith(b"HTTP/") or not re.fullmatch(rb"[1-5][0-9]{2}", parts[1]):
        raise NoAnswer("Something answers there, but it is not a smart device this tool knows.")
    headers: dict[str, str] = {}
    for _ in range(100):
        line = await reader.readline()
        if line in (b"\r\n", b"\n", b""):
            break
        k, _, v = line.decode("latin-1").partition(":")
        headers.setdefault(k.strip().lower(), v.strip()[:2000])
    return int(parts[1]), headers


async def _chunk(reader: asyncio.StreamReader, most: int) -> bytes:
    size = int((await reader.readline()).split(b";")[0].strip()[:8] or b"0", 16)
    if size <= 0:
        return b""
    if size > most:
        raise ValueError
    out = await reader.readexactly(size)
    await reader.readline()
    return out


async def _body(reader: asyncio.StreamReader, headers: dict, limit: int) -> bytes:
    out = b""
    if "chunked" in headers.get("transfer-encoding", "").lower():
        while len(out) < limit:
            part = await _chunk(reader, limit)
            if not part:
                break
            out += part
    else:
        length = headers.get("content-length", "")
        want = min(limit, int(length)) if re.fullmatch(r"[0-9]{1,11}", length) else limit
        while len(out) < want:
            part = await reader.read(min(65536, want - len(out)))
            if not part:
                break
            out += part
    if headers.get("content-encoding", "").lower() in ("gzip", "deflate"):     # WLED sends gzip whether asked or not
        try:
            out = zlib.decompressobj(47).decompress(out, limit)
        except zlib.error:
            pass
    return out[:limit]


async def _events(reader: asyncio.StreamReader, chunked: bool, quiet: float = 45.0):
    """Server-sent events. ESPHome sends a ping every ten seconds, so a long silence is a lost device."""
    left, kind, data = b"", "message", []
    while True:
        async with asyncio.timeout(quiet):
            part = await _chunk(reader, 65536) if chunked else await reader.read(8192)
        if not part:
            return
        left += part
        if len(left) > 262144:
            raise ValueError
        *lines, left = re.split(rb"\r\n|\n|\r(?!$)", left)
        for line in lines:
            if not line:
                if data:
                    yield kind, b"\n".join(data).decode("utf-8", "replace")
                kind, data = "message", []
            elif line.startswith(b"event:"):
                kind = line[6:].strip().decode("latin-1")[:40]
            elif line.startswith(b"data:"):
                data.append(line[5:].removeprefix(b" "))


async def _frames(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    """The text messages of a WebSocket, answering its pings. Nothing else is ever sent on it."""
    text = b""
    while True:
        first, second = await reader.readexactly(2)
        size = second & 0x7F
        if size > 125:
            size = struct.unpack("!H" if size == 126 else "!Q", await reader.readexactly(2 if size == 126 else 8))[0]
        if size > 65536 or second & 0x80:
            raise ValueError
        body = await reader.readexactly(size)
        op = first & 15
        if op == 8:
            return
        if op == 9:
            mask = os.urandom(4)
            writer.write(bytes([0x8A, 0x80 | min(size, 125)]) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(body[:125])))
        elif op in (0, 1):
            text += body
            if len(text) > 65536:
                raise ValueError
            if first & 0x80:
                yield "text", text.decode("utf-8", "replace")
                text = b""


def targets(subnet: str, own: str, most: int = 1024) -> list[str]:
    """The addresses to ask on a network: all of them, or the 254 around this device's own when there are too many."""
    net = ipaddress.IPv4Network(subnet)
    if net.num_addresses > most:
        net = ipaddress.IPv4Network(f"{own}/24", strict=False)
    return [str(a) for a in net.hosts() if str(a) != own]


def parse_range(text: str, most: int = 1024) -> list[str]:
    """A typed address, network, or first and last address, as the addresses in it."""
    wrong = Trouble("Type an address such as 192.0.2.40, or a range such as 192.0.2.0/24.")
    t = text.replace(" ", "")
    if not 7 <= len(t) <= 40:
        raise wrong
    try:
        if "-" in t:
            a, b = t.split("-", 1)
            first, last = ipaddress.IPv4Address(a), ipaddress.IPv4Address(b if "." in b else a.rsplit(".", 1)[0] + "." + b)
            if last < first:
                raise Trouble("The last address comes before the first.")
        else:
            net = ipaddress.IPv4Network(t, strict=False)
            first, last = net[0], net[-1]
            if net.num_addresses > 2:
                first, last = first + 1, last - 1
    except ValueError:
        raise wrong from None
    if int(last) - int(first) >= most:
        raise Trouble(f"That is too many addresses. The most in one search is {most:,}, which is a /22.")
    out = [str(first + i) for i in range(int(last) - int(first) + 1)]
    if not dns.private(first) or not dns.private(last):
        raise Trouble("Only private addresses can be searched, such as those starting 192.168 or 10.")
    return out
