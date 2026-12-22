"""A relay from this device's screen to one server on the network.

The launcher opens every tool in a frame, and many servers refuse to be
framed (X-Frame-Options, or frame-ancestors in their CSP). This relay passes
one server through and changes that one rule: the launcher on this device may
frame the page, and nobody else. The server needs no change, and its own
sign-in still applies.

It listens on loopback only, and reaches only the server named in
/etc/ddt/<tool>.url (written by `ddt secret <tool> <device> url`).

GET /ddt/healthz   the relay itself, whether or not the server answers
GET /ddt/start     the page the screen opens: signs the screen in when the tool
                   has an ha-token or a bambuddy-key, then goes to the site,
                   on the tool's page setting when it has one
everything else    the server
"""

from __future__ import annotations

import asyncio
import contextlib
import html
import json
import re
from urllib.parse import urlsplit

import httpx
import websockets
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from benchkit import web

from . import __version__

LAUNCHER_PORT = 8700
SITE = re.compile(r"^https?://(?:[A-Za-z0-9.-]{1,253}|\[[0-9A-Fa-f:]{2,45}\])(?::[0-9]{1,5})?/?$")
PAGE = re.compile(r"^/(?!/)[A-Za-z0-9._~/?&=:,%-]{0,300}$")
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
       "transfer-encoding", "upgrade", "host"}
METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
LOCAL_COOKIES = ("ui_", "ddt_")


def site_url(tool: str) -> str:
    """The server's address without a trailing slash, or '' when none is set or it is not one."""
    value = web.secret(tool, "url")
    return value.rstrip("/") if SITE.match(value) else ""


def frame_rule() -> str:
    return f"frame-ancestors http://127.0.0.1:{LAUNCHER_PORT} http://localhost:{LAUNCHER_PORT}"


def framed_csp(value: str) -> str:
    """The server's own policy, with only who may frame the page changed."""
    parts = [p.strip() for p in value.split(";") if p.strip()]
    kept = [p for p in parts if p.split()[0].lower() != "frame-ancestors"]
    return "; ".join([*kept, frame_rule()])


def request_headers(headers, site: str, own: str) -> list[tuple[str, str]]:
    out = []
    for key, value in headers.items():
        k = key.lower()
        if k in HOP or k.startswith(("sec-websocket", "x-forwarded", "forwarded")):
            continue
        if k == "origin":
            value = site if value == own else value
        elif k == "referer":
            if not value.startswith(own + "/"):
                continue  # the launcher's address is no business of the server's
            value = site + value[len(own):]
        elif k == "cookie":
            # Cookies ignore the port, so the device's own theme cookies arrive here too.
            value = "; ".join(c.strip() for c in value.split(";") if not c.strip().startswith(LOCAL_COOKIES))
            if not value:
                continue
        out.append((key, value))
    return out


def response_headers(headers, site: str, own: str) -> list[tuple[bytes, bytes]]:
    out, policy = [], False
    for key, value in headers.multi_items():
        k = key.lower()
        if k in HOP or k == "x-frame-options":
            continue
        if k == "content-security-policy":
            # Several policies all apply, so each one gets the new rule.
            value, policy = ", ".join(framed_csp(v) for v in value.split(",")), True
        elif k == "location" and (value == site or value.startswith(site + "/")):
            value = own + value[len(site):]
        out.append((k.encode("latin-1"), value.encode("latin-1")))
    if not policy:
        out.append((b"content-security-policy", frame_rule().encode()))
    return out


