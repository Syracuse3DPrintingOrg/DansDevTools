"""NFC Tags' page and API.

Reading, always:

GET  /api/state                the reader, the tag on it, the work going on, the stack, the writes switch
GET  /api/tag                  the tag in full: its memory, and what the short answer leaves out (a Wi-Fi password)
GET  /api/summary              the line on the launcher's tile
GET  /api/gear                 what to buy
GET  /api/tags (.csv), /api/log (.csv)
GET  /api/files                CSV files in the device's Files
POST /api/compose              what something takes up on a tag, and which tags have room for it
POST /api/reader               which of the things found is the reader
POST /api/tags/name, /forget   what this device remembers: it changes no tag
POST /api/rows, /api/rows/from-files, /api/stack/check

Only with writes on, since each of these changes a tag, or can use up one of its password tries:

POST /api/plan                 what a piece of work will do, and a token for exactly that
POST /api/run                  {"action": ..., "token": ...}   starts it
POST /api/job                  what a person says to work that waits for them
POST /api/stack                one tag after another

/demo/api/... is the same with a made-up reader and tags (demo.py).
"""

from __future__ import annotations

import json
import os
import re
import threading
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Body, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from benchkit import gate, web

from . import __version__, gear, ndef, rows, tags
from . import uibroker_theme as theme
from .bench import Bench, Refused

STATIC = Path(__file__).parent / "static"
FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ ()-]{0,119}$")
UID = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){3,9}$")


def launcher(path: str, most: int) -> bytes:
    """Something from the device's own Files. The launcher lets anyone read them."""
    try:
        port = int(json.loads((gate.etc_dir() / "launcher.json").read_text())["port"])
    except (OSError, ValueError, KeyError, TypeError):
        port = 8700
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10) as r:
            data = r.read(most + 1)
    except (urllib.error.URLError, OSError, ValueError):
        raise HTTPException(404, "The device's Files could not be read. They belong to the home screen, which may not be on this device.") from None
    if len(data) > most:
        raise HTTPException(413, "That file is too big for a list of tags. 1 MB is the most.")
    return data


