"""Devices, the tool catalog, builds and jobs: validation and reads."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import sqlite3
import tarfile
from functools import lru_cache
from pathlib import Path

from ddtlib import flight, hardware, manifest, station

from .config import SECRET_NAME, get_settings
from .db import loads, now

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
HOSTNAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,252})$")
SSH_USER = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
TAG = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
ROLES = {"dev": "Dev", "production": "Production"}
KINDS = {"pi": "Raspberry Pi", "esp32": "ESP32", "server": "Server"}
SCREENS = ["", "Raspberry Pi Touch Display 2 (7 in)", "Raspberry Pi Touch Display (7 in)", "HDMI monitor",
           "DSI touch screen (other)"]
ROTATIONS = ["0", "90", "180", "270"]
ADDON_KINDS = {"capture": "Video capture", "serial": "Serial and bus adapters", "display": "Displays",
               "sensor": "Sensors and cameras", "signal": "Signal and level", "power": "Power", "cable": "Cables",
               "other": "Other"}
ACTIONS = {"install": "Install", "stage": "Install stopped", "update": "Update", "start": "Start",
           "stop": "Stop", "restart": "Restart tool", "remove": "Remove", "flash": "Flash", "inspect": "Refresh",
           "allow-writes": "Allow writes", "deny-writes": "Turn writes off",
           "interfaces": "Interfaces", "screen": "Screen", "reboot": "Restart device",
           "setup": "Set up station", "flash-usb": "Flash over USB",
           "built-in": "Mark as built in", "not-built-in": "Take built in mark off"}
TOOL_HOSTS = ("pi", "server")      # what a tool can be installed on, over SSH
CATALOG_LABEL = re.compile(r"^[A-Za-z0-9._ -]{0,60}$")
SHA = re.compile(r"^[0-9a-f]{40}$")


class Invalid(ValueError):
    pass


def _text(form: dict, key: str, limit: int, required: bool = False) -> str:
    value = str(form.get(key, "") or "").strip()
    if len(value) > limit:
        raise Invalid(f"{key.replace('_', ' ').capitalize()} is longer than {limit} characters")
    if required and not value:
        raise Invalid(f"{key.replace('_', ' ').capitalize()} is required")
    return value


def _port(form: dict, key: str, default: int) -> int:
    raw = str(form.get(key, "") or "").strip()
    if not raw:
        return default
    if not raw.isdigit() or not 1 <= int(raw) <= 65535:
        raise Invalid(f"{key.replace('_', ' ').capitalize()} must be a port from 1 to 65535")
    return int(raw)


def _secret_name(form: dict, key: str) -> str:
    value = _text(form, key, 80)
    if value and not SECRET_NAME.match(value):
        raise Invalid(f"{key.replace('_', ' ').capitalize()} is a credential file name: lower case, digits, . _ -")
    return value


def check_address(value: str) -> str:
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        pass
    if not HOSTNAME.match(value) or ".." in value:
        raise Invalid("Address must be an IP address or a host name")
    return value.lower()


def _web_url(value: str) -> str:
    if value and not re.fullmatch(r"https?://[^\s<>\"']+", value):
        raise Invalid("Web page must be an http:// or https:// address")
    return value


def current_use(d: dict, tools: list[dict], last: dict | None) -> dict:
    """What the device is set up for: its running tools, else the tool loaded last, else its own note."""
    running = [i for i in tools if i["state"] in ("running", "partial")]
    if running:
        return {"kind": "running", "tools": running}
    if last and last.get("tool"):
        for i in tools:
            if i["tool"]["name"] == last["tool"]:
                return {"kind": "last", "tools": [i], "job": last}
    return {"kind": "note", "tools": []}


def check_device(form: dict) -> dict:
    kind = _text(form, "kind", 10) or "pi"
    if kind not in KINDS:
        raise Invalid("Kind must be Raspberry Pi, ESP32 or Server")
    role = _text(form, "role", 12) or "dev"
    if role not in ROLES:
        raise Invalid("Role must be Dev or Production")
    slug = _text(form, "slug", 41, required=True).lower()
    if not SLUG.match(slug):
        raise Invalid("Short name must be lower case letters, digits and dashes")
    ssh_user = _text(form, "ssh_user", 32)
    if ssh_user and not SSH_USER.match(ssh_user):
        raise Invalid("SSH user is not a valid login name")
    screen = _text(form, "screen", 60)
    if screen not in SCREENS:
        raise Invalid("Pick a screen from the list")
    rotation = _text(form, "rotation", 3) or "0"
    if rotation not in ROTATIONS:
        raise Invalid("Rotation must be 0, 90, 180 or 270")
    accessories = [a.strip() for a in str(form.get("accessories", "")).splitlines() if a.strip()]
    if len(accessories) > 30 or any(len(a) > 80 for a in accessories):
        raise Invalid("Accessories: at most 30 lines of 80 characters")
    tags = [t.strip().lower() for t in str(form.get("tags", "")).replace(",", " ").split() if t.strip()]
    if len(tags) > 20 or not all(TAG.match(t) for t in tags):
        raise Invalid("Features are short lower-case words, for example camera or usb3")
    default_probe = {"pi": 22, "server": 22, "esp32": 6053}[kind]
    return {
        "slug": slug,
        "name": _text(form, "name", 60) or slug,
        "role": role,
        "kind": kind,
        "address": check_address(_text(form, "address", 253, required=True)),
        "ssh_user": ssh_user,
        "ssh_port": _port(form, "ssh_port", 22),
        "ssh_key": _secret_name(form, "ssh_key") or "ssh_key",
        "probe_port": _port(form, "probe_port", default_probe),
        "ota_port": _port(form, "ota_port", 3232),
        "ota_secret": _secret_name(form, "ota_secret"),
        "ota_noise_secret": _secret_name(form, "ota_noise_secret"),
        "config": json.dumps({
            "screen": screen,
            "rotation": rotation,
            "accessories": accessories,
            "tags": tags,
            "board": _text(form, "board", 80),
            "power": _text(form, "power", 80),
            "location": _text(form, "location", 80),
            "notes": _text(form, "notes", 2000),
            "purpose": _text(form, "purpose", 120),
            "web_url": _web_url(_text(form, "web_url", 300)),
        }),
    }


DEVICE_FIELDS = ("slug", "name", "role", "kind", "address", "ssh_user", "ssh_port", "ssh_key", "probe_port",
                 "ota_port", "ota_secret", "ota_noise_secret", "config")


def save_device(conn: sqlite3.Connection, values: dict, device_id: int | None = None) -> int:
    try:
        if device_id is None:
            cur = conn.execute(
                f"INSERT INTO devices ({', '.join(DEVICE_FIELDS)}, created) "
                f"VALUES ({', '.join('?' for _ in DEVICE_FIELDS)}, ?)",
                [values[k] for k in DEVICE_FIELDS] + [now()])
            return cur.lastrowid
        conn.execute(f"UPDATE devices SET {', '.join(f'{k}=?' for k in DEVICE_FIELDS)} WHERE id=?",
                     [values[k] for k in DEVICE_FIELDS] + [device_id])
        return device_id
    except sqlite3.IntegrityError as err:
        raise Invalid(f"A device called {values['slug']} already exists") from err


def device_row(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    d["config"] = loads(d["config"], {})
    d["facts"] = loads(d["facts"], None)
    d["production"] = d["role"] == "production"
    d["features"] = set(d["config"].get("tags", [])) | ({"gpio"} if d["kind"] == "pi" else set())
    if d["config"].get("screen") or any(x.get("status") == "connected" for x in (d["facts"] or {}).get("displays", [])):
        d["features"].add("screen")
    return d


def devices(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT * FROM devices ORDER BY role = 'production', name").fetchall()
    return [device_row(r) for r in rows]


def device(conn: sqlite3.Connection, slug: str) -> dict | None:
    if not SLUG.match(slug or ""):
        return None
    return device_row(conn.execute("SELECT * FROM devices WHERE slug=?", (slug,)).fetchone())


def runs_tools(d: dict) -> bool:
    """Whether tools go on it. A server without a login is only watched."""
    return d["kind"] == "pi" or (d["kind"] == "server" and bool(d["ssh_user"]))


# Tools and builds ---------------------------------------------------------

def save_manifest(conn: sqlite3.Connection, text: str, catalog: str = "") -> dict:
    tool = manifest.parse(text)
    if not CATALOG_LABEL.match(catalog):
        raise Invalid("The catalog's name is letters, digits, spaces, dots and dashes")
    conn.execute("INSERT INTO tools (name, manifest, updated, catalog) VALUES (?, ?, ?, ?) "
                 "ON CONFLICT(name) DO UPDATE SET manifest=excluded.manifest, updated=excluded.updated, "
                 "catalog=CASE WHEN excluded.catalog != '' THEN excluded.catalog ELSE tools.catalog END",
                 (tool["name"], text, now(), catalog))
    return tool


@lru_cache(maxsize=512)
def _parsed(text: str) -> str:
    return json.dumps(manifest.parse(text))


def tools(conn: sqlite3.Connection) -> list[dict]:
    out = []
    for row in conn.execute("SELECT * FROM tools ORDER BY name"):
        try:
            tool = json.loads(_parsed(row["manifest"]))
        except manifest.ManifestError:
            continue
        tool["updated"] = row["updated"]
        tool["catalog"] = row["catalog"]
        out.append(tool)
    return out


def tool(conn: sqlite3.Connection, name: str) -> dict | None:
    if not manifest.NAME.match(name or ""):
        return None
    row = conn.execute("SELECT * FROM tools WHERE name=?", (name,)).fetchone()
    if not row:
        return None
    t = json.loads(_parsed(row["manifest"]))
    t["updated"] = row["updated"]
    t["catalog"] = row["catalog"]
    return t


META_KEYS = {"repo": 120, "commit": 40, "dirty": 5, "built": 30, "format": 10, "file": 60, "remote": 200,
             "ref": 100, "from": 10, "version": 40, "tree": 64}


def save_build(conn: sqlite3.Connection, tool_name: str, data: bytes, meta: dict, by: str) -> int:
    t = tool(conn, tool_name)
    if t is None:
        raise Invalid("Publish the tool's manifest first")
    fmt = "bin" if t["kind"] == "esp32" else "tar.gz"
    clean = {k: str(meta.get(k, ""))[:limit] for k, limit in META_KEYS.items()}
    clean["dirty"] = clean["dirty"].lower() == "true"
    if clean["remote"] and not manifest.git_url_ok(clean["remote"]):
        clean["remote"] = ""
    if clean["ref"] and not manifest.GIT_REF.match(clean["ref"]):
        clean["ref"] = ""
    if clean["from"] not in ("", "git", "local"):
        clean["from"] = ""
    clean["format"] = fmt
    clean["sha256"] = hashlib.sha256(data).hexdigest()
    if fmt == "tar.gz" and data[:2] != b"\x1f\x8b":
        raise Invalid("A Pi bundle must be a gzipped tar")
    if fmt == "bin":
        clean["image"] = station.image_kind(data)
        if not clean["image"]:
            raise Invalid("That is not an ESP32 image")
    folder = get_settings().builds_dir / tool_name
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{now().replace(':', '')}-{clean['sha256'][:12]}.{fmt}"
    (folder / name).write_bytes(data)
    cur = conn.execute("INSERT INTO builds (tool, meta, file, size, created, by) VALUES (?, ?, ?, ?, ?, ?)",
                       (tool_name, json.dumps(clean), f"{tool_name}/{name}", len(data), now(), by))
    prune_builds(conn, tool_name)
    return cur.lastrowid


def prune_builds(conn: sqlite3.Connection, tool_name: str, keep: int = 10) -> None:
    rows = conn.execute("SELECT id, file FROM builds WHERE tool=? ORDER BY id DESC LIMIT -1 OFFSET ?",
                        (tool_name, keep)).fetchall()
    for row in rows:
        path = get_settings().builds_dir / row["file"]
        path.unlink(missing_ok=True)
        conn.execute("DELETE FROM builds WHERE id=?", (row["id"],))


def build_row(row) -> dict | None:
    if row is None:
        return None
    b = dict(row)
    b["meta"] = loads(b["meta"], {})
    return b


def builds(conn: sqlite3.Connection, tool_name: str) -> list[dict]:
    return [build_row(r) for r in conn.execute("SELECT * FROM builds WHERE tool=? ORDER BY id DESC", (tool_name,))]


def build(conn: sqlite3.Connection, build_id: int) -> dict | None:
    return build_row(conn.execute("SELECT * FROM builds WHERE id=?", (build_id,)).fetchone())


def latest_build(conn: sqlite3.Connection, tool_name: str) -> dict | None:
    return build_row(conn.execute("SELECT * FROM builds WHERE tool=? ORDER BY id DESC LIMIT 1",
                                  (tool_name,)).fetchone())


def build_path(b: dict) -> Path:
    return get_settings().builds_dir / b["file"]


# Where a tool's code comes from, and whether it moved on -------------------

def check_upstream(body: dict) -> dict:
    remote = str(body.get("remote", "") or "")[:200]
    ref = str(body.get("ref", "") or "")[:100]
    head = str(body.get("head", "") or "").lower()[:40]
    if remote and not manifest.git_url_ok(remote):
        raise Invalid("remote is a repository address with no credentials in it")
    if ref and not manifest.GIT_REF.match(ref):
        raise Invalid("ref is a branch or tag name")
    if head and not SHA.match(head):
        raise Invalid("head is a full commit id")
    return {"remote": remote, "ref": ref, "head": head, "error": str(body.get("error", "") or "")[:300]}


def save_upstream(conn: sqlite3.Connection, tool_name: str, values: dict) -> None:
    conn.execute("INSERT INTO upstream (tool, remote, ref, head, error, checked) VALUES (?, ?, ?, ?, ?, ?) "
                 "ON CONFLICT(tool) DO UPDATE SET remote=excluded.remote, ref=excluded.ref, head=excluded.head, "
                 "error=excluded.error, checked=excluded.checked",
                 (tool_name, values["remote"], values["ref"], values["head"], values["error"], now()))


def source_status(conn: sqlite3.Connection, t: dict, latest: dict | None = None) -> dict:
    """The repository a tool is built from, the head it was last seen at, and the build the console has."""
    up = conn.execute("SELECT * FROM upstream WHERE tool=?", (t["name"],)).fetchone()
    up = dict(up) if up else {}
    latest = latest if latest is not None else latest_build(conn, t["name"])
    table = t.get("source") or t.get("firmware") or {}
    published = (latest or {}).get("meta", {}).get("commit", "") if latest else ""
    head = up.get("head", "")
    if head and published:
        state = "current" if head.startswith(published) else "outdated"
    elif head:
        state = "unpublished"
    elif up.get("error"):
        state = "unknown"
    else:
        state = "unchecked"
    pending = conn.execute("SELECT * FROM requests WHERE tool=? AND state='pending' ORDER BY id DESC LIMIT 1",
                           (t["name"],)).fetchone()
    last = conn.execute("SELECT * FROM requests WHERE tool=? AND state!='pending' ORDER BY id DESC LIMIT 1",
                        (t["name"],)).fetchone()
    return {"remote": up.get("remote") or table.get("git_url", ""), "ref": up.get("ref") or table.get("ref", ""),
            "head": head, "error": up.get("error", ""), "checked": up.get("checked"), "published": published,
            "state": state, "pending": dict(pending) if pending else None, "last_request": dict(last) if last else None}


def request_publish(conn: sqlite3.Connection, tool_name: str, by: str) -> int:
    row = conn.execute("SELECT id FROM requests WHERE tool=? AND action='publish' AND state='pending'",
                       (tool_name,)).fetchone()
    if row:
        return row["id"]
    return conn.execute("INSERT INTO requests (tool, action, created, by) VALUES (?, 'publish', ?, ?)",
                        (tool_name, now(), by[:120])).lastrowid


def pending_requests(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM requests WHERE state='pending' ORDER BY id LIMIT 100")]


def finish_request(conn: sqlite3.Connection, request_id: int, state: str, note: str) -> bool:
    if state not in ("done", "failed"):
        raise Invalid("state is done or failed")
    cur = conn.execute("UPDATE requests SET state=?, note=?, done=? WHERE id=? AND state='pending'",
                       (state, note[:300], now(), request_id))
    return cur.rowcount == 1


# Jobs ---------------------------------------------------------------------

def job_row(row) -> dict | None:
    return dict(row) if row else None


def jobs(conn: sqlite3.Connection, device_id: int | None = None, tool_name: str | None = None,
         limit: int = 20) -> list[dict]:
    sql, args = "SELECT * FROM jobs", []
    where = []
    if device_id is not None:
        where.append("device_id=?")
        args.append(device_id)
    if tool_name is not None:
        where.append("tool=?")
        args.append(tool_name)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    return [dict(r) for r in conn.execute(sql, args)]


def job(conn: sqlite3.Connection, job_id: int) -> dict | None:
    return job_row(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())


LOADS = ("install", "update", "start", "flash")


def last_load_on_device(conn: sqlite3.Connection, device_id: int) -> dict | None:
    return job_row(conn.execute(
        f"SELECT * FROM jobs WHERE device_id=? AND state='ok' AND action IN ({','.join('?' * len(LOADS))}) "
        "ORDER BY id DESC LIMIT 1", (device_id, *LOADS)).fetchone())


def last_load_of_tool(conn: sqlite3.Connection, tool_name: str) -> dict | None:
    return job_row(conn.execute(
        f"SELECT * FROM jobs WHERE tool=? AND state='ok' AND action IN ({','.join('?' * len(LOADS))}) "
        "ORDER BY id DESC LIMIT 1", (tool_name, *LOADS)).fetchone())


def health(conn: sqlite3.Connection, device_id: int) -> dict[str, dict]:
    return {r["tool"]: dict(r) for r in conn.execute("SELECT * FROM health WHERE device_id=?", (device_id,))}


# Pages and places -------------------------------------------------------------

# The sections of a device's home screen, in the launcher's order, and Other for a tool that names none.
SECTIONS = ("Measure", "Buses", "Radio", "Network", "Machines", "Home", "Reference", "Other", "System")
# Pinned until somebody chooses on the device: the first four of these that are installed.
FIRST = ("workbench", "network", "bus-monitor", "header", "power-monitor", "map", "media")


def section(t: dict) -> str:
    return t.get("category") or "Other"


def panel_path(t: dict) -> str:
    """The page a device's own screen shows for a tool: the one the launcher opens."""
    return t.get("panel") or t.get("kiosk") or "/"


