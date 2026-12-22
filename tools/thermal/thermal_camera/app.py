"""Thermal Camera: the web app behind the screen.

GET  /                              the web page, for a desk; /panel the device's own screen
GET  /api/state                     the sensor, the settings, the marks, the watch: what changes now and then
GET  /api/facts                     the lists that never change: surfaces, gear, guides
GET  /api/frame?since=N             the next picture after number N, waited for up to a second; 204 when there is none
GET  /api/rise                      what warmed up since the cold picture (What Is Hot)
POST /api/settings, /api/marks, /api/guide, /api/watch, /api/board, /api/record
GET  /api/series                    the watched temperatures over time, and /api/series.csv
/api/pictures..., /api/recordings...  what was kept
GET  /api/import/camera, POST /api/import, /api/import/file   pictures a FLIR camera saved: from it, from Files, from a browser
/api/photo..., /api/photos          the photo whose outlines are laid over the picture
GET  /api/summary                   for the launcher

/demo/api/... is the same on a pretend sensor (demo.py): nothing there reaches a real one.

A picture travels as "THRM", its width and height, the length of a piece of JSON, the JSON, and the temperatures in
16-bit steps of 0.02 C (tool.packet). The page does the colours. Nothing here writes to a device, so there is no writes
switch: the refresh rate it sets in a sensor is a register that is gone with the power."""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Body, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from benchkit import web

from . import __version__, visible
from . import uibroker_theme as theme
from .find import Finder
from .marks_rules import MarkError, name
from .record_errors import ImportProblem, RecordError, ShelfError
from .tool import Tool, ToolError, packet, start_facts

STATIC = Path(__file__).parent / "static"
BINARY = {"cache-control": "no-store", "x-content-type-options": "nosniff"}
MOST_WAITING = 12


class Pictures:
    """Lets requests wait for the next picture without a thread each."""

    def __init__(self, tool: Tool) -> None:
        self.tool, self.loop, self.waiting = tool, None, set()
        tool.listeners.append(self.tell)

    def tell(self) -> None:                       # from the reading thread
        loop = self.loop
        if loop and self.waiting:
            try:
                loop.call_soon_threadsafe(self.wake)
            except RuntimeError:                  # the server is stopping
                pass

    def wake(self) -> None:
        for f in self.waiting:
            if not f.done():
                f.set_result(None)

    async def next(self, since: int, wait: float) -> tuple[int, bytes] | None:
        self.tool.look()
        self.loop = asyncio.get_running_loop()
        end = self.loop.time() + wait
        while True:
            got = self.tool.body()
            if got and got[0] != since:
                return got
            left = end - self.loop.time()
            if left <= 0 or len(self.waiting) >= MOST_WAITING:
                return None
            f = self.loop.create_future()
            self.waiting.add(f)
            try:
                await asyncio.wait_for(f, left)
            except asyncio.TimeoutError:
                return None
            finally:
                self.waiting.discard(f)


MOST_BODY = 64 * 1024          # of anything but a photo, which counts for itself


class SameOrigin:
    """Refuses a change asked for by another site's page, and one that is far too long. Plain ASGI: pictures come through
    here eight times a second."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["method"] not in ("GET", "HEAD"):
            headers = {k: v.decode("latin-1") for k, v in scope["headers"] if k in (b"origin", b"host")}
            if not web.same_origin(scope["method"], headers.get(b"origin"), headers.get(b"host")):
                answer = JSONResponse({"detail": "Refused: this request came from another site's page."}, status_code=403)
                return await answer(scope, receive, send)
            if not scope["path"].endswith(("/photo", "/import/file")):
                receive = self.short(receive)
        await self.app(scope, receive, send)

    @staticmethod
    def short(receive):
        """The request's body, ended as if the caller had gone when it runs past what any of these needs."""
        seen = 0

        async def counted():
            nonlocal seen
            message = await receive()
            seen += len(message.get("body", b""))
            return message if seen <= MOST_BODY else {"type": "http.disconnect"}
        return counted


async def photo_body(request: Request) -> bytes:
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > visible.MOST_BYTES:
            raise HTTPException(413, "That photo is over 12 MB. Use a smaller one.")
    return bytes(data)


