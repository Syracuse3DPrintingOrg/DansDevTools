import json
import re
import time
from urllib.parse import unquote

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import HERE, LAT, LON, World, fm_line, planet, tower_zip
from ddt_map import feeds, net, orbits, others, stations, tiles
from ddt_map.app import create_app

NWS = "https://api.weather.gov"


def zone(name):
    return f"{NWS}/zones/x/{name}"


def alert(event, severity, zones=(), shape=None, **more):
    return {"geometry": shape, "properties": {"id": f"urn:{event}", "status": "Actual", "messageType": "Alert", "event": event, "severity": severity, "areaDesc": "Somewhere",
                                              "effective": "2026-01-01T00:00:00Z", "expires": "2099-01-01T00:00:00Z", "geocode": {"UGC": list(zones)}, **more}}


def square(lat, lon, half):
    return {"type": "Polygon", "coordinates": [[[lon - half, lat - half], [lon + half, lat - half], [lon + half, lat + half], [lon - half, lat + half], [lon - half, lat - half]]]}


def fill(world):
    """Every service answering, about the made-up place."""
    hour = lambda n, c, text, rain, day=True: {"startTime": time.strftime("%Y-%m-%dT%H:00:00+00:00", time.gmtime(time.time() + n * 3600)), "temperature": c, "temperatureUnit": "F",  # noqa: E731
                                               "probabilityOfPrecipitation": {"value": rain}, "windSpeed": "5 to 10 mph", "windDirection": "NW", "shortForecast": text, "isDaytime": day, "name": "Today", "detailedForecast": text}
    world.answers.update({
        f"{NWS}/points/": lambda r: {"properties": {"forecast": f"{NWS}/f", "forecastHourly": f"{NWS}/h", "observationStations": f"{NWS}/s", "forecastZone": zone("NEZ001"),
                                                    "county": zone("NEC111" if "40.1" in str(r.url) else "NEC222"), "fireWeatherZone": None}},
        f"{NWS}/f": {"properties": {"periods": [hour(0, 32, "Snow", 80), hour(12, 14, "Clear", None, False), hour(24, 50, "Mostly Sunny", 0)]}},
        f"{NWS}/h": {"properties": {"periods": [hour(n, 32 + n, "Chance Rain Showers", 40) for n in range(30)]}},
        f"{NWS}/s": {"features": [{"properties": {"stationIdentifier": "KTST", "name": "Test Field"}}]},
        f"{NWS}/stations/KTST/observations/latest": {"properties": {"temperature": {"value": 1.5}, "windSpeed": {"value": 18}, "windDirection": {"value": 310}, "relativeHumidity": {"value": 70},
                                                                    "seaLevelPressure": {"value": 101320}, "textDescription": "Overcast", "timestamp": "2026-12-22T00:00:00+00:00"}},
        f"{NWS}/alerts/active": {"features": [alert("Wind Advisory", "Moderate", ["NEC222"]), alert("Tornado Warning", "Extreme", ["NEC999"], square(LAT, LON, 0.05), headline="Take cover", instruction="Go inside"),
                                              alert("Flood Warning", "Severe", ["NEC111"], square(LAT + 3, LON, 0.5)), alert("Frost", "Minor", ["NEC999"])]},
        f"{feeds.SWPC}summary/10cm-flux.json": [{"flux": 130}],
        f"{feeds.SWPC}noaa-planetary-k-index-forecast.json": [{"time_tag": "2020-01-01T00:00:00", "kp": 2.0, "observed": "observed"}, {"time_tag": "2099-01-01T00:00:00", "kp": 7.0, "observed": "predicted"}],
        f"{feeds.SWPC}noaa-scales.json": {"0": {"R": {"Scale": "0"}, "S": {"Scale": "0"}, "G": {"Scale": "1"}}},
        "https://api.adsb.lol/v2/point/": {"ac": [{"hex": "a00001", "flight": "TEST1  ", "lat": 40.2, "lon": -100.4, "alt_baro": 10000, "gs": 100, "track": 90, "t": "B738"},
                                                  {"hex": "a00002", "lat": 40.3, "lon": -100.4, "alt_baro": "ground"}, {"hex": "zz", "lat": 1, "lon": 1}, {"hex": "a00003"}]},
        "https://earthquake.usgs.gov/": {"features": [{"id": "q1", "properties": {"mag": 4.2, "place": "Nowhere", "time": 1797000000000}, "geometry": {"coordinates": [-100, 41, 5]}}]},
        "https://celestrak.org/NORAD/elements/gp.php": lambda r: __import__("test_orbits").ELEMENTS.encode(),
        "https://mesonet.agron.iastate.edu/": b"\x89PNG\r\n\x1a\n" + b"tile"})


