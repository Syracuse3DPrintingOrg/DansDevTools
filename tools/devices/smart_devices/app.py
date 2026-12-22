"""Smart Devices: find the smart devices of a house, see how they do, set them up, update, back up and label them.

Reading, always:

GET  /api/state, /api/summary      the search, the work going on, counts, the writes switch
GET  /api/devices?rev=             the list;  POST /api/find {range?} | {stop}, /api/add {address}
GET  /api/device?key=              one device;  GET /api/device/log?key=&after=   its log, live
POST /api/device/look, /edit, /forget, /password    what this tool keeps about it: no device is changed
GET  /api/recipes, POST /api/recipes, /api/recipes/delete
GET  /api/backups, POST /api/backup, /api/backup/compare, /import, /delete, GET /api/backup/file?id=
GET  /api/updates, POST /api/updates/look, /api/firmware
GET  /api/mqtt, POST /api/mqtt/connect, /disconnect, GET /api/mqtt/tree, /topic, /discovery
GET  /api/label, /api/label/choices, POST /api/label/draw, /api/label/settings

Only with writes on, each through door.Door.change, and what could do harm after a question:

POST /api/device/act               use one control
POST /api/device/restart, /log     restart it, turn its log on or off
POST /api/setup/plan, /apply       settings and recipes, on one device or several
POST /api/updates/run              firmware, one after another
POST /api/backup/restore
POST /api/mqtt/publish, /api/label/print

/demo/api/... is the same on a made-up house (pretend.py): nothing there has a network.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Body, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from benchkit import gate, web

from . import __version__, dns, doctor, feeds, firmware, label, mqtt, pretend, qr, work, zones
from . import uibroker_theme as theme
from .door import TOOL, Door, Thing
from .house import House
from .kinds import DRIVERS, LABELS, SETTINGS, Cannot, Refused
from .kinds.base import num
from .store import Store
from .vault import Vault
from .wire import NoAnswer, Trouble, Wire

STATIC = Path(__file__).parent / "static"
FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._ ()-]{0,119}")
HOST = re.compile(r"(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*")


class Files:
    """The device's own Files, which the launcher lets anyone read."""

    def _get(self, path: str, most: int) -> bytes:
        try:
            port = int(json.loads((gate.etc_dir() / "launcher.json").read_text())["port"])
        except (OSError, ValueError, KeyError, TypeError):
            port = 8700
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10) as r:
                data = r.read(most + 1)
        except (urllib.error.URLError, OSError, ValueError):
            raise Trouble("The device's Files could not be read. They belong to the home screen, which may not be on this device.") from None
        if len(data) > most:
            raise Trouble("That file is too big.")
        return data

    def listing(self) -> list[dict]:
        got = json.loads(self._get("/api/files", 4_000_000))
        return [{"name": f["name"], "size": f["size"], "time": f["time"]} for f in got.get("files", []) if isinstance(f.get("name"), str)]

    def read(self, name: str) -> bytes:
        if not isinstance(name, str) or not FILE.fullmatch(name):
            raise Trouble("That is not a file name.")
        return self._get(f"/api/files/{quote(name)}", firmware.MOST)


class DemoFiles(Files):
    def __init__(self) -> None:
        esp = b"\xe9\x03\x02\x20" + (0x40100154).to_bytes(4, "little") + bytes(400) + b"Tasmota 16.1.0" + bytes(90000)
        node = b"\xe9\x03\x02\x20" + (0x40081234).to_bytes(4, "little") + bytes(4) + (5).to_bytes(2, "little") + bytes(18) + (0xABCD5432).to_bytes(4, "little") + bytes(12) + b"2026.12.2".ljust(32, b"\0") + b"greenhouse".ljust(32, b"\0") + b"esphome" + bytes(90000)
        self.kept = {"tasmota.bin": esp, "greenhouse.ota.bin": node}

    def listing(self):
        return [{"name": k, "size": len(v), "time": time.time() - 3600} for k, v in self.kept.items()]

    def read(self, name):
        if name not in self.kept:
            raise Trouble("That file is not here any more.")
        return self.kept[name]


class DemoBroker(mqtt.Broker):
    def connect(self, host, port, tls, user, password, topics) -> None:
        self.book.clear()
        self.at, self.topics, self.state, self.says, self.since = f"{host}:{port}", topics, "on", "", time.time()
        pretend.topics(self.book)

    def close(self) -> None:
        self.state = "off"

    def publish(self, topic, payload, retain) -> None:
        if self.state != "on":
            raise Trouble("There is no connection to a broker.")
        self.book.heard(topic, payload.encode(), retain)


class DemoPrinter:
    async def choices(self, at):
        return {"printers": [{"id": "p-1", "name": "Bench Printer", "stock": "3 x 1.5 in labels"}], "designs": [{"id": "d-1", "name": "Smart home device", "category": "Devices", "fields": [f[0] for f in label.FIELDS]}]}

    async def print(self, at, printer, design, f):
        await asyncio.sleep(0.5)
        return "The label is printed."


