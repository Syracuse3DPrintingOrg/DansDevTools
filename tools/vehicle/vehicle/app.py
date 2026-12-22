"""A scan tool for cars: is it healthy, live values, its control units, its bus, and a history of each car.

GET  /api/state                    what is plugged in, the connection and its steps, the car, the work going on
POST /api/connect, /disconnect, /agree, /leave, /stop
GET  /api/health, POST             the last check, or a new one
GET  /api/live?since=, POST        live values; asking for them is what keeps them coming
POST /api/record, GET /api/recordings[/<name>[/chart]], POST /api/recordings/delete
GET  /api/modules, POST            the control units and their codes
POST /api/clear                    {"op": "check"}, then {"op": "clear", "token"}: only with writes on
GET  /api/bus[/<id>], POST /api/bus, GET and POST /api/bus/find
GET  /api/dbc, /api/dbc/web, POST /api/dbc[/web|/upload]   names for the messages: from Files, from opendbc, from a computer
GET  /api/cars, POST /api/cars, GET /api/cars/<id>/snapshots, GET /api/snapshots/<id>, POST /api/snapshots
GET  /api/report/<id>?form=text|html&vin=1
GET  /api/code/<code>, POST /api/code
GET  /api/shop, POST /api/settings, GET /api/summary

/demo/api/... is the same on a car that is not there (demo.py).

Asking a car a question is reading, and needs the go-ahead given once on the
screen. Clearing codes changes the car, and needs the writes switch.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from benchkit import gate, web

from . import __version__, codes, dbc, demo, gear, health, obd, opendbc, report
from . import session as sessions
from . import traffic, uds
from . import uibroker_theme as theme
from . import vin as vins
from .session import Refused, Session
from .store import Store

STATIC = Path(__file__).parent / "static"
TOOL = "vehicle"
FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ ()-]{0,119}$")
RECORDING = re.compile(r"^[A-Za-z0-9-]{1,80}\.csv$")
CAN_ID = re.compile(r"^(?:[0-7][0-9A-F]{2}|[01][0-9A-F]{7})$")
log = logging.getLogger("vehicle")


class Files:
    """The device's own Files, which belong to the home screen. It lets anyone read them."""

    def _get(self, path: str, most: int) -> bytes:
        try:
            port = int(json.loads((gate.etc_dir() / "launcher.json").read_text())["port"])
        except (OSError, ValueError, KeyError, TypeError):
            port = 8700
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=8) as r:
                data = r.read(most + 1)
        except (urllib.error.URLError, OSError, ValueError):
            raise Refused("The device's Files could not be read. They belong to the home screen, which may not be on this device.") from None
        if len(data) > most:
            raise Refused("That file is too big (8 MB is the most).")
        return data

    def listing(self) -> list[dict]:
        try:
            rows = json.loads(self._get("/api/files", 4_000_000)).get("files", [])
        except ValueError:
            return []
        return [{"name": f["name"], "size": f.get("size", 0), "time": f.get("time", 0)} for f in rows if isinstance(f.get("name"), str) and f["name"].lower().endswith(".dbc")][:200]

    def read(self, name: str) -> bytes:
        return self._get(f"/api/files/{quote(name)}", dbc.MOST_BYTES)

    web = opendbc.Shelf()


