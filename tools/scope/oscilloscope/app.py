"""Oscilloscope: the web app behind the screen.

GET  /panel, /                      the page
GET  /api/state                     the scope, the settings, what is going on
GET  /api/facts                     what never changes: gear, limits, names, guides
GET  /api/live?since=N&mv=M         the next picture after number N, waited for up to a second; 204 when there is none.
                                    With the measurements when the page has older ones than M
POST /api/set, /api/do              settings; run, stop, single, auto, half, clear, centre
GET  /api/spectrum, /api/xy         worked out from the capture in hand
POST /api/decode                    serial, I2C or SPI out of a stopped capture
POST /api/test, /api/calibrate, /api/mask
/api/kept...                        sessions and reference traces
/api/bench...                       oscilloscopes on the network
GET  /api/csv                       the picture as numbers
GET  /api/summary                   for the launcher

/demo/api/... is the same on a pretend scope (demo.py).

A picture travels as "SCOP", the length of a piece of JSON, the JSON, and 16-bit numbers (picture.py). It is asked for
rather than pushed, so a slow screen gets fewer pictures and never old ones.

Nothing here writes to the USB scope but its own program and its settings, which are gone with the plug, so that needs no
writes switch. The keys of a scope on the network do."""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
import urllib.parse
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Body, FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from benchkit import gate, web

from . import __version__, bench
from . import uibroker_theme as theme
from .rules import Store, ToolError, choice, name, number
from .shelf import ShelfError, compare, csv, keep_reference, keep_session, open_session, reference_parts
from .tool import Tool, facts
from .usbfs import Bus

STATIC = Path(__file__).parent / "static"
BINARY = {"cache-control": "no-store", "x-content-type-options": "nosniff"}
MOST_WAITING = 12
MOST_BODY = 64 * 1024


class Pictures:
    """Lets requests wait for the next picture without a thread each."""

    def __init__(self, tool: Tool) -> None:
        self.tool, self.loop, self.waiting = tool, None, set()
        tool.listeners.append(self.tell)

    def tell(self) -> None:                   # from the scope's thread
        loop = self.loop
        if loop and self.waiting:
            try:
                loop.call_soon_threadsafe(self.wake)
            except RuntimeError:              # the server is stopping
                pass

    def wake(self) -> None:
        for f in self.waiting:
            if not f.done():
                f.set_result(None)

    async def next(self, since: int, mv: int, wait: float) -> tuple[int, bytes] | None:
        self.tool.look()
        self.loop = asyncio.get_running_loop()
        end = self.loop.time() + wait
        while True:
            got = self.tool.picture(since, mv)
            if got:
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


class Door:
    """In front of everything, as plain ASGI because pictures come through here 25 times a second: answers for the next
    picture at once, and refuses a change asked for by another site's page, or one that is far too long."""

    def __init__(self, app, live: dict) -> None:
        self.app, self.live = app, live

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            if scope["method"] == "GET" and scope["path"] in self.live:
                return await self.picture(scope, send)
            if scope["method"] not in ("GET", "HEAD"):
                headers = {k: v.decode("latin-1") for k, v in scope["headers"] if k in (b"origin", b"host")}
                if not web.same_origin(scope["method"], headers.get(b"origin"), headers.get(b"host")):
                    answer = JSONResponse({"detail": "Refused: this request came from another site's page."}, status_code=403)
                    return await answer(scope, receive, send)
                receive = self.short(receive)
        await self.app(scope, receive, send)

    async def picture(self, scope, send) -> None:
        asked = urllib.parse.parse_qs(scope["query_string"].decode("latin-1"), max_num_fields=6)

        def whole(key: str) -> int:
            text = (asked.get(key) or ["0"])[0]
            return int(text) if text.isascii() and text.isdigit() and len(text) < 13 else 0
        got = await self.live[scope["path"]]().next(whole("since"), whole("mv"), min(2.0, whole("wait") / 1000 or 1.0))
        body = got[1] if got else b""
        await send({"type": "http.response.start", "status": 200 if got else 204, "headers": [
            (b"content-type", b"application/octet-stream"), (b"cache-control", b"no-store"), (b"x-content-type-options", b"nosniff")]
            + ([(b"content-length", str(len(body)).encode())] if got else [])})
        await send({"type": "http.response.body", "body": body})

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


