# Map

A map for a radio and test bench. Once it is set up it works with no internet:
the streets around you, every licensed FM, AM and TV station, weather radio,
registered towers, and which way to point an antenna at any of them. With the
internet it adds aircraft, weather radar, warnings and earthquakes, and it
knows what is overhead and what the weather is doing.

| Page | Answers |
|---|---|
| Map | What is around here? Tap anything for its distance, bearing, path loss and clearance |
| Nearby | What can I receive from here, on what frequency, and which way do I point? |
| Sky | What is overhead, and when? Satellite passes, the sun and the moon |
| Weather | What will it do, and are the bands open? |
| Settings | The place, the offline map, the lists, and what is asked of the internet |

The screen is at `http://<device>:8840/panel`, and the same page answers at `/`.

## Setting it up

All of it is done on the screen.

1. **Set My Place**: search for a town, move the map under a cross, take it from a GPS receiver (when gpsd runs on the device), or use the place SDR Monitor was given.
2. **Offline Map**: pick how far (10, 25, 50 or 100 km) and how much detail (roads, streets, or streets with buildings). The size shows before anything is downloaded. A download that stops goes on where it was, also after a power cut.

The list of antenna structures (38 MB from the FCC) is fetched along with the first map. The stations come with the tool and are renewed each month.

| What | Room it takes |
|---|---|
| 25 km, streets | about 30 MB in a city |
| 100 km, streets with buildings | about 200 MB around a city |
| Towers of the whole country | 16 MB, renewed every two months |

## What leaves the device

The exact place never does. Any request that has to name one sends it rounded
to a tenth of a degree, about 10 km, and the offline map is centred on the same
rounded point. The station and tower lists are fetched for the whole country,
so they say nothing. Settings lists every service and what it is told, and
`tests/test_app.py` holds the tool to it.

| Service | For | Terms |
|---|---|---|
| Protomaps | The base map, cut from its public build of OpenStreetMap | ODbL; the credit on the map has to stay |
| FCC FM, AM and TV Query, Antenna Structure Registration | Stations and towers | Public domain |
| National Weather Service | Forecast, warnings, weather radio | Public domain |
| Iowa State University (IEM) | Radar in the United States | Public domain, credit asked for |
| RainViewer | Radar elsewhere | Personal and educational use only |
| Open-Meteo | Forecast elsewhere | CC BY 4.0, non-commercial use only |
| adsb.lol | Aircraft, while the layer is on | ODbL, 500 requests a day: the tool spends at most 450 |
| CelesTrak | Satellite orbits, once a day | One download per update |
| NOAA SWPC, USGS | Radio conditions, earthquakes | Public domain |
| GeoNames | Towns to search, packed with the tool | CC BY 4.0 |

Outside the United States the forecast and the radar come from services that do
not allow commercial use. Stations and towers cover the United States, with
Canadian and Mexican stations as far as the FCC lists them.

## How good the numbers are

- **Distance and bearing** are along the earth; compass bearings allow for the declination of the World Magnetic Model for the place and day (good to 2030).
- **What comes in** is worked out from power, antenna height, frequency, distance and the curve of the earth (ITU-R P.526), fitted to the FCC's service contours within about 4 dB. AM uses ground wave over average soil. Hills, buildings and directional antennas are not known, so take it as a good guess.
- **Passes** agree with Skyfield to the second on the same orbits. Orbits a week old are off by some seconds.
- **Clear height half way** is 60 % of the first Fresnel zone plus the bulge of the earth.

## For other tools

### The place

`GET http://127.0.0.1:8840/api/place` tells a tool on the same device where it is:

```json
{"set": true, "lat": 40.0, "lon": -100.0, "name": "Bench", "source": "person", "changed": 1790000000}
```

or `{"set": false}`. `source` is `person` or `gps`, and `changed` is when it was set, in unix seconds. Only a request from the device itself is answered: one from another computer, or passed on by a proxy, gets a 403. Ask for it when you need it rather than keeping a copy.

### Points on the map

Name a path in `tool.toml` (`map = "/api/map"`) that answers a GeoJSON FeatureCollection of points. The map asks for it over loopback every few seconds while it is open, and gives the tool a layer of its own.

```json
{"type": "FeatureCollection",
 "attribution": "Tower data: Example, CC BY-SA 4.0",
 "features": [{"type": "Feature",
   "geometry": {"type": "Point", "coordinates": [-100.0, 40.0]},
   "properties": {"name": "Tower 102", "kind": "Cell tower", "tone": "ok", "uncertainty": 2400, "detail": "Received at 2145 MHz"}}]}
```

| Property | Does |
|---|---|
| `name`, `kind` | What it is called and what it is. `kind` "Aircraft" is drawn as one, and stands in for the internet's aircraft |
| `detail` | A sentence for its sheet |
| `tone` | `ok`, `warn`, `bad`, `heat` or `power` |
| `seen` | Unix seconds |
| `uncertainty` | Metres. A tap shows a soft circle of that radius, which up to six such points show at all times, and its sheet says "within about 2.4 km" |
| `mhz`, `height` | Frequency, and metres above the ground: the sheet then works out path loss and clearance |
| `track` | For an aircraft, degrees from true north |

`attribution` on the collection is shown with the map's own credit while the layer is on. Only points are drawn, at most 3,000 from one tool.

### A map in your own page

`static/embed.js` puts this map in any page on the device, in that page's own
UIBroker colours:

```js
// box is an element with a size. The map is on the same device, on its own port.
var s = document.createElement('script');
s.src = 'http://' + location.hostname + ':8840/static/embed.js';
s.onload = function () {
  DDTMap.create(box, {
    place: {lat: 40.0, lon: -100.0},        // the blue dot
    points: collection,                     // as above; the view is fitted to them
    credit: 'Tower data: Example',
    onTap: function (point) { show(point); }
  }).then(function (m) { m.points(newer); });
};
s.onerror = function () { /* the Map tool is not installed: show the list instead */ };
document.head.appendChild(s);
```

| Option or call | Does |
|---|---|
| `center: [lon, lat]`, `zoom` | A view of your own instead of a fitted one |
| `interactive: false` | A still picture |
| `m.points(list)`, `m.place({lat, lon})` | New points, or a new place |
| `m.fit()`, `m.resize()`, `m.destroy()` | Show everything, after a change of size, when done |
| `m.onStyle(function (map, colours) {})` | Add sources and layers of your own, now and after each change of theme |
| `m.map` | The MapLibre map |

The box takes the fingers on it, so the kit does not turn the page. A page with
a content security policy has to allow this address for scripts, styles,
connections and workers (`blob:`). Without an offline map it shows the outline
of the world. The tiles, the lettering, the library and `embed.js` may be read
by any page; nothing else on this tool may. The tile file does show which area
was downloaded.

## How the offline map is made

`ddt_map/tiles.py` reads the index of Protomaps' daily build and fetches only
the tiles of the area, by byte range, like `pmtiles extract`. It is written here
because that program cannot say the size first, show its progress to a page, or
go on after a stop. A file it makes passes `pmtiles verify`. The new map is
checked before it takes the place of the old one.

`scripts/build_data.py` makes what is in `ddt_map/bundled/`: the world seen from
far away, the towns, and the station lists. Run it before a release:

```bash
uv run python scripts/build_data.py stations
```