def routes(get_bench, get_demo=None) -> APIRouter:
    api = APIRouter()
    table: dict = {}          # the CSV that was picked last

    def word(body: dict, key: str, most: int = 80) -> str:
        v = body.get(key, "")
        if not isinstance(v, str) or len(v) > most:
            raise HTTPException(400, "Something in that request is too long.")
        return v

    def whole(body: dict, key: str, low: int, high: int, default: int) -> int:
        v = body.get(key, default)
        if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
            raise HTTPException(400, f"That number goes from {low} to {high}.")
        return v

    def values(body: dict) -> dict:
        v = body.get("values")
        if not isinstance(v, dict) or len(v) > 12 or not all(isinstance(x, str) and len(x) <= 4000 for x in v.values()):
            raise HTTPException(400, "Fill in what goes on the tag.")
        return {str(k)[:20]: x for k, x in v.items()}

    def uid(body: dict) -> str:
        v = word(body, "uid", 40)
        if not UID.match(v):
            raise HTTPException(400, "That is not a tag's number.")
        return v

    @api.get("/state")
    def state():
        return {"version": __version__, **get_bench().state()}

    @api.get("/tag")
    def tag():
        got = get_bench().tag_view(True)
        if not got:
            raise HTTPException(404, "No tag has been read yet.")
        return got

    @api.get("/gear")
    def buy():
        return gear.GEAR

    @api.post("/reader")
    def reader(body: dict = Body(...)):
        if body.get("forget") is True:
            get_bench().forget_reader()
        else:
            get_bench().choose(word(body, "id", 160))
        return {"ok": True}

    @api.post("/compose")
    def compose(body: dict = Body(...)):
        try:
            message = ndef.compose(word(body, "what", 12), values(body))
        except ndef.NdefError as err:
            return {"ok": False, "says": str(err)}
        r = get_bench().reading
        fits = [{"title": t, "room": n, "ok": len(message) <= n} for t, n in (("NTAG213", 137), ("NTAG215", 492), ("NTAG216", 868), ("MIFARE Classic 1K", 716))]
        return {"ok": True, "bytes": len(message), "line": ndef.headline([ndef.words(x) for x in ndef.decode(message)]), "fits": fits,
                "here": {"title": r.title, "room": r.room, "ok": len(message) <= r.room} if r and get_bench().here and r.room else None}

    # Work ----------------------------------------------------------------------------------

    @api.post("/plan")
    def plan(body: dict = Body(...)):
        o = body.get("options") or {}
        if not isinstance(o, dict):
            raise HTTPException(400, "Unknown options.")
        clean = {k: o.get(k) is True for k in ("replace", "lock", "reading_too")}
        clean["settings"] = o.get("settings", True) is True
        clean.update(password=word(o, "password", 20), new=word(o, "new", 20), what=word(o, "what", 12))
        if o.get("from"):
            clean["from"] = uid({"uid": o["from"]})
        elif "values" in o:
            clean["values"] = values(o)
        return get_bench().plan(word(body, "kind", 12), clean)

    @api.post("/run")
    def run(body: dict = Body(...)):
        return get_bench().start(body.get("action"), word(body, "token")).view()

    @api.post("/job")
    def job(body: dict = Body(...)):
        op = word(body, "op", 12)
        if op not in ("close", "replace", "password", "again"):
            raise HTTPException(400, "Unknown action.")
        get_bench().answer(op, word(body, "password", 20))
        return {"ok": True}

    # A stack -------------------------------------------------------------------------------

    def planned(body: dict) -> rows.Plan:
        how = word(body, "how", 8)
        return rows.Plan(word(body, "what", 12), values(body), how, whole(body, "start", 0, 9_999_999, 1), whole(body, "step", 1, 10_000, 1),
                         whole(body, "digits", 1, 8, 1), table.get("data") if how == "rows" else None, word(body, "names", 60))

    @api.post("/stack/check")
    def check(body: dict = Body(...)):
        try:
            return {"ok": True, **planned(body).check()}
        except rows.RowsError as err:
            return {"ok": False, "says": str(err)}

    @api.post("/stack")
    def stack(body: dict = Body(...)):
        bench, op = get_bench(), word(body, "op", 10)
        if op in ("stop", "close"):
            bench.end_stack(op == "close")
            return {"ok": True}
        if op != "start":
            raise HTTPException(400, "Unknown action.")
        bench.begin_stack(planned(body), body.get("replace") is True, body.get("lock") is True)
        return {"ok": True}

    @api.get("/files")
    def files():
        demo = get_demo() if get_demo else None
        got = demo.files() if demo else json.loads(launcher("/api/files", 4_000_000)).get("files", [])
        return {"files": [{"name": f["name"], "size": f["size"], "time": f["time"]} for f in got
                          if isinstance(f.get("name"), str) and f["name"].lower().endswith((".csv", ".tsv", ".txt"))][:300]}

    def keep(name: str, data: bytes) -> dict:
        got = rows.parse(data)
        table.update(name=name, data=got)
        return {"name": name, "columns": got["columns"], "count": len(got["rows"]), "first": got["rows"][:3]}

    @api.post("/rows/from-files")
    def from_files(body: dict = Body(...)):
        name = word(body, "name", 120)
        if not FILE.match(name):
            raise HTTPException(400, "That is not a file name.")
        demo = get_demo() if get_demo else None
        return keep(name, demo.file(name) if demo else launcher(f"/api/files/{quote(name)}", rows.MOST_BYTES))

    @api.post("/rows")
    async def upload(request: Request, name: str = "rows.csv"):
        data = bytearray()
        async for part in request.stream():
            data += part
            if len(data) > rows.MOST_BYTES:
                raise HTTPException(413, "That file is too big for a list of tags. 1 MB is the most.")
        return keep(re.sub(r"[^A-Za-z0-9._ ()-]+", "-", name)[:120] or "rows.csv", bytes(data))

    # What is remembered --------------------------------------------------------------------

    @api.get("/tags")
    def history():
        return {"items": get_bench().book.tags()}

    @api.post("/tags/name")
    def rename(body: dict = Body(...)):
        name = "".join(c for c in word(body, "name", 60) if c.isprintable()).strip()
        if not get_bench().book.rename(uid(body), name):
            raise HTTPException(404, "That tag is not remembered any more.")
        return {"ok": True}

    @api.post("/tags/forget")
    def forget(body: dict = Body(...)):
        get_bench().book.forget(uid(body))
        return {"ok": True}

    @api.get("/tags.csv")
    def tags_csv():
        return Response(get_bench().book.tags_csv(), media_type="text/csv", headers={"cache-control": "no-store"})

    @api.get("/log")
    def log(batch: str = ""):
        return {"items": get_bench().book.log(batch[:20])}

    @api.get("/log.csv")
    def log_csv(batch: str = ""):
        return Response(get_bench().book.log_csv(batch[:20]), media_type="text/csv", headers={"cache-control": "no-store"})

    if get_demo:
        @api.get("/demo")
        def demo_list():
            return get_demo().listing()

        @api.post("/demo")
        def demo_do(body: dict = Body(...)):
            return get_demo().do(word(body, "op", 10), word(body, "id", 20))

    return api


def create_app(state_dir: Path | None = None, bench: Bench | None = None) -> FastAPI:
    state_dir = state_dir or Path(os.environ.get("NFC_STATE_DIR", "state"))
    state_dir.mkdir(parents=True, exist_ok=True)
    real = bench or Bench(state_dir)
    made: dict = {}
    making = threading.Lock()

    def demo():
        from .demo import Demo
        with making:
            if "demo" not in made:
                made["demo"] = Demo()
            return made["demo"].touch()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        if "demo" in made:
            made["demo"].close()
        real.close()

    app = FastAPI(title="NFC Tags", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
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
            return JSONResponse({"detail": str(err)}, status_code=status)
        return handler
    for kind, status in ((tags.Refused, 409), (ndef.NdefError, 400), (rows.RowsError, 400)):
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

    app.include_router(routes(lambda: real), prefix="/api")
    app.include_router(routes(lambda: demo().bench, demo), prefix="/demo/api")
    return app