class Tool:
    """Everything that runs, in one place. The demo is a second one, whose network is made up."""

    def __init__(self, state: Path | None, world=None) -> None:
        self.demo = world is not None
        self.store = Store(":memory:" if state is None else state / "devices.db")
        self.vault = Vault(None if state is None else state / "secrets.json")
        self.door = Door(world or Wire(), self.vault, wrote=self._wrote, allowed=(lambda: None) if self.demo else None)
        if self.demo:
            self.store.set("releases-seen", {"at": 9e12, "tasmota": {"version": "16.1.0", "files": {}}, "esphome": {"version": "2026.12.2"},
                                             "wled": {"version": "16.0.1", "files": {f"WLED_16.0.1_{r}.bin": {"url": r, "sha256": ""} for r in ("ESP32", "ESP32-S3_8MB_qspi")}}})
        self.releases = firmware.Releases(self.store, (lambda url, most=0: b"\xe9WLED " + url.encode() + bytes(90000)) if self.demo else firmware.fetch)
        self.house = House(self.store, self.door, self.releases)
        self.files = DemoFiles() if self.demo else Files()
        self.work = work.Bench(self.house, self.releases, self.files)
        self.feeds = feeds.Feeds(self.house)
        self.broker = DemoBroker() if self.demo else mqtt.Broker()
        self.printer = DemoPrinter() if self.demo else label.Printer(self.vault)
        self.confirms = gate.Confirmations(ttl=180.0)
        self.tasks: list[asyncio.Task] = []
        if self.demo:
            self.house.pace, self.work.patience = 1.5, 60.0
            self.store.set("label", {"server": "http://labels.example.com:8631", "printer": "p-1", "printer_name": "Bench Printer", "design": "d-1", "design_name": "Smart home device"})
            self.store.set("broker", {"host": "broker.example.com", "port": 1883})
            self.vault.set("label", "http://labels.example.com:8631", "demo")

    def _wrote(self, t: Thing, says: str) -> None:
        self.store.wrote(t.key, self.house.title(t), says)

    def writes(self) -> bool:
        return self.demo or gate.writes_state(TOOL)["on"]

    def start(self) -> None:
        loop = asyncio.get_running_loop()
        self.tasks = [loop.create_task(self.house.keep_fresh()), loop.create_task(self._daily())]
        if self.demo:
            self.tasks.append(loop.create_task(self._babble()))

    async def _daily(self) -> None:
        while True:
            await self.releases.refresh()
            await asyncio.sleep(1800)

    async def _babble(self) -> None:
        while True:
            await asyncio.sleep(2)
            if self.broker.state == "on":
                pretend.topics(self.broker.book)

    async def close(self) -> None:
        self.house.stop()
        jobs = [*self.tasks, *([self.work.job.task] if self.work.job and self.work.job.task else []), *([self.house.finding] if self.house.finding else [])]
        for task in jobs:
            task.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        await self.feeds.close()
        self.broker.close()
        for t in self.house.things.values():
            self.house.save(t)
        self.store.close()

    def summary(self) -> dict:
        c, job = self.house.counts(), self.work.job
        alerts = []
        if job and not job.running() and job.tone == "bad" and job.kind == "update":
            alerts.append({"id": f"job-{job.id}", "title": "A firmware update stopped", "text": job.says, "tone": "bad"})
        if job and job.running():
            return {"text": job.title, "tone": "", "badge": "", "alerts": alerts}
        if not c["all"]:
            return {"text": "No devices found yet", "tone": "", "badge": "", "alerts": alerts}
        more = [f"{c['look']} to look at"] if c["look"] else [f"{c['updates']} update{'s' if c['updates'] != 1 else ''}"] if c["updates"] else []
        return {"text": ", ".join([f"{c['all']} device{'s' if c['all'] != 1 else ''}", *more]), "tone": "warn" if c["look"] else "ok", "badge": str(c["look"]) if c["look"] else "", "alerts": alerts}


# Checking what comes in ---------------------------------------------------------------------------------------


def word(body: dict, key: str, most: int = 80, need: bool = False) -> str:
    v = body.get(key, "")
    if not isinstance(v, str) or len(v) > most or re.search(r"[\x00-\x08\x0b-\x1f\x7f]", v):
        raise HTTPException(400, f"That is not text of at most {most} characters.")
    if need and not v.strip():
        raise HTTPException(400, "Fill this in first.")
    return v


def server_of(value: dict) -> dict:
    """An MQTT server's settings, checked."""
    host, port, user = word(value, "host", 253).strip(), value.get("port", 1883), word(value, "user", 128).strip()
    if not HOST.fullmatch(host):
        raise HTTPException(400, "Type the MQTT server's name or address.")
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise HTTPException(400, "The MQTT port is a number from 1 to 65535. Most use 1883.")
    return {"on": True, "host": host, "port": port, "user": user}


def settings_of(raw, tool: Tool, recipe: dict | None = None) -> dict:
    """The settings of a recipe or of the Set Up page, checked. A password left empty is the recipe's own."""
    if not isinstance(raw, dict):
        raise HTTPException(400, "Choose the settings first.")
    out: dict = {}
    if raw.get("update") is True:
        out["update"] = True
    if raw.get("power_on"):
        if raw["power_on"] not in ("off", "on", "last"):
            raise HTTPException(400, "Choose what it does after a power cut.")
        out["power_on"] = raw["power_on"]
    if raw.get("tz"):
        if not zones.known(raw["tz"]):
            raise HTTPException(400, "Choose a time zone from the list.")
        out["tz"] = raw["tz"]
    if raw.get("cloud") in (True, False):
        out["cloud"] = raw["cloud"]
    m = raw.get("mqtt")
    if isinstance(m, dict) and m.get("on") is False:
        out["mqtt"] = {"on": False}
    elif isinstance(m, dict):
        out["mqtt"] = server_of(m)
        if out["mqtt"]["user"]:
            typed, at = word(m, "password", 128), f"mqtt://{out['mqtt']['host']}:{out['mqtt']['port']}"
            kept = tool.vault.get(f"recipe:{recipe['id']}:mqtt", at) if recipe and not typed else None
            if not typed and not kept:
                raise HTTPException(400, "Type the MQTT user's password. It is kept for one server only, so a new server needs it again.")
            out["mqtt"]["password"] = typed or kept[1]
    if raw.get("password") not in (None, "", False):
        if raw["password"] is True:
            kept = tool.vault.get(f"recipe:{recipe['id']}:password", "devices") if recipe else None
            if not kept:
                raise HTTPException(400, "Type the password the devices should get.")
            out["password"] = kept[1]
        else:
            out["password"] = word(raw, "password", 64)
            if len(out["password"]) < 5:
                raise HTTPException(400, "Use a password of at least 5 characters.")
    return out


