import time

import pytest
from fastapi.testclient import TestClient

from ir_remote.app import create_app
from ir_remote.bench import Bench
from ir_remote.pretend import Light, PretendHardware


def until(bench, true, seconds=5.0):
    """Look at the state as the page does until something is so."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        s = bench.state()
        if true(s):
            return s
        time.sleep(0.02)
    raise AssertionError(f"it never happened: {s}")


@pytest.fixture
def light():
    return Light()


@pytest.fixture
def bench(tmp_path, light):
    b = Bench(tmp_path / "state", PretendHardware(light))
    until(b, lambda s: s["listening"])
    yield b
    b.close()


@pytest.fixture
def client(tmp_path, monkeypatch):
    (tmp_path / "etc").mkdir()
    monkeypatch.setenv("DDT_ETC", str(tmp_path / "etc"))
    with TestClient(create_app(tmp_path / "app")) as c:
        c.etc = tmp_path / "etc"
        yield c
