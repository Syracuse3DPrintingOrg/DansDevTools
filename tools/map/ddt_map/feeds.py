"""What changes: weather, warnings, radar, aircraft, earthquakes, space weather and satellite elements.

Each source is a Feed: one answer kept in memory and on disk with its age, one
request at a time, and a longer and longer pause after a failure. A page gets
what is on hand at once, and a stale answer is renewed behind it, so nothing
waits on a slow service and everything still reads with no internet.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import logging
import math
import re
import time
from collections import OrderedDict
from pathlib import Path

import httpx

from . import geo, net, orbits

log = logging.getLogger("map")
NWS = "https://api.weather.gov"
SWPC = "https://services.swpc.noaa.gov/products/"
US = {"US", "PR", "GU", "VI", "AS", "MP"}


class Feed:
    def __init__(self, name: str, folder: Path, every: float, fetch, keep: float = 30 * 86400, says: str = "") -> None:
        self.name, self.file, self.every, self.fetch, self.keep = name, folder / f"{name}.json", every, fetch, keep
        self.says = says or name
        self.data, self.at, self.key, self.error = None, 0.0, "", ""
        self.failures, self.rest = 0, 0.0          # no new try before this time
        self.task: asyncio.Task | None = None
        try:
            kept = json.loads(self.file.read_text())
            if isinstance(kept, dict) and time.time() - float(kept["at"]) < keep:
                self.data, self.at, self.key = kept["data"], float(kept["at"]), str(kept["key"])
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def view(self, key: str = "") -> dict:
        """The answer on hand, for this key (a place), with its age. Never waits."""
        mine = self.data is not None and self.key == key
        return {"data": self.data if mine else None, "at": round(self.at) if mine else None, "error": self.error, "busy": bool(self.task and not self.task.done())}

    def due(self, key: str = "") -> bool:
        return time.time() >= self.rest and (self.data is None or self.key != key or time.time() - self.at >= self.every)

    async def _renew(self, key: str, args: tuple) -> None:
        try:
            data = await self.fetch(*args)
            self.data, self.at, self.key, self.error, self.failures, self.rest = data, time.time(), key, "", 0, 0.0
            body = json.dumps({"at": self.at, "key": key, "data": data}, separators=(",", ":")).encode()
            await asyncio.to_thread(net.write, self.file, body)
        except net.NetError as err:
            self.failures += 1
            pause = max(err.wait, min(3600.0, 30 * 2 ** min(7, self.failures)))
            self.error, self.rest = str(err), time.time() + pause
            if self.failures == 1:
                log.info("%s: %s", self.name, err)
        except OSError as err:
            log.warning("%s: %s", self.name, err)
        except (KeyError, TypeError, ValueError, IndexError, AttributeError) as err:
            self.failures += 1
            self.error, self.rest = f"{self.says} sent something that could not be read.", time.time() + 1800
            log.warning("%s: %r", self.name, err)

    async def get(self, key: str = "", args: tuple = (), wait: float = 0) -> dict:
        """What is on hand, starting a renewal when it is due. wait: how long to hold for a first answer."""
        if (self.task is None or self.task.done()) and self.due(key):
            self.task = asyncio.get_running_loop().create_task(self._renew(key, args))
        if wait and self.task and not self.task.done() and (self.data is None or self.key != key):
            await asyncio.wait({self.task}, timeout=wait)
        return self.view(key)

    async def close(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)


def _num(v, digits: int = 1) -> float | None:
    ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    return round(float(v), digits) if ok else None


def _text(v, limit: int = 200) -> str:
    return " ".join(v.split())[:limit] if isinstance(v, str) else ""


def when(text) -> float | None:
    try:
        d = datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=datetime.UTC)).timestamp()


# Weather --------------------------------------------------------------------------------------

def sky(text: str, day: bool = True) -> str:
    """The icon for a forecast in words."""
    t = text.lower()
    for pattern, name in (("thunder", "bolt"), ("snow|flurr|blizzard|sleet|ice|freezing|wintry", "snow"), ("rain|shower|drizzle", "rain"),
                          ("fog|haze|smoke|mist", "fog"), ("wind|breezy|blustery", "wind")):
        if re.search(pattern, t):
            return name
    if "partly" in t or "mostly sunny" in t or "mostly clear" in t:
        return "partly" if day else "partly-night"
    if "cloud" in t or "overcast" in t:
        return "cloud"
    return "sun" if day else "moon"


def _celsius(value, unit) -> float | None:
    v = _num(value, 2)
    return v if v is None or unit != "F" else round((v - 32) / 1.8, 1)


def _kmh(text) -> float | None:
    """"5 to 10 mph" as its upper number, in km/h."""
    found = re.findall(r"[0-9]{1,3}", str(text))
    return round(float(found[-1]) * 1.609344, 1) if found else None


def _degrees(name) -> float | None:
    return geo.POINTS.index(name) * 22.5 if name in geo.POINTS else None


def nws_hours(data: dict) -> list[dict]:
    out = []
    for p in data["properties"]["periods"][:72]:
        out.append({"t": when(p["startTime"]), "c": _celsius(p.get("temperature"), p.get("temperatureUnit")),
                    "rain": _num((p.get("probabilityOfPrecipitation") or {}).get("value"), 0), "wind": _kmh(p.get("windSpeed")),
                    "from": _degrees(p.get("windDirection")), "text": _text(p.get("shortForecast"), 80),
                    "icon": sky(p.get("shortForecast") or "", p.get("isDaytime") is not False)})
    return [h for h in out if h["t"] and h["c"] is not None]


def nws_days(data: dict) -> list[dict]:
    """The day and night halves of the forecast as whole days."""
    days: OrderedDict = OrderedDict()
    for p in data["properties"]["periods"][:16]:
        date = str(p["startTime"])[:10]
        d = days.setdefault(date, {"t": when(p["startTime"]), "date": date, "high": None, "low": None, "rain": 0, "text": "", "detail": [], "icon": ""})
        c, day = _celsius(p.get("temperature"), p.get("temperatureUnit")), p.get("isDaytime") is not False
        d["high" if day else "low"] = c
        d["rain"] = max(d["rain"], _num((p.get("probabilityOfPrecipitation") or {}).get("value"), 0) or 0)
        d["detail"].append([_text(p.get("name"), 40), _text(p.get("detailedForecast"), 900)])
        if day or not d["text"]:
            d["text"], d["icon"] = _text(p.get("shortForecast"), 80), sky(p.get("shortForecast") or "", day)
    return list(days.values())


def nws_now(data: dict) -> dict | None:
    p = data["properties"]
    v = lambda k, d=1: _num((p.get(k) or {}).get("value"), d)  # noqa: E731
    if v("temperature") is None:
        return None
    pressure = v("seaLevelPressure") or v("barometricPressure")
    return {"c": v("temperature"), "feels": v("windChill") if v("windChill") is not None else v("heatIndex"), "wind": v("windSpeed"), "gust": v("windGust"),
            "from": v("windDirection", 0), "humidity": v("relativeHumidity", 0), "pressure": round(pressure / 100, 1) if pressure else None,
            "sight": round(v("visibility") / 1000, 1) if v("visibility") else None, "text": _text(p.get("textDescription"), 60), "at": when(p.get("timestamp")),
            "icon": ""}


WMO = {0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Cloudy", 45: "Fog", 48: "Freezing fog", 51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle",
       56: "Freezing drizzle", 57: "Freezing drizzle", 61: "Light rain", 63: "Rain", 65: "Heavy rain", 66: "Freezing rain", 67: "Freezing rain", 71: "Light snow",
       73: "Snow", 75: "Heavy snow", 77: "Snow grains", 80: "Light showers", 81: "Showers", 82: "Heavy showers", 85: "Snow showers", 86: "Heavy snow showers",
       95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Thunderstorm with hail"}


def open_meteo(d: dict) -> dict:
    now, hours, days = d["current"], d["hourly"], d["daily"]
    text = lambda code: WMO.get(code, "")  # noqa: E731
    return {
        "source": "Open-Meteo", "station": "",
        "now": {"c": _num(now["temperature_2m"]), "feels": _num(now.get("apparent_temperature")), "wind": _num(now.get("wind_speed_10m")),
                "gust": _num(now.get("wind_gusts_10m")), "from": _num(now.get("wind_direction_10m"), 0), "humidity": _num(now.get("relative_humidity_2m"), 0),
                "pressure": _num(now.get("pressure_msl")), "sight": None, "text": text(now.get("weather_code")), "at": now["time"],
                "icon": sky(text(now.get("weather_code")), bool(now.get("is_day", 1)))},
        "hours": [{"t": t, "c": _num(c), "rain": _num(r, 0), "wind": _num(w), "from": _num(f, 0), "text": text(k), "icon": sky(text(k), bool(day))}
                  for t, c, r, w, f, k, day in zip(hours["time"], hours["temperature_2m"], hours["precipitation_probability"], hours["wind_speed_10m"],
                                                   hours["wind_direction_10m"], hours["weather_code"], hours["is_day"]) if _num(c) is not None][:72],
        "days": [{"t": t, "date": time.strftime("%Y-%m-%d", time.gmtime(t + (d.get("utc_offset_seconds") or 0))), "high": _num(a), "low": _num(b), "rain": _num(r, 0) or 0, "text": text(k), "detail": [], "icon": sky(text(k))}
                 for t, a, b, r, k in zip(days["time"], days["temperature_2m_max"], days["temperature_2m_min"], days["precipitation_probability_max"], days["weather_code"])]}


# Warnings --------------------------------------------------------------------------------------------

RANK = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3}


def _in_ring(lat: float, lon: float, ring: list) -> bool:
    inside = False
    for i in range(len(ring)):
        (x1, y1), (x2, y2) = ring[i][:2], ring[i - 1][:2]
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _covers(shape: dict | None, lat: float, lon: float) -> bool:
    if not shape:
        return False
    many = shape["coordinates"] if shape.get("type") == "MultiPolygon" else [shape["coordinates"]] if shape.get("type") == "Polygon" else []
    return any(p and _in_ring(lat, lon, p[0]) and not any(_in_ring(lat, lon, hole) for hole in p[1:]) for p in many)


def parse_alerts(data: dict) -> list[dict]:
    out = []
    for f in data["features"][:600]:
        p = f["properties"]
        if p.get("status") != "Actual" or p.get("messageType") == "Cancel":
            continue
        shape = f.get("geometry") if isinstance(f.get("geometry"), dict) and f["geometry"].get("type") in ("Polygon", "MultiPolygon") else None
        out.append({"id": _text(p.get("id"), 200), "event": _text(p.get("event"), 80), "severity": _text(p.get("severity"), 20), "area": _text(p.get("areaDesc"), 600),
                    "from": when(p.get("onset") or p.get("effective")), "until": when(p.get("ends") or p.get("expires")), "headline": _text(p.get("headline"), 300),
                    "text": str(p.get("description") or "")[:4000], "do": str(p.get("instruction") or "")[:2000], "by": _text(p.get("senderName"), 80),
                    "zones": [z for z in (p.get("geocode") or {}).get("UGC", []) if isinstance(z, str)][:400], "shape": shape})
    out.sort(key=lambda a: RANK.get(a["severity"], 4))
    return out


def tone(severity: str) -> str:
    return "bad" if severity in ("Extreme", "Severe") else "warn" if severity == "Moderate" else "power"


def alerts_here(alerts: list[dict], zones: list[str], lat: float, lon: float) -> list[dict]:
    """The ones in force for this place: by the exact outline where a warning has one, else by county and zone."""
    now = time.time()
    return [a for a in alerts if (a["until"] or now + 1) > now and (_covers(a["shape"], lat, lon) if a["shape"] else bool(set(a["zones"]) & set(zones)))]


# Radio conditions -------------------------------------------------------------------------------------

STEPS = ("Poor", "Fair", "Good")
FIELD = ((3, "quiet"), (4, "unsettled"), (5, "active"), (99, "stormy"))


def bands(flux: float, k: float) -> list[dict]:
    """The short wave bands by day and by night, from the usual rule of thumb: the sun opens the high ones, a storm closes all."""
    down = 2 if k >= 6 else 1 if k >= 4 else 0

    def step(good: float, fair: float) -> str:
        return STEPS[max(0, (2 if flux >= good else 1 if flux >= fair else 0) - down)]
    return [{"band": "80 to 40 m", "mhz": "3.5 to 7.3", "day": step(999, 0), "night": step(0, 0)},
            {"band": "30 to 20 m", "mhz": "10.1 to 14.4", "day": step(75, 0), "night": step(130, 85)},
            {"band": "17 to 15 m", "mhz": "18.1 to 21.5", "day": step(115, 85), "night": step(170, 115)},
            {"band": "12 to 10 m", "mhz": "24.9 to 29.7", "day": step(145, 110), "night": step(999, 180)}]


def space_words(flux: float | None, k: float | None, scales: dict) -> dict:
    """The sun and the earth's field, as sentences."""
    if k is None or flux is None:
        return {"title": "Not known yet", "text": "", "tone": ""}
    field = next(word for top, word in FIELD if k < top)
    title = {"quiet": "Good conditions", "unsettled": "Fair conditions", "active": "Disturbed conditions", "stormy": "A geomagnetic storm"}[field]
    if field == "quiet" and flux < 90:
        title = "Quiet, but the sun is weak"
    parts = [f"The earth's magnetic field is {field} (K {k:.0f})."]
    parts.append("The sun is strong, so the bands from 15 m up open by day." if flux >= 120 else "The sun is middling: 20 m is the band by day." if flux >= 90
                 else "The sun is weak: use 20 m by day and 40 or 80 m by night, and expect little above 15 m.")
    blackout, storm = scales.get("R", 0), scales.get("S", 0)
    if blackout:
        parts.append("A flare is blacking out short wave on the daylit side of the earth.")
    if storm:
        parts.append("A radiation storm is closing paths over the poles.")
    if k >= 5:
        parts.append("Satellite and GPS signals may flutter, and VHF may bounce off the aurora to the north.")
    return {"title": title, "text": " ".join(parts), "tone": "bad" if k >= 6 or blackout >= 3 else "warn" if k >= 4 or blackout else "ok"}


