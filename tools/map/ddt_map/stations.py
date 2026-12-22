"""Transmitters and antenna structures: what is on the air around here, and what stands in the way.

Three public sources, all of the whole country, so nothing sent to any of them
says where the device is, and a device that travels needs nothing new:

- FM, AM and TV stations from the FCC's FM, AM and TV Query (text output);
- NOAA Weather Radio stations from the list behind weather.gov's own pages;
- antenna structures (towers over about 60 m, and near airports) from the
  FCC's Antenna Structure Registration file, a weekly zip of about 38 MB.

Each becomes one small SQLite file, built aside and swapped in. A list of
stations comes with the tool (bundled/stations.tsv.gz), so it works before the
first download.
"""

from __future__ import annotations

import asyncio
import gzip
import io
import json
import logging
import math
import os
import re
import sqlite3
import tempfile
import zipfile
from pathlib import Path

import httpx

from . import geo, net

log = logging.getLogger("map")
QUERY = "https://transition.fcc.gov/fcc-bin/"
QUERIES = {"fm": ("fmq", {"freq": "88.1", "fre2": "107.9", "list": "4"}),
           "am": ("amq", {"freq": "530", "fre2": "1700", "list": "4"}),
           "tv": ("tvq", {"chan": "2", "cha2": "36", "list": "4"})}
RADIO = "https://www.weather.gov/source/nwr/JS/CCL.js"
TOWERS = "https://data.fcc.gov/download/pub/uls/complete/r_tower.zip"
COUNTRIES = ("US", "CA", "MX")
FIELDS = ("kind", "call", "mhz", "city", "region", "kw", "haat", "agl", "amsl", "lat", "lon", "service", "channel", "virtual", "night_kw",
          "status")
NUMBERS = {"mhz", "kw", "haat", "agl", "amsl", "lat", "lon", "night_kw"}
FM_KINDS = {"FM": "Full power", "FX": "Translator", "FB": "Booster", "FL": "Low power"}
TV_KINDS = {"DTV": "Full power", "DTS": "Full power, one of several sites", "DCA": "Class A", "LPD": "Low power", "LPT": "Translator",
            "DRT": "Replacement translator"}
STRUCTURES = {"TOWER": "Tower", "LTOWER": "Lattice tower", "GTOWER": "Guyed tower", "MTOWER": "Monopole", "POLE": "Pole", "UPOLE": "Utility pole",
              "MAST": "Mast", "TREE": "Tower made to look like a tree", "TANK": "Tank", "SILO": "Silo", "STACK": "Smoke stack", "RIG": "Rig",
              "SIGN": "Sign or billboard", "PIPE": "Pipe", "B": "Building", "BANT": "Antenna on a building", "BTWR": "Tower on a building",
              "BMAST": "Mast on a building", "BPOLE": "Pole on a building", "BPIPE": "Pipe on a building", "NNTANN": "Antenna array"}


class Row(dict):
    pass


def number(text: str) -> float | None:
    m = re.match(r"\s*(-?[0-9]{1,9}(?:\.[0-9]{0,8})?)", text or "")
    return float(m.group(1)) if m else None


def _words(text: str, limit: int = 60) -> str:
    return " ".join((text or "").split())[:limit]


SMALL = {"of", "the", "and", "de", "la", "del", "du"}


def _title(text: str) -> str:
    """CITY NAMES shouted by a register, in ordinary letters."""
    words = _words(text).split(" ")
    return " ".join(w.lower() if i and w.lower() in SMALL else re.sub(r"[A-Z]+(?:'[A-Z]+)?", lambda m: m.group(0).capitalize(), w)
                    for i, w in enumerate(words))


def _spot(p: list[str]) -> tuple[float, float] | None:
    """The place in a query's row: hemisphere, degrees, minutes and seconds, twice."""
    parts = [number(p[i]) for i in (20, 21, 22, 24, 25, 26)]
    if any(v is None for v in parts):
        return None
    lat = parts[0] + parts[1] / 60 + parts[2] / 3600
    lon = parts[3] + parts[4] / 60 + parts[5] / 3600
    if not lat and not lon or lat > 90 or lon > 180:
        return None
    return round(-lat if p[19].strip() == "S" else lat, 5), round(-lon if p[23].strip() == "W" else lon, 5)


def tv_mhz(channel: int) -> float | None:
    """The middle of a TV channel."""
    if 2 <= channel <= 4:
        return 57.0 + 6 * (channel - 2)
    if 5 <= channel <= 6:
        return 79.0 + 6 * (channel - 5)
    if 7 <= channel <= 13:
        return 177.0 + 6 * (channel - 7)
    return 473.0 + 6 * (channel - 14) if 14 <= channel <= 36 else None


