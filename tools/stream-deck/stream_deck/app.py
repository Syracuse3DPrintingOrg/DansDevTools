"""The Stream Deck tool's page and API.

GET  /                 the page: the keys and their editor, and the settings
GET  /healthz          ok while the service runs (a deck need not be plugged in)
GET  /api/status       the deck, what it shows, the last problem
GET  /api/summary      the line on the launcher's tile
GET, POST /api/settings   brightness, dimming and turn
GET  /api/editor       a page of keys for a deck size: what is on each key, and the picture of it
POST /api/editor       one change to it (layout.Layouts.change). It is on the deck at once, and can be taken back
GET  /api/library      everything that can be put on a key
GET  /api/icons        icons by a word
POST /api/images       a picture of the person's own, for a key
GET  /api/faces/<id>.png  a key as the deck shows it, drawn by the same code

The deck itself is driven by controller.Controller in a thread of its own, and world.World looks at the device.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import threading
from collections import OrderedDict
from contextlib import asynccontextmanager
from dataclasses import astuple
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from benchkit import web

from . import __version__, layout, render
from .icons import MOST_IMAGE_BYTES, IconError, Icons
from .settings import Settings, SettingsError, Status
from .uibroker_theme import color_scheme, html_attrs
from .world import World

STATIC = Path(__file__).parent / "static"
FACE = 144                       # pixels of a key's picture on the page
DEFAULT_SIZE = 15


class Faces:
    """The looks that the page has been told of, by a short name, so that it can fetch their pictures."""

    def __init__(self, icons: Icons) -> None:
        self.icons, self.looks, self.pictures, self.lock = icons, OrderedDict(), OrderedDict(), threading.Lock()

    def name(self, look: render.Look) -> str:
        ident = hashlib.sha256(repr(astuple(look)).encode()).hexdigest()[:16]
        with self.lock:
            self.looks[ident] = look
            self.looks.move_to_end(ident)
            while len(self.looks) > 3000:
                self.looks.popitem(last=False)
        return ident

    def png(self, ident: str) -> bytes | None:
        with self.lock:
            look, had = self.looks.get(ident), self.pictures.get(ident)
        if had or look is None:
            return had
        out = io.BytesIO()
        render.face(look, FACE, self.icons).save(out, "PNG")
        with self.lock:
            self.pictures[ident] = out.getvalue()
            while len(self.pictures) > 400:
                self.pictures.popitem(last=False)
        return out.getvalue()


def create_app(settings: Settings | None = None, drive: bool = True, world: World | None = None) -> FastAPI:
    settings = settings or Settings()
    status, world = Status(), world or World()
    state = settings.path.parent
    icons = Icons(state / "images", world.device.logo)
    layouts, faces = layout.Layouts(state / "layouts.json", icons), Faces(icons)
    world.on_tools = icons.load_logos

    @asynccontextmanager
    async def lifespan(_app):
        controller = None
        if drive:
            from .controller import Controller
            world.start()
            controller = Controller(settings, status, world, layouts, icons)
            controller.start()
        yield
        if controller:
            await asyncio.to_thread(controller.stop)
            await asyncio.to_thread(world.stop)

    app = FastAPI(title="Stream Deck", version=__version__, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.status, app.state.world, app.state.layouts, app.state.icons = status, world, layouts, icons
    # The shared touch kit, before /static so that mount does not catch it.
    app.mount("/static/touch", StaticFiles(directory=web.TOUCH), name="touch")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def origin_guard(request: Request, call_next):
        if not web.same_origin(request.method, request.headers.get("origin"), request.headers.get("host")):
            return JSONResponse({"detail": "Refused: this request came from another site's page."}, status_code=403)
        return await call_next(request)

    for kind, code in ((layout.Stale, 409), (layout.LayoutError, 400), (IconError, 400), (SettingsError, 400)):
        def refused(request: Request, err: Exception, code=code):
            return JSONResponse({"detail": str(err)}, status_code=code)
        app.add_exception_handler(kind, refused)

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "version": __version__}

    @app.get("/favicon.ico")
    async def favicon():
        return Response((STATIC / "favicon.ico").read_bytes(), media_type="image/x-icon", headers={"cache-control": "max-age=86400"})

    @app.get("/")
    async def index(request: Request):
        text = (STATIC / "index.html").read_text()
        text = text.replace('<html lang="en"', f'<html lang="en" {html_attrs(request.cookies)}', 1)
        text = text.replace('content="light dark"', f'content="{color_scheme(request.cookies)}"', 1)
        text = text.replace("__V__", __version__)
        return Response(text, media_type="text/html", headers={"cache-control": "no-store"})

    # How it is ----------------------------------------------------------------------------------

    @app.get("/api/status")
    async def get_status():
        return {"version": __version__, **status.get(), "launcher": world.device.launcher}

    @app.get("/api/summary")
    async def summary():
        s = status.get()
        deck = s["deck"]
        if s["problem"]:
            return {"text": str(s["problem"]), "tone": "bad" if deck else "warn"}
        return {"text": f"{deck['type']}, {deck['keys']} keys" if deck else "No deck plugged in", "tone": "ok" if deck else ""}

    @app.get("/api/settings")
    async def get_settings():
        return settings.get()

    @app.post("/api/settings")
    def set_settings(body: dict = Body(...)):
        return settings.save(body)

    # The editor -------------------------------------------------------------------------------------

    def slots_of(size: int | None) -> int:
        deck = status.get()["deck"]
        size = size or (deck["keys"] if deck else DEFAULT_SIZE)
        if size not in layout.SIZES:
            raise layout.LayoutError("There is no such deck.")
        return size

    def shown(size: int, place: str, page: int) -> dict:
        """A page of keys, ready to be shown."""
        world.want_all()
        now, pages = world.now(), layouts.pages(size)
        if not layout.PLACE.match(place) or not layouts.exists(size, place, now):
            place, page = "home", 0
        keys, asked, auto = layouts.page(size, place, now)
        laid, page, many = layout.lay(place, keys, size, page, now, pages, icons, asked)
        cells = []
        for k in laid:
            kept = keys[k.index] if k.index is not None and k.index < len(keys) else None
            cells.append({"at": k.index, "key": kept, "face": "" if k.look.blank else faces.name(k.look), "label": k.look.label, "detail": k.look.detail, "hold": k.look.hold,
                          "goes": k.action[1] if k.action[:1] == ("go",) else f"tool:{k.action[1]}" if k.action[:1] == ("open",) and layouts.exists(size, f"tool:{k.action[1]}", now) else ""})
        pic = lambda icon: faces.name(render.Look(icon=icon, tone="nav", show="icon", version=icons.version(icon)))  # noqa: E731
        places = [{"id": "home", "name": "Home", "icon": "house", "auto": "home" not in pages}]
        places += [{"id": f"tool:{t['name']}", "name": t["title"], "icon": f"tool:{t['name']}", "auto": f"tool:{t['name']}" not in pages} for t in now.tools if layouts.exists(size, f"tool:{t['name']}", now)]
        places += [{"id": i, "name": p["name"], "icon": p.get("icon", "folder"), "auto": False} for i, p in pages.items() if i.startswith("page:")]
        return {"rev": layouts.rev, "size": size, "columns": layout.SIZES[size][0], "rows": layout.SIZES[size][1], "sizes": list(layout.SIZES), "place": place, "page": page, "pages": many,
                "auto": auto, "own": place.startswith("page:"), "undo": len(layouts.before), "cells": cells, "places": [{**p, "face": pic(p["icon"])} for p in places]}

    @app.get("/api/editor")
    def editor(size: int | None = None, place: str = "home", page: int = 0):
        return shown(slots_of(size), place, page)

    @app.post("/api/editor")
    def edit(body: dict = Body(...)):
        size, place, page = body.get("size"), body.get("place"), body.get("page")
        if isinstance(size, bool) or not isinstance(size, int):
            raise layout.LayoutError("There is no such deck.")
        next_ = layouts.change(slots_of(size), body, world.now())
        world.changed.set()
        return shown(size, next_.get("place") or (place if isinstance(place, str) else "home"), next_.get("page", page if isinstance(page, int) and not next_.get("place") else 0))

    @app.get("/api/library")
    def library(size: int | None = None):
        """What can be put on a key, in groups, each with how it would look now."""
        world.want_all()
        slots, now = slots_of(size), world.now()
        pages = layouts.pages(slots)

        def item(key: dict, text: str = "") -> dict:
            look, _ = layout.look_of(key, now, pages, icons)
            return {"key": key, "name": look.big and layout.DEVICE["clock"][0] or look.label, "text": text or look.detail, "face": faces.name(look)}
        groups = [{"name": "Tools", "icon": "app-window", "items": [item({"do": "tool", "tool": t["name"], "was": t["title"]}, "Opens it on the screen") for t in now.tools]}]
        for t in now.tools:
            offered = layout.automatic(f"tool:{t['name']}", now)
            if offered:
                groups.append({"name": t["title"], "icon": f"tool:{t['name']}", "items": [item(k, "Has to be held" if o.get("hold") is True else "") for k, o in zip(offered, now.offered(t["name"]))]})
        ways = [("home", "Home")] + [(f"tool:{t['name']}", t["title"]) for t in now.tools if layouts.exists(slots, f"tool:{t['name']}", now)] + [(i, p["name"]) for i, p in pages.items() if i.startswith("page:")]
        groups.append({"name": "Pages", "icon": "folder", "items": [item({"do": "page", "page": i, "was": n}, "Shows its keys on the deck") for i, n in ways]})
        groups.append({"name": "This Device", "icon": "cpu", "items": [item({"do": "device", "what": w}, d[3]) for w, d in layout.DEVICE.items()]})
        return {"groups": [g for g in groups if g["items"]], "tones": [{"id": t, "colour": "#%02x%02x%02x" % c[0]} for t, c in render.TONES.items()]}

    @app.get("/api/icons")
    def find_icons(q: str = "", tone: str = "neutral"):
        names = icons.find(q[:60]) if q.strip() else [*icons.images()[:60], *(f"tool:{t['name']}" for t in world.now().tools)]
        tone = tone if tone in render.TONES else "neutral"
        return {"icons": [{"name": n, "face": faces.name(render.Look(icon=n, tone=tone, show="icon", version=icons.version(n)))} for n in names]}

    @app.post("/api/images")
    async def add_image(request: Request):
        data = bytearray()
        async for part in request.stream():
            data += part
            if len(data) > MOST_IMAGE_BYTES:
                raise HTTPException(413, "That picture is over 8 MB. Use a smaller one.")
        return {"icon": await asyncio.to_thread(icons.keep, bytes(data), layouts.used_images())}

    @app.get("/api/faces/{ident}.png")
    def face(ident: str):
        png = faces.png(ident)
        if not png:
            raise HTTPException(404, "That key looks different now.")
        return Response(png, media_type="image/png", headers={"cache-control": "private, max-age=86400, immutable", "x-content-type-options": "nosniff"})

    return app
