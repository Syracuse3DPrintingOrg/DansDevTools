"""The bench reference: calculators, pinouts and tables, with timers and notes. No network and no hardware.

GET  /panel, /        the screen. The sums, the drawings and the search are done there, in static/calc/
GET  /api/library     every pinout and table, for the page
GET  /api/clock       the timers and the stopwatch
POST /api/clock       {"op": "add", "seconds": n, "name": text}
                      {"op": "start" | "pause" | "again" | "reset" | "more" | "seen" | "remove", "id": n}
                      {"op": "name", "id": n, "name": text}
                      {"op": "watch-start" | "watch-stop" | "watch-lap" | "watch-reset"}
GET  /api/notes       the notes
POST /api/notes       {"text": text, "id": n, "pinned": bool}, or {"delete": n}
GET  /api/summary     the launcher's line, and an alert for each timer that has rung
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from benchkit import web

from . import __version__, library
from . import uibroker_theme as theme
from .bench import Clock, Notes, Refused

STATIC = Path(__file__).parent / "static"
MOST_BODY = 64 * 1024


def create_app(state_dir: Path | None = None, clock: Clock | None = None) -> FastAPI:
    state_dir = state_dir or Path(os.environ.get("REFERENCE_STATE_DIR", "state"))
    state_dir.mkdir(parents=True, exist_ok=True)
    clock = clock or Clock(state_dir / "clock.json")
    notes = Notes(state_dir / "notes.json")
    lib = library.load()
    lib_json = json.dumps(lib, ensure_ascii=False, separators=(",", ":")).encode()
    lib_tag = f'"{hashlib.sha256(lib_json).hexdigest()[:16]}"'
    holds = f"Calculators, {len(lib['pinouts'])} pinouts, tables"

    app = FastAPI(title="Bench Reference", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static/touch", StaticFiles(directory=web.TOUCH), name="touch")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def door(request: Request, call_next):
        if not web.same_origin(request.method, request.headers.get("origin"), request.headers.get("host")):
            return JSONResponse({"detail": "Refused: this request came from another site's page."}, status_code=403)
        if request.method == "POST":
            size = request.headers.get("content-length", "")
            if not size.isdigit() or int(size) > MOST_BODY:
                return JSONResponse({"detail": "That is too much to send at once."}, status_code=413)
            # Only a page of this tool can send JSON here without the browser asking first.
            if not request.headers.get("content-type", "").startswith("application/json"):
                return JSONResponse({"detail": "Send JSON."}, status_code=415)
        return await call_next(request)

    @app.exception_handler(Refused)
    async def refused(request: Request, err: Refused):
        return JSONResponse({"detail": str(err)}, status_code=400)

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

    @app.get("/api/library")
    async def get_library(request: Request):
        head = {"etag": lib_tag, "cache-control": "no-cache"}
        if request.headers.get("if-none-match") == lib_tag:
            return Response(status_code=304, headers=head)
        return Response(lib_json, media_type="application/json", headers=head)

    @app.get("/api/clock")
    async def get_clock():
        return clock.state()

    @app.post("/api/clock")
    async def set_clock(body: dict = Body(...)):
        return clock.act(str(body.get("op", ""))[:20], body)

    @app.get("/api/notes")
    async def get_notes():
        return {"notes": notes.list()}

    @app.post("/api/notes")
    async def set_note(body: dict = Body(...)):
        if "delete" in body:
            notes.delete(body["delete"])
            return {"ok": True}
        if "text" not in body:
            raise HTTPException(400, "A note needs its text.")
        return notes.save(body.get("id"), body["text"], body.get("pinned"))

    @app.get("/api/summary")
    async def summary():
        alerts = clock.alerts()
        return {"text": clock.line() or holds, "tone": "warn" if alerts else "", "badge": str(len(alerts)) if alerts else "", "alerts": alerts}

    return app
