"""The service: the library's checks, timers that outlive a restart, notes, and what the launcher asks."""

import copy
import json
import tomllib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bench_reference import library
from bench_reference.app import create_app
from bench_reference.bench import Clock, Notes, Refused

HERE = Path(__file__).parent.parent


class Time:
    """Both clocks of a device, and a boot to go with them."""

    def __init__(self):
        self.up, self.date, self.id = 1000.0, 1.76e9, "first"

    def pass_(self, s):
        self.up += s
        self.date += s

    def clock(self, path):
        return Clock(path, now=lambda: self.up, wall=lambda: self.date, boot=lambda: self.id)


@pytest.fixture
def when():
    return Time()


@pytest.fixture
def client(tmp_path, when):
    c = TestClient(create_app(tmp_path, when.clock(tmp_path / "clock.json")))
    c.path = tmp_path
    return c


def post(c, **body):
    return c.post("/api/clock", json=body)


# ---------- The library ----------

def test_the_library_holds_together():
    lib = library.load()
    assert len(lib["pinouts"]) >= 35 and len(lib["tables"]) >= 24


def test_every_pinout_was_checked_twice():
    # Two sources, and for each what it shows: a mirrored drawing is the mistake to catch.
    for p in library.load()["pinouts"]:
        assert len({s["name"] for s in p["sources"]}) >= 2, p["id"]
        assert all(s.get("face") and s.get("url") for s in p["sources"]), p["id"]
    for t in library.load()["tables"]:
        assert t.get("sources"), t["id"]


def test_words_are_for_people():
    text = "\n".join(p.read_text() for p in (HERE / "bench_reference" / "facts").rglob("*.toml")) + "\n".join((HERE / "bench_reference" / "static" / n).read_text() for n in ("calcs.js", "tools.js", "panel.js", "calc/made.js", "calc/answers.js"))
    assert "\u2014" not in text and "\\u2014" not in text


GOOD = {"title": "T", "group": "USB", "words": "w", "says": "s", "view": "v", "flip": "f", "shape": "jst", "rows": ["1 2"], "pins": [["1", "A", "gnd", ""], ["2", "B", "io", ""]]}


@pytest.mark.parametrize("change,says", [({"rows": ["1 2 3"]}, "differ"), ({"rows": ["1 1"]}, "twice|differ"), ({"pins": [["1", "A", "gnd", ""], ["1", "B", "io", ""]]}, "once"), ({"pins": [["1", "A", "red", ""], ["2", "B", "io", ""]]}, "kind"), ({"flip": ""}, "face"),
                                         ({"shape": "blob"}, "shape"), ({"pins": [["1", "A", "gnd", "", "puce"], ["2", "B", "io", ""]]}, "colour"), ({"extra": 1}, "unknown"), ({"sources": [{"name": "x", "url": "http://example.com"}]}, "https")])
def test_a_bad_pinout_is_refused(change, says):
    assert library.pinout(copy.deepcopy(GOOD), "x")
    with pytest.raises(library.BadData, match=says):
        library.pinout({**copy.deepcopy(GOOD), **change}, "x")


def test_a_table_with_a_short_row_is_refused():
    with pytest.raises(library.BadData, match="cells"):
        library.table({"title": "T", "group": "g", "words": "w", "says": "s", "columns": ["a", "b"], "rows": [["1"]]}, "x")


# ---------- Timers ----------

def test_a_timer_runs_and_rings_once(client, when):
    t = post(client, op="add", seconds=60, name="  Epoxy \n mix ").json()["timers"][0]
    assert t["name"] == "Epoxy mix" and t["running"] and t["left"] == 60
    when.pass_(59)
    s = client.get("/api/summary").json()
    assert s["text"] == "Epoxy mix: 1 s left" and s["alerts"] == []
    when.pass_(2)
    a = client.get("/api/summary").json()["alerts"]
    assert a == [{"id": "timer-1-1", "title": "Epoxy mix is done", "text": "It ran for 1 min.", "tone": "warn"}]
    assert client.get("/api/clock").json()["timers"][0]["left"] == -1
    post(client, op="seen", id=1)
    assert client.get("/api/summary").json()["alerts"] == []
    # Run again it is a new alert, or the launcher would keep quiet about it.
    post(client, op="again", id=1)
    when.pass_(61)
    assert client.get("/api/summary").json()["alerts"][0]["id"] == "timer-1-2"


def test_pause_more_reset(client, when):
    post(client, op="add", seconds=100)
    when.pass_(40)
    assert post(client, op="pause", id=1).json()["timers"][0]["left"] == 60
    when.pass_(500)
    assert client.get("/api/clock").json()["timers"][0]["left"] == 60
    post(client, op="start", id=1)
    when.pass_(10)
    assert post(client, op="more", id=1).json()["timers"][0]["left"] == 110
    assert post(client, op="reset", id=1).json()["timers"][0] == {"id": 1, "name": "1 min 40 s timer", "seconds": 100, "running": False, "left": 100, "done": False, "seen": False}
    assert post(client, op="name", id=1, name="Tea").json()["timers"][0]["name"] == "Tea"
    assert post(client, op="remove", id=1).json()["timers"] == []


def test_a_minute_more_after_it_rang_is_a_minute(client, when):
    post(client, op="add", seconds=10)
    when.pass_(300)
    assert post(client, op="more", id=1).json()["timers"][0]["left"] == 60


def test_setting_the_clock_does_not_move_a_timer(tmp_path, when):
    c = when.clock(tmp_path / "c.json")
    c.act("add", {"seconds": 600})
    when.date += 86400 * 365          # the network has just told the device the date
    when.up += 60
    assert c.state()["timers"][0]["left"] == 540