def parse_query(kind: str, text: str) -> list[dict]:
    """Rows of the FCC's text output: one per station that has a licence, or is on the air by special authority."""
    best: dict = {}
    for line in text.splitlines():
        p = line.split("|")
        if len(p) < 29 or p[12].strip() not in COUNTRIES:
            continue
        status, service, call = p[9].strip(), p[3].strip(), p[1].strip()
        if status not in ("LIC", "STA") or not re.fullmatch(r"[A-Z0-9-]{3,14}", call):
            continue
        spot, kw = _spot(p), number(p[14])
        if spot is None or not kw:
            continue
        row = {"kind": kind, "call": call, "city": _title(p[10]), "region": p[11].strip()[:3], "kw": kw, "haat": None, "agl": None, "amsl": None,
               "lat": spot[0], "lon": spot[1], "service": "", "channel": "", "virtual": "", "night_kw": None, "status": ""}
        key = (call, p[18].strip())
        if kind == "am":
            khz = number(p[2])
            if khz is None or not 500 <= khz <= 1710:
                continue
            row["mhz"] = khz / 1000
            hours = p[6].strip()
            if hours == "Critical Hours":
                continue
            if hours == "Nighttime":
                if key in best:
                    best[key]["night_kw"] = kw
                else:
                    best[key] = {**row, "night_kw": kw, "service": "Night only"}
                continue
            row["service"] = "Day and night" if hours == "Unlimited" else "Day"
            row["night_kw"] = kw if hours == "Unlimited" else (best.get(key) or {}).get("night_kw")
            best[key] = row
            continue
        row["haat"], row["amsl"] = number(p[16]), number(p[31]) if len(p) > 31 else None
        if kind == "fm":
            mhz = number(p[2])
            if service not in FM_KINDS or mhz is None or not 87 <= mhz <= 108:
                continue
            row.update(mhz=mhz, service=FM_KINDS[service], kw=max(kw, number(p[15]) or 0), haat=max(row["haat"] or 0, number(p[17]) or 0) or None,
                       agl=number(p[36]) if len(p) > 36 else None)
        else:
            channel = p[4].strip()
            if service not in TV_KINDS or not channel.isascii() or not channel.isdigit() or tv_mhz(int(channel)) is None:
                continue
            row.update(mhz=tv_mhz(int(channel)), channel=channel, service=TV_KINDS[service], agl=number(p[36]) if len(p) > 36 else None,
                       virtual=p[38].strip() if len(p) > 38 and re.fullmatch(r"[0-9.]{1,5}", p[38].strip()) else "")
            if service == "DTS":
                key = (*key, *spot)
        # A licence stands over an authority to run some other way for a while.
        if key in best and (status == "STA" or best[key]["status"] == "" and kw <= best[key]["kw"]):
            continue
        row["status"] = "" if status == "LIC" else "Temporary"
        best[key] = row
    return list(best.values())


async def fetch_broadcast(http: httpx.AsyncClient) -> list[dict]:
    out: list[dict] = []
    for kind, (name, params) in QUERIES.items():
        raw = await net.get(http, "The FCC's station query", QUERY + name, params, limit=40_000_000, timeout=150)
        rows = await asyncio.to_thread(parse_query, kind, raw.decode("utf-8", "replace"))      # some seconds of a small processor
        if len(rows) < {"fm": 10000, "am": 2500, "tv": 3000}[kind]:
            raise net.NetError("The FCC's station query sent only part of its list. The tool tries again later.")
        out += rows
    return out


