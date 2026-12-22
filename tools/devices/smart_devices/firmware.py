"""Firmware: which version is the newest, and whether a file is the right one for a device.

The project pages are asked at most twice a day and are told nothing about this network or its devices. Files
come only from the hosts below, redirects included, and are checked against the sum the release publishes.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import struct
import time
import urllib.error
import urllib.request
import zlib
from urllib.parse import urlsplit

from .kinds.base import Cannot, text
from .wire import Trouble

log = logging.getLogger("devices")
HOSTS = {"api.github.com", "github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"}
REPOS = {"tasmota": "arendst/Tasmota", "wled": "wled/WLED", "esphome": "esphome/esphome"}
MOST, FRESH = 8 * 1024 * 1024, 12 * 3600.0
CHIPS = {0: "ESP32", 2: "ESP32-S2", 5: "ESP32-C3", 9: "ESP32-S3", 12: "ESP32-C2", 13: "ESP32-C6", 16: "ESP32-H2", 18: "ESP32-P4", 20: "ESP32-C61", 23: "ESP32-C5"}


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _check(url: str) -> None:
    p = urlsplit(url)
    if p.scheme != "https" or p.hostname not in HOSTS or p.username or p.port not in (None, 443):
        raise urllib.error.URLError("not a host this tool takes firmware from")


def fetch(url: str, most: int = MOST) -> bytes:
    _check(url)
    request = urllib.request.Request(url, headers={"User-Agent": "ddt-smart-devices", "Accept": "application/vnd.github+json" if "api." in url else "*/*"})
    with urllib.request.build_opener(_Stay).open(request, timeout=30) as r:
        data = r.read(most + 1)
    if len(data) > most:
        raise urllib.error.URLError("too big")
    return data


class Releases:
    def __init__(self, store, get=fetch) -> None:
        self.store, self.get = store, get
        self.kept: dict = store.setting("releases-seen") or {}

    def on(self) -> bool:
        return bool(self.store.setting("releases"))

    def latest(self, kind: str) -> str:
        """The newest version known here. ESPHome's is only for its own line on a device: its firmware is built by hand."""
        return self.version(kind) if kind != "esphome" else ""

    def version(self, kind: str) -> str:
        return self.kept.get(kind, {}).get("version", "") if self.on() else ""

    async def refresh(self, force: bool = False) -> str:
        """Asks what the newest are. Returns what went wrong, in words."""
        if not self.on() or not force and time.time() - self.kept.get("at", 0) < FRESH:
            return ""
        wrong = ""
        for kind, repo in REPOS.items():
            try:
                d = json.loads(await asyncio.to_thread(self.get, f"https://api.github.com/repos/{repo}/releases/latest", 3_000_000))
                files = {a["name"]: {"url": a["browser_download_url"], "sha256": str(a.get("digest") or "").removeprefix("sha256:")} for a in d["assets"] if re.fullmatch(r"WLED_[\w.+-]+\.bin", a["name"])}
                self.kept[kind] = {"version": text(d["tag_name"], 40).lstrip("v"), "files": files if kind == "wled" else {}}
            except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError):
                wrong = "The newest versions could not be looked up. There may be no internet here."
        self.kept["at"] = time.time() if not wrong else self.kept.get("at", 0) or time.time() - FRESH + 1800
        self.store.set("releases-seen", self.kept)
        return wrong

    async def wled(self, release: str) -> tuple[str, bytes]:
        """The newest build of one name, checked."""
        got = self.kept.get("wled", {})
        name = f"WLED_{got.get('version')}_{release}.bin"
        file = got.get("files", {}).get(name)
        if not file:
            raise Cannot(f"WLED's newest release has no {release} build. Give it a file.")
        try:
            data = await asyncio.to_thread(self.get, file["url"], MOST)
        except (urllib.error.URLError, OSError):
            raise Trouble("The firmware could not be fetched. Check the internet connection and try again.") from None
        if file["sha256"] and hashlib.sha256(data).hexdigest() != file["sha256"]:
            raise Trouble("The firmware did not arrive whole, so it was not used. Try again.")
        return name, data


# Files --------------------------------------------------------------------------------------------------


def _word(raw: bytes) -> str:
    return text(raw.split(b"\0", 1)[0].decode("utf-8", "replace"), 40)


def read(name: str, data: bytes) -> dict:
    """What a file is: {chip, program, project, version, packed}. Cannot when it is not firmware for an update."""
    packed = data[:2] == b"\x1f\x8b"
    if packed:
        try:
            data = zlib.decompressobj(47).decompress(data, 16 * 1024 * 1024)
        except zlib.error:
            raise Cannot("This file is damaged.") from None
    if len(data) < 65536:
        raise Cannot("This is too small to be firmware.")
    if data[:1] == b"\xff" and data[0x1000:0x1001] == b"\xe9" or data[0x8000:0x8002] == b"\xaa\x50":
        raise Cannot("This is a factory file, made for flashing over a cable. An update needs the smaller one, often called ota or update.")
    if data[0] != 0xE9:
        raise Cannot("This is not firmware for an ESP chip.")
    entry = struct.unpack_from("<I", data, 4)[0]
    chip = "ESP8266" if 0x40100000 <= entry < 0x40300000 else CHIPS.get(struct.unpack_from("<H", data, 12)[0], "ESP32")
    project = version = ""
    if chip != "ESP8266" and struct.unpack_from("<I", data, 32)[0] == 0xABCD5432:
        version, project = _word(data[48:80]), _word(data[80:112])
        if data[288:292] == b"STSW":            # WLED's own record, straight after the usual one
            version, project = _word(data[296:344]), ""
    program = next((p for mark, p in ((b"Tasmota", "Tasmota"), (b"WLED", "WLED"), (b"esphome", "ESPHome"), (b"ESPHome", "ESPHome")) if mark in data), "")
    return {"chip": chip, "program": program, "project": project, "version": version, "packed": packed, "name": name, "size": len(data)}


def suits(f: dict, t) -> list[str]:
    """What to warn of before a file goes on a device. Cannot when it must not."""
    v, out = t.view, []
    have = v.get("chip") or v.get("platform") or ""
    if have:
        eight = have.upper().startswith(("ESP82", "ESP-82"))
        if eight != (f["chip"] == "ESP8266"):
            raise Cannot(f"This file is for an {f['chip']}, and the device has an {'ESP8266' if eight else 'ESP32'}.")
        m = re.match(r"(ESP32)(?:-([SCHP]\d+))?", have.upper())
        if t.kind != "esphome" and m and (m.group(2) or f["chip"] != "ESP32") and f["chip"] != "-".join(filter(None, m.groups())):
            raise Cannot(f"This file is for an {f['chip']}, and the device has an {'-'.join(filter(None, m.groups()))}.")
    now = {"tasmota": "Tasmota", "wled": "WLED", "esphome": "ESPHome"}.get(t.kind, "")
    if f["program"] != now:
        out.append(f"It holds {f['program']}, and the device runs {now}. It will lose its settings." if f["program"] else f"Nothing in it says {now}. Be sure it is the right file.")
    host = v.get("host", "")
    if t.kind == "esphome" and f["program"] == "ESPHome" and f["project"] and host and f["project"].lower().replace("_", "-") != host.lower().replace("_", "-"):
        out.append(f"It was built for {f['project']}, and this device is {host}.")
    return out
