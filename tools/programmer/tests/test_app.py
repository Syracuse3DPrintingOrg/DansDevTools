"""The API: what writes allow, the terminal on a real pseudo-terminal, files at the door, and the projects' downloads."""

import base64
import hashlib
import json
import time

import pytest
from conftest import at, esp32, flashed, s3, wait_for
from fastapi.testclient import TestClient

from board_programmer import projects
from board_programmer.app import create_app, typed
from board_programmer.demo import MB, esp_app, esp_full
from board_programmer.projects import FetchError, Projects


@pytest.fixture
def etc(tmp_path, monkeypatch):
    folder = tmp_path / "etc"
    folder.mkdir()
    monkeypatch.setenv("DDT_ETC", str(folder))
    return folder


@pytest.fixture
def client(world, etc):
    b = world.bench(patience=0.06)
    with TestClient(create_app(world.home / "state", b)) as c:
        c.bench = b
        yield c


def listen(client, path, **more):
    return client.post("/api/terminal/open", json={"board": at(client.bench, path)["id"], **more})


def heard(client, want: bytes, seconds: float = 12.0) -> bytes:
    got, n, end = b"", 0, time.monotonic() + seconds
    while time.monotonic() < end:
        v = client.get(f"/api/terminal?after={n}").json()
        n = v["n"]
        got += b"".join(base64.b64decode(i["data"]) for i in v["items"] if i["way"] == "in")
        if want in got:
            return got
    raise AssertionError(got[-500:])


def test_with_writes_off_it_only_listens(world, client):
    flashed(esp32(world), "tasmota32", "16.1.0", b"Tasmota").start()
    client.bench.writes = lambda: False
    b = at(client.bench, "1-1.2")
    assert client.get("/api/state").json()["writes"] is False
    for path, body in (("plan", {"kind": "identify", "board": b["id"]}), ("run", {"action": {}, "token": ""}), ("stack", {"op": "start", "id": "x"}),
                       ("terminal/send", {"text": "x"}), ("terminal/do", {"op": "restart"}), ("wifi", {"op": "scan"})):
        r = client.post(f"/api/{path}", json=body)
        assert r.status_code == 403 and "Allow Writes" in r.json()["detail"], path
    assert listen(client, "1-1.2", baud=115200).status_code == 200
    world.boards["1-1.2"].start()
    heard(client, b"Tasmota Version 16.1.0")
    assert world.boards["1-1.2"].sent == []   # listening sent nothing


@pytest.mark.parametrize("speed", [9600, 57600, 74880])
def test_the_speed_is_found_from_what_the_board_says(world, client, speed):
    b = flashed(esp32(world, tty="ttyUSB3"), "tasmota32", "16.1.0", b"Tasmota")
    b.speed = speed
    b.save(quick=False, quiet=True)
    assert listen(client, "1-1.2").status_code == 200
    stop = time.monotonic() + 25
    while time.monotonic() < stop:
        b.start()
        time.sleep(0.6)
        if client.get("/api/terminal?after=0&wait=false").json()["baud"] == speed:
            break
    v = client.get("/api/terminal?after=0&wait=false").json()
    assert v["baud"] == speed and v["auto"]
    b.start()
    heard(client, b"Tasmota Version 16.1.0")
    assert "Tasmota 16.1.0" in client.get("/api/terminal?after=0&wait=false").json()["reading"]["says"]


def test_a_boards_own_usb_port_comes_back_by_itself(world, client):
    b = flashed(s3(world), "x", "1", b"ESPHome version 2026.11.0\0", flash=8)
    listen(client, "1-1.1")
    assert client.get("/api/terminal").json()["auto"] is False
    b.unplug()
    wait_for(lambda: client.get("/api/terminal?after=0&wait=false").json()["state"] == "gone")
    b.plug()
    wait_for(lambda: client.get("/api/terminal?after=0&wait=false").json()["state"] == "open")
    b.start()
    heard(client, b"ESPHome version 2026.11.0")


def test_what_is_sent_arrives_as_it_was_meant(world, client):
    b = flashed(esp32(world), "micropython", "v1.29.0", b"MicroPython v1.29.0 on")
    listen(client, "1-1.2", baud=115200)
    b.start()
    heard(client, b">>> ")
    for body in ({"text": "print(1)", "end": "cr"}, {"text": "\\x03", "end": "none"}, {"text": "01 0A ff", "hex": True}):
        assert client.post("/api/terminal/send", json=body).status_code == 200
    wait_for(lambda: b"".join(b.sent) == b"print(1)\r\x03\x01\x0a\xff")
    assert client.post("/api/terminal/send", json={"text": "xyz", "hex": True}).status_code == 400
    assert typed("C:\\temp \\\\ \\e[0m") == b"C:\temp \\ \x1b[0m"


