import time

import pytest

NEC = {"protocol": "NEC", "address": 4, "command": 8}


def writes(client):
    (client.etc / "remote.allow-writes").write_text("{}")


def test_the_page_and_the_tile(client):
    for path in ("/", "/panel", "/healthz", "/favicon.ico", "/static/panel.js", "/static/touch/touch.js", "/api/gear", "/api/pins"):
        assert client.get(path).status_code == 200, path
    began = time.monotonic()
    assert client.get("/api/summary").json() == {"text": "No remotes learned yet", "tone": ""}
    assert time.monotonic() - began < 0.05


def test_without_writes_nothing_is_sent(client):
    rid = client.post("/api/import", json={"name": "TV", "text": "Power: 0000 006D 0000 0002 0157 00AC 0015 0689"}).json()["id"]
    for path, body in (("/api/send", {"op": "down", "signal": NEC}), ("/api/send", {"op": "tap", "signal": NEC}), ("/api/try", {}), ("/api/run", {"id": rid})):
        r = client.post(path, json=body)
        assert r.status_code == 409 and "Allow Writes" in r.json()["detail"], path


def test_a_remote_in_and_out(client):
    text = "Filetype: IR signals file\nVersion: 1\n#\nname: Vol_up\ntype: parsed\nprotocol: NEC\naddress: 04 00 00 00\ncommand: 08 00 00 00\n"
    r = client.post("/api/import", json={"name": "My TV", "text": text}).json()
    got = client.get(f"/api/remotes/{r['id']}").json()
    assert got["keys"][0]["name"] == "Volume Up" and got["keys"][0]["words"]["command"] == "08"
    for which in ("flipper", "esphome", "homeassistant", "tasmota", "pronto"):
        out = client.get(f"/api/remotes/{r['id']}/export/{which}").json()
        assert out["name"].startswith("My-TV") and len(out["text"]) > 60
    assert client.get(f"/api/remotes/{r['id']}/export/other").status_code == 404
    client.post("/api/remotes/key", json={"id": r["id"], "name": "Power", "signal": {**NEC, "command": 1}})
    assert client.post("/api/remotes/key/edit", json={"id": r["id"], "key": got["keys"][0]["id"], "name": "power"}).status_code == 400
    client.post("/api/remotes/delete", json={"id": r["id"]})
    assert client.get("/api/state").json()["remotes"] == []


def test_a_remote_from_the_library(client):
    n = next(r["n"] for r in client.get("/api/library").json()["remotes"] if r["maker"] == "Samsung")
    keys = client.get(f"/api/library/{n}").json()["keys"]
    assert client.post("/api/send", json={"op": "tap", "library": n, "key": keys[0]["id"]}).status_code == 409      # writes are off
    r = client.post("/api/library/add", json={"n": n, "name": "Den"}).json()
    assert len(client.get(f"/api/remotes/{r['id']}").json()["keys"]) == len(keys)
    assert client.get("/api/library/99999").status_code == 404 and client.post("/api/library/add", json={"n": "x"}).status_code == 404


def test_the_demo_in_one_go(client):
    client.get("/demo/api/state")
    time.sleep(0.6)
    client.post("/demo/api/demo", json={"op": "press", "id": "tv", "key": "Mute"})
    end = time.monotonic() + 4
    while time.monotonic() < end and not (s := client.get("/demo/api/state").json())["last"]:
        time.sleep(0.05)
    assert s["last"]["is"][0]["name"] == "Mute"
    assert client.post("/demo/api/import/from-files", json={"name": "projector.ir"}).json()["keys"] == 6
    assert client.get("/api/state").json()["remotes"] == []


def test_another_sites_page_cannot_act(client):
    writes(client)
    assert client.post("/api/send", json={"op": "tap", "signal": NEC}, headers={"origin": "https://example.com"}).status_code == 403


@pytest.mark.parametrize("path,body", [
    ("/api/send", {"op": "tap", "signal": {"protocol": "NEC", "address": 999, "command": 1}}), ("/api/send", {"op": "sing"}), ("/api/send", {"op": "tap", "press": 12345}),
    ("/api/send", {"op": "tap", "remote": "../../etc", "key": "x"}), ("/api/remotes", {"name": ""}), ("/api/remotes", {"name": 5}), ("/api/remotes/edit", {"id": "deadbeef", "name": "x"}),
    ("/api/import", {"name": "x", "text": "nothing"}), ("/api/import/from-files", {"name": "../x"}), ("/api/learn", {"op": "start", "remote": "deadbeef", "names": ["a"]}),
    ("/api/learn", {"op": "start", "remote": "deadbeef", "names": "abc"}), ("/api/sequences", {"name": "x", "steps": []}), ("/api/sequences", {"name": "x", "steps": [{"remote": 1}]}),
    ("/api/pin", {"gpio": 2}), ("/api/pin", {"gpio": "24"}), ("/api/run", {"id": "zzz"})])
def test_odd_requests_are_refused_in_words(client, path, body):
    writes(client)
    r = client.post(path, json=body)
    assert 400 <= r.status_code < 500 and isinstance(r.json()["detail"], str) and r.json()["detail"].endswith(".")
