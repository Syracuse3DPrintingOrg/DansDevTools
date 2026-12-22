"""Cable tests by an Omada switch: against a made-up controller. No real one is asked for anything."""
import http.server
import json
import stat
import threading
import time

import pytest
from fastapi.testclient import TestClient

import demo
from network_tester import omada, perf
from network_tester.pro import OWN_WAY

LOGIN = {"op": "login", "host": "192.168.0.1", "user": "tester", "password": "hidden-one"}
FAR, NEAR = "02-00-00-00-0B-00", "02-00-00-00-0A-00"


@pytest.fixture
def client(tmp_path, monkeypatch):
    (tmp_path / "etc").mkdir()
    monkeypatch.setenv("DDT_ETC", str(tmp_path / "etc"))
    monkeypatch.setattr(perf, "trial", perf.trial)
    monkeypatch.setattr(perf, "is_direct", perf.is_direct)
    monkeypatch.setattr(omada, "PAUSE", 0.01)
    monkeypatch.setattr(demo.Omada, "asked", [])
    with TestClient(demo.make(tmp_path / "state")) as c:
        c.allow = lambda: (tmp_path / "etc" / "network.allow-writes").write_text("")
        yield c


def test_what_the_switch_says_in_words():
    good = omada.outcome({"port": 1, "state": 0, "length": 31, "stateList": [0, 0, 0, 0], "lengthList": [31, 31, 31, 30]})
    assert good["tone"] == "ok" and "31 m" in good["says"] and len(good["pairs"]) == 4
    one = omada.outcome({"port": 1, "state": 1, "length": 14, "stateList": [0, 0, 1, 2], "lengthList": [31, 31, 14, 4]})
    assert one["tone"] == "bad" and one["says"] == "Pair 3: broken or not connected, 14 m from the switch. Pair 4: shorted, under 10 m from the switch."
    cut = omada.outcome({"port": 1, "state": 1, "length": 22, "stateList": [1, 1, 1, 1], "lengthList": [22, 22, 22, 22]})
    assert "All pairs end at 22 m" in cut["says"]
    assert omada.outcome({"port": 1, "state": 5})["tone"] == "warn" and omada.outcome({"port": 1})["tone"] == "warn"
    assert omada.outcome({"port": 1, "state": "x", "stateList": ["y", None], "lengthList": ["z"]})["tone"] == "bad"


def test_only_a_controller_on_a_private_network():
    assert omada.clean_login({**LOGIN, "host": "https://10.0.0.1:8043/"})["port"] == 8043
    for host in ("8.8.8.8", "example.com", "10.0.0.1:0", "10.0.0.1/x", ""):
        with pytest.raises(omada.OmadaError):
            omada.clean_login({**LOGIN, "host": host})


def test_the_password_is_kept_shut_and_never_shown(client, tmp_path):
    assert client.post("/api/cable", json={**LOGIN, "password": "wrong"}).status_code == 400 and not (tmp_path / "state" / "omada.json").exists()
    r = client.post("/api/cable", json=LOGIN)
    assert r.status_code == 200 and "hidden-one" not in r.text + client.get("/api/cable").text
    assert stat.S_IMODE((tmp_path / "state" / "omada.json").stat().st_mode) == 0o600
    client.post("/api/cable", json={"op": "remove_login"})
    assert not (tmp_path / "state" / "omada.json").exists() and client.get("/api/cable").json()["controller"] is None


def test_a_test_needs_writes_and_a_yes_that_names_who_is_cut_off(client):
    ask = {"op": "start", "switch": FAR, "ports": [3]}
    assert client.post("/api/cable", json=ask).status_code == 409
    client.post("/api/cable", json=LOGIN)
    assert client.post("/api/cable", json=ask).status_code == 403
    client.allow()
    got = client.post("/api/cable", json=ask).json()
    assert "Printer loses the connection" in got["says"] and demo.Omada.asked == []
    assert "confirm" in client.post("/api/cable", json={**ask, "ports": [4], "confirm": got["confirm"]}).json() and demo.Omada.asked == []     # a yes to another port
    got = client.post("/api/cable", json=ask).json()
    assert client.post("/api/cable", json={**ask, "confirm": got["confirm"]}).json() == {"ok": True}
    for _ in range(100):
        now = client.get("/api/cable").json()["now"]
        if not now["running"]:
            break
        time.sleep(0.02)
    assert demo.Omada.asked == [(FAR, [3])] and now["tone"] == "bad" and "Pair 3" in now["says"] and "14 m" in now["says"]
    rows = client.get("/api/tests?kind=cable").json()["items"]
    assert "Port 3" in client.get(f"/api/tests/{rows[0]['id']}/report").text and "14 m" in client.get("/api/tests.csv?kind=cable").text