def test_wifi_goes_to_the_board_and_nowhere_else(world, client):
    b = flashed(esp32(world), "x", "1", b"ESPHome version 2026.11.0\0")
    b.start()
    listen(client, "1-1.2", baud=115200)
    wait_for(lambda: client.post("/api/wifi", json={"op": "info"}).json()["speaks"])
    assert [n["ssid"] for n in client.post("/api/wifi", json={"op": "scan"}).json()["networks"]] == ["Workshop", "Guest", "Printer Setup"]
    r = client.post("/api/wifi", json={"op": "join", "ssid": "Workshop", "password": "wrong-password"})
    assert r.status_code == 409 and "Check the password" in r.json()["detail"]
    assert client.post("/api/wifi", json={"op": "join", "ssid": "Workshop", "password": "s3cret-words"}).json() == {"ok": True, "address": "http://192.0.2.51"}
    assert b"s3cret-words" in b"".join(b.sent)
    everything = json.dumps(client.get("/api/terminal?after=0&wait=false").json()) + str([p.read_bytes() for p in (world.home / "state").glob("*.sqlite*")])
    assert "s3cret-words" not in everything and base64.b64encode(b"s3cret-words").decode()[:14] not in everything


def test_another_sites_page_cannot_act(client):
    r = client.post("/api/plan", json={"kind": "erase", "board": "x"}, headers={"origin": "http://evil.example"})
    assert r.status_code == 403


def test_uploads_are_read_before_they_are_kept(client):
    good = esp_full("ESP32", "shed", "1.0")
    r = client.post("/api/library/upload?name=../../etc/shed.bin", content=good)
    assert r.status_code == 200 and r.json()["file"] == "shed.bin" and r.json()["sha256"] == hashlib.sha256(good).hexdigest()
    assert client.post("/api/library/upload?name=again.bin", content=good).json()["again"]
    r = client.post("/api/library/upload?name=page.bin", content=b"<html>Not Found</html>")
    assert r.status_code == 400 and "not firmware" in r.json()["detail"]
    ident = client.get("/api/library").json()["items"][0]["id"]
    assert client.post("/api/library/edit", json={"id": ident, "chips": ["ESP32-S3"]}).status_code == 409   # the file says what it is for
    assert client.post("/api/library/delete", json={"id": ident}).status_code == 200 and client.get("/api/library").json()["items"] == []


def test_bad_values_are_turned_away(world, client):
    esp32(world)
    ident = at(client.bench, "1-1.2")["id"]
    for path, body in (("terminal/open", {"board": ident, "baud": 12345}), ("terminal/open", {"board": ident, "parity": "X"}), ("terminal/open", {"board": ident, "bits": 9}),
                       ("plan", {"kind": "format-disk", "board": ident}), ("plan", {"kind": "identify", "board": ident, "options": {"speed": 7}}),
                       ("plan", {"kind": "identify", "board": ident, "options": {"ask": "; rm"}}), ("commands", {"commands": [{"label": "", "text": "x"}]}),
                       ("library/from-files", {"name": "../secret"}), ("terminal/open", {"board": ["x"]})):
        r = client.post(f"/api/{path}", json=body)
        assert r.status_code == 400 and isinstance(r.json()["detail"], str), (path, body, r.text)
    assert client.post("/api/plan", json={"kind": "identify", "board": "1-9@4"}).status_code == 404


def test_the_tile_and_the_pages(world, client):
    assert client.get("/api/summary").json()["text"] == "No board plugged in"
    esp32(world)
    world.open = [{"node": "188:0", "pid": 1, "name": "x", "unit": "", "parents": [], "title": ("sdr-monitor", "SDR Monitor")}]
    time.sleep(0.25)
    assert client.get("/api/summary").json()["text"] == "CP210x USB serial adapter, used by SDR Monitor"
    for path in ("/", "/panel", "/static/panel.js", "/static/touch/touch.js", "/favicon.ico", "/healthz"):
        assert client.get(path).status_code == 200


def test_the_history_as_a_spreadsheet_holds_no_formula(client):
    client.bench.shelf.record({"kind": "install", "result": "passed", "what": "=cmd|' /C calc'!A0", "mac": "08:3A:F2:AA:20:02"}, "")
    row = client.get("/api/history.csv").text.splitlines()[1]
    assert "'=cmd" in row and "08:3A:F2:AA:20:02" in row


def test_a_crash_is_decoded_only_with_the_very_build_that_ran(world, client):
    from pathlib import Path
    log = (Path(__file__).parent / "logs/esphome.log").read_bytes()
    from board_programmer import boot
    reading = boot.read(log)
    assert client.bench.decode(reading) == {"file": "", "frames": []}
    client.bench.shelf.add("other.elf", b"\x7fELF\x01\x01" + bytes(200))
    assert client.bench.decode(reading)["file"] == ""


# Projects ---------------------------------------------------------------------------------------------------------

