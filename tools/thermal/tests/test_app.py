"""The web app: what it answers, what it refuses, and that the page and the server speak of the same picture."""

import json
import re
import struct
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from thermal_camera import app as app_module
from thermal_camera import visible
from thermal_camera.app import SameOrigin, cell_safe, create_app
from thermal_camera.find import Finder

STATIC = Path(app_module.__file__).parent / "static"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 200
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 200


def nothing():
    return Finder(lambda: {"n": 1, "open": True, "clock": 100_000, "taken": {}}, lambda n: Empty(), lambda: [], lambda: [])


class Empty:
    def answers(self, address):
        return False

    def close(self):
        pass


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path, nothing())) as c:
        yield c


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    with TestClient(create_app(tmp_path_factory.mktemp("state"), nothing())) as c:
        for _ in range(8):
            if c.get("/demo/api/frame?wait=2").status_code == 200:
                break
        yield c


def unpack(raw):
    magic, w, h, n = struct.unpack_from("<4sHHI", raw)
    assert magic == b"THRM" and n % 4 == 0
    return json.loads(raw[12:12 + n]), np.frombuffer(raw, dtype="<i2", offset=12 + n).reshape(h, w) * 0.02


def test_with_nothing_plugged_in(client):
    assert client.get("/healthz").json()["ok"] is True
    assert client.get("/api/summary").json() == {"alerts": [], "text": "No thermal camera plugged in", "tone": ""}
    s = client.get("/api/state").json()
    assert s["sensor"] is None and s["off"] is None and s["clock"] == 100_000
    assert client.get("/api/frame?wait=0").status_code == 204
    for path, body in (("/api/watch", {"do": "start"}), ("/api/record", {"do": "start"}), ("/api/pictures", {}), ("/api/board", {"do": "cold"})):
        r = client.post(path, json=body)
        assert r.status_code == 409 and "Traceback" not in r.text and r.json()["detail"].endswith(".")
    assert client.get("/api/pictures").json() == {"pictures": []} and client.get("/api/recordings").json() == {"recordings": []}


def test_the_page_is_whole(client):
    for path in ("/", "/panel", "/panel?demo=1"):
        page = client.get(path).text
        assert "__V__" not in page
        for src in re.findall(r'(?:src|href)="(/static/[^"?]+)', page):
            assert client.get(src).status_code == 200, src


def test_the_page_reads_what_the_server_packs():
    js = (STATIC / "common.js").read_text()
    assert "0x5448524D" in js and int("5448524D", 16) == int.from_bytes(b"THRM", "big") and "raw[i] * 0.02" in js
    from thermal_camera.record import STEP
    assert STEP == 0.02


def test_a_picture_from_the_demo(demo):
    facts, p = unpack(demo.get("/demo/api/frame?wait=2").content)
    assert p.shape == (24, 32) and facts["hot"]["v"] == pytest.approx(p.max(), abs=0.02) and facts["says"].startswith("The hottest spot is")
    n = facts["n"]
    later = unpack(demo.get(f"/demo/api/frame?since={n}&wait=2").content)[0]
    assert later["n"] > n
    assert demo.get("/api/state").json()["sensor"] is None                      # the demo is not the device


def test_another_sites_page_cannot_act(client):
    for origin, status in (("https://evil.example", 403), ("http://testserver", 200), (None, 200)):
        r = client.post("/api/settings", json={"unit": "F"}, headers={"origin": origin} if origin else {})
        assert r.status_code == status
    assert client.get("/api/state", headers={"origin": "https://evil.example"}).status_code == 200


def test_a_body_that_never_ends_is_cut_off(client):
    from starlette.requests import ClientDisconnect
    try:
        assert client.post("/api/settings", content=b'{"unit": "' + b"x" * 200_000 + b'"}', headers={"content-type": "application/json"}).status_code >= 400
    except ClientDisconnect:
        pass
    assert client.get("/api/state").json()["settings"]["unit"] == "C"


def test_what_is_kept_and_taken_away(demo):
    kept = demo.post("/demo/api/pictures", json={"palette": "clear", "lo": 20, "hi": 60, "name": "Board"}).json()
    ident = kept["id"]
    assert (kept["name"], kept["palette"], kept["lo"], kept["hi"]) == ("Board", "clear", 20, 60)
    _, p = unpack(demo.get(f"/demo/api/pictures/{ident}/raw").content)
    assert p.max() == pytest.approx(kept["hot"], abs=0.02)
    again = demo.post(f"/demo/api/pictures/{ident}", json={"note": "=HYPERLINK(1)\nU3 is short", "emissivity": 0.5, "surface": "own"}).json()
    assert again["hot"] > kept["hot"] and again["note"].startswith("=HYPERLINK")
    csv = demo.get(f"/demo/api/pictures/{ident}/csv").text
    assert "\n=HYPERLINK" not in csv and "# =HYPERLINK(1) U3 is short" in csv
    other = demo.post("/demo/api/pictures", json={}).json()["id"]
    facts, change = unpack(demo.get(f"/demo/api/compare?a={ident}&b={other}").content)
    assert change.shape == (24, 32) and facts["says"] and facts["a"] == "Board"
    assert demo.post(f"/demo/api/pictures/{ident}/delete").json() == {"ok": True}
    assert demo.get(f"/demo/api/pictures/{ident}").status_code == 404
    assert demo.post(f"/demo/api/pictures/{ident}/restore").status_code == 200


