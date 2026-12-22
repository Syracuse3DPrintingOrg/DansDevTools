"""Show a tool's page inside the console, behind the console's sign-in.

A tool page opens at /open/<device>/<tool>/. Tools write absolute paths
(/api/state, /static/app.css), and every tool has the same ones, so an
address without its tool in it must never reach the browser's cache: it would
show one tool with another's scripts. The page is therefore sent with those
paths under /open/<device>/<tool>/, and static/open.js does the same for what
its scripts ask for. What still comes in without (a stylesheet's url(), a
link made by a script) is sent on to the right address, found from the page
that asked (its Referer) or else the tool opened last (a cookie set at
/open/). Only devices and tools the console knows are ever reached.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse
from starlette.websockets import WebSocket, WebSocketDisconnect

from . import store
from .db import session

OPEN_PATH = re.compile(r"^/open/([a-z0-9][a-z0-9-]{0,40})/([a-z][a-z0-9-]{1,40})(?:/|$)")
COOKIE = "ddt_open"
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
       "transfer-encoding", "upgrade", "host"}
DROP_RESPONSE = HOP | {"x-frame-options", "server"}
CLIENT = httpx.AsyncClient(timeout=httpx.Timeout(15.0, read=None), follow_redirects=False)


def prefix(slug: str, tool: str) -> str:
    return f"/open/{slug}/{tool}"


def from_page(request: Request | WebSocket) -> tuple[str, str] | None:
    """The device and tool of the page that made this request, from its Referer."""
    parts = urlsplit(request.headers.get("referer", ""))
    if parts.netloc and parts.netloc.lower() == request.headers.get("host", "").lower():
        m = OPEN_PATH.match(parts.path)
        if m:
            return m.group(1), m.group(2)
    return None


def pick_target(request: Request | WebSocket) -> tuple[str, str] | None:
    page = from_page(request)
    if page:
        return page
    m = re.fullmatch(r"([a-z0-9][a-z0-9-]{0,40})/([a-z][a-z0-9-]{1,40})", request.cookies.get(COOKIE, ""))
    return (m.group(1), m.group(2)) if m else None


def resolve(slug: str, tool_name: str) -> str | None:
    """The base URL of a tool on a device, if both are known and the tool runs there."""
    with session() as conn:
        d = store.device(conn, slug)
        t = store.tool(conn, tool_name)
    if not d or not t or not store.runs_tools(d) or t["kind"] != "pi" or not t["port"]:
        return None
    host = f"[{d['address']}]" if ":" in d["address"] else d["address"]
    return f"http://{host}:{t['port']}"


def _cookies(header: str) -> str:
    """Pass the tool its own cookies, never the console's or the sign-in proxy's."""
    keep = []
    for part in header.split(";"):
        name = part.split("=", 1)[0].strip()
        if name and not name.startswith(("ddt_", "p_")):
            keep.append(part.strip())
    return "; ".join(keep)


def _request_headers(request: Request | WebSocket) -> dict[str, str]:
    """What the tool is sent. X-Forwarded-For is always there and always the console's own word: when the console runs
    on the device itself its requests come from 127.0.0.1, and a tool lets the device's own screen do more than others."""
    headers = {"x-forwarded-for": request.client.host if request.client else "unknown"}
    for key, value in request.headers.items():
        k = key.lower()
        if k in HOP or k.startswith(("remote-", "sec-websocket", "x-forwarded")) or k in ("forwarded", "x-real-ip") or k in ("content-length", "origin", "referer"):
            continue
        if k == "cookie":
            value = _cookies(value)
            if not value:
                continue
        headers[key] = value
    return headers


def _location(value: str, base: str, pre: str) -> str:
    if value.startswith(base):
        return pre + (value[len(base):] or "/")
    if value.startswith("/") and not value.startswith("//"):
        return pre + value
    return value


def asked_path(request: Request, pre: str) -> str:
    """The path on the tool, still escaped as the browser sent it: a file's name may hold a # or a %."""
    raw = request.scope.get("raw_path") or request.url.path.encode()
    path = raw.split(b"?", 1)[0].decode("latin-1")
    return (path[len(pre):] if path.startswith(pre + "/") else path) or "/"


# In the script's address, so a browser takes a new one as soon as it changes.
SCRIPT = hashlib.sha256((Path(__file__).parent / "static" / "open.js").read_bytes()).hexdigest()[:12].encode()
PATH_ATTR = re.compile(rb"""(\s(?:src|href|action|poster|data-src)\s*=\s*["'])/(?!/)""", re.I)
HEAD_TAG = re.compile(rb"<head(?:\s[^>]*)?>", re.I)
PAGE_MAX = 8 * 1024 * 1024


