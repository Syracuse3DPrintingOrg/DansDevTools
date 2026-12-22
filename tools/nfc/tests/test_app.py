import time

import pytest
from fastapi.testclient import TestClient

from nfc_tags.app import create_app
from nfc_tags.book import table


@pytest.fixture
def client(tmp_path, monkeypatch):
    (tmp_path / "etc").mkdir()
    monkeypatch.setenv("DDT_ETC", str(tmp_path / "etc"))
    with TestClient(create_app(tmp_path / "state")) as c:
        c.etc = tmp_path / "etc"
        yield c


def demo(client, true, seconds=6):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        s = client.get("/demo/api/state").json()
        if true(s):
            return s
        time.sleep(0.05)
    raise AssertionError(s)


def test_the_page_and_the_tile(client):
    for path in ("/", "/panel", "/healthz", "/favicon.ico", "/static/panel.js", "/static/touch/touch.js", "/api/gear"):
        assert client.get(path).status_code == 200, path
    began = time.monotonic()
    assert client.get("/api/summary").json() == {"text": "No reader connected", "tone": ""}
    assert time.monotonic() - began < 0.05


def test_without_writes_nothing_changes_a_tag(client):
    for path, body in (("/api/plan", {"kind": "write", "options": {"what": "url", "values": {"url": "https://example.com"}}}), ("/api/run", {"action": {}, "token": "x"}),
                       ("/api/stack", {"op": "start", "what": "url", "how": "same", "values": {"url": "https://example.com"}})):
        r = client.post(path, json=body)
        assert r.status_code == 409 and "Allow Writes" in r.json()["detail"], path


def test_a_token_is_good_once_and_only_for_what_was_shown(client):
    demo(client, lambda s: s["reader"]["state"] == "ready")
    ask = {"kind": "write", "options": {"what": "url", "values": {"url": "https://example.com/a"}}}
    p = client.post("/demo/api/plan", json=ask).json()
    other = {**p["action"], "lock": True}
    assert client.post("/demo/api/run", json={"action": other, "token": p["token"]}).status_code == 409
    assert client.post("/demo/api/run", json={"action": p["action"], "token": p["token"]}).status_code == 409
    p = client.post("/demo/api/plan", json=ask).json()
    assert client.post("/demo/api/run", json={"action": p["action"], "token": p["token"]}).status_code == 200


def test_another_sites_page_cannot_act(client):
    r = client.post("/api/reader", json={"id": "i2c"}, headers={"origin": "https://example.com"})
    assert r.status_code == 403


def test_the_wifi_password_is_not_in_the_short_answer_or_the_book(client):
    client.post("/demo/api/demo", json={"op": "put", "id": "wifi"})
    s = demo(client, lambda s: s["tag"])
    assert s["tag"]["says"][0]["secret"] is True and "made-up-password" not in str(s)
    assert client.get("/demo/api/tag").json()["says"][0]["secret"] == "made-up-password"
    assert next(t for t in client.get("/demo/api/tags").json()["items"] if "Workshop" in t["what"])["kept"] is False


def test_the_demo_does_not_touch_the_real_book(client):
    client.post("/demo/api/demo", json={"op": "put", "id": "web"})
    demo(client, lambda s: s["tag"])
    assert client.get("/api/tags").json()["items"] == []


@pytest.mark.parametrize("path,body", [
    ("/api/plan", {"kind": "x" * 99}), ("/api/plan", {"kind": "write", "options": []}), ("/api/compose", {"what": "url", "values": {"url": 5}}),
    ("/api/tags/name", {"uid": "../../x", "name": "a"}), ("/api/rows/from-files", {"name": "../etc/passwd"}), ("/api/job", {"op": "explode"}),
    ("/api/stack/check", {"what": "url", "how": "count", "start": -4, "values": {}}), ("/api/stack", {"op": "dance"})])
def test_odd_requests_are_refused_in_words(client, path, body):
    (client.etc / "nfc.allow-writes").write_text("{}")
    r = client.post(path, json=body)
    assert 400 <= r.status_code < 500 and isinstance(r.json()["detail"], str) and r.json()["detail"].endswith(".")


def test_what_a_tag_says_is_not_run_by_a_spreadsheet():
    assert table(["a"], [["=cmd()"], ["+1"], ["fine"], [3]]) == "a\n'=cmd()\n'+1\nfine\n3\n"


def test_how_much_room_it_takes(client):
    r = client.post("/api/compose", json={"what": "text", "values": {"text": "x" * 300}}).json()
    assert r["ok"] and [f["ok"] for f in r["fits"]] == [False, True, True, True]
    r = client.post("/api/compose", json={"what": "url", "values": {"url": "nope nope"}}).json()
    assert not r["ok"] and "https://" in r["says"]
