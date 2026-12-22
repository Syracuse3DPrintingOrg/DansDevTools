"""USB and Drives: the page and its API. Nothing here opens a drive: root/helper.py does, when it agrees.

Reading, always:

GET  /api/state                sockets, drives, work going on, the download, the writes switch
GET  /api/summary              the line on the launcher's tile, and notifications
GET  /api/device?path=         everything a USB device says about itself
GET  /api/job/<id>             one piece of work, with its curves
GET  /api/images, /api/lists   images kept here and in the device's Files; what can be downloaded
GET  /api/log, /api/work       what came and went; what was done (.csv too)
GET  /api/places               time zones, countries, and what was last used for a first start
POST /api/drive/<what>         room, dir, health, leave, eject: they change nothing on a drive
GET  /api/drive/file           one file on a drive
POST /api/lists/refresh, /api/download, /api/images/..., /api/sockets, /api/clear   this device's own things

Only with writes on:

POST /api/plan                 {"kind", "drive", "options"}: what it will do, and a token for exactly that
POST /api/run                  the same with the token: starts it

/demo/api/... is the same on made-up drives (demo.py): nothing there reaches a real one.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
import zoneinfo
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Body, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from benchkit import gate, web

from . import __version__, firstboot, names, sockets
from . import uibroker_theme as theme
from .bench import Bench, device_zone
from .link import Down, Link, Refused
from .lists import AGENT, ListError
from .root import imaging
from .shelf import ShelfError
from .verdicts import health

STATIC = Path(__file__).parent / "static"
KINDS = ("quick", "full", "check", "speed", "erase", "write", "backup", "clone", "put")
GITHUB = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
log = logging.getLogger("usb")


def files() -> list[dict]:
    """What is in the device's own Files. The launcher lets anyone read them."""
    try:
        port = int(json.loads((gate.etc_dir() / "launcher.json").read_text())["port"])
    except (OSError, ValueError, KeyError, TypeError):
        port = 8700
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/files", timeout=5) as r:
            rows = json.loads(r.read(4_000_000)).get("files", [])
    except (urllib.error.URLError, OSError, ValueError, AttributeError):
        return []
    return [{"name": f["name"], "size": f["size"], "time": f.get("time", 0)} for f in rows if isinstance(f, dict) and isinstance(f.get("name"), str) and isinstance(f.get("size"), int)][:2000]


def countries() -> list[list[str]]:
    """[code, name], from the time zone database that is on every Linux."""
    try:
        rows = [line.split("\t") for line in Path("/usr/share/zoneinfo/iso3166.tab").read_text().splitlines() if line and line[0] != "#"]
    except OSError:
        rows = [["US", "United States"], ["GB", "Britain (UK)"], ["DE", "Germany"], ["CA", "Canada"], ["AU", "Australia"]]
    return sorted((r[:2] for r in rows if len(r) > 1), key=lambda r: r[1])


def word(body: dict, key: str, most: int = 200) -> str:
    v = body.get(key, "")
    if not isinstance(v, str) or len(v) > most:
        raise HTTPException(400, "That was not understood. Load the page again.")
    return v