def tool_icon(b: dict) -> bytes | None:
    """The logo inside a published build: the catalog's copy first, else the tool's own icon.svg."""
    found = None
    try:
        with tarfile.open(build_path(b), mode="r:gz") as tar:
            for member in tar:
                name = member.name.removeprefix("./")
                if name in (".ddt-icon.svg", "icon.svg") and member.isfile() and member.size <= 64 * 1024:
                    data = tar.extractfile(member).read()
                    if b"<svg" in data:
                        found = data
                    if name == ".ddt-icon.svg" or b["meta"].get("from", "") == "":
                        break
    except (OSError, tarfile.TarError, EOFError):
        return None
    return found


# What a device can run ----------------------------------------------------

def tool_on_device(t: dict, d: dict, health_rows: dict[str, dict], attached: list[dict] = ()) -> dict:
    """The state of one tool on one device, for the pages. attached: the add-ons on this device."""
    facts = d["facts"] or {}
    usb_ids = {u["id"] for u in facts.get("usb", [])}
    accessories = []
    for acc in t["accessories"]:
        if acc["usb"] and d["facts"]:
            seen = "plugged" if acc["usb"] in usb_ids else "missing"
        elif matching_addons(acc, list(attached)):
            seen = "attached"
        else:
            seen = None
        accessories.append({**acc, "seen": seen})
    missing = [n for n in t["needs"] if n not in d["features"]]
    if t["kind"] == "esp32" or not runs_tools(d) or not d["facts"]:
        state = "unknown" if t["kind"] == "pi" else ""
    else:
        state = flight.tool_state(t, {"units": facts.get("units", {}), "installed": facts.get("installed", {})})
    record = facts.get("installed", {}).get(t["name"])
    h = health_rows.get(t["name"])
    return {"tool": t, "state": state, "record": record, "accessories": accessories, "missing": missing,
            "health": h, "fits": t["kind"] == ("esp32" if d["kind"] == "esp32" else "pi" if runs_tools(d) else ""),
            "writes": t["name"] in facts.get("writes", []), "local": bool(h and h.get("local")),
            "section": section(t)}


