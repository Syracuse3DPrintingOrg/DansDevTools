"""The Map: an offline map of a radio bench's surroundings, what is on the air, what is overhead and the weather.

GET  /panel, /                    the screen
GET  /api/state                   the place, the settings, and how old each list is
GET  /api/place                   the device's place for other tools on it (loopback only)
POST /api/place, /api/settings    set by the person
GET  /api/towns?q=                towns to search
     /api/area...                 the offline map: size, start, pause, resume, discard, remove
     /api/lists...                the station and tower lists
GET  /api/sites, /api/nearby, /api/path, /api/others
GET  /api/aircraft, /api/quakes, /api/alerts, /api/radar, /api/weather, /api/space
GET  /api/sky, /api/sky/{id}      satellites, the sun and the moon
GET  /tiles/area.pmtiles, /tiles/world.pmtiles      the map, by byte range
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from benchkit import web

from . import __version__, feeds, geo, net, orbits, others, places, stations, tiles
from . import uibroker_theme as theme
from .settings import SettingError, Settings

HERE = Path(__file__).parent
STATIC = HERE / "static"
LOOPBACK = {"127.0.0.1", "::1"}
# Other tools on this device draw a map in their own page from these, and from nothing else here.
SHARED = ("/tiles/", "/static/vendor/", "/static/fonts/", "/static/embed.js")
LIST_AGE = 30 * 86400
TOWER_AGE = 60 * 86400
log = logging.getLogger("map")


def on_the_device(request: Request) -> bool:
    """Whether a request comes from the device itself. One passed on by a proxy does not."""
    host = (request.headers.get("host") or "").rsplit(":", 1)[0]
    passed_on = any(h in request.headers for h in ("x-forwarded-for", "forwarded", "x-real-ip"))
    return bool(request.client) and request.client.host in LOOPBACK and host in ("127.0.0.1", "localhost") and not passed_on


KINDS = {"stations": ("fm", "am", "tv"), "radio": ("wx",), "towers": ("towers",)}      # what each list holds


class Lists:
    """The station and tower lists: what is on the device, and one renewal of each at a time."""

    def __init__(self, folder: Path, http: httpx.AsyncClient) -> None:
        self.folder, self.http = folder, http
        self.stations, self.towers = folder / "stations.db", folder / "towers.db"
        self.jobs: dict[str, asyncio.Task] = {}
        self.says: dict[str, str] = {}
        self.progress: dict[str, list] = {}
        self.rest: dict[str, float] = {}
        self.ages: dict[str, float] = {}

    async def open(self) -> None:
        await asyncio.to_thread(stations.seed, self.stations)
        for junk in self.folder.glob("towers-*.zip"):
            junk.unlink(missing_ok=True)
        await self.look()

    async def look(self) -> None:
        a, b = await asyncio.gather(asyncio.to_thread(stations.about, self.stations), asyncio.to_thread(stations.about, self.towers))
        self.ages = {**a, **b}

    def view(self) -> dict:
        busy = lambda n: n in self.jobs and not self.jobs[n].done()  # noqa: E731
        return {n: {"at": self.age(n), "missing": [k for k in KINDS[n] if k not in self.ages], "busy": busy(n), "says": self.says.get(n, ""),
                    "progress": self.progress.get(n) if busy(n) else None} for n in KINDS}

    def age(self, name: str) -> float | None:
        """When a list was made: the oldest of its parts, or None while one is missing."""
        parts = [self.ages.get(k) for k in KINDS[name]]
        return None if None in parts else min(parts)

    def fetch(self, name: str) -> None:
        if name in self.jobs and not self.jobs[name].done():
            return
        self.says[name], self.progress[name] = "", [0, 0]
        self.jobs[name] = asyncio.get_running_loop().create_task(self._run(name))

    async def _run(self, name: str) -> None:
        try:
            if name == "towers":
                archive = await stations.fetch_towers(self.http, self.folder, lambda done, total: self.progress.update(towers=[done, total]))
                try:
                    await asyncio.to_thread(stations.build_towers, self.towers, archive, time.time())
                finally:
                    archive.unlink(missing_ok=True)
            elif name == "radio":
                rows = await stations.fetch_weather_radio(self.http)
                await asyncio.to_thread(stations.save_stations, self.stations, rows, {"wx": time.time()})
            else:
                rows = await stations.fetch_broadcast(self.http)
                await asyncio.to_thread(stations.save_stations, self.stations, rows, dict.fromkeys(KINDS["stations"], time.time()))
            await self.look()
            self.rest.pop(name, None)
        except net.NetError as err:
            self.says[name] = str(err)
            # Down for the night is worth another look in an hour. Anything else is not.
            self.rest[name] = time.time() + max(3600 if err.status in (0, 302, 500, 502, 503, 504) else 6 * 3600, err.wait)
        except Exception as err:  # noqa: BLE001  a list that cannot be read must not stop the map
            log.warning("%s list: %r", name, err)
            self.says[name] = "The list could not be put away. The storage may be full."
            self.rest[name] = time.time() + 86400

    def renew_old(self) -> None:
        """The station lists once a month. The towers only once somebody has asked for them, since it is 38 MB."""
        now = time.time()
        for name, age in (("stations", LIST_AGE), ("radio", LIST_AGE), ("towers", TOWER_AGE)):
            made = self.age(name)
            if (made is None and name != "towers" or made is not None and now - made > age) and now >= self.rest.get(name, 0):
                self.fetch(name)


class MapTool:
    def __init__(self, folder: Path, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.folder = folder
        self.http = net.client(transport)
        self.settings = Settings(folder / "settings.json")
        self.area = tiles.Area(folder, self.http)
        self.lists = Lists(folder, self.http)
        self.sources = feeds.Sources(folder / "cache", self.http)
        self.others = others.Others(self.http)
        self.near: tuple = ((), 0.0, [])
        self.pass_cache: tuple = ((), 0.0, [])
        self.pass_lock = asyncio.Lock()

    # The place ------------------------------------------------------------------------------------

    def place(self) -> dict:
        if not self.settings.place:
            raise HTTPException(409, "Set your place first: Settings, My Place.")
        return self.settings.place

    def rough(self) -> tuple[float, float]:
        """The place as it may be sent to a public service."""
        p = self.place()
        return geo.rounded(p["lat"]), geo.rounded(p["lon"])

    async def set_place(self, body: dict) -> dict:
        near = None
        if isinstance(body.get("lat"), (int, float)) and isinstance(body.get("lon"), (int, float)) and abs(body["lat"]) <= 90:
            near = await asyncio.to_thread(places.nearest, round(float(body["lat"]), 3), round(float(body["lon"]), 3))
        name = body.get("name") or (near or {}).get("name", "")
        self.settings.change({"place": {**{k: body.get(k) for k in ("lat", "lon", "elev", "source")}, "name": name, "changed": time.time(),
                                        "country": (near or {}).get("country", ""), "region": (near or {}).get("region", "")}})
        if self.settings.place["elev"] is None and near and near["elev"] is not None:
            self.settings.change({"place": {**self.settings.place, "elev": near["elev"]}})
        return self.settings.place

    def state(self) -> dict:
        p = self.settings.place
        area = self.area.status()
        return {"version": __version__, "place": p, "settings": self.settings.public(), "lists": self.lists.view(),
                "area": area, "declination": round(geo.declination(p["lat"], p["lon"]), 1) if p else None,
                "us": bool(p) and p["country"] in feeds.US, "now": time.time(), "overview": tiles.OVERVIEW}

    # Transmitters -----------------------------------------------------------------------------------

    def night(self) -> bool:
        p = self.place()
        return orbits.sun(p["lat"], p["lon"], time.time())["el"] < 0

    async def nearby(self) -> list[dict]:
        p, night = self.place(), self.night()
        key = (p["lat"], p["lon"], p["elev"], self.settings.near_m, night, *self.lists.ages.values())
        if self.near[0] != key:
            rows = await asyncio.to_thread(stations.nearby, self.lists.stations, p["lat"], p["lon"], self.settings.near_m, night, p["elev"])
            self.near = (key, time.time(), rows)
        return self.near[2]

    # The sky -----------------------------------------------------------------------------------------

    def sats(self) -> dict:
        data = self.sources.elements.view()["data"] or {}
        out = {}
        for number, row in data.items():
            try:
                out[int(number)] = orbits.build(row)
            except (KeyError, ValueError, TypeError):
                continue
        return out

    async def passes(self) -> list[dict]:
        p = self.place()
        async with self.pass_lock:
            key = (p["lat"], p["lon"], self.sources.elements.at)
            if self.pass_cache[0] != key or time.time() - self.pass_cache[1] > 900:
                sats, here, now = self.sats(), orbits.Here(p["lat"], p["lon"], p["elev"] or 0), time.time()

                def work() -> list[dict]:
                    out = []
                    for number, sat in sats.items():
                        if orbits.BY_ID[number]["kind"] != "fixed":
                            out += [{"id": number, **x} for x in orbits.passes(sat, here, now, 48)]
                    return sorted(out, key=lambda x: x["rise"])
                self.pass_cache = (key, now, await asyncio.to_thread(work))
        now = time.time()
        return [x for x in self.pass_cache[2] if x["set"] > now]

    async def sky(self) -> dict:
        p, now = self.place(), time.time()
        feed = await self.sources.elements.get(wait=8)
        here, sats = orbits.Here(p["lat"], p["lon"], p["elev"] or 0), self.sats()
        coming = await self.passes()
        alt = []
        for s in orbits.SATELLITES:
            if s["id"] in sats:
                alt.append({k: s[k] for k in ("id", "name", "kind", "about")} | {"freqs": [list(f) for f in s["freqs"]], "now": orbits.state(sats[s["id"]], here, now)})
        return {"now": now, **orbits.almanac(p["lat"], p["lon"], now), "sats": alt, "passes": coming[:150], "at": feed["at"], "error": feed["error"]}

    async def one_pass(self, number: int, rise: float) -> dict:
        p, sat = self.place(), self.sats().get(number)
        if sat is None:
            raise HTTPException(404, "There are no elements for that satellite yet.")
        here, s = orbits.Here(p["lat"], p["lon"], p["elev"] or 0), orbits.BY_ID[number]
        found = next((x for x in await self.passes() if x["id"] == number and abs(x["rise"] - rise) < 5), None) if rise else None
        out = {"id": number, "name": s["name"], "about": s["about"], "kind": s["kind"], "freqs": [list(f) for f in s["freqs"]], "pass": found,
               "now": orbits.state(sat, here, time.time()), "epoch": round(orbits.epoch(sat))}
        if found:
            out["path"] = orbits.path(sat, here, found["rise"], found["set"])
            out["track"] = orbits.track(sat, found["rise"] - 600, found["set"] - found["rise"] + 1200)
            out["doppler"] = [[f[0], orbits.doppler(f[0], (orbits.state(sat, here, found["rise"]) or {}).get("speed", 0)),
                               orbits.doppler(f[0], (orbits.state(sat, here, found["set"]) or {}).get("speed", 0))] for f in s["freqs"]]
        elif s["kind"] != "fixed":
            out["track"] = orbits.track(sat, time.time() - 600, 6600)
        return out

    # The weather ---------------------------------------------------------------------------------------

    def corners(self) -> list[tuple[float, float]]:
        """The four rounded points around the place."""
        p = self.place()
        lats = {round(math.floor(p["lat"] * 10) / 10, 1), round(math.ceil(p["lat"] * 10) / 10, 1)}
        lons = {round(math.floor(p["lon"] * 10) / 10, 1), round(math.ceil(p["lon"] * 10) / 10, 1)}
        return [(a + 0.0, b + 0.0) for a in sorted(lats) for b in sorted(lons)]

    async def alerts(self, wait: float = 0) -> dict:
        p = self.place()
        if p["country"] not in feeds.US:
            return {"covered": False, "here": [], "all": [], "at": None, "error": ""}
        corners = self.corners()
        zones = await self.sources.zones.get(repr(corners), (corners,), wait)
        if not zones["data"]:
            return {"covered": True, "here": [], "all": [], "at": None, "error": zones["error"]}
        got = await self.sources.alerts.get(",".join(zones["data"]), (zones["data"],), wait)
        here = feeds.alerts_here(got["data"] or [], zones["data"], p["lat"], p["lon"])
        mine = {a["id"] for a in here}
        thin = lambda a: {k: v for k, v in a.items() if k != "zones"} | {"tone": feeds.tone(a["severity"]), "here": a["id"] in mine}  # noqa: E731
        return {"covered": True, "here": [thin(a) for a in here], "all": [thin(a) for a in got["data"] or [] if a["shape"]], "at": got["at"], "error": got["error"]}

    async def weather(self, wait: float = 0) -> dict:
        p, (lat, lon) = self.place(), self.rough()
        return await self.sources.weather.get(f"{lat},{lon}", (lat, lon, p["country"]), wait)

    async def aircraft(self) -> dict:
        """From a receiver on this device when a tool offers one, else from adsb.lol, sparingly."""
        lat, lon = self.rough()
        if self.sources.budget.pause() is None:
            return {**self.sources.aircraft.view(f"{lat},{lon}"), "error": "Today's share of the free aircraft service is used up. It starts again tomorrow."}
        return {**await self.sources.aircraft.get(f"{lat},{lon}", (lat, lon), 8), "every": round(self.sources.aircraft.every)}

    async def frames(self) -> dict:
        p, radar = self.place(), self.sources.radar
        if radar.in_us(p["lat"], p["lon"]):
            return radar.iowa()
        got = await self.sources.rain.get(wait=8)
        if not got["data"]:
            raise HTTPException(503, got["error"] or "The radar has not answered yet.")
        return radar.rainviewer(got["data"])

    # In the background -----------------------------------------------------------------------------------

    async def tick(self) -> None:
        """Keeps the last word on hand for when there is no internet, and the summary fresh."""
        if self.settings.place:
            await self.weather()
            if self.settings.watch:
                await self.alerts()
            await self.sources.elements.get()
            await self.passes()
        self.lists.renew_old()

    async def forever(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception as err:  # noqa: BLE001  one bad answer must not end the watch
                log.warning("background: %r", err)
            await asyncio.sleep(60)

    def summary(self) -> dict:
        """A line for the tile and what is worth a notification, from memory."""
        p = self.settings.place
        if not p:
            return {"text": "Set your place to begin", "tone": "warn", "alerts": []}
        now, parts, alerts, tone = time.time(), [], [], "ok"
        lat, lon = self.rough()
        sky = self.sources.weather.view(f"{lat},{lon}")
        w = (sky["data"] or {}).get("now")
        if w and w.get("c") is not None and now - (sky["at"] or 0) < 3 * 3600:
            parts.append(f"{w['c'] * 1.8 + 32:.0f} °F" if self.settings.units == "us" else f"{w['c']:.0f} °C")
        zones = self.sources.zones.view(repr(self.corners()))["data"] or []
        if self.settings.watch and zones:
            here = feeds.alerts_here(self.sources.alerts.view(",".join(zones))["data"] or [], zones, p["lat"], p["lon"])
            for a in here[:5]:
                t = feeds.tone(a["severity"])
                if t in ("bad", "warn"):
                    alerts.append({"id": f"weather-{a['event']}-{a['until'] or 0:.0f}", "title": a["event"], "text": a["headline"][:200], "tone": t})
                    tone = "bad" if t == "bad" or tone == "bad" else "warn"
            if alerts:
                parts.insert(0, alerts[0]["title"])
        coming = [x for x in self.pass_cache[2] if x["set"] > now and x["id"] in self.settings.stars and x["el"] >= 20]
        if coming:
            x = coming[0]
            name = orbits.BY_ID[x["id"]]["name"]
            parts.append(f"{name} is up" if x["rise"] <= now else f"{name} {time.strftime('%H:%M', time.localtime(x['rise']))}")
            if x["rise"] - 600 < now < x["rise"]:
                alerts.append({"id": f"pass-{x['id']}-{x['rise']}", "title": f"{name} rises in {max(1, round((x['rise'] - now) / 60))} minutes",
                               "text": f"{x['el']:.0f} degrees high, from the {geo.point_word(x['az'][0])}.", "tone": "ok"})
        return {"text": ", ".join(parts) or p["name"] or "Ready", "tone": tone, "alerts": alerts}

    async def close(self) -> None:
        await self.area.pause()
        for job in self.lists.jobs.values():
            job.cancel()
        await asyncio.gather(*self.lists.jobs.values(), return_exceptions=True)
        await self.sources.close()
        await self.http.aclose()


def create_app(state_dir: Path | None = None, transport: httpx.AsyncBaseTransport | None = None, watch: bool = True) -> FastAPI:
    state_dir = state_dir or Path(os.environ.get("MAP_STATE_DIR", "state"))
    state_dir.mkdir(parents=True, exist_ok=True)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        tool = app.state.map = MapTool(state_dir, transport)
        await tool.lists.open()
        task = asyncio.get_running_loop().create_task(tool.forever()) if watch else None
        yield
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await tool.close()

    app = FastAPI(title="Map", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static/touch", StaticFiles(directory=web.TOUCH), name="touch")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    tool = lambda: app.state.map  # noqa: E731

    @app.middleware("http")
    async def door(request: Request, call_next):
        path = request.url.path
        shared = path.startswith(SHARED)
        if shared and request.method == "OPTIONS":
            return Response(status_code=204, headers={"access-control-allow-origin": "*", "access-control-allow-methods": "GET, HEAD",
                                                      "access-control-allow-headers": "range, if-match", "access-control-max-age": "86400"})
        if not web.same_origin(request.method, request.headers.get("origin"), request.headers.get("host")):
            return JSONResponse({"detail": "Refused: this request came from another site's page."}, status_code=403)
        response = await call_next(request)
        if shared:
            response.headers["access-control-allow-origin"] = "*"
            response.headers["access-control-expose-headers"] = "etag, content-range, content-length"
        if path.startswith(("/static/vendor/", "/static/fonts/")):
            response.headers["cache-control"] = "public, max-age=2592000"
        response.headers.setdefault("x-content-type-options", "nosniff")
        return response

    @app.exception_handler(SettingError)
    @app.exception_handler(tiles.TileError)
    async def refused(request: Request, err: Exception):
        return JSONResponse({"detail": str(err)}, status_code=400)

    @app.exception_handler(net.NetError)
    async def unreachable(request: Request, err: net.NetError):
        return JSONResponse({"detail": str(err)}, status_code=err.status if err.status in (404, 429) else 503)

    # Pages -------------------------------------------------------------------------------

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "version": __version__, "place": bool(tool().settings.place)}

    @app.get("/favicon.ico")
    async def favicon():
        return FileResponse(STATIC / "favicon.ico", media_type="image/x-icon")

    @app.get("/")
    @app.get("/panel")
    async def panel(request: Request):
        text = web.page((STATIC / "panel.html").read_text(), request.cookies, theme, desk=request.url.path == "/").replace("__V__", __version__)
        return Response(text, media_type="text/html", headers={"cache-control": "no-store"})

    @app.get("/tiles/world.pmtiles")
    async def world():
        return FileResponse(HERE / "bundled" / "world.pmtiles", media_type="application/octet-stream", headers={"cache-control": "no-cache"})

    @app.get("/tiles/area.pmtiles")
    async def area_file():
        if not tool().area.file.exists():
            raise HTTPException(404, "No offline map has been downloaded yet.")
        return FileResponse(tool().area.file, media_type="application/octet-stream", headers={"cache-control": "no-cache"})

    # The place and the settings ------------------------------------------------------------

    @app.get("/api/state")
    async def state():
        return tool().state()

    @app.get("/api/summary")
    async def summary():
        return tool().summary()

    @app.get("/api/place")
    async def place(request: Request):
        """Where the device is, for the other tools on it. A page on another computer is not told."""
        if not on_the_device(request):
            raise HTTPException(403, "Only tools on this device may read its place.")
        p = tool().settings.place
        return {"set": True, **{k: p[k] for k in ("lat", "lon", "name", "source", "changed")}} if p else {"set": False}

    @app.post("/api/place")
    async def set_place(body: dict = Body(...)):
        return await tool().set_place(body)

    @app.post("/api/place/clear")
    async def clear_place():
        tool().settings.change({"place": None})
        return {"ok": True}

    @app.get("/api/offers")
    async def offers():
        """Places the device can suggest: a GPS receiver, and the one SDR Monitor was given."""
        gps, sdr = await asyncio.gather(others.gpsd(), others.sdr_position(tool().http) if not tool().settings.place else asyncio.sleep(0))
        return {"gps": gps, "sdr": sdr}

    @app.get("/api/towns")
    async def towns(q: str = Query("", max_length=60)):
        return {"towns": await asyncio.to_thread(places.search, q) if len(q.strip()) > 1 else []}

    @app.post("/api/settings")
    async def set_settings(body: dict = Body(...)):
        if set(body) - {"units", "near_m", "watch", "stars"} or not body:
            raise HTTPException(400, "There is no such setting.")
        tool().settings.change(body)
        return tool().settings.public()

    # The offline map ---------------------------------------------------------------------------

    def asked(body: dict) -> tuple[int, str]:
        radius, detail = body.get("radius"), body.get("detail")
        if isinstance(radius, bool) or radius not in tiles.RADII or detail not in tiles.DETAIL:
            raise HTTPException(400, "Pick a size and a detail level from the list.")
        return radius, detail

    @app.get("/api/area")
    async def area():
        return tool().area.status()

    @app.post("/api/area/size")
    async def area_size(body: dict = Body(...)):
        return await tool().area.size(tool().place(), *asked(body))

    @app.post("/api/area/start")
    async def area_start(body: dict = Body(...)):
        await tool().area.start(tool().place(), *asked(body))
        if tool().lists.ages.get("towers") is None and tool().settings.place["country"] in feeds.US:
            tool().lists.fetch("towers")
        return tool().area.status()

    @app.post("/api/area/{what}")
    async def area_do(what: str):
        a = tool().area
        if what == "resume":
            await a.resume()
        elif what == "pause":
            await a.pause()
        elif what == "discard":
            await a.pause()
            a.discard()
        elif what == "remove":
            a.remove()
        else:
            raise HTTPException(404, "There is no such step.")
        return a.status()

    @app.get("/api/lists")
    async def lists():
        return tool().lists.view()

    @app.post("/api/lists/{name}")
    async def lists_fetch(name: str):
        if name not in ("stations", "radio", "towers"):
            raise HTTPException(404, "There is no such list.")
        tool().lists.fetch(name)
        return tool().lists.view()

    # Transmitters and points ---------------------------------------------------------------------

    @app.get("/api/sites")
    async def sites(west: float = Query(ge=-180, le=180), south: float = Query(ge=-90, le=90), east: float = Query(ge=-180, le=180),
                    north: float = Query(ge=-90, le=90), kinds: str = Query(max_length=40)):
        want, bounds = set(kinds.split(",")), (west, south, east, north)
        radio = tuple(k for k in stations.BANDS if k in want)
        a = await asyncio.to_thread(stations.inside, tool().lists.stations, "stations", bounds, 1200, radio) if radio else []
        b = await asyncio.to_thread(stations.inside, tool().lists.towers, "towers", bounds, 1500) if "tower" in want else []
        return {"stations": [[r["id"], r["kind"], r["call"], r["mhz"], r["lat"], r["lon"], r["kw"], r["virtual"]] for r in a],
                "towers": [[r["id"], r["height"], r["lat"], r["lon"]] for r in b], "more": len(a) == 1200 or len(b) == 1500}

    @app.get("/api/site/{kind}/{ident}")
    async def site(kind: str, ident: int):
        table = "towers" if kind == "tower" else "stations"
        row = await asyncio.to_thread(stations.one, getattr(tool().lists, table), table, ident)
        if row is None:
            raise HTTPException(404, "That one is no longer in the list.")
        p = tool().settings.place
        if table == "towers":
            # How far its top stands over this place, which on a mountain is more than the tower is tall.
            over = row["top"] - p["elev"] if p and p["elev"] is not None and row["top"] else 0
            return {**row, "kind": "tower", "high": max(row["height"] or 0, over), "at": tool().lists.ages.get("towers")}
        row["at"] = tool().lists.ages.get(row["kind"])
        if p:
            row = stations.expect(row, p["lat"], p["lon"], tool().settings.near_m, tool().night(), p["elev"])
        return {**row, "high": stations.height(row, p["elev"] if p else None)}

    @app.get("/api/nearby")
    async def nearby():
        rows = await tool().nearby()
        keep = ("id", "kind", "call", "mhz", "city", "region", "kw", "service", "channel", "virtual", "km", "bearing", "field", "over", "dbm", "grade", "lat", "lon", "status")
        return {"rows": [{k: r[k] for k in keep} for r in rows], "at": tool().lists.age("stations"), "missing": tool().lists.view()["stations"]["missing"],
                "night": tool().night(), "covered": tool().settings.place["country"] in (*feeds.US, "CA", "MX")}

    @app.get("/api/path")
    async def path(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180), mhz: float | None = Query(None, gt=0.1, le=300000),
                   height: float | None = Query(None, ge=0, le=50000), lat1: float | None = Query(None, ge=-90, le=90), lon1: float | None = Query(None, ge=-180, le=180)):
        """Distance, bearing and what a signal meets on the way, from the place or from another point."""
        if lat1 is None or lon1 is None:
            p = tool().place()
            lat1, lon1 = p["lat"], p["lon"]
        turn, now = geo.bearing(lat1, lon1, lat, lon), time.time()
        east = geo.declination(lat1, lon1)
        out = {**geo.path(geo.distance(lat1, lon1, lat, lon), mhz, height, tool().settings.near_m), "bearing": round(turn, 1),
               "magnetic": round((turn - east) % 360, 1), "back": round(geo.bearing(lat, lon, lat1, lon1), 1), "declination": round(east, 1), "point": geo.point_name(turn)}
        s = orbits.sun(lat1, lon1, now)
        if s["el"] > 2:
            out["sun"] = {"az": round(s["az"]), "turn": orbits.beside(turn, s["az"])}
        return out

    @app.get("/api/others")
    async def other_points():
        return {"layers": await tool().others.get()}

    # What changes ------------------------------------------------------------------------------------

    @app.get("/api/aircraft")
    async def aircraft():
        return await tool().aircraft()

    @app.get("/api/quakes")
    async def quakes():
        return await tool().sources.quakes.get(wait=8)

    @app.get("/api/alerts")
    async def alerts():
        return await tool().alerts(8)

    @app.get("/api/weather")
    async def weather():
        return await tool().weather(10)

    @app.get("/api/space")
    async def space():
        return await tool().sources.space.get(wait=8)

    @app.get("/api/radar")
    async def radar():
        return await tool().frames()

    @app.get("/api/radar/{t}/{z}/{x}/{y}.png")
    async def radar_tile(t: int, z: int, x: int, y: int):
        return Response(await tool().sources.radar.tile(t, z, x, y), media_type="image/png", headers={"cache-control": "private, max-age=3600"})

    @app.get("/api/sky")
    async def sky():
        return await tool().sky()

    @app.get("/api/sky/{number}")
    async def one(number: int, rise: float = Query(0, ge=0, le=1e11)):
        if number not in orbits.BY_ID:
            raise HTTPException(404, "That satellite is not one this tool follows.")
        return await tool().one_pass(number, rise)

    return app
