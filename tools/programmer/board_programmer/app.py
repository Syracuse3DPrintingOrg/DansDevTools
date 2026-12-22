"""Board Programmer's page and API.

Reading, always:

GET  /api/state                what is plugged in, the work going on, the terminal, the writes switch
GET  /api/summary              the line on the launcher's tile
GET  /api/library, /api/backups, /api/history (.csv), /api/projects, /api/projects/<id>
GET  /api/files                firmware in the device's Files
GET  /api/backups/<id>/file    a backup's bytes
GET  /api/terminal?after=n     what came in since entry n; waits up to a second for something new
POST /api/terminal/open, /close   listening sends nothing
POST /api/library/...          what this device keeps: it changes no board

Only with writes on, since each of these restarts a board or changes it:

POST /api/plan                 what a piece of work will do, and a token for exactly that
POST /api/run                  {"action": ..., "token": ...}   starts it
POST /api/stack                the same firmware on one board after another
POST /api/terminal/send, /do   send text, restart the board, change its lines
POST /api/wifi                 set a board's Wi-Fi through its firmware (Improv)

/demo/api/... is the same on made-up boards (demo.py): nothing there reaches a real one.
"""

from __future__ import annotations

import json
import logging
import os
import re
import socket
import threading
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from benchkit import builtin, gate, web

from . import __version__, images, known, ports, programs
from . import uibroker_theme as theme
from .bench import TOOL, Bench, Refused, Stack
from .projects import FetchError, Projects
from .serialport import SPEEDS, PortError
from .shelf import ShelfError

STATIC = Path(__file__).parent / "static"
FIRMWARE = (".bin", ".uf2", ".hex", ".ihex", ".elf", ".zip")
FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ ()-]{0,119}$")
COMMANDS = [{"label": "help", "text": "help", "end": "crlf"}, {"label": "Version", "text": "version", "end": "crlf"}, {"label": "Ctrl+C", "text": "\\x03", "end": "none"}]
ENDS = {"crlf": b"\r\n", "lf": b"\n", "cr": b"\r", "none": b""}
log = logging.getLogger("programmer")


def launcher(path: str, most: int = images.MOST_BYTES) -> bytes:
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
        raise HTTPException(413, "That file is too big to be firmware (64 MB is the most).")
    return data


def typed(text: str) -> bytes:
    """What a person typed, with \\xNN, \\r, \\n, \\t and \\e for keys a keyboard does not have."""
    out, at = bytearray(), 0
    for m in re.finditer(r"\\(x[0-9a-fA-F]{2}|[rnte\\])", text):
        out += text[at:m.start()].encode()
        c = m.group(1)
        out += bytes([int(c[1:], 16)]) if c[0] == "x" else {"r": b"\r", "n": b"\n", "t": b"\t", "e": b"\x1b", "\\": b"\\"}[c]
        at = m.end()
    return bytes(out + text[at:].encode())