def own_paths(html: bytes, pre: str) -> bytes:
    """A tool's page with its absolute paths under the tool's own address, and the script that does the rest."""
    at = pre.encode()
    html = PATH_ATTR.sub(lambda m: m.group(1) + at + b"/", html)
    script = b'<script src="/ddt/static/open.js?v=' + SCRIPT + b'" data-prefix="' + at + b'"></script>'
    head = HEAD_TAG.search(html)
    if head is None:
        return html
    return html[:head.end()] + script + html[head.end():]


def _framed(policy: str) -> str:
    """The tool's own policy, with the console allowed to frame it."""
    kept = [p.strip() for p in policy.split(";") if p.strip() and p.split()[0].lower() != "frame-ancestors"]
    return "; ".join([*kept, "frame-ancestors 'self'"])


def redirect(request: Request, target: tuple[str, str]) -> Response:
    """Send a request without its tool in the address to the address that has it."""
    pre = prefix(*target)
    query = f"?{request.url.query}" if request.url.query else ""
    return Response(status_code=307, headers={"location": pre + asked_path(request, pre) + query,
                                              "cache-control": "no-store", "vary": "Referer, Cookie"})


async def two_pages(slug: str, tool: str, panel: str) -> bool:
    """Whether a tool has a page for a desk beside the one for a device's screen. Many show the same at both."""
    base = resolve(slug, tool)
    if base is None:
        return False
    try:
        desk, touch = await asyncio.gather(*(CLIENT.get(base + p, timeout=3.0) for p in ("/", panel)))
    except httpx.HTTPError:
        return False
    return desk.status_code < 400 and touch.status_code == 200 and desk.content != touch.content


async def forward(request: Request, base: str, pre: str) -> Response:
    url = base + asked_path(request, pre)
    if request.url.query:
        url += "?" + request.url.query
    sent = _request_headers(request)
    page = request.method == "GET" and "text/html" in request.headers.get("accept", "")
    if page:
        # It is changed on the way, so it comes whole and unpacked.
        sent = {k: v for k, v in sent.items() if k.lower() not in
                ("accept-encoding", "if-none-match", "if-modified-since", "range")}
        sent["accept-encoding"] = "identity"
    upstream = CLIENT.build_request(request.method, url, headers=sent,
                                    content=request.stream() if request.method not in ("GET", "HEAD") else None)
    try:
        res = await CLIENT.send(upstream, stream=True)
    except httpx.HTTPError as err:
        return Response(f"The tool is not answering ({type(err).__name__}).", status_code=502,
                        media_type="text/plain")
    body = None
    if page and res.headers.get("content-type", "").lower().startswith("text/html") \
            and not res.headers.get("content-encoding") and int(res.headers.get("content-length") or 0) <= PAGE_MAX:
        try:
            body = own_paths(await res.aread(), pre)
        except httpx.HTTPError as err:
            return Response(f"The tool stopped answering ({type(err).__name__}).", status_code=502,
                            media_type="text/plain")
        finally:
            await res.aclose()
    headers = []
    for key, value in res.headers.multi_items():
        k = key.lower()
        if k in DROP_RESPONSE or (body is not None and k in ("content-length", "etag", "last-modified")):
            continue
        if k == "content-security-policy":
            value = ", ".join(_framed(v) for v in value.split(","))
        if k == "location":
            value = _location(value, base, pre)
        headers.append((key, value))
    if body is not None:
        out = Response(body, status_code=res.status_code)
        out.raw_headers = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in headers] \
            + [(b"content-length", str(len(body)).encode())]
        return out
    out = StreamingResponse(res.aiter_raw(), status_code=res.status_code, background=BackgroundTask(res.aclose))
    out.raw_headers = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in headers]
    return out


async def forward_ws(ws: WebSocket, base: str, path: str) -> None:
    import websockets

    url = "ws" + base[4:] + "/" + path
    if ws.url.query:
        url += "?" + ws.url.query
    protocols = [p.strip() for p in ws.headers.get("sec-websocket-protocol", "").split(",") if p.strip()]
    headers = {k: v for k, v in _request_headers(ws).items() if k.lower() in ("cookie", "x-forwarded-for")}
    try:
        upstream = await websockets.connect(url, subprotocols=protocols or None, additional_headers=headers,
                                            open_timeout=10, max_size=None)
    except (OSError, websockets.WebSocketException):
        await ws.close(code=1011)
        return
    await ws.accept(subprotocol=upstream.subprotocol)

    async def to_tool() -> None:
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                return
            if msg.get("text") is not None:
                await upstream.send(msg["text"])
            elif msg.get("bytes") is not None:
                await upstream.send(msg["bytes"])

    async def to_browser() -> None:
        async for msg in upstream:
            if isinstance(msg, str):
                await ws.send_text(msg)
            else:
                await ws.send_bytes(msg)

    tasks = [asyncio.create_task(to_tool()), asyncio.create_task(to_browser())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except WebSocketDisconnect:
        pass
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await upstream.close()
        try:
            await ws.close()
        except (RuntimeError, WebSocketDisconnect):  # the browser has already gone
            pass