def address_of(raw: dict, tool: Tool, t: Thing) -> dict:
    """A fixed address, checked against the network and against who has it."""
    if raw.get("mode") == "dhcp":
        return {"mode": "dhcp"}
    out = {"mode": "static", **{k: word(raw, k, 15).strip() for k in ("ip", "mask", "gateway", "dns")}}
    out["dns"] = out["dns"] or out["gateway"]
    try:
        import ipaddress
        net = ipaddress.IPv4Network(f"{out['gateway']}/{out['mask']}", strict=False)
        ip = ipaddress.IPv4Address(out["ip"])
        ipaddress.IPv4Address(out["dns"])
    except ValueError:
        raise HTTPException(400, "Type each part of the address as four numbers with dots, such as 192.0.2.40.") from None
    if not dns.is_lan(out["ip"]) or ip not in net or net.prefixlen < 8 or net.prefixlen > 30 or ip in (net[0], net[-1]):
        raise HTTPException(400, f"{out['ip']} is not on the same network as the router {out['gateway']}. The device could not be reached there.")
    if out["ip"] == out["gateway"] or out["ip"] == tool.door.network().get("ip"):
        raise HTTPException(400, f"{out['ip']} belongs to {'the router' if out['ip'] == out['gateway'] else 'the device in your hand'}. Choose another.")
    other = next((o for o in tool.house.things.values() if o is not t and o.ip == out["ip"]), None)
    if other:
        raise HTTPException(400, f"{out['ip']} belongs to {tool.house.title(other)}. Choose another.")
    return out


# The routes ------------------------------------------------------------------------------------------------------


