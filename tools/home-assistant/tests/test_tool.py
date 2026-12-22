"""Home Assistant's screen shares the relay tested in tools/printcorral; this checks its own wiring."""

import tomllib
from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_the_unit_and_the_manifest_agree():
    tool = tomllib.loads((ROOT / "tool.toml").read_text())
    unit = (ROOT / "deploy" / "home-assistant.service").read_text()
    assert f"--tool {tool['name']} " in unit and f"--port {tool['port']}" in unit
    assert tool["kiosk"] == "/ddt/start" and set(tool["secrets"]) == {"url", "ha-token"}
