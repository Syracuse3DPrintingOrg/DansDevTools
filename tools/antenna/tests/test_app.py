"""The web app: what it answers, what it refuses, and that the page is whole."""

import re
from pathlib import Path

import pytest
from conftest import calibrated, wait_for

from antenna_analyzer import app as module
from antenna_analyzer import bands, gear

STATIC = Path(module.STATIC)
LORA = {"page": "antenna", "start": 690e6, "stop": 1140e6, "points": 201, "opts": {"band": "lora915"}}


def live(c, want="swr", seconds=10, **more):
    q = "&".join(f"{k}={v}" for k, v in more.items())

    def look():
        d = c.get(f"/api/live?want={want}&{q}").json()
        return d if d.get("count") else None
    return wait_for(look, seconds)


def test_the_page_is_whole(client):
    c = client()
    page = c.get("/panel").text
    desk = c.get("/").text
    assert "data-dt-desk" in desk and "data-dt-desk" not in page and "__V__" not in page + desk
    for path in re.findall(r'(?:src|href)="(/static/[^"]+)"', page + desk):
        assert c.get(path).status_code == 200, path
    assert c.get("/healthz").json()["ok"] and c.get("/favicon.ico").status_code == 200
    c.cookies.set("ui_mode", "dark")
    assert 'data-mode="dark"' in c.get("/panel").text


def test_the_page_says_nothing_it_should_not():
    for path in [*STATIC.glob("*.js"), STATIC / "panel.html", *Path(module.__file__).parent.glob("*.py")]:
        text = path.read_text()
        assert not re.search("[\u2014\u2013]", text), path.name
        if path.name != "uibroker_theme.py":
            assert not re.search(r"[\U0001F300-\U0001FAFF]", text), path.name
        if path.suffix == ".js":
            assert not re.search(r"\b(robust|seamless|delve)\b", text, re.I), path.name


def test_without_an_analyzer(client):
    c = client()
    got = c.get("/api/state?need=vna").json()
    assert got["devices"] == [] and got["vna"] is None and got["writes"] is False
    assert c.get("/api/summary").json() == {"text": "No analyzer plugged in", "tone": ""}
    r = c.post("/api/plan", json=LORA)
    assert r.status_code == 409 and r.json()["detail"] == "The analyzer is not connected."
    assert c.get("/api/live").status_code == 409 and c.get("/api/traces").json() == {"traces": []}
    assert len(c.get("/api/lists").json()["gear"]) == len(gear.GEAR)


def test_an_answer_about_an_antenna(client, vna):
    bench, fake = vna
    c = client()
    calibrated(bench, fake)
    assert c.post("/api/plan", json=LORA).status_code == 200
    d = live(c)
    assert len(d["f"]) == 201 and len(d["cols"]["swr"]) == 201 and d["cal"]["use"] == "ours"
    a = wait_for(lambda: c.get("/api/live?want=swr").json().get("answer"))
    assert a["grade"] == "bad" and "868" in a["title"]
    assert c.get(f"/api/live?since={c.get('/api/live').json()['seq']}").status_code == 200
    assert c.post("/api/pause", json={"on": True}).json() == {"paused": True}
    assert wait_for(lambda: c.get(f"/api/live?since={c.get('/api/live').json()['seq']}").json().get("same"))
    assert c.get("/api/live?want=swr,nonsense,re").json()["cols"].keys() == {"swr", "re"}


@pytest.mark.parametrize("change,says", [
    ({"page": "nonsense"}, "pages"), ({"start": "x"}, "frequency"), ({"start": -5}, "frequency"), ({"stop": 1e12}, "frequency"), ({"start": 1000e6, "stop": 900e6}, "higher"),
    ({"points": 1e6}, "points"), ({"points": True}, "points"), ({"start": 915_000_000, "stop": 915_000_050}, "narrower"), ({"speed": "warp"}, "speeds"), ({"speed": []}, "speeds"), ({"average": 0}, "Averaging"),
    ({"opts": {}}, "frequency that matters"), ({"opts": {"f": 915e6, "lo": 920e6, "hi": 930e6}}, "inside the band"), ({"rbw": 10}, "bandwidths"),
    ({"page": "cable", "length": 1e9, "opts": {"vf": 0.66}}, "length"), ({"page": "cable", "length": 5, "opts": {"vf": 3}}, "velocity"), ({"page": "cable", "length": 5, "opts": {"vf": 0.7, "cable": "rope"}}, "cables"),
    ({"page": "part", "opts": {"fixture": "glue"}}, "fixtures")])
