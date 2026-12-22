import hashlib
import json
import time

import pytest
from fastapi.testclient import TestClient

from power_monitor import __version__, drivers, tester
from power_monitor.app import create_app, integrate
from conftest import FakeIna238, FakeSMBus

HOST = "testserver"


@pytest.fixture
def chip():
    return FakeIna238(shunt_v=0.0375, bus_v=24.0)     # 2.5 A


@pytest.fixture
def client(tmp_path, chip):
    ctx = drivers.Context({}, smbus_factory=lambda n: FakeSMBus({0x40: chip}))
    app = create_app(tmp_path / "state", ctx=ctx, start=False)
    with TestClient(app) as c:
        c.app_ref = app
        yield c


def add_ina(client, **extra):
    r = client.post("/api/channels", json={"type": "ina2xx", "id": "bench", "title": "Bench rail", **extra})
    assert r.status_code == 200, r.text
    return r.json()["channel"]


def test_health_and_page(client):
    assert client.get("/healthz").json() == {"ok": True, "version": __version__}
    client.cookies.set("ui_theme", "slate")
    client.cookies.set("ui_mode", "dark")
    desk = client.get("/").text
    assert "data-dt-desk" in desk and "data-dt-desk" not in client.get("/panel").text and "__V__" not in desk
    page = client.get("/configuration").text
    assert 'data-theme="slate"' in page and 'data-mode="dark"' in page
    for label in ("Channels", "Charts", "Alarms", "Supplies", "Register maps", "Adapters", "Writes", "Export"):
        assert f">{label}</h2>" in page
    assert client.get("/favicon.ico").status_code == 200


def test_version_matches_pyproject():
    import tomllib
    from pathlib import Path
    data = tomllib.loads((Path(__file__).parent.parent / "pyproject.toml").read_text())
    assert data["project"]["version"] == __version__ == "0.5.0"


def test_foreign_origin_is_refused(client):
    r = client.post("/api/channels", json={"type": "ina2xx", "id": "x"}, headers={"origin": "http://evil.example.com"})
    assert r.status_code == 403
    r = client.post("/api/write/commit", json={}, headers={"origin": "http://evil.example.com"})
    assert r.status_code == 403
    assert client.post("/api/channels", json={"type": "ina2xx", "id": "x"},
                       headers={"origin": f"http://{HOST}"}).status_code == 200


def test_channels_poll_and_log(client):
    add_ina(client)
    st = client.get("/api/state").json()
    assert [c["id"] for c in st["channels"]] == ["bench"] and st["writes"]["on"] is False
    r = client.post("/api/channels/bench/read").json()
    assert r["status"] == "ok", r["error"]
    assert r["values"]["current"]["value"] == pytest.approx(2.5, abs=0.001)
    assert "bench.power" in client.get("/api/series").json()["series"]
    s = client.get("/api/samples", params={"series": "bench.power", "minutes": 15}).json()
    assert len(s["samples"]["bench.power"]) == 1
    assert client.get("/api/samples", params={"series": "x;drop"}).status_code == 400
    csv = client.get("/api/export.csv", params=[("series", "bench.power"), ("series", "bench.voltage")]).text
    assert csv.splitlines()[0] == "time_utc,series,value" and "bench.voltage,24.0" in csv
    bad = client.post("/api/channels", json={"type": "ina2xx", "id": "x", "address": "0x99"})
    assert bad.status_code == 400 and "address" in bad.json()["detail"]
    assert client.post("/api/channels/bench/delete").json() == {"ok": True}
    assert client.get("/api/state").json()["channels"] == []


def test_channel_that_fails_is_shown_not_fatal(client):
    add_ina(client, address=0x45)                      # nothing answers there
    r = client.post("/api/channels/bench/read").json()
    assert r["status"] == "error" and "Remote I/O" in r["error"]
    assert client.get("/healthz").status_code == 200


def test_alarms_are_logged_once(client, chip):
    add_ina(client)
    r = client.post("/api/alarms", json={"alarms": {"bench.current": {"max": 2.0}}})
    assert r.status_code == 200
    assert client.post("/api/alarms", json={"alarms": {"bench.current": {"min": 5, "max": 1}}}).status_code == 400
    assert client.post("/api/alarms", json={"alarms": {"../x": {"max": 1}}}).status_code == 400
    client.post("/api/channels/bench/read")
    client.post("/api/channels/bench/read")
    st = client.get("/api/state").json()
    assert "bench.current" in st["alarms"]["active"]
    chip.shunt_v = 0.015                                # 1 A, back inside
    client.post("/api/channels/bench/read")
    kinds = [e["kind"] for e in client.get("/api/events").json()["events"]]
    assert kinds == ["alarm", "alarm-cleared"]


def test_energy_integration():
    pts = [[i * 60, 100.0] for i in range(61)]
    assert integrate(pts)["wh"] == pytest.approx(100.0)
    slow = [[i * 1800, 100.0] for i in range(3)]          # a channel read every 30 minutes
    assert integrate(slow)["wh"] == pytest.approx(100.0)
    gap = integrate([[0, 100.0], [60, 100.0], [10000, 100.0], [10060, 100.0]])
    assert gap["wh"] == pytest.approx(100 * 120 / 3600, abs=1e-3) and gap["covered_seconds"] == 120


