"""The relay behind the PrintCorral and Home Assistant screens, against a real server on loopback."""

import asyncio
import json
import socket
import threading
import time

import httpx
import pytest
import uvicorn
import websockets
from starlette.applications import Starlette
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Route, WebSocketRoute

from sitepanel.app import create_app, framed_csp


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def serve(app, port):
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            return server
        time.sleep(0.05)
    raise RuntimeError("the test server did not start")


async def echo(request):
    body = (await request.body()).decode()
    return JSONResponse({"headers": dict(request.headers), "path": request.scope["raw_path"].decode(),
                         "query": request.url.query, "body": body},
                        headers={"x-frame-options": "DENY",
                                 "content-security-policy": "default-src 'self'; frame-ancestors 'none'"})


async def ws_echo(ws):
    await ws.accept()
    await ws.send_text(ws.headers.get("origin", ""))
    async for text in ws.iter_text():
        await ws.send_text(text.upper())


@pytest.fixture()
def bench(tmp_path, monkeypatch):
    monkeypatch.setenv("DDT_SECRET_URL_FILE", str(tmp_path / "url"))
    monkeypatch.setenv("DDT_SECRET_HA_TOKEN_FILE", str(tmp_path / "token"))
    up, own = free_port(), free_port()
    site = f"http://127.0.0.1:{up}"
    (tmp_path / "url").write_text(site + "/\n")
    upstream = serve(Starlette(routes=[
        Route("/plain", lambda r: PlainTextResponse("hi")),
        Route("/away", lambda r: RedirectResponse(site + "/plain?x=1")),
        WebSocketRoute("/ws", ws_echo),
        Route("/{p:path}", echo, methods=["GET", "POST"])]), up)
    relay = serve(create_app("printcorral", "PrintCorral", own), own)
    yield tmp_path, site, f"http://127.0.0.1:{own}"
    upstream.should_exit = relay.should_exit = True


def test_only_the_launcher_may_frame_the_page(bench):
    _, _, own = bench
    r = httpx.get(own + "/kiosk")
    assert "x-frame-options" not in r.headers
    csp = r.headers["content-security-policy"]
    assert csp.startswith("default-src 'self'") and "'none'" not in csp
    assert "frame-ancestors http://127.0.0.1:8700 http://localhost:8700" in csp
    assert httpx.get(own + "/plain").headers["content-security-policy"].startswith("frame-ancestors http://127.0.0.1:8700")
    assert framed_csp("Frame-Ancestors 'none'; object-src 'none'").startswith("object-src 'none'; frame-ancestors http")


def test_the_server_sees_its_own_address_and_not_the_devices_cookies(bench):
    _, site, own = bench
    r = httpx.post(own + "/a%2Fb?q=1", content="label", headers={
        "origin": own, "referer": own + "/kiosk", "cookie": "ui_theme=brass; session=abc", "x-forwarded-for": "1.2.3.4"})
    seen = r.json()
    assert (seen["path"], seen["query"], seen["body"]) == ("/a%2Fb", "q=1", "label")
    h = seen["headers"]
    assert h["host"] == site[7:] and h["origin"] == site and h["referer"] == site + "/kiosk"
    assert h["cookie"] == "session=abc" and "x-forwarded-for" not in h
    assert httpx.get(own + "/away").headers["location"] == own + "/plain?x=1"


def test_other_sites_and_names_are_refused(bench):
    _, _, own = bench
    assert httpx.post(own + "/x", headers={"origin": "http://evil.example"}).status_code == 403
    assert httpx.get(own + "/x", headers={"host": "evil.example"}).status_code == 403


def test_websockets_pass_through_and_check_the_origin(bench):
    _, site, own = bench

    async def talk():
        async with websockets.connect("ws" + own[4:] + "/ws", origin=own) as ws:
            assert await ws.recv() == site
            await ws.send("hello")
            assert await ws.recv() == "HELLO"
        with pytest.raises(websockets.InvalidStatus):
            await websockets.connect("ws" + own[4:] + "/ws", origin="http://evil.example")

    asyncio.run(talk())


@pytest.mark.parametrize("bad", ["", "ftp://192.0.2.1", "http://user:pw@192.0.2.1", "http://192.0.2.1/path"])
def test_without_a_good_address_it_says_so_and_stays_healthy(bench, bad):
    folder, _, own = bench
    (folder / "url").write_text(bad)
    r = httpx.get(own + "/")
    assert r.status_code == 503 and "ddt secret printcorral" in r.text
    assert httpx.get(own + "/ddt/healthz").json()["ok"] is True


def test_a_server_that_is_down_gives_a_page_that_retries(bench):
    folder, _, own = bench
    (folder / "url").write_text(f"http://127.0.0.1:{free_port()}")
    r = httpx.get(own + "/")
    assert r.status_code == 502 and 'http-equiv="refresh"' in r.text


def test_start_signs_the_screen_in_only_with_a_token(bench):
    folder, _, own = bench
    r = httpx.get(own + "/ddt/start?in=launcher")
    assert r.status_code == 302 and r.headers["location"] == "/"
    (folder / "token").write_text("abc</script>")
    page = httpx.get(own + "/ddt/start").text
    assert "</script>" not in page.split("setItem", 1)[1].split(");", 1)[0]
    literal = page.split("'hassTokens', ", 1)[1].split("); location", 1)[0]
    saved = json.loads(json.loads(literal))
    assert saved["access_token"] == "abc</script>" and saved["hassUrl"] == own