def test_nothing_that_leaves_says_exactly_where_the_device_is(client, world, monkeypatch):
    monkeypatch.setattr(tiles, "DETAIL", {"roads": 7, "streets": 8, "buildings": 9})
    fill(world)
    data, _ = planet(7)
    world.answers[tiles.BUILDS] = [{"key": "20300101.pmtiles", "version": "4.15.2"}]
    world.answers[tiles.BUILD] = World.file(data)
    client.post("/api/place", json=HERE).raise_for_status()
    for path in ("weather", "alerts", "space", "aircraft", "quakes", "radar", "sky", "others", "offers", "nearby", "summary", "state"):
        assert client.get(f"/api/{path}").status_code == 200, path
    frame = client.get("/api/radar").json()["frames"][-1]
    assert client.get(f"/api/radar/{frame}/5/7/12.png").status_code == 200
    assert client.post("/api/area/size", json={"radius": 25, "detail": "roads"}).status_code == 200
    client.post("/api/lists/stations")
    client.post("/api/lists/radio")
    outside = [r for r in world.asked if r.url.host != "127.0.0.1"]
    assert {r.url.host for r in outside} >= {"api.weather.gov", "api.adsb.lol", "celestrak.org", "earthquake.usgs.gov", "mesonet.agron.iastate.edu", "build.protomaps.com", "services.swpc.noaa.gov"}
    for r in outside:
        sent = unquote(str(r.url)) + json.dumps(dict(r.headers)) + r.content.decode("latin-1")
        assert r.url.host in net.HOSTS and r.url.scheme == "https"
        assert r.headers["user-agent"] == net.AGENT
        for exact in ("40.12", "100.54"):
            assert exact not in sent, sent
        assert not re.search(r"-?(?:40|100)\.[0-9]{2,}", unquote(str(r.url))), r.url


def test_the_place_is_for_tools_on_this_device_only(client, world, device):
    assert client.get("/api/place").json() == {"set": False}
    client.post("/api/place", json={**HERE, "name": "Test Bench"})
    got = client.get("/api/place").json()
    assert {k: got[k] for k in ("set", "lat", "lon", "name", "source")} == {"set": True, "lat": LAT, "lon": LON, "name": "Test Bench", "source": "person"}
    assert abs(got["changed"] - time.time()) < 5
    for headers in ({"x-forwarded-for": "192.0.2.9"}, {"forwarded": "for=192.0.2.9"}, {"x-real-ip": "192.0.2.9"}, {"host": "map.example.com"}):
        assert client.get("/api/place", headers=headers).status_code == 403
    with TestClient(client.app, base_url="http://127.0.0.1:8840", client=("192.0.2.9", 4000)) as far:
        assert far.get("/api/place").status_code == 403
    assert "access-control-allow-origin" not in client.get("/api/place", headers={"origin": "http://example.com"}).headers


def test_the_place_is_kept_and_named_after_the_nearest_town(client, device):
    got = client.post("/api/place", json={"lat": 39.75, "lon": -105.0, "source": "gps"}).json()
    assert (got["name"], got["region"], got["country"], got["source"]) == ("Denver", "CO", "US", "gps") and got["elev"] > 1500
    assert json.loads((device / "state" / "settings.json").read_text())["place"]["lat"] == 39.75
    for bad in ({}, {"lat": 95, "lon": 0}, {"lat": "40", "lon": 0}, {"lat": True, "lon": 0}, {"lat": 1, "lon": 1, "elev": 1e9}, {"lat": 1}):
        r = client.post("/api/place", json=bad)
        assert r.status_code == 400 and r.json()["detail"].endswith(".")
    assert client.get("/api/state").json()["place"]["name"] == "Denver"
    client.post("/api/place/clear")
    assert client.get("/api/state").json()["place"] is None


def test_pages_that_need_a_place_say_so(client):
    for path in ("nearby", "weather", "alerts", "sky", "aircraft", "radar", "path?lat=1&lon=1"):
        r = client.get(f"/api/{path}")
        assert r.status_code == 409 and "Set your place" in r.json()["detail"]
    assert client.get("/api/summary").json()["text"] == "Set your place to begin"


