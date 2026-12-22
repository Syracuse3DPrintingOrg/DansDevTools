"""What is plugged into the device's USB ports, and which installed tool it is for.

Every tool lists the gear it works with in its manifest ([[accessories]], with a
USB id or a USB class). When something is plugged in that a tool here knows, the
launcher says so and offers to open it. Read from /sys, so nothing is opened.

A board that restarts leaves the bus and comes back within seconds, and some do
it all day: only what was away for a minute counts as plugged in again. What was
there when the launcher started is not news either.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

BUS = Path("/sys/bus/usb/devices")
DEVICE = re.compile(r"^\d+-[\d.]+$")
USB_ID = re.compile(r"^[0-9a-f]{4}:[0-9a-f]{4}$")
USB_CLASS = re.compile(r"^[0-9a-f]{2}$")
HUB = "09"
AWAY_SECONDS = 60
MOST = 64


def _read(path: Path, limit: int = 80) -> str:
    try:
        return " ".join(path.read_text(errors="replace").split())[:limit]
    except OSError:
        return ""


def plugged(bus: Path = BUS) -> list[dict]:
    """The devices on the USB ports, without the hubs: {"key", "usb", "name", "classes"}."""
    out = []
    try:
        nodes = sorted(p for p in bus.iterdir() if DEVICE.match(p.name))
    except OSError:
        return out
    for node in nodes[:MOST]:
        usb = f"{_read(node / 'idVendor', 4)}:{_read(node / 'idProduct', 4)}".lower()
        if not USB_ID.match(usb):
            continue
        classes = {_read(f, 2).lower() for f in node.glob("*/bInterfaceClass")}
        if classes == {HUB}:
            continue
        maker, product = _read(node / "manufacturer"), _read(node / "product")
        name = product if product and (not maker or product.lower().startswith(maker.lower())) else f"{maker} {product}".strip()
        out.append({"key": f"{node.name} {usb} {_read(node / 'serial', 60)}", "usb": usb, "name": name or f"USB device {usb}", "classes": sorted(classes - {""})})
    return out


def accessories(value) -> list[dict]:
    """A manifest's accessories with only what is expected in them."""
    out = []
    for a in value[:40] if isinstance(value, list) else []:
        if not isinstance(a, dict) or not isinstance(a.get("name"), str) or not a["name"].strip():
            continue
        usb, kind = str(a.get("usb") or "").lower(), str(a.get("usb_class") or "").lower()
        out.append({"name": " ".join(a["name"].split())[:80], "usb": usb if USB_ID.match(usb) else "",
                    "usb_class": kind if USB_CLASS.match(kind) else "", "note": " ".join(str(a.get("note") or "").split())[:300]})
    return out


def match(gadget: dict, tools: list[dict]) -> list[dict]:
    """The tools that know this gadget: [{"tool", "title", "name"}]. One that names its id goes before one that takes its whole class."""
    exact, broad = [], []
    for t in tools:
        for a in t.get("accessories", []):
            if a["usb"] == gadget["usb"]:
                exact.append({"tool": t["name"], "title": t["title"], "name": a["name"]})
                break
        else:
            a = next((a for a in t.get("accessories", []) if a["usb_class"] and not a["usb"] and a["usb_class"] in gadget["classes"]), None)
            if a:
                broad.append({"tool": t["name"], "title": t["title"], "name": a["name"]})
    return exact + broad


class Gadgets:
    """Tells what has just been plugged in."""

    def __init__(self, source=plugged, clock=time.monotonic) -> None:
        self.source, self.clock = source, clock
        self.here: set[str] | None = None        # None before the first look
        self.missed: dict[str, float] = {}       # gone since when, for as long as it may be a restart

    def look(self) -> list[dict]:
        """What is new since the last look."""
        now, found = self.clock(), self.source()
        keys = {g["key"] for g in found}
        self.missed = {k: t for k, t in self.missed.items() if now - t <= AWAY_SECONDS}
        fresh = [] if self.here is None else [g for g in found if g["key"] not in self.here and g["key"] not in self.missed]
        self.missed.update({k: now for k in (self.here or set()) - keys})
        for k in keys:
            self.missed.pop(k, None)
        self.here = keys
        return fresh

    def around(self, key: str) -> bool:
        """Whether it is here, or was a moment ago."""
        return key in (self.here or ()) or key in self.missed


def words(gadget: dict, found: list[dict]) -> dict:
    """The notification for something plugged in."""
    titles = list(dict.fromkeys(f["title"] for f in found))
    says = f"Tap to open {' or '.join(titles)}." if len(titles) < 3 else f"Tap to choose what to open it with: {titles[0]}, or {len(titles) - 1} others."
    # The manifest's name says more than the plug does, unless several tools call it different things.
    named = {f["name"] for f in found}
    return {"title": f"{(named.pop() if len(named) == 1 else gadget['name'])[:60]} plugged in", "text": says,
            "opens": list(dict.fromkeys(f["tool"] for f in found))}