def parse_space(flux, table, scales) -> dict:
    f = _num(flux[0]["flux"], 0)
    rows = []
    for r in table:
        t, k = when(r.get("time_tag")), _num(r.get("kp", r.get("Kp")), 2)
        if t and k is not None:
            rows.append([round(t), k, 0 if r.get("observed") in ("observed", None) else 1])
    rows.sort()
    past = [r for r in rows if not r[2] and r[0] <= time.time()]
    k = past[-1][1] if past else None
    level = {}
    for name in "RSG":
        v = str(((scales.get("0") or {}).get(name) or {}).get("Scale") or "0")
        level[name] = int(v) if v in "012345" else 0
    return {"flux": f, "k": k, "rows": rows[-60:], "scales": level, "words": space_words(f, k, level), "bands": bands(f or 70, k or 0)}


# Aircraft and earthquakes ---------------------------------------------------------------------------------

def parse_aircraft(data: dict) -> list[dict]:
    out = []
    for a in data["ac"][:800]:
        lat, lon = _num(a.get("lat"), 5), _num(a.get("lon"), 5)
        if lat is None or lon is None or not re.fullmatch(r"~?[0-9a-f]{6}", str(a.get("hex"))):
            continue
        feet = 0 if a.get("alt_baro") == "ground" else _num(a.get("alt_baro"), 0)
        out.append({"id": a["hex"], "name": _text(a.get("flight"), 10) or _text(a.get("r"), 10) or a["hex"].upper(), "reg": _text(a.get("r"), 10),
                    "type": _text(a.get("t"), 6), "lat": lat, "lon": lon, "m": round(feet * 0.3048) if feet is not None else None, "ground": a.get("alt_baro") == "ground",
                    "kmh": round(_num(a.get("gs")) * 1.852) if _num(a.get("gs")) is not None else None, "track": _num(a.get("track"), 0),
                    "climb": round((_num(a.get("baro_rate")) or 0) * 0.00508, 1), "squawk": _text(a.get("squawk"), 4), "old": _num(a.get("seen_pos")) or 0,
                    "trouble": a.get("emergency") not in (None, "none", "") or a.get("squawk") in ("7500", "7600", "7700")})
    return out