def routes(which) -> APIRouter:
    """Everything the page asks, for the tool that which() gives: (tool, pictures)."""
    r = APIRouter()
    tool = lambda: which()[0]  # noqa: E731

    @r.get("/state")
    def state():
        return {"version": __version__, **tool().state()}

    @r.get("/facts")
    def facts():
        return start_facts()

    @r.get("/frame")
    async def frame(since: int = 0, wait: float = 1.0):
        got = await which()[1].next(since, max(0.0, min(2.0, wait)))
        if not got:
            return Response(status_code=204, headers=BINARY)
        return Response(got[1], media_type="application/octet-stream", headers=BINARY)

    @r.post("/settings")
    def settings(body: dict = Body(...)):
        tool().set(body)
        return tool().state()

    @r.post("/marks")
    def marks(body: dict = Body(...)):
        return {"marks": tool().mark(body)}

    @r.post("/guide")
    def guide(body: dict = Body(...)):
        tool().set_guide(str(body.get("id") or "")[:20])
        return tool().state()

    # Watching -------------------------------------------------------------------------------

    @r.post("/watch")
    def watch(body: dict = Body(...)):
        t = tool()
        with t.lock:
            if body.get("do") == "start":
                if t.sensor is None:
                    raise ToolError("There is no thermal camera to watch with.")
                t.watch.begin(t.wall())
                t.wake.set()
            elif body.get("do") == "stop":
                t.watch.end(t.wall())
            else:
                raise ToolError("Choose to start or to stop.")
            return t.watch.view()

    @r.get("/series")
    def series(start: float = 0.0, marks: str = ""):
        t = tool()
        keys = [int(k) for k in marks.split(",") if k in tuple("012345678")][:9] or [0]
        with t.lock:
            return {**t.watch.series.view(keys, start), "keys": keys, "watch": t.watch.view()}

    @r.get("/series.csv")
    def series_csv():
        from .record import stamp
        t = tool()
        with t.lock:
            s, names = t.watch.series, {0: "Hottest in the picture", **t.watch.names}
            keys = sorted(s.high)
            rows = [["time_utc"] + [str(names.get(k, k)).replace(",", " ").replace('"', "") + " C" for k in keys]]
            rows += [[stamp(at)] + ["" if s.high[k][i] is None else f"{s.high[k][i]:.2f}" for k in keys] for i, at in enumerate(s.times)]
        return Response("\n".join(",".join(cell_safe(c) for c in row) for row in rows) + "\n", media_type="text/csv", headers=BINARY)

    @r.post("/board")
    def board(body: dict = Body(...)):
        t, what = tool(), body.get("do")
        with t.lock:
            if what != "again" and (t.sensor is None or t.sensor.width < 8):
                raise ToolError("This needs a camera with a picture." if t.sensor else "There is no thermal camera yet.")
            b = t.board
            if what == "cold":
                b.cold()
                t.look()
                if t.demo:
                    t.demo.press({"cool": True})
            elif what == "powered":
                b.powered(t.wall())
            elif what == "finish":
                b.finish()
            elif what == "again":
                b.again()
                if t.demo:
                    t.demo.press({"cool": True})
            else:
                raise ToolError("Choose what to do.")
            return b.view()

    @r.get("/board")
    def board_state():
        t = tool()
        with t.lock:
            return t.board.view()

    @r.get("/rise")
    def rise():
        tool().look()
        got = tool().rise()
        return Response(got, media_type="application/octet-stream", headers=BINARY) if got else Response(status_code=204, headers=BINARY)

    # Pictures --------------------------------------------------------------------------------

    def looks(body: dict) -> dict:
        """How a picture was looked at, as the page says it: the colours and the ends of the scale."""
        from .tool import PALETTES, number
        out = {}
        if body.get("palette") in PALETTES:
            out["palette"] = body["palette"]
        if body.get("lo") is not None and body.get("hi") is not None:
            out["lo"], out["hi"] = number(body["lo"], -100, 1000, "The scale"), number(body["hi"], -100, 1000, "The scale")
            if out["hi"] - out["lo"] < 0.1:
                out["hi"] = out["lo"] + 0.1
        return out

    @r.get("/pictures")
    def pictures():
        return {"pictures": tool().shelf.listing()}

    @r.post("/pictures")
    def keep(body: dict = Body(...)):
        t = tool()
        extra = looks(body)
        if body.get("board") is True:
            with t.lock:
                view = t.board.view()
                extra["spots"] = [{k: s[k] for k in ("order", "x", "y", "after", "rise", "rate", "v")} for s in view["spots"]]
        title = name(body.get("name"), "")
        ident = t.keep(title, extra=extra, photo=body.get("board") is not True)
        if body.get("board") is True:
            t.shelf.change(ident, {"says": f"{view['verdict']['title']}. {view['verdict']['text']}"[:400]})
        return {"id": ident, **t.shelf.get(ident)}

    @r.get("/pictures/{ident}")
    def picture(ident: str):
        return {"id": ident, **tool().shelf.get(ident)}

    @r.get("/pictures/{ident}/raw")
    def picture_raw(ident: str, small: bool = False):
        shelf = tool().shelf
        p = shelf.picture(ident)
        if small and p.shape[1] > 64:
            p = p[::p.shape[0] // 48, ::p.shape[1] // 64]
        return Response(packet(p, {}), media_type="application/octet-stream", headers={**BINARY, "cache-control": "private, max-age=86400"})

    @r.get("/pictures/{ident}/csv")
    def picture_csv(ident: str):
        return Response(tool().shelf.csv(ident), media_type="text/csv", headers=BINARY)

    @r.get("/pictures/{ident}/photo")
    def picture_photo(ident: str, request: Request):
        shelf = tool().shelf
        return photo_answer(shelf.photo(ident), request, bool(shelf.get(ident).get("private")))

    @r.post("/pictures/{ident}/marks")
    def picture_marks(ident: str, body: dict = Body(...)):
        return {"id": ident, **tool().shelf.mark(ident, body)}

    @r.post("/pictures/{ident}")
    def picture_change(ident: str, body: dict = Body(...)):
        from .tool import number
        shelf, changes = tool().shelf, looks(body)
        if "name" in body:
            changes["name"] = name(body["name"], shelf.get(ident)["name"])
        if "note" in body:
            changes["note"] = "".join(ch for ch in str(body["note"] or "") if ch.isprintable() or ch == "\n")[:2000]
        if "lo" in body and body["lo"] is None:
            changes["lo"] = changes["hi"] = None
        if body.get("emissivity") is not None:
            from .radiometry import reemit
            from .record import pack
            e, f = number(body["emissivity"], 0.1, 1.0, "The emissivity"), shelf.get(ident)
            again = reemit(shelf.picture(ident), f["emissivity"], f["reflected"], e, f["reflected"], f.get("band"))
            (shelf.folder / f"{ident}.bin").write_bytes(pack(again).tobytes())
            changes.update(emissivity=e, surface=str(body.get("surface") or "own")[:20], hot=round(float(again.max()), 2), cold=round(float(again.min()), 2))
            from .shelf import remeasure
            changes["marks"] = remeasure(f["marks"] or [], again)
        return {"id": ident, **shelf.change(ident, changes)}

    @r.post("/pictures/{ident}/delete")
    def picture_delete(ident: str):
        tool().shelf.delete(ident)
        return {"ok": True}

    @r.post("/pictures/{ident}/restore")
    def picture_restore(ident: str):
        tool().shelf.restore(ident)
        return {"ok": True}

    @r.get("/compare")
    def compare(a: str, b: str):
        from .shelf import compare as both
        t = tool()
        change, says = both(t.shelf.picture(a), t.shelf.picture(b), t.settings["unit"])
        return Response(packet(change, {**says, "a": t.shelf.get(a)["name"], "b": t.shelf.get(b)["name"]}), media_type="application/octet-stream", headers=BINARY)

    # Pictures a FLIR camera saved ------------------------------------------------------------------

    def flir_port() -> str:
        t = tool()
        ports = [] if t.demo else t.finder.flirs()
        return ports[0] if ports else ""

    @r.get("/import/camera")
    def import_camera():
        """What is in the camera that is plugged in, and which of it is here already."""
        from . import ptp
        port = flir_port()
        if not port:
            return {"there": False, "pictures": []}
        shelf = tool().shelf
        return {"there": True, "pictures": [{**p, "kept": bool(shelf.same(f"{p['name']} {p['size']}"))} for p in ptp.listing(port)[:1000]]}

    @r.post("/import")
    def import_some(body: dict = Body(...)):
        from . import bring, ptp
        names, t = body.get("names"), tool()
        if not isinstance(names, list) or not 1 <= len(names) <= 100 or not all(isinstance(n, str) and 0 < len(n) <= 120 for n in names):
            raise ToolError("Choose 1 to 100 pictures.")
        if body.get("from") == "camera":
            port = flir_port()
            if not port:
                raise ToolError("Plug the FLIR camera in and switch it on.")
            some = ptp.fetch(port, names)
        elif body.get("from") == "files":
            some = ((n, visible.from_files(n)) for n in names)
        else:
            raise ToolError("Choose where the pictures are.")
        return bring.several(t.shelf, some, t.settings["unit"])

    @r.post("/import/file")
    async def import_file(request: Request, name: str = ""):
        from . import bring
        data = await photo_body(request)
        t = tool()
        return await asyncio.to_thread(bring.several, t.shelf, [(name[:120] or "Picture", data)], t.settings["unit"])

    # Recordings --------------------------------------------------------------------------------

    @r.post("/record")
    def record(body: dict = Body(...)):
        t = tool()
        if body.get("do") == "start":
            return {"id": t.start_record(str(body.get("every") or "second"), name(body.get("name"), ""))}
        if body.get("do") == "stop":
            with t.lock:
                return {"id": t.recorder.end()}
        raise ToolError("Choose to start or to stop.")

    @r.get("/recordings")
    def recordings():
        return {"recordings": tool().recorder.listing()}

    @r.get("/recordings/{ident}")
    def recording(ident: str):
        return tool().recorder.outline(ident)

    @r.get("/recordings/{ident}/frame")
    def recording_frame(ident: str, i: int = 0, t: float | None = None):
        import numpy as np
        rec = tool().recorder
        if t is not None:
            i = rec.at(ident, t)
        facts, at, p = rec.one(ident, i)
        h, w = p.shape
        hot, cold = int(p.argmax()), int(p.argmin())
        return Response(packet(p, {"i": max(0, min(facts["count"] - 1, i)), "t": at, "mid": round(float(np.median(p)), 2),
                                   "hot": {"x": (hot % w + 0.5) / w, "y": (hot // w + 0.5) / h, "v": round(float(p.flat[hot]), 2)},
                                   "cold": {"x": (cold % w + 0.5) / w, "y": (cold // w + 0.5) / h, "v": round(float(p.flat[cold]), 2)}}),
                        media_type="application/octet-stream", headers=BINARY)

    @r.post("/recordings/{ident}/hottest")
    def recording_hottest(ident: str, body: dict = Body(...)):
        from .marks_rules import place
        return {"i": tool().recorder.hottest_in(ident, place("area", body))}

    @r.post("/recordings/{ident}/keep")
    def recording_keep(ident: str, body: dict = Body(...)):
        t = tool()
        i = body.get("i")
        if isinstance(i, bool) or not isinstance(i, int):
            raise ToolError("Choose a moment.")
        facts, at, p = t.recorder.one(ident, i)
        from .shelf import remeasure
        marks = remeasure(facts.get("marks") or [], p)
        kept = t.shelf.add(p, {"name": f"{facts['name']}, {time.strftime('%H:%M:%S', time.localtime(at))}", "note": "", "t": at, "sensor": facts["sensor"], "marks": marks,
                               "palette": facts.get("palette"), "emissivity": facts.get("emissivity"), "surface": "", "reflected": 22.0, "why": "recording", **looks(body)})
        return {"id": kept}

    @r.get("/recordings/{ident}/csv")
    def recording_csv(ident: str):
        rec = tool().recorder
        rec.pictures(ident)
        return StreamingResponse(rec.csv(ident), media_type="text/csv", headers=BINARY)

    @r.post("/recordings/{ident}")
    def recording_name(ident: str, body: dict = Body(...)):
        rec = tool().recorder
        rec.rename(ident, name(body.get("name"), rec.facts_of(ident)["name"]))
        return {"ok": True}

    @r.post("/recordings/{ident}/delete")
    def recording_delete(ident: str):
        tool().recorder.delete(ident)
        return {"ok": True}

    # The photo -----------------------------------------------------------------------------------

    def looks_too(request: Request) -> bool:
        passed_on = any(h in request.headers for h in ("x-forwarded-for", "forwarded", "x-real-ip"))
        return visible.may_look(request.headers.get("host", ""), request.client.host if request.client else "", passed_on)

    def photo_answer(data: bytes | None, request: Request, private: bool) -> Response:
        if not data:
            raise HTTPException(404, "There is no photo.")
        if private and not looks_too(request):
            raise HTTPException(403, "This photo is from the Inspection Camera, which is seen on the device's own screen only. Somebody there can allow other computers.")
        return Response(data, media_type=visible.picture_type(data) or "application/octet-stream", headers={**BINARY, "content-security-policy": "default-src 'none'; sandbox"})

    @r.get("/photos")
    def photos():
        if tool().demo:
            return {"photos": [{"name": "board.png", "time": time.time() - 600, "size": 0}]}
        return {"photos": visible.in_files()}

    @r.get("/photo")
    def photo(request: Request):
        p = tool().photo
        private = p.live
        data = p.data()
        return photo_answer(data, request, private or p.live)

    @r.post("/photo/pick")
    def photo_pick(request: Request, body: dict = Body(...)):
        t = tool()
        live, again = body.get("live") is True, body.get("again") is True
        if t.demo:
            t.photo.put((STATIC / "demo-board.png").read_bytes(), live, again)
        elif live:
            if not looks_too(request):
                raise HTTPException(403, "The Inspection Camera is seen on the device's own screen only. Somebody there can allow other computers.")
            if again and not t.photo.live:
                raise ToolError("Another photo was chosen in the meantime.")
            t.photo.put(visible.from_camera(), True, again)
        else:
            t.photo.put(visible.from_files(body.get("name")))
        return t.photo.view()

    @r.post("/photo")
    async def photo_put(request: Request):
        tool().photo.put(await photo_body(request))
        return tool().photo.view()

    @r.post("/photo/align")
    def photo_align(body: dict = Body(...)):
        tool().photo.set_align(body)
        return tool().photo.view()

    @r.post("/photo/remove")
    def photo_remove():
        tool().photo.remove()
        return {"ok": True}

    return r


def cell_safe(text: str) -> str:
    """A spreadsheet runs a cell that starts like a formula. A negative number is not one."""
    return "'" + text if text[:1] in "=+@\t\r" or text[:1] == "-" and not text[1:2].isdigit() else text


def create_app(state_dir: Path | None = None, finder=None, demo_only: bool = False) -> FastAPI:
    state_dir = state_dir or Path(os.environ.get("THERMAL_STATE_DIR", "state"))
    real = Tool(state_dir, finder or Finder())
    pair, made, making = (real, Pictures(real)), {}, threading.Lock()

    def demo():
        from .demo import DemoTool
        with making:
            if "tool" not in made:
                made["tool"] = DemoTool()
                made["pair"] = (made["tool"].tool, Pictures(made["tool"].tool))
            return made["pair"]

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if not demo_only:
            real.start()
        yield
        if "tool" in made:
            made["tool"].close()
        real.close()

    app = FastAPI(title="Thermal Camera", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.tool = real
    app.add_middleware(SameOrigin)

    def refused(status: int):
        async def handler(request: Request, err: Exception):
            return JSONResponse({"detail": str(err)}, status_code=status)
        return handler
    for kind, status in ((ToolError, 409), (MarkError, 400), (visible.PhotoError, 400), (ImportProblem, 409), (RecordError, 409), (ShelfError, 404)):
        app.add_exception_handler(kind, refused(status))

    app.include_router(routes(lambda: pair), prefix="/api")        # first: these are asked for all the time

    @app.get("/api/summary")
    def summary():
        return real.summary()

    app.include_router(routes(demo), prefix="/demo/api")

    @app.post("/demo/api/scene")
    def scene(body: dict = Body(...)):
        t = demo()[0]
        t.demo.press(body)
        return t.state()

    def page(request: Request, name: str) -> Response:
        text = web.page((STATIC / name).read_text(), request.cookies, theme).replace("__V__", __version__)
        return Response(text, media_type="text/html", headers={"cache-control": "no-store"})

    @app.get("/panel")
    async def panel(request: Request):
        return page(request, "panel.html")

    @app.get("/")
    async def index(request: Request):
        return page(request, "index.html")

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "version": __version__, "sensor": real.found["title"] if real.sensor and real.found else None}

    @app.get("/favicon.ico")
    async def favicon():
        return Response((STATIC / "favicon.ico").read_bytes(), media_type="image/x-icon")

    app.mount("/static/touch", StaticFiles(directory=web.TOUCH), name="touch")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


logging.getLogger("thermal").setLevel(logging.INFO)