def parse_weather_radio(text: str) -> list[dict]:
    """The stations in the script weather.gov's own list is drawn from: NAME[n] = "value"; once per county served."""
    rows: dict[int, dict] = {}
    for name, n, value in re.findall(r'^(SITENAME|SITELOC|SITESTATE|FREQ|CALLSIGN|LAT|LON|PWR|STATUS)\[([0-9]{1,6})\] = "([^"\r\n]{0,120})";',
                                     text, re.M):
        rows.setdefault(int(n), {})[name] = value
    out: dict[str, dict] = {}
    for r in rows.values():
        call, mhz, watts, lat, lon = r.get("CALLSIGN", ""), number(r.get("FREQ", "")), number(r.get("PWR", "")), number(r.get("LAT", "")), number(r.get("LON", ""))
        if not re.fullmatch(r"[A-Z0-9-]{3,10}", call) or call in out or mhz is None or not 162.3 < mhz < 162.6 or lat is None or lon is None:
            continue
        if not -90 <= lat <= 90 or not -180 <= lon <= 180 or not lat and not lon:
            continue
        status = r.get("STATUS", "").strip().upper()
        out[call] = {"kind": "wx", "call": call, "mhz": mhz, "city": _words(r.get("SITENAME") or r.get("SITELOC", "")), "region": _words(r.get("SITESTATE", ""), 3),
                     "kw": (watts or 300) / 1000, "haat": None, "agl": None, "amsl": None, "lat": round(lat, 5), "lon": round(lon, 5), "service": "Weather radio",
                     "channel": str({162.4: 2, 162.425: 4, 162.45: 5, 162.475: 3, 162.5: 6, 162.525: 7, 162.55: 1}.get(round(mhz, 3), "")),
                     "virtual": "", "night_kw": None, "status": "" if status in ("", "NORMAL") else _title(status)}
    return list(out.values())


async def fetch_weather_radio(http: httpx.AsyncClient) -> list[dict]:
    raw = await net.get(http, "The weather radio list", RADIO, timeout=60)
    rows = await asyncio.to_thread(parse_weather_radio, raw.decode("utf-8", "replace"))
    if len(rows) < 500:
        raise net.NetError("The weather radio list has changed how it is written. The older one is kept.")
    return rows


# On disk --------------------------------------------------------------------------------------

def pack(rows: list[dict]) -> str:
    def text(v) -> str:
        return "" if v is None else f"{v:g}" if isinstance(v, float) and abs(v) < 1e5 and round(v, 3) == v and abs(v) >= 1000 else str(v)
    return "".join("\t".join(text(r.get(k)).replace("\t", " ") for k in FIELDS) + "\n" for r in rows)


