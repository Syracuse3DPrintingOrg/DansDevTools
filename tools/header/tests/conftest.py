import pytest
from fastapi.testclient import TestClient

from header_io.app import create_app
from header_io.demo import Demo


@pytest.fixture
def demo():
    return Demo()


@pytest.fixture
def make(tmp_path, monkeypatch, demo):
    """make() is the tool on the demo header with writes on; make(writes=False) with them off."""
    etc = tmp_path / "etc"
    etc.mkdir()
    monkeypatch.setenv("DDT_ETC", str(etc))
    clients = []

    def run(writes=True, real=None):
        switch = etc / "header.allow-writes"
        switch.write_text("{}") if writes else switch.unlink(missing_ok=True)
        client = TestClient(create_app(tmp_path / "state", real or demo))
        client.__enter__()
        clients.append(client)
        return client
    yield run
    for c in clients:
        c.__exit__(None, None, None)
