"""The console and a device: the tool viewer's addresses, the live Home, and checks made on the device."""

import json

import httpx
import pytest
from test_sources_and_hardware import PI, WRITER, publish

LAUNCHER = """
name = "launcher"
title = "Launcher"
description = "Home screen"
port = 8700
kiosk = "/"
home = true
"""


def running(client, *names, slug="benchpi", **extra):
    from ddt_console import db
    units = {f"ddt-{n}.service": {"active": "active", "enabled": "enabled", "present": True} for n in names}
    facts = {"units": units, "installed": {n: {"tool": n, "commit": "aaaa"} for n in names}, "usb": [], "displays": [],
             "net": [], "writes": [], **extra}
    with db.session() as conn:
        conn.execute("UPDATE devices SET facts=?, online=1 WHERE slug=?", (json.dumps(facts), slug))


@pytest.fixture
def bench(client):
    client.post("/ddt/devices/new", data=PI)
    publish(client, WRITER, "built-in")
    publish(client, LAUNCHER, "built-in")
    running(client, "writer", "launcher")
    return client


def answers(monkeypatch, module, handler):
    monkeypatch.setattr(module, "CLIENT", httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def reply(data: bytes, kind="text/html", **headers):
    return httpx.Response(200, stream=httpx.ByteStream(data), headers={"content-type": kind, **headers})


def test_a_tool_page_keeps_its_own_addresses(bench, monkeypatch):
    from ddt_console import proxy
    page = (b'<!doctype html><html><head lang="en"><script src="/static/panel.js?v=1"></script>'
            b'<a href="//other.example/x"></a><a href="notes">n</a></head></html>')
    answers(monkeypatch, proxy, lambda r: reply(page, etag='"1"', **{
        "content-security-policy": "default-src 'self'; frame-ancestors 'none'"}))
    res = bench.get("/open/benchpi/writer/", headers={"accept": "text/html", "if-none-match": '"1"'})
    assert '<head lang="en"><script src="/ddt/static/open.js?v=' in res.text
    assert 'data-prefix="/open/benchpi/writer"' in res.text
    assert 'src="/open/benchpi/writer/static/panel.js?v=1"' in res.text
    assert 'href="//other.example/x"' in res.text and 'href="notes"' in res.text
    assert int(res.headers["content-length"]) == len(res.content) and "etag" not in res.headers
    assert res.headers["content-security-policy"] == "default-src 'self'; frame-ancestors 'self'"


def test_an_address_without_its_tool_is_sent_on_and_never_kept(bench):
    ref = {"referer": "http://testserver/open/benchpi/writer/panel"}
    res = bench.get("/static/panel.js?v=1", headers=ref, follow_redirects=False)
    assert res.status_code == 307 and res.headers["cache-control"] == "no-store"
    assert res.headers["location"] == "/open/benchpi/writer/static/panel.js?v=1"
    # The page that asked decides, not the tool opened last.
    bench.cookies.set("ddt_open", "benchpi/launcher")
    res = bench.get("/api/state", headers=ref, follow_redirects=False)
    assert res.headers["location"] == "/open/benchpi/writer/api/state"
    assert bench.get("/?page=x", headers=ref, follow_redirects=False).headers["location"] == "/open/benchpi/writer/?page=x"
    assert bench.get("/", follow_redirects=False).headers["location"] == "/ddt/"


def test_a_name_with_a_hash_reaches_the_tool_whole(bench, monkeypatch):
    from ddt_console import proxy
    seen = []
    answers(monkeypatch, proxy, lambda r: seen.append(r.url.raw_path) or reply(b"x", "text/plain"))
    bench.get("/open/benchpi/writer/files/a%20%23%201.txt")
    assert seen == [b"/files/a%20%23%201.txt"]


def test_live_gives_the_launchers_lines_and_bounds_them(bench, monkeypatch):
    from ddt_console import live
    said = {
        "/api/tools": {"tools": [{"name": "writer", "up": True, "line": {"text": "x" * 900, "tone": "evil", "badge": "4"}},
                                 {"name": "../x", "up": True}], "settings": {"pinned": ["writer", 3, "<b>"]}},
        "/api/device": {"cpu": 12.5, "temp": "hot", "memory": {"free": 1, "total": 2}},
        "/api/screen": {"open": "writer"}, "/api/gear": {"plugged": "none"},
        "/api/notices": {"items": [{"tool": "writer", "title": "Hot", "text": "Too hot", "tone": "bad", "time": 5}]}}
    answers(monkeypatch, live, lambda r: httpx.Response(200, json=said[r.url.path]))
    d = bench.get("/ddt/devices/benchpi/live").json()
    assert list(d["tools"]) == ["writer"] and len(d["tools"]["writer"]["line"]["text"]) == 120
    assert d["tools"]["writer"]["line"]["tone"] == "" and d["pinned"] == ["writer"] and d["screen"] == "writer"
    assert d["vitals"]["cpu"] == 12.5 and d["vitals"]["temp"] is None and d["gear"] == [] and d["notices"][0]["title"] == "Hot"
    answers(monkeypatch, live, lambda r: httpx.Response(500, text="no"))
    d = bench.get("/ddt/devices/benchpi/live").json()
    assert "HTTP 500" in d["problem"] and d["tools"] == {}


def test_show_on_the_screen(bench, monkeypatch):
    from ddt_console import db, live
    sent = []
    answers(monkeypatch, live, lambda r: sent.append((str(r.url), json.loads(r.content))) or httpx.Response(200, json={}))
    res = bench.post("/ddt/devices/benchpi/show", data={"tool": "writer"}, follow_redirects=False)
    assert res.status_code == 303 and sent == [("http://192.0.2.10:8700/api/screen", {"open": "writer"})]
    assert bench.post("/ddt/devices/benchpi/show", data={"tool": "nothing"}).status_code == 404
    with db.session() as conn:
        conn.execute("UPDATE devices SET role='production'")
    assert bench.post("/ddt/devices/benchpi/show", data={"tool": "writer"}).status_code == 400 and len(sent) == 1


def test_files_are_shown_as_pictures_or_downloaded(bench, monkeypatch):
    from ddt_console import live
    kinds = {"a.png": "image/png", "b.html": "text/html"}
    answers(monkeypatch, live, lambda r: httpx.Response(200, json={"files": [
        {"name": "a.png", "size": 9, "time": 1, "type": "image/png"}, {"name": "../b", "size": 1}]})
        if r.url.path == "/api/files" else reply(b"data", kinds[r.url.path.rsplit("/", 1)[1]]))
    page = bench.get("/ddt/devices/benchpi?tab=files").text
    assert "a.png" in page and "../b" not in page
    assert bench.get("/ddt/devices/benchpi/files/a.png").headers["content-disposition"].startswith("inline")
    res = bench.get("/ddt/devices/benchpi/files/b.html")
    assert res.headers["content-type"] == "application/octet-stream" and "sandbox" in res.headers["content-security-policy"]
    assert res.headers["content-disposition"].startswith("attachment")


def test_a_tool_on_loopback_only_is_checked_on_the_device(bench, monkeypatch):
    from ddt_console import db, jobs, probe, store

    class Host:
        def run(self, script, **kw):
            assert "http://127.0.0.1:" in script
            return "up=writer\nup=stranger"

    def refused(*a, **kw):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(probe.httpx, "get", refused)
    monkeypatch.setattr(jobs, "host_for", lambda d: Host())
    with db.session() as conn:
        d, tools = store.device(conn, "benchpi"), store.tools(conn)
    probe.check_health(d, tools)
    with db.session() as conn:
        health = store.health(conn, d["id"])
    assert (health["writer"]["ok"], health["writer"]["local"]) == (1, 1) and health["launcher"]["ok"] == 0
    assert "own screen" in bench.get("/ddt/view/benchpi/writer").text and "stranger" not in health


def test_pages_have_no_inline_script(bench):
    # The console's own policy blocks it, so a confirm() written there never asks.
    for path in ("/ddt/", "/ddt/tools", "/ddt/activity", "/ddt/devices/benchpi", "/ddt/devices/benchpi?tab=io",
                 "/ddt/devices/benchpi?tab=tools", "/ddt/devices/benchpi?tab=system", "/ddt/devices/benchpi/edit"):
        text = bench.get(path).text
        assert " onsubmit=" not in text and " onclick=" not in text and "<script>" not in text, path


def test_update_all_takes_only_what_has_a_newer_build(bench, monkeypatch):
    from ddt_console import jobs, store
    asked = []
    monkeypatch.setattr(jobs, "submit", lambda action, d, t, *a, **kw: asked.append((action, t["name"])) or 1)
    commits = {"writer": "bbbb", "launcher": "aaaa99"}
    monkeypatch.setattr(store, "latest_build", lambda conn, name: {"id": 1, "meta": {"commit": commits[name]}})
    bench.post("/ddt/devices/benchpi/update-all", follow_redirects=False)
    assert asked == [("update", "writer")]
    assert not store.newer({"record": {"commit": "unknown"}}, {"meta": {"commit": "bbbb"}})


def test_restart_stops_and_starts(bench, monkeypatch):
    from ddtlib import flight
    from ddt_console import jobs, store
    did = []
    monkeypatch.setattr(flight, "stop", lambda host, t, log: did.append("stop"))
    monkeypatch.setattr(flight, "start", lambda host, t, log: did.append("start"))
    monkeypatch.setattr(jobs, "refresh", lambda *a: {})
    monkeypatch.setattr(jobs, "host_for", lambda d: None)
    from ddt_console import db
    with db.session() as conn:
        jobs.execute("restart", store.device(conn, "benchpi"), store.tool(conn, "writer"), None, [], lambda line: None)
    assert did == ["stop", "start"]


def test_search_lists_devices_and_running_tools(bench):
    items = bench.get("/ddt/search.json").json()["items"]
    assert {"/ddt/devices/benchpi", "/ddt/view/benchpi/writer", "/ddt/tools/launcher"} <= {i["href"] for i in items}
    assert bench.get("/ddt/tools/writer/icon.svg").headers["content-type"].startswith("image/svg+xml")


def test_a_browser_that_leaves_first_is_no_error(monkeypatch):
    import asyncio

    import websockets
    from ddt_console import proxy
    from starlette.websockets import WebSocketDisconnect

    class Tool:
        subprotocol, closed = None, False

        async def close(self):
            self.closed = True

        def __aiter__(self):
            return self

        async def __anext__(self):
            await asyncio.sleep(60)

    class Browser:
        client = None
        headers, query_params = {}, {}
        url = type("U", (), {"query": ""})()

        async def accept(self, subprotocol=None): ...

        async def receive(self):
            return {"type": "websocket.disconnect"}

        async def close(self, code=1000):
            raise WebSocketDisconnect(code=1006)

    tool = Tool()

    async def connect(*a, **kw):
        return tool

    monkeypatch.setattr(websockets, "connect", connect)
    asyncio.run(proxy.forward_ws(Browser(), "http://192.0.2.10:1", "ws"))
    assert tool.closed


def test_a_busy_device_does_not_hold_up_another(monkeypatch):
    import threading

    from ddt_console import jobs
    monkeypatch.setattr(jobs, "_pools", {})
    free, order, other = threading.Event(), [], threading.Event()
    first = [jobs.pool(1).submit(lambda n=n: (free.wait(5), order.append(n))) for n in range(8)]
    jobs.pool(2).submit(other.set)
    assert other.wait(2) and order == []
    free.set()
    for f in first:
        f.result(5)
    assert order == list(range(8))


def test_a_tool_opens_on_its_web_page_when_it_has_one(bench, monkeypatch):
    from ddt_console import proxy
    publish(bench, WRITER + 'kiosk = "/panel"\n', "built-in")
    answers(monkeypatch, proxy, lambda r: httpx.Response(200, text="desk" if r.url.path == "/" else "touch"))
    at = "/ddt/view/benchpi/writer"
    assert 'src="/open/benchpi/writer/"' in bench.get(at).text
    page = bench.get(at + "?page=panel").text
    assert 'src="/open/benchpi/writer/panel"' in page and "Touch Panel" in page
    answers(monkeypatch, proxy, lambda r: httpx.Response(200, text="the same"))
    page = bench.get(at).text
    assert 'src="/open/benchpi/writer/panel"' in page and "Touch Panel" not in page
