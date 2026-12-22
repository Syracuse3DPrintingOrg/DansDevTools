"""The media controller: a Now Playing tab with a volume dial, and a Browse tab, through Home Assistant.

GET  /api/state        what is playing, the shelves' names, the connection, the writes switch
GET  /api/summary      the line on the launcher's tile
GET  /api/shelf/<n>    what is on a shelf
GET  /api/art          the cover, fetched from Home Assistant
POST /api/act          {"op": "play_pause" | "next" | "previous" | "forward" | "back" | "mute"}
                       {"op": "turn", "clicks": n}   the dial: up is positive
POST /api/play         {"shelf": n, "id": id, "shuffle": bool, "confirm": token}
GET  /api/deck, POST /api/deck   keys for a Stream Deck
GET  /api/config, POST /api/config
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from benchkit import gate, web
from benchkit.ha import CallError, HomeAssistant

from . import __version__, config, view
from . import uibroker_theme as theme

STATIC = Path(__file__).parent / "static"
TOOL = "media"
SKIPS = {"next": "Next", "previous": "Previous", "forward": "Forward 30 s", "back": "Back 30 s"}
PLAYER_SKIP = {"next": "media_next_track", "previous": "media_previous_track"}
JUMP = 30
ART_BYTES = 4 * 1024 * 1024
ART_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
log = logging.getLogger("media")


class Media:
    def __init__(self, state_dir: Path, ha_factory=HomeAssistant) -> None:
        self.path = state_dir / "media.toml"
        self.ha_factory = ha_factory
        self.ha: HomeAssistant | None = None
        self.confirms = gate.Confirmations()
        self.target: tuple[float, float] | None = None   # the volume asked for, and when
        self.lock = asyncio.Lock()
        self.text, self.cfg, self.problem = "", None, ""
        self.load()

    def load(self) -> None:
        self.cfg, self.problem = None, ""
        try:
            self.text = self.path.read_text()
            self.cfg = config.parse(self.text)
        except FileNotFoundError:
            self.text, self.problem = "", "Not set up yet. Choose a player on the Configuration page."
        except config.ConfigError as err:
            self.problem = f"The configuration has a problem: {err}"

    @staticmethod
    def url() -> str:
        url = web.secret(TOOL, "url").rstrip("/")
        parts = urlsplit(url)
        return url if parts.scheme in ("http", "https") and parts.hostname and not parts.query else ""

    async def connect(self) -> None:
        await self.close()
        if not self.cfg:
            return
        if not self.url():
            self.problem = "Home Assistant's address is not set (ddt secret media <device> url)."
            return
        self.ha = self.ha_factory(self.url(), web.secret(TOOL, "ha-token"), config.entities(self.cfg),
                                  lambda changed: None)
        self.ha.start()

    async def close(self) -> None:
        if self.ha is not None:
            await self.ha.stop()
            self.ha = None

    def states(self) -> dict:
        return self.ha.states if self.ha and self.ha.status["connected"] else {}

    def now(self) -> dict:
        return view.playing(self.cfg, self.states()) if self.cfg else view.playing({"player": "", "summary": "x"}, {})

    def snapshot(self) -> dict:
        now = self.now()
        art = now.pop("art")
        now.pop("volume_entity")
        status = self.ha.status if self.ha else {"connected": False, "error": self.problem or "Not connected"}
        return {"version": __version__, "now": now, "art": art if art.startswith("/") else "",
                "shelves": [s["name"] for s in (self.cfg or {}).get("shelves", [])],
                "connected": status["connected"], "problem": self.problem or status["error"],
                "writes": gate.writes_state(TOOL)["on"]}

    # Acting ------------------------------------------------------------------------

    def ready(self) -> HomeAssistant:
        try:
            gate.require_writes(TOOL)
        except gate.WritesOff as err:
            raise HTTPException(403, str(err)) from None
        if not self.cfg:
            raise HTTPException(409, self.problem)
        if self.ha is None or not self.ha.status["connected"]:
            raise HTTPException(503, "Home Assistant is not connected")
        return self.ha

    async def call(self, domain: str, service: str, entity: str, data: dict | None = None) -> None:
        try:
            await self.ready().call(domain, service, entity, data)
        except CallError as err:
            raise HTTPException(502, f"Home Assistant: {err}") from None

    async def script(self, entity: str, variables: dict | None = None) -> None:
        # script.turn_on returns at once; a skip or a pick can take the script half a minute.
        await self.call("script", "turn_on", entity, {"variables": variables} if variables else {})

    async def act(self, op: str, clicks) -> dict:
        self.ready()
        now, scripts = self.now(), self.cfg["scripts"]
        if op == "turn":
            return await self.turn(clicks)
        if op == "mute":
            if not now["volume_entity"].startswith("media_player.") or not config.ENTITY.match(now["volume_entity"]):
                raise HTTPException(409, "Nothing is playing that can be muted")
            await self.call("media_player", "volume_mute", now["volume_entity"], {"is_volume_muted": not now["muted"]})
        elif op == "play_pause":
            await (self.script(scripts["play_pause"]) if scripts else
                   self.call("media_player", "media_play_pause", self.cfg["player"]))
        elif op in SKIPS:
            if scripts:
                await self.script(scripts["skip"], {"what": op, "seconds": JUMP})
            elif op in PLAYER_SKIP:
                await self.call("media_player", PLAYER_SKIP[op], self.cfg["player"])
            else:
                await self.jump(JUMP if op == "forward" else -JUMP)
        else:
            raise HTTPException(400, "Unknown action")
        return {"ok": True}

    async def jump(self, seconds: int) -> None:
        a = (self.states().get(self.cfg["player"]) or {}).get("a") or {}
        at = a.get("media_position")
        if not isinstance(at, (int, float)):
            raise HTTPException(409, "This player does not say where it is, so it cannot jump")
        try:
            from datetime import datetime
            since = time.time() - datetime.fromisoformat(str(a.get("media_position_updated_at"))).timestamp()
        except ValueError:
            since = 0.0
        playing = (self.states().get(self.cfg["player"]) or {}).get("s") == "playing"
        want = at + (max(0.0, since) if playing else 0.0) + seconds
        length = a.get("media_duration")
        if isinstance(length, (int, float)) and length > 2:
            want = min(want, length - 2)
        await self.call("media_player", "media_seek", self.cfg["player"], {"seek_position": round(max(0.0, want), 1)})

    async def turn(self, clicks) -> dict:
        if isinstance(clicks, bool) or not isinstance(clicks, int) or not 1 <= abs(clicks) <= 60:
            raise HTTPException(400, "clicks is a whole number, up to 60 either way")
        async with self.lock:
            now = self.now()
            if now["volume"] is None:
                raise HTTPException(409, "Nothing is on that has a volume")
            # A turn that comes before the last one shows in Home Assistant carries on from it.
            base = now["volume"]
            if self.target and time.monotonic() - self.target[1] < 1.5:
                base = self.target[0]
            want = round(view.turn(base, now["volume_max"], clicks, self.cfg["click"]) * 2) / 2
            if self.cfg["scripts"]:
                await self.script(self.cfg["scripts"]["volume"], {"level": want})
            else:
                await self.call("media_player", "volume_set", self.cfg["player"], {"volume_level": want / 100})
            self.target = (want, time.monotonic())
            return {"ok": True, "volume": want}

    async def play(self, shelf, ident, shuffle: bool, confirm: str) -> dict:
        self.ready()
        shelves = view.shelves(self.cfg, self.states())
        if isinstance(shelf, bool) or not isinstance(shelf, int) or not 0 <= shelf < len(shelves):
            raise HTTPException(404, "There is no such shelf")
        item = next((i for i in shelves[shelf]["items"] if i["id"] == ident), None)
        if item is None:
            raise HTTPException(404, "That is no longer on the shelf")
        now = self.now()
        action = {"play": ident, "shelf": shelf, "shuffle": shuffle}
        if now["kind"] == "tv" and now["state"] != "off" and not self.confirms.redeem(confirm, action):
            return {"confirm": self.confirms.issue(action), "says": f"The TV is in use. Play {item['title']} instead?"}
        await self.script(self.cfg["shelves"][shelf]["script"], {"media_id": ident, "shuffle": shuffle})
        log.info("play %s from %s", item["title"], shelves[shelf]["name"])
        return {"ok": True, "says": f"Starting {item['title']}"}

    async def art(self) -> Response:
        path = self.now()["art"]
        base = self.url()
        # Only pictures Home Assistant serves itself; an address elsewhere is not fetched.
        if not base or not path.startswith("/") or path.startswith("//"):
            raise HTTPException(404, "No cover")
        try:
            async with httpx.AsyncClient(timeout=8, follow_redirects=False) as client, \
                    client.stream("GET", urljoin(base, path)) as r:
                kind = r.headers.get("content-type", "").split(";")[0].strip().lower()
                if r.status_code != 200 or kind not in ART_TYPES:
                    raise HTTPException(404, "No cover")
                data = b""
                async for chunk in r.aiter_bytes():
                    data += chunk
                    if len(data) > ART_BYTES:
                        raise HTTPException(404, "The cover is too big")
        except (httpx.HTTPError, httpx.InvalidURL):
            raise HTTPException(404, "No cover") from None
        return Response(data, media_type=kind, headers={"cache-control": "private, max-age=600",
                                                        "x-content-type-options": "nosniff"})

    # Stream Deck -------------------------------------------------------------------

    def deck(self) -> dict:
        now = self.now()
        level = "" if now["volume"] is None else f"{now['volume']:g}"
        pictures = {"previous": "skip-back", "play_pause": "pause" if now["state"] == "playing" else "play", "next": "skip-forward", "volume_down": "volume-1", "volume_up": "volume-2", "mute": "volume-x"}
        key = lambda i, label, detail="", state="action", tone="neutral": {  # noqa: E731
            "icon": pictures[i], "id": i, "label": label, "tone": tone, "detail": detail, "state": state}
        return {"title": "Media", "keys": [
            key("previous", "Previous"),
            key("play_pause", "Pause" if now["state"] == "playing" else "Play", now["title"][:24],
                "on" if now["state"] == "playing" else "off", "plug"),
            key("next", "Next"), key("volume_down", "Quieter", level), key("volume_up", "Louder", level),
            key("mute", "Mute", "", "on" if now["muted"] else "off", "heat")]}

    async def save(self, text: str) -> dict:
        try:
            gate.require_writes(TOOL)
            config.parse(text)
        except gate.WritesOff as err:
            raise HTTPException(403, str(err)) from None
        except config.ConfigError as err:
            raise HTTPException(400, str(err)) from None
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(text)
        os.replace(tmp, self.path)
        self.load()
        await self.connect()
        return {"ok": True}


def create_app(state_dir: Path | None = None, ha_factory=HomeAssistant) -> FastAPI:
    state_dir = state_dir or Path(os.environ.get("MEDIA_STATE_DIR", "state"))
    state_dir.mkdir(parents=True, exist_ok=True)
    media = Media(state_dir, ha_factory)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await media.connect()
        yield
        await media.close()

    app = FastAPI(title="Media", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    app.state.media = media
    app.mount("/static/touch", StaticFiles(directory=web.TOUCH), name="touch")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def origin_guard(request: Request, call_next):
        if not web.same_origin(request.method, request.headers.get("origin"), request.headers.get("host")):
            return JSONResponse({"detail": "Refused: this request came from another site's page."}, status_code=403)
        return await call_next(request)

    def page(name: str, request: Request, desk: bool = False) -> Response:
        text = web.page((STATIC / name).read_text(), request.cookies, theme, desk=desk).replace("__V__", __version__)
        return Response(text, media_type="text/html", headers={"cache-control": "no-store"})

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "version": __version__, "home_assistant": bool(media.ha and media.ha.status["connected"])}

    @app.get("/favicon.ico")
    async def favicon():
        return Response((STATIC / "favicon.ico").read_bytes(), media_type="image/x-icon")

    @app.get("/")
    async def index(request: Request):
        """The player for a computer: what is playing beside what there is to play."""
        return page("panel.html", request, desk=True)

    @app.get("/configuration")
    async def configuration(request: Request):
        return page("index.html", request)

    @app.get("/panel")
    async def panel(request: Request):
        return page("panel.html", request)

    @app.get("/api/state")
    async def state():
        return media.snapshot()

    @app.get("/api/summary")
    async def summary():
        now, s = media.now(), media.snapshot()
        if not s["connected"]:
            return {"text": "Not set up yet" if not media.cfg else "No answer from Home Assistant", "tone": "warn"}
        said = {"playing": "Playing", "paused": "Paused", "on": "On"}.get(now["state"])
        return {"text": " ".join(x for x in (said, now["title"]) if x) if said else "Nothing playing", "tone": "ok" if said == "Playing" else ""}

    @app.get("/api/shelf/{n}")
    async def shelf(n: int):
        shelves = view.shelves(media.cfg, media.states()) if media.cfg else []
        if not 0 <= n < len(shelves):
            raise HTTPException(404, "There is no such shelf")
        return shelves[n]

    @app.get("/api/art")
    async def art():
        return await media.art()

    @app.post("/api/act")
    async def act(body: dict = Body(...)):
        return await media.act(str(body.get("op", ""))[:20], body.get("clicks"))

    @app.post("/api/play")
    async def play(body: dict = Body(...)):
        return await media.play(body.get("shelf"), body.get("id"), body.get("shuffle") is True,
                                str(body.get("confirm", ""))[:64])

    @app.get("/api/deck")
    async def deck():
        return media.deck()

    @app.post("/api/deck")
    async def deck_press(body: dict = Body(...)):
        key = body.get("id")
        if key in ("volume_up", "volume_down"):
            return await media.act("turn", 2 if key == "volume_up" else -2)
        if key not in ("play_pause", "next", "previous", "mute"):
            raise HTTPException(404, "Not a key on this tool")
        return await media.act(key, None)

    @app.get("/api/config")
    async def get_config():
        return {"text": media.text, "example": config.EXAMPLE, "problem": media.problem, "url_set": bool(media.url()),
                "token_set": bool(web.secret(TOOL, "ha-token"))}

    @app.post("/api/config")
    async def save_config(body: dict = Body(...)):
        if not isinstance(body.get("text"), str):
            raise HTTPException(400, "text is the configuration")
        return await media.save(body["text"])

    return app
