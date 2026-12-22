"""A device's label: its fields, a drawing of it, and printing it through a PrintCorral server.

The layout is a white name on black, then the address, the MAC, the model and the date, a code to scan beside
them, and one row of what it can do. What a device does not have is left out, never written as "no".
"""

from __future__ import annotations

import asyncio
import html
import http.client
import ipaddress
import json
import re
import socket
import ssl
import time
import uuid
from urllib.parse import urlencode, urlsplit

from . import qr
from .kinds.base import rows, table, text
from .wire import Trouble

FIELDS = (("name", "Name", 40), ("ip", "Address", 15), ("mac", "MAC Address", 17), ("model", "Model", 40), ("flashed", "Date", 10), ("features", "Features", 60))


def fields(t, title: str) -> dict:
    v = t.view
    mac = v.get("mac") or (t.key if len(t.key) == 12 else "")
    has = ["Static IP"] if (v.get("address") or {}).get("mode") == "static" else []
    has += ["Power monitoring"] if v.get("watts") is not None else []
    return {"name": title[:40], "ip": t.ip, "mac": ":".join(mac[i:i + 2] for i in range(0, 12, 2)).upper() if len(mac) == 12 else "", "model": v.get("model", "")[:40],
            "flashed": t.flashed or time.strftime("%Y-%m-%d"), "features": " | ".join(has)}


def checked(given: dict) -> dict:
    out = {}
    for key, label, most in FIELDS:
        value = given.get(key, "")
        if not isinstance(value, str) or len(value) > most:
            raise Trouble(f"{label} is text of at most {most} characters.")
        out[key] = " ".join("".join(c if c.isprintable() else " " for c in value).split())
    if not out["name"]:
        raise Trouble("A label needs a name.")
    return out


def _fit(words: str, width: float, size: float) -> float:
    """A type size at which a line of ordinary letters fits a width."""
    wide = sum(0.32 if c in "iIl.,:|'! " else 0.86 if c in "mwMW@" else 0.68 if c.isupper() or c.isdigit() else 0.55 for c in words) or 1
    return min(size, width / wide)


def svg(f: dict) -> str:
    """A 3 by 1.5 inch label."""
    w, h, bar, foot = 600, 300, 78, 40
    code = "\n".join(x for x in (f["ip"], f["mac"]) if x) or f["name"]
    grid = qr.matrix(code)
    side = h - bar - foot - 24
    cell, x0, y0 = side / len(grid), w - side - 18, bar + 12
    dark = "".join(f"M{x0 + x * cell:.2f},{y0 + y * cell:.2f}h{cell:.3f}v{cell:.3f}h-{cell:.3f}z" for y, r in enumerate(grid) for x, on in enumerate(r) if on)
    lines = [x for x in (f"IP {f['ip']}" if f["ip"] else "", f"MAC {f['mac']}" if f["mac"] else "", f["model"], f"Set up {f['flashed']}" if f["flashed"] else "") if x]
    step = side / max(4, len(lines))
    room = x0 - 36
    said = "".join(f'<text x="18" y="{bar + 12 + step * (i + 0.72):.1f}" font-size="{_fit(t, room, 25):.1f}">{html.escape(t)}</text>' for i, t in enumerate(lines))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" font-family="Arial, Helvetica, \'Liberation Sans\', sans-serif" fill="#000">'
            f'<rect width="{w}" height="{h}" fill="#fff"/><rect width="{w}" height="{bar}"/>'
            f'<text x="{w / 2}" y="{bar / 2}" dy=".35em" text-anchor="middle" fill="#fff" font-weight="700" font-size="{_fit(f["name"], w - 40, 46):.1f}">{html.escape(f["name"])}</text>'
            f'{said}<path d="{dark}" shape-rendering="crispEdges"/>'
            + (f'<path d="M18 {h - foot}H{w - 18}" stroke="#000" stroke-width="2"/><text x="{w / 2}" y="{h - 12}" text-anchor="middle" font-size="{_fit(f["features"], w - 40, 22):.1f}">{html.escape(f["features"])}</text>' if f["features"] else "")
            + "</svg>")


# PrintCorral --------------------------------------------------------------------------------------------------