@pytest.mark.parametrize("path", ["/api/pictures/..%2f..%2fetc", "/api/pictures/abc", "/api/pictures/000000000000/raw", "/api/recordings/../x/frame", "/api/recordings/000000000000",
                                  "/api/recordings/zz/csv", "/api/compare?a=1&b=2", "/api/pictures/000000000000/photo", "/api/photo"])
def test_names_that_are_not_there(client, path):
    assert client.get(path).status_code in (404, 409)


def test_marks_and_settings_over_the_wire(demo):
    assert demo.post("/demo/api/marks", json={"do": "add", "kind": "spot", "x": 2, "y": 0}).status_code == 400
    marks = demo.post("/demo/api/marks", json={"do": "add", "kind": "spot", "x": 0.5, "y": 0.5}).json()["marks"]
    ident = marks[-1]["id"]
    assert demo.post("/demo/api/marks", json={"do": "change", "id": ident, "above": 70}).json()["marks"][-1]["above"] == 70
    gone = marks[-1]
    assert all(m["id"] != ident for m in demo.post("/demo/api/marks", json={"do": "remove", "id": ident}).json()["marks"])
    assert demo.post("/demo/api/marks", json={"do": "put", "mark": gone}).json()["marks"][-1]["name"] == gone["name"]
    assert demo.post("/demo/api/marks", json={"do": "remove", "id": 99}).status_code == 400
    assert demo.post("/demo/api/settings", json={"surface": "shiny"}).json()["detail"].startswith("Shiny metal reads far too low")
    assert demo.post("/demo/api/settings", json=[1]).status_code == 422


def test_a_photo_is_checked_and_served_as_what_it_is(client):
    assert client.post("/api/photo", content=b"<svg onload=alert(1)>").status_code == 400
    assert client.post("/api/photo", content=b"\xff\xd8\xff" + b"0" * visible.MOST_BYTES).status_code == 413
    assert client.post("/api/photo", content=PNG).json()["align"] is None
    r = client.get("/api/photo")
    assert r.headers["content-type"] == "image/png" and r.headers["x-content-type-options"] == "nosniff" and "sandbox" in r.headers["content-security-policy"]
    good = {"photo": [[0.1, 0.1], [0.9, 0.9]], "thermal": [[0.2, 0.2], [0.8, 0.8]], "aspect": 1.33}
    assert client.post("/api/photo/align", json=good).json()["align"]["aspect"] == 1.33
    for bad in ({}, {**good, "photo": [[0.1, 0.1], [0.12, 0.12]]}, {**good, "aspect": 0}, {**good, "thermal": [[0, "x"], [1, 1]]}):
        assert client.post("/api/photo/align", json=bad).status_code == 400
    client.post("/api/photo/remove")
    assert client.get("/api/state").json()["photo"] is None


def test_photos_come_from_this_devices_files_only(client, monkeypatch):
    asked = []

    def fetch(url, timeout=4.0, says=""):
        asked.append(url)
        return json.dumps({"files": [{"name": "board.jpg", "time": 5, "size": 9}, {"name": "log.txt", "time": 6, "size": 9}, {"name": "big.png", "time": 6, "size": 10**9}]}).encode() if url.endswith("/files") else JPEG
    monkeypatch.setattr(visible, "fetch", fetch)
    assert [p["name"] for p in client.get("/api/photos").json()["photos"]] == ["board.jpg"]
    assert client.post("/api/photo/pick", json={"name": "a b&c.jpg"}).status_code == 200
    assert asked[-1] == "http://127.0.0.1:8700/api/files/a%20b%26c.jpg"
    for bad in ("../settings.json", "", None, 5, ".hidden", "a/b.jpg"):
        assert client.post("/api/photo/pick", json={"name": bad}).status_code == 400


GOOD = {"photo": [[0.1, 0.1], [0.9, 0.9]], "thermal": [[0.2, 0.2], [0.8, 0.8]], "aspect": 1.33}