def routes(get, own_files=files, ask_github=None) -> APIRouter:
    api = APIRouter()

    def options_of(body: dict) -> tuple[str, dict, dict]:
        kind, options = word(body, "kind", 12), body.get("options") or {}
        if kind not in KINDS or not isinstance(options, dict):
            raise HTTPException(400, "Unknown kind of work.")
        if kind == "clone":
            options["onto"] = pick_of(options.get("onto"))
        if options.get("to") is not None:
            options["to"] = pick_of(options["to"])
        return kind, body.get("drive"), options

    def pick_of(d):
        from .bench import pick
        return pick(d)

    def complete(bench: Bench, options: dict) -> tuple[str, dict]:
        """(the form the image takes them in, the first-start settings) with the passwords of the last card, if those are to be used again."""
        s = options["settings"]
        if not isinstance(s, dict):
            raise firstboot.BadSetting("The settings are not right.")
        if s.get("use_kept") is True:
            same, who = s.get("ssid") == bench.secret.get("ssid"), s.get("user") and s.get("user") == bench.secret.get("user")
            s = {**s, "hash": bench.secret.get("hash", "") if who and not s.get("password") else "", "wifi": s.get("wifi") or (bench.secret.get("wifi", "") if same else "")}
        else:
            s = {**s, "hash": ""}
        return s.get("form") if isinstance(s.get("form"), str) else "", firstboot.check(s)

    def settled(bench: Bench, options: dict) -> dict:
        """First-start settings turned into the files the image takes. Passwords go no further than this."""
        if not options.get("settings"):
            return options
        form, good = complete(bench, options)
        if good["password"]:
            good["hash"], good["password"] = firstboot.crypt(good["password"]), ""
        made = firstboot.files(good, form)
        bench.store.set("firstboot", {k: good[k] for k in ("host", "user", "ssh", "ssid", "hidden", "country", "zone", "keyboard")} | {"keys": "\n".join(good["keys"])})
        bench.secret = {"user": good["user"], "hash": good["hash"], "wifi": good["wifi"], "ssid": good["ssid"]}
        return {**options, "settings": made}

    @api.get("/state")
    def state():
        return {"version": __version__, **get().state()}

    @api.get("/device")
    def device(path: str):
        return get().device(path)

    @api.get("/job/{ident}")
    def job(ident: str):
        return get().full(ident)

    @api.post("/job/{ident}/stop")
    def stop(ident: str):
        get().link.ask("stop", id=ident)
        return {"ok": True}

    # Work ------------------------------------------------------------------------------------------------

    @api.post("/plan")
    def plan(body: dict = Body(...)):
        kind, drive, options = options_of(body)
        if options.get("settings"):
            form, good = complete(get(), options)
            firstboot.files({**good, "password": ""}, form)       # says what is wrong before the hold, not after
        return get().plan(kind, drive, options)

    @api.post("/run")
    def run(body: dict = Body(...)):
        bench = get()
        kind, drive, options = options_of(body)
        if not bench.sure.redeem(word(body, "token"), bench._action(kind, drive, options)):
            raise Refused("That took too long, or something was changed in between. Look at it again and start it once more.")
        options = settled(bench, options)
        source = options.get("source")
        if kind == "write" and isinstance(source, dict) and source.get("in") == "list":
            d = bench.fetch(bench.lists.find(word(source, "id", 20)), {"drive": drive, "options": options})
            return {"download": d.id}
        return {"job": bench.start(kind, drive, options)}

    # Drives ------------------------------------------------------------------------------------------------

    @api.post("/drive/{what}")
    def drive(what: str, body: dict = Body(...)):
        bench = get()
        if what not in ("room", "dir", "health", "leave", "eject"):
            raise HTTPException(404, "Unknown action.")
        d = pick_of(body.get("drive"))
        if what == "dir":
            got = bench.link.ask("dir", drive=d, number=body.get("number", 0), path=body.get("path", []))
            return {**{k: got[k] for k in ("rows", "free", "size", "more")}}
        if what == "health":
            return health(bench.link.ask("health", drive=d)["smart"])
        got = bench.link.ask(what, drive=d, timeout=180)
        if what == "eject":
            bench.wake.set()
        if what == "room":
            return {**{k: got[k] for k in ("size", "end", "guess", "is", "says")}, "free": bench.shelf.free()}
        return {"ok": True}

    @api.get("/drive/file")
    def file(drive: str, number: int, path: str):
        try:
            d, steps = json.loads(drive[:2000]), json.loads(path[:20_000])
        except ValueError:
            raise HTTPException(400, "That file cannot be found.") from None
        got = get().link.ask("open", drive=pick_of(d), number=number, path=steps)

        def parts():
            with os.fdopen(got["fd"], "rb") as f:
                while part := f.read(1 << 18):
                    yield part
        # Whatever is on somebody's stick is handed over, never shown as a page of this one.
        return StreamingResponse(parts(), media_type="application/octet-stream", headers={"content-length": str(got["size"]), "x-content-type-options": "nosniff", "cache-control": "no-store",
                                                                                          "content-security-policy": "default-src 'none'; sandbox", "content-disposition": f"attachment; filename*=UTF-8''{quote(str(steps[-1])[:200])}"})

    # Images ---------------------------------------------------------------------------------------------------

    @api.get("/images")
    def images():
        shelf = get().shelf
        rows = [{**i, "init": i["init"] or firstboot.guess(i["name"])} for i in shelf.items()]
        saved = [{"name": f["name"], "packed": f["size"], "time": f["time"], "init": firstboot.guess(f["name"])} for f in own_files() if imaging.kind(f["name"])]
        return {"items": rows, "files": saved, "free": shelf.free()}

    @api.post("/image")
    def image(body: dict = Body(...)):
        """What an image is, before it is chosen: how big it unpacks to, and what is in it."""
        source = body.get("source")
        if isinstance(source, dict) and source.get("in") == "drive":
            source = {**source, "drive": pick_of(source.get("drive"))}
        got = get().link.ask("image", source=source)
        return {k: got[k] for k in ("kind", "size", "packed", "is", "says")}

    @api.get("/files")
    def saved_files():
        return {"files": own_files()}

    @api.get("/lists")
    def lists():
        bench = get()
        bench.lists.refresh()
        have = {i["name"] for i in bench.shelf.items()}
        got = bench.lists.view()
        return {**got, "items": [{**{k: r[k] for k in ("id", "name", "text", "group", "packed", "size", "date", "init", "boards")}, "first": r.get("first", False), "file": f if (f := urllib.parse.unquote(r["url"].rsplit("/", 1)[-1])) in have else ""} for r in got["items"]]}

    @api.post("/lists/refresh")
    def refresh():
        get().lists.refresh(True)
        return {"ok": True}

    @api.post("/download")
    def download(body: dict = Body(...)):
        bench = get()
        if body.get("stop") is True:
            if bench.shelf.now:
                bench.shelf.now.cancel.set()
            return {"ok": True}
        return bench.fetch(bench.lists.find(word(body, "id", 20))).view()

    @api.post("/images/delete")
    def delete(body: dict = Body(...)):
        bench, name = get(), word(body, "name")
        if any(j["state"] == "running" and j["about"].get("image") == name for j in bench.jobs.values()):
            raise Refused("It is being written to a drive now.")
        bench.shelf.delete(name)
        return {"ok": True}

    @api.post("/images/upload")
    async def upload(request: Request, name: str):
        shelf = await run_in_threadpool(lambda: get().shelf)
        return {"name": await shelf.take(name, request.stream())}

    # First start ------------------------------------------------------------------------------------------------

    @api.get("/places")
    def places():
        bench = get()
        zones = sorted(z for z in zoneinfo.available_timezones() if "/" in z and not z.startswith(("Etc/", "posix/", "right/", "SystemV/")) or z == "UTC")
        kept = bench.store.get("firstboot", {})
        return {"zones": zones, "countries": countries(), "zone": kept.get("zone") or device_zone(), "kept": kept, "has": {"password": bool(bench.secret.get("hash")), "wifi": bench.secret.get("ssid", "") if bench.secret.get("wifi") else ""}}

    @api.post("/keys")
    def keys(body: dict = Body(...)):
        user = word(body, "user", 60)
        if not GITHUB.match(user):
            raise HTTPException(400, "That is not a GitHub user name.")
        try:
            text = (ask_github or _github)(user)
        except urllib.error.HTTPError:
            raise HTTPException(404, f"GitHub knows nobody called {user}.") from None
        except (OSError, ValueError):
            raise HTTPException(502, "GitHub could not be reached. Check this device's network.") from None
        found = [k for k in text.splitlines() if firstboot.KEY.match(k.strip())][:10]
        if not found:
            raise HTTPException(404, f"{user} has no public keys on GitHub.")
        return {"keys": "\n".join(f"{k.strip()} {user}" if len(k.split()) == 2 else k.strip() for k in found)}

    # The log and the sockets ----------------------------------------------------------------------------------------

    @api.get("/log")
    def events():
        bench = get()
        return {"events": [{**e, "where": bench.socket_name(e["path"]) if e["path"] else ""} for e in bench.store.events()]}

    @api.get("/work")
    def work():
        bench = get()
        return {"work": [bench.job(v) for v in bench.store.works(300)]}

    @api.get("/work.csv")
    def work_csv():
        return Response(get().store.csv(), media_type="text/csv", headers={"cache-control": "no-store"})

    @api.post("/clear")
    def clear(body: dict = Body(...)):
        what = word(body, "what", 10)
        if what not in ("events", "work"):
            raise HTTPException(400, "Unknown list.")
        get().store.clear(what)
        return {"ok": True}

    @api.post("/sockets")
    def learn(body: dict = Body(...)):
        """Which port is which socket, as a person found out by plugging something into each."""
        bench = get()
        if body.get("reset") is True:
            bench.store.set("sockets", None)
            return bench.picture()
        said, known = body.get("sockets"), {s["id"] for s in bench.picture()["sockets"]}
        if not isinstance(said, dict) or not said or set(said) - known or not all(isinstance(p, str) and sockets.PORT.match(p) for p in said.values()):
            raise HTTPException(400, "Plug something into the socket that is lit first.")
        if len({q for p in said.values() for q in sockets.pair(p)}) != sum(len(sockets.pair(p)) for p in said.values()):
            raise HTTPException(400, "Two sockets came out the same. Go round them once more, one at a time.")
        bench.store.set("sockets", {**(bench.store.get("sockets") or {}), **{k: sockets.pair(p) for k, p in said.items()}})
        return bench.picture()

    return api