class Tool:
    """Everything behind one set of pages: the real one, or the demo's."""

    def __init__(self, folder: Path, adapter, files) -> None:
        self.folder, self.gear, self.files = folder, adapter, files
        self.store = Store(folder / "vehicle.db")
        self.session = Session(adapter, self.store, folder)
        self.confirms = gate.Confirmations(ttl=180)
        self.lock = threading.Lock()
        self.cache: tuple[str, dict] = ("", {})
        self.found: tuple[float, list] = (0.0, [])

    def close(self) -> None:
        self.session.disconnect()
        self.store.close()

    def writes(self) -> bool:
        return self.gear.demo or gate.writes_state(TOOL)["on"]

    def adapters(self) -> list[dict]:
        if time.monotonic() - self.found[0] > 2.5:
            self.found = (time.monotonic(), self.gear.found())
        return self.found[1]

    def database(self) -> dict | None:
        name = self.store.get("dbc")
        if not name:
            return None
        with self.lock:
            if self.cache[0] != name:
                try:
                    self.cache = (name, dbc.parse((self.folder / "database.dbc").read_text("utf-8", "replace")))
                except (OSError, dbc.DbcError):
                    self.cache = (name, {})
            return self.cache[1]

    def car(self, ident: int | None) -> dict | None:
        c = self.store.car(ident) if ident else None
        if c:
            c["masked"] = vins.mask(c["vin"])
            c["decoded"] = {k: v for k, v in (vins.decode(c["vin"]) if c["vin"] else {}).items() if k in ("valid", "make", "year", "plant", "plant_code", "land", "says")}
            c["has_vin"] = bool(c.pop("vin"))
        return c

    def state(self) -> dict:
        s = self.session
        s.seen = s.clock()
        return {"version": __version__, "demo": self.gear.demo, "writes": self.writes(), "us": self.store.get("us"), "agreed": self.store.get("agreed"), "found": self.adapters(), "state": s.state, "steps": s.steps, "problem": s.problem,
                "adapter": s.adapter, "link": s.link_says, "shared": s.shared, "car": self.car(s.vehicle), "who": s.state == "connected" and not s.vehicle, "moving": s.moving(), "job": s.job,
                "units": len(s.car.units) if s.car else 0, "checked": s.scan["t"] if s.scan else 0, "faults": len([c for c in s.scan["codes"] if c["kinds"] != ["permanent"]]) if s.scan else 0,
                "tone": s.scan["verdict"]["tone"] if s.scan else "", "looked": s.modules["t"] if s.modules else 0, "recording": s.recorder.rows if s.recorder else None, "recorded": s.recorded, "dbc": self.store.get("dbc")}

    def summary(self) -> dict:
        s = self.session
        if s.state in ("connecting", "agree"):
            return {"text": "Connecting", "tone": "", "badge": "", "alerts": []}
        if s.state not in ("connected", "limited"):
            sure = [a for a in self.adapters() if a["sure"]]
            return {"text": "Adapter plugged in" if sure else "No adapter", "tone": "", "badge": "", "alerts": []}
        c = self.store.car(s.vehicle) if s.vehicle else None
        name, scan = c["name"] if c else "Car", s.scan
        if not scan:
            return {"text": f"{name}, connected", "tone": "", "badge": "", "alerts": []}
        rows = [x for x in scan["codes"] if x["kinds"] != ["permanent"]]
        stop = [x for x in rows if x["urgency"] == "stop"]
        return {"text": f"{name}, {len(rows)} code{'s' * (len(rows) != 1)}" if rows else f"{name}, no codes", "tone": scan["verdict"]["tone"], "badge": str(len(rows)) if rows else "",
                "alerts": [{"id": f"{x['code']}-{s.vehicle or 0}", "title": f"{name}: stop now", "text": x["says"][:200], "tone": "bad"} for x in stop]}


# Checks at the door --------------------------------------------------------------------------------

def text(body: dict, key: str, most: int, need: bool = False, lines: bool = False) -> str:
    v = body.get(key, "")
    if not isinstance(v, str):
        raise HTTPException(400, f"{key} must be text.")
    v = v.strip() if lines else " ".join(v.split())
    if len(v) > most:
        raise HTTPException(400, f"That is too long. The most is {most} characters.")
    if need and not v:
        raise HTTPException(400, "Fill this in first.")
    return v


def whole(body: dict, key: str, low: int, high: int, default: int | None = None) -> int:
    v = body.get(key, default)
    if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
        raise HTTPException(400, f"{key} is a whole number from {low} to {high}.")
    return v