def test_settings(client):
    assert client.post("/api/settings", json={"units": "metric", "near_m": 12}).json()["near_m"] == 12
    for bad in ({}, {"units": "furlongs"}, {"near_m": 0}, {"near_m": "5"}, {"watch": 1}, {"stars": ["x"]}, {"stars": [True]}, {"place": None}, {"color": 1}):
        assert client.post("/api/settings", json=bad).status_code == 400
    assert client.get("/api/state").json()["settings"]["units"] == "metric"


def test_another_sites_page_cannot_act_or_read_the_rest(client):
    evil = {"origin": "http://example.com"}
    assert client.post("/api/place", json=HERE, headers=evil).status_code == 403
    assert client.post("/api/area/remove", headers=evil).status_code == 403
    # The library, the lettering and the tiles are for any tool's page. Nothing else is.
    for path in ("/tiles/world.pmtiles", "/static/embed.js", "/static/vendor/maplibre-gl.mjs", "/static/fonts/regular/0-255.pbf"):
        assert client.get(path, headers=evil).headers["access-control-allow-origin"] == "*", path
    for path in ("/api/state", "/api/others", "/api/summary", "/panel", "/static/panel.js", "/static/touch/touch.js"):
        assert "access-control-allow-origin" not in client.get(path, headers=evil).headers, path
    ask = client.options("/tiles/area.pmtiles", headers={**evil, "access-control-request-headers": "range"})
    assert ask.status_code == 204 and "range" in ask.headers["access-control-allow-headers"]


def test_the_map_file_is_served_by_range(client, device):
    assert client.get("/tiles/area.pmtiles").status_code == 404
    (device / "state" / "area.pmtiles").write_bytes(bytes(range(256)) * 10)
    r = client.get("/tiles/area.pmtiles", headers={"range": "bytes=10-19"})
    assert r.status_code == 206 and r.content == bytes(range(10, 20)) and r.headers["content-range"] == "bytes 10-19/2560"
    assert client.get("/tiles/../settings.json").status_code == 404


def test_warnings_for_here_and_for_elsewhere(client, world):
    fill(world)
    client.post("/api/place", json=HERE)
    got = client.get("/api/alerts").json()
    # The tornado by its outline, though its county list does not name ours; the advisory by a county that touches the rounded square.
    assert [(a["event"], a["tone"]) for a in got["here"]] == [("Tornado Warning", "bad"), ("Wind Advisory", "warn")]
    assert [a["event"] for a in got["all"]] == ["Tornado Warning", "Flood Warning"]        # the ones with an area to draw
    s = client.get("/api/summary").json()
    assert s["text"].startswith("Tornado Warning") and s["tone"] == "bad" and [a["title"] for a in s["alerts"]] == ["Tornado Warning", "Wind Advisory"]
    client.post("/api/settings", json={"watch": False})
    assert client.get("/api/summary").json()["alerts"] == []


def test_the_forecast(client, world):
    fill(world)
    client.post("/api/place", json=HERE)
    d = client.get("/api/weather").json()["data"]
    assert d["now"]["c"] == 1.5 and d["now"]["text"] == "Overcast" and d["station"] == "Test Field" and d["now"]["pressure"] == 1013.2
    assert d["hours"][0]["c"] == 0 and d["hours"][0]["wind"] == pytest.approx(16.1) and d["hours"][0]["from"] == 315 and d["hours"][0]["icon"] == "rain"
    assert d["days"][0]["high"] == 0 and d["days"][0]["icon"] == "snow" and d["days"][0]["rain"] == 80


def test_the_forecast_outside_the_united_states(client, world):
    client.post("/api/place", json={"lat": 48.21, "lon": 16.37})
    now = int(time.time())
    world.answers["https://api.open-meteo.com/"] = {
        "utc_offset_seconds": 3600, "current": {"time": now, "temperature_2m": 3.0, "weather_code": 71, "is_day": 1, "wind_speed_10m": 10},
        "hourly": {"time": [now, now + 3600], "temperature_2m": [3, None], "precipitation_probability": [60, 0], "weather_code": [71, 0], "wind_speed_10m": [1, 1], "wind_direction_10m": [90, 90], "is_day": [1, 1]},
        "daily": {"time": [now], "temperature_2m_max": [4], "temperature_2m_min": [-2], "precipitation_probability_max": [60], "weather_code": [71]}}
    d = client.get("/api/weather").json()["data"]
    assert d["source"] == "Open-Meteo" and d["now"]["text"] == "Light snow" and d["days"][0]["icon"] == "snow" and len(d["hours"]) == 1
    assert client.get("/api/alerts").json()["covered"] is False
    assert not world.urls("weather.gov")


