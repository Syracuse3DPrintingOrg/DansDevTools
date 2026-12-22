"""The workbench page, its live stream of states, and the one route that acts on Home Assistant."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import time
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from benchkit import gate, web

from . import __version__, config, screens
from .ha import CallError, HomeAssistant, slim
from .uibroker_theme import color_scheme, html_attrs

STATIC = Path(__file__).parent / "static"
TOOL = "workbench"
log = logging.getLogger("workbench")

TOGGLE = {"switch", "input_boolean", "light", "fan", "automation"}
OPS = {"on", "off", "toggle", "brightness", "rgb", "kelvin", "activate", "extend", "set", "start", "cancel", "default"}
# Lengths the bench screen offers for a timer, in minutes.
TIMER_MINUTES = (15, 30, 60)

# The Stream Deck: what gets a key, and its colour by the item's icon.
DECK_DOMAINS = {"switch", "input_boolean", "light", "fan", "scene", "automation"}
DECK_KILL = "bench-kill"
# A heater on this long with no timer is worth a notification.
HOT_MINUTES = 45
HEAT_ICONS = {"iron", "hot-air", "desolder", "heater"}
LIGHT_ICONS = {"light", "lamp", "overhead", "strip"}
# The deck's names for the layout's icons (Lucide's, and its own soldering iron).
DECK_ICONS = {"iron": "soldering-iron", "hot-air": "wind", "desolder": "pipette", "heater": "heater", "light": "lightbulb", "lamp": "lamp-desk", "overhead": "lamp-ceiling",
              "strip": "rows-3", "plug": "plug", "usb": "usb", "supply": "plug-zap", "cleaner": "waves", "fan": "fan", "power": "power", "scene": "sparkles", "automation": "workflow", "timer": "timer"}
PLUG_ICONS = {"plug", "usb", "supply", "cleaner", "fan", "power"}


def minutes_left(finishes_at, now: float) -> int | None:
    """Whole minutes until a timer's finishes_at (ISO 8601), rounded up; None if unreadable."""
    if not isinstance(finishes_at, str):
        return None
    try:
        end = datetime.fromisoformat(finishes_at.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None
    return max(0, math.ceil((end - now) / 60))


def hhmmss(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}:00"


HISTORY_HOURS = (1, 6, 24, 168)


def history_request(entity: str, hours: int, end: float | None = None) -> dict:
    """The same Home Assistant command as historyRequest() in ui.js: changes up to 6 hours,
    then 5-minute averages for a day and hourly averages for a week."""
    from datetime import datetime, timezone

    end = time.time() if end is None else end
    iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat()  # noqa: E731
    start = end - hours * 3600
    if hours > 6:
        return {"type": "recorder/statistics_during_period", "start_time": iso(start), "end_time": iso(end),
                "statistic_ids": [entity], "period": "hour" if hours > 24 else "5minute", "types": ["mean"]}
    return {"type": "history/history_during_period", "start_time": iso(start - 3600), "end_time": iso(end),
            "entity_ids": [entity], "minimal_response": True, "no_attributes": True,
            "significant_changes_only": False}


class Hub:
    """Browsers on the stream. Each message is encoded once and queued to every listener."""

    def __init__(self) -> None:
        self.queues: set[asyncio.Queue] = set()

    def add(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self.queues.add(q)
        return q

    def drop(self, q: asyncio.Queue) -> None:
        self.queues.discard(q)

    def send(self, event: str, data) -> None:
        chunk = f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode()
        for q in list(self.queues):
            try:
                q.put_nowait(chunk)
            except asyncio.QueueFull:
                # A listener that stopped reading: it reconnects and gets a fresh snapshot.
                self.queues.discard(q)
                with suppress(asyncio.QueueFull):
                    q.put_nowait(None)


class Bench:
    """The layout, the Home Assistant connection built from it, and the confirmations for the supply."""

    def __init__(self, state_dir: Path, ha_factory=HomeAssistant) -> None:
        self.state_dir = state_dir
        self.path = state_dir / "workbench.toml"
        self.hub = Hub()
        self.ha_factory = ha_factory
        self.ha: HomeAssistant | None = None
        self.confirms = gate.Confirmations()
        self.text, self.cfg, self.problem = "", None, ""
        self.writes = gate.writes_state(TOOL)
        self.load()

    def load(self) -> None:
        try:
            self.text = self.path.read_text()
        except FileNotFoundError:
            self.text, self.cfg, self.problem = "", None, "No layout yet. Write one on the Configuration page."
            return
        try:
            self.cfg, self.problem = config.parse(self.text), ""
        except config.ConfigError as err:
            self.cfg, self.problem = None, f"The layout in {self.path.name} has a problem: {err}"

    def url(self) -> str:
        return (os.environ.get("WORKBENCH_HA_URL") or (self.cfg or {}).get("home_assistant", {}).get("url", "")
                ).rstrip("/")

    async def connect(self) -> None:
        if self.ha is not None:
            await self.ha.stop()
            self.ha = None
        if not self.cfg:
            return
        if not self.url():
            self.problem = "The layout has no [home_assistant] url."
            return
        token = web.secret(TOOL, "ha-token")
        self.ha = self.ha_factory(self.url(), token, config.entities(self.cfg), self.changed, self.ha_status)
        self.ha.start()

    async def changed(self, states: dict) -> None:
        self.hub.send("s", states)

    async def ha_status(self, status: dict) -> None:
        self.hub.send("ha", status)

    def ha_view(self) -> dict:
        if self.ha is None:
            return {"connected": False, "error": self.problem or "Not connected", "since": time.time()}
        return self.ha.status

    def snapshot(self) -> dict:
        states = {e: slim(s) for e, s in (self.ha.states.items() if self.ha else [])}
        return {"version": __version__, "now": time.time(), "layout": self.cfg, "problem": self.problem,
                "ha": self.ha_view(), "writes": self.writes, "states": states}

    async def watch_writes(self) -> None:
        """The writes switch is a file the console writes: tell the pages when it turns on or off."""
        while True:
            await asyncio.sleep(5)
            now = gate.writes_state(TOOL)
            if now["on"] != self.writes["on"]:
                self.writes = now
                self.hub.send("writes", now)

    # Acting ------------------------------------------------------------------------

    def find(self, entity: str) -> dict:
        """The layout entry for an entity the page may act on, or 404."""
        if not self.cfg:
            raise HTTPException(409, "There is no layout to act on")
        for section in self.cfg["sections"]:
            for item in section["items"]:
                if item["entity"] == entity:
                    return {"kind": "item", "item": item}
                if item.get("timer") == entity:
                    return {"kind": "timer", "item": item}
            supply = section.get("supply")
            if supply:
                for field in ("output", "set_voltage", "set_current"):
                    if supply.get(field) == entity:
                        return {"kind": "supply", "field": field, "supply": supply}
        if entity in self.cfg["header"]["kill"]:
            return {"kind": "kill"}
        raise HTTPException(404, f"{entity} is not on this workbench's layout")

    def plan(self, entity: str, op: str, value) -> tuple[str, str, dict, str, bool]:
        """(domain, service, data, what it does in words, needs a confirmation) for one press, or 400."""
        if op not in OPS or not config.ENTITY.match(entity or ""):
            raise HTTPException(400, "Unknown action")
        where = self.find(entity)
        domain = entity.split(".")[0]
        name = (where.get("item") or {}).get("name") or (where.get("supply") or {}).get("name") or entity
        state = (self.ha.states.get(entity) if self.ha else None) or {}

        if where["kind"] == "timer":
            if op == "extend":
                minutes = int(where["item"].get("extend_minutes", 15))
                return "timer", "change", {"duration": minutes * 60}, f"Add {minutes} min to {name}", False
            if op == "cancel":
                return "timer", "cancel", {}, f"No timer for {name}", False
            if op in ("start", "default"):
                if value not in TIMER_MINUTES or isinstance(value, bool):
                    raise HTTPException(400, "A timer runs for 15, 30 or 60 minutes")
                if op == "start":
                    return "timer", "start", {"duration": hhmmss(value)}, f"{name} off in {value} min", False
                # The helper's own length, which the timer automation starts it with.
                a = state.get("a") or {}
                return "timer", "_update", {"timer_id": entity.split(".", 1)[1], "duration": hhmmss(value),
                                            "name": a.get("friendly_name") or entity, "icon": a.get("icon"),
                                            "restore": bool(a.get("restore", True))}, \
                    f"{name} timer set to {value} min", False
            raise HTTPException(400, "A timer is extended, started, cancelled or given a length")

        if where["kind"] == "supply":
            field, supply = where["field"], where["supply"]
            if field == "output":
                if op not in ("on", "off", "toggle"):
                    raise HTTPException(400, "The output is turned on or off")
                if op == "toggle":
                    op = "off" if state.get("s") == "on" else "on"
                if op == "off":
                    return domain, "turn_off", {}, f"Turn {supply['name']} output off", False
                return domain, "turn_on", {}, f"Turn {supply['name']} output on", True
            if op != "set":
                raise HTTPException(400, "A setpoint takes set and a value")
            limit = supply["max_voltage"] if field == "set_voltage" else supply["max_current"]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                    or not 0 <= value <= limit:
                raise HTTPException(400, f"The value must be from 0 to {limit}")
            unit = "V" if field == "set_voltage" else "A"
            what = "voltage" if field == "set_voltage" else "current limit"
            return domain, "set_value", {"value": round(float(value), 3)}, \
                f"Set {supply['name']} {what} to {value:.2f} {unit}", True

        if where["kind"] == "kill":
            if op != "off":
                raise HTTPException(400, "Entities on the kill list are only turned off from here")
            return domain, "turn_off", {}, f"Turn {entity} off", False

        if domain == "scene":
            if op != "activate":
                raise HTTPException(400, "A scene is activated")
            return "scene", "turn_on", {}, f"Activate {name}", False
        if domain not in config.CONTROLLABLE or domain in ("timer", "number"):
            raise HTTPException(400, f"{entity} is shown only")
        if op in ("on", "off", "toggle"):
            service = {"on": "turn_on", "off": "turn_off", "toggle": "toggle"}[op]
            return domain, service, {}, f"{op.capitalize()} {name}", False
        if domain != "light":
            raise HTTPException(400, f"{op} is for lights")
        if op == "brightness":
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 1 <= value <= 100:
                raise HTTPException(400, "Brightness is from 1 to 100")
            return "light", "turn_on", {"brightness_pct": int(value)}, f"{name} to {int(value)}%", False
        if op == "rgb":
            if not (isinstance(value, list) and len(value) == 3
                    and all(isinstance(c, int) and not isinstance(c, bool) and 0 <= c <= 255 for c in value)):
                raise HTTPException(400, "A colour is three numbers from 0 to 255")
            return "light", "turn_on", {"rgb_color": value}, f"Colour {name}", False
        if op == "kelvin":
            if isinstance(value, bool) or not isinstance(value, int) or not 1500 <= value <= 9000:
                raise HTTPException(400, "Colour temperature is from 1500 to 9000 K")
            return "light", "turn_on", {"color_temp_kelvin": value}, f"{name} to {value} K", False
        raise HTTPException(400, "Unknown action")

    async def act(self, entity: str, op: str, value, confirm: str, who: str) -> dict:
        domain, service, data, says, confirmed = self.plan(entity, op, value)
        try:
            gate.require_writes(TOOL)
        except gate.WritesOff as err:
            raise HTTPException(403, str(err)) from None
        action = {"entity": entity, "service": f"{domain}.{service}", "data": data}
        if confirmed and not self.confirms.redeem(confirm, action):
            return {"confirm": self.confirms.issue(action), "says": says}
        if self.ha is None:
            raise HTTPException(503, "Home Assistant is not connected")
        try:
            if service == "_update":
                await self.ha.ask({"type": "timer/update", **{k: v for k, v in data.items() if v is not None}})
            else:
                await self.ha.call(domain, service, entity, data)
        except CallError as err:
            if service == "_update" and "unauthorized" in str(err).lower():
                raise HTTPException(403, "Changing a timer's length needs a Home Assistant administrator: "
                                         "use the Home Assistant card, or Settings, Helpers") from None
            raise HTTPException(502, f"Home Assistant: {err}") from None
        log.info("%s: %s.%s %s %s", who, domain, service, entity, data or "")
        return {"ok": True, "says": says}

    def history_entities(self) -> set[str]:
        """The sensors whose history the page may ask for: readings, plug power and the supply's."""
        if not self.cfg:
            return set()
        out = {r["entity"] for r in self.cfg["header"]["readings"]}
        for section in self.cfg["sections"]:
            out |= {item["power"] for item in section["items"] if "power" in item}
            if "power" in section:
                out.add(section["power"])
            supply = section.get("supply") or {}
            out |= {supply[f] for f in ("voltage", "current", "power") if f in supply}
        return out

    async def history(self, entity: str, hours: int) -> dict:
        if hours not in HISTORY_HOURS:
            raise HTTPException(400, "hours is 1, 6, 24 or 168")
        if entity not in self.history_entities():
            raise HTTPException(404, f"{entity} has no history on this layout")
        if self.ha is None:
            raise HTTPException(503, "Home Assistant is not connected")
        try:
            return await self.ha.ask(history_request(entity, hours), 20)
        except CallError as err:
            raise HTTPException(502, f"Home Assistant: {err}") from None

    # Stream Deck keys (the stream-deck tool reads these from /api/deck) ----------------

    def deck_keys(self) -> dict:
        """One key per switch, light, scene and automation on the layout, then Bench Kill (held to fire)."""
        if not self.cfg:
            return {"title": "Workbench", "keys": [], "note": self.problem or "No layout yet"}
        states = self.ha.states if self.ha else {}
        now = time.time()
        keys = []
        for section in self.cfg["sections"]:
            for item in section["items"]:
                entity = item["entity"]
                domain = entity.split(".")[0]
                if domain not in DECK_DOMAINS:
                    continue
                state = (states.get(entity) or {}).get("s")
                icon = item.get("icon", "")
                tone = ("heat" if icon in HEAT_ICONS else "light" if domain == "light" or icon in LIGHT_ICONS
                        else "plug" if icon in PLUG_ICONS else "neutral")
                detail = ""
                timer = states.get(item.get("timer", "")) or {}
                if state == "on" and timer.get("s") == "active":
                    left = minutes_left((timer.get("a") or {}).get("finishes_at"), now)
                    if left is not None:
                        detail = f"{left} min"
                keys.append({"id": entity, "label": item["name"], "tone": tone, "detail": detail,
                             "icon": DECK_ICONS.get(icon) or DECK_ICONS.get(domain, "plug"),
                             "state": "action" if domain == "scene" else state if state in ("on", "off")
                             else "unknown"})
        if self.cfg["header"]["kill"]:
            keys.append({"id": DECK_KILL, "label": "Bench Kill", "tone": "danger", "icon": "octagon-x", "state": "action", "hold": True,
                         "detail": "Hold"})
        return {"title": self.cfg.get("title") or "Workbench", "keys": keys[:64]}

    def summary(self) -> dict:
        """The line on the launcher's tile, and an alert for a heater left on with no timer to turn it off."""
        if not self.cfg:
            return {"text": "Not set up yet", "tone": "warn"}
        if not self.ha_view()["connected"]:
            return {"text": "No answer from Home Assistant", "tone": "warn"}
        on, last, hot, alerts, now = 0, "", [], [], time.time()
        for section in self.cfg["sections"]:
            for item in section["items"]:
                state = self.ha.states.get(item["entity"]) or {}
                if item["entity"].split(".")[0] not in DECK_DOMAINS - {"scene", "automation"} or state.get("s") != "on":
                    continue
                on += 1
                last = item["name"]
                if item.get("icon", "") not in HEAT_ICONS:
                    continue
                timer = self.ha.states.get(item.get("timer", "")) or {}
                left = minutes_left((timer.get("a") or {}).get("finishes_at"), now) if timer.get("s") == "active" else None
                hot.append(f"{item['name']} on" + (f", {left} min left" if left is not None else ""))
                since = state.get("lc")
                if left is None and isinstance(since, (int, float)) and now - since > HOT_MINUTES * 60:
                    alerts.append({"id": f"hot-{item['entity']}", "title": f"{item['name']} is still on", "tone": "warn",
                                   "text": f"On for {int((now - since) / 60)} minutes, and no timer will turn it off."})
        text = hot[0] if len(hot) == 1 else f"{len(hot)} heaters on" if hot else f"{last} on" if on == 1 else f"{on} things on" if on else "Everything off"
        return {"text": text, "tone": "warn" if hot else "ok" if on else "", "alerts": alerts}

    async def deck_press(self, key: str, who: str) -> dict:
        if key == DECK_KILL:
            return await self.kill(who)
        domain = key.split(".")[0]
        if domain not in DECK_DOMAINS:
            raise HTTPException(404, "Not a key on this workbench")
        answer = await self.act(key, "activate" if domain == "scene" else "toggle", None, "", who)
        if "confirm" in answer:
            return {"note": "Confirm on the screen"}
        return answer

    async def kill(self, who: str) -> dict:
        if not self.cfg:
            raise HTTPException(409, "There is no layout")
        try:
            gate.require_writes(TOOL)
        except gate.WritesOff as err:
            raise HTTPException(403, str(err)) from None
        if self.ha is None:
            raise HTTPException(503, "Home Assistant is not connected")
        targets = list(self.cfg["header"]["kill"])
        for section in self.cfg["sections"]:
            if section.get("supply", {}).get("output"):
                targets.append(section["supply"]["output"])
        by_domain: dict[str, list[str]] = {}
        for e in dict.fromkeys(targets):
            by_domain.setdefault(e.split(".")[0], []).append(e)
        failed = []
        results = await asyncio.gather(*(self.ha.call(d, "turn_off", es) for d, es in by_domain.items()),
                                       return_exceptions=True)
        for (d, es), r in zip(by_domain.items(), results):
            if isinstance(r, Exception):
                failed += es
        log.warning("%s: bench kill, %d entities, %d failed", who, len(targets), len(failed))
        if failed:
            raise HTTPException(502, "Home Assistant did not turn off: " + ", ".join(failed))
        return {"ok": True, "says": f"Turned off {len(targets)}"}

    async def save(self, text: str) -> dict:
        try:
            gate.require_writes(TOOL)
        except gate.WritesOff as err:
            raise HTTPException(403, str(err)) from None
        try:
            config.parse(text)
        except config.ConfigError as err:
            raise HTTPException(400, str(err)) from None
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(text)
        os.replace(tmp, self.path)
        self.load()
        await self.connect()
        self.hub.send("reload", {})
        return {"ok": True}


def create_app(state_dir: Path | None = None, ha_factory=HomeAssistant, start: bool = True) -> FastAPI:
    state_dir = state_dir or Path(os.environ.get("WORKBENCH_STATE_DIR", "state"))
    state_dir.mkdir(parents=True, exist_ok=True)
    bench = Bench(state_dir, ha_factory)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        watcher = None
        if start:
            await bench.connect()
            watcher = asyncio.get_running_loop().create_task(bench.watch_writes())
        yield
        if watcher:
            watcher.cancel()
        if bench.ha:
            await bench.ha.stop()

    app = FastAPI(title="Workbench", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    app.state.bench = bench
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def origin_guard(request: Request, call_next):
        if not web.same_origin(request.method, request.headers.get("origin"), request.headers.get("host")):
            return JSONResponse({"detail": "Refused: this request came from another site's page."}, status_code=403)
        return await call_next(request)

    def who(request: Request) -> str:
        user = request.headers.get("remote-user") or request.headers.get("remote-email") or ""
        host = request.client.host if request.client else ""
        return (user[:80] + " " if user else "") + f"from {host}"

    def page(name: str, request: Request) -> Response:
        text = (STATIC / name).read_text()
        text = text.replace('<html lang="en">', f'<html lang="en" {html_attrs(request.cookies)}>', 1)
        text = text.replace('content="light dark"', f'content="{color_scheme(request.cookies)}"', 1)
        text = text.replace("__V__", __version__)
        return Response(text, media_type="text/html", headers={"cache-control": "no-store"})

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "version": __version__, "home_assistant": bench.ha_view()["connected"]}

    @app.get("/favicon.ico")
    async def favicon():
        return Response((STATIC / "favicon.ico").read_bytes(), media_type="image/x-icon",
                        headers={"cache-control": "max-age=86400"})

    @app.get("/")
    async def index(request: Request):
        return page("index.html", request)

    @app.get("/panel")
    async def panel(request: Request):
        return page("panel.html", request)

    @app.get("/configuration")
    async def configuration(request: Request):
        return page("configuration.html", request)

    @app.get("/api/state")
    async def state():
        return bench.snapshot()

    @app.get("/api/events")
    async def events(request: Request):
        q = bench.hub.add()

        async def stream():
            try:
                yield f"retry: 2000\nevent: hello\ndata: {json.dumps(bench.snapshot(), separators=(',', ':'))}\n\n"
                while True:
                    try:
                        chunk = await asyncio.wait_for(q.get(), 15)
                    except asyncio.TimeoutError:
                        if await request.is_disconnected():
                            return
                        yield ": keepalive\n\n"
                        continue
                    if chunk is None:
                        return
                    yield chunk
            finally:
                bench.hub.drop(q)

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"cache-control": "no-store", "x-accel-buffering": "no"})

    @app.get("/api/history")
    async def history(entity: str, hours: int = 24):
        return await bench.history(entity, hours)

    @app.get("/api/screens")
    async def screen_list():
        return {"screens": await screens.listing()}

    @app.post("/api/act")
    async def act(request: Request, body: dict = Body(...)):
        entity, op = str(body.get("entity", ""))[:200], str(body.get("op", ""))[:20]
        return await bench.act(entity, op, body.get("value"), str(body.get("confirm", ""))[:64], who(request))

    @app.get("/api/summary")
    async def summary():
        return bench.summary()

    @app.get("/api/deck")
    async def deck():
        return bench.deck_keys()

    @app.post("/api/deck")
    async def deck_press(request: Request, body: dict = Body(...)):
        key = body.get("id")
        if not isinstance(key, str) or len(key) > 200:
            raise HTTPException(400, "id is the key's id from GET /api/deck")
        return await bench.deck_press(key, "Stream Deck " + who(request))

    @app.post("/api/kill")
    async def kill(request: Request):
        return await bench.kill(who(request))

    @app.get("/api/config")
    async def get_config():
        return {"text": bench.text, "example": config.EXAMPLE, "problem": bench.problem, "writes": bench.writes,
                "path": str(bench.path), "token_set": bool(web.secret(TOOL, "ha-token")), "url": bench.url()}

    @app.post("/api/config")
    async def save_config(body: dict = Body(...)):
        text = body.get("text")
        if not isinstance(text, str):
            raise HTTPException(400, "text is the layout")
        return await bench.save(text)

    @app.post("/api/config/check")
    async def check_config(body: dict = Body(...)):
        try:
            cfg = config.parse(str(body.get("text", "")))
        except config.ConfigError as err:
            return {"ok": False, "error": str(err)}
        wanted = config.entities(cfg)
        if not bench.ha or not bench.ha.status["connected"]:
            return {"ok": True, "entities": len(wanted), "missing": None}
        try:
            known = await bench.ha.known(wanted)
        except CallError as err:
            return {"ok": True, "entities": len(wanted), "missing": None, "error": str(err)}
        return {"ok": True, "entities": len(wanted), "missing": [e for e in wanted if e not in known]}

    return app