def parse_quakes(data: dict) -> list[dict]:
    out = []
    for f in data["features"][:1500]:
        p, c = f["properties"], f["geometry"]["coordinates"]
        if _num(p.get("mag")) is not None and _num(c[0]) is not None and _num(c[1]) is not None:
            out.append({"id": _text(f.get("id"), 30), "mag": _num(p["mag"]), "where": _text(p.get("place"), 120), "t": round((p.get("time") or 0) / 1000),
                        "lon": _num(c[0], 3), "lat": _num(c[1], 3), "deep": _num(c[2]) if len(c) > 2 else None})
    return out


class Budget:
    """A free service's daily allowance, spread so that a screen left open does not use it up."""

    def __init__(self, a_day: int, quick: float) -> None:
        self.a_day, self.quick, self.used, self.began = a_day, quick, 0, 0.0

    def pause(self) -> float | None:
        """Seconds to leave between requests now, or None when today's are gone."""
        if time.time() - self.began > 86400:
            self.used, self.began = 0, time.time()
        left = self.a_day - self.used
        if left <= 0:
            return None
        return self.quick if left > self.a_day * 0.4 else max(self.quick, (self.began + 86400 - time.time()) / left)


class Radar:
    """Radar pictures: NOAA's composite of the United States, or RainViewer's elsewhere. Tiles pass through here
    so they are kept for the slider, and so the service sees this tool's name and not the page's."""

    US = (-126.0, 23.0, -65.0, 50.0)
    IOWA = "https://mesonet.agron.iastate.edu/c/tile.py/1.0.0/ridge::USCOMP-N0Q-"
    RAIN = "https://tilecache.rainviewer.com"

    def __init__(self, http: httpx.AsyncClient) -> None:
        self.http, self.kept, self.size, self.gate = http, OrderedDict(), 0, asyncio.Semaphore(4)
        self.frames: dict[int, str] = {}
        self.asked: list[float] = []

    def in_us(self, lat: float, lon: float) -> bool:
        w, s, e, n = self.US
        return w <= lon <= e and s <= lat <= n

    def iowa(self) -> dict:
        """The last hour, ten minutes apart. A composite is made for every five minutes and is ready about six after."""
        last = int((time.time() - 400) // 300 * 300)
        self.frames = {t: self.IOWA + time.strftime("%Y%m%d%H%M", time.gmtime(t)) for t in range(last - 3600, last + 1, 600)}
        return {"frames": sorted(self.frames), "max_zoom": 8, "credit": "Radar: NOAA NEXRAD by Iowa State University"}

    def rainviewer(self, data: dict) -> dict:
        got = {}
        for f in data["radar"]["past"][-7:]:
            if re.fullmatch(r"/v2/radar/[A-Za-z0-9_-]{4,40}", str(f.get("path"))) and isinstance(f.get("time"), int):
                got[f["time"]] = self.RAIN + f["path"]
        self.frames = got
        return {"frames": sorted(got), "max_zoom": 7, "credit": "Weather data by RainViewer (rainviewer.com)"}

    async def tile(self, t: int, z: int, x: int, y: int) -> bytes:
        base = self.frames.get(t)
        if base is None or not 0 <= z <= 8 or not 0 <= x < 1 << z or not 0 <= y < 1 << z:
            raise net.NetError("There is no radar picture for that time.", 404)
        key = (t, z, x, y)
        if key in self.kept:
            self.kept.move_to_end(key)
            return self.kept[key]
        async with self.gate:
            if key in self.kept:
                return self.kept[key]
            now = time.time()
            self.asked = [a for a in self.asked if now - a < 60]
            if len(self.asked) >= 90:
                raise net.NetError("The radar is resting for a moment.", 429)
            self.asked.append(now)
            rain = base.startswith(self.RAIN)
            data = await net.get(self.http, "The radar", f"{base}/256/{z}/{x}/{y}/2/1_1.png" if rain else f"{base}/{z}/{x}/{y}.png", limit=400_000, timeout=12)
            if data[:8] != b"\x89PNG\r\n\x1a\n":
                raise net.NetError("The radar sent something that is not a picture.")
            self.kept[key] = data
            self.size += len(data)
            while self.size > 12_000_000:
                self.size -= len(self.kept.popitem(last=False)[1])
            return data


class Sources:
    """Every feed, and the requests behind it."""

    def __init__(self, folder: Path, http: httpx.AsyncClient) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.http = http
        self.budget = Budget(450, 12)            # adsb.lol allows 500 a day without a key
        self.radar = Radar(http)
        self.weather = Feed("weather", folder, 1800, self._weather, says="The weather service")
        self.zones = Feed("zones", folder, 30 * 86400, self._zones, keep=90 * 86400, says="The weather service")
        self.alerts = Feed("alerts", folder, 240, self._alerts, keep=86400, says="The weather service")
        self.space = Feed("space", folder, 1800, self._space, says="The space weather service")
        self.quakes = Feed("quakes", folder, 900, self._quakes, says="The earthquake service")
        self.elements = Feed("elements", folder, 20 * 3600, self._elements, keep=60 * 86400, says="CelesTrak")
        self.aircraft = Feed("aircraft", folder, 12, self._aircraft, keep=600, says="The aircraft service")
        self.rain = Feed("rainviewer", folder, 300, self._rainviewer, keep=7200, says="The radar")
        self.all = (self.weather, self.zones, self.alerts, self.space, self.quakes, self.elements, self.aircraft, self.rain)

    async def close(self) -> None:
        for f in self.all:
            await f.close()

    # Every place below has been rounded to a tenth of a degree before it gets here.

    async def _weather(self, lat: float, lon: float, country: str) -> dict:
        if country not in US:
            return open_meteo(await net.get_json(self.http, "Open-Meteo", "https://api.open-meteo.com/v1/forecast", {
                "latitude": lat, "longitude": lon, "timeformat": "unixtime", "timezone": "auto", "forecast_days": 7,
                "current": "temperature_2m,relative_humidity_2m,apparent_temperature,is_day,weather_code,wind_speed_10m,wind_direction_10m,wind_gusts_10m,pressure_msl",
                "hourly": "temperature_2m,precipitation_probability,weather_code,wind_speed_10m,wind_direction_10m,is_day",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"}))
        name = "The National Weather Service"
        about = (await net.get_json(self.http, name, f"{NWS}/points/{lat:g},{lon:g}"))["properties"]
        days, hours, near = await asyncio.gather(net.get_json(self.http, name, about["forecast"]), net.get_json(self.http, name, about["forecastHourly"]),
                                                 net.get_json(self.http, name, about["observationStations"]), return_exceptions=True)
        for got in (days, hours):
            if isinstance(got, BaseException):
                raise got
        now, station = None, ""
        for s in (near["features"][:3] if isinstance(near, dict) else []):
            ident = str(s["properties"]["stationIdentifier"])
            if not re.fullmatch(r"[A-Z0-9]{3,8}", ident):
                continue
            try:
                now = nws_now(await net.get_json(self.http, name, f"{NWS}/stations/{ident}/observations/latest"))
            except net.NetError:
                continue
            if now:
                station = _text(s["properties"].get("name"), 60)
                break
        out = {"source": "National Weather Service", "station": station, "now": now, "hours": nws_hours(hours), "days": nws_days(days)}
        first = out["hours"][0] if out["hours"] else None
        if first:
            if now is None:
                out["now"] = {**{k: None for k in ("feels", "gust", "humidity", "pressure", "sight")}, "c": first["c"], "wind": first["wind"], "from": first["from"],
                              "text": first["text"], "at": first["t"], "icon": first["icon"]}
            else:
                now["icon"] = sky(now["text"] or first["text"], "moon" not in first["icon"] and "night" not in first["icon"])
                now["text"] = now["text"] or first["text"]
        return out

    async def _zones(self, corners: list) -> list[str]:
        """The county and forecast zones around here. Asked for the four corners of the rounded square the place is in,
        so a place near a county line is told about both counties, and never misses its own."""
        found: set[str] = set()
        for lat, lon in corners:
            p = (await net.get_json(self.http, "The National Weather Service", f"{NWS}/points/{lat:g},{lon:g}"))["properties"]
            for key in ("forecastZone", "county", "fireWeatherZone"):
                m = re.search(r"/([A-Z]{2}[CZ][0-9]{3})$", str(p.get(key)))
                if m:
                    found.add(m.group(1))
        return sorted(found)

    async def _alerts(self, zones: list[str]) -> list[dict]:
        states = sorted({z[:2] for z in zones})
        return parse_alerts(await net.get_json(self.http, "The National Weather Service", f"{NWS}/alerts/active", {"area": ",".join(states)}, limit=12_000_000))

    async def _space(self) -> dict:
        name = "The Space Weather Prediction Center"
        flux, table, scales = await asyncio.gather(net.get_json(self.http, name, SWPC + "summary/10cm-flux.json"),
                                                   net.get_json(self.http, name, SWPC + "noaa-planetary-k-index-forecast.json"),
                                                   net.get_json(self.http, name, SWPC + "noaa-scales.json"))
        return parse_space(flux, table, scales)

    async def _quakes(self) -> list[dict]:
        return parse_quakes(await net.get_json(self.http, "The US Geological Survey", "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_week.geojson"))

    async def _elements(self) -> dict:
        """CelesTrak asks for each group at most once per update, packed, and for nobody to press on after a refusal."""
        out: dict = {}
        for group in orbits.GROUPS:
            try:
                text = await net.get(self.http, "CelesTrak", "https://celestrak.org/NORAD/elements/gp.php", {"GROUP": group, "FORMAT": "csv"}, limit=2_000_000)
            except net.NetError as err:
                raise net.NetError(str(err), err.status, max(err.wait, 43200 if 300 <= err.status < 500 else 1800 if err.status else 0)) from None
            out.update({str(k): v for k, v in orbits.parse_elements(text.decode("utf-8", "replace")).items()})
        if not out:
            raise net.NetError("CelesTrak sent no satellites this tool knows.", 0, 43200)
        return out

    async def _aircraft(self, lat: float, lon: float) -> list[dict]:
        self.budget.used += 1
        got = parse_aircraft(await net.get_json(self.http, "adsb.lol", f"https://api.adsb.lol/v2/point/{lat:g}/{lon:g}/100"))
        self.aircraft.every = self.budget.pause() or 86400
        return got

    async def _rainviewer(self) -> dict:
        return await net.get_json(self.http, "RainViewer", "https://api.rainviewer.com/public/weather-maps.json")
