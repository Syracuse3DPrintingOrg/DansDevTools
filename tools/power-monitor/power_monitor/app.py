"""The power monitor's web app: the page, its JSON API, and the machine API under /api/v1/."""

from __future__ import annotations

import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from benchkit import gate, regmap, web

from . import __version__, drivers, find, gear_api, panel_api, tester, uibroker_theme
from .channels import MAX_CHANNELS, SCPI_MODELS, SECRETS, TYPES, ChannelError, check, origin
from .desk import Desk
from .discharge import Discharge
from .history import History, PowerLog, integrate
from .inrush import Inrush
from .live import Live
from .meterbench import MeterBench
from .poller import SERIES, Poller
from .settings import Settings
from .shelf import Shelf
from .supply import OPS, ActionError, ConfirmError, Supplies
from .usbbench import UsbBench
from .vault import Vault

STATIC = Path(__file__).parent / "static"
TOOL = "power-monitor"
log = logging.getLogger("power_monitor")
MAX_MINUTES = 43200  # 30 days


def _series_list(values: list[str]) -> list[str]:
    out = []
    for item in values:
        for name in item.split(","):
            name = name.strip()
            if not name:
                continue
            if not SERIES.match(name):
                raise HTTPException(400, f"{name[:40]!r} is not a series name (channel.reading)")
            out.append(name)
    if len(out) > 20:
        raise HTTPException(400, "at most 20 series at once")
    return list(dict.fromkeys(out))


