"""Inspection Camera's page and API.

WS   /api/live                 the picture: a 16 byte header and a JPEG at a time, as fast as the page says it is ready
GET  /api/state, /api/summary  the cameras, the recording, how many of everything
POST /api/camera               {"id"} which camera, or {"w", "h", "fps"} its picture size
GET  /api/still.jpg            what the camera sees now, for the Thermal Camera
GET, POST /api/controls        exposure, focus, light and the rest: {"id", "value"} or {"reset": true}
POST /api/pictures             keep a JPEG; then /api/pictures/<id> to name it, /drawn for one with its measurements
POST /api/read/codes, /text    what is printed: in the picture sent, a kept one (?picture=), or what the camera sees
POST /api/record, /record/stop a clip or a time lapse
...  /api/scales, /templates, /walks, /reads, /clips, /report
GET, POST /api/access          {"others": bool}: whether other computers may look. Set on the device's own screen only

/demo/api/... is the same on a made-up bench (demo.py). Nothing here changes a device: the camera's own picture
settings are all it sets, and the camera forgets them when it is unplugged. So there is no writes switch.

A camera is not a meter: who may look is decided on the device. Until somebody there allows it, everything but the
health check, the tile's line and the demo answers the device's own screen only (Door).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import struct
import tempfile
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Body, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from benchkit import web

from . import __version__, picture, read
from . import uibroker_theme as theme
from .controls import ControlError
from .shelf import ShelfError, area, line
from .station import Station, make_demo
from .stream import NoCamera

STATIC = Path(__file__).parent / "static"
FRAME = struct.Struct("<4sIHHI")           # "CAMF", number, width, height, milliseconds since it left the camera
MOST_VIEWERS = 12
FLIGHT = 3          # frames a page has at once: on the way, being unpacked, and waiting for the screen to turn over
log = logging.getLogger("camera")
PRIVATE = {"x-content-type-options": "nosniff", "cache-control": "private, max-age=86400", "content-security-policy": "default-src 'none'; sandbox", "cross-origin-resource-policy": "same-origin"}


class Room:
    """The pages that look at one station. The capture thread pokes them through the event loop."""

    def __init__(self, station: Station) -> None:
        self.station, self.wakes = station, set()
        self.loop = asyncio.get_running_loop()
        station.hub.changed = self.poke
        self.poked = False

    def poke(self) -> None:
        if not self.poked:
            self.poked = True
            try:
                self.loop.call_soon_threadsafe(self._wake)
            except RuntimeError:
                pass                     # the server is stopping

    def _wake(self) -> None:
        self.poked = False
        for w in self.wakes:
            w.set()

    async def serve(self, ws: WebSocket) -> None:
        hub = self.station.hub
        wake = asyncio.Event()
        me = {"ready": 0, "watch": False, "counted": False}

        def count(on: bool) -> None:
            if me["counted"] != on:
                me["counted"] = on
                with hub.cond:
                    hub.wants += 1 if on else -1

        def watch(on: bool) -> None:
            if me["watch"] != on:
                me["watch"] = on
                (hub.join if on else hub.leave)()

        async def listen() -> None:
            while True:
                try:
                    m = json.loads(await ws.receive_text())
                except (ValueError, KeyError):
                    continue
                if not isinstance(m, dict):
                    continue
                if isinstance(m.get("ready"), int):
                    me["ready"] = max(0, min(FLIGHT, me["ready"] + m["ready"]))
                if isinstance(m.get("watch"), bool):
                    watch(m["watch"])
                    me["ready"] = FLIGHT if m["watch"] else 0
                count(me["watch"] and me["ready"] > 0)
                wake.set()

        self.wakes.add(wake)
        ears = asyncio.create_task(listen())
        rev, sent = -1, hub.seq
        try:
            wake.set()
            while not ears.done():
                waits = asyncio.create_task(wake.wait())
                await asyncio.wait({waits, ears}, return_when=asyncio.FIRST_COMPLETED)
                waits.cancel()
                wake.clear()
                if hub.rev != rev:
                    view = hub.view()
                    rev = view["rev"]
                    await ws.send_text(json.dumps(view))
                f = hub.frame
                if me["watch"] and me["ready"] > 0 and hub.state == "on" and f and f.seq != sent:
                    me["ready"] -= 1
                    sent = f.seq
                    count(me["ready"] > 0)
                    await ws.send_bytes(FRAME.pack(b"CAMF", f.seq & 0xFFFFFFFF, f.w, f.h, 0) + f.jpeg)
        except (WebSocketDisconnect, RuntimeError, OSError):
            pass
        finally:
            self.wakes.discard(wake)
            count(False)
            watch(False)
            ears.cancel()
            await asyncio.gather(ears, return_exceptions=True)


class Door:
    """Lets only the device's own screen at the camera and its pictures, until a person there lets others look."""

    OPEN = ("/api/summary", "/api/access")

    def __init__(self, app, file: Path) -> None:
        self.app, self.file = app, file

    def others(self) -> bool:
        """Read again each time, so that shutting it takes effect at once."""
        try:
            return json.loads(self.file.read_text()).get("others") is True
        except (OSError, ValueError, AttributeError):
            return False

    @staticmethod
    def here(scope) -> bool:
        """Whether it comes from the device's own screen. A request passed on by a proxy does not."""
        heads = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope.get("headers", [])}
        host = heads.get("host", "").rsplit(":", 1)[0]
        passed_on = any(h in heads for h in ("x-forwarded-for", "forwarded", "x-real-ip"))
        return bool(scope.get("client")) and scope["client"][0] in ("127.0.0.1", "::1") and host in ("127.0.0.1", "localhost") and not passed_on

    async def __call__(self, scope, receive, send) -> None:
        path = scope.get("path", "")
        if scope["type"] in ("http", "websocket") and path.startswith("/api/") and path not in self.OPEN and not self.here(scope) and not self.others():
            if scope["type"] == "websocket":
                await receive()
                await send({"type": "websocket.close", "code": 1008})
                return
            await JSONResponse({"detail": "This camera is seen on the device's own screen only. Somebody there can allow other computers."}, status_code=403)(scope, receive, send)
            return
        await self.app(scope, receive, send)