def test_offline_keeps_the_last_word_with_its_age(client, world, device):
    fill(world)
    client.post("/api/place", json=HERE)
    first = client.get("/api/weather").json()
    world.answers.clear()
    feed = client.app.state.map.sources.weather
    feed.at -= 7200
    client.get("/api/weather")
    time.sleep(0.1)
    later = client.get("/api/weather").json()
    assert later["data"] == first["data"] and later["at"] < time.time() - 7000 and "online" in later["error"]
    n = len(world.asked)
    client.get("/api/weather")
    assert len(world.asked) == n                      # and it does not ask again at once
    # A restart still has it.
    with TestClient(create_app(device / "state", httpx.MockTransport(world), watch=False), base_url="http://127.0.0.1", client=("127.0.0.1", 1)) as again:
        assert again.get("/api/weather").json()["data"] == first["data"]


def test_a_service_that_asks_for_a_rest_gets_it(client, world):
    client.post("/api/place", json=HERE)
    world.answers["https://earthquake.usgs.gov/"] = lambda r: httpx.Response(429, headers={"retry-after": "900"})
    assert "pause" in client.get("/api/quakes").json()["error"]
    assert client.app.state.map.sources.quakes.rest > time.time() + 800
    world.answers["https://celestrak.org/"] = 403
    client.get("/api/sky")
    assert client.app.state.map.sources.elements.rest > time.time() + 40000      # CelesTrak blocks those who press on
    world.answers["https://earthquake.usgs.gov/"] = b"<html>"
    client.app.state.map.sources.quakes.rest = 0
    assert "could not be read" in client.get("/api/quakes").json()["error"]


def test_the_free_aircraft_allowance_is_not_used_up():
    b = feeds.Budget(450, 12)
    assert b.pause() == 12
    b.used = 400
    assert b.pause() > 1000
    b.used = 450
    assert b.pause() is None
    b.began -= 86401
    assert b.pause() == 12


def test_aircraft(client, world):
    fill(world)
    client.post("/api/place", json=HERE)
    got = client.get("/api/aircraft").json()
    assert [(a["name"], a["m"], a["ground"]) for a in got["data"]] == [("TEST1", 3048, False), ("A00002", 0, True)]
    client.app.state.map.sources.budget.used = 450
    assert "tomorrow" in client.get("/api/aircraft").json()["error"]


def test_radar_tiles_are_only_those_offered(client, world):
    fill(world)
    client.post("/api/place", json=HERE)
    t = client.get("/api/radar").json()["frames"][-1]
    good = client.get(f"/api/radar/{t}/6/14/24.png")
    assert good.status_code == 200 and good.headers["content-type"] == "image/png"
    n = len(world.asked)
    client.get(f"/api/radar/{t}/6/14/24.png")
    assert len(world.asked) == n                      # kept
    for bad in (f"{t + 1}/6/14/24", f"{t}/9/14/24", f"{t}/6/64/24", f"{t}/6/-1/24"):
        assert client.get(f"/api/radar/{bad}.png").status_code == 404, bad
    assert len(world.asked) == n
    world.answers["https://mesonet.agron.iastate.edu/"] = b"<script>"
    assert client.get(f"/api/radar/{t}/6/15/24.png").status_code == 503


def test_radio_conditions():
    words = feeds.space_words
    assert words(84, 1, {})["title"] == "Quiet, but the sun is weak" and words(150, 2, {})["title"] == "Good conditions"
    assert words(150, 6.3, {})["tone"] == "bad" and "aurora" in words(150, 6.3, {})["text"] and "flare" in words(150, 1, {"R": 2})["text"]
    good, storm = feeds.bands(160, 1), feeds.bands(160, 6)
    assert [b["day"] for b in good] == ["Fair", "Good", "Good", "Good"] and {b["day"] for b in storm} == {"Poor"}
    assert [b["day"] for b in feeds.bands(70, 1)] == ["Fair", "Fair", "Poor", "Poor"]


def test_the_newest_k_that_was_measured_is_shown_not_the_forecast(client, world):
    fill(world)
    got = client.get("/api/space").json()["data"]
    assert got["k"] == 2.0 and got["flux"] == 130 and got["scales"] == {"R": 0, "S": 0, "G": 1}


