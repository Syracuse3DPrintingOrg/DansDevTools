"""The web app: every address the page uses, what it refuses, and what it costs while there is no scope."""

import json
import re
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from oscilloscope import bench
from oscilloscope.app import STATIC, create_app
from oscilloscope.fake_scpi import RigolDho, RigolZ, Server, Siglent

LEAK = re.compile(r"Traceback|Errno|NoneType|object at 0x|KeyError|\bnull\b")


class NoBus:
    def list(self):
        return []


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path, NoBus())) as c:
        yield c


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    with TestClient(create_app(tmp_path_factory.mktemp("s"), NoBus())) as c:
        until(c, lambda s: s["scope"])
        yield c


def until(c, what, path="/demo/api/state", seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        s = c.get(path).json()
        if what(s):
            return s
        time.sleep(0.02)
    raise AssertionError(s)


def test_with_no_scope_everything_answers_in_words(client):
    s = client.get("/api/state").json()
    assert s["scope"] is None and s["capture"] is None and not s["writes"]
    assert client.get("/healthz").json()["ok"] and client.get("/api/summary").json() == {"text": "No oscilloscope connected"}
    assert client.get("/api/live?wait=50").status_code == 204
    f = client.get("/api/facts").json()
    assert [g["id"] for g in f["guides"]] == ["ripple", "clock", "baud", "pwm", "hum", "probe"] and f["gear"][0]["best"] and len(f["limits"]) == 3
    for method, path, body in (("get", "/api/spectrum", None), ("get", "/api/xy", None), ("get", "/api/csv", None), ("post", "/api/decode", {}), ("post", "/api/do", {"what": "auto"}),
                               ("post", "/api/test", {"id": "ripple"}), ("post", "/api/calibrate", {"do": "zero"}), ("post", "/api/mask", {"do": "make"}), ("post", "/api/kept", {"kind": "session"}),
                               ("post", "/api/kept/abcdef0123/open", {}), ("get", "/api/kept/../../etc/trace", None), ("post", "/api/do", {"what": "x"}), ("post", "/api/set", {"tdiv": None})):
        r = getattr(client, method)(path, **({"json": body} if body is not None else {}))
        assert r.status_code in (404, 409), path
        assert not LEAK.search(r.text), r.text


def test_the_page_and_its_files(client):
    page = client.get("/panel").text
    desk = client.get("/").text
    assert "data-dt-desk" in desk and "data-dt-desk" not in page and "__V__" not in page + desk
    for path in re.findall(r'(?:src|href)="(/static/[^"]+)"', page + desk):
        assert client.get(path).status_code == 200, path
    # The page reads the same marker and header as the tool writes.
    js = (STATIC / "common.js").read_text()
    assert f"0x{int.from_bytes(b'SCOP', 'big'):X}" in js and "getUint32(4, true)" in js


def test_another_site_cannot_act_and_bodies_are_short(client):
    assert client.post("/api/set", json={"tdiv": 1e-3}, headers={"origin": "https://example.com"}).status_code == 403
    assert client.post("/api/set", json={"tdiv": 1e-3}, headers={"origin": "http://testserver"}).status_code == 200
    try:
        assert client.post("/api/set", content=b"[" + b"1," * 80_000 + b"1]", headers={"content-type": "application/json"}).status_code >= 400
    except Exception as err:                  # cut off, as if the caller had gone
        assert "isconnect" in type(err).__name__


def test_numpy_is_not_loaded_while_there_is_no_scope():
    code = ("import sys, time, tempfile, pathlib\nfrom fastapi.testclient import TestClient\nfrom oscilloscope.app import create_app\n"
            "class B:\n def list(self): return []\n"
            "with TestClient(create_app(pathlib.Path(tempfile.mkdtemp()), B())) as c:\n"
            " c.get('/api/state'); c.get('/api/facts'); c.get('/api/kept'); c.get('/panel'); c.get('/api/summary'); time.sleep(0.3)\n"
            " assert 'numpy' not in sys.modules, 'numpy was loaded'\n")
    subprocess.run([sys.executable, "-c", code], check=True, cwd=Path(__file__).parent.parent, timeout=60)


def test_the_demo_is_a_whole_scope(demo):
    demo.post("/demo/api/scene", json={"scene": "uart"})
    until(demo, lambda s: not s["busy"] and s["settings"]["trigger"]["kind"] == "longer")
    facts, end = {"traces": []}, time.monotonic() + 5
    while not facts["traces"] and time.monotonic() < end:
        r = demo.get("/demo/api/live?since=0&mv=0")
        if r.status_code == 200:
            n = struct.unpack_from("<I", r.content, 4)[0]
            facts = json.loads(r.content[8:8 + n])
    assert facts["traces"] and b"NaN" not in r.content[:n]
    # The same picture is not sent twice, and without news only after a wait.
    assert demo.get(f"/demo/api/live?since={facts['n']}&mv={facts['mv']}").status_code in (200, 204)
    time.sleep(0.3)
    got = demo.post("/demo/api/decode", json={}).json()
    assert got["kind"] == "uart" and got["baud"] == 115200 and "temp=23.5C" in got["text"] and got["items"][0]["t1"] > got["items"][0]["t0"]
    assert got["tone"] == "ok" and "all good" in got["says"], "the character the capture began in the middle of is not counted as wrong"
    assert not demo.get("/demo/api/state").json()["running"], "it is read out of a stopped capture"
    forced = demo.post("/demo/api/decode", json={"kind": "uart", "options": {"baud": 9600, "channel": 0}}).json()
    assert forced["baud"] == 9600 and forced["tone"] == "warn"
    assert "clock on one channel" in demo.post("/demo/api/decode", json={"kind": "i2c"}).json()["says"]
    for bad in ({"kind": "can"}, {"options": {"baud": 1e9}, "kind": "uart"}, {"options": {"format": "9X9"}}, {"options": {"mode": 7}}):
        assert demo.post("/demo/api/decode", json=bad).status_code == 409


def test_spectrum_xy_and_tests_over_the_web(demo):
    demo.post("/demo/api/scene", json={"scene": "sine"})
    until(demo, lambda s: not s["busy"] and s["running"] and s["settings"]["ch"][1]["on"])
    s = demo.get("/demo/api/spectrum").json()
    assert s["peaks"][0]["hz"] == pytest.approx(1000, rel=0.01) and "1.000 kHz" in s["says"] and len(s["hz"]) == len(s["db"]) <= 1800
    assert demo.get("/demo/api/spectrum?channel=5").status_code == 409
    d = demo.get("/demo/api/xy").json()
    assert len(d["x"]) == len(d["y"]) > 200
    demo.post("/demo/api/set", json={"ch": {"1": {"on": False}}})
    until(demo, lambda s: not s["settings"]["ch"][1]["on"])
    time.sleep(0.2)
    assert "both channels" in demo.get("/demo/api/xy").json()["detail"]
    before = demo.get("/demo/api/state").json()["settings"]
    demo.post("/demo/api/test", json={"id": "clock", "options": {"hz": 8e6}})
    until(demo, lambda s: s["test"]["verdict"]["tone"] == "ok")
    assert demo.post("/demo/api/test", json={}).json()["settings"] == before, "the scope goes back to how it was set"


def test_masks_and_references_over_the_web(demo):
    demo.post("/demo/api/scene", json={"scene": "square"})
    until(demo, lambda s: not s["busy"] and s["running"])
    time.sleep(0.3)
    ref = demo.post("/demo/api/kept", json={"kind": "ref", "name": "Good\x00 <b>board</b>"}).json()
    assert ref["name"] == "Good <b>board</b>" and until(demo, lambda s: s["refs"])
    assert demo.get(f"/demo/api/kept/{ref['id']}/trace").content[:4] == b"SCOP"
    assert demo.post("/demo/api/mask", json={"do": "make", "ref": ref["id"]}).status_code == 200
    until(demo, lambda s: s["mask"]["passes"] > 2)
    assert demo.get("/demo/api/mask").json()["bands"]["0"]["hi"]
    assert demo.post("/demo/api/mask", json={"do": "off"}).json()["mask"] is None
    assert demo.post("/demo/api/kept/" + ref["id"], json={"shown": False}).status_code == 200


def test_a_demo_that_was_left_goes_away(tmp_path):
    with TestClient(create_app(tmp_path, NoBus(), demo_rests=1.0)) as c:
        until(c, lambda s: s["scope"])
        first = c.app.state.demo()[0]
        time.sleep(1.8)
        assert first.closing and c.app.state.demo()[0] is not first
        until(c, lambda s: s["scope"])


def test_demo_scene_is_checked_and_can_be_unplugged(demo):
    assert demo.post("/demo/api/scene", json={"scene": ["x"]}).status_code == 409
    demo.post("/demo/api/scene", json={"plugged": False})
    until(demo, lambda s: s["scope"] is None)
    demo.post("/demo/api/scene", json={"plugged": True})
    until(demo, lambda s: s["scope"])


# Bench scopes ---------------------------------------------------------------------------------

@pytest.fixture(params=[RigolZ, RigolDho, Siglent])
def server(request):
    s = Server(request.param())
    yield s
    s.close()


def test_a_bench_scope_is_read_and_its_keys_are_locked(client, server, tmp_path, monkeypatch):
    monkeypatch.setenv("DDT_ETC", str(tmp_path / "etc"))
    s = client.post("/api/bench", json={"host": "127.0.0.1", "port": server.port, "name": ""}).json()
    assert s["model"] == server.instrument.idn.split(",")[1] and "serial" not in s
    status = client.get(f"/api/bench/{s['id']}").json()
    assert status["state"] == "Triggered" and status["on"][:2] == [True, True] and status["tdiv"] == pytest.approx(2e-4)
    shown = client.get(f"/api/bench/{s['id']}/screen")
    assert shown.headers["content-type"] in ("image/png", "image/bmp") and shown.content[:2] in (b"\x89P", b"BM")
    v = client.get(f"/api/bench/{s['id']}/measure?channel=2").json()["v"]
    assert v["vpp"] == 2.0 and v["duty"] == 50.0 and v["rise"] is None, "what it cannot measure is no number"
    state = client.post(f"/api/bench/{s['id']}/read", json={"channels": [1, 2]}).json()
    assert state["capture"]["source"] == s["name"] and not state["running"]
    end = time.monotonic() + 4
    while time.monotonic() < end:
        r = client.get("/api/live?since=0&mv=0")
        facts = json.loads(r.content[8:8 + struct.unpack_from("<I", r.content, 4)[0]]) if r.status_code == 200 else {}
        if facts.get("m", {}).get("ch"):
            break
        time.sleep(0.05)
    one, two = (facts["m"]["ch"][c]["v"] for c in "01")
    assert one["freq"] == pytest.approx(1000, rel=0.01) and one["vpp"] == pytest.approx(2.0, abs=0.1) and two["high"] == pytest.approx(2.0, abs=0.1) and two["low"] == pytest.approx(0.0, abs=0.1)
    refused = client.post(f"/api/bench/{s['id']}/press", json={"key": "stop"})
    assert refused.status_code == 403 and "Writes are off" in refused.json()["detail"] and server.instrument.status != "STOP"
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc" / "scope.allow-writes").write_text("{}")
    assert client.post(f"/api/bench/{s['id']}/press", json={"key": "stop"}).json()["stopped"]
    if server.instrument.idn.startswith("RIGOL"):
        assert client.post(f"/api/bench/{s['id']}/read", json={"channels": [1], "deep": True}).json()["capture"]["samples"] == 12000
    server.cut = True
    assert client.get(f"/api/bench/{s['id']}/screen").status_code == 200, "a broken connection is made again once"
    assert client.post(f"/api/bench/{s['id']}/remove", json={}).json()["ok"] and client.get(f"/api/bench/{s['id']}").status_code == 409


def test_memory_is_read_in_batches_and_only_when_stopped(client):
    server = Server(RigolZ())
    server.instrument.most, server.instrument.depth = 5000, 12000
    s = client.post("/api/bench", json={"host": "127.0.0.1", "port": server.port}).json()
    assert "while it is stopped" in client.post(f"/api/bench/{s['id']}/read", json={"channels": [1], "deep": True}).json()["detail"]
    server.instrument.status = "STOP"
    assert client.post(f"/api/bench/{s['id']}/read", json={"channels": [1], "deep": True}).json()["capture"]["samples"] == 12000
    server.close()


def test_addresses_and_strangers_are_refused(client):
    for host in ("", "1.2.3", "a b", "-x", "224.0.0.1", "0.0.0.0", "x" * 200, "http://192.0.2.1/", None, 5):
        r = client.post("/api/bench", json={"host": host})
        assert r.status_code == 409 and "ddress" in r.json()["detail"], host
    for port in (80, 9100, 70_000, "x", True):
        assert client.post("/api/bench", json={"host": "192.0.2.1", "port": port}).status_code == 409
    other = Server(RigolZ())
    other.instrument.idn = "RIGOL TECHNOLOGIES,DP832,DP8000000000,00.01.16"
    assert "does not know" in client.post("/api/bench", json={"host": "127.0.0.1", "port": other.port}).json()["detail"]
    other.close()
    r = client.post("/api/bench", json={"host": "127.0.0.1", "port": other.port})
    assert r.status_code == 409 and "connections" in r.json()["detail"]


@pytest.mark.parametrize("text,value", [("5.00E-01V", 0.5), ("SARA 5.00E+05Sa/s", 5e5), ("1.00GSa/s", 1e9), ("14Mpts", 14e6), ("9.9E37", None), ("****", None), ("", None), ("4.29E-08S", 4.29e-8), ("-3.5e-3", -0.0035)])
def test_numbers_as_instruments_write_them(text, value):
    got = bench.numeral(text)
    assert got is None if value is None else got == pytest.approx(value)
