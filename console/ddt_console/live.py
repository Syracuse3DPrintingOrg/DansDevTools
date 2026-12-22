"""What a device says of itself right now: each tool's status line, what its screen shows,
its notifications, what is plugged into it and its files.

All of it comes from the launcher, which answers anyone on the bench network
and takes changes only from the device's own screen, except which tool that
screen shows. A device without the launcher still gives its tools' status
lines, asked of each tool. Everything a device answers is bounded and checked
here before a page sees it.
"""

from __future__ import annotations

import asyncio
import json
import re
from urllib.parse import quote

import httpx

from ddtlib import manifest

LAUNCHER = "launcher"
MOST = 1024 * 1024
TONES = {"ok", "warn", "bad", "heat", "power"}
FILE = re.compile(r"^[^/\\\x00-\x1f\x7f\"]{1,200}$")
PICTURES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
CLIENT = httpx.AsyncClient(timeout=httpx.Timeout(5.0, read=6.0), follow_redirects=False, trust_env=False,
                           headers={"x-forwarded-for": "ddt-console"})      # not the device's own screen, also on the same machine


class Unanswered(RuntimeError):
    """The launcher did not answer, or not with what it should. The text is for the page."""


def base(d: dict, port: int) -> str:
    host = f"[{d['address']}]" if ":" in d["address"] else d["address"]
    return f"http://{host}:{port}"


def text(value, limit: int = 200) -> str:
    return " ".join(str(value).split())[:limit] if isinstance(value, (str, int, float)) else ""


def number(value) -> float | None:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 1e18
    return value if ok else None


def items(value, most: int = 200) -> list[dict]:
    return [x for x in value if isinstance(x, dict)][:most] if isinstance(value, list) else []


async def ask(url: str, body: dict | None = None) -> dict:
    try:
        async with CLIENT.stream("POST" if body is not None else "GET", url, json=body) as res:
            data = b""
            async for part in res.aiter_bytes():
                data += part
                if len(data) > MOST:
                    raise Unanswered("The device sent too much.")
    except httpx.HTTPError as err:
        raise Unanswered(f"The device is not answering ({type(err).__name__}).") from None
    try:
        answer = json.loads(data)
    except ValueError:
        answer = None
    if res.status_code != 200 or not isinstance(answer, dict):
        said = text(answer.get("detail")) if isinstance(answer, dict) else ""
        raise Unanswered(said or f"The device answered with HTTP {res.status_code}.")
    return answer


def line(value) -> dict | None:
    if not isinstance(value, dict):
        return None
    tone = value.get("tone")
    return {"text": text(value.get("text"), 120), "tone": tone if tone in TONES else "", "badge": text(value.get("badge"), 6)}


def _vitals(d: dict) -> dict:
    memory, disk = (d.get(k) if isinstance(d.get(k), dict) else {} for k in ("memory", "disk"))
    use = d.get("use") if isinstance(d.get("use"), dict) else {}
    return {"cpu": number(d.get("cpu")), "temp": number(d.get("temp")), "uptime": number(d.get("uptime")),
            "memory": [number(memory.get("free")), number(memory.get("total"))],
            "disk": [number(disk.get("free")), number(disk.get("total"))],
            "low_power": d.get("low_power") is True,
            "use": {k: number(v.get("memory")) for k, v in list(use.items())[:200]
                    if manifest.NAME.match(str(k)) and isinstance(v, dict)}}


async def read(d: dict, launcher: dict | None, running: list[dict]) -> dict:
    """The live side of a device's Home. launcher: its manifest when it runs there. running: tools to ask one by one."""
    if launcher is None:
        asked = [t for t in running if t.get("summary")]
        said = await asyncio.gather(*(ask(base(d, t["port"]) + t["summary"]) for t in asked), return_exceptions=True)
        return {"launcher": False, "problem": "", "tools": {
            t["name"]: {"up": True, "line": line(a)} for t, a in zip(asked, said) if isinstance(a, dict)}}
    at = base(d, launcher["port"])
    parts = ("tools", "device", "screen", "notices", "gear")
    said = await asyncio.gather(*(ask(f"{at}/api/{p}") for p in parts), return_exceptions=True)
    got = {p: (a if isinstance(a, dict) else {}) for p, a in zip(parts, said)}
    problem = next((str(a) for a in said[:1] if isinstance(a, Unanswered)), "")
    shown = got["screen"].get("open")
    settings = got["tools"].get("settings") if isinstance(got["tools"].get("settings"), dict) else {}
    pinned = settings.get("pinned")
    return {
        "launcher": True, "problem": problem,
        "tools": {t["name"]: {"up": t.get("up") is True, "line": line(t.get("line"))}
                  for t in items(got["tools"].get("tools")) if manifest.NAME.match(str(t.get("name")))},
        "pinned": [n for n in pinned if isinstance(n, str) and manifest.NAME.match(n)][:60] if isinstance(pinned, list) else None,
        "screen": shown if isinstance(shown, str) and manifest.NAME.match(shown) else "",
        "vitals": _vitals(got["device"]) if got["device"] else None,
        "notices": [{"tool": text(n.get("tool"), 41), "title": text(n.get("title"), 100), "text": text(n.get("text"), 300),
                     "tone": n.get("tone") if n.get("tone") in TONES else "", "time": number(n.get("time"))}
                    for n in items(got["notices"].get("items"), 50)],
        "gear": [{"name": text(g.get("name"), 100), "usb": text(g.get("usb"), 9),
                  "tools": [{"tool": x["tool"], "title": text(x.get("title"), 80)} for x in items(g.get("tools"), 10)
                            if manifest.NAME.match(str(x.get("tool")))]}
                 for g in items(got["gear"].get("plugged"), 60)],
    }


async def show(d: dict, launcher: dict, name: str) -> None:
    """Put a tool, or the home screen with "", on the device's own screen."""
    await ask(base(d, launcher["port"]) + "/api/screen", {"open": name})


async def files(d: dict, launcher: dict) -> dict:
    got = await ask(base(d, launcher["port"]) + "/api/files")
    out = []
    for f in items(got.get("files"), 2000):
        name = f.get("name")
        if isinstance(name, str) and FILE.match(name) and name not in (".", ".."):
            out.append({"name": name, "size": number(f.get("size")) or 0, "time": number(f.get("time")),
                        "picture": f.get("type") in PICTURES})
    return {"files": out, "free": number(got.get("free"))}


async def file(d: dict, launcher: dict, name: str) -> httpx.Response:
    """One file, still to be streamed. The caller closes it."""
    if not FILE.match(name) or name in (".", ".."):
        raise Unanswered("There is no file by that name.")
    url = f"{base(d, launcher['port'])}/api/files/{quote(name, safe='')}"
    try:
        res = await CLIENT.send(CLIENT.build_request("GET", url), stream=True)
    except httpx.HTTPError as err:
        raise Unanswered(f"The device is not answering ({type(err).__name__}).") from None
    if res.status_code != 200:
        await res.aclose()
        raise Unanswered("There is no file by that name.")
    return res