def routes(get_bench, get_projects) -> APIRouter:
    api = APIRouter()

    def num(body: dict, key: str, low: int, high: int, default: int | None = None) -> int:
        v = body.get(key, default)
        if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
            raise HTTPException(400, f"{key} is a whole number from {low} to {high}.")
        return v

    def word(body: dict, key: str, most: int = 80) -> str:
        v = body.get(key, "")
        if not isinstance(v, str) or len(v) > most:
            raise HTTPException(400, f"{key} is text of at most {most} characters.")
        return v

    @api.get("/state")
    def state():
        bench, boards = get_bench(), get_bench().boards()
        keep = ("id", "path", "usb", "name", "title", "kind", "chip", "chips", "maker", "product", "serial", "ports", "mac", "since", "use", "can", "with", "runs", "facts", "built_in")
        s = bench.session
        return {"version": __version__, "writes": bench.writes(), "boards": [{**{k: b[k] for k in keep}, "ports": [Path(p).name for p in b["ports"]]} for b in boards], "others": bench.loose[:30],
                "jobs": [j.view() for j in bench.jobs.values() if j.state == "running" and not j.about.get("stack")],
                "stack": bench.stack.view() if bench.stack else None, "fetch": get_projects().work,
                "terminal": {"board": s.board["id"], "state": s.state, "baud": s.baud} if s and s.state != "closed" else None, "why": bench.watch.why}

    @api.post("/built-in")
    def built_in(body: dict = Body(...)):
        """Mark a board as built into the tester, which keeps it from being written. Taking a mark off needs writes on."""
        bench, on = get_bench(), body.get("on")
        if not isinstance(on, bool):
            raise HTTPException(400, "on is true or false.")
        tool = word(body, "tool", 41)
        if not builtin.TOOL.match(tool):
            raise HTTPException(400, "That is not a tool's name.")
        if not on:
            bench.allowed()
        return {"built_in": bench.mark(word(body, "board"), on, word(body, "name", 60), tool)}

    @api.get("/tools")
    def tools():
        """The tools on this device, to say which of them a built-in board is for."""
        return {"tools": ports.installed()}

    @api.get("/programs")
    def station():
        return {"programs": programs.present(get_bench().programs)}

    # Work ------------------------------------------------------------------------------

    @api.post("/plan")
    def plan(body: dict = Body(...)):
        bench = get_bench()
        bench.allowed()
        kind = word(body, "kind", 12)
        if kind not in ("identify", "install", "restore", "backup", "erase"):
            raise HTTPException(400, "Unknown kind of work.")
        return bench.plan(kind, word(body, "board"), word(body, "id"), body.get("options"))

    @api.post("/run")
    def run(body: dict = Body(...)):
        return get_bench().start(body.get("action"), word(body, "token")).view()

    @api.get("/job/{ident}")
    def job(ident: str):
        bench = get_bench()
        found = next((j for j in [*bench.jobs.values(), *bench.ended] if j.id == ident), None)
        if not found:
            raise HTTPException(404, "That work is over. History has how it ended.")
        return {**found.view(full=True), "again": found.about.get("again")}

    @api.post("/job/{ident}/stop")
    def stop_job(ident: str):
        bench = get_bench()
        for path, j in bench.jobs.items():
            if j.id == ident:
                bench.stop(path)
        return {"ok": True}

    @api.post("/stack")
    def stack(body: dict = Body(...)):
        bench, op = get_bench(), word(body, "op", 10)
        if op == "stop":
            if bench.stack:
                bench.stack.stop()
            return {"ok": True}
        if op == "close":
            if bench.stack and any(s["state"] == "running" for s in bench.stack.slots.values()):
                raise Refused("A board is still being written. Wait until it is done.")
            if bench.stack:
                bench.stack.stop()
            bench.stack = None
            return {"ok": True}
        bench.allowed()
        if op == "next":
            if not bench.stack or not bench.stack.on:
                raise Refused("The stack has ended. Start it again.")
            bench.stack.next()
        elif op == "start":
            if bench.stack and bench.stack.on:
                raise Refused("A stack is already going. Stop it first.")
            item = bench.shelf.get(word(body, "id"))
            if not item["chips"] or item["kind"] in ("elf", "raw") or item["unsure"]:
                raise Refused("Set which chip this file is for, and where it goes, first.")
            if not item["whole"] and item["kind"] == "esp":
                raise Refused("This file is only the app. A stack of boards needs the full image: its name often has factory or merged in it.")
            bench.stack = Stack(bench, item, Bench.options(body.get("options")), word(body, "board"), body.get("by_hand") is True)
        else:
            raise HTTPException(400, "Unknown action.")
        return bench.stack.view()

    # Firmware ----------------------------------------------------------------------------

    @api.get("/library")
    def library(board: str = ""):
        bench = get_bench()
        b = next((b for b in bench.boards() if b["id"] == board), None)
        out = []
        for i in bench.shelf.firmware():
            fit = bench.fits(b, i) if b else {"ok": None, "why": "", "sure": False}
            out.append({**{k: v for k, v in i.items() if k not in ("layout", "families")}, "fit": fit})
        return {"items": out}

    @api.post("/library/upload")
    async def upload(request: Request, name: str):
        data = bytearray()
        async for part in request.stream():
            data += part
            if len(data) > images.MOST_BYTES:
                raise HTTPException(413, "That file is too big to be firmware (64 MB is the most).")
        clean = re.sub(r"[^A-Za-z0-9._ ()+-]+", "-", name.replace("\\", "/").rsplit("/", 1)[-1]).strip(" .-")[:120] or "firmware.bin"
        from starlette.concurrency import run_in_threadpool
        return await run_in_threadpool(get_bench().shelf.add, clean, bytes(data), source="upload")

    @api.get("/files")
    def files():
        got = json.loads(launcher("/api/files", 4_000_000))
        return {"files": [{"name": f["name"], "size": f["size"], "time": f["time"]} for f in got.get("files", [])
                          if isinstance(f.get("name"), str) and f["name"].lower().endswith(FIRMWARE)][:500]}

    @api.post("/library/from-files")
    def from_files(body: dict = Body(...)):
        name = word(body, "name", 120)
        if not FILE.match(name):
            raise HTTPException(400, "That is not a file name.")
        return get_bench().shelf.add(name, launcher(f"/api/files/{quote(name)}"), source="files")

    @api.post("/library/edit")
    def edit(body: dict = Body(...)):
        return get_bench().shelf.edit(word(body, "id"), {k: body[k] for k in ("title", "chips", "offset") if k in body})

    @api.post("/library/delete")
    def delete(body: dict = Body(...)):
        bench, ident = get_bench(), word(body, "id")
        if any(j.state == "running" and j.about.get("firmware") == ident for j in bench.jobs.values()) or bench.stack and bench.stack.on and bench.stack.item["id"] == ident:
            raise Refused("It is being written to a board now.")
        bench.shelf.delete(ident)
        return {"ok": True}

    @api.get("/chips")
    def chips():
        out: dict[str, list[str]] = {}
        for chip, family in known.FAMILY.items():
            if family != "Flash chip" and chip != "STM32":
                out.setdefault(family, []).append(chip)
        return {"families": out}

    @api.get("/projects")
    def projects():
        return {"projects": get_projects().listing()}

    @api.get("/projects/{ident}")
    def project(ident: str, fresh: bool = False):
        return get_projects().latest(ident, fresh)

    @api.post("/projects/fetch")
    def fetch(body: dict = Body(...)):
        if body.get("stop") is True:
            get_projects().stop()
            return {"ok": True}
        return get_projects().fetch(word(body, "project"), word(body, "build"))

    # Backups and history ---------------------------------------------------------------------

    @api.get("/backups")
    def backups():
        return {"items": get_bench().shelf.backups()}

    @api.get("/backups/compare")
    def compare(a: str, b: str):
        return get_bench().shelf.compare(a, b)

    @api.get("/backups/{ident}/file")
    def backup_file(ident: str):
        shelf = get_bench().shelf
        return FileResponse(shelf.sound(shelf.backup(ident)), media_type="application/octet-stream", headers={"cache-control": "no-store", "x-content-type-options": "nosniff"})

    @api.post("/backups/note")
    def note(body: dict = Body(...)):
        return get_bench().shelf.note(word(body, "id"), word(body, "note", 400))

    @api.post("/backups/delete")
    def delete_backup(body: dict = Body(...)):
        bench, ident = get_bench(), word(body, "id")
        if any(j.state == "running" and j.about.get("backup") == ident for j in bench.jobs.values()):
            raise Refused("It is being written to a board now.")
        bench.shelf.delete_backup(ident)
        return {"ok": True}

    @api.get("/history")
    def history(batch: str = ""):
        return {"items": get_bench().shelf.history(500, batch[:20])}

    @api.get("/history.csv")
    def history_csv(batch: str = ""):
        return Response(get_bench().shelf.history_csv(batch[:20]), media_type="text/csv", headers={"cache-control": "no-store"})

    @api.get("/history/{ident}/log")
    def history_log(ident: int):
        return {"log": get_bench().shelf.history_log(ident)}

    # The terminal -----------------------------------------------------------------------------

    @api.post("/terminal/open")
    def listen(body: dict = Body(...)):
        baud = body.get("baud")
        if baud is not None and (isinstance(baud, bool) or baud not in SPEEDS):
            raise HTTPException(400, "That is not a speed this port can use.")
        parity = body.get("parity", "N")
        if parity not in ("N", "E", "O"):
            raise HTTPException(400, "Parity is none, even or odd.")
        s = get_bench().listen(word(body, "board"), baud, num(body, "bits", 5, 8, 8), parity, num(body, "stop", 1, 2, 1), num(body, "port", 0, 7, 0))
        return s.view(0)

    @api.post("/terminal/close")
    def hush():
        get_bench().hush()
        return {"ok": True}

    @api.get("/terminal")
    def heard(after: int = 0, wait: bool = True):
        bench = get_bench()
        s = bench.session
        if not s:
            return {"state": "off", "items": [], "n": 0, "last": 0}
        got = s.view(max(0, after), 1.0 if wait else 0.0)
        got["crash"] = bench.decode(got["reading"])
        return got

    @api.get("/terminal/log")
    def terminal_log():
        s = get_bench().session
        return Response(s.log() if s else b"", media_type="application/octet-stream", headers={"cache-control": "no-store", "x-content-type-options": "nosniff"})

    @api.post("/terminal/send")
    def send(body: dict = Body(...)):
        bench = get_bench()
        bench.allowed()
        end = ENDS.get(body.get("end", "crlf"))
        if end is None:
            raise HTTPException(400, "Unknown line end.")
        text = word(body, "text", 4000)
        if body.get("hex") is True:
            try:
                data = bytes.fromhex(text)
            except ValueError:
                raise HTTPException(400, "Hex is pairs of 0 to 9 and A to F, such as 01 03 FF.") from None
        else:
            data = typed(text) + end
        if data:
            bench.talking().send(data)
        return {"ok": True}

    @api.post("/terminal/do")
    def lines(body: dict = Body(...)):
        bench, op = get_bench(), word(body, "op", 12)
        bench.allowed()
        if op not in ("restart", "bootloader", "dtr", "rts"):
            raise HTTPException(400, "Unknown action.")
        bench.talking().do(op)
        return {"ok": True}

    @api.get("/commands")
    def commands():
        return {"commands": get_bench().shelf.setting("commands", COMMANDS)}

    @api.post("/commands")
    def save_commands(body: dict = Body(...)):
        rows = body.get("commands")
        if not isinstance(rows, list) or len(rows) > 40 or not all(isinstance(r, dict) for r in rows):
            raise HTTPException(400, "There can be up to 40 saved commands.")
        clean = []
        for r in rows:
            label, text, end = word(r, "label", 24).strip(), word(r, "text", 400), r.get("end", "crlf")
            if not label or end not in ENDS:
                raise HTTPException(400, "A saved command needs a name.")
            clean.append({"label": label, "text": text, "end": end})
        get_bench().shelf.set("commands", clean)
        return {"commands": clean}

    @api.post("/wifi")
    def wifi(body: dict = Body(...)):
        bench, op = get_bench(), word(body, "op", 8)
        bench.allowed()
        if op not in ("info", "scan", "join"):
            raise HTTPException(400, "Unknown action.")
        return bench.wifi(op, word(body, "ssid", 64), word(body, "password", 64))

    return api