def test_the_second_camera_is_seen_only_by_those_who_may(tmp_path, monkeypatch):
    others = {"others": False}

    def fetch(url, timeout=4.0, says=""):
        return json.dumps(others).encode() if url.endswith("/api/access") else JPEG
    monkeypatch.setattr(visible, "fetch", fetch)
    app = create_app(tmp_path, nothing())
    with TestClient(app, base_url="http://127.0.0.1:8940", client=("127.0.0.1", 5000)) as here:
        there = TestClient(app, base_url="http://192.0.2.10:8940", client=("192.0.2.77", 5000))
        proxied = TestClient(app, base_url="http://127.0.0.1:8940", client=("127.0.0.1", 5000), headers={"x-forwarded-for": "192.0.2.77"})
        for c in (there, proxied):
            assert c.post("/api/photo/pick", json={"live": True}).status_code == 403
        assert here.post("/api/photo/pick", json={"live": True}).json()["live"] is True
        here.post("/api/photo/align", json=GOOD)
        again = here.post("/api/photo/pick", json={"live": True, "again": True}).json()
        assert again["align"]["aspect"] == 1.33 and again["n"] == 2          # it has not moved, so it lies as it did
        assert here.get("/api/photo").content == JPEG
        assert there.get("/api/photo").status_code == proxied.get("/api/photo").status_code == 403
        # A kept picture has the photo in it, and is no way round that either.
        shelf = app.state.tool.shelf
        for private, code in ((True, 403), (False, 200)):
            ident = shelf.add(np.full((24, 32), 25.0), {"name": "x", "t": 1.0, "private": private}, JPEG)
            assert there.get(f"/api/pictures/{ident}/photo").status_code == code and here.get(f"/api/pictures/{ident}/photo").status_code == 200
        others["others"] = True
        assert there.get("/api/photo").status_code == 200 and there.post("/api/photo/pick", json={"live": True}).status_code == 200
        others["others"] = False
        assert visible.Photo(tmp_path).live is True                          # and still after a restart
        there.post("/api/photo", content=JPEG)                               # one of their own is theirs to see
        assert there.get("/api/photo").status_code == 200
        assert here.post("/api/photo/pick", json={"live": True, "again": True}).status_code == 409


def test_marks_on_a_kept_picture(client):
    p = np.full((24, 32), 25.0)
    p[4, 6] = 80.0
    ident = client.app.state.tool.shelf.add(p, {"name": "x", "t": 1.0})
    put = lambda **b: client.post(f"/api/pictures/{ident}/marks", json=b)  # noqa: E731
    assert put(do="add", kind="area", x=0.1, y=0.1, x2=0.4, y2=0.4).json()["marks"][0]["max"] == 80
    spot = put(do="add", kind="spot", x=0.9, y=0.9).json()["marks"][1]
    assert spot["v"] == 25 and put(do="change", id=spot["id"], x=6.5 / 32, y=4.5 / 24).json()["marks"][1]["v"] == pytest.approx(80, abs=0.1)
    assert put(do="change", id=spot["id"], name="Q1").json()["marks"][1]["name"] == "Q1"
    assert [m["name"] for m in put(do="remove", id=spot["id"]).json()["marks"]] == ["Area 1"]
    assert put(do="remove", id=99).status_code == 400 and put(do="dance", id=1).status_code == 400
    assert client.get(f"/api/pictures/{ident}").json()["marks"][0]["max"] == 80


def test_the_board_check_over_the_wire(demo):
    assert demo.post("/demo/api/board", json={"do": "dance"}).status_code == 409
    assert demo.post("/demo/api/board", json={"do": "cold"}).json()["state"] == "cold"
    assert demo.post("/demo/api/board", json={"do": "again"}).json()["state"] == "aim"
    assert demo.get("/demo/api/rise").status_code in (200, 204)


def test_a_spreadsheet_is_given_no_formula():
    assert [cell_safe(x) for x in ("=1+1", "+a", "@x", "-cmd", "-12.5", "21.3")] == ["'=1+1", "'+a", "'@x", "'-cmd", "-12.5", "21.3"]


def test_it_starts_without_numpy():
    """Half of the memory of this tool is numpy. With no camera it is not there."""
    import subprocess
    import sys
    code = "import sys, thermal_camera.app as a, thermal_camera.find as f; from pathlib import Path; import tempfile; x = a.create_app(Path(tempfile.mkdtemp())); x.state.tool.step.__self__.finder.look(); print('numpy' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=Path(app_module.__file__).parent.parent, timeout=30)
    assert out.stdout.strip() == "False", out.stderr


def test_the_guard_is_plain_asgi():
    """Pictures pass through it many times a second: Starlette's middleware helper would run each in a task of its own."""
    assert not hasattr(SameOrigin, "dispatch")


def test_a_page_for_a_desk_and_one_for_the_screen(client):
    """The console offers Web Page when the two differ."""
    desk, panel = client.get("/"), client.get("/panel")
    assert desk.status_code == panel.status_code == 200 and desk.text != panel.text
    assert "desk.js" in desk.text and "app-sidebar" in desk.text and "desk.js" not in panel.text
    for page in (desk, panel):
        assert "__V__" not in page.text
        for path in re.findall(r'(?:src|href)="(/static/[^"?]+)', page.text):
            assert client.get(path).status_code == 200, path


def test_the_desk_page_asks_only_for_what_there_is(client):
    """Every address in its scripts is a route: a typing mistake there shows only when somebody presses that button."""
    text = "".join((STATIC / f).read_text() for f in ("desk.js", "desk-kept.js"))
    asked = set(re.findall(r"TM\.(?:get|post|fetchPicture)\('(/[a-z]+)", text)) | set(re.findall(r"TM\.api \+ '(/[a-z]+)", text))
    routes = {"/" + r.path.split("/")[2].split("?")[0].split(".")[0] for r in app_module.routes(lambda: None).routes for r in [type("R", (), {"path": "/api" + r.path})]}
    assert len(asked) >= 12 and asked <= routes, asked - routes
