"""Bambuddy's screen shares the relay tested in tools/printcorral; this checks its own wiring and its start page."""

import json
import tomllib
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from sitepanel.app import create_app

ROOT = Path(__file__).parent.parent
OWN = "http://127.0.0.1:8793"


def test_the_unit_and_the_manifest_agree():
    tool = tomllib.loads((ROOT / "tool.toml").read_text())
    unit = (ROOT / "deploy" / "bambuddy.service").read_text()
    assert f"--tool {tool['name']} " in unit and f"--port {tool['port']}" in unit
    assert tool["kiosk"] == "/ddt/start" and set(tool["secrets"]) == {"url", "bambuddy-key", "page"}


@pytest.fixture
def start(tmp_path, monkeypatch):
    for name in ("url", "bambuddy-key", "page"):
        monkeypatch.setenv(f"DDT_SECRET_{name.upper().replace('-', '_')}_FILE", str(tmp_path / name))
    (tmp_path / "url").write_text("http://192.0.2.10:8000")
    client = TestClient(create_app("bambuddy", "Bambuddy", 8793), base_url=OWN, follow_redirects=False)

    def ask(headers=None, **files):
        for name, text in files.items():
            (tmp_path / name.replace("_", "-")).write_text(text)
        return client.get("/ddt/start", headers=headers)
    return ask


def test_it_opens_the_page_it_was_given(start):
    assert start().headers["location"] == "/"
    assert start(page="/panel?plates=1:smooth-pei,2:cool").headers["location"] == "/panel?plates=1:smooth-pei,2:cool"


@pytest.mark.parametrize("bad", ["//evil.example/x", "https://evil.example", "/a'b", "/a\\b", "panel", "/a b"])
def test_a_page_somewhere_else_is_not_opened(start, bad):
    assert start(page=bad).headers["location"] == "/"


def test_a_key_signs_the_screen_in_and_stays_out_of_the_address(start):
    res = start(bambuddy_key="bb_x</script>'", page="/panel?plates=1:cool")
    script = res.text.split("<script>", 1)[1].split("</script>", 1)[0]
    assert "location.replace(\"/panel?plates=1:cool\")" in script and "token=" not in script
    assert json.loads(script.split("'auth_token', ", 1)[1].split("); ", 1)[0]) == "bb_x</script>'"
    assert res.headers["cache-control"] == "no-store"
    assert start({"host": "evil.example"}).status_code == 403