def test_energy_endpoint(client):
    log = client.app_ref.state.log
    now = time.time()
    log.add_samples([(now - 3600 + i * 60, "plug.power", 60.0) for i in range(61)])
    e = client.get("/api/energy", params={"series": "plug.power", "minutes": 120}).json()
    assert e["wh"] == pytest.approx(60.0, rel=0.02)


def test_machine_api_needs_a_key(client, monkeypatch):
    assert client.get("/api/v1/status").status_code == 503
    monkeypatch.setenv("DDT_KEY_SHA256", hashlib.sha256(b"right-key").hexdigest())
    assert client.get("/api/v1/status").status_code == 401
    assert client.get("/api/v1/status", headers={"authorization": "Bearer wrong"}).status_code == 401
    ok = client.get("/api/v1/status", headers={"authorization": "Bearer right-key"})
    assert ok.status_code == 200 and ok.json()["version"] == __version__
    s = client.get("/api/v1/samples", params={"series": "bench.power"}, headers={"authorization": "Bearer right-key"})
    assert s.status_code == 200


def test_writes_are_off_until_the_switch_is_on(client, etc):
    add_ina(client)
    action = {"channel": "bench", "op": "output_off"}
    r = client.post("/api/write/commit", json={"action": action})
    assert r.status_code == 403 and "Writes are off" in r.json()["detail"]
    (etc / "power-monitor.allow-writes").write_text(json.dumps({"on": "2026-12-17T10:00:00Z", "by": "console"}))
    st = client.get("/api/state").json()["writes"]
    assert st == {"on": True, "since": "2026-12-17T10:00:00Z", "by": "console"}
    r = client.post("/api/write/commit", json={"action": action})
    assert r.status_code == 400 and "not a supply" in r.json()["detail"]
    assert client.post("/api/write/prepare", json={"action": {"channel": "bench", "op": "format_disk"}}).status_code == 400


def test_maps_meta_and_adapters(client):
    maps = client.get("/api/maps").json()
    assert maps["problems"] == [] and len(maps["maps"]) >= 12
    assert all(m["verified"] is False and m["sources"] for m in maps["maps"])
    meta = client.get("/api/meta").json()
    assert "ina2xx" in meta["types"] and meta["secrets"]["homeassistant"] == "ha-token"
    a = client.get("/api/adapters").json()
    assert a["tester"]["id"] == "linux-pc"
    ina = next(h for h in a["hints"] if h["protocol"] == "ina2xx")
    assert ina["adapters"] and not any(x["onboard"] for x in ina["adapters"])   # USB bridges only on a PC
    rs = next(h for h in a["hints"] if h["protocol"] == "modbus-rtu")
    assert any(x["usb"] == "0403:6001" for x in rs["adapters"])


@pytest.mark.parametrize("model,want", [("Raspberry Pi 5 Model B Rev 1.0", "pi5"), ("Raspberry Pi 4 Model B Rev 1.4", "pi4"),
                                        ("Raspberry Pi Compute Module 5 Rev 1.0", "cm5"),
                                        ("Raspberry Pi Zero 2 W Rev 1.0", "pi-zero-2w"), ("Some PC", "linux-pc")])
def test_tester_id(tmp_path, model, want):
    f = tmp_path / "model"
    f.write_bytes(model.encode() + b"\x00")
    assert tester.tester_id(str(f)) == (want, model)
    hints = tester.hints(want)
    ina = next(h for h in hints if h["protocol"] == "ina2xx")
    pi_pins = any(x["id"] == "pi-i2c" for x in ina["adapters"]) or any("STEMMA" in x["title"] for x in ina["adapters"])
    assert pi_pins == (want != "linux-pc")


def test_channels_survive_a_restart(tmp_path, chip):
    ctx = drivers.Context({}, smbus_factory=lambda n: FakeSMBus({0x40: chip}))
    with TestClient(create_app(tmp_path / "s", ctx=ctx, start=False)) as c:
        add_ina(c)
    with TestClient(create_app(tmp_path / "s", ctx=drivers.Context({}), start=False)) as c:
        assert [ch["id"] for ch in c.get("/api/state").json()["channels"]] == ["bench"]


def test_background_polling_runs(tmp_path, chip):
    ctx = drivers.Context({}, smbus_factory=lambda n: FakeSMBus({0x40: chip}))
    with TestClient(create_app(tmp_path / "bg", ctx=ctx, start=True)) as c:
        add_ina(c, interval=0.2)
        deadline = time.time() + 5
        while time.time() < deadline:
            ch = c.get("/api/state").json()["channels"][0]
            if ch["status"] == "ok":
                break
            time.sleep(0.05)
        assert ch["status"] == "ok"


def test_device_screen_and_touch_kit(client):
    client.cookies.set("ui_theme", "slate")
    client.cookies.set("ui_mode", "dark")
    r = client.get("/panel")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    page = r.text
    assert 'data-theme="slate"' in page and 'data-mode="dark"' in page
    assert f"?v={__version__}" in page and "__V__" not in page
    for path in ("/static/touch/touch.css", "/static/touch/touch.js", "/static/panel.js", "/static/panel.css"):
        assert path in page
    js = client.get("/static/touch/touch.js")
    assert js.status_code == 200 and "DDTTouch" in js.text
    assert client.get("/static/touch/touch.css").status_code == 200
    assert client.get("/static/panel.js").status_code == 200
    assert client.get("/static/app.js").status_code == 200    # the tool's own /static still answers
