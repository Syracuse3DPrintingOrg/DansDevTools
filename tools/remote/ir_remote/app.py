"""Infrared Remotes' page and API.

Reading and keeping, always:

GET  /api/state                 what the receiver hears, what is being learned, tested and sent, the writes switch
GET  /api/presses               the last sixty presses; /api/presses/last/times has the newest one's times
GET  /api/summary, /api/gear, /api/pins, /api/files
GET  /api/library, /api/library/<n>   the remotes that come with the tool
GET  /api/remotes/<id>, /api/remotes/<id>/export/<format>, /api/sequences
POST /api/remotes, /edit, /delete, /key, /key/edit, /key/delete
POST /api/import, /import/from-files, /library/add, /api/learn, /api/test, /api/pin, /api/sequences, /sequences/delete

Only with writes on, since these send light that switches things:

POST /api/send                  a key goes down, stays down, comes up
POST /api/run                   a sequence, or stop it
POST /api/try                   send something of our own and see whether our own receiver hears it

/demo/api/... is the same with parts and remotes that are made up (demo.py).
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

from . import __version__, codes, formats, gear, library
from . import uibroker_theme as theme
from .bench import Bench, Refused
from .store import KINDS, StoreError, label
from .wire import RECEIVE, SEND_GPIO, SEND_PIN, WireError

STATIC = Path(__file__).parent / "static"
FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ ()-]{0,119}$")
IDENT = re.compile(r"^[0-9a-f]{8}$")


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
        raise HTTPException(413, "That file is too big for a remote.")
    return data


def shown(k: dict) -> dict:
    s = k["signal"]
    return {"id": k["id"], "name": k["name"], "words": codes.words(s), "signal": s if s["protocol"] != "raw" else {"protocol": "raw", "frequency": s["frequency"], "count": len(s["data"])}}


def routes(get_bench, get_demo=None) -> APIRouter:
    api = APIRouter()

    def word(body: dict, key: str, most: int = 80) -> str:
        v = body.get(key, "")
        if not isinstance(v, str) or len(v) > most:
            raise HTTPException(400, "Something in that request is too long.")
        return v

    def ident(body: dict, key: str = "id", need: bool = True) -> str:
        v = word(body, key, 8)
        if v and not IDENT.match(v) or need and not v:
            raise HTTPException(400, "That is not one of the remotes here.")
        return v

    def signal_of(body: dict) -> dict:
        """What to send or keep: a key of a remote or of the library, a press that was heard, or a signal written out."""
        bench = get_bench()
        if body.get("library") is not None:
            r, k = shelf(body["library"]), body.get("key")
            found = next((x for x in r["keys"] if x["id"] == k), None)
            if not found:
                raise HTTPException(404, "That key is not on this remote.")
            return found["signal"]
        if body.get("remote"):
            return bench.store.key(ident(body, "remote"), ident(body, "key"))["signal"]
        if body.get("press") is not None:
            found = next((p for p in list(bench.presses) if p["n"] == body["press"]), None)
            if not found or not found["signal"]:
                raise HTTPException(404, "That press is not kept any more. Press the key again.")
            return found["signal"]
        return codes.check(body.get("signal"))

    def shelf(n) -> dict:
        r = library.one(n) if type(n) is int else None
        if not r:
            raise HTTPException(404, "That remote is not in the library.")
        return r

    @api.get("/library")
    def library_index():
        return library.index()

    @api.get("/library/{n}")
    def library_one(n: int):
        r = shelf(n)
        return {**r, "keys": [{"id": k["id"], "name": k["name"]} for k in r["keys"]]}

    @api.post("/library/add")
    def library_add(body: dict = Body(...)):
        r = shelf(body.get("n"))
        new = get_bench().store.add_remote(word(body, "name", 60) or r["name"], r["kind"], r["keys"])
        return {"id": new["id"], "name": new["name"]}

    @api.get("/state")
    def state():
        return {"version": __version__, **get_bench().state()}

    @api.get("/presses")
    def presses():
        return {"items": get_bench().recent()}

    @api.get("/presses/last/times")
    def times():
        bench = get_bench()
        p = bench.presses[-1] if bench.presses else None
        return {"times": p["times"] if p else [], "n": p["n"] if p else 0}

    @api.get("/gear")
    def buy():
        return gear.GEAR

    @api.get("/pins")
    def pins():
        return {"receive": [{"gpio": g, "pin": p} for g, p in RECEIVE.items()], "now": get_bench().gpio(), "send": {"gpio": SEND_GPIO, "pin": SEND_PIN}}

    @api.post("/pin")
    def pin(body: dict = Body(...)):
        g = body.get("gpio")
        if type(g) is not int:
            raise HTTPException(400, "Choose one of the pins in the list.")
        get_bench().set_gpio(g)
        return {"ok": True}

    # Remotes ---------------------------------------------------------------------------

    @api.get("/remotes/{rid}")
    def remote(rid: str):
        r = get_bench().store.remote(rid)
        return {"id": r["id"], "name": r["name"], "kind": r["kind"], "made": r["made"], "keys": [shown(k) for k in r["keys"]]}

    @api.post("/remotes")
    def add(body: dict = Body(...)):
        kind = word(body, "kind", 10)
        return {"id": get_bench().store.add_remote(word(body, "name", 60), kind if kind in KINDS else "other")["id"]}

    @api.post("/remotes/edit")
    def edit(body: dict = Body(...)):
        get_bench().store.edit_remote(ident(body), word(body, "name", 60) if "name" in body else None, word(body, "kind", 10) or None)
        return {"ok": True}

    @api.post("/remotes/delete")
    def delete(body: dict = Body(...)):
        get_bench().store.drop_remote(ident(body))
        return {"ok": True}

    @api.post("/remotes/key")
    def key(body: dict = Body(...)):
        """A key from a press that was heard, or typed in."""
        k = get_bench().store.put_key(ident(body), word(body, "name", 40), signal_of({x: body[x] for x in ("press", "signal") if x in body}))
        return shown(k)

    @api.post("/remotes/key/edit")
    def edit_key(body: dict = Body(...)):
        get_bench().store.edit_key(ident(body), ident(body, "key"), word(body, "name", 40) if "name" in body else None, codes.check(body["signal"]) if "signal" in body else None)
        return {"ok": True}

    @api.post("/remotes/key/delete")
    def delete_key(body: dict = Body(...)):
        get_bench().store.drop_key(ident(body), ident(body, "key"))
        return {"ok": True}

    # In and out ------------------------------------------------------------------------

    @api.get("/remotes/{rid}/export/{which}")
    def export(rid: str, which: str):
        r = get_bench().store.remote(rid)
        if which not in formats.EXPORTS:
            raise HTTPException(404, "This tool does not write that format.")
        if not r["keys"]:
            raise HTTPException(409, "There are no keys on this remote yet.")
        _, tail, make = formats.EXPORTS[which]
        name = re.sub(r"[^A-Za-z0-9]+", "-", r["name"]).strip("-") or "remote"
        return {"name": name[:60] + tail, "text": make(r["name"], r["keys"])}

    def take(name: str, text: str) -> dict:
        keys, wrong = formats.anything(text)
        r = get_bench().store.add_remote(name, "other", keys)
        return {"id": r["id"], "name": r["name"], "keys": len(r["keys"]), "wrong": wrong[:20]}

    @api.post("/import")
    def paste(body: dict = Body(...)):
        return take(word(body, "name", 60), word(body, "text", formats.MOST_BYTES))

    @api.get("/files")
    def files():
        demo = get_demo() if get_demo else None
        got = demo.files() if demo else json.loads(launcher("/api/files", 4_000_000)).get("files", [])
        return {"files": [{"name": f["name"], "size": f["size"], "time": f["time"]} for f in got
                          if isinstance(f.get("name"), str) and f["name"].lower().endswith((".ir", ".txt", ".hex", ".pronto"))][:300]}

    @api.post("/import/from-files")
    def from_files(body: dict = Body(...)):
        name = word(body, "name", 120)
        if not FILE.match(name):
            raise HTTPException(400, "That is not a file name.")
        demo = get_demo() if get_demo else None
        data = demo.file(name) if demo else launcher(f"/api/files/{quote(name)}", formats.MOST_BYTES)
        title = label(re.sub(r"[_-]+", " ", name.rsplit(".", 1)[0]).title())
        return take(title, data.decode("utf-8", "replace"))

    # Learning and testing ----------------------------------------------------------------

    @api.post("/learn")
    def learn(body: dict = Body(...)):
        op, names = word(body, "op", 8), body.get("names", [])
        if op not in ("start", "add", "skip", "back", "keep", "retry", "stop"):
            raise HTTPException(400, "Unknown action.")
        if not isinstance(names, list) or len(names) > 120:
            raise HTTPException(400, "That is too many keys at once.")
        get_bench().learn(op, ident(body, "remote", op == "start"), [label(n, 24) for n in names])
        return {"ok": True}

    @api.post("/test")
    def test(body: dict = Body(...)):
        op = word(body, "op", 8)
        if op not in ("start", "stop"):
            raise HTTPException(400, "Unknown action.")
        get_bench().test(op, ident(body, "remote", False))
        return {"ok": True}

    # Sending ---------------------------------------------------------------------------

    @api.post("/send")
    def send(body: dict = Body(...)):
        bench, op = get_bench(), word(body, "op", 6)
        if op == "up":
            bench.up()
        elif op == "down":
            bench.allowed()
            bench.down(signal_of(body))
        elif op == "tap":
            bench.allowed()
            s = signal_of(body)
            bench.down(s)
            bench.up()
        else:
            raise HTTPException(400, "Unknown action.")
        return {"ok": True}

    @api.post("/try")
    def try_led():
        get_bench().try_led()
        return {"ok": True}

    @api.get("/sequences")
    def sequences():
        return {"items": get_bench().store.sequences()}

    @api.post("/sequences")
    def put_sequence(body: dict = Body(...)):
        return {"id": get_bench().store.put_sequence(ident(body, need=False), word(body, "name", 60), body.get("steps"))["id"]}

    @api.post("/sequences/delete")
    def drop_sequence(body: dict = Body(...)):
        get_bench().store.drop_sequence(ident(body))
        return {"ok": True}

    @api.post("/run")
    def run(body: dict = Body(...)):
        if body.get("stop") is True:
            get_bench().stop_run()
        else:
            get_bench().start_run(ident(body))
        return {"ok": True}

    if get_demo:
        @api.get("/demo")
        def demo_list():
            return get_demo().listing()

        @api.post("/demo")
        def demo_do(body: dict = Body(...)):
            return get_demo().do(word(body, "op", 10), word(body, "id", 20), word(body, "key", 40))

    return api


def create_app(state_dir: Path | None = None, bench: Bench | None = None) -> FastAPI:
    state_dir = state_dir or Path(os.environ.get("REMOTE_STATE_DIR", "state"))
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

    app = FastAPI(title="Infrared Remotes", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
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
    for kind, status in ((Refused, 409), (WireError, 409), (StoreError, 400), (codes.CodeError, 400)):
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