def pids(body: dict, key: str = "keys") -> list[str]:
    v = body.get(key, [])
    if not isinstance(v, list) or len(v) > 200 or not all(isinstance(k, str) and k in obd.PIDS for k in v):
        raise HTTPException(400, "Choose values from the list.")
    return list(dict.fromkeys(v))


def routes(get) -> APIRouter:
    api = APIRouter()

    # The connection ----------------------------------------------------------------------------

    @api.get("/state")
    def state():
        return get().state()

    @api.get("/shop")
    def shop():
        return {"items": gear.SHOP, "as_of": gear.PRICES_AS_OF}

    @api.post("/connect")
    def connect(body: dict = Body(...)):
        get().session.connect(text(body, "id", 40, True))
        return get().state()

    @api.post("/disconnect")
    def disconnect():
        get().session.disconnect()
        get().session.reset()
        return get().state()

    @api.post("/agree")
    def agree():
        get().session.agree()
        return {"ok": True}

    @api.post("/leave")
    def leave():
        # The page says so itself as it goes. It may arrive after the page is gone, so nothing waits for the answer.
        get().session.leave()
        return {"ok": True}

    @api.post("/stop")
    def stop():
        get().session.cancel = True
        return {"ok": True}

    # Health --------------------------------------------------------------------------------------

    def explained(t: Tool, scan: dict | None) -> dict:
        s = t.session
        if not scan:
            return {"scan": None}
        us = t.store.get("us")
        out = {k: scan[k] for k in ("t", "codes", "readiness", "verdict", "monitors")}
        out["frames"] = [{"code": f["code"], "says": health.frame_words(f, us), "rows": [[obd.PIDS[k].name, obd.show(k, v, us)] for k, v in f["values"].items()]} for f in scan["frames"]]
        out["about"] = [[obd.PIDS[k].name, obd.show(k, scan["values"][k], us)] for k in ("21", "4D", "31", "30", "4E", "A6", "42", "05") if k in scan["values"]]
        out["notes"] = t.store.notes(s.vehicle) if s.vehicle else {}
        names = {u.key: uds.unit_name(u.key, s.make()) for u in (s.car.units if s.car else [])}
        out["codes"] = [{**c, "units": [names.get(u, uds.unit_name(u, s.make())) for u in c["units"]]} for c in scan["codes"]]
        before = t.store.before(s.vehicle, scan["t"] - 3600) if s.vehicle else None
        out["change"] = report.compare({**scan, "software": []}, before, us) if before else None
        return {"scan": out}

    @api.get("/health")
    def health_():
        return explained(get(), get().session.scan)

    @api.post("/health")
    def scan():
        t = get()
        return explained(t, t.session.post(t.session._scan, "Checking"))

    @api.get("/tests")
    def tests():
        """The results of the car's own tests, with how close each came to failing."""
        t = get()
        rows = t.session.post(lambda: t.session._need().tests(), "Reading the results of the self-tests", timeout=90)
        out: dict[tuple, dict] = {}
        for r in rows:
            if 0xA1 <= r["mid"] <= 0xAD or not r["ran"]:
                continue
            span = r["max"] - r["min"]
            # How far it is from the nearer limit, of the whole way there is. A limit at the end of the scale is none.
            edges = [e for e, real in ((r["value"] - r["min"], r["min"] not in (0, -32768)), (r["max"] - r["value"], r["max"] not in (0xFFFF, 32767))) if real]
            margin = max(0, min(100, round(100 * min(edges) / span))) if edges and span > 0 else None
            key = (r["mid"], r["unit"])
            one = out.setdefault(key, {"name": obd.mid_name(r["mid"]), "pass": True, "margin": None, "tests": 0})
            one["tests"] += 1
            one["pass"] &= r["pass"]
            if margin is not None:
                one["margin"] = margin if one["margin"] is None else min(one["margin"], margin)
        return {"rows": sorted(out.values(), key=lambda r: (r["pass"], r["margin"] if r["margin"] is not None else 999))}

    @api.post("/clear")
    def clear(body: dict = Body(...)):
        t = get()
        op = text(body, "op", 10, True)
        if not t.gear.demo:
            gate.require_writes(TOOL)
        action = {"clear": t.session.vehicle, "at": id(t.session.car)}
        if op == "check":
            return {**t.session.clear_check(), "token": t.confirms.issue(action)}
        if op != "clear":
            raise HTTPException(400, "Unknown action.")
        if not t.confirms.redeem(text(body, "token", 80), action):
            raise Refused("That took longer than three minutes. Look at the list again, then clear.")
        got = t.session.clear(body.get("standing") is True)
        return {**{k: got[k] for k in ("says", "tone", "left")}, **explained(t, got["scan"])}

    @api.post("/engine")
    def engine(body: dict = Body(...)):
        """The demo has no key to turn, so its page has a button for it."""
        t = get()
        if not t.gear.demo:
            raise HTTPException(404, "Only the demo's engine is switched from here.")
        t.gear.car.rpm = 720.0 if body.get("on") is True else 0.0
        return {"ok": True}

    # Live -----------------------------------------------------------------------------------------

    @api.get("/live/keys")
    def live_keys():
        t = get()
        car, us = t.session._need(), t.store.get("us")
        out = []
        for k in car.keys():
            p = obd.PIDS[k]
            unit, digits = obd.unit(k, us)
            out.append({"key": k, "name": p.name, "unit": unit, "digits": digits, "group": p.group, "about": p.about, "slow": p.slow})
        misfires = not getattr(car.asker, "legacy", False) and not car.modern
        views = [{"id": k, **{x: v[x] for x in ("title", "icon", "normal", "about")}, "keys": [x for x in v["keys"] if x in car.keys()]} for k, v in health.VIEWS.items()]
        return {"keys": out, "groups": obd.GROUPS, "views": views, "tiles": [k for k in t.store.get("tiles") if k in car.keys()], "misfires": misfires}

    @api.post("/live")
    def live(body: dict = Body(...)):
        s = get().session
        if body.get("on") is False:
            s.live_until = 0.0
            if s.recorder:
                s.stop_recording()
            return {"recorded": s.recorded}
        s.want_misfires = body.get("misfires") is True
        s.watch(pids(body))
        return {"ok": True}

    @api.get("/live")
    def live_rows(since: int = 0, view: str = ""):
        t = get()
        s, us = t.session, t.store.get("us")
        if s.clock() < s.live_until:
            s.live_until = s.clock() + sessions.LEASE          # somebody is looking
        with s.lock:
            rows = [r for r in s.rows if r[0] > since][-400:]
        live = {k: s.latest[k] for k in s.live_keys if k in s.latest and s.clock() - s.latest_at[k] < 40}
        flags = {k: list(f) for k, v in live.items() if (f := health.flag(k, v, s.latest))[0]}
        out = {"rows": [[n, ts, {k: v if isinstance(v, str) else round(obd.convert(k, v, us), 3) for k, v in d.items()}] for n, ts, d in rows], "last": rows[-1][0] if rows else since,
               "now": {k: obd.show(k, v, us) for k, v in live.items()}, "flags": flags, "running": s.clock() < s.live_until, "state": s.state, "recording": s.recorder.rows if s.recorder else None}
        if view in health.VIEWS:
            out["tone"], out["says"] = health.view_says(view, s.latest if live or view == "misfires" else {}, us, s.counts)
        if view == "misfires":
            out["counts"] = [{"cylinder": c, **r} for c, r in sorted(s.counts.items()) if c]
        return out

    @api.post("/tiles")
    def tiles(body: dict = Body(...)):
        get().store.set("tiles", pids(body))
        return {"ok": True}

    @api.post("/record")
    def record(body: dict = Body(...)):
        s = get().session
        if body.get("on") is True:
            s.record(pids(body))
            return {"recording": True}
        return {"recorded": s.stop_recording()}

    @api.get("/recordings")
    def recordings():
        folder = get().folder / "recordings"
        rows = [{"name": p.name, "size": p.stat().st_size, "time": p.stat().st_mtime} for p in folder.glob("*.csv") if RECORDING.match(p.name)] if folder.is_dir() else []
        return {"items": sorted(rows, key=lambda r: -r["time"])[:60]}

    def recorded(name: str) -> Path:
        p = get().folder / "recordings" / name
        if not RECORDING.match(name) or not p.is_file():
            raise HTTPException(404, "That recording is not here any more.")
        return p

    @api.get("/recordings/{name}")
    def recording(name: str):
        return FileResponse(recorded(name), media_type="text/csv", filename=name)

    @api.get("/recordings/{name}/chart")
    def recording_chart(name: str):
        return sessions.read_csv(recorded(name))

    @api.post("/recordings/delete")
    def recording_delete(body: dict = Body(...)):
        recorded(text(body, "name", 90, True)).unlink(missing_ok=True)
        return {"ok": True}

    # Control units --------------------------------------------------------------------------------

    @api.get("/modules")
    def modules():
        return {"found": get().session.modules}

    @api.post("/modules")
    def look(body: dict = Body(...)):
        return {"found": get().session.look(body.get("deep") is True)}

    # The bus ---------------------------------------------------------------------------------------

    def ear(t: Tool) -> traffic.Traffic | None:
        return t.session.traffic if t.session.traffic and t.session.traffic.alive() else None

    @api.post("/bus")
    def bus(body: dict = Body(...)):
        t = get()
        s = t.session
        if body.get("on") is False:
            if s.traffic:
                s.traffic.stop()
                s.traffic = None
            return {"ok": True}
        if s.state not in ("connected", "limited"):
            raise Refused("Connect to a car first.")
        if s.wire is None:
            raise Refused("An ELM327 plug cannot keep up with a whole bus. This page needs the CAN adapter.")
        if not ear(t):
            s.traffic = traffic.Traffic(s.wire.port())
        return {"ok": True}

    @api.get("/bus")
    def bus_rows():
        t = get()
        e = ear(t)
        return {"on": bool(e), "wire": t.session.wire is not None, "dbc": t.store.get("dbc"), "why": t.session.traffic.error if t.session.traffic and not e else "", **(e.view(t.database()) if e else {"rows": []})}

    @api.get("/bus/find")
    def find_state():
        t = get()
        e = ear(t)
        if not e or not e.finder:
            return {"phase": ""}
        e.wanted = e.clock()
        with e.lock:
            return e.finder.view(e.clock(), t.database())

    @api.post("/bus/find")
    def find(body: dict = Body(...)):
        t = get()
        e = ear(t)
        if not e:
            raise Refused("The bus page has to be listening first.")
        op = text(body, "op", 10, True)
        with e.lock:
            if op == "start":
                times = whole(body, "times", 2, 10, 5)
                e.finder = traffic.Finder(times, e.clock())
                if t.gear.demo:
                    t.gear.car.press(times, traffic.Finder.SETTLE + 1.2)       # the demo's car has somebody at the pedal
            elif op == "done" and e.finder:
                e.finder.finish(e.clock())
            elif op == "close":
                e.finder = None
        return {"ok": True}

    @api.get("/bus/{ident}")
    def bus_one(ident: str):
        t = get()
        e = ear(t)
        if not CAN_ID.match(ident):
            raise HTTPException(400, "That is not an identifier.")
        got = e.one((int(ident, 16), len(ident) == 8), t.database()) if e else None
        if not got:
            raise HTTPException(404, "That identifier has not been heard.")
        return got

    @api.get("/dbc")
    def dbc_files():
        t = get()
        return {"files": t.files.listing(), "now": t.store.get("dbc")}

    def use(t: Tool, name: str, data: bytes) -> dict:
        try:
            text_ = data.decode("utf-8", "replace")
            got = dbc.parse(text_)
        except dbc.DbcError as err:
            raise Refused(str(err)) from None
        (t.folder / "database.dbc").write_text(text_, "utf-8")
        t.cache = (name, got)
        t.store.set("dbc", name)
        e = ear(t)
        return {"ok": True, "messages": len(got), "known": len(e.heard() & set(got)) if e else 0, "heard": len(e.heard()) if e else 0}

    @api.post("/dbc")
    def dbc_use(body: dict = Body(...)):
        t = get()
        name = text(body, "name", 120)
        if not name:
            t.store.set("dbc", "")
            (t.folder / "database.dbc").unlink(missing_ok=True)
            t.cache = ("", {})
            return {"ok": True}
        if not FILE.match(name):
            raise HTTPException(400, "That is not a file name.")
        return use(t, name, t.files.read(name))

    @api.get("/dbc/web")
    def dbc_web():
        try:
            return {"files": get().files.web.listing()}
        except ValueError as err:
            raise Refused(str(err)) from None

    @api.post("/dbc/web")
    def dbc_from_web(body: dict = Body(...)):
        t, name = get(), text(body, "name", 100, True)
        try:
            data = t.files.web.read(name)
        except ValueError as err:
            raise Refused(str(err)) from None
        return use(t, name, data)

    @api.post("/dbc/upload")
    async def dbc_upload(request: Request, name: str):
        data = bytearray()
        async for part in request.stream():
            data += part
            if len(data) > dbc.MOST_BYTES:
                raise HTTPException(413, "That file is too big (8 MB is the most).")
        clean = re.sub(r"[^A-Za-z0-9._ ()-]+", "-", name.replace("\\", "/").rsplit("/", 1)[-1]).strip(" .-")[:100] or "database.dbc"
        return await run_in_threadpool(use, get(), clean, bytes(data))

    # Cars and their history ---------------------------------------------------------------------------

    @api.get("/cars")
    def cars():
        t = get()
        out = []
        for c in t.store.cars():
            out.append({"id": c["id"], "name": c["name"], "make": c["make"], "year": c["year"], "masked": vins.mask(c["vin"]), "seen": c["seen"], "snapshots": c["snapshots"], "here": c["id"] == t.session.vehicle})
        return {"cars": out}

    def the_car(t: Tool, body: dict) -> dict:
        c = t.store.car(whole(body, "id", 1, 2**31))
        if not c:
            raise HTTPException(404, "That car is not kept here any more.")
        return c

    @api.post("/cars")
    def car_act(body: dict = Body(...)):
        t, op = get(), text(body, "op", 10, True)
        s = t.session
        if op == "new":
            if s.state != "connected" or s.vehicle:
                raise Refused("Connect to a car that gives no VIN first.")
            s.vehicle = t.store.meet("", text(body, "name", 60, True), "", None)
            return {"ok": True}
        c = the_car(t, body)
        if op == "this":
            if s.state != "connected" or s.vehicle or c["vin"]:
                raise Refused("This car says itself which one it is.")
            s.vehicle = c["id"]
        elif op == "name":
            t.store.edit(c["id"], name=text(body, "name", 60, True))
        elif op == "vin":
            return {"vin": c["vin"]}         # to look at, on this screen. It is written nowhere on the way
        elif op == "lookup":
            if not c["vin"]:
                raise Refused("This car gave no VIN to look up.")
            try:
                facts = t.gear.lookup(c["vin"]) if t.gear.demo else vins.online(c["vin"])
            except ValueError as err:
                raise Refused(str(err)) from None
            t.store.edit(c["id"], facts=facts)
            if facts["model"] and c["name"] == " ".join(str(x) for x in (c["year"], c["make"]) if x):
                t.store.edit(c["id"], name=f"{c['name']} {facts['model']}"[:60])
        elif op == "forget":
            if c["id"] == s.vehicle:
                raise Refused("This car is connected now. Disconnect first.")
            t.store.forget(c["id"])
        else:
            raise HTTPException(400, "Unknown action.")
        return {"ok": True, "car": t.car(c["id"])}

    @api.get("/cars/{ident}")
    def one_car(ident: int):
        c = get().car(ident)
        if not c:
            raise HTTPException(404, "That car is not kept here any more.")
        return {**c, "items": get().store.snapshots(ident)}

    @api.get("/snapshots/{ident}")
    def snapshot(ident: int, against: int = 0):
        t = get()
        snap = t.store.one(ident)
        if not snap:
            raise HTTPException(404, "That snapshot is not kept any more.")
        us = t.store.get("us")
        other = t.store.one(against) if against else t.store.before(snap["car"], snap["t"])
        if other and (other["car"] != snap["car"] or other["id"] == ident):
            raise HTTPException(400, "Compare two snapshots of the same car.")
        if other and other["t"] > snap["t"]:
            snap, other = other, snap
        c = t.store.car(snap["car"])
        for u in (snap["modules"] or {}).get("units", []):
            u.pop("slow", None)
        return {"id": snap["id"], "t": snap["t"], "why": snap["why"], "note": snap["note"], "car": {"id": c["id"], "name": c["name"]}, "verdict": snap["verdict"], "codes": snap["codes"], "readiness": snap["readiness"],
                "values": [[obd.PIDS[k].name, obd.show(k, v, us)] for k, v in snap["values"].items() if k in obd.PIDS], "modules": snap["modules"], "change": report.compare(snap, other, us) if other else None,
                "frames": [{"code": f["code"], "says": health.frame_words(f, us)} for f in snap["frames"]]}

    @api.post("/snapshots")
    def snapshot_act(body: dict = Body(...)):
        t, op = get(), text(body, "op", 10, True)
        if op == "take":
            return {"id": t.session.snapshot("Taken by hand")}
        ident = whole(body, "id", 1, 2**31)
        if not t.store.one(ident):
            raise HTTPException(404, "That snapshot is not kept any more.")
        if op == "note":
            t.store.remark(ident, text(body, "note", 500, lines=True))
        elif op == "delete":
            t.store.drop(ident)
        else:
            raise HTTPException(400, "Unknown action.")
        return {"ok": True}

    @api.get("/report/{ident}")
    def make_report(ident: int, form: str = "text", vin: int = 0):
        t = get()
        snap = t.store.one(ident)
        if not snap:
            raise HTTPException(404, "That snapshot is not kept any more.")
        c, us = t.store.car(snap["car"]), t.store.get("us")
        before = t.store.before(snap["car"], snap["t"])
        change = report.compare(snap, before, us) if before else None
        make = report.as_html if form == "html" else report.as_text
        out = make(snap, c, change, us, bool(vin))
        return HTMLResponse(out, headers={"content-security-policy": "default-src 'none'; style-src 'unsafe-inline'"}) if form == "html" else PlainTextResponse(out)

    # Codes, settings ------------------------------------------------------------------------------------

    @api.get("/code/{code}")
    def one_code(code: str):
        t = get()
        m = re.fullmatch(r"([PCBU][0-3][0-9A-F]{3})(?:-?([0-9A-F]{2}))?", code.strip().upper())
        if not m:
            raise HTTPException(400, "A code is a letter and four digits, such as P0420.")
        return {**codes.explain(m[1], int(m[2], 16) if m[2] else None, t.session.make()), "note": t.store.notes(t.session.vehicle).get(m[1], "") if t.session.vehicle else ""}

    @api.post("/code")
    def code_note(body: dict = Body(...)):
        t, code = get(), text(body, "code", 5, True).upper()
        if not codes.CODE.match(code):
            raise HTTPException(400, "A code is a letter and four digits, such as P0420.")
        car = whole(body, "car", 0, 2**31, 0) or t.session.vehicle
        if not car or not t.store.car(car):
            raise Refused("Connect to the car first, so that the note stays with it.")
        t.store.note(car, code, text(body, "note", 300))
        return {"ok": True}

    @api.post("/settings")
    def settings(body: dict = Body(...)):
        t = get()
        if not isinstance(body.get("us"), bool):
            raise HTTPException(400, "us is true or false.")
        t.store.set("us", body["us"])
        with t.session.lock:
            t.session.rows.clear()         # a chart cannot hold both
        return {"ok": True}

    return api