def create_app(state_dir: Path | None = None, bench: Bench | None = None) -> FastAPI:
    state_dir = state_dir or Path(os.environ.get("PROGRAMMER_STATE_DIR", "state"))
    state_dir.mkdir(parents=True, exist_ok=True)
    real = bench or Bench(state_dir)
    fetcher = Projects(real.shelf)
    made: dict = {}
    making = threading.Lock()

    def demo():
        from .demo import Demo
        with making:
            if "demo" not in made:
                made["demo"] = Demo()
                made["projects"] = Projects(made["demo"].bench.shelf)
            return made["demo"].touch()

    def demo_projects() -> Projects:
        demo()
        return made["projects"]

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        if "demo" in made:
            made["demo"].close()
        real.close()

    app = FastAPI(title="Board Programmer", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.bench, app.state.projects = real, fetcher
    app.mount("/static/touch", StaticFiles(directory=web.TOUCH), name="touch")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def origin_guard(request: Request, call_next):
        if not web.same_origin(request.method, request.headers.get("origin"), request.headers.get("host")):
            return JSONResponse({"detail": "Refused: this request came from another site's page."}, status_code=403)
        return await call_next(request)

    def says(status: int):
        async def handler(request: Request, err: Exception):
            return JSONResponse({"detail": str(err)}, status_code=getattr(err, "status", status))
        return handler
    for kind, status in ((Refused, 409), (ShelfError, 409), (images.ImageError, 400), (FetchError, 502), (PortError, 409)):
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

    @app.get("/api/address")
    async def address():
        return {"host": socket.gethostname()[:60]}

    @app.get("/api/summary")
    def summary():
        jobs = [j for j in real.jobs.values() if j.state == "running"]
        if real.stack and real.stack.on:
            d = real.stack.done
            return {"text": f"Stack: {d['passed']} passed, {d['failed']} failed", "tone": "warn" if d["failed"] else "ok", "badge": str(d["passed"] + d["failed"])}
        if jobs:
            v = jobs[0].view()
            return {"text": v["title"] + (f", {v['pct']:.0f} %" if v["pct"] is not None else ""), "tone": "ok"}
        boards = real.boards()
        if not boards:
            return {"text": "No board plugged in", "tone": ""}
        free = [b for b in boards if b["use"]["state"] in ("free", "here")]
        if any(b["use"]["state"] == "unknown" for b in boards):
            return {"text": "Cannot tell which boards are in use", "tone": "warn"}
        if len(boards) == 1:
            b = boards[0]
            return {"text": (b["title"] if free else f"{b['title']}, used by {b['use']['by']}" if b["use"]["by"] else b["title"])[:78], "tone": "ok" if free else ""}
        return {"text": f"{len(boards)} boards, {len(free)} free" if free else f"{len(boards)} boards, in use by other tools", "tone": "ok" if free else ""}

    app.include_router(routes(lambda: real, lambda: fetcher), prefix="/api")
    app.include_router(routes(demo, demo_projects), prefix="/demo/api")
    return app