def test_a_wrong_request_is_refused_in_words(client, vna, change, says):
    r = client().post("/api/plan", json={**LORA, **change})
    assert r.status_code == 400 and says in r.json()["detail"], r.text


def test_beyond_what_it_reaches(client, vna):
    r = client().post("/api/plan", json={**LORA, "start": 2.4e9, "stop": 2.5e9})
    assert r.status_code == 409 and "10 kHz to 1.5 GHz" in r.json()["detail"]


def test_another_sites_page_can_do_nothing(client, vna):
    c = client(writes=True)
    for path in ("/api/plan", "/api/release", "/api/cal/begin", "/api/generator", "/api/trim/start", "/demo/api/bench"):
        r = c.post(path, json={}, headers={"origin": "https://example.com"})
        assert r.status_code == 403, path


def test_the_calibration_guide(client, vna):
    bench, fake = vna
    c = client()
    assert c.post("/api/cal/step", json={"step": "open"}).status_code == 409
    assert c.post("/api/cal/begin", json={"start": 1e6, "stop": 1.5e9, "points": 101}).json()["done"] == []
    for step in ("open", "short", "load"):
        fake.world.on = step
        assert c.post("/api/cal/step", json={"step": step}).status_code == 202
        g = wait_for(lambda: (lambda x: x if not x["busy"] else None)(c.get("/api/cal").json()["guide"]))
        assert g["said"]["ok"] and step in g["done"]
    # A page that opens now does not take the analyzer out from under the guide.
    r = c.post("/api/plan", json=LORA)
    assert r.status_code == 409 and "calibration is under way" in r.json()["detail"]
    assert c.post("/api/cal/finish", json={}).json()["name"] == "1 MHz to 1.5 GHz"
    got = c.get("/api/cal").json()
    assert got["guide"] is None and got["list"][0]["mine"] and not got["list"][0]["two"]
    ident = got["list"][0]["id"]
    assert c.post("/api/cal/use", json={"use": ident}).json() == {"use": ident}
    assert c.post("/api/cal/use", json={"use": "f" * 12}).status_code == 400
    fake.world.on = "load"
    assert c.post("/api/cal/check", json={"id": ident, "step": "load"}).json()["ok"]
    assert c.post("/api/cal/forget", json={"id": ident}).status_code == 200 and c.get("/api/cal").json()["use"] == "auto"
    assert c.post("/api/cal/forget", json={"id": "../../x"}).status_code == 409


def test_writing_into_the_analyzer_needs_the_switch(client, vna):
    bench, fake = vna
    body = {"start": 1e6, "stop": 1.5e9, "points": 101, "slot": 1}
    r = client().post("/api/cal/begin", json=body)
    assert r.status_code == 403 and "Writes are off" in r.json()["detail"] and bench.guide is None
    assert client(writes=True).post("/api/cal/begin", json=body).status_code == 200


def test_traces_and_files(client, vna):
    bench, fake = vna
    calibrated(bench, fake)
    c = client()
    assert c.post("/api/traces/keep", json={"name": "too soon"}).status_code == 409
    c.post("/api/plan", json=LORA)
    live(c)
    t = c.post("/api/traces/keep", json={"name": "Stub <b>"}).json()
    assert t["name"] == "Stub <b>" and t["two"] and t["best"]["f"] == pytest.approx(868.5e6, rel=0.01)
    two = c.get(f"/api/traces/{t['id']}/file?kind=s2p")
    assert two.headers["content-disposition"] == 'attachment; filename="Stub-b.s2p"' and two.text.count("\n") > 201
    back = c.post("/api/traces/upload?name=..%2F..%2Fevil.s2p", content=two.content).json()
    assert back["name"] == "evil" and back["points"] == 201 and back["two"] and back["best"]["swr"] == pytest.approx(t["best"]["swr"], rel=0.01)
    a, b = (c.get(f"/api/traces/{x['id']}?want=swr,gain").json() for x in (t, back))
    assert a["cols"]["swr"] == pytest.approx(b["cols"]["swr"], rel=1e-3)
    table = c.get("/api/export?kind=csv&name=x").text.splitlines()
    assert table[0].startswith("Frequency (Hz),SWR,Return loss") and len(table) == 202
    assert c.get("/api/export?kind=exe").status_code == 400
    assert "# HZ S RI R 50" in c.get("/api/export?kind=s1p").text
    assert c.post("/api/traces/rename", json={"id": t["id"], "name": "Whip"}).json()["name"] == "Whip"
    assert c.post("/api/traces/delete", json={"id": t["id"]}).json() == {"ok": True}
    assert c.post("/api/traces/delete", json={"id": "../calibrations"}).status_code == 409
    assert [x["name"] for x in c.get("/api/traces").json()["traces"]] == ["evil"]


