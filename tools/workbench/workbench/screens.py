"""The other DDT tools on this device, for the kiosk's Screens menu.

DDT installs each tool in /opt/ddt/<name> with its tool.toml. A tool with a
page is listed with its port and the path its screen should open at; the
menu shows it in a frame on the same host, so the device's screen can move
between tools without a keyboard.
"""

from __future__ import annotations

import asyncio
import os
import tomllib
from pathlib import Path

SELF = "workbench"


def tools_dir() -> Path:
    return Path(os.environ.get("WORKBENCH_TOOLS_DIR", "/opt/ddt"))


def installed() -> list[dict]:
    out = []
    root = tools_dir()
    if not root.is_dir():
        return out
    for manifest in sorted(root.glob("*/tool.toml")):
        try:
            data = tomllib.loads(manifest.read_text()[:64_000])
        except (OSError, tomllib.TOMLDecodeError):
            continue
        name, port = data.get("name"), data.get("port")
        if name == SELF or not isinstance(name, str) or not isinstance(port, int) or not 0 < port < 65536:
            continue
        kiosk = data.get("kiosk")
        path = kiosk if isinstance(kiosk, str) and kiosk.startswith("/") else "/?layout=kiosk"
        health = data.get("health") if isinstance(data.get("health"), str) else "/"
        out.append({"name": name, "title": str(data.get("title") or name)[:40], "port": port, "path": path,
                    "health": health})
    return out


async def up(port: int, path: str, timeout: float = 0.6) -> bool:
    """Whether the tool answers on this device, from one plain GET."""
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), timeout)
    except (OSError, asyncio.TimeoutError):
        return False
    try:
        writer.write(f"GET {path} HTTP/1.0\r\nHost: localhost\r\n\r\n".encode())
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
    return [{"name": t["name"], "title": t["title"], "port": t["port"], "path": t["path"], "up": ok}
            for t, ok in zip(tools, states)]