def routes(me) -> APIRouter:
    api = APIRouter()

    def thing(key) -> Thing:
        t = me().house.get(key) if isinstance(key, str) else None
        if not t:
            raise HTTPException(404, "That device is not in the list any more.")
        return t

    def writes() -> None:
        if not me().demo:
            gate.require_writes(TOOL)

    def confirmed(action: dict, body: dict, says: str) -> dict | None:
        """None when exactly this was confirmed, else the question."""
        token = body.get("confirm")
        if me().confirms.redeem(token if isinstance(token, str) else "", action):
            return None
        return {"confirm": me().confirms.issue(action), "says": says}

    @api.get("/state")
    async def state():
        tool = me()
        h, job = tool.house, tool.work.job
        return {"version": __version__, "writes": tool.writes(), "demo": tool.demo, "rev": h.rev, "network": h.door.network(), "find": h.progress, "found_at": h.found_at, "counts": h.counts(), "job": job.view() if job else None}

    @api.get("/summary")
    async def summary():
        return me().summary()

    @api.get("/devices")
    async def devices(rev: int = 0):
        h = me().house
        h.list_wanted = time.monotonic()
        return {"rev": h.rev, **({"items": h.listing()} if rev != h.rev else {}), "find": h.progress, "found_at": h.found_at, "network": h.door.network(), "writes": me().writes()}

    @api.post("/find")
    async def find(body: dict = Body(default={})):
        h = me().house
        if body.get("stop") is True:
            h.stop()
            return {"ok": True}
        if not h.door.network():
            raise HTTPException(409, "This device has no network. Connect it to the network your smart devices are on.")
        h.find(word(body, "range", 40).strip())
        return {"ok": True}

    @api.post("/seen")
    async def seen():
        me().house.new.clear()
        me().house.changed()
        return {"ok": True}

    @api.post("/add")
    async def add(body: dict = Body(...)):
        t = await me().house.add(word(body, "address", 40, need=True).strip())
        return {"key": t.key}

    # One device --------------------------------------------------------------------------------------------------

    def full(t: Thing) -> dict:
        tool = me()
        h, v = tool.house, t.view
        newer, here = h.newest(t), h.is_here(t)
        found = doctor.findings(t, newer, here)
        tone, says, more = doctor.says(t, found)
        careful, why = h.ask_first(t)
        known = {k: v.get(k) for k in ("model", "host", "firmware", "signal", "ssid", "uptime", "boots", "why", "password", "cloud", "mqtt", "address", "heat", "controls", "readings", "watts", "offers", "log", "backup", "restore", "restart", "web")} if v else {}
        settings = [{"id": s, "label": LABELS[s], "value": work.shown(s, v["settings"].get(s)) if s != "password" else {True: "Set", False: "None"}.get(v.get("password"), "Not known"), "raw": v["settings"].get(s) if s in ("power_on", "name") else None}
                    for s in SETTINGS if s in v.get("offers", [])] if v else []
        kept = tool.store.backups(t.key)
        esphome = tool.releases.version("esphome") if t.kind == "esphome" else ""
        now, then = doctor.numbers(esphome), doctor.numbers(v.get("esphome", ""))
        if len(now) > 1 and len(then) > 1 and (now[0] - then[0]) * 12 + now[1] - then[1] >= 6:
            found.append({"tone": "", "chip": "", "title": f"Its ESPHome is from {then[0]}.{then[1]}", "text": f"The newest is {esphome}. Build it again in ESPHome to bring it up to date.", "do": ""})
        return {**h.row(t), **known, "says": says, "says_tone": tone, "says_more": more, "found": found, "error": t.error, "looked": t.looked, "careful": careful, "careful_why": why, "careful_set": t.careful is not None, "note": t.note, "update": v.get("update", {}),
                "settings": settings, "restarts": [s for s, _ in t.starts][-20:], "again": len(doctor.restarts(t)), "series": t.recent[-600:], "flashed": t.flashed, "page": t.at.page if t.ip and v.get("web") else "", "backups": len(kept), "backed_up": kept[0]["t"] if kept else 0,
                "password_elsewhere": bool(tool.vault.elsewhere(f"{t.key}:web", t.at.origin)) if t.locked else False, "writes": tool.writes(), "started": time.time() - v["uptime"] if v.get("uptime") is not None else None}

    @api.get("/device")
    async def device(key: str):
        t, h = thing(key), me().house
        if t.kind == "esphome" and t.view.get("web") and not t.locked and t.ip:
            me().feeds.open(t)                  # its stream says everything as it happens
        if time.time() - t.looked > (1.8 if not t.error else 6.0) and not (me().work.job and me().work.job.running()):
            t = await h.look(t, patient=False)
            h.new.discard(t.key)
        return full(t)

    @api.post("/device/look")
    async def look(body: dict = Body(...)):
        return full(await me().house.look(thing(body.get("key")), deep=True))

    @api.post("/device/edit")
    async def edit(body: dict = Body(...)):
        t = thing(body.get("key"))
        if "note" in body:
            t.note = word(body, "note", 500).strip()
        if "careful" in body:
            if body["careful"] not in (True, False):
                raise HTTPException(400, "It is on or off.")
            t.careful = body["careful"]
        me().house.save(t)
        me().house.changed()
        return full(t)

    @api.post("/device/forget")
    async def forget(body: dict = Body(...)):
        me().house.forget(thing(body.get("key")))
        return {"ok": True}

    @api.post("/device/password")
    async def password(body: dict = Body(...)):
        """Keeps a password for this device's address, or lets the one it has go along to its new address."""
        t, tool = thing(body.get("key")), me()
        which = "ota" if body.get("for") == "update" else "web"
        if body.get("move") is True:
            tool.vault.move(f"{t.key}:{which}", t.at.origin)
        elif body.get("forget") is True:
            tool.vault.forget(f"{t.key}:{which}")
        else:
            try:
                tool.vault.set(f"{t.key}:{which}", t.at.origin, word(body, "password", 128, need=True), word(body, "user", 64).strip() or "admin")
            except ValueError as err:
                raise HTTPException(400, str(err)) from None
        if which == "web":
            t.locked = t.wrong = False
            t = await tool.house.look(t, deep=True)
            if t.locked:
                tool.vault.forget(f"{t.key}:web")
                raise HTTPException(400, "The device does not accept that password. Check it and type it again.")
        return full(t)

    @api.post("/device/act")
    async def act(body: dict = Body(...)):
        writes()
        t, h = thing(body.get("key")), me().house
        ident, verb, value = word(body, "control", 250), word(body, "verb", 20), body.get("value")
        if not t.view.get("raw") and not t.locked:              # known from before this tool was started
            t = await h.look(t, deep=True)
        c = next((x for x in t.view.get("controls", []) if x["id"] == ident), None)
        if not c:
            raise HTTPException(409, "The device does not have this any more. Look at it again.")
        DRIVERS[t.kind].act(t.view, c, verb, value)         # refuses nonsense before anybody is asked about it
        says = h.question(t, c, verb, value)
        if says:
            ask = confirmed({"act": t.key, "control": ident, "verb": verb, "value": value}, body, says)
            if ask:
                return ask
        now = await h.act(t, ident, verb, value)
        return {"ok": True, "control": now}

    @api.post("/device/restart")
    async def restart(body: dict = Body(...)):
        writes()
        t, h = thing(body.get("key")), me().house
        what = DRIVERS[t.kind].restart(t.view)
        ask = confirmed({"restart": t.key}, body, f"Restart {h.title(t)}? What it switches can go off for a moment.")
        if ask:
            return ask
        went = t.expected = time.time()
        DRIVERS[t.kind].check(await h.door.change(t, what))
        if not await h.back(t, seconds=60, went=went):
            raise Trouble("It was restarted and has not come back yet. Check its power and its Wi-Fi.")
        return full(h.get(t.key) or t)

    @api.get("/device/log")
    async def log(key: str, after: int = 0):
        t = thing(key)
        if t.locked:
            return {"on": False, "can": False, "lines": [], "says": t.error}
        if t.view.get("log") != "live":
            return {"on": False, "can": t.view.get("log") == "off", "lines": [], "says": ""}
        got = me().feeds.open(t)
        return {"on": True, "can": True, "lines": got.after(after), "says": got.says}

    @api.post("/device/log")
    async def log_on(body: dict = Body(...)):
        writes()
        t, driver = thing(body.get("key")), None
        driver = DRIVERS[t.kind]
        if not hasattr(driver, "log_on"):
            raise HTTPException(400, "This device has no log that can be turned on from here.")
        driver.check(await me().house.door.change(t, driver.log_on(body.get("on") is not False)))
        t = await me().house.look(t, deep=True)
        if (t.view.get("log") == "live") != (body.get("on") is not False):
            raise Trouble("The device said yes, but its log is as it was.")
        return full(t)

    @api.get("/history")
    async def history(key: str = ""):
        return {"items": me().store.history(key if key and thing(key) else "")}

    # Setting up ----------------------------------------------------------------------------------------------------

    def recipe_of(ident) -> dict | None:
        if ident in (None, 0, ""):
            return None
        got = next((r for r in me().store.recipes() if r["id"] == ident), None)
        if not got:
            raise HTTPException(404, "That recipe is not here any more.")
        return got

    def shown_recipe(r: dict) -> dict:
        s = dict(r["settings"])
        if (s.get("mqtt") or {}).get("user"):
            s["mqtt"] = {**s["mqtt"], "has_password": me().vault.has(f"recipe:{r['id']}:mqtt")}
        lines = [f"{LABELS[k]}: {work.shown(k, s[k])}" for k in SETTINGS if k in s]
        return {"id": r["id"], "name": r["name"], "settings": s, "lines": (["Newest firmware"] if s.get("update") else []) + lines}

    @api.get("/recipes")
    async def recipes():
        return {"items": [shown_recipe(r) for r in me().store.recipes()], "zones": zones.names(), "here": zones.here()}

    @api.post("/recipes")
    async def save_recipe(body: dict = Body(...)):
        tool, old = me(), recipe_of(body.get("id"))
        name, s = word(body, "name", 60, need=True).strip(), settings_of(body.get("settings"), tool, old)
        if not s:
            raise HTTPException(400, "A recipe needs at least one setting.")
        mqtt_secret, secret = (s.get("mqtt") or {}).pop("password", ""), s.pop("password", "")
        ident = tool.store.save_recipe(old["id"] if old else None, name, {**s, **({"password": True} if secret else {})})
        for part, value, at, user in (("mqtt", mqtt_secret, f"mqtt://{s['mqtt']['host']}:{s['mqtt']['port']}" if mqtt_secret else "", (s.get("mqtt") or {}).get("user", "")), ("password", secret, "devices", "admin")):
            if value:
                tool.vault.set(f"recipe:{ident}:{part}", at, value, user or "admin")
            else:
                tool.vault.forget(f"recipe:{ident}:{part}")
        return {"id": ident}

    @api.post("/recipes/delete")
    async def delete_recipe(body: dict = Body(...)):
        r = recipe_of(body.get("id"))
        if r:
            me().store.delete_recipe(r["id"])
            for part in ("mqtt", "password"):
                me().vault.forget(f"recipe:{r['id']}:{part}")
        return {"ok": True}

    def wants(body: dict) -> dict[str, dict]:
        """{key: settings} from {devices: [{key, name, address}], settings, recipe}."""
        tool, listed = me(), body.get("devices")
        if not isinstance(listed, list) or not 1 <= len(listed) <= 200 or not all(isinstance(d, dict) for d in listed):
            raise HTTPException(400, "Choose the devices first.")
        r = recipe_of(body.get("recipe"))
        shared = settings_of(body["settings"] if body.get("settings") is not None else r["settings"] if r else {}, tool, r)
        out = {}
        for d in listed:
            t = thing(d.get("key"))
            own = dict(shared)
            name = word(d, "name", 60).strip()
            if name:
                own["name"] = name
            if isinstance(d.get("address"), dict):
                own["address"] = address_of(d["address"], tool, t)
            out[t.key] = own
        ips = [w["address"]["ip"] for w in out.values() if w.get("address", {}).get("ip")]
        if len(ips) != len(set(ips)):
            raise HTTPException(400, "Two devices cannot have the same address.")
        if not any(out.values()):
            raise HTTPException(400, "There is nothing to set. Choose at least one setting.")
        return out

    @api.post("/setup/plan")
    async def setup_plan(body: dict = Body(...)):
        """What would change on each device, read from it now, and the question to answer before it does."""
        tool, want = me(), wants(body)
        h, slots, out = tool.house, asyncio.Semaphore(6), []

        async def one(key: str) -> dict:
            async with slots:
                t = await h.look(h.get(key), deep=True)
            row = {"key": key, "title": h.title(t), "ip": t.ip, "error": t.error, "steps": [], "careful": h.ask_first(t)[0]}
            if not t.error:
                row["steps"] = work.plan(h, t, want[key])
                if want[key].get("update"):
                    newer = h.newest(t)
                    row["steps"].insert(0, {"id": "update", "label": "Firmware", "was": t.view.get("firmware", ""), "want": newer or t.view.get("firmware", ""), "state": "change" if newer else "same", "says": ""})
                address = want[key].get("address", {}).get("ip")
                if address and address != t.ip:
                    if (await h.door.open_ports([address])).get(address) or h.door.macs().get(address):
                        row["error"] = f"Something already answers at {address}. Choose another address."
            return row
        out = await asyncio.gather(*(one(k) for k in want))
        change = [r for r in out if not r["error"] and any(s["state"] == "change" for s in r["steps"])]
        restarts = [r["title"] for r in change if any(s["state"] == "change" and (s["id"] == "update" or DRIVERS[h.get(r["key"]).kind].after(s["id"])) for s in r["steps"])]
        says = ""
        if change:
            says = f"Change {names([r['title'] for r in change])}?"
            if restarts:
                says += f"\n{names(restarts)} will restart, and what is plugged in can go off for a moment."
            if any(s["id"] == "address" and s["state"] == "change" for r in change for s in r["steps"]):
                says += "\nA device with a new address is found there from then on. Anything that uses its old address has to be told."
        return {"devices": out, "says": says, "confirm": me().confirms.issue({"setup": digest(want)}) if change and tool.writes() else "", "writes": tool.writes()}

    @api.post("/setup/apply")
    async def setup_apply(body: dict = Body(...)):
        writes()
        want = wants(body)
        token = body.get("confirm")
        if not me().confirms.redeem(token if isinstance(token, str) else "", {"setup": digest(want)}):
            raise HTTPException(409, "This has waited too long, or something in it has changed. Look at the changes again.")
        ready = {k: w for k, w in want.items() if w}
        return me().work.setup(ready).view()

    @api.get("/job")
    async def job():
        got = me().work.job
        return {"job": got.view() if got else None}

    @api.post("/job/stop")
    async def job_stop():
        me().work.stop()
        return {"ok": True}

    # Firmware --------------------------------------------------------------------------------------------------------

    @api.get("/updates")
    async def updates():
        tool = me()
        h = tool.house
        rows = [{**h.row(t), "update": t.view.get("update", {}), "how": t.view.get("update", {}).get("how", "")} for t in h.things.values() if t.view and h.is_here(t)]
        rows.sort(key=lambda r: (not r["newer"], r["title"].lower()))
        return {"items": rows, "newest": {k: tool.releases.version(k) for k in firmware.REPOS}, "asked": tool.releases.kept.get("at", 0), "online": tool.releases.on(), "writes": tool.writes()}

    @api.post("/updates/look")
    async def updates_look():
        tool = me()
        wrong = await tool.releases.refresh(force=True)
        slots = asyncio.Semaphore(6)

        async def one(t: Thing) -> None:
            async with slots:
                await tool.house.look(t, deep=True)
        await asyncio.gather(*(one(t) for t in list(tool.house.things.values()) if tool.house.is_here(t)))
        return {"says": wrong}

    @api.get("/files")
    def file_list(kind: str = "firmware"):
        ends = (".bin", ".bin.gz") if kind == "firmware" else (".json",)
        return {"files": [f for f in me().files.listing() if f["name"].lower().endswith(ends)][:500]}

    @api.post("/firmware")
    def firmware_check(body: dict = Body(...)):
        """What a file from Files is, and whether it suits a device."""
        t = thing(body.get("key"))
        f = firmware.read(word(body, "file", 120), me().files.read(body.get("file")))
        return {"file": f, "warnings": firmware.suits(f, t)}

    @api.post("/updates/run")
    async def updates_run(body: dict = Body(...)):
        writes()
        tool, keys, file = me(), body.get("keys"), word(body, "file", 120)
        if not isinstance(keys, list) or not 1 <= len(keys) <= 200 or len(set(map(str, keys))) != len(keys):
            raise HTTPException(400, "Choose the devices first.")
        things = [thing(k) for k in keys]
        warned: list[str] = []
        if file:
            if len(things) != 1:
                raise HTTPException(400, "A file goes to one device at a time.")
            warned = firmware.suits(firmware.read(file, await asyncio.to_thread(tool.files.read, file)), things[0])
        else:
            for t in things:
                if not t.view.get("update", {}).get("online"):
                    raise HTTPException(400, f"{tool.house.title(t)} cannot fetch its own firmware. Give it a file from its own page.")
        loads = [tool.house.title(t) for t in things if tool.house.ask_first(t)[0]]
        says = f"Put {file} on {tool.house.title(things[0])}?" if file else f"Update {names([tool.house.title(t) for t in things])}?"
        says += "".join(f"\n{w}" for w in warned) + "\nEach restarts, and what it switches can go off for a moment. Do not cut its power until it is back."
        says += f"\nCheck first that this is fine for {names(loads)}." if loads else ""
        ask = confirmed({"update": keys, "file": file}, body, says)
        return ask or tool.work.update(keys, file).view()

    # Backups -----------------------------------------------------------------------------------------------------------

    @api.get("/backups")
    async def backups(key: str = ""):
        tool = me()
        kept = tool.store.backups(key)
        if key:
            return {"items": kept}
        last: dict[str, dict] = {}
        for b in kept:
            row = last.setdefault(b["key"], {**b, "many": 0})
            row["many"] += 1
        items = [{"key": t.key, "title": tool.house.title(t), "model": t.view.get("model", ""), "kind": t.kind, "can": bool(t.view.get("backup")), "here": tool.house.is_here(t), "last": last.get(t.key, {}).get("t", 0), "many": last.get(t.key, {}).get("many", 0), "gone": False}
                 for t in tool.house.things.values()]
        items += [{"key": k, "title": b["title"], "model": b["model"], "kind": b["kind"], "can": False, "here": False, "last": b["t"], "many": b["many"], "gone": True} for k, b in last.items() if not tool.house.get(k)]
        return {"items": sorted(items, key=lambda r: r["title"].lower())}

    def saved(ident) -> dict:
        got = me().store.backup(ident) if isinstance(ident, int) and not isinstance(ident, bool) else None
        if not got:
            raise HTTPException(404, "That backup is not here any more.")
        return got

    @api.post("/backup")
    async def backup(body: dict = Body(...)):
        keys = body.get("keys")
        if not isinstance(keys, list) or not 1 <= len(keys) <= 1000:
            raise HTTPException(400, "Choose the devices first.")
        things = [thing(k) for k in keys]
        if len(things) == 1:
            t = await me().house.look(things[0], deep=True)
            if t.error:
                raise Trouble(t.error)
            return {"id": await me().work.save(t)}
        return me().work.backup([t.key for t in things]).view()

    @api.get("/backup/file")
    async def backup_file(id: int):
        b = saved(id)
        return {"format": "ddt-smart-device/1", **{k: b.get(k) for k in ("kind", "title", "model", "firmware", "key")}, "saved": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(b["t"])), "config": b["config"]}

    @api.post("/backup/import")
    def backup_import(body: dict = Body(...)):
        try:
            d = json.loads(me().files.read(word(body, "file", 120)))
        except (ValueError, RecursionError):
            d = None
        if not isinstance(d, dict) or d.get("format") != "ddt-smart-device/1" or d.get("kind") not in DRIVERS or not isinstance(d.get("config"), dict) or not re.fullmatch(r"[0-9a-f]{12}|ip:[0-9.]{7,15}", str(d.get("key"))):
            raise HTTPException(400, "This file is not a backup this tool made.")
        ident = me().store.add_backup(d["key"], {k: str(d.get(k) or "")[:120] for k in ("kind", "title", "model", "firmware")}, d["config"])
        return {"id": ident, "key": d["key"], "title": str(d.get("title") or "")[:120]}

    @api.post("/backup/compare")
    async def compare(body: dict = Body(...)):
        """A backup against another one, or against the device as it is now."""
        b = saved(body.get("id"))
        if body.get("with") is not None:
            other = saved(body["with"])
            return {"a": b["t"], "b": other["t"], "items": work.differences(b["config"], other["config"])}
        t = await me().house.look(thing(b["key"]), deep=True)
        if t.error:
            raise Trouble(t.error)
        if t.kind != b["kind"]:
            raise HTTPException(409, "The device runs other firmware now, so the two cannot be compared.")
        now = json.loads(json.dumps(await DRIVERS[t.kind].backup(me().house.door, t)))
        return {"a": b["t"], "b": 0, "items": work.differences(b["config"], now)}

    @api.post("/backup/restore")
    async def restore(body: dict = Body(...)):
        writes()
        tool, b = me(), saved(body.get("id"))
        t = thing(b["key"])
        if t.kind != b["kind"]:
            raise HTTPException(409, "The device runs other firmware now, so this backup does not fit it.")
        t = await tool.house.look(t, deep=True)
        if t.error:
            raise Trouble(t.error)
        _, left = DRIVERS[t.kind].restore(t.view, b["config"])
        says = f"Put the settings of {time.strftime('%d %B %Y, %H:%M', time.localtime(b['t']))} back on {tool.house.title(t)}?\nHow it is now is saved first." + (" It restarts at the end." if t.view["restart"] and t.kind != "esphome" else "")
        says += f"\nNot put back: {'; '.join(left)}." if left else "\nThis includes its Wi-Fi and address, so it goes back to the network it had then."
        return confirmed({"restore": b["id"]}, body, says) or tool.work.restore(t, b).view()

    @api.post("/backup/delete")
    async def backup_delete(body: dict = Body(...)):
        me().store.delete_backup(saved(body.get("id"))["id"])
        return {"ok": True}

    # MQTT ------------------------------------------------------------------------------------------------------------------

    def broker_state() -> dict:
        b, kept = me().broker, me().store.setting("broker")
        return {"state": b.state, "says": b.says, "at": b.at, "since": b.since, "listens": b.topics, "topics": len(b.book.topics), "messages": b.book.messages, "left_out": b.book.left_out, "rev": b.book.rev, "writes": me().writes(),
                "settings": {**kept, "has_password": bool(me().vault.get("broker", f"mqtt://{kept['host']}:{kept['port']}"))}}

    @api.get("/mqtt")
    async def mqtt_state():
        return broker_state()

    @api.post("/mqtt/connect")
    async def mqtt_connect(body: dict = Body(...)):
        tool, kept = me(), me().store.setting("broker")
        s = server_of({**kept, **{k: body[k] for k in ("host", "port", "user") if k in body}})
        tls, topics, prefix = body.get("tls", kept["tls"]) is True, (word(body, "topics", 250) or kept["topics"]).strip(), (word(body, "discovery", 100) or kept["discovery"]).strip().strip("/")
        if not mqtt.topic_ok(topics, wild=True):
            raise HTTPException(400, "Those topics are not written the way MQTT does. # is everything, and home/# is everything under home.")
        if not mqtt.topic_ok(prefix):
            raise HTTPException(400, "The discovery prefix is a topic. Home Assistant uses homeassistant.")
        at, typed = f"mqtt://{s['host']}:{s['port']}", word(body, "password", 256)
        if typed:
            tool.vault.set("broker", at, typed, s["user"] or "user")
        secret = tool.vault.get("broker", at)
        if s["user"] and not secret and tool.vault.has("broker"):
            raise HTTPException(400, "The password here was given for another broker and is not sent to this one. Type it for this one.")
        tool.store.set("broker", {"host": s["host"], "port": s["port"], "user": s["user"], "tls": tls, "topics": topics, "discovery": prefix})
        await asyncio.to_thread(tool.broker.connect, s["host"], s["port"], tls, s["user"], secret[1] if s["user"] and secret else "", topics)
        return broker_state()

    @api.post("/mqtt/disconnect")
    async def mqtt_disconnect():
        await asyncio.to_thread(me().broker.close)
        return broker_state()

    @api.get("/mqtt/tree")
    def mqtt_tree(under: str = "", find: str = ""):
        book = me().broker.book
        return {**(book.search(find[:100]) if find else book.tree(under[:400])), "state": me().broker.state, "says": me().broker.says, "topics": len(book.topics)}

    @api.get("/mqtt/topic")
    def mqtt_topic(topic: str, field: str = ""):
        got = me().broker.book.topic(topic[:400], field[:100])
        if not got:
            raise HTTPException(404, "Nothing has been said on this topic.")
        return got

    @api.get("/mqtt/discovery")
    def mqtt_discovery():
        kept, b = me().store.setting("broker"), me().broker
        return {**mqtt.discovery(b.book, kept["discovery"], b.topics == "#"), "prefix": kept["discovery"], "state": b.state}

    @api.post("/mqtt/publish")
    async def mqtt_publish(body: dict = Body(...)):
        writes()
        topic, payload, retain = word(body, "topic", 250, need=True), body.get("payload", ""), body.get("retain") is True
        if not mqtt.topic_ok(topic):
            raise HTTPException(400, "A message goes to one topic, without # or +.")
        if not isinstance(payload, str) or len(payload) > 20000:
            raise HTTPException(400, "The message is text of at most 20,000 characters.")
        says = f"Publish to {topic} on {me().broker.at}?\n" + (f"It says: {payload[:160]}{'...' if len(payload) > 160 else ''}" if payload else "It is empty" + (", which removes what the broker keeps there." if retain else "."))
        says += "\nThe broker keeps it and tells it to everyone who connects later." if retain and payload else ""
        ask = confirmed({"publish": topic, "payload": payload, "retain": retain}, body, says + "\nWhatever listens to this topic will act on it.")
        if ask:
            return ask
        await asyncio.to_thread(me().broker.publish, topic, payload, retain)
        me().store.wrote("", "MQTT", f"published to {topic}")
        return {"ok": True}

    # Labels ---------------------------------------------------------------------------------------------------------------------

    def label_settings() -> dict:
        s = me().store.setting("label")
        return {**s, "has_key": bool(s["server"] and me().vault.get("label", s["server"])), "ready": bool(s["server"] and s["printer"] and s["design"] and me().vault.get("label", s["server"]))}

    @api.get("/label")
    async def label_fields(key: str):
        t = thing(key)
        return {"fields": label.fields(t, me().house.title(t)), "names": [[k, n, m] for k, n, m in label.FIELDS], "settings": label_settings(), "writes": me().writes()}

    @api.post("/label/draw")
    async def label_draw(body: dict = Body(...)):
        return Response(label.svg(label.checked(body)), media_type="image/svg+xml", headers={"content-security-policy": "default-src 'none'; style-src 'unsafe-inline'"})

    @api.get("/label/settings")
    async def label_get():
        return label_settings()

    @api.post("/label/settings")
    async def label_set(body: dict = Body(...)):
        tool, s = me(), me().store.setting("label")
        if "server" in body:
            typed = word(body, "server", 200).strip()
            at = label.server(typed) if typed else ""
            if at != s["server"]:
                s = {**s, "server": at, "printer": "", "printer_name": "", "design": "", "design_name": ""}
            if not at:
                tool.vault.forget("label")
        if word(body, "key", 200).strip():
            if not s["server"]:
                raise HTTPException(400, "Type the label server's address first.")
            tool.vault.set("label", s["server"], word(body, "key", 200).strip(), "key")
        for part in ("printer", "design"):
            if part in body:
                s = {**s, part: word(body, part, 80), f"{part}_name": word(body, f"{part}_name", 80)}
        tool.store.set("label", s)
        return label_settings()

    @api.get("/label/choices")
    async def label_choices():
        s = me().store.setting("label")
        if not s["server"]:
            raise HTTPException(400, "Type the label server's address first.")
        return await me().printer.choices(s["server"])

    @api.post("/label/print")
    async def label_print(body: dict = Body(...)):
        writes()
        s, f = label_settings(), label.checked({k: body.get(k, "") for k, _, _ in label.FIELDS})
        if not s["ready"]:
            raise HTTPException(409, "Choose the label server, its printer and a design first.")
        return {"says": await me().printer.print(s["server"], s["printer"], s["design"], f)}

    # The rest -----------------------------------------------------------------------------------------------------------------------

    @api.get("/settings")
    async def settings_get():
        s = me().store
        return {"watch": s.setting("watch"), "releases": s.setting("releases"), "label": label_settings(), "network": me().door.network()}

    @api.post("/settings")
    async def settings_set(body: dict = Body(...)):
        s = me().store
        if "watch" in body:
            if body["watch"] not in (0, 5, 15, 60):
                raise HTTPException(400, "Choose how often from the list.")
            s.set("watch", body["watch"])
        if "releases" in body:
            s.set("releases", body["releases"] is True)
        me().house.changed()
        return {"ok": True}

    @api.get("/qr")
    async def code(text: str):
        if not 1 <= len(text) <= 200 or not text.isprintable():
            raise HTTPException(400, "That cannot be made into a code.")
        return Response(qr.svg(text), media_type="image/svg+xml", headers={"cache-control": "max-age=3600"})

    return api