def test_files_that_are_not(client):
    c = client()
    for body, says in ((b"\x89PNG\r\n\x1a\n\x00\x00", "no measurement"), (b"# HZ S RI R 50\n1 2\n", "too few")):
        r = c.post("/api/traces/upload?name=a.s1p", content=body)
        assert r.status_code == 400 and says in r.json()["detail"]
    assert c.post("/api/traces/upload?name=a.s1p", content=b"1" * 8_000_001).status_code == 413


def test_from_the_devices_own_files(client, monkeypatch):
    c = client()
    asked = []

    def launcher(path, most):
        asked.append(path)
        return b'{"files": [{"name": "a.s1p", "size": 9, "time": 1}, {"name": "b.txt", "size": 9, "time": 1}, {"nonsense": 1}]}' if path == "/api/files" else b"# MHZ S MA R 50\n100 0.5 10\n200 0.4 20\n"
    monkeypatch.setattr(module, "launcher", launcher)
    assert [f["name"] for f in c.get("/api/files").json()["files"]] == ["a.s1p"]
    assert c.post("/api/traces/from-files", json={"name": "a.s1p"}).json()["points"] == 2
    for name in ("../../etc/passwd", "/etc/passwd", "a?x=1", ""):
        assert c.post("/api/traces/from-files", json={"name": name}).status_code == 400
    assert asked == ["/api/files", "/api/files/a.s1p"]


def test_without_the_home_screen(client, monkeypatch):
    monkeypatch.setattr(module.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("refused")))
    r = client().get("/api/files")
    assert r.status_code == 404 and "Files could not be read" in r.json()["detail"]


def test_cutting_a_wire_to_length(client, vna):
    bench, fake = vna
    world = fake.world
    calibrated(bench, fake)
    world.on, c = "wire", client()
    assert c.get("/api/trim").json() == {"on": False}
    assert c.post("/api/trim/cut", json={"cut": 0.005}).status_code == 409
    assert c.post("/api/trim/start", json={"f": 915e6, "name": "LoRa", "kind": "whip"}).json()["on"]
    plan = {"page": "trim", "start": 560e6, "stop": 1120e6, "points": 401, "opts": {"f": 915e6}}
    c.post("/api/plan", json=plan)
    for turn in range(8):
        a = wait_for(lambda: c.get("/api/live").json() and c.get("/api/trim").json().get("advice"))
        if a["done"]:
            break
        assert a["cut"] > 0
        r = c.post("/api/trim/cut", json={"cut": a["cut"]}).json()
        assert len(r["history"]) == turn + 1
        world.length -= a["cut"]
        bench.recut()
    assert a["done"] and 1 <= turn <= 5 and a["tuned"] == pytest.approx(915e6, rel=0.012)
    assert len(c.post("/api/trim/undo").json()["history"]) == turn - 1
    assert c.post("/api/trim/stop").json() == {"on": False} and c.get("/api/trim").json() == {"on": False}


def test_the_spectrum(client, sa):
    c = client()
    assert c.post("/api/plan", json={"page": "spectrum", "start": 88e6, "stop": 108e6, "points": 450, "rbw": 30}).status_code == 200
    d = live(c, kind="sa", hold="true")
    assert d["peaks"][0]["name"] == "FM broadcast" and len(d["held"]["level"][1]) == 450 and d["floor"] < -90
    assert c.post("/api/plan", json={"page": "spectrum", "start": 88e6, "stop": 108e6, "rbw": 7}).status_code == 400


