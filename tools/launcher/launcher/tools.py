"""The DDT tools installed on this device, from their manifests in /opt/ddt.

DDT copies each tool to /opt/ddt/<name> with its tool.toml. A tool from another
repository has none there, so its install record in /etc/ddt stands in for it. Every value read
from a manifest is checked here before the page or the Stream Deck sees it:
the name, the port and the paths.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import tomllib
from pathlib import Path

from . import gadgets

SELF = "launcher"
NAME = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
PATH = re.compile(r"^/(?!/)[A-Za-z0-9._~/?&=-]{0,200}$")
UNIT = re.compile(r"^[A-Za-z0-9@._-]{1,80}\.service$")
WORD = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
# The home screen's sections, in the order they are shown. A tool that names none goes to its place below, or to Other.
CATEGORIES = ("Measure", "Buses", "Radio", "Network", "Machines", "Home", "Reference", "System")


def tools_dir() -> Path:
    return Path(os.environ.get("LAUNCHER_TOOLS_DIR", "/opt/ddt"))


def _text(value, limit: int) -> str:
    return " ".join(str(value).split())[:limit] if isinstance(value, str) else ""


def records_dir() -> Path:
    return Path(os.environ.get("LAUNCHER_RECORDS_DIR", "/etc/ddt"))


def read(manifest: Path) -> dict | None:
    """One tool from its manifest, or None when it has no page to open or does not check out."""
    try:
        data = tomllib.loads(manifest.read_text()[:64_000])
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    return check(data)


def read_record(path: Path) -> dict | None:
    """A tool from DDT's install record, for tools from another repository that carry no tool.toml."""
    try:
        data = json.loads(path.read_text()[:16_000])
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return check({**data, "name": data.get("tool")})


def check(data: dict) -> dict | None:
    name, port = data.get("name"), data.get("port")
    if not isinstance(name, str) or not NAME.match(name) or name == SELF:
        return None
    if data.get("kind", "pi") != "pi" or not isinstance(port, int) or not 0 < port < 65536:
        return None
    def path(key: str, default: str) -> str:
        value = data.get(key)
        return value if isinstance(value, str) and PATH.match(value) else default

    def words(key: str, pattern: re.Pattern) -> list[str]:
        value = data.get(key)
        return [w for w in value if isinstance(w, str) and pattern.match(w)][:20] if isinstance(value, list) else []

    return {
        "name": name,
        "title": _text(data.get("title"), 40) or name,
        "description": _text(data.get("description"), 200),
        "port": port,
        "path": path("panel", "") or path("kiosk", "/"),
        "health": path("health", "/"),
        "deck": path("deck", ""),
        "summary": path("summary", ""),
        "category": data.get("category") if data.get("category") in CATEGORIES else "",
        "claims": [c for c in words("claims", WORD) if c != "screen"],   # the launcher has the screen
        "units": words("units", UNIT) or [f"ddt-{name}.service"],
        "notes": _text(data.get("notes"), 2000),
        "writes": _text(data.get("writes"), 500),
        "accessories": gadgets.accessories(data.get("accessories")),
    }


def installed() -> list[dict]:
    root = tools_dir()
    if not root.is_dir():
        return []
    out = [t for t in (read(m) for m in sorted(root.glob("*/tool.toml"))) if t]
    seen = {t["name"] for t in out}
    records = records_dir()
    if records.is_dir():
        for path in sorted(records.glob("*.json")):
            t = read_record(path)
            if t and t["name"] not in seen and (root / t["name"]).is_dir():
                out.append(t)
                seen.add(t["name"])
    return sorted(out, key=lambda t: t["title"].lower())


def icon(name: str) -> bytes | None:
    """The tool's logo: icon.svg from the catalog, or the copy DDT adds for a tool from another repository."""
    if not NAME.match(name):
        return None
    for file in ("icon.svg", ".ddt-icon.svg"):
        path = tools_dir() / name / file
        try:
            if path.is_file() and not path.is_symlink() and path.stat().st_size <= 64 * 1024:
                return path.read_bytes()
        except OSError:
            continue
    return None


async def up(port: int, path: str, timeout: float = 0.8) -> bool:
    """Whether the tool answers on this device, from one plain GET."""
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), timeout)
    except (OSError, asyncio.TimeoutError):
        return False
    try:
        writer.write(f"GET {path} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), timeout)
        return line.split(b" ")[1:2] in ([b"200"], [b"204"])
    except (OSError, asyncio.TimeoutError, IndexError):
        return False
    finally:
        writer.close()


async def listing() -> list[dict]:
    tools = installed()
    states = await asyncio.gather(*(up(t["port"], t["health"]) for t in tools))
    return [{**{k: t[k] for k in ("name", "title", "description", "port", "path", "deck", "summary", "category")},
             "up": ok, "icon": icon(t["name"]) is not None} for t, ok in zip(tools, states)]


def record(name: str) -> dict:
    """What DDT wrote when it installed the tool: its build and when."""
    try:
        data = json.loads((records_dir() / f"{name}.json").read_text()[:32_000]) if NAME.match(name) else {}
    except (OSError, UnicodeDecodeError, ValueError):
        data = {}
    return {"build": _text(data.get("commit"), 40), "installed": _text(data.get("installed"), 40), "repo": _text(data.get("repo"), 80),
            "writes_on": (records_dir() / f"{name}.allow-writes").exists() if NAME.match(name) else False}


def in_the_way(name: str, running: set[str]) -> list[dict]:
    """The running tools that hold what this one needs: the same port, or a device only one can use."""
    tools = {t["name"]: t for t in installed()}
    me = tools.get(name)
    if me is None:
        return []
    return [{"name": t["name"], "title": t["title"]} for t in tools.values()
            if t["name"] != name and t["name"] in running and (t["port"] == me["port"] or set(t["claims"]) & set(me["claims"]))]