def names(titles: list[str]) -> str:
    """Every name, always: nobody is asked about "7 devices"."""
    return titles[0] if len(titles) == 1 else ", ".join(titles[:-1]) + " and " + titles[-1] if titles else "nothing"


def digest(want: dict) -> str:
    import hashlib
    return hashlib.sha256(json.dumps(want, sort_keys=True).encode()).hexdigest()


def create_app(state_dir: Path | None = None, run: bool = True, tool: Tool | None = None) -> FastAPI:
    state_dir = state_dir or Path(os.environ.get("DEVICES_STATE_DIR", "state"))
    if tool is None:
        state_dir.mkdir(parents=True, exist_ok=True)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.tool, app.state.demo = tool or Tool(state_dir), None
        if run:
            app.state.tool.start()
        yield
        await app.state.tool.close()
        if app.state.demo:
            await app.state.demo.close()

    app = FastAPI(title="Smart Devices", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static/touch", StaticFiles(directory=web.TOUCH), name="touch")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    def demo() -> Tool:
        if app.state.demo is None:              # made when somebody first asks for it
            app.state.demo = Tool(None, pretend.house())
            app.state.demo.start()
        return app.state.demo

    @app.middleware("http")
    async def origin_guard(request: Request, call_next):
        if not web.same_origin(request.method, request.headers.get("origin"), request.headers.get("host")):
            return JSONResponse({"detail": "Refused: this request came from another site's page."}, status_code=403)
        return await call_next(request)

    for kind, status in ((Trouble, 502), (NoAnswer, 504), (Cannot, 400), (Refused, 409)):
        app.add_exception_handler(kind, lambda _r, err, status=status: JSONResponse({"detail": str(err)}, status_code=status))
    app.add_exception_handler(gate.WritesOff, lambda _r, err: JSONResponse({"detail": str(err)}, status_code=403))
    app.add_exception_handler(ValueError, lambda _r, err: JSONResponse({"detail": "That could not be used. Check what was typed."}, status_code=400))

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "version": __version__, "devices": len(app.state.tool.house.things)}

    @app.get("/favicon.ico")
    async def favicon():
        return Response((STATIC / "favicon.ico").read_bytes(), media_type="image/x-icon")

    @app.get("/")
    @app.get("/panel")
    async def panel(request: Request):
        text = web.page((STATIC / "panel.html").read_text(), request.cookies, theme, desk=request.url.path == "/").replace("__V__", __version__)
        return Response(text, media_type="text/html", headers={"cache-control": "no-store"})

    app.include_router(routes(lambda: app.state.tool), prefix="/api")
    app.include_router(routes(demo), prefix="/demo/api")
    return app


__all__ = ["create_app", "num"]
