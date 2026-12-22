"""Points and places from the rest of the device: other DDT tools, and a GPS receiver through gpsd.

A tool names a path in its manifest (map = "/api/map") that answers a GeoJSON
FeatureCollection. It is asked over loopback only, a few seconds at most, and
every value is checked: a tool that sends rubbish shows nothing, and cannot put
anything but text on the map.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import time
import tomllib
from pathlib import Path

import httpx

log = logging.getLogger("map")
SELF = "map"
NAME = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
PATH = re.compile(r"^/(?!/)[A-Za-z0-9._~/?&=-]{0,200}$")
TONES = ("ok", "warn", "bad", "heat", "power")
MOST = 3000                     # points from one tool
SDR_MONITOR = 8780              # keeps a position of its own, from before the map did


def tools_dir() -> Path:
    return Path(os.environ.get("MAP_TOOLS_DIR", "/opt/ddt"))


def records_dir() -> Path:
    return Path(os.environ.get("DDT_ETC", "/etc/ddt"))


def _tool(data, name) -> dict | None:
    if not isinstance(data, dict) or not isinstance(name, str) or not NAME.match(name) or name == SELF:
        return None
    port, path = data.get("port"), data.get("map")
    if isinstance(port, bool) or not isinstance(port, int) or not 0 < port < 65536 or not isinstance(path, str) or not PATH.match(path):
        return None
    return {"name": name, "title": _text(data.get("title"), 40) or name, "port": port, "path": path}


def tools() -> list[dict]:
    """The tools that offer points: from their manifests, and from DDT's records for those that carry none."""
    out: dict[str, dict] = {}
    for file in sorted(tools_dir().glob("*/tool.toml"))[:200]:
        try:
            data = tomllib.loads(file.read_text()[:64_000])
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
            continue
        t = _tool(data, data.get("name"))
        if t:
            out[t["name"]] = t
    for file in sorted(records_dir().glob("*.json"))[:200]:
        try:
            data = json.loads(file.read_text()[:16_000])
        except (OSError, UnicodeDecodeError, ValueError):
            continue
        t = _tool(data, data.get("tool")) if isinstance(data, dict) else None
        if t and t["name"] not in out and (tools_dir() / t["name"]).is_dir():
            out[t["name"]] = t
    return sorted(out.values(), key=lambda t: t["title"].lower())


def _text(value, limit: int) -> str:
    return " ".join(str(value).split())[:limit] if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""


def _number(value, low: float, high: float) -> float | None:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and low <= value <= high
    return float(value) if ok else None


def _pair(c) -> list[float] | None:
    if not isinstance(c, list) or len(c) < 2:
        return None
    lon, lat = _number(c[0], -180, 180), _number(c[1], -90, 90)
    return None if lon is None or lat is None else [lon, lat]


def clean(data, tool: dict) -> dict:
    """The points of one tool, with only what this map knows how to show."""
    points = []
    features = data.get("features") if isinstance(data, dict) else None
    for n, f in enumerate(features[:MOST] if isinstance(features, list) else []):
        geometry, p = (f.get("geometry"), f.get("properties")) if isinstance(f, dict) else (None, None)
        if not isinstance(geometry, dict) or not isinstance(p, dict) or geometry.get("type") != "Point":
            continue
        spot = _pair(geometry.get("coordinates"))
        if spot is None:
            continue
        points.append({"id": f"{tool['name']}/{_text(f.get('id'), 60) or n}", "tool": tool["name"], "from": tool["title"], "lon": spot[0], "lat": spot[1],
                       "name": _text(p.get("name"), 80) or "Unnamed", "kind": _text(p.get("kind"), 40), "detail": _text(p.get("detail"), 300),
                       "tone": p.get("tone") if p.get("tone") in TONES else "", "seen": _number(p.get("seen"), 0, 1e11), "mhz": _number(p.get("mhz"), 0.001, 300000),
                       "height": _number(p.get("height"), 0, 40000), "track": _number(p.get("track"), 0, 360), "within": _number(p.get("uncertainty"), 1, 200_000)})
    return {"name": tool["name"], "title": tool["title"], "points": points, "credit": _text(data.get("attribution"), 200) if isinstance(data, dict) else "", "error": ""}


async def ask(http: httpx.AsyncClient, port: int, path: str, limit: int = 4_000_000, timeout: float = 4):
    """JSON from a tool on this device."""
    async with asyncio.timeout(timeout + 1):
        async with http.stream("GET", f"http://127.0.0.1:{port}{path}", timeout=timeout) as r:
            if r.status_code != 200:
                raise ValueError(f"status {r.status_code}")
            body = b""
            async for part in r.aiter_bytes():
                body += part
                if len(body) > limit:
                    raise ValueError("too long")
    return json.loads(body)


class Others:
    """The other tools' points, asked again no more often than every few seconds."""

    def __init__(self, http: httpx.AsyncClient) -> None:
        self.http, self.at, self.layers, self.lock = http, 0.0, [], asyncio.Lock()

    async def _one(self, tool: dict) -> dict:
        try:
            return clean(await ask(self.http, tool["port"], tool["path"]), tool)
        except (httpx.HTTPError, ValueError, TimeoutError, RecursionError, AttributeError):
            return {"name": tool["name"], "title": tool["title"], "points": [], "credit": "", "error": f"{tool['title']} is not answering."}

    async def get(self) -> list[dict]:
        async with self.lock:
            if time.monotonic() - self.at > 4:
                self.layers = await asyncio.gather(*(self._one(t) for t in await asyncio.to_thread(tools)))
                self.at = time.monotonic()
        return self.layers


async def gpsd(host: str = "127.0.0.1", port: int = 2947, wait: float = 4) -> dict | None:
    """A fix from gpsd when it runs on this device: {"lat", "lon", "elev"}, or {"fix": False} while it looks for the sky."""
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port, limit=65536), 1)
    except (OSError, TimeoutError):
        return None
    try:
        writer.write(b'?WATCH={"enable":true,"json":true};\n')
        await writer.drain()
        async with asyncio.timeout(wait):
            while line := await reader.readline():
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if isinstance(data, dict) and data.get("class") == "TPV" and data.get("mode") in (2, 3):
                    lat, lon = _number(data.get("lat"), -90, 90), _number(data.get("lon"), -180, 180)
                    if lat is not None and lon is not None:
                        return {"fix": True, "lat": lat, "lon": lon, "elev": _number(data.get("altMSL", data.get("alt")), -500, 9000)}
    except (OSError, ValueError, TimeoutError):
        pass
    finally:
        writer.close()
    return {"fix": False}


async def sdr_position(http: httpx.AsyncClient) -> dict | None:
    """The place SDR Monitor was given, to offer when the map has none of its own. Only read, never set."""
    try:
        data = await ask(http, SDR_MONITOR, "/api/position", 4000, 2)
    except (httpx.HTTPError, ValueError, TimeoutError):
        return None
    data = data.get("position", data) if isinstance(data, dict) else None
    if not isinstance(data, dict):
        return None
    lat, lon = _number(data.get("lat"), -90, 90), _number(data.get("lon"), -180, 180)
    return None if lat is None or lon is None else {"lat": lat, "lon": lon}
