#!/usr/bin/env python3
"""Make the data files that come with the tool, from public sources.

    uv run python scripts/build_data.py world      bundled/world.pmtiles    the whole world, seen from far away
    uv run python scripts/build_data.py towns      bundled/towns.tsv.gz     towns and cities, for search
    uv run python scripts/build_data.py stations   bundled/stations.tsv.gz  FM, AM, TV and weather radio stations

Run it at a desk before a release, not on a device: the tool refreshes the
station list by itself and works without any of this being newer.
"""

from __future__ import annotations

import asyncio
import gzip
import io
import json
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from ddt_map import net, places, stations, tiles  # noqa: E402

DATA = HERE / "ddt_map" / "bundled"


# A vector tile, taken apart just enough to leave out the names in other languages ----------------

def fields(data: bytes):
    i = 0
    while i < len(data):
        key = shift = 0
        while True:
            b = data[i]
            i += 1
            key |= (b & 0x7F) << shift
            if b < 0x80:
                break
            shift += 7
        if key & 7 == 2:
            n = shift = 0
            while True:
                b = data[i]
                i += 1
                n |= (b & 0x7F) << shift
                if b < 0x80:
                    break
                shift += 7
            yield key >> 3, 2, data[i:i + n]
            i += n
        elif key & 7 == 0:
            j = i
            while data[j] & 0x80:
                j += 1
            yield key >> 3, 0, data[i:j + 1]
            i = j + 1
        else:
            raise ValueError("unexpected field in a vector tile")


def packed(numbers) -> bytes:
    out = bytearray()
    for n in numbers:
        tiles._varint(out, n)
    return bytes(out)


def field(number: int, data: bytes) -> bytes:
    return packed([number << 3 | 2, len(data)]) + data


KEEP = {"name", "name:en", "kind", "kind_detail", "min_zoom", "population_rank", "sort_rank", "capital"}
LAYERS = {"earth", "water", "boundaries", "places", "landcover", "roads"}


def slim(tile: bytes) -> bytes:
    out = b""
    for n, _, layer in fields(tile):
        parts = list(fields(layer))
        if next(v for k, _, v in parts if k == 1).decode() not in LAYERS:
            continue
        keys = [v.decode() for k, _, v in parts if k == 3]
        values = [v for k, _, v in parts if k == 4]
        new_keys: dict = {}
        new_values: dict = {}
        body = b""
        for k, kind, v in parts:
            if k in (3, 4):
                continue
            if k != 2:
                body += packed([k << 3]) + v if kind == 0 else field(k, v)
                continue
            feature = b""
            for fk, fkind, fv in fields(v):
                if fk == 2:
                    tags = list(tiles._varints(fv))
                    kept = []
                    for a, b in zip(tags[::2], tags[1::2]):
                        if keys[a] in KEEP:
                            kept += [new_keys.setdefault(keys[a], len(new_keys)), new_values.setdefault(values[b], len(new_values))]
                    feature += field(2, packed(kept))
                elif fk != 1:                 # the feature's number is of no use here
                    feature += packed([fk << 3]) + fv if fkind == 0 else field(fk, fv)
            body += field(2, feature)
        for k in new_keys:
            body += field(3, k.encode())
        for v in new_values:
            body += field(4, v)
        out += field(3, body)
    return out


async def world() -> None:
    top = tiles.OVERVIEW
    async with net.client() as http:
        builds = await net.get_json(http, "The map server", tiles.BUILDS)
        key = max((b for b in builds if b.get("version", "").startswith(tiles.SCHEMA)), key=lambda b: b["key"])["key"]
        remote = tiles.Remote(http, tiles.BUILD + key)
        start = await remote.read(0, tiles.ROOT)
        h = tiles.read_header(start)
        root = tiles.read_index(start[h["root_at"]:h["root_at"] + h["root_len"]])
        last = (4 ** (top + 1) - 1) // 3
        todo, found = root, []
        while todo:
            nxt = []
            for i, e in enumerate(todo):
                if e[0] >= last:
                    break
                if e[1]:
                    found.append(e)
                else:
                    nxt += tiles.read_index(await remote.index(h["leaf_at"] + e[2], e[3]))
            todo = nxt
        entries, at, body, seen = [], 0, b"", {}
        for first, run, off, length in sorted(found):
            tile = gzip.compress(slim(tiles.inflate(await remote.read(h["data_at"] + off, length))), 9, mtime=0)
            if tile not in seen:
                seen[tile] = at
                body += tile
                at += len(tile)
            entries.append((first, min(run, last - first), seen[tile], len(tile)))
        meta = await remote.read(h["meta_at"], h["meta_len"])
    index, leaves = tiles.indexes(entries)
    data_at = tiles.ROOT + len(meta) + len(leaves)
    head = tiles.HEAD.pack(b"PMTiles", 3, tiles.HEAD.size, len(index), tiles.ROOT, len(meta), tiles.ROOT + len(meta), len(leaves),
                           data_at, len(body), last, len(entries), len(seen), 1, 2, 2, 1, 0, top,
                           -1800000000, -850511290, 1800000000, 850511290, 1, 0, 0)
    front = head + index
    (DATA / "world.pmtiles").write_bytes(front + b"\0" * (tiles.ROOT - len(front)) + meta + leaves + body)
    print(key, len(entries), "tiles", len(front) + len(body), "bytes")


def towns() -> None:
    """GeoNames: every place of 500 people in the United States and Canada, and of 5,000 elsewhere."""
    req = urllib.request.Request("https://download.geonames.org/export/dump/cities500.zip", headers={"user-agent": net.AGENT})
    raw = urllib.request.urlopen(req, timeout=60).read()
    rows = []
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for line in io.TextIOWrapper(z.open("cities500.txt"), "utf-8"):
            p = line.rstrip("\n").split("\t")
            name, ascii_, lat, lon, code, country, admin, people, height = p[1], p[2], p[4], p[5], p[7], p[8], p[10], int(p[14] or 0), p[16]
            if code in ("PPLX", "PPLH", "PPLQ", "PPLW") or people < (500 if country in ("US", "CA") else 5000):
                continue
            region = admin if country in ("US",) else ""
            plain = places._plain(name)
            ascii_ = plain if plain.isascii() else ascii_
            rows.append((people, [name, ascii_ if ascii_ != name else "", region, country, f"{float(lat):.3f}", f"{float(lon):.3f}",
                                  str(people), height if height not in ("", "-9999") else ""]))
    rows.sort(key=lambda r: -r[0])
    text = "".join("\t".join(r[1]) + "\n" for r in rows)
    (DATA / "towns.tsv.gz").write_bytes(gzip.compress(text.encode(), 9, mtime=0))
    print(len(rows), "towns", (DATA / "towns.tsv.gz").stat().st_size, "bytes")


async def station_list() -> None:
    async with net.client() as http:
        rows = await stations.fetch_broadcast(http) + await stations.fetch_weather_radio(http)
    save(rows, dict.fromkeys(("fm", "am", "tv", "wx"), int(time.time())))


def save(rows: list[dict], made: dict) -> None:
    text = stations.pack(rows)
    (DATA / "stations.tsv.gz").write_bytes(gzip.compress(text.encode(), 9, mtime=0))
    (DATA / "made.json").write_text(json.dumps(made) + "\n")
    print(len(rows), "stations", (DATA / "stations.tsv.gz").stat().st_size, "bytes")


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    if what == "world":
        asyncio.run(world())
    elif what == "towns":
        towns()
    elif what == "stations":
        asyncio.run(station_list())
    else:
        sys.exit(__doc__)