def newer(i: dict, b: dict | None) -> bool:
    """Whether the newest published build is not the one installed. False when either is unknown."""
    record, meta = i.get("record") or {}, (b or {}).get("meta", {})
    if record.get("tree") and meta.get("tree"):
        return record["tree"] != meta["tree"]      # what is in it, whichever commit it was built at
    have, want = str(record.get("commit") or ""), str((b or {}).get("meta", {}).get("commit") or "")
    return bool(have and want) and "unknown" not in (have, want) and not (have.startswith(want) or want.startswith(have))


def throttle_text(value: str | None) -> list[str]:
    """vcgencmd get_throttled, in words."""
    if not value:
        return []
    try:
        bits = int(value, 16)
    except ValueError:
        return []
    names = {0: "Under-voltage now", 1: "CPU speed capped now", 2: "Throttled now", 3: "Temperature limit now",
             16: "Under-voltage since boot", 17: "CPU speed capped since boot", 18: "Throttled since boot",
             19: "Temperature limit since boot"}
    return [text for bit, text in names.items() if bits & (1 << bit)] or ["No power or heat problems since boot"]


# Add-ons ------------------------------------------------------------------

USB_ID = re.compile(r"^[0-9a-f]{4}:[0-9a-f]{4}$")


def check_addon(conn: sqlite3.Connection, form: dict) -> dict:
    category = _text(form, "category", 20) or "other"
    if category not in ADDON_KINDS:
        raise Invalid("Pick a category from the list")
    usb = _text(form, "usb", 9).lower()
    if usb and not USB_ID.match(usb):
        raise Invalid("USB ID looks like 0403:6001 (vendor:product)")
    qty = str(form.get("quantity", "1") or "1").strip()
    if not qty.isdigit() or int(qty) > 9999:
        raise Invalid("Quantity is a whole number")
    device_id = None
    slug = _text(form, "device", 41)
    if slug:
        d = device(conn, slug)
        if d is None:
            raise Invalid("That device is not in the console")
        device_id = d["id"]
    adapter = _text(form, "adapter", 41)
    if adapter and adapter not in hardware_data()["adapters"]:
        raise Invalid("Pick the kind of adapter from the list, or leave it empty")
    return {"name": _text(form, "name", 120, required=True), "category": category, "usb": usb,
            "quantity": int(qty), "location": _text(form, "location", 200), "device_id": device_id,
            "source": _text(form, "source", 200), "notes": _text(form, "notes", 2000), "adapter": adapter}