def test_the_way_to_this_tester_is_never_tested(client):
    client.allow()
    shown = client.post("/api/cable", json=LOGIN).json()["switches"]
    shut = {(s["name"], p["port"]): p["why"] for s in shown for p in s["ports"] if p["why"]}
    assert shut[("Workshop", 1)] == OWN_WAY and shut[("Rack 1", 8)] == OWN_WAY and len(shut) == 4                                  # and the two uplinks
    for switch, port in ((FAR, 1), (NEAR, 8), (FAR, 24)):
        assert client.post("/api/cable", json={"op": "start", "switch": switch, "ports": [port]}).status_code in (400, 409)
    for ports in ([], [99], "3", [True], list(range(2, 20))):
        assert client.post("/api/cable", json={"op": "start", "switch": FAR, "ports": ports}).status_code in (400, 409)
    assert demo.Omada.asked == []


class Fake(http.server.BaseHTTPRequestHandler):
    """The controller's own protocol, as version 6.3 speaks it."""
    seen: list = []

    def log_message(self, *a):
        pass

    def answer(self, body=None):
        self.seen.append((self.command, self.path, body))
        path, result = self.path.split("?")[0], {}
        signed = self.headers.get("Csrf-Token") == "tok" and "SID=1" in (self.headers.get("Cookie") or "")
        if path != "/api/info" and not path.endswith("/login") and (not signed or path.startswith("/openapi") and self.headers.get("Omada-Request-Source") != "web-local"):
            self.send_response(401)
            self.end_headers()
            return
        if path == "/api/info":
            result = {"omadacId": "abc"}
        elif path.endswith("/login"):
            result = {"token": "tok"}
        elif path.endswith("/sites"):
            result = {"data": [{"id": "s1", "name": "Home", "deviceAccount": {"password": "shared-secret"}}]}
        elif path.endswith("/devices"):
            result = [{"type": "switch", "mac": FAR, "name": "Workshop", "model": "M", "statusCategory": 1}, {"type": "ap", "mac": NEAR}]
        elif "/ports/" in path:
            result = [{"port": 2, "standardPort": {"unit": 1, "slot": 0, "port": 2}, "type": 1, "name": "Port2", "editEnable": True, "downlinkDevices": []}]
        elif "/full-results/" in path:
            result = {"status": 2, "data": [{"port": 2, "state": 0, "length": 12, "stateList": [0] * 4, "lengthList": [12] * 4}]}
        elif "/increment-results/" in path:
            result = {"status": 2, "data": []}
        raw = json.dumps({"errorCode": 0, "msg": "", "result": result}).encode()
        self.send_response(200)
        if path.endswith("/login"):
            self.send_header("Set-Cookie", "SID=1; Path=/; HttpOnly")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self.answer()

    def do_POST(self):
        self.answer(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))


def test_the_controllers_own_protocol(monkeypatch):
    monkeypatch.setattr(Fake, "seen", [])
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(omada.Controller, "connect", lambda self: omada.http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5))
    try:
        with omada.Controller({"host": "x", "port": 1, "user": "u", "password": "p"}) as c:
            found = c.switches()
            assert "shared-secret" not in json.dumps(found) and [s["name"] for s in found] == ["Workshop"]
            looked = [m for m, p, _ in Fake.seen if not p.endswith("/login")]
            assert set(looked) == {"GET"}                                             # looking changes nothing
            c.start("s1", FAR, found[0]["ports"])
            assert c.progress("s1", FAR) == 2 and c.result("s1", FAR)[1][0]["says"] == "The cable is good, about 12 m long."
    finally:
        server.shutdown()
    start = next(x for x in Fake.seen if "/start/" in x[1])
    assert start == ("POST", f"/openapi/v1/abc/sites/s1/cable-test/device/{FAR}/start/switch", {"portList": [{"port": 2, "standardPort": {"unit": 1, "slot": 0, "port": 2}}]})
    assert Fake.seen[-1][1].endswith("/logout")


def test_another_certificate_gets_no_password(monkeypatch):
    class Sock:
        def getpeercert(self, _):
            return b"other"

    class Connection:
        def __init__(self, *a, **k):
            self.sock = Sock()

        def connect(self):
            pass

        def close(self):
            pass
    monkeypatch.setattr(omada.http.client, "HTTPSConnection", Connection)
    with pytest.raises(omada.OmadaError, match="certificate"):
        omada.Controller({"host": "x", "port": 1, "user": "u", "password": "p", "print": "00"}).call("/api/info")
