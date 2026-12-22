"""A small HTTP client that connects to the address it is given, reads no more than it is told to, and never
follows a redirect by itself.

Devices on the network are asked by the address they were found at, whatever a
page or a discovery answer says. Public services are resolved once, every
address is checked to be public, and the connection goes to that address with
the certificate still checked against the name.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import socket
import ssl
import zlib
from urllib.parse import urljoin, urlsplit

LIMIT = 256 * 1024
AGENT = "network-tester"


class FetchError(Exception):
    """With a sentence to show."""


class Reply:
    def __init__(self, status: int, headers: dict[str, str], body: bytes) -> None:
        self.status, self.headers, self.body = status, headers, body

    def text(self) -> str:
        return self.body.decode("utf-8", "replace")

    def json(self):
        try:
            return json.loads(self.body)
        except (ValueError, RecursionError):
            return None


def _host(name: str, port: int, tls: bool) -> str:
    shown = f"[{name}]" if ":" in name else name
    return shown if port == (443 if tls else 80) else f"{shown}:{port}"


async def get(address: str, port: int, path: str = "/", *, name: str = "", tls: bool | ssl.SSLContext = False,
              timeout: float = 4.0, limit: int = LIMIT, headers: dict[str, str] | None = None) -> Reply:
    """GET from one address. tls True is for a device's own certificate, which nobody signed; a context checks."""
    if not path.startswith("/") or any(ord(c) <= 32 or ord(c) > 126 for c in path):
        raise FetchError("That path cannot be asked for")
    context = None
    if tls is True:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    elif tls:
        context = tls
    writer = None
    try:
        async with asyncio.timeout(timeout):
            reader, writer = await asyncio.open_connection(
                address, port, ssl=context, server_hostname=(name or address) if context else None, limit=65536)
            lines = [f"GET {path} HTTP/1.1", f"Host: {_host(name or address, port, bool(tls))}",
                     f"User-Agent: {AGENT}", "Accept: */*", "Connection: close",
                     *(f"{k}: {v}" for k, v in (headers or {}).items()), "", ""]
            writer.write("\r\n".join(lines).encode("latin-1"))
            first = await reader.readline()
            parts = first.split(None, 2)
            if len(parts) < 2 or not parts[0].startswith(b"HTTP/") or not parts[1].isdigit():
                raise FetchError("Something answers, but it does not speak HTTP")
            got: dict[str, str] = {}
            for _ in range(100):
                line = await reader.readline()
                if line in (b"\r\n", b"\n", b""):
                    break
                k, _, v = line.decode("latin-1").partition(":")
                got.setdefault(k.strip().lower(), v.strip()[:2000])
            return Reply(int(parts[1]), got, await _body(reader, got, limit))
    except (asyncio.TimeoutError, TimeoutError):
        raise FetchError("It took too long to answer") from None
    except ssl.SSLCertVerificationError:
        raise FetchError("Its certificate is not one to trust") from None
    except (OSError, ssl.SSLError, asyncio.IncompleteReadError, ValueError, asyncio.LimitOverrunError):
        raise FetchError("It does not answer") from None
    finally:
        if writer:
            writer.close()


async def _body(reader: asyncio.StreamReader, headers: dict, limit: int) -> bytes:
    out = b""
    if "chunked" in headers.get("transfer-encoding", "").lower():
        while len(out) < limit:
            size = int((await reader.readline()).split(b";")[0] or b"0", 16)
            if size <= 0:
                break
            out += await reader.readexactly(min(size, limit - len(out)))
            if len(out) >= limit:
                break
            await reader.readline()
    else:
        length = headers.get("content-length", "")
        want = min(limit, int(length)) if length.isascii() and length.isdigit() and len(length) < 12 else limit
        while len(out) < want:
            part = await reader.read(min(65536, want - len(out)))
            if not part:
                break
            out += part
    if headers.get("content-encoding", "").lower() in ("gzip", "deflate"):
        try:                                            # some devices send gzip whether asked or not (WLED does)
            out = zlib.decompressobj(47).decompress(out, limit)
        except zlib.error:
            pass
    return out


async def public_address(name: str) -> str:
    """An address of a public service, or FetchError when the name points anywhere else."""
    try:
        found = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(name, 443, type=socket.SOCK_STREAM), 5)
    except (OSError, UnicodeError, asyncio.TimeoutError):
        raise FetchError("There is no internet, or its names cannot be looked up") from None
    found.sort(key=lambda f: f[0] != socket.AF_INET)
    addresses = [ipaddress.ip_address(f[4][0].split("%")[0]) for f in found]
    if not addresses or not all((getattr(a, "ipv4_mapped", None) or a).is_global for a in addresses):
        raise FetchError("That service's name points at a private address here, so it was left alone")
    return str(addresses[0])


async def public_json(url: str, *, accept: str = "application/json", timeout: float = 8.0) -> tuple[int, object]:
    """JSON from a public service over HTTPS, following at most five redirects, each checked like the first."""
    context = ssl.create_default_context()
    for _ in range(6):
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise FetchError("The service sent this tool to an address it does not trust")
        address = await public_address(parts.hostname)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        reply = await get(address, parts.port or 443, path, name=parts.hostname, tls=context, timeout=timeout,
                          limit=1024 * 1024, headers={"Accept": accept})
        if reply.status in (301, 302, 303, 307, 308) and reply.headers.get("location"):
            url = urljoin(url, reply.headers["location"])
            continue
        return reply.status, reply.json()
    raise FetchError("The service kept sending this tool somewhere else")
