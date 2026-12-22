import hashlib

import pytest

KEY = "test-publish-key"


@pytest.fixture
def env(tmp_path, monkeypatch):
    data, secrets = tmp_path / "data", tmp_path / "secrets"
    data.mkdir()
    secrets.mkdir()
    (secrets / "publish-key.sha256").write_text(hashlib.sha256(KEY.encode()).hexdigest() + "\n")
    (secrets / "ssh_key").write_text("not a real key\n")
    (secrets / "board-ota").write_text("ota-pass\n")
    monkeypatch.setenv("DDT_DATA_DIR", str(data))
    monkeypatch.setenv("DDT_SECRETS_DIR", str(secrets))
    monkeypatch.setenv("DDT_BACKGROUND", "0")
    monkeypatch.setenv("DDT_HOSTS", "testserver,ddt.example")
    monkeypatch.setenv("DDT_AUTH", "proxy")          # test_sharing.py has the password
    monkeypatch.setenv("DDT_BUILT_IN", "0")
    from ddt_console import config
    config.get_settings.cache_clear()
    yield tmp_path
    config.get_settings.cache_clear()


@pytest.fixture
def client(env):
    from fastapi.testclient import TestClient

    from ddt_console import about, db
    from ddt_console.app import app
    db.migrate()
    about.accept_notice()
    with TestClient(app, headers={"origin": "http://testserver"}) as c:
        yield c


AUTH = {"Authorization": f"Bearer {KEY}"}