def test_the_generator_needs_the_switch_and_a_yes(client, sa):
    bench, fake = sa
    want = {"on": True, "f": 10e6, "level": -30, "modulation": "off"}
    r = client().post("/api/generator", json=want)
    assert r.status_code == 403 and not fake.out
    c = client(writes=True)
    first = c.post("/api/generator", json=want).json()
    assert "10 MHz at -30 dBm" in first["says"] and not fake.out
    assert "confirm" in c.post("/api/generator", json={**want, "f": 20e6, "confirm": first["confirm"]}).json() and not fake.out     # a yes to something else
    first = c.post("/api/generator", json=want).json()
    assert c.post("/api/generator", json={**want, "confirm": first["confirm"]}).json()["sending"] and fake.out
    assert c.get("/api/generator").json()["sending"] and c.get("/api/summary").json()["text"] == "Signal generator is on"
    assert "confirm" in c.post("/api/generator", json={**want, "confirm": first["confirm"]}).json()                       # a yes is good once
    assert "generator is on" in c.post("/api/plan", json={"page": "spectrum", "start": 88e6, "stop": 108e6}).json()["detail"]
    (Path(module.gate.etc_dir()) / "antenna.allow-writes").unlink()
    assert c.post("/api/generator", json={"on": False}).json() == {"sending": False} and not fake.out                      # off needs no switch
    (Path(module.gate.etc_dir()) / "antenna.allow-writes").write_text("{}")
    assert c.post("/api/generator", json={**want, "level": 5}).status_code == 409


def test_headroom(client, vna):
    c = client()
    assert c.post("/api/headroom", json={"gain": 20, "pad": 20}).json()["ok"]
    assert not c.post("/api/headroom", json={"gain": 40, "pad": 0}).json()["ok"]
    assert c.post("/api/headroom", json={"gain": "x", "pad": 0}).status_code == 400


def test_the_demo_is_a_bench_of_its_own(client, world):
    c = client()
    assert wait_for(lambda: c.get("/demo/api/state?need=vna").json()["vna"])["model"] == "NanoVNA-H4"
    assert c.get("/api/state?need=vna").json()["vna"] is None and world.fakes == []
    assert c.post("/demo/api/plan", json=LORA).status_code == 200
    a = wait_for(lambda: c.get("/demo/api/live?want=swr").json().get("answer"), 10)
    assert "868" in a["title"]
    assert c.post("/demo/api/bench", json={"on": "dummy"}).json()["name"] == "A dummy load"
    assert wait_for(lambda: (c.get("/demo/api/live?want=swr").json().get("answer") or {}).get("grade") == "dummy", 10)
    assert c.post("/demo/api/bench", json={"on": "<script>"}).json()["on"] == "dummy"
    c.post("/demo/api/bench", json={"analyzer": "lite"})
    assert wait_for(lambda: (c.get("/demo/api/state?need=vna").json()["vna"] or {}).get("model") == "LiteVNA", 10)
    assert c.get("/api/summary").json()["text"] == "No analyzer plugged in"


def test_every_band_the_page_offers_can_be_asked_for(client, vna):
    c = client()
    for b in bands.BANDS:
        if b["f"] < 1.4e9:
            r = c.post("/api/plan", json={"page": "antenna", "start": max(10_000, b["f"] * 0.7), "stop": min(1.5e9, b["f"] * 1.3), "points": 101, "opts": {"band": b["id"]}})
            assert r.status_code == 200, (b["id"], r.text)


def test_manifest():
    import tomllib
    root = Path(module.__file__).parents[1]
    t = tomllib.loads((root / "tool.toml").read_text())
    assert (t["name"], t["port"], t["category"]) == ("antenna", 8920, "Radio")
    ids = {a["usb"] for a in t["accessories"]}
    assert ids == {"0483:5740", "04b4:0008", "1781:0a44"}
    unit = (root / "deploy/antenna.service").read_text()
    assert "User=ddt-antenna" in unit and "--port 8920" in unit and "NoNewPrivileges=yes" in unit
