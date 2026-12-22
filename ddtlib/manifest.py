"""Read and check a tool's tool.toml.

A tool is one of three kinds:

- a Pi tool kept in the catalog (tools/<name>/ holds its code), installed
  by `fly` as ddt-<name>.service;
- a Pi tool whose code lives in another repository ([source] names the repo,
  the files to take and the command that installs them);
- ESP32 firmware ([firmware] names the ESPHome configuration), built on the
  dev VM and flashed over the air.

Standard library only: the `ddt` command runs this with a bare python3.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

NAME = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
UNIT = re.compile(r"^[A-Za-z0-9@._-]{1,80}\.service$")
WORD = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
USB_ID = re.compile(r"^[0-9a-f]{4}:[0-9a-f]{4}$")
USB_CLASS = re.compile(r"^[0-9a-f]{2}$")
REL_PATH = re.compile(r"^(?!/)(?!.*\.\.)[A-Za-z0-9_./ -]{1,200}$")
APT = re.compile(r"^[a-z0-9][a-z0-9+.-]{0,60}$")
# A repository's address: https://host/owner/repo(.git) or git@host:owner/repo(.git). No credentials in it.
GIT_URL = re.compile(r"^(?:https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?/|git@[A-Za-z0-9.-]+:)"
                     r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+){0,4}$")
# A branch or tag name. Not a commit range, an option or a path that climbs out.
GIT_REF = re.compile(r"^(?!-)(?!.*\.\.)(?!.*//)[A-Za-z0-9._/-]{1,100}(?<![/.])$")
KINDS = ("pi", "esp32")
# What a module says of itself: its own version, who made it, its licence and where it lives.
VERSION = re.compile(r"^[0-9][0-9A-Za-z.+_-]{0,39}$")
LICENSE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+() -]{0,79}$")
HOMEPAGE = re.compile(r"^https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?(?:/[A-Za-z0-9._~/%+-]*)?$")
KIOSK_PATH = re.compile(r"^/[A-Za-z0-9._~/?&=-]{0,200}$")
# Where a tool's tile goes on the launcher's home screen.
CATEGORIES = ("Measure", "Buses", "Radio", "Network", "Machines", "Home", "Reference", "System")


class ManifestError(ValueError):
    pass


def _str(data: dict, key: str, default: str = "", limit: int = 500) -> str:
    value = data.get(key, default)
    if not isinstance(value, str) or len(value) > limit:
        raise ManifestError(f"{key} must be text of at most {limit} characters")
    return value


def _list(data: dict, key: str, pattern: re.Pattern, what: str) -> list[str]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) and pattern.match(v) for v in value):
        raise ManifestError(f"{key} must be a list of {what}")
    return list(value)


def git_url_ok(url: str) -> bool:
    return bool(GIT_URL.match(url)) and ".." not in url


def _remote(table: dict, where: str) -> dict:
    """git_url and ref: where a [source] or [firmware] repository is fetched from when it is built."""
    url = _str(table, "git_url", limit=200)
    ref = _str(table, "ref", "main" if url else "", 100)
    if url and not git_url_ok(url):
        raise ManifestError(f"{where} git_url must look like https://github.com/owner/repo.git, with no credentials")
    if ref and not GIT_REF.match(ref):
        raise ManifestError(f"{where} ref is a branch or tag name")
    if ref and not url:
        raise ManifestError(f"{where} ref needs git_url")
    return {"git_url": url, "ref": ref}


def repo_label(table: dict) -> str:
    """A short name for a source repository: its folder, else the last part of its address."""
    if table.get("repo"):
        return table["repo"]
    tail = table.get("git_url", "").rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1]
    return tail[:-4] if tail.endswith(".git") else tail


def check(data: dict) -> dict:
    """Validate a parsed manifest and fill in defaults. Returns a new dict."""
    name = _str(data, "name", limit=41)
    if not NAME.match(name):
        raise ManifestError("name must be lower case letters, digits and dashes")
    kind = _str(data, "kind", "pi")
    if kind not in KINDS:
        raise ManifestError(f"kind must be one of {', '.join(KINDS)}")
    tool = {
        "name": name,
        "kind": kind,
        "title": _str(data, "title", name, 80),
        "description": _str(data, "description"),
        "notes": _str(data, "notes", limit=2000),
        "claims": _list(data, "claims", WORD, "short lower-case words"),
        "needs": _list(data, "needs", WORD, "short lower-case words"),
        "accessories": [],
        "writes": _str(data, "writes", limit=500),
        "secrets": _list(data, "secrets", WORD, "short lower-case names"),
    }
    # Optional here, so a manifest written before these existed still loads. `ddt check-module` asks for them.
    tool.update({"version": _str(data, "version", limit=40), "author": _str(data, "author", limit=80),
                 "license": _str(data, "license", limit=80), "homepage": _str(data, "homepage", limit=200)})
    if tool["version"] and not VERSION.match(tool["version"]):
        raise ManifestError("version starts with a digit, such as 1.2.0")
    if tool["license"] and not LICENSE.match(tool["license"]):
        raise ManifestError("license is a licence's short name, such as MIT")
    if tool["homepage"] and not HOMEPAGE.match(tool["homepage"]):
        raise ManifestError("homepage is an https:// address")
    for item in data.get("accessories", []):
        if not isinstance(item, dict):
            raise ManifestError("each accessory is a table with a name")
        acc = {"name": _str(item, "name", limit=80), "usb": _str(item, "usb", limit=9).lower(),
               "usb_class": _str(item, "usb_class", limit=2).lower(), "note": _str(item, "note", limit=300)}
        if not acc["name"]:
            raise ManifestError("an accessory needs a name")
        if acc["usb"] and not USB_ID.match(acc["usb"]):
            raise ManifestError(f"accessory {acc['name']}: usb must look like 534d:2109")
        if acc["usb_class"] and not USB_CLASS.match(acc["usb_class"]):
            raise ManifestError(f"accessory {acc['name']}: usb_class is two digits, such as 08 for storage")
        tool["accessories"].append(acc)

    if kind == "esp32":
        fw = data.get("firmware")
        if not isinstance(fw, dict):
            raise ManifestError("an esp32 tool needs a [firmware] table")
        tool["firmware"] = {
            "builder": _str(fw, "builder", "esphome"),
            "repo": _str(fw, "repo", limit=120),
            "config": _str(fw, "config", limit=200),
            "node": _str(fw, "node", limit=60),
            "board": _str(fw, "board", limit=80),
            **_remote(fw, "[firmware]"),
        }
        if tool["firmware"]["builder"] != "esphome":
            raise ManifestError("only ESPHome firmware can be flashed for now")
        for key in ("config", "node"):
            if not tool["firmware"][key]:
                raise ManifestError(f"[firmware] needs {key}")
        if not tool["firmware"]["repo"] and not tool["firmware"]["git_url"]:
            raise ManifestError("[firmware] needs repo (a folder beside the catalog) or git_url")
        if not REL_PATH.match(tool["firmware"]["config"]) or (
                tool["firmware"]["repo"] and not REL_PATH.match(tool["firmware"]["repo"])):
            raise ManifestError("[firmware] repo and config are relative paths")
        port = data.get("port")
        if port is not None and (not isinstance(port, int) or not 1 <= port <= 65535):
            raise ManifestError("port must be a number from 1 to 65535")
        tool["port"] = port  # the firmware's own web page, if it serves one
        tool["units"] = []
        tool["start"] = []
        return tool

    port = data.get("port")
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ManifestError("port must be a number from 1 to 65535")
    health = _str(data, "health", "/healthz", 200)
    if not health.startswith("/"):
        raise ManifestError("health is a path starting with /")
    tool.update({
        "port": port,
        "health": health,
        "health_says": _str(data, "health_says", limit=60),
        "mcp": _str(data, "mcp", limit=60),
        # A path prefix for machines (an HTTP API) that checks a bearer key, like an MCP endpoint does.
        "api": _str(data, "api", limit=60),
        "apt": _list(data, "apt", APT, "package names"),
        "groups": _list(data, "groups", WORD, "group names"),
        # deck: a path on the tool's page that offers Stream Deck keys (see tools/stream-deck).
        "deck": _str(data, "deck", limit=200),
        # summary: a line for the tool's tile, and its alerts. map: points for the Map tool.
        # panel: the page the launcher opens, for a [source] tool that has one for a touch screen.
        "summary": _str(data, "summary", limit=200),
        "map": _str(data, "map", limit=200),
        "panel": _str(data, "panel", limit=200),
        "category": _str(data, "category", limit=20),
    })
    for key in ("summary", "map", "panel"):
        if tool[key] and not KIOSK_PATH.match(tool[key]):
            raise ManifestError(f"{key} is a path on the tool's page, such as /api/{key}")
    if tool["category"] and tool["category"] not in CATEGORIES:
        raise ManifestError(f"category is one of {', '.join(CATEGORIES)}")
    if tool["deck"] and not KIOSK_PATH.match(tool["deck"]):
        raise ManifestError("deck is a path on the tool's page, such as /api/deck")
    for flag in ("home", "udev"):
        if not isinstance(data.get(flag, False), bool):
            raise ManifestError(f"{flag} is true or false")
    source = data.get("source")
    if source is not None and data.get("kiosk"):
        raise ManifestError("kiosk is for catalog tools; a [source] tool brings its own kiosk unit")
    if source is not None and (data.get("home") or data.get("udev")):
        raise ManifestError("home and udev are for catalog tools; a [source] tool's installer does its own")
    if source is None:
        tool["source"] = None
        tool["units"] = [f"ddt-{name}.service"]
        # kiosk: the page the device's own screen shows, full screen (see kiosk.py).
        kiosk = _str(data, "kiosk", limit=200)
        if kiosk:
            if not KIOSK_PATH.match(kiosk):
                raise ManifestError("kiosk is a path on the tool's page, such as /?layout=kiosk")
            tool["units"].append(f"ddt-{name}-kiosk.service")
        tool["kiosk"] = kiosk
        # home: the device's home screen. While it is installed, other tools'
        # pages open inside it instead of taking the screen with a kiosk of their own.
        tool["home"] = bool(data.get("home", False))
        if tool["home"] and not kiosk:
            raise ManifestError("home needs kiosk: the page the screen shows")
        # udev: deploy/<name>.rules goes to /etc/udev/rules.d, for USB devices the tool opens.
        tool["udev"] = bool(data.get("udev", False))
        tool["start"] = list(tool["units"])
        return tool

    if not isinstance(source, dict):
        raise ManifestError("[source] must be a table")
    files = []
    for item in source.get("files", []):
        src, dst = _str(item, "from", limit=200), _str(item, "to", "", 200)
        if not src or not REL_PATH.match(src) or (dst and not REL_PATH.match(dst)):
            raise ManifestError("[[source.files]] from and to are relative paths inside the repo")
        files.append({"from": src, "to": dst})
    units = _list(source, "units", UNIT, "systemd unit names ending in .service")
    start = _list(source, "start", UNIT, "systemd unit names ending in .service") or list(units)
    if not set(start) <= set(units):
        raise ManifestError("[source] start must be a subset of units")
    tool["source"] = {
        "repo": _str(source, "repo", limit=120),
        "files": files,
        "git": bool(source.get("git", False)),
        "install": _str(source, "install", limit=300),
        "prerequisites": _str(source, "prerequisites", limit=1000),
        **_remote(source, "[source]"),
    }
    if not tool["source"]["repo"] and not tool["source"]["git_url"]:
        raise ManifestError("[source] needs repo (a folder beside the catalog) or git_url")
    if tool["source"]["repo"] and not REL_PATH.match(tool["source"]["repo"]):
        raise ManifestError("[source] repo is a folder name beside this repository")
    if not files and not tool["source"]["git"]:
        raise ManifestError("[source] needs at least one [[source.files]] entry, or git = true")
    if not tool["source"]["install"]:
        raise ManifestError("[source] needs an install command")
    if not units:
        raise ManifestError("[source] needs the units the tool runs")
    tool["units"] = units
    tool["start"] = start
    tool["home"] = False
    tool["udev"] = False
    return tool


def load(path: Path) -> dict:
    try:
        data = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as err:
        raise ManifestError(f"{path}: {err}") from err
    try:
        return check(data)
    except ManifestError as err:
        raise ManifestError(f"{path}: {err}") from err


def parse(text: str) -> dict:
    try:
        return check(tomllib.loads(text))
    except tomllib.TOMLDecodeError as err:
        raise ManifestError(str(err)) from err


def all_tools(root: Path) -> list[dict]:
    return [load(p) for p in sorted((root / "tools").glob("*/tool.toml"))]