def routes(get) -> APIRouter:
    api = APIRouter()

    async def body_of(request: Request) -> bytes:
        data = bytearray()
        async for part in request.stream():
            data += part
            if len(data) > picture.MOST_BYTES:
                raise HTTPException(413, "That picture is too big (24 MB is the most).")
        return bytes(data)

    @api.get("/state")
    def state():
        return {"version": __version__, **get().state()}

    @api.websocket("/live")
    async def live(ws: WebSocket):
        # A page of another site may open a socket to any address, and the browser lets it: its Origin gives it away.
        if not web.same_origin("LIVE", ws.headers.get("origin"), ws.headers.get("host")):
            await ws.close(1008)
            return
        station = await asyncio.to_thread(get)
        rooms = ws.app.state.rooms
        room = rooms.setdefault(id(station), None) or Room(station)
        rooms[id(station)] = room
        if len(room.wakes) >= MOST_VIEWERS:
            await ws.close(1013)
            return
        await ws.accept()
        await room.serve(ws)

    # The camera -----------------------------------------------------------------------

    @api.post("/camera")
    def camera(body: dict = Body(...)):
        hub = get().hub
        if isinstance(body.get("id"), str):
            hub.choose(body["id"])
        else:
            hub.set_mode(body)
        return hub.view()

    @api.get("/still.jpg")
    def still():
        return Response(get().still(), media_type="image/jpeg", headers={**PRIVATE, "cache-control": "no-store"})

    @api.get("/controls")
    def controls():
        return {"controls": get().hub.controls()}

    @api.post("/controls")
    def control(body: dict = Body(...)):
        hub = get().hub
        if body.get("reset") is True:
            return {"controls": hub.reset_controls()}
        if isinstance(body.get("id"), bool) or not isinstance(body.get("id"), int):
            raise HTTPException(400, "Choose a control.")
        return {"controls": hub.control(body["id"], body.get("value"))}

    @api.post("/record")
    def record(body: dict = Body(...)):
        return get().record(body)

    @api.post("/record/stop")
    def record_stop():
        return get().stop_recording()

    # Pictures -------------------------------------------------------------------------

    @api.get("/pictures")
    def pictures():
        return {"pictures": get().shelf.all("picture"), "clips": get().shelf.all("clip")}

    @api.post("/pictures")
    async def picture_add(request: Request):
        data = await body_of(request)
        return await asyncio.to_thread(get().shelf.add_picture, data, {})

    @api.post("/pictures/delete")
    def picture_drop(body: dict = Body(...)):
        st = get()
        n = st.shelf.drop("picture", body.get("pictures", [])) + st.shelf.drop("clip", body.get("clips", []))
        return {"deleted": n}

    @api.get("/pictures/{ident}")
    def picture_doc(ident: str):
        return get().shelf.get("picture", ident)

    @api.post("/pictures/{ident}")
    def picture_edit(ident: str, body: dict = Body(...)):
        return get().shelf.edit_picture(ident, body)

    @api.post("/pictures/{ident}/drawn")
    async def picture_drawn(ident: str, request: Request):
        data = await body_of(request)
        return await asyncio.to_thread(get().shelf.draw, ident, data)

    @api.get("/pictures/{ident}/{what}.jpg")
    def picture_file(ident: str, what: str):
        path = get().shelf.path(ident, {"picture": "", "drawn": "drawn", "thumb": "thumb"}.get(what, "?"))
        if not path.is_file():
            raise HTTPException(404, "That picture is not here any more.")
        return FileResponse(path, media_type="image/jpeg", headers=PRIVATE)

    @api.post("/clips/{ident}")
    def clip_edit(ident: str, body: dict = Body(...)):
        shelf = get().shelf
        doc = shelf.get("clip", ident)
        return shelf.put("clip", {**doc, "name": line(body.get("name"), 80) or doc["name"], "notes": area(body.get("notes", doc["notes"]))})

    @api.get("/clips/{ident}/frame/{n}.jpg")
    def clip_frame(ident: str, n: int):
        return Response(get().clip_frame(ident, n), media_type="image/jpeg", headers=PRIVATE)

    @api.get("/clips/{ident}/clip.avi")
    def clip_file(ident: str):
        doc, path = get().clip(ident)
        name = "".join(c if c.isascii() and (c.isalnum() or c in " ._-()") else "-" for c in doc["name"]) + ".avi"
        return FileResponse(path, media_type="video/x-msvideo", filename=name, headers={"x-content-type-options": "nosniff", "cache-control": "no-store"})

    @api.post("/report")
    def make_report(body: dict = Body(...)):
        data, kind, name = get().report(body)
        return Response(data, media_type=kind, headers={"x-content-type-options": "nosniff", "cache-control": "no-store", "content-security-policy": "default-src 'none'; sandbox",
                                                        "content-disposition": f'attachment; filename="{name}"'})

    # Reading --------------------------------------------------------------------------

    @api.post("/read/codes")
    async def read_codes(request: Request, picture: str = ""):
        data = await body_of(request)
        return await asyncio.to_thread(lambda: read.codes(get().source(data, picture)))

    @api.post("/read/text")
    async def read_text(request: Request, picture: str = "", x: float = 0, y: float = 0, w: float = 0, h: float = 0, turn: int = 0):
        if turn not in (0, 90, 180, 270) or not all(-1e5 < v < 1e5 for v in (x, y, w, h)):
            raise HTTPException(400, "That is not a box on the picture.")
        data = await body_of(request)
        st = get()
        return await asyncio.to_thread(lambda: st.read_text(st.source(data, picture), (x, y, w, h) if w > 0 and h > 0 else None, turn))

    @api.get("/qr.svg")
    def qr(text: str):
        if not 1 <= len(text) <= 600:
            raise HTTPException(400, "That does not fit in a QR code.")
        return Response(read.qr_svg(text), media_type="image/svg+xml", headers=PRIVATE)

    @api.get("/reads")
    def reads():
        return {"reads": get().shelf.all("read")}

    @api.post("/reads")
    def read_keep(body: dict = Body(...)):
        return get().keep_read(body)

    @api.post("/reads/delete")
    def read_drop(body: dict = Body(...)):
        return {"deleted": get().shelf.drop("read", body.get("reads"))}

    # Scales, checklists, inspections -----------------------------------------------------

    @api.get("/scales")
    def scales():
        return {"scales": get().shelf.all("scale")}

    @api.post("/scales")
    def scale_add(body: dict = Body(...)):
        return get().shelf.add_scale(body)

    @api.post("/scales/delete")
    def scale_drop(body: dict = Body(...)):
        return {"deleted": get().shelf.drop("scale", body.get("scales"))}

    @api.get("/walks")
    def walks():
        shelf = get().shelf
        return {"walks": [{**w, "verdict": shelf.verdict(w)} for w in shelf.all("walk")], "templates": shelf.all("template")}

    @api.post("/walks")
    def walk_start(body: dict = Body(...)):
        shelf = get().shelf
        w = shelf.start_walk(body)
        return {**w, "verdict": shelf.verdict(w)}

    @api.post("/walks/{ident}")
    def walk_edit(ident: str, body: dict = Body(...)):
        shelf = get().shelf
        if body.get("delete") is True:
            shelf.drop_walk(ident)
            return {"deleted": 1}
        w = shelf.edit_walk(ident, body)
        return {**w, "verdict": shelf.verdict(w)}

    @api.post("/templates")
    def template_save(body: dict = Body(...)):
        return get().shelf.save_template(body)

    @api.post("/templates/delete")
    def template_drop(body: dict = Body(...)):
        return {"deleted": get().shelf.drop("template", body.get("templates"))}

    return api