def server(typed: str) -> str:
    """A label server's address as an origin: scheme, host and port."""
    m = re.fullmatch(r"(?:(https?)://)?([A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?)(?::([0-9]{1,5}))?/?", typed.strip())
    port = int(m[3]) if m and m[3] else 0
    if not m or port > 65535 or m[3] and not port:
        raise Trouble("Type the label server's address, such as labels.example.com or 192.0.2.20:8631.")
    return f"{m[1] or 'http'}://{m[2].lower()}:{port or (443 if m[1] == 'https' else 8631)}"


class Printer:
    """The few calls to a PrintCorral server. Its key goes to the address it was given for, and a redirect is refused."""

    def __init__(self, vault) -> None:
        self.vault = vault

    def _call(self, at: str, path: str, body: dict | None = None) -> dict:
        p, key = urlsplit(at), self.vault.get("label", at)
        if not key:
            raise Trouble("The label server needs an API key. Put it in Label Printer Settings.")
        try:
            address = socket.getaddrinfo(p.hostname, p.port, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
        except (OSError, UnicodeError):
            raise Trouble("The label server's name cannot be found on this network.") from None
        a = ipaddress.ip_address(address)
        if a.is_link_local or a.is_multicast or a.is_unspecified:
            raise Trouble("That is not a label server's address.")
        if p.scheme == "https":
            c: http.client.HTTPConnection = http.client.HTTPSConnection(p.hostname, p.port, timeout=10, context=ssl.create_default_context())
        else:
            c = http.client.HTTPConnection(address, p.port, timeout=10)
        try:
            head = {"Authorization": f"Bearer {key[1]}", "Accept": "application/json", "Host": p.netloc}
            data = None
            if body is not None:
                data = json.dumps(body).encode()
                head.update({"Content-Type": "application/json", "Idempotency-Key": uuid.uuid4().hex})
            c.request("POST" if body is not None else "GET", path, data, head)
            r = c.getresponse()
            raw = r.read(4_000_000)
        except ssl.SSLCertVerificationError:
            raise Trouble("The label server's certificate is not one to trust, so nothing was sent.") from None
        except (OSError, http.client.HTTPException):
            raise Trouble("The label server does not answer. Check its address, and that it is on.") from None
        finally:
            c.close()
        try:
            got = json.loads(raw)
        except ValueError:
            got = {}
        got = got if isinstance(got, dict) else {}
        if r.status in (401, 403):
            raise Trouble("The label server does not accept this key." if r.status == 401 else "This key may not print. It needs the print and read permissions.")
        if r.status >= 300:
            raise Trouble(text(got.get("detail"), 240) or f"The label server refused (code {r.status}).")
        return got

    async def choices(self, at: str) -> dict:
        """The printers and the label designs there, to pick from."""
        printers = await asyncio.to_thread(self._call, at, "/api/v1/printers?" + urlencode({"limit": 200}))
        designs = await asyncio.to_thread(self._call, at, "/api/v1/designs?" + urlencode({"limit": 200}))
        out = [{"id": text(d.get("id"), 80), "name": text(d.get("name"), 80), "category": text(d.get("category"), 40), "fields": [text(x.get("key"), 40) for x in rows(d.get("fields"))]} for d in rows(designs.get("data"), 200)]
        # A design suits when it asks for what a device has: those come first.
        out.sort(key=lambda d: (-len({"name", "ip", "mac"} & set(d["fields"])), d["name"].lower()))
        return {"printers": [{"id": text(p.get("id"), 80), "name": text(p.get("name"), 80), "stock": text(table(p.get("loadedStock")).get("name"), 80)} for p in rows(printers.get("data"))], "designs": out[:120]}

    async def print(self, at: str, printer: str, design: str, f: dict) -> str:
        got = await asyncio.to_thread(self._call, at, "/api/v1/jobs", {"printer": printer, "name": f"Label for {f['name']}", "document": {"kind": "designs", "designId": design, "rows": [f]}})
        job = text(got.get("id"), 80)
        for _ in range(8):
            state = text(got.get("state"), 20)
            if state in ("completed", "aborted", "canceled", "held") or not job or not re.fullmatch(r"[A-Za-z0-9_-]+", job):
                break
            await asyncio.sleep(1.0)
            got = await asyncio.to_thread(self._call, at, f"/api/v1/jobs/{job}")
        state = text(got.get("state"), 20)
        if state in ("aborted", "canceled"):
            raise Trouble(f"The label did not print: {text(got.get('error'), 200) or 'the server did not say why'}.")
        return {"completed": "The label is printed.", "held": "The label is on hold at the server."}.get(state, "The label is waiting at the printer.")