def test_timers_outlive_a_restart_of_the_service_and_of_the_device(tmp_path, when):
    c = when.clock(tmp_path / "c.json")
    c.act("add", {"seconds": 600, "name": "Bake"})
    c.act("watch-start", {})
    when.pass_(100)
    again = when.clock(tmp_path / "c.json").state()
    assert again["timers"][0]["left"] == 500 and again["watch"]["elapsed"] == 100
    # The device restarts: the clock that counts from boot begins again, and the date says two minutes went by.
    c.act("watch-lap", {})
    when.id, when.up = "second", 20.0
    when.date += 120
    s = when.clock(tmp_path / "c.json").state()
    assert s["timers"][0]["left"] == pytest.approx(380) and s["watch"]["elapsed"] == pytest.approx(220) and s["watch"]["laps"] == [100]
    # A device with no clock of its own can come back in the past: then no time is taken off.
    when.id, when.date = "third", 1.0e9
    assert when.clock(tmp_path / "c.json").state()["timers"][0]["left"] == pytest.approx(500)


def test_a_damaged_file_is_an_empty_one(tmp_path, when):
    for text in ("", "{", "[]", '{"boot": 1}', json.dumps({"boot": "first", "at": 0, "wall": 0, "seq": 1, "timers": [{"id": "x"}], "watch": {}})):
        (tmp_path / "c.json").write_text(text)
        assert when.clock(tmp_path / "c.json").state()["timers"] == []


@pytest.mark.parametrize("body", [{"op": "add", "seconds": 0}, {"op": "add", "seconds": 1e9}, {"op": "add", "seconds": "60"}, {"op": "add", "seconds": True}, {"op": "add"}, {"op": "pause", "id": 9}, {"op": "explode", "id": 1}, {"op": "watch-explode"}, {}])
def test_nonsense_is_refused_in_a_sentence(client, body):
    r = client.post("/api/clock", json=body)
    assert r.status_code == 400 and r.json()["detail"].endswith(".")


def test_twelve_timers_are_enough(client):
    for _ in range(12):
        assert post(client, op="add", seconds=60).status_code == 200
    r = post(client, op="add", seconds=60)
    assert r.status_code == 400 and "Remove one" in r.json()["detail"]


def test_the_stopwatch(client, when):
    post(client, op="watch-start")
    when.pass_(1.5)
    post(client, op="watch-lap")
    when.pass_(1)
    assert client.get("/api/summary").json()["text"] == "Stopwatch running"
    w = post(client, op="watch-stop").json()["watch"]
    when.pass_(50)
    assert w == {"running": False, "elapsed": 2.5, "laps": [1.5]} == client.get("/api/clock").json()["watch"]
    assert post(client, op="watch-reset").json()["watch"] == {"running": False, "elapsed": 0, "laps": []}


# ---------- Notes ----------

def test_notes_are_kept(client, tmp_path):
    a = client.post("/api/notes", json={"text": "PSU 3\nset to 13.8 V  \n"}).json()
    b = client.post("/api/notes", json={"text": "Meter fuse 440 mA", "pinned": True}).json()
    assert a["text"] == "PSU 3\nset to 13.8 V"
    assert [n["id"] for n in client.get("/api/notes").json()["notes"]] == [b["id"], a["id"]]
    client.post("/api/notes", json={"id": a["id"], "text": "PSU 3\nset to 14.1 V"})
    kept = Notes(client.path / "notes.json").list()
    assert [n["text"] for n in kept] == ["Meter fuse 440 mA", "PSU 3\nset to 14.1 V"] and kept[0]["pinned"]
    assert client.post("/api/notes", json={"delete": a["id"]}).json() == {"ok": True}
    assert client.post("/api/notes", json={"delete": a["id"]}).status_code == 400


def test_notes_have_limits(tmp_path):
    n = Notes(tmp_path / "n.json")
    for text in ("", "  \n ", None, 7, "x" * 8001):
        with pytest.raises(Refused):
            n.save(None, text, None)


# ---------- The door ----------

def test_the_pages(client):
    for path in ("/", "/panel"):
        r = client.get(path)
        assert r.status_code == 200 and "__V__" not in r.text and "/static/touch/touch.js" in r.text
    for src in ("/static/calcs.js", "/static/calc/core.js", "/static/touch/touch.js", "/static/icon.svg", "/favicon.ico", "/healthz"):
        assert client.get(src).status_code == 200, src
    lib = client.get("/api/library")
    assert lib.json()["pinouts"] and client.get("/api/library", headers={"if-none-match": lib.headers["etag"]}).status_code == 304


def test_another_sites_page_cannot_act(client):
    r = client.post("/api/clock", json={"op": "add", "seconds": 5}, headers={"origin": "https://example.com"})
    assert r.status_code == 403
    # A form on another page can send text without asking the browser first.
    assert client.post("/api/clock", content='{"op": "add", "seconds": 5}', headers={"content-type": "text/plain"}).status_code == 415
    assert client.post("/api/notes", json={"text": "x" * 70000}).status_code == 413
    assert client.get("/api/clock").json()["timers"] == []


def test_the_manifest_and_the_launcher_agree():
    t = tomllib.loads((HERE / "tool.toml").read_text())
    assert t["category"] == "Reference" and t["summary"] == "/api/summary" and t["port"] == 8850 and t["kiosk"] == "/panel"
    unit = (HERE / "deploy" / "reference.service").read_text()
    assert "--port 8850" in unit and "ProtectSystem=strict" in unit and "NoNewPrivileges=yes" in unit