def unpack(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        p = line.split("\t")
        if len(p) == len(FIELDS):
            out.append({k: (float(v) if v else None) if k in NUMBERS else v for k, v in zip(FIELDS, p)})
    return out


def _build(path: Path, make) -> None:
    """A new database beside the old one, then in its place. Readers open the file for each question."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".new")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    try:
        db.execute("PRAGMA journal_mode=OFF")
        db.execute("PRAGMA synchronous=OFF")
        make(db)
        db.commit()
    finally:
        db.close()
    with open(tmp, "rb") as f:
        os.fsync(f.fileno())
    os.replace(tmp, path)


def save_stations(path: Path, rows: list[dict], made: dict[str, float]) -> int:
    """Put new rows in for the kinds in made, each with the time of its list, and keep the others from the file that is there."""
    old = [r for r in all_stations(path) if r["kind"] not in made] if path.exists() else []
    ages = {**about(path), **made}

    def make(db):
        db.execute(f"CREATE TABLE stations (id INTEGER PRIMARY KEY, {', '.join(k + (' REAL' if k in NUMBERS else ' TEXT') for k in FIELDS)})")
        db.executemany(f"INSERT INTO stations ({', '.join(FIELDS)}) VALUES ({', '.join('?' * len(FIELDS))})",
                       ([r.get(k) for k in FIELDS] for r in old + rows))
        db.execute("CREATE INDEX by_lat ON stations (lat)")
        db.execute("CREATE TABLE about (key TEXT PRIMARY KEY, value REAL)")
        db.executemany("INSERT INTO about VALUES (?, ?)", ages.items())
    _build(path, make)
    return len(rows)


def _open(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    return db


def _ask(path: Path, sql: str, args: tuple = ()) -> list[dict]:
    if not path.exists():
        return []
    try:
        db = _open(path)
        try:
            return [dict(r) for r in db.execute(sql, args)]
        finally:
            db.close()
    except sqlite3.DatabaseError as err:
        log.warning("%s: %s", path.name, err)
        return []


def all_stations(path: Path) -> list[dict]:
    return _ask(path, "SELECT * FROM stations")


def about(path: Path) -> dict:
    return {r["key"]: r["value"] for r in _ask(path, "SELECT key, value FROM about")}


def one(path: Path, table: str, ident: int) -> dict | None:
    if table not in ("stations", "towers"):
        return None
    got = _ask(path, f"SELECT * FROM {table} WHERE id = ?", (ident,))
    return got[0] if got else None


def inside(path: Path, table: str, bounds: tuple, limit: int, kinds: tuple = ()) -> list[dict]:
    """Rows in a square of the map: the tallest or the most powerful first, when there are too many."""
    if table not in ("stations", "towers"):
        return []
    west, south, east, north = bounds
    sql, args = f"SELECT * FROM {table} WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?", [south, north, west, east]
    if table == "stations":
        sql += f" AND kind IN ({', '.join('?' * len(kinds))})"
        args += kinds
    sql += f" ORDER BY {'kw' if table == 'stations' else 'height'} DESC LIMIT ?"
    return _ask(path, sql, (*args, limit))


def seed(path: Path) -> None:
    """The list that comes with the tool, for a device that has none yet."""
    source = Path(__file__).parent / "bundled" / "stations.tsv.gz"
    if path.exists() or not source.exists():
        return
    save_stations(path, unpack(gzip.decompress(source.read_bytes()).decode()), json.loads((source.parent / "made.json").read_text()))


# Antenna structures ------------------------------------------------------------------------------

def structure(code: str) -> str:
    m = re.fullmatch(r"([0-9])G?TA([0-9])", code)
    if m:
        return f"Tower {m.group(2)} of a {m.group(1)} tower array"
    m = re.fullmatch(r"([0-9])TOWER", code)
    return f"One of {m.group(1)} towers" if m else STRUCTURES.get(code, "Structure")


def build_towers(path: Path, archive: Path, at: float) -> int:
    """The FCC's registration zip as a small local file. Read line by line: unpacked it is 140 MB."""
    with zipfile.ZipFile(archive) as z:
        sizes = {i.filename: i.file_size for i in z.infolist()}
        if any(not 0 < sizes.get(n, 0) < 400_000_000 for n in ("RA.dat", "CO.dat", "EN.dat")):
            raise net.NetError("The FCC's tower file was not as expected, so it was not used.")

        def lines(name: str):
            with z.open(name) as f:
                for line in io.TextIOWrapper(f, "latin-1", newline="\n"):
                    yield line.rstrip("\r\n").split("|")

        def make(db):
            db.execute("CREATE TABLE raw (reg INTEGER PRIMARY KEY, height REAL, top REAL, type TEXT, city TEXT, region TEXT, built TEXT)")
            db.execute("CREATE TABLE spot (reg INTEGER PRIMARY KEY, lat REAL, lon REAL)")
            db.execute("CREATE TABLE owner (reg INTEGER PRIMARY KEY, name TEXT)")
            digits = re.compile(r"^[0-9]{5,9}$")

            def standing():
                for p in lines("RA.dat"):
                    # Built and not taken down since.
                    if len(p) > 33 and p[1] == "REG" and p[8] == "C" and not p[13] and digits.match(p[3]):
                        yield int(p[3]), number(p[30]) or number(p[28]), number(p[31]), structure(p[32]), _title(p[24]), p[25][:3], p[12][-4:]

            def spots():
                for p in lines("CO.dat"):
                    if len(p) > 15 and p[1] == "REG" and p[5] == "T" and digits.match(p[3]):
                        a, b = [number(x) for x in p[6:9]], [number(x) for x in p[11:14]]
                        if None in a or None in b:
                            continue
                        lat, lon = a[0] + a[1] / 60 + a[2] / 3600, b[0] + b[1] / 60 + b[2] / 3600
                        if lat <= 90 and lon <= 180:
                            yield int(p[3]), round(-lat if p[9] == "S" else lat, 5), round(-lon if p[14] == "W" else lon, 5)

            def owners():
                for p in lines("EN.dat"):
                    if len(p) > 9 and p[1] == "REG" and p[5] == "O" and digits.match(p[3]):
                        # A person's name is in the public file, but it is nothing a map needs to show.
                        yield int(p[3]), "Private owner" if p[6] == "I" or not p[9].strip() else _words(p[9])
            db.executemany("INSERT OR REPLACE INTO raw VALUES (?, ?, ?, ?, ?, ?, ?)", standing())
            db.executemany("INSERT OR IGNORE INTO spot VALUES (?, ?, ?)", spots())
            db.executemany("INSERT OR IGNORE INTO owner VALUES (?, ?)", owners())
            db.execute("CREATE TABLE towers (id INTEGER PRIMARY KEY, lat REAL, lon REAL, height REAL, top REAL, type TEXT, owner TEXT, city TEXT, region TEXT, built TEXT)")
            db.execute("INSERT INTO towers SELECT raw.reg, lat, lon, height, top, type, coalesce(name, ''), city, region, built "
                       "FROM raw JOIN spot USING (reg) LEFT JOIN owner USING (reg)")
            for name in ("raw", "spot", "owner"):
                db.execute(f"DROP TABLE {name}")
            db.execute("CREATE INDEX by_lat ON towers (lat)")
            db.execute("CREATE TABLE about (key TEXT PRIMARY KEY, value REAL)")
            db.execute("INSERT INTO about VALUES ('towers', ?)", (at,))
            n = db.execute("SELECT count(*) FROM towers").fetchone()[0]
            if not n:
                raise net.NetError("The FCC's tower file held no towers, so it was not used.")
            db.commit()
            db.execute("VACUUM")
            counted.append(n)
        counted: list[int] = []
        _build(path, make)
        return counted[0]


async def fetch_towers(http: httpx.AsyncClient, folder: Path, tell) -> Path:
    """The registration zip, to a file that the caller removes. tell(done, total) as it comes."""
    net.allowed(TOWERS)
    fd, name = tempfile.mkstemp(dir=folder, prefix="towers-", suffix=".zip")
    path = Path(name)
    try:
        with os.fdopen(fd, "wb") as f:
            async with http.stream("GET", TOWERS, timeout=httpx.Timeout(60, connect=8)) as r:
                if r.status_code != 200:
                    raise net.NetError(net.problem("The FCC's tower file", r.status_code), r.status_code)
                total, done = min(int(r.headers.get("content-length", "0") or 0), 200_000_000), 0
                async for part in r.aiter_bytes(262144):
                    done += len(part)
                    if done > 200_000_000:
                        raise net.NetError("The FCC's tower file is larger than expected, so it was not used.")
                    f.write(part)
                    tell(done, total)
        if not zipfile.is_zipfile(path):
            raise net.NetError("The FCC's tower file arrived damaged. Try again.")
        return path
    except BaseException as err:
        path.unlink(missing_ok=True)
        if isinstance(err, httpx.HTTPError):
            raise net.NetError("The FCC's tower file could not be fetched. Check that the device is online.") from None
        raise


# What can be received ------------------------------------------------------------------------------

BANDS = {"fm": "FM", "am": "AM", "tv": "TV", "wx": "Weather Radio"}
WX_HEIGHT = 100.0        # the list does not say how high these antennas are; most are on tall masts


def need(row: dict) -> float:
    if row["kind"] == "tv":
        return geo.NEEDS["tv-low" if row["mhz"] < 100 else "tv-high" if row["mhz"] < 300 else "tv-uhf"]
    return geo.NEEDS[row["kind"]]


def height(row: dict, ground: float | None = None) -> float:
    """How high the antenna stands over the country around it, as best the record says. ground is how high the place
    it is seen from lies above the sea: a short mast on a mountain over the town is a tall one."""
    over = [row.get("haat") or 0.0, row.get("agl") or 0.0]
    if ground is not None and row.get("amsl"):
        over.append(row["amsl"] - ground)
    return max(10.0, *over) if any(over[:2]) or len(over) > 2 else WX_HEIGHT if row["kind"] == "wx" else 30.0


def expect(row: dict, lat: float, lon: float, near_m: float, night: bool = False, ground: float | None = None) -> dict:
    """A station as seen from here: how far, which way, and how strong it should be."""
    km = geo.distance(lat, lon, row["lat"], row["lon"])
    if row["kind"] == "am":
        kw = (row["night_kw"] if night else row["kw"]) or 0
        strength = geo.ground_wave(kw, km, row["mhz"]) if kw else -99.0
    else:
        strength = geo.field(row["kw"], km, row["mhz"], height(row, ground), near_m)
    return {**row, "km": round(km, 2), "bearing": round(geo.bearing(lat, lon, row["lat"], row["lon"]), 1), "field": round(strength, 1),
            "over": round(strength - need(row), 1), "dbm": round(geo.dbm(strength, row["mhz"]), 1), "grade": geo.grade(strength, need(row))}


REACH = {"fm": 200, "tv": 180, "wx": 160, "am": 400}      # km, past which nothing is worth listing


def nearby(path: Path, lat: float, lon: float, near_m: float, night: bool, ground: float | None = None, limit: int = 900) -> list[dict]:
    out = []
    for kind, km in REACH.items():
        for row in inside(path, "stations", geo.box(lat, lon, km), 20000, (kind,)):
            seen = expect(row, lat, lon, near_m, night, ground)
            if seen["km"] <= km and seen["over"] >= -15 and math.isfinite(seen["field"]):
                out.append(seen)
    out.sort(key=lambda r: -r["over"])
    return out[:limit]
