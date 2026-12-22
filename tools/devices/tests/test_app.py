"""The tool's own addresses: what they answer, what they refuse, and what they never tell."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from smart_devices import label, pretend, qr
from smart_devices.app import create_app
from smart_devices.vault import Vault
from smart_devices.wire import Trouble

HEAT, LAMP = "020000000007", "020000000001"


@pytest.fixture
def client(bench):
    b = bench(*pretend.house().devices)
    with TestClient(create_app(tool=b.tool, run=False)) as c:
        c.bench = b
        c.portal.call(b.find)
        yield c


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def done(c):
    for _ in range(400):
        j = ok(c.get("/api/job"))["job"]
        if j and not j["running"]:
            return j
        time.sleep(0.02)
    raise AssertionError("the work never ended")


def test_the_list_and_a_device(client):
    r = ok(client.get("/api/devices"))
    assert len(r["items"]) == 23 and "items" not in ok(client.get("/api/devices", params={"rev": r["rev"]}))
    d = ok(client.get("/api/device", params={"key": "020000000002"}))
    assert "very weak" in d["says"]
    assert any("only reports" in f["title"] for f in d["found"]) and "raw" not in d
    assert client.get("/api/device", params={"key": "nobody"}).status_code == 404
    s = ok(client.get("/api/summary"))
    assert s["text"].startswith("23 devices") and s["tone"] == "warn"
    assert ok(client.get("/healthz"))["devices"] == 23


def test_a_heater_is_asked_about(client, allow):
    c, body = client, {"key": HEAT, "control": "relay:0", "verb": "off"}
    q = ok(c.post("/api/device/act", json=body))
    assert "Turn off Space Heater?" in q["says"] and "drawing 1," in q["says"] and not c.bench.changed
    assert ok(c.post("/api/device/act", json={**body, "verb": "on", "confirm": q["confirm"]}))["confirm"]           # good for that one thing only
    assert not c.bench.changed
    q = ok(c.post("/api/device/act", json=body))
    assert ok(c.post("/api/device/act", json={**body, "confirm": q["confirm"]}))["control"]["on"] is False
    assert ok(c.post("/api/device/act", json={**body, "confirm": q["confirm"]}))["confirm"]                       # and once
    assert len(c.bench.changed) == 1
    assert ok(c.post("/api/device/act", json={"key": LAMP, "control": "switch:0", "verb": "off"}))["ok"]           # a coffee machine is not


def test_setting_up_two(client, allow):
    c = client
    ok(c.post("/api/recipes", json={"name": "New Plug", "settings": {"cloud": False, "power_on": "off", "tz": "Europe/London", "password": "device-pass", "mqtt": {"on": True, "host": "broker.example.com", "port": 1883, "user": "plugs", "password": "mqtt-secret"}}}))
    r = ok(c.get("/api/recipes"))["items"][0]
    assert r["settings"]["mqtt"]["has_password"] and r["settings"]["password"] is True and "secret" not in json.dumps(r) and "device-pass" not in json.dumps(r)
    body = {"recipe": r["id"], "devices": [{"key": LAMP, "name": "Kettle"}, {"key": "020000000011"}]}
    p = ok(c.post("/api/setup/plan", json=body))
    assert "Coffee Machine and Desk Strip" in p["says"] and "will restart" in p["says"] and "device-pass" not in json.dumps(p) and not c.bench.changed
    assert c.post("/api/setup/apply", json={**body, "devices": body["devices"][:1], "confirm": p["confirm"]}).status_code == 409
    p = ok(c.post("/api/setup/plan", json=body))
    ok(c.post("/api/setup/apply", json={**body, "confirm": p["confirm"]}))
    j = done(c)
    states = [{s["id"]: s["state"] for s in row["steps"]} for row in j["rows"]]
    assert states[0] == {"name": "changed", "power_on": "changed", "tz": "changed", "mqtt": "changed", "cloud": "changed", "password": "changed"}, j
    assert states[1] == {"power_on": "changed", "tz": "changed", "mqtt": "changed", "cloud": "none", "password": "none"}, j
    assert "mqtt-secret" not in json.dumps(j)
    # A recipe pointed at another server does not take the old server's password along.
    s = {**r["settings"], "mqtt": {"on": True, "host": "other.example.com", "port": 1883, "user": "plugs"}}
    assert "Type the MQTT user's password" in c.post("/api/recipes", json={"id": r["id"], "name": "New Plug", "settings": s}).json()["detail"]
    ok(c.post("/api/recipes/delete", json={"id": r["id"]}))
    assert not c.bench.tool.vault.has(f"recipe:{r['id']}:mqtt")


@pytest.mark.parametrize("address, says", [
    ({"ip": "192.0.2.21"}, "belongs to Porch Light"), ({"ip": "192.0.2.1"}, "the router"), ({"ip": "192.0.2.5"}, "in your hand"), ({"ip": "10.0.0.5"}, "not on the same network"), ({"ip": "192.0.2.255"}, "not on the same network"), ({"ip": "x"}, "four numbers")])
def test_addresses_that_would_lose_a_device(client, address, says):
    body = {"devices": [{"key": LAMP, "address": {"mode": "static", "mask": "255.255.255.0", "gateway": "192.0.2.1", "dns": "", **address}}], "settings": {}}
    r = client.post("/api/setup/plan", json=body)
    assert r.status_code == 400 and says in r.json()["detail"]


def test_backups_travel(client, allow):
    c = client
    ident = ok(c.post("/api/backup", json={"keys": [LAMP]}))["id"]
    f = ok(c.get("/api/backup/file", params={"id": ident}))
    assert f["format"] == "ddt-smart-device/1" and f["config"]["config"]["cloud"]["enable"] is True
    c.bench.world.devices[0].s["config"]["cloud"]["enable"] = False
    diff = ok(c.post("/api/backup/compare", json={"id": ident}))["items"]
    assert [(x["where"], x["a"], x["b"]) for x in diff] == [("config \u203a cloud \u203a enable", "On", "Off")]
    c.bench.tool.files.kept = {"b.json": json.dumps(f).encode(), "c.json": b"[]"}
    assert ok(c.post("/api/backup/import", json={"file": "b.json"}))["key"] == LAMP
    assert c.post("/api/backup/import", json={"file": "c.json"}).status_code == 400
    q = ok(c.post("/api/backup/restore", json={"id": ident}))
    assert "Coffee Machine" in q["says"] and "Not put back: Wi-Fi" in q["says"]
    ok(c.post("/api/backup/restore", json={"id": ident, "confirm": q["confirm"]}))
    assert done(c)["tone"] == "ok" and c.bench.world.devices[0].s["config"]["cloud"]["enable"] is True


def test_updates_name_each_device(client, allow):
    c = client
    q = ok(c.post("/api/updates/run", json={"keys": ["02000000000e", LAMP]}))
    assert "Update Fridge and Coffee Machine?" in q["says"] and "fine for Fridge" in q["says"]
    assert c.post("/api/updates/run", json={"keys": ["02000000000c"]}).status_code == 400               # it cannot fetch its own
    assert c.post("/api/updates/run", json={"keys": [LAMP, LAMP]}).status_code == 400
    r = c.post("/api/firmware", json={"key": "02000000000a", "file": "tasmota.bin"})
    assert r.status_code == 400 and "for an ESP8266" in r.json()["detail"]


def test_other_sites_and_other_things_are_refused(client):
    c = client
    assert c.post("/api/find", json={}, headers={"origin": "http://evil.example.com"}).status_code == 403
    for path, body in (("find", {"range": "8.8.8.0/24"}), ("add", {"address": "example.com"}), ("add", {"address": ""}), ("settings", {"watch": 7}), ("mqtt/connect", {"host": "a b"}), ("mqtt/connect", {"host": "x", "port": "1"}),
                       ("mqtt/connect", {"host": "x", "topics": "a/#/b"}), ("label/draw", {"name": ""}), ("label/settings", {"server": "ftp://x"}), ("setup/plan", {"devices": "all"}), ("setup/plan", {"devices": [{"key": LAMP}], "settings": {"tz": "../x"}}),
                       ("setup/plan", {"devices": [{"key": LAMP}], "settings": {}}), ("backup", {"keys": []}), ("recipes", {"name": "x", "settings": {}}), ("device/edit", {"key": LAMP, "careful": 7})):
        r = c.post(f"/api/{path}", json=body)
        assert r.status_code in (400, 502), (path, body, r.text)
        assert isinstance(r.json()["detail"], str) and "Error" not in r.json()["detail"]
    assert c.get("/api/files").status_code == 200 and c.get("/api/qr", params={"text": "x" * 300}).status_code == 400


def test_the_password_of_a_device(client):
    c = client
    locked = next(r for r in ok(c.get("/api/devices"))["items"] if r["locked"])["key"]
    r = c.post("/api/device/password", json={"key": locked, "password": "nope-nope"})
    assert r.status_code == 400 and "does not accept that password" in r.json()["detail"] and not c.bench.tool.vault.has(f"{locked}:web")
    d = ok(c.post("/api/device/password", json={"key": locked, "password": "lamp-office"}))
    assert not d["locked"] and d["title"] == "Office Lamp" and "lamp-office" not in json.dumps(d)


def test_the_demo_is_a_house_of_its_own(client):
    c = client
    assert ok(c.get("/demo/api/state"))["demo"] is True and ok(c.get("/api/state"))["demo"] is False
    demo = c.app.state.demo
    assert demo is not c.bench.tool and type(demo.door._wire).__name__ == "World"
    assert c.get("/panel").status_code == 200 and "Smart Devices" in c.get("/").text


def test_nothing_secret_is_left_readable(tmp_path):
    v = Vault(tmp_path / "s.json")
    v.set("a:web", "http://192.0.2.20:80", "word")
    assert (tmp_path / "s.json").stat().st_mode & 0o777 == 0o600
    again = Vault(tmp_path / "s.json")
    assert again.get("a:web", "http://192.0.2.20:80") == ("admin", "word") and again.get("a:web", "https://192.0.2.20:443") is None and again.elsewhere("a:web", "http://192.0.2.21:80") == "http://192.0.2.20:80"
    (tmp_path / "s.json").write_text("{broken")
    assert not Vault(tmp_path / "s.json").has("a:web")


# Labels --------------------------------------------------------------------------------------------------------------------

FIELDS = {"name": "Porch <Light>", "ip": "192.0.2.21", "mac": "02:00:00:00:00:02", "model": "Shelly Plus 1PM", "flashed": "2026-12-19", "features": "Static IP | Power monitoring"}


def test_a_label(client):
    svg = label.svg(FIELDS)
    assert "Porch &lt;Light&gt;" in svg and "<Light>" not in svg and "IP 192.0.2.21" in svg
    level, mask, words = qr.read_back(qr.matrix("192.0.2.21\n02:00:00:00:00:02"))
    assert level == "M" and 0 <= mask < 8 and words
    f = ok(client.get("/api/label", params={"key": HEAT}))["fields"]
    assert f["mac"] == "02:00:00:00:00:07" and f["features"] == "Power monitoring"          # and nothing about what it lacks
    assert client.post("/api/label/draw", json=FIELDS).headers["content-type"].startswith("image/svg+xml")


@pytest.fixture
def server():
    """A PrintCorral server, as docs/API.md has it."""
    asked = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def _say(self, code, body, **headers):
            raw = json.dumps(body).encode()
            self.send_response(code)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            asked.append((self.path, self.headers.get("Authorization"), None))
            if self.headers.get("Authorization") != "Bearer pc_key":
                return self._say(401, {"title": "Unauthorized"})
            if self.path.startswith("/api/v1/printers"):
                return self._say(200, {"data": [{"id": "p-1", "name": "Bench", "loadedStock": {"name": "3 x 1 in"}}], "nextCursor": None})
            if self.path.startswith("/api/v1/designs"):
                return self._say(200, {"data": [{"id": "bin", "name": "Bin", "fields": [{"key": "bin"}]}, {"id": "d-1", "name": "Smart home device", "fields": [{"key": k} for k in FIELDS]}], "nextCursor": None})
            return self._say(200, {"id": "job-1", "state": "completed"})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            asked.append((self.path, self.headers.get("Idempotency-Key"), body))
            if body["printer"] == "gone":
                return self._say(302, {}, Location="http://192.0.2.9/")
            self._say(409, {"detail": "The printer is out of labels."}) if body["printer"] == "empty" else self._say(201, {"id": "job-1", "state": "pending"})
    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}", asked
    s.shutdown()


def test_printing(client, allow, server):
    at, asked = server
    c, tool = client, client.bench.tool
    tool.printer = label.Printer(tool.vault)
    ok(c.post("/api/label/settings", json={"server": at, "key": "pc_wrong"}))
    assert "does not accept this key" in c.get("/api/label/choices").json()["detail"]
    s = ok(c.post("/api/label/settings", json={"key": "pc_key"}))
    assert s["has_key"] and not s["ready"] and "pc_key" not in json.dumps(s)
    got = ok(c.get("/api/label/choices"))
    assert got["printers"] == [{"id": "p-1", "name": "Bench", "stock": "3 x 1 in"}] and got["designs"][0]["id"] == "d-1"      # the one that suits comes first
    assert c.post("/api/label/print", json=FIELDS).status_code == 409
    ok(c.post("/api/label/settings", json={"printer": "p-1", "printer_name": "Bench", "design": "d-1", "design_name": "Smart home device"}))
    assert ok(c.post("/api/label/print", json=FIELDS))["says"] == "The label is printed."
    path, once, body = next(x for x in asked if x[2])
    assert path == "/api/v1/jobs" and once and body == {"printer": "p-1", "name": "Label for Porch <Light>", "document": {"kind": "designs", "designId": "d-1", "rows": [FIELDS]}}
    ok(c.post("/api/label/settings", json={"printer": "empty"}))
    assert "out of labels" in c.post("/api/label/print", json=FIELDS).json()["detail"]
    ok(c.post("/api/label/settings", json={"printer": "gone"}))
    assert c.post("/api/label/print", json=FIELDS).status_code == 502                                  # a redirect is not followed
    # Another server is not sent the key of the first.
    ok(c.post("/api/label/settings", json={"server": "labels.example.com"}))
    assert "needs an API key" in c.get("/api/label/choices").json()["detail"]
    assert label.server("Labels.example.com") == "http://labels.example.com:8631" and label.server("https://x.example.com/") == "https://x.example.com:443"
    for bad in ("http://user:pass@x", "http://x/path", "javascript:alert(1)", "http://", "x:99999", "a b", "x?y"):
        with pytest.raises(Trouble):
            label.server(bad)