def notice(title: str, heading: str, text: str, status: int) -> HTMLResponse:
    """A page for the screen when there is nothing to relay. It tries again by itself."""
    return HTMLResponse(
        f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta http-equiv="refresh" content="10">
<meta name="viewport" content="width=device-width"><meta name="color-scheme" content="light dark">
<title>{html.escape(title)}</title><style>body{{font:1.25rem system-ui;display:grid;place-content:center;
min-height:90vh;text-align:center;padding:1rem}}h1{{font-size:1.75rem}}</style></head>
<body><h1>{html.escape(heading)}</h1><p>{html.escape(text)}</p></body></html>""",
        status_code=status, headers={"cache-control": "no-store", "content-security-policy":
                                     f"default-src 'none'; style-src 'unsafe-inline'; {frame_rule()}"})


def create_app(tool: str, title: str, port: int, transport: httpx.AsyncBaseTransport | None = None) -> Starlette:
    owns = {f"127.0.0.1:{port}", f"localhost:{port}"}
    client = httpx.AsyncClient(timeout=httpx.Timeout(15.0, read=None), follow_redirects=False, trust_env=False,
                               transport=transport)

    def refused(conn: Request | WebSocket, method: str) -> bool:
        """Another site's page, or a name pointed at this device, does not get to use the relay."""
        host = conn.headers.get("host", "").lower()
        origin = conn.headers.get("origin")
        if host not in owns:
            return True
        if method == "WEBSOCKET":
            return origin != f"http://{host}"
        return not web.same_origin(method, origin, host)

    async def healthz(request: Request) -> Response:
        return JSONResponse({"ok": True, "version": __version__, "configured": bool(site_url(tool))})

    async def start(request: Request) -> Response:
        if refused(request, "GET"):
            return Response("Refused", status_code=403)
        page_set = web.secret(tool, "page")
        to = page_set if PAGE.match(page_set) else "/"
        token, key = web.secret(tool, "ha-token"), web.secret(tool, "bambuddy-key")
        if not (token or key) or not site_url(tool):
            return RedirectResponse(to, status_code=302, headers={"cache-control": "no-store"})
        own = f"http://{request.headers['host'].lower()}"
        if token:
            # What Home Assistant's page keeps after a sign-in, holding a long-lived token instead.
            saved = {"access_token": token, "token_type": "Bearer", "refresh_token": "", "expires_in": 315360000,
                     "hassUrl": own, "clientId": own + "/", "expires": 4102444800000}
            name, value = "hassTokens", json.dumps(json.dumps(saved))
        else:
            # Where Bambuddy's page keeps its sign-in. Its ?token= would write the key into the server's log.
            name, value = "auth_token", json.dumps(key)
        value = value.replace("<", "\\u003c")
        page = (f'<!doctype html><meta charset="utf-8"><title>{html.escape(title)}</title>'
                f"<script>localStorage.setItem('{name}', {value}); location.replace({json.dumps(to)});</script>")
        return HTMLResponse(page, headers={"cache-control": "no-store", "content-security-policy":
                                           f"default-src 'none'; script-src 'unsafe-inline'; {frame_rule()}"})

    async def relay(request: Request) -> Response:
        if refused(request, request.method):
            return Response("Refused: this request came from another site's page.", status_code=403)
        site = site_url(tool)
        if not site:
            return notice(title, "No server address", f"Set the address of {title} with: ddt secret {tool} <device> url",
                          503)
        own = f"http://{request.headers['host'].lower()}"
        raw = request.scope["raw_path"].decode("latin-1")
        query = request.scope["query_string"].decode("latin-1")
        body = request.stream() if request.method not in ("GET", "HEAD") else None
        upstream = client.build_request(request.method, site + raw + (f"?{query}" if query else ""),
                                        headers=request_headers(request.headers, site, own), content=body)
        try:
            res = await client.send(upstream, stream=True)
        except httpx.HTTPError:
            return notice(title, f"{title} is not answering", "This page tries again every 10 seconds.", 502)
        out = StreamingResponse(res.aiter_raw(), status_code=res.status_code, background=BackgroundTask(res.aclose))
        out.raw_headers = response_headers(res.headers, site, own)
        return out

    async def relay_ws(ws: WebSocket) -> None:
        site = site_url(tool)
        if refused(ws, "WEBSOCKET") or not site:
            await ws.close(code=1008)
            return
        own = f"http://{ws.headers['host'].lower()}"
        path = ws.scope["raw_path"].decode("latin-1") if ws.scope.get("raw_path") else ws.url.path
        url = "ws" + site[4:] + path + (f"?{ws.url.query}" if ws.url.query else "")
        headers = [(k, v) for k, v in request_headers(ws.headers, site, own) if k.lower() in ("cookie", "user-agent")]
        offered = [p.strip() for p in ws.headers.get("sec-websocket-protocol", "").split(",") if p.strip()]
        try:
            up = await websockets.connect(url, subprotocols=offered or None, additional_headers=headers, origin=site,
                                          user_agent_header=None, open_timeout=10, max_size=None, proxy=None)
        except (OSError, asyncio.TimeoutError, websockets.WebSocketException):
            await ws.close(code=1011)
            return
        await ws.accept(subprotocol=up.subprotocol)

        async def to_site() -> None:
            while True:
                msg = await ws.receive()
                if msg["type"] == "websocket.disconnect":
                    return
                await up.send(msg["text"] if msg.get("text") is not None else msg.get("bytes") or b"")

        async def to_screen() -> None:
            async for msg in up:
                await (ws.send_text(msg) if isinstance(msg, str) else ws.send_bytes(msg))

        tasks = [asyncio.create_task(to_site()), asyncio.create_task(to_screen())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await up.close()
            with contextlib.suppress(RuntimeError, WebSocketDisconnect):
                await ws.close()

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        yield
        await client.aclose()

    return Starlette(lifespan=lifespan, routes=[
        Route("/ddt/healthz", healthz), Route("/ddt/start", start),
        WebSocketRoute("/{path:path}", relay_ws),
        Route("/{path:path}", relay, methods=METHODS)])