@pytest.fixture
def site(world, bench, monkeypatch):
    """A project's site, with whatever files a test puts there."""
    files: dict[str, bytes] = {}

    def get(url, most=0, on=None, cancel=None):
        projects.permitted(url)
        if url not in files:
            raise FetchError("The project's site could not be reached.")
        if on:
            on(len(files[url]), len(files[url]))
        return files[url]
    monkeypatch.setattr(projects, "get", get)

    def release(data: bytes, digest: str = "", name: str = "esphome-web-esp32.factory.bin"):
        files["https://github.com/x/" + name] = data
        files["https://api.github.com/repos/esphome/firmware/releases/latest"] = json.dumps({"tag_name": "26.12.0", "published_at": "2026-12-01T00:00:00Z", "assets": [
            {"name": name, "size": len(data), "digest": "sha256:" + (digest or hashlib.sha256(data).hexdigest()), "browser_download_url": "https://github.com/x/" + name}]}).encode()
    p = Projects(bench.shelf)
    p.files, p.release = files, release
    return p


def fetched(p, project="esphome", build="esp32"):
    work = p.fetch(project, build)
    wait_for(lambda: work["state"] != "running")
    return work


def test_a_download_is_checked_against_the_projects_own_sum(site):
    site.release(esp_full("ESP32", "esphome-web", "2026.12.0", b"ESPHome version 2026.12.0\0"))
    work = fetched(site)
    item = site.shelf.get(work["id"])
    assert (item["title"], item["checked"], item["licence"], item["chips"]) == ("ESPHome Starter 2026.12.0", "published", "MIT and GPL-3.0", ["ESP32"])
    site.shelf.delete(item["id"])
    site.release(esp_full("ESP32", "esphome-web", "2026.12.0"), digest="0" * 64)
    site.latest("esphome", fresh=True)
    assert "does not match" in fetched(site)["says"] and site.shelf.firmware() == []


def test_a_download_for_another_chip_is_thrown_away(site):
    site.release(esp_full("ESP32-S3", "esphome-web", "2026.12.0"))
    assert "another chip" in fetched(site)["says"] and site.shelf.firmware() == []


def test_without_the_internet_the_last_list_is_used(site):
    site.release(esp_full("ESP32", "esphome-web", "2026.12.0"))
    site.latest("esphome")
    site.files.clear()
    got = site.latest("esphome", fresh=True)
    assert got["old"] and got["version"] == "26.12.0"
    with pytest.raises(FetchError, match="could not be reached"):
        site.latest("tasmota")


@pytest.mark.parametrize("url", ["http://github.com/x", "https://192.0.2.1/x", "https://github.com.evil.example/x", "https://github.com:8443/x", "https://u:p@github.com/x", "file:///etc/passwd"])
def test_only_the_projects_own_hosts_are_spoken_to(url):
    with pytest.raises(FetchError):
        projects.permitted(url)


def test_a_firmware_in_parts_goes_where_its_project_says(site, monkeypatch):
    boot, app = esp_app("ESP32", desc=False, size=2000, flash=8), esp_app("ESP32", "WLED", "16.0.1", b"WLED")
    from board_programmer.demo import USUAL, table
    monkeypatch.setitem(projects.BY_ID["wled"], "boot", {"ESP32": [(0x1000, "b.bin", hashlib.sha256(boot).hexdigest()), (0x8000, "p.bin", hashlib.sha256(table(USUAL)).hexdigest())]})
    site.files.update({projects.WLED_BOOT + "b.bin": boot, projects.WLED_BOOT + "p.bin": table(USUAL), "https://github.com/x/WLED_16.0.1_ESP32.bin": app,
                       "https://api.github.com/repos/wled/WLED/releases/latest": json.dumps({"tag_name": "v16.0.1", "assets": [{"name": "WLED_16.0.1_ESP32.bin", "size": len(app), "browser_download_url": "https://github.com/x/WLED_16.0.1_ESP32.bin"}]}).encode()})
    item = site.shelf.get(fetched(site, "wled")["id"])
    assert [p["offset"] for p in item["parts"]] == [0x1000, 0x8000, 0x10000] and item["whole"] and item["resize"]
    assert item["checked"] == "none"      # this release carried no sum of its own
    assert item["needs"] <= 4 * MB


def test_the_manifest_and_the_station_agree():
    import tomllib
    from pathlib import Path
    root = Path(__file__).resolve().parents[3]
    import sys
    sys.path.insert(0, str(root))
    from ddtlib import manifest, station
    tool = manifest.check(tomllib.loads((root / "tools/programmer/tool.toml").read_text()))
    assert tool["port"] == 8860 and {"dialout", "plugdev"} <= set(tool["groups"]) and tool["category"] == "Buses"
    from board_programmer import programs
    have = set(station.APT) | set(station.PYTHON_TOOLS)
    assert {p for p in programs.PROGRAMS if p != "espefuse"} <= have   # espefuse comes with esptool