ADDON_FIELDS = ("name", "category", "usb", "quantity", "location", "device_id", "source", "notes", "adapter")
_HARDWARE: dict | None = None


def hardware_data() -> dict:
    """Testers, protocols and adapters from DDT's hardware.toml, read once."""
    global _HARDWARE
    if _HARDWARE is None:
        _HARDWARE = hardware.load()
    return _HARDWARE


def save_addon(conn: sqlite3.Connection, values: dict, addon_id: int | None = None) -> int:
    stamp = now()
    if addon_id is None:
        cur = conn.execute(f"INSERT INTO addons ({', '.join(ADDON_FIELDS)}, created, updated) "
                           f"VALUES ({', '.join('?' for _ in ADDON_FIELDS)}, ?, ?)",
                           [values[k] for k in ADDON_FIELDS] + [stamp, stamp])
        return cur.lastrowid
    conn.execute(f"UPDATE addons SET {', '.join(f'{k}=?' for k in ADDON_FIELDS)}, updated=? WHERE id=?",
                 [values[k] for k in ADDON_FIELDS] + [stamp, addon_id])
    return addon_id


def addons(conn: sqlite3.Connection, device_id: int | None = None) -> list[dict]:
    sql = ("SELECT a.*, d.slug AS device_slug, d.name AS device_name FROM addons a "
           "LEFT JOIN devices d ON d.id = a.device_id")
    args: tuple = ()
    if device_id is not None:
        sql += " WHERE a.device_id=?"
        args = (device_id,)
    return [dict(r) for r in conn.execute(sql + " ORDER BY a.category, a.name", args)]


def addon(conn: sqlite3.Connection, addon_id: int) -> dict | None:
    row = conn.execute("SELECT a.*, d.slug AS device_slug FROM addons a LEFT JOIN devices d ON d.id = a.device_id "
                       "WHERE a.id=?", (addon_id,)).fetchone()
    return dict(row) if row else None


def matching_addons(accessory: dict, library: list[dict]) -> list[dict]:
    """Add-ons in the library that can serve as one of a tool's accessories."""
    name = accessory["name"].lower()
    return [a for a in library
            if (accessory["usb"] and a["usb"] == accessory["usb"]) or a["name"].lower() == name]


def adapter_matrix(conn: sqlite3.Connection) -> dict:
    """Which adapter to use for each protocol on each tester, marked stocked from the add-on library."""
    return hardware.matrix(hardware_data(), addons(conn))