def _github(user: str) -> str:
    req = urllib.request.Request(f"https://github.com/{user}.keys", headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read(60_000).decode("ascii", "replace")


def create_app(state_dir: Path | None = None, bench: Bench | None = None) -> FastAPI:
    state_dir = state_dir or Path(os.environ.get("USB_STATE_DIR", "state"))
    state_dir.mkdir(parents=True, exist_ok=True)
    real = bench or Bench(state_dir, Link(os.environ.get("USB_HELPER", "/run/ddt-usb/helper.sock")))
    made: dict = {}
    making = threading.Lock()

    def demo() -> Bench:
        from .demo import Demo
        with making:
            if "demo" not in made or made["demo"].over:
                made["demo"] = Demo()
            return made["demo"].touch()

    def demo_files() -> list[dict]:
        return [{"name": "Screen 2026-12-20 14.03.12.png", "size": 184_220, "time": 0}, {"name": "firmware-router.img.gz", "size": 14_680_064, "time": 0}, {"name": "id_ed25519.pub", "size": 96, "time": 0}]

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if not real.thread.is_alive():
            real.begin()
        yield
        if "demo" in made:
            made["demo"].close()
        real.close()

    app = FastAPI(title="USB and Drives", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.bench = real
    app.mount("/static/touch", StaticFiles(directory=web.TOUCH), name="touch")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def origin_guard(request: Request, call_next):
        if not web.same_origin(request.method, request.headers.get("origin"), request.headers.get("host")):
            return JSONResponse({"detail": "Refused: this request came from another site's page."}, status_code=403)
        return await call_next(request)

    def says(status: int):
        async def handler(request: Request, err: Exception):
            return JSONResponse({"detail": str(err)}, status_code=503 if isinstance(err, Down) else status)
        return handler
    for kind, status in ((Refused, 409), (ShelfError, 409), (ListError, 404), (firstboot.BadSetting, 400)):
        app.add_exception_handler(kind, says(status))

    def page(request: Request) -> Response:
        text = web.page((STATIC / "panel.html").read_text(), request.cookies, theme, desk=request.url.path == "/").replace("__V__", __version__)
        return Response(text, media_type="text/html", headers={"cache-control": "no-store"})

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "version": __version__}

    @app.get("/favicon.ico")
    async def favicon():
        return Response((STATIC / "favicon.ico").read_bytes(), media_type="image/x-icon")

    @app.get("/")
    async def index(request: Request):
        return page(request)

    @app.get("/panel")
    async def panel(request: Request):
        return page(request)

    @app.get("/api/summary")
    def summary():
        return real.summary()

    @app.get("/api/about")
    def about():
        return {"version": __version__, "names": names.version()}

    app.include_router(routes(lambda: real), prefix="/api")
    app.include_router(routes(demo, demo_files, lambda user: "ssh-ed25519 " + "AAAAC3NzaC1lZDI1NTE5AAAAIMadeUpKeyForTheDemoOnlyMadeUpKeyForTheDe" + "\n"), prefix="/demo/api")
    return app