class OnDemand:
    """The demo's routes, made at its first request: they take as much memory as the real ones."""

    def __init__(self, make) -> None:
        self.make, self.app = make, None

    async def __call__(self, scope, receive, send) -> None:
        if self.app is None:
            self.app = self.make()
        await self.app(scope, receive, send)


def create_app(state_dir: Path | None = None, link=None, adapter=None, files=None) -> FastAPI:
    state_dir = state_dir or Path(os.environ.get("VEHICLE_STATE_DIR", "state"))
    state_dir.mkdir(parents=True, exist_ok=True)
    real = Tool(state_dir, adapter or gear.Gear(link), files or Files())
    shown: dict = {"tool": None, "folder": None, "at": 0.0}
    making = threading.Lock()

    def the_demo() -> Tool:
        """Made when somebody first looks, and put away when nobody has for ten minutes."""
        with making:
            shown["at"] = time.monotonic()
            if shown["tool"] is None:
                shown["folder"] = Path(tempfile.mkdtemp(prefix="vehicle-demo-"))
                shown["tool"] = Tool(shown["folder"], demo.DemoGear(), demo.Files())
                demo.history(shown["tool"].store)
            return shown["tool"]

    def put_away(idle: float) -> None:
        with making:
            t = shown["tool"]
            if t and time.monotonic() - shown["at"] > idle:
                shown["tool"] = None
                t.close()
                shutil.rmtree(shown["folder"], ignore_errors=True)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        done = threading.Event()

        def tidy() -> None:
            while not done.wait(60):
                put_away(600)
        threading.Thread(target=tidy, name="tidy", daemon=True).start()
        yield
        done.set()
        put_away(-1)
        real.close()

    def answers(app: FastAPI, get) -> FastAPI:
        """The routes on an app, and what a refusal looks like."""
        app.include_router(routes(get), prefix="/api")

        @app.exception_handler(Refused)
        async def refused(request: Request, err: Refused):
            return JSONResponse({"detail": str(err)}, status_code=409)

        @app.exception_handler(gate.WritesOff)
        async def writes_off(request: Request, err: gate.WritesOff):
            return JSONResponse({"detail": "Clearing is off for this tool on this device. Writes are turned on from the DDT console, with Allow Writes."}, status_code=403)

        @app.exception_handler(OSError)
        async def trouble(request: Request, err: OSError):
            log.warning("%s: %s", request.url.path, err.__class__.__name__)
            return JSONResponse({"detail": str(err) if err.errno is None else "This device could not do that. Its storage may be full."}, status_code=409)
        return app

    app = FastAPI(title="Vehicle", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.tool, app.state.demo = real, the_demo
    app.mount("/static/touch", StaticFiles(directory=web.TOUCH), name="touch")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    app.mount("/demo", OnDemand(lambda: answers(FastAPI(docs_url=None, redoc_url=None, openapi_url=None), the_demo)))
    answers(app, lambda: real)

    @app.middleware("http")
    async def origin_guard(request: Request, call_next):
        if not web.same_origin(request.method, request.headers.get("origin"), request.headers.get("host")):
            return JSONResponse({"detail": "Refused: this request came from another site's page."}, status_code=403)
        return await call_next(request)

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "version": __version__, "state": real.session.state}

    @app.get("/favicon.ico")
    async def favicon():
        return Response((STATIC / "favicon.ico").read_bytes(), media_type="image/x-icon")

    @app.get("/")
    @app.get("/panel")
    async def panel(request: Request):
        page = web.page((STATIC / "panel.html").read_text(), request.cookies, theme, desk=request.url.path == "/").replace("__V__", __version__)
        return Response(page, media_type="text/html", headers={"cache-control": "no-store"})

    @app.get("/api/summary")
    def summary():
        return real.summary()

    return app
