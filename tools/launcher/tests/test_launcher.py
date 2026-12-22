import json
import asyncio
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from launcher import tools
from launcher.app import create_app


def manifest(root, name, body):
    d = root / name
    d.mkdir()
    (d / "tool.toml").write_text(body)


@pytest.fixture
def healthy_port():
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path == "/healthz" else 404)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()


@pytest.fixture
def opt(tmp_path, tmp_path_factory, monkeypatch, healthy_port):
    monkeypatch.setenv("LAUNCHER_TOOLS_DIR", str(tmp_path))
    monkeypatch.setenv("LAUNCHER_STATE_DIR", str(tmp_path_factory.mktemp("state")))
    monkeypatch.setenv("LAUNCHER_RECORDS_DIR", str(tmp_path / "no-records"))
    monkeypatch.setenv("LAUNCHER_HELPER", str(tmp_path / "no-helper.sock"))
    manifest(tmp_path, "workbench", f'name = "workbench"\ntitle = "Workbench"\nport = {healthy_port}\n'
                                    'health = "/healthz"\nkiosk = "/panel"\ndeck = "/api/deck"\n'
                                    'description = "Bench   controls"\n')
    free = socket.socket()
    free.bind(("127.0.0.1", 0))
    dead = free.getsockname()[1]
    free.close()
    manifest(tmp_path, "bus-monitor", f'name = "bus-monitor"\ntitle = "Bus monitor"\nport = {dead}\n')
    manifest(tmp_path, "launcher", 'name = "launcher"\nport = 8700\nkiosk = "/"\nhome = true\n')
    manifest(tmp_path, "board", 'name = "board"\nkind = "esp32"\nport = 80\n')
    manifest(tmp_path, "bad", 'name = "Bad Name"\nport = 1\n')
    manifest(tmp_path, "sneaky", 'name = "sneaky"\nport = 9000\nkiosk = "javascript:alert(1)"\ndeck = "//evil"\n')
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "tool.toml").write_text("name = [")
    return tmp_path


def test_lists_tools_with_pages_and_checks_what_it_reads(opt):
    names = [t["name"] for t in tools.installed()]
    # Not itself, not ESP32 firmware, not a bad name or a broken manifest; sorted by title.
    assert names == ["bus-monitor", "sneaky", "workbench"]
    by = {t["name"]: t for t in tools.installed()}
    assert by["workbench"]["path"] == "/panel" and by["workbench"]["deck"] == "/api/deck"
    assert by["workbench"]["description"] == "Bench controls"
    assert by["sneaky"]["path"] == "/" and by["sneaky"]["deck"] == ""
    assert by["bus-monitor"]["path"] == "/"


def test_listing_says_which_answer(opt):
    up = {t["name"]: t["up"] for t in asyncio.run(tools.listing())}
    assert up == {"bus-monitor": False, "sneaky": False, "workbench": True}


def test_screen_follows_posts_and_refuses_unknown_tools(opt):
    client = TestClient(create_app())
    assert client.get("/api/screen").json() == {"open": "", "path": "", "seq": 0}
    assert client.post("/api/screen", json={"open": "workbench"}).json() == {"open": "workbench", "path": "", "seq": 1}
    # Showing what is already shown is not a change.
    assert client.post("/api/screen", json={"open": "workbench"}).json()["seq"] == 1
    assert client.post("/api/screen", json={"open": "nope"}).status_code == 404
    assert client.post("/api/screen", json={"open": 3}).status_code == 400
    assert client.post("/api/screen", json={"open": ""}).json() == {"open": "", "path": "", "seq": 2}


def test_another_sites_page_cannot_change_the_screen(opt):
    client = TestClient(create_app())
    r = client.post("/api/screen", json={"open": "workbench"}, headers={"origin": "http://evil.example"})
    assert r.status_code == 403


def test_page_and_health(opt):
    client = TestClient(create_app())
    assert client.get("/healthz").json()["ok"] is True
    page = client.get("/").text
    assert "launcher.js" in page and "data-theme" in page
    body = client.get("/api/tools").json()
    assert body["device"] and len(body["tools"]) == 3


def test_tools_from_other_repositories_come_from_their_install_records(opt, tmp_path_factory, monkeypatch):
    etc = tmp_path_factory.mktemp("etc")
    monkeypatch.setenv("LAUNCHER_RECORDS_DIR", str(etc))
    (opt / "motion-demo").mkdir()
    (etc / "motion-demo.json").write_text(json.dumps(
        {"tool": "motion-demo", "kind": "pi", "title": "Motion Demo", "port": 80, "kiosk": "/kiosk"}))
    (etc / "gone.json").write_text(json.dumps({"tool": "gone", "kind": "pi", "port": 81}))  # no folder: removed
    (etc / "evil.json").write_text(json.dumps({"tool": "evil", "kind": "pi", "port": 82, "kiosk": "//x"}))
    (opt / "evil").mkdir()
    (etc / "workbench.json").write_text(json.dumps({"tool": "workbench", "kind": "pi", "title": "Other", "port": 1}))
    (etc / "junk.json").write_text("[")
    by = {t["name"]: t for t in tools.installed()}
    assert by["motion-demo"]["path"] == "/kiosk" and by["motion-demo"]["title"] == "Motion Demo"
    assert "gone" not in by and by["evil"]["path"] == "/"
    assert by["workbench"]["title"] == "Workbench"   # its tool.toml wins


def test_a_tools_logo_is_served_as_an_image_that_cannot_run(opt):
    client = TestClient(create_app())
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"/>'
    (opt / "workbench" / "icon.svg").write_bytes(svg)
    (opt / "bus-monitor" / ".ddt-icon.svg").write_bytes(svg)     # a tool from another repository
    (opt / "sneaky" / "icon.svg").symlink_to("/etc/hostname")
    r = client.get("/api/tools/workbench/icon.svg")
    assert r.content == svg and r.headers["content-type"].startswith("image/svg+xml")
    assert "sandbox" in r.headers["content-security-policy"]
    assert client.get("/api/tools/bus-monitor/icon.svg").status_code == 200
    for name in ("sneaky", "nope", "..", "%2e%2e"):
        assert client.get(f"/api/tools/{name}/icon.svg").status_code == 404
    assert {t["name"]: t["icon"] for t in client.get("/api/tools").json()["tools"]} == {
        "workbench": True, "bus-monitor": True, "sneaky": False}