def create_app(state_dir: Path | None = None, ctx: drivers.Context | None = None, start: bool = True,
               model_file: str | None = None) -> FastAPI:
    state_dir = state_dir or Path(os.environ.get("POWER_STATE_DIR", "state"))
    state_dir.mkdir(parents=True, exist_ok=True)
    maps, map_problems = regmap.load_all(state_dir / "maps")
    if ctx is None:
        ctx = drivers.Context(maps)
    else:
        ctx.maps = maps
    ctx.vault = vault = Vault(state_dir / "secrets.json")
    settings = Settings(state_dir / "panel.json")
    samples = PowerLog(state_dir / "power.db", keep_days=30)
    history = History(state_dir / "power.db", keep_days=30)
    poller = Poller(samples, state_dir, maps, ctx)
    vault.settle(poller.channels)
    supplies = Supplies(poller)
    live = Live(poller, history, settings)
    desk = Desk(poller, supplies, settings, live)
    inrush = Inrush(poller)
    finder, tries = find.Finder(poller, ctx), find.Tries(ctx)
    shelf = Shelf(state_dir / "gear.json")
    usb, meters = UsbBench(poller, shelf, live), MeterBench(poller, shelf)
    discharge = Discharge(poller, live, state_dir / "battery-tests")
    poller.busy = discharge.busy
    poller.listeners += [live.heard, desk.heard]
    ending = threading.Event()

    def mind() -> None:
        """What has to happen whether or not a page is open: timers every second, sums every half minute."""
        beat = 0
        while not ending.wait(1.0):
            for due, job in ((True, desk.tick), (beat % 30 == 2, lambda: history.add_up(pause=0.05)), (beat % 60 == 4, live.slow)):
                if due:
                    try:
                        job()
                    except Exception:  # noqa: BLE001 - one bad round must not end the watch
                        log.exception("minding the supplies and sums")
            beat += 1

    def follow() -> None:
        """The testers', meters' and loads' own pace: four times a second while one is read, and hardly at all without."""
        while not ending.wait(0.25 if discharge.active or any(getattr(r.driver, "running", False) for r in list(poller.runs.values())) else 3.0):
            for job in (discharge.tick, usb.tick, meters.tick):
                try:
                    job()
                except Exception:  # noqa: BLE001 - a battery test goes on being watched whatever else fails
                    log.exception("following the testers")
    tester_kind, tester_model = tester.tester_id(model_file)
    adapter_hints = tester.hints(tester_kind)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        minder = threading.Thread(target=mind, name="power-monitor-minder", daemon=True)
        follower = threading.Thread(target=follow, name="power-monitor-follower", daemon=True)
        if start:
            poller.start()
            minder.start()
            follower.start()
        else:
            poller.ensure_loop()
        yield
        ending.set()
        for each in (follower, minder):
            if each.is_alive():
                each.join(5)
        discharge.shut()                    # while the load can still be told
        poller.stop()
        history.close()
        samples.close()

    app = FastAPI(title="Power Monitor", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.poller = poller
    app.state.log = samples
    app.state.supplies = supplies
    app.state.history, app.state.settings, app.state.vault = history, settings, vault
    app.state.live, app.state.desk, app.state.inrush, app.state.finder, app.state.tries = live, desk, inrush, finder, tries
    app.state.shelf, app.state.usb, app.state.meters, app.state.discharge = shelf, usb, meters, discharge
    # The touch kit first, so the tool's own /static does not catch its paths.
    app.mount("/static/touch", StaticFiles(directory=web.TOUCH), name="touch")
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

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "version": __version__}

    @app.get("/favicon.ico")
    async def favicon():
        return Response((STATIC / "favicon.ico").read_bytes(), media_type="image/x-icon")

    def themed(name: str, request: Request, desk: bool = False) -> Response:
        page = web.page((STATIC / name).read_text(), request.cookies, uibroker_theme, desk=desk).replace("__V__", __version__)
        return Response(page, media_type="text/html", headers={"cache-control": "no-store"})

    @app.get("/")
    async def index(request: Request):
        """The tool's page for a computer: the same pages as the device's screen, laid out for a desk."""
        return themed("panel.html", request, desk=True)

    @app.get("/panel")
    async def panel(request: Request):
        """The device's own screen: everything the tool does, set up and used by touch."""
        return themed("panel.html", request)

    @app.get("/configuration")
    async def configuration(request: Request):
        """Every setting, register map and adapter as tables, for a computer."""
        return themed("index.html", request)

    def channel_list() -> list[dict]:
        out = []
        for ch in poller.public():
            ch["secret"] = SECRETS.get(ch["type"], "")
            at = origin(ch["config"])
            ch["secret_set"] = bool(vault.get(ch["secret"], at)) if at else None
            ch["secret_elsewhere"] = bool(at and vault.elsewhere(ch["secret"], at))
            out.append(ch)
        return out

    @app.get("/api/state")
    def state():
        return {"version": __version__, "now": time.time(), "writes": gate.writes_state(TOOL),
                "tester": {"id": tester_kind, "model": tester_model},
                "channels": channel_list(), "problems": poller.store.problems + map_problems,
                "alarms": {"limits": poller.alarms.limits, "active": poller.alarms.active}}

    @app.get("/api/meta")
    def meta():
        return {"types": TYPES, "scpi_models": SCPI_MODELS, "secrets": SECRETS, "ops": OPS,
                "maps": [{"id": m["id"], "title": m["title"], "kind": m["kind"], "transport": m["transport"],
                          "supply": bool(m["supply"]), "defaults": m["defaults"]}
                         for m in sorted(maps.values(), key=lambda m: m["title"])]}

    @app.get("/api/maps")
    def map_list():
        return {"maps": [{"id": m["id"], "title": m["title"], "manufacturer": m["manufacturer"], "model": m["model"],
                          "kind": m["kind"], "transport": m["transport"], "verified": m["verified"],
                          "sources": m["sources"], "notes": m["notes"], "defaults": m["defaults"],
                          "supply": bool(m["supply"]),
                          "registers": [{k: r[k] for k in ("name", "address", "table", "type", "scale", "unit",
                                                             "measure", "access", "min", "max", "description")}
                                        for r in m["registers"].values()]}
                         for m in sorted(maps.values(), key=lambda m: m["title"])],
                "problems": map_problems}

    @app.get("/api/adapters")
    def adapters():
        return {"tester": {"id": tester_kind, "model": tester_model}, "hints": adapter_hints}

    @app.post("/api/channels")
    def save_channel(data: dict = Body(...)):
        try:
            cfg = check(data, maps)
        except ChannelError as err:
            raise HTTPException(400, str(err)) from err
        channels = [c for c in poller.channels if c["id"] != cfg["id"]]
        replaced = len(channels) != len(poller.channels)
        if not replaced and len(channels) >= MAX_CHANNELS:
            raise HTTPException(400, f"At most {MAX_CHANNELS} channels")
        if replaced:
            channels = [cfg if c["id"] == cfg["id"] else c for c in poller.channels]
        else:
            channels.append(cfg)
        try:
            poller.save_channels(channels)
        except drivers.ContextError as err:
            raise HTTPException(400, str(err)) from err
        return {"ok": True, "channel": cfg}

    @app.post("/api/channels/{cid}/delete")
    def delete_channel(cid: str):
        channels = [c for c in poller.channels if c["id"] != cid]
        if len(channels) == len(poller.channels):
            raise HTTPException(404, "No such channel")
        try:
            poller.save_channels(channels)
        except drivers.ContextError as err:
            raise HTTPException(400, str(err)) from err
        return {"ok": True}

    @app.post("/api/channels/{cid}/read")
    def read_now(cid: str):
        if poller.run(cid) is None:
            raise HTTPException(404, "No such channel")
        return poller.poll_now(cid)

    @app.get("/api/series")
    def series():
        return {"series": samples.series()}

    def _since(minutes: int) -> float:
        return time.time() - minutes * 60

    @app.get("/api/samples")
    def get_samples(series: list[str] = Query(...), minutes: int = Query(60, ge=1, le=MAX_MINUTES),
                    points: int = Query(800, ge=10, le=5000)):
        names = _series_list(series)
        return {"since": _since(minutes), "until": time.time(), "samples": samples.samples(names, _since(minutes),
                                                                                           points=points)}

    @app.get("/api/energy")
    def energy(series: str = Query(...), minutes: int = Query(60, ge=1, le=MAX_MINUTES)):
        names = _series_list([series])
        if len(names) != 1:
            raise HTTPException(400, "one power series")
        pts = samples.samples(names, _since(minutes), points=20000)[names[0]]
        return {"series": names[0], "minutes": minutes, **integrate(pts)}

    @app.get("/api/export.csv")
    def export(series: list[str] = Query(...), minutes: int = Query(1440, ge=1, le=MAX_MINUTES)):
        names = _series_list(series)
        return Response(samples.samples_csv(names, _since(minutes)), media_type="text/csv",
                        headers={"content-disposition": 'attachment; filename="power-samples.csv"'})

    @app.get("/api/events.csv")
    def events_csv(minutes: int = Query(1440, ge=1, le=MAX_MINUTES)):
        return Response(samples.events_csv(_since(minutes)), media_type="text/csv",
                        headers={"content-disposition": 'attachment; filename="power-events.csv"'})

    @app.get("/api/events")
    def events(since_id: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=1000)):
        return {"events": samples.events(since_id=since_id, limit=limit)}

    @app.post("/api/alarms")
    def save_alarms(data: dict = Body(...)):
        try:
            return {"ok": True, "alarms": poller.alarms.save(data.get("alarms", {}))}
        except ValueError as err:
            raise HTTPException(400, str(err)) from err

    def supply_errors(fn):
        try:
            return fn()
        except gate.WritesOff as err:
            raise HTTPException(403, str(err)) from err
        except ConfirmError as err:
            raise HTTPException(409, str(err)) from err
        except ActionError as err:
            raise HTTPException(400, str(err)) from err
        except HTTPException:
            raise
        except Exception as err:  # noqa: BLE001 - the device did not answer as it should
            raise HTTPException(502, f"The supply did not answer: {err}") from err

    @app.get("/api/supply/{cid}")
    def supply_state(cid: str):
        return {"writes": gate.writes_state(TOOL), **supply_errors(lambda: supplies.state(cid))}

    @app.post("/api/write/prepare")
    def write_prepare(data: dict = Body(...)):
        return supply_errors(lambda: supplies.prepare(data.get("action")))

    @app.post("/api/write/commit")
    def write_commit(request: Request, data: dict = Body(...)):
        result = supply_errors(lambda: supplies.commit(data.get("token"), data.get("action"), who(request)))
        desk.wrote(data["action"]["channel"], data["action"]["op"])
        return result

    app.include_router(panel_api.routes(poller, history, settings, vault, live, desk, inrush, finder, tries, maps))
    app.include_router(gear_api.routes(poller, live, finder, shelf, usb, meters, discharge))

    # Machine API -----------------------------------------------------------

    def require_key(request: Request) -> None:
        ok = web.key_ok(TOOL, request.headers.get("authorization"))
        if ok is None:
            raise HTTPException(503, "No key is set for this tool on this device (ddt fly with DDT_TOOL_KEY)")
        if not ok:
            raise HTTPException(401, "Wrong or missing bearer key", headers={"WWW-Authenticate": "Bearer"})

    @app.get("/api/v1/status")
    def api_status(request: Request):
        require_key(request)
        return {"version": __version__, "now": time.time(), "writes": gate.writes_state(TOOL),
                "channels": [{k: ch[k] for k in ("id", "title", "type", "status", "error", "updated", "values",
                                                 "faults")} for ch in poller.public()],
                "alarms": poller.alarms.active}

    @app.get("/api/v1/samples")
    def api_samples(request: Request, series: list[str] = Query(...), minutes: int = Query(60, ge=1, le=MAX_MINUTES),
                    points: int = Query(800, ge=10, le=5000)):
        require_key(request)
        names = _series_list(series)
        return {"samples": samples.samples(names, _since(minutes), points=points)}

    return app