def routes(which) -> APIRouter:
    """Everything the page asks, for the tool that which() gives: (tool, pictures, bench)."""
    r = APIRouter()
    tool = lambda: which()[0]  # noqa: E731

    @r.get("/state")
    def state():
        t = tool()
        t.glance()
        return {"version": __version__, "writes": bool(t.demo) or gate.writes_state("scope")["on"], **t.state()}

    @r.get("/facts")
    def never_changes():
        return facts()

    @r.post("/set")
    def settings(body: dict = Body(...)):
        return tool().set(body)

    @r.post("/do")
    def do(body: dict = Body(...)):
        return tool().do(str(body.get("what") or ""))

    # Worked out from the capture ---------------------------------------------------------------

    def in_hand(t: Tool):
        if t.capture is None:
            raise ToolError("There is no signal yet.")
        return t.capture

    @r.get("/spectrum")
    def spectrum(channel: int = 0, span: float = 0.0):
        import numpy as np
        from . import spectrum as sp
        from .words import si, volts
        t = tool()
        t.look()
        t.ready()
        choice(channel, (0, 1), "The channel")
        most = number(span, 0, 48e6, "The span") or None
        with t.lock:
            c = in_hand(t)
            if not c.on[channel]:
                raise ToolError(f"Channel {channel + 1} is off.")
            lo, hi = c.span
            stop = min(hi, max(lo + 64, int(t.shown[1]))) if not t.running else hi
            m = (t.measured.get("ch") or {}).get(str(channel)) or {}
            f = (m.get("v") or {}).get("freq")
            if most is None:                  # enough for the shape of what is there: thirty harmonics, or everything
                most = f * 30 if f and m.get("steady") and f * 60 < c.rate else None
            need = min(1_500_000, int(sp.SIZE * 1.5 * max(1, c.rate / (2.6 * most) if most else 1)))
            x = np.array(c.take(channel, max(lo, stop - need), stop))
            k, rate = abs(c.k[channel]), c.rate
        got = sp.amounts(x.astype(np.float32) * np.float32(k), rate, most)
        if not got:
            raise ToolError("There are too few samples for a spectrum. Make time/div larger.")
        rms, step = got
        shaped = t.said.get("kind") in ("servo", "pwm", "square", "uart", "i2c", "spi", "digital")
        found = sp.named(sp.peaks(rms, step), step, mains=not shaped)
        xs, ys = sp.for_page(rms, step)
        return {"hz": xs, "db": ys, "peaks": [{"hz": p["hz"], "rms": p["rms"], "db": 20 * float(np.log10(p["rms"])), "name": p["name"]} for p in found],
                "says": sp.says(found, volts, lambda h: si(h, "Hz", 4)), "step": step, "span": step * (rms.size - 1), "most": rate / 2, "channel": channel}

    @r.get("/xy")
    def xy(points: int = 2000):
        import numpy as np
        t = tool()
        t.look()
        t.ready()
        with t.lock:
            c = in_hand(t)
            if not (c.on[0] and c.on[1]):
                raise ToolError("X and Y needs both channels. Switch the other one on.")
            a, b = c.clip(int(t.shown[0]), int(t.shown[1]))
            step = max(1, (b - a) // max(200, min(4000, points)))
            x, y = c.volts(0, a, b)[::step], c.volts(1, a, b)[::step]
        return {"x": [round(float(v), 4) for v in x], "y": [round(float(v), 4) for v in y]} if np.size(x) else {"x": [], "y": []}

    @r.post("/decode")
    def decoding(body: dict = Body(...)):
        from . import decode
        t = tool()
        kind = body.get("kind")
        if kind is not None:
            choice(kind, ("uart", "i2c", "spi"), "The bus")
        o = body.get("options") if isinstance(body.get("options"), dict) else {}
        options = {}
        if o.get("baud") is not None:
            options["baud"] = int(number(o["baud"], 50, 5_000_000, "The baud rate"))
        if o.get("format") is not None:
            options["format"] = choice(o["format"], decode.FORMATS, "The format")
        if o.get("invert") is not None:
            options["invert"] = o["invert"] is True
        if o.get("mode") is not None:
            options["mode"] = choice(o["mode"], (0, 1, 2, 3), "The mode")
        options["swap"] = o.get("swap") is True
        options["channel"] = choice(o.get("channel", 0), (0, 1), "The channel")
        t.ready()
        with t.lock:
            c = in_hand(t)
            t.stop()
            t.wake.set()
            lo, hi = c.span
            middle, half = int((t.shown[0] + t.shown[1]) / 2), max(1_000_000, int(t.shown[1] - t.shown[0]) // 2)
            a, b = max(lo, middle - half), min(hi, middle + half)
            wires = [decode.digital(c.take(ch, a, b), c.rate, f"Channel {ch + 1}")[0] if c.on[ch] else None for ch in (0, 1)]
            zero, rate = (a - c.trig) / c.rate, c.rate
        if kind == "uart" or sum(1 for w in wires if w) == 1:
            for w in wires:
                if w:
                    decode.after_a_pause(w)
        ns = decode.shorten(wires, int((b - a) / rate * 1e9), 40_000)
        if kind is None:
            got = decode.guess(wires, ns)
            if not got and any(w and w.rests and decode.steady(w) for w in wires):
                return {"kind": None, "says": "An even square wave: a clock or PWM, and no data in it.", "more_says": "Put the probe on a data line, or capture while something is sent.",
                        "items": [], "text": "", "tone": "warn"}
            if not got:
                return {"kind": None, "says": "This does not look like serial, I2C or SPI.", "more_says": "Capture while something is sent, or choose the bus if you know it.", "items": [], "text": "", "tone": "warn"}
            kind, options, result = got["kind"], {**options, **got["options"]}, got["result"]
        else:
            result = decode.run(kind, wires, ns, options)
        items = [{**i, "t0": zero + i["t0"] * 1e-9, "t1": zero + i["t1"] * 1e-9} for i in result["items"][:4000]]
        slow = result.get("baud") and rate / result["baud"] < 5
        return {"kind": kind, "options": options, "says": result["says"] + (" There are too few samples in each bit: make time/div smaller and capture again." if slow else ""),
                "tone": result["tone"], "text": result["text"], "items": items, "more": len(result["items"]) > 4000,
                **{k: result[k] for k in ("baud", "format", "inverted", "mode") if k in result}}

    # Tests and calibration ----------------------------------------------------------------------

    @r.post("/test")
    def test(body: dict = Body(...)):
        from .guides import Test
        t = tool()
        with t.lock:
            if body.get("id") is None:
                if t.test:
                    t.settings, t.test = t.test.before, None
                    if t.demo:
                        t.demo.for_test(None)
                    t.dc = [0.0, 0.0]
                    t.running, t.single = True, False
                    t._touched()
                return t.state()
            if not t.found:
                raise ToolError("There is no oscilloscope connected.")
            before = t.test.before if t.test else None
            one = Test(str(body["id"])[:20], body.get("options") if isinstance(body.get("options"), dict) else {}, t)
            one.before = before or one.before
            t.test, t.settings, t.dc = one, one.settings(t.settings), [0.0, 0.0]
            t.running, t.single, t.mask = True, False, None
            if t.demo:
                t.demo.for_test(one)
            t._touched()
        return t.state()

    @r.post("/calibrate")
    def calibrate(body: dict = Body(...)):
        from . import guides
        t, what = tool(), body.get("do")
        if what == "zero":
            t.begin("Finding the zero", guides.zero)
        elif what == "gain":
            ch = choice(body.get("channel", 0), (0, 1), "The channel")
            real = number(body.get("volts"), -500, 500, "The voltage")
            if abs(real) < 0.05:
                raise ToolError("Use a voltage well away from zero, such as a fresh battery.")
            t.begin("Measuring the voltage", guides.gain(ch, real))
        elif what == "forget":
            guides.forget(t)
        else:
            raise ToolError("Choose what to calibrate.")
        return t.state()

    # The mask -----------------------------------------------------------------------------------

    @r.get("/mask")
    def mask_shape():
        t = tool()
        with t.lock:
            return t.mask.shape() if t.mask else {"bands": {}}

    @r.post("/mask")
    def mask(body: dict = Body(...)):
        from .mask import Mask
        t, what = tool(), body.get("do")
        with t.lock:
            if what == "make":
                across = number(body.get("across", 0.1), 0, 2, "The room to the side") * t.settings["tdiv"]
                room = number(body.get("updown", 0.3), 0.02, 4, "The room up and down")
                ident = body.get("ref")
                if ident:
                    f = t.shelf.get(str(ident))
                    if f["kind"] != "ref":
                        raise ToolError("Choose a reference trace.")
                    about, parts, view = f["traces"], reference_parts(f, t.shelf.data(str(ident))), (f["t0"], f["t1"])
                    t.settings["tdiv"], t.settings["pos"] = f["view"]["tdiv"], f["view"]["pos"]
                else:
                    if not t.facts.get("traces"):
                        raise ToolError("There is no picture to make the band from.")
                    about, parts, view = t.facts["traces"], t.traces, (t.facts["t0"], t.facts["t1"])
                t.mask = Mask(about, parts, view, across, {tr["ch"]: room * t.settings["ch"][tr["ch"]]["vdiv"] for tr in about}, t.wall())
                t.mask.halt = body.get("halt") is True
                t.running, t.single = bool(t.found), False
                t._touched()
            elif what == "off":
                t.mask = None
                t._touched()
            elif t.mask is None:
                raise ToolError("There is no mask. Make one from a good signal first.")
            elif what == "halt":
                t.mask.halt = body.get("on") is True
                t.rev += 1
            elif what == "clear":
                t.mask.clear()
                t.rev += 1
            else:
                raise ToolError("Choose what to do.")
        return t.state()

    # Kept ----------------------------------------------------------------------------------------

    @r.get("/kept")
    def kept():
        return {"items": tool().shelf.listing()}

    @r.post("/kept")
    def keep(body: dict = Body(...)):
        t = tool()
        title = name(body.get("name"), t.said.get("title", "").rstrip(".")[:50] or "Capture")
        ident = keep_reference(t, title) if body.get("kind") == "ref" else keep_session(t, title, name(body.get("note")))
        if body.get("kind") == "ref" and body.get("show") is not False:
            try:
                t.shelf.change(ident, {"shown": True})
            except ShelfError:
                pass
            t.rev += 1
        return {"id": ident, **t.shelf.get(ident)}

    @r.get("/kept/{ident}/trace")
    def trace(ident: str):
        """A reference's numbers, in the form of a picture."""
        import json
        import struct
        f = tool().shelf.get(ident)
        if f["kind"] != "ref":
            raise ShelfError("That is not a reference trace.")
        head = json.dumps({"traces": f["traces"], "name": f["name"]}, separators=(",", ":")).encode()
        head += b" " * (-len(head) % 4)
        return Response(struct.pack("<4sI", b"SCOP", len(head)) + head + tool().shelf.data(ident), media_type="application/octet-stream", headers=BINARY)

    @r.get("/kept/{ident}/compare")
    def against(ident: str):
        t = tool()
        return {"ch": compare(t.shelf.get(ident), t.shelf.data(ident), t)}

    @r.post("/kept/{ident}")
    def change_kept(ident: str, body: dict = Body(...)):
        t, changes = tool(), {}
        if "name" in body:
            changes["name"] = name(body["name"], t.shelf.get(ident)["name"])
        if "note" in body:
            changes["note"] = name(body["note"])
        if "shown" in body:
            changes["shown"] = body["shown"] is True
        out = t.shelf.change(ident, changes)
        t.rev += 1
        return out

    @r.post("/kept/{ident}/open")
    def open_kept(ident: str):
        t = tool()
        open_session(t, ident)
        return t.state()

    @r.post("/kept/{ident}/delete")
    def delete(ident: str):
        tool().shelf.delete(ident)
        tool().rev += 1
        return {"ok": True}

    @r.post("/kept/{ident}/restore")
    def restore(ident: str):
        tool().shelf.restore(ident)
        return {"ok": True}

    @r.get("/csv")
    def numbers():
        lines = csv(tool())
        first = next(lines)                   # so that what is wrong is said before the answer begins

        def all_of_it():
            yield first
            yield from lines
        return StreamingResponse(all_of_it(), media_type="text/csv", headers=BINARY)

    # Oscilloscopes on the network ------------------------------------------------------------------

    many = lambda: which()[2]()  # noqa: E731

    @r.get("/bench")
    def scopes():
        return {"scopes": many().listing()}

    @r.post("/bench")
    def add_scope(body: dict = Body(...)):
        return many().add(body)

    @r.post("/bench/find")
    def find_scopes():
        if tool().demo:
            return {"found": [{"host": s["host"], "name": s["name"]} for s in many().listing()]}
        return {"found": bench.discover()}

    @r.get("/bench/{ident}")
    def scope_status(ident: str):
        return many().status(ident)

    @r.get("/bench/{ident}/screen")
    def scope_screen(ident: str):
        got, kind = many().screen(ident)
        return Response(got, media_type=kind, headers={**BINARY, "content-security-policy": "default-src 'none'; sandbox"})

    @r.get("/bench/{ident}/measure")
    def scope_measures(ident: str, channel: int = 1):
        return {"v": many().measures(ident, channel)}

    @r.post("/bench/{ident}/read")
    def scope_read(ident: str, body: dict = Body(...)):
        asked = body.get("channels")
        if not isinstance(asked, list) or not all(isinstance(c, int) for c in asked):
            raise ToolError("Choose a channel.")
        c = many().waveform(ident, asked[:2], body.get("deep") is True)
        t = tool()
        t.open_capture(c, bench.view_for(c) if body.get("fit") is not False else None)
        return t.state()

    @r.post("/bench/{ident}/press")
    def scope_press(ident: str, body: dict = Body(...)):
        return many().press(ident, str(body.get("key") or ""))

    @r.post("/bench/{ident}/remove")
    def scope_remove(ident: str):
        many().remove(ident)
        return {"ok": True}

    return r


def create_app(state_dir: Path | None = None, bus=None, demo_only: bool = False, demo_rests: float = 120.0) -> FastAPI:
    state_dir = state_dir or Path(os.environ.get("SCOPE_STATE_DIR", "state"))
    real = Tool(state_dir, bus or Bus())
    real.bench = bench.Bench(Store(state_dir))
    pair, made, making = (real, Pictures(real), lambda: real.bench), {}, threading.Lock()

    def demo():
        from .demo import Demo
        with making:
            made["used"] = time.monotonic()
            if "demo" not in made:
                d = made["demo"] = Demo()
                made["pair"] = (d.tool, Pictures(d.tool), d.bench)
                threading.Thread(target=tidy, args=(d,), daemon=True, name="demo-tidy").start()
            return made["pair"]

    def tidy(d) -> None:
        """A demo that everybody has left gives its memory back: its drawn signals are larger than the tool."""
        while made.get("demo") is d:
            time.sleep(min(15.0, demo_rests / 4))
            with making:
                if made.get("demo") is d and time.monotonic() - made["used"] > demo_rests:
                    del made["demo"], made["pair"]
                    d.close()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if not demo_only:
            real.start()
        yield
        with making:
            last = made.pop("demo", None)
        if last:
            last.close()
        real.close()

    app = FastAPI(title="Oscilloscope", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.tool, app.state.demo = real, demo
    app.add_middleware(Door, live={"/api/live": lambda: pair[1], "/demo/api/live": lambda: demo()[1]})

    def refused(status: int):
        async def handler(request: Request, err: Exception):
            return JSONResponse({"detail": str(err)}, status_code=status)
        return handler
    for kind, status in ((ToolError, 409), (ShelfError, 409), (gate.WritesOff, 403)):
        app.add_exception_handler(kind, refused(status))

    @app.get("/api/summary")
    def summary():
        return real.summary()

    app.include_router(routes(lambda: pair), prefix="/api")
    app.include_router(routes(demo), prefix="/demo/api")

    @app.post("/demo/api/scene")
    def scene(body: dict = Body(...)):
        t = demo()[0]
        t.demo.press(body)
        return t.state()

    def page(request: Request) -> Response:
        text = web.page((STATIC / "panel.html").read_text(), request.cookies, theme, desk=request.url.path == "/").replace("__V__", __version__)
        return Response(text, media_type="text/html", headers={"cache-control": "no-store"})

    @app.get("/panel")
    async def panel(request: Request):
        return page(request)

    @app.get("/")
    async def index(request: Request):
        return page(request)

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "version": __version__, "scope": real.found["name"] if real.found else None}

    @app.get("/favicon.ico")
    async def favicon():
        return Response((STATIC / "favicon.ico").read_bytes(), media_type="image/x-icon")

    app.mount("/static/touch", StaticFiles(directory=web.TOUCH), name="touch")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


logging.getLogger("scope").setLevel(logging.INFO)