def test_the_sky(client, world):
    fill(world)
    client.post("/api/place", json=HERE)
    got = client.get("/api/sky").json()
    assert {s["name"] for s in got["sats"]} == {"ISS", "GOES-19 (East)"} and got["passes"] and all(p["id"] == 25544 for p in got["passes"])
    p = got["passes"][0]
    one = client.get(f"/api/sky/25544?rise={p['rise']}").json()
    assert one["pass"]["rise"] == p["rise"] and one["path"] and one["track"] and one["doppler"][0][1] > 0 > one["doppler"][0][2]
    assert client.get("/api/sky/1").status_code == 404 and client.get("/api/sky/27607").status_code == 404
    assert len(world.urls("celestrak")) == len(orbits.GROUPS)                  # each group once


# Points from other tools --------------------------------------------------------------------

def tool(device, name, **more):
    folder = device / "opt" / name
    folder.mkdir()
    (folder / "tool.toml").write_text("".join(f"{k} = {json.dumps(v)}\n" for k, v in {"name": name, "title": name.title(), "port": 9100, **more}.items()))


def point(lon=-100.4, lat=40.2, **p):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": p}


def test_points_from_other_tools(client, world, device):
    tool(device, "sdr-monitor", port=9101, map="/api/map")
    tool(device, "quiet", port=9102)
    tool(device, "broken", port=9103, map="/api/map")
    tool(device, "map", port=9104, map="/api/map")
    tool(device, "sly", port=9105, map="//example.com/x")
    (device / "opt" / "station").mkdir()
    (device / "etc" / "station.json").write_text(json.dumps({"tool": "station", "title": "Station", "port": 9106, "map": "/points"}))
    (device / "etc" / "gone.json").write_text(json.dumps({"tool": "gone", "port": 9107, "map": "/points"}))
    world.answers["http://127.0.0.1:9101/api/map"] = {
        "attribution": "Tower data: Example, CC BY-SA 4.0", "features": [
            point(name="<b>Net</b> 102", kind="Cell tower", tone="ok", uncertainty=2400, detail="Heard at 2145 MHz", mhz=2145, seen=1797000000),
            point(name="x", tone="url(evil)", uncertainty=-5, seen="now"), point(lon=500), point(lon="1"), {"geometry": None}, "junk",
            {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": []}, "properties": {}}]}
    world.answers["http://127.0.0.1:9103/"] = b"not json"
    world.answers["http://127.0.0.1:9106/points"] = {"type": "FeatureCollection", "features": [point(name="Mast")]}
    layers = {x["name"]: x for x in client.get("/api/others").json()["layers"]}
    assert sorted(layers) == ["broken", "sdr-monitor", "station"]
    sdr = layers["sdr-monitor"]
    assert sdr["credit"] == "Tower data: Example, CC BY-SA 4.0" and len(sdr["points"]) == 2
    a, b = sdr["points"]
    assert (a["within"], a["tone"], a["kind"], a["name"], a["mhz"]) == (2400, "ok", "Cell tower", "<b>Net</b> 102", 2145)
    assert (b["within"], b["tone"], b["seen"]) == (None, "", None)
    assert layers["broken"]["error"] == "Broken is not answering." and layers["station"]["points"][0]["name"] == "Mast"
    assert {r.url.host for r in world.asked} == {"127.0.0.1"}


def test_too_many_points_and_deep_nesting_are_bounded():
    t = {"name": "a", "title": "A", "port": 1, "path": "/"}
    assert len(others.clean({"features": [point(name=str(i)) for i in range(9000)]}, t)["points"]) == others.MOST
    assert others.clean([1], t)["points"] == [] and others.clean({"features": {"a": 1}}, t)["points"] == []


def test_the_place_sdr_monitor_has_is_offered_until_there_is_one(client, world):
    world.answers["http://127.0.0.1:8780/api/position"] = {"position": {"lat": 40.5, "lon": -100.25}}
    assert client.get("/api/offers").json()["sdr"] == {"lat": 40.5, "lon": -100.25}
    world.answers["http://127.0.0.1:8780/api/position"] = {"lat": 40.5, "lon": -100.25}
    assert client.get("/api/offers").json()["sdr"] == {"lat": 40.5, "lon": -100.25}
    for nothing in ({"set": False}, {"position": None}, {"lat": 200, "lon": 0}, 404, b"x"):
        world.answers["http://127.0.0.1:8780/api/position"] = nothing
        assert client.get("/api/offers").json()["sdr"] is None
    client.post("/api/place", json=HERE)
    world.asked.clear()
    client.get("/api/offers")
    assert not world.asked and all(r.method == "GET" for r in world.asked)


# The lists ------------------------------------------------------------------------------------

def settle(client, name):
    for _ in range(100):
        state = client.get("/api/lists").json()[name]
        if not state["busy"]:
            return state
        time.sleep(0.05)
    raise AssertionError("still busy")


def test_the_station_list_when_the_fcc_is_down(client, world):
    before = client.get("/api/lists").json()["stations"]
    world.answers[stations.QUERY] = lambda r: httpx.Response(302, headers={"location": "https://www.example.com/system-maintenance"})
    client.post("/api/lists/stations")
    after = settle(client, "stations")
    assert after["says"] == "The FCC's station query is down for now. The tool tries again later." and after["at"] == before["at"]
    assert len(world.asked) == 1                     # it does not follow the notice, nor press on with the other two
    world.answers[stations.QUERY] = fm_line().encode()
    client.post("/api/lists/stations")
    assert "only part" in settle(client, "stations")["says"]


def test_towers_are_fetched_and_shown(client, world, device):
    world.answers[stations.TOWERS] = tower_zip([(1000001, "C", "", 90, 1800, "L", "Tall Towers LLC", 40.2, -100.5)])
    client.post("/api/place", json={**HERE, "elev": 1000})
    client.post("/api/lists/towers")
    assert settle(client, "towers")["at"] and not list((device / "state").glob("*.zip"))
    got = client.get("/api/sites?west=-101&south=40&east=-100&north=41&kinds=tower,fm").json()
    assert [t[:2] for t in got["towers"]] == [[1000001, 90]]
    one = client.get("/api/site/tower/1000001").json()
    assert one["owner"] == "Tall Towers LLC" and one["high"] == 800          # it stands on a hill 800 m over the bench
    world.answers[stations.TOWERS] = b"PK not a zip"
    client.post("/api/lists/towers")
    assert "damaged" in settle(client, "towers")["says"] and client.get("/api/site/tower/1000001").status_code == 200


def test_site_requests_are_checked(client):
    for bad in ("west=x&south=1&east=1&north=1&kinds=fm", "west=-181&south=1&east=1&north=1&kinds=fm", "west=1&south=1&east=1&north=1"):
        assert client.get(f"/api/sites?{bad}").status_code == 422
    assert client.get("/api/sites?west=-101&south=40&east=-100&north=41&kinds=nonsense,'").json() == {"stations": [], "towers": [], "more": False}
    assert client.get("/api/site/fm/99999999").status_code == 404 and client.post("/api/lists/other").status_code == 404
    assert client.post("/api/area/size", json={"radius": 25, "detail": "roads"}).status_code == 409       # no place yet
    client.post("/api/place", json=HERE)
    assert client.post("/api/area/size", json={"radius": 5000, "detail": "roads"}).status_code == 400
    assert client.post("/api/area/size", json={"radius": True, "detail": "roads"}).status_code == 400


def test_a_path_in_degrees_true_and_magnetic(client):
    client.post("/api/place", json=HERE)
    got = client.get(f"/api/path?lat={LAT + 0.5}&lon={LON}&mhz=162.4&height=100").json()
    assert got["bearing"] == 0 and got["back"] == 180 and got["km"] == pytest.approx(55.6, abs=0.1)
    assert got["magnetic"] == pytest.approx((0 - got["declination"]) % 360, abs=0.1) and 3 < got["declination"] < 9       # east of north in Nebraska
    assert not got["in_view"] and got["earth_db"] > 5
    other = client.get("/api/path?lat=1&lon=1&lat1=0&lon1=1").json()
    assert other["bearing"] == 0 and other["km"] == pytest.approx(111.2, abs=0.1)
    assert client.get("/api/path?lat=1&lon=1&mhz=0").status_code == 422


def test_pages_and_health(client):
    assert client.get("/healthz").json()["ok"] is True
    for path in ("/", "/panel"):
        r = client.get(path)
        assert r.status_code == 200 and "page-map.js?v=" in r.text and "__V__" not in r.text
    assert client.get("/static/touch/touch.js").status_code == 200
    towns = client.get("/api/towns?q=springfield, il").json()["towns"]
    assert towns[0]["region"] == "IL" and client.get("/api/towns?q=(((").json()["towns"] == []