def create_app(state_dir: Path | None = None, station: Station | None = None) -> FastAPI:
    state_dir = state_dir or Path(os.environ.get("CAMERA_STATE_DIR", "state"))
    main = station or Station(state_dir)
    shown: dict = {}
    first = threading.Lock()

    def pretend() -> Station:
        """Made when somebody first asks for it, and gone with the program."""
        with first:
            if "station" not in shown:
                shown["folder"] = tempfile.TemporaryDirectory(prefix="camera-demo-")
                shown["station"] = make_demo(Path(shown["folder"].name))
            return shown["station"]

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.rooms = {}
        yield
        await asyncio.to_thread(main.close)
        if "station" in shown:
            await asyncio.to_thread(shown["station"].close)
            shown["folder"].cleanup()

    app = FastAPI(title="Inspection Camera", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.station = main
    app.mount("/static/touch", StaticFiles(directory=web.TOUCH), name="touch")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def origin_guard(request: Request, call_next):
        if not web.same_origin(request.method, request.headers.get("origin"), request.headers.get("host")):
            return JSONResponse({"detail": "Refused: this request came from another site's page."}, status_code=403)
        return await call_next(request)

    @app.exception_handler(ShelfError)
    async def shelf_error(request: Request, err: ShelfError):
        gone = "not here any more" in str(err) or "nothing by that number" in str(err)
        return JSONResponse({"detail": str(err)}, status_code=404 if gone else 400)

    @app.exception_handler(NoCamera)
    async def camera_error(request: Request, err: NoCamera):
        return JSONResponse({"detail": str(err)}, status_code=409)

    @app.exception_handler(read.NoReader)
    async def reader_error(request: Request, err: read.NoReader):
        return JSONResponse({"detail": str(err)}, status_code=409)

    @app.exception_handler(ControlError)
    async def control_error(request: Request, err: ControlError):
        return JSONResponse({"detail": str(err)}, status_code=400)

    state_dir.mkdir(parents=True, exist_ok=True)
    door = Door(None, state_dir / "access.json")
    app.add_middleware(Door, file=door.file)

    @app.get("/api/access")
    def access(request: Request):
        return {"here": Door.here(request.scope), "others": door.others()}

    @app.post("/api/access")
    def set_access(request: Request, body: dict = Body(...)):
        if not Door.here(request.scope):
            raise HTTPException(403, "This is set on the device's own screen.")
        if not isinstance(body.get("others"), bool):
            raise HTTPException(400, "Say whether other computers may look.")
        tmp = door.file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"others": body["others"]}))
        tmp.replace(door.file)
        return {"here": True, "others": door.others()}

    def page(request: Request) -> Response:
        shut = "demo=1" not in request.url.query and not Door.here(request.scope) and not door.others()
        text = web.page((STATIC / ("shut.html" if shut else "panel.html")).read_text(), request.cookies, theme, desk=request.url.path == "/").replace("__V__", __version__)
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
        return main.summary()

    app.include_router(routes(lambda: main), prefix="/api")
    app.include_router(routes(pretend), prefix="/demo/api")
    return app
