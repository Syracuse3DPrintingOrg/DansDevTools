"""The base map: one PMTiles file, cut out of Protomaps' public build of OpenStreetMap.

The public build is one file of about 140 GB. Only its index and the tiles
asked for are read, by byte range, the way `pmtiles extract` does it. It is
written here rather than run from that program because a download on a device
has to say its size first, show how far it is, and go on where it stopped after
a lost connection or a power cut, and the program does none of those.

The plan (which bytes of the build go where in the new file) is worked out once
and kept beside the unfinished file, with a list of the pieces that are done.

PMTiles version 3: https://github.com/protomaps/PMTiles/blob/main/spec/v3/spec.md
"""

from __future__ import annotations

import asyncio
import bisect
import gzip
import json
import logging
import math
import os
import re
import shutil
import struct
import time
import zlib
from pathlib import Path

import httpx

from . import geo, net

log = logging.getLogger("map")
BUILDS = "https://build-metadata.protomaps.dev/builds.json"
BUILD = "https://build.protomaps.com/"
SCHEMA = "4."                     # the style is written for this version of Protomaps' layers
KEY = re.compile(r"^[0-9]{8}\.pmtiles$")
RADII = (10, 25, 50, 100)         # km
DETAIL = {"roads": 12, "streets": 14, "buildings": 15}    # the closest zoom each one holds
OVERVIEW = 3                      # the world to this zoom comes with the tool (bundled/world.pmtiles)
HEAD = struct.Struct("<7sB11Q6B4iB2i")
ROOT = 16384                      # the header and the root index fit in this many bytes
GAP = 96 * 1024                   # nearer pieces than this are fetched together
CHUNK = 4 * 1024 * 1024
SPARE = 300_000_000               # bytes of the disk left free
GZIP = b"\x1f\x8b"


class TileError(Exception):
    """A sentence for the screen."""


# Tile numbers: along a Hilbert curve, one zoom after another -----------------------------

def tile_id(z: int, x: int, y: int) -> int:
    n = 0
    for a in range(z - 1, -1, -1):
        s = 1 << a
        rx, ry = 1 if x & s else 0, 1 if y & s else 0
        n += s * s * ((3 * rx) ^ ry)
        if ry == 0:
            if rx:
                x, y = s - 1 - (x & (s - 1)), s - 1 - (y & (s - 1))
            x, y = y, x
        x &= s - 1
        y &= s - 1
    return ((1 << (2 * z)) - 1) // 3 + n


def tile_at(z: int, lat: float, lon: float) -> tuple[int, int]:
    n = 1 << z
    lat = max(-85.0511, min(85.0511, lat))
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return min(n - 1, max(0, int((lon + 180) / 360 * n))), min(n - 1, max(0, int(y)))


def wanted(bounds: tuple[float, float, float, float], low: int, high: int) -> list[tuple[int, int]]:
    """The tile numbers over an area, as sorted [first, past the last) runs."""
    west, south, east, north = bounds
    runs: list[tuple[int, int]] = []
    for z in range(low, high + 1):
        x0, y0 = tile_at(z, north, west)
        x1, y1 = tile_at(z, south, east)
        base = ((1 << (2 * z)) - 1) // 3
        # A square of the map that lies wholly inside is one unbroken run of numbers.
        todo = [(0, 0, 0)]
        while todo:
            k, x, y = todo.pop()
            size = 1 << (z - k)
            left, top = x * size, y * size
            if left > x1 or top > y1 or left + size - 1 < x0 or top + size - 1 < y0:
                continue
            if left >= x0 and top >= y0 and left + size - 1 <= x1 and top + size - 1 <= y1:
                first = base + (tile_id(k, x, y) - ((1 << (2 * k)) - 1) // 3) * size * size
                runs.append((first, first + size * size))
            else:
                todo += [(k + 1, 2 * x + i, 2 * y + j) for i in (0, 1) for j in (0, 1)]
    runs.sort()
    out: list[tuple[int, int]] = []
    for a, b in runs:
        if out and out[-1][1] == a:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


# The index --------------------------------------------------------------------------------

def _varints(data: bytes):
    value = shift = 0
    for byte in data:
        value |= (byte & 0x7F) << shift
        if byte & 0x80:
            shift += 7
            if shift > 63:
                raise TileError("The map's index is damaged.")
        else:
            yield value
            value = shift = 0


def _varint(out: bytearray, n: int) -> None:
    while n > 0x7F:
        out.append(n & 0x7F | 0x80)
        n >>= 7
    out.append(n)


def inflate(data: bytes, limit: int = 32_000_000) -> bytes:
    d = zlib.decompressobj(31)
    try:
        out = d.decompress(data, limit)
    except zlib.error:
        raise TileError("The map's index is damaged.") from None
    if d.unconsumed_tail or not d.eof:        # too long, or cut short
        raise TileError("The map's index is damaged.")
    return out


def read_index(data: bytes) -> list[tuple[int, int, int, int]]:
    """[(tile number, run, offset, length)]. A run of 0 is another index, not a tile."""
    raw = inflate(data)
    it = _varints(raw)
    try:
        n = next(it)
        if n * 4 > len(raw):
            raise TileError("The map's index is damaged.")
        ids, last = [], 0
        for _ in range(n):
            last += next(it)
            ids.append(last)
        runs = [next(it) for _ in range(n)]
        lengths = [next(it) for _ in range(n)]
        offsets: list[int] = []
        for i in range(n):
            v = next(it)
            offsets.append(offsets[-1] + lengths[i - 1] if v == 0 and i else v - 1)
    except (StopIteration, RuntimeError):
        raise TileError("The map's index is damaged.") from None
    return list(zip(ids, runs, offsets, lengths))


def write_index(entries: list[tuple[int, int, int, int]]) -> bytes:
    out = bytearray()
    _varint(out, len(entries))
    last = 0
    for e in entries:
        _varint(out, e[0] - last)
        last = e[0]
    for e in entries:
        _varint(out, e[1])
    for e in entries:
        _varint(out, e[3])
    for i, e in enumerate(entries):
        _varint(out, 0 if i and e[2] == entries[i - 1][2] + entries[i - 1][3] else e[2] + 1)
    return gzip.compress(bytes(out), 6, mtime=0)


def indexes(entries: list) -> tuple[bytes, bytes]:
    """The root index, and the indexes under it when one is not enough."""
    root = write_index(entries)
    size = 4096
    while len(root) > ROOT - HEAD.size:
        leaves, top = bytearray(), []
        for i in range(0, len(entries), size):
            leaf = write_index(entries[i:i + size])
            top.append((entries[i][0], 0, len(leaves), len(leaf)))
            leaves += leaf
        root = write_index(top)
        if len(root) <= ROOT - HEAD.size:
            return root, bytes(leaves)
        size *= 2
    return root, b""


HEADER = ("magic", "version", "root_at", "root_len", "meta_at", "meta_len", "leaf_at", "leaf_len", "data_at", "data_len",
          "addressed", "entries", "contents", "clustered", "index_zip", "tile_zip", "tile_type", "min_zoom", "max_zoom",
          "west", "south", "east", "north", "zoom", "lon", "lat")


def read_header(data: bytes) -> dict:
    if len(data) < HEAD.size:
        raise TileError("That is not a map file.")
    h = dict(zip(HEADER, HEAD.unpack(data[:HEAD.size])))
    if h["magic"] != b"PMTiles" or h["version"] != 3:
        raise TileError("That is not a map file this tool can read.")
    if h["index_zip"] != 2 or h["tile_zip"] != 2 or h["tile_type"] != 1:
        raise TileError("The map is packed in a way this tool cannot read.")
    return h


# What an area needs ----------------------------------------------------------------------------

def area(place: dict, radius: int, detail: str) -> dict:
    """The square to fetch. Its middle is rounded, so what is asked for does not say where the device is."""
    if radius not in RADII or detail not in DETAIL:
        raise TileError("Pick a size and a detail level from the list.")
    lat, lon = geo.rounded(place["lat"]), geo.rounded(place["lon"])
    bounds = geo.box(lat, lon, radius + 8)       # 8 km covers what the rounding moved
    return {"lat": lat, "lon": lon, "radius": radius, "detail": detail, "zoom": DETAIL[detail], "bounds": bounds}


class Remote:
    """A file on a web server, read by byte range."""

    def __init__(self, http: httpx.AsyncClient, url: str) -> None:
        self.http, self.url, self.etag, self.kept = http, net.allowed(url), "", {}

    async def read(self, at: int, length: int) -> bytes:
        for turn in range(5):
            try:
                r = await self.http.get(self.url, headers={"range": f"bytes={at}-{at + length - 1}"},
                                        timeout=httpx.Timeout(60, connect=8))
            except httpx.HTTPError:
                r = None
            if r is not None and r.status_code == 206 and len(r.content) == length:
                tag = r.headers.get("etag", "")
                if self.etag and tag and tag != self.etag:
                    raise TileError("The map was replaced while it was being read. Start the download again.")
                self.etag = self.etag or tag
                return r.content
            if r is not None and r.status_code in (404, 410, 412):
                raise Gone("This day's map is no longer offered. Start the download again.")
            if turn < 4:
                await asyncio.sleep(0.7 * 2 ** turn)
        raise TileError("The map server cannot be reached. What has arrived is kept: carry on when the device is online.")

    async def index(self, at: int, length: int) -> bytes:
        """One index as it was sent. Unpacked, the fifty that a city needs would take 100 MB."""
        if length > 4_000_000:
            raise TileError("The map's index is damaged.")
        if at not in self.kept:
            if len(self.kept) > 200:
                self.kept.clear()
            self.kept[at] = await self.read(at, length)
        return self.kept[at]


class Gone(TileError):
    pass


def _cut(entry: tuple, runs: list, starts: list) -> list[tuple[int, int]]:
    """The parts of an entry's run of tiles that are wanted, as (first, count)."""
    a, b = entry[0], entry[0] + max(1, entry[1])
    out = []
    i = max(0, bisect.bisect_right(starts, a) - 1)
    while i < len(runs) and runs[i][0] < b:
        lo, hi = max(a, runs[i][0]), min(b, runs[i][1])
        if lo < hi:
            out.append((lo, hi - lo))
        i += 1
    return out


async def make_plan(remote: Remote, want: dict) -> dict:
    """Which bytes of the build are needed, and the head of the new file."""
    start = await remote.read(0, ROOT)
    h = read_header(start)
    runs = wanted(want["bounds"], OVERVIEW + 1, min(want["zoom"], h["max_zoom"]))
    starts = [r[0] for r in runs]
    picked: list[tuple[int, int, int, int]] = []

    async def walk(entries: list, depth: int) -> None:
        leaves = []
        for i, e in enumerate(entries):
            if e[1]:
                picked.extend((first, count, e[2], e[3]) for first, count in _cut(e, runs, starts))
                continue
            end = entries[i + 1][0] if i + 1 < len(entries) else 1 << 62
            k = max(0, bisect.bisect_right(starts, e[0]) - 1)
            while k < len(runs) and runs[k][1] <= e[0]:
                k += 1
            if k < len(runs) and runs[k][0] < end:
                leaves.append(e)
        if leaves and (depth > 3 or len(leaves) > 5000):
            raise TileError("The map's index is damaged.")
        gate = asyncio.Semaphore(4)

        async def leaf(e):
            async with gate:
                return await remote.index(h["leaf_at"] + e[2], e[3])
        for got in await asyncio.gather(*(leaf(e) for e in leaves)):
            await walk(await asyncio.to_thread(read_index, got), depth + 1)

    await walk(read_index(start[h["root_at"]:h["root_at"] + h["root_len"]]), 0)
    if not picked:
        raise TileError("There is no map here.")
    meta = await remote.read(h["meta_at"], h["meta_len"])
    return await asyncio.to_thread(lay_out, remote, want, h, picked, meta)


def lay_out(remote: Remote, want: dict, h: dict, picked: list, meta: bytes) -> dict:
    """The new file's head and index, and where each piece of the build goes in it."""
    picked.sort()
    # The same tile (open water, say) is kept once however often it is used.
    place, at, entries = {}, 0, []
    for first, count, off, length in picked:
        if off not in place:
            place[off] = at
            at += length
        entries.append((first, count, place[off], length))
    lengths = {off: length for _, _, off, length in picked}
    root, leaves = indexes(entries)
    west, south, east, north = want["bounds"]
    e7 = lambda v: int(round(v * 1e7))  # noqa: E731
    data_at = ROOT + len(meta) + len(leaves)
    head = HEAD.pack(b"PMTiles", 3, HEAD.size, len(root), ROOT, len(meta), ROOT + len(meta), len(leaves), data_at, at,
                     sum(e[1] for e in entries), len(entries), len(place), 1, 2, 2, 1, OVERVIEW + 1, want["zoom"],
                     e7(west), e7(south), e7(east), e7(north), 10, e7(want["lon"]), e7(want["lat"]))
    chunks: list[list] = []            # [offset in the build, length, [[from, length, to], ...]]
    for off in sorted(place):
        n, to = lengths[off], data_at + place[off]
        if chunks and off - (chunks[-1][0] + chunks[-1][1]) <= GAP and off + n - chunks[-1][0] <= CHUNK:
            c = chunks[-1]
            c[2].append([off - c[0], n, to])
            c[1] = off + n - c[0]
        else:
            chunks.append([off, n, [[0, n, to]]])
    front = head + root
    front += b"\0" * (ROOT - len(front)) + meta + leaves
    return {"want": want, "etag": remote.etag, "url": remote.url, "base": h["data_at"], "size": data_at + at,
            "fetch": sum(c[1] for c in chunks), "tiles": sum(e[1] for e in entries), "front": front, "chunks": chunks}


# Keeping it ---------------------------------------------------------------------------------------

class Area:
    """The map on this device, and the download of the next one."""

    def __init__(self, folder: Path, http: httpx.AsyncClient) -> None:
        self.folder, self.http = folder, http
        self.file, self.about = folder / "area.pmtiles", folder / "area.json"
        self.part, self.plan_file, self.done_file = (folder / n for n in ("area.part", "area.plan", "area.done"))
        self.state, self.says, self.done, self.total = "idle", "", 0, 0
        self.want: dict | None = None
        self.task: asyncio.Task | None = None
        self.remote: Remote | None = None
        self.rate = 0.0
        self.plans: dict = {}
        if self.plan_file.exists():
            try:
                plan = self._load()
                self.state, self.want = "paused", plan["want"]
                self.total, self.done = plan["fetch"], sum(plan["chunks"][i][1] for i in self._finished(plan))
            except (OSError, ValueError, KeyError, TileError):
                self.discard()

    def have(self) -> dict | None:
        try:
            info = json.loads(self.about.read_text())
            info["size"] = self.file.stat().st_size
            return info if isinstance(info, dict) else None
        except (OSError, ValueError):
            return None

    def free(self) -> int:
        return max(0, shutil.disk_usage(self.folder).free - SPARE)

    def status(self) -> dict:
        return {"have": self.have(), "state": self.state, "says": self.says, "done": self.done, "total": self.total,
                "want": self.want, "rate": round(self.rate), "free": self.free(), "radii": RADII, "details": list(DETAIL)}

    async def newest(self) -> dict:
        builds = await net.get_json(self.http, "The map server", BUILDS, limit=400_000)
        good = [b for b in builds if isinstance(b, dict) and KEY.match(str(b.get("key"))) and
                str(b.get("version", "")).startswith(SCHEMA)] if isinstance(builds, list) else []
        if not good:
            raise TileError("The map server offers no map this tool can use. The tool may need an update.")
        return max(good, key=lambda b: b["key"])

    async def size(self, place: dict, radius: int, detail: str) -> dict:
        """What a download would bring, before it is started."""
        want = area(place, radius, detail)
        key = (want["lat"], want["lon"], radius, detail)
        if key not in self.plans:
            build = await self.newest()
            if self.remote is None or not self.remote.url.endswith(build["key"]):
                self.remote, self.plans = Remote(self.http, BUILD + build["key"]), {}
            plan = await make_plan(self.remote, want)
            plan["build"] = build["key"][:8]
            if len(self.plans) > 3:
                self.plans.clear()
            self.plans[key] = plan
        plan = self.plans[key]
        return {"size": plan["size"], "tiles": plan["tiles"], "build": plan["build"], "free": self.free(),
                "fits": plan["size"] < self.free()}

    async def start(self, place: dict, radius: int, detail: str) -> None:
        if self.task and not self.task.done():
            raise TileError("A download is already running.")
        size = await self.size(place, radius, detail)
        if not size["fits"]:
            raise TileError(f"This needs {size['size'] / 1e6:.0f} MB and {size['free'] / 1e6:.0f} MB is free. "
                            "Pick a smaller area or less detail.")
        self.discard()
        want = area(place, radius, detail)
        plan = self.plans.pop((want["lat"], want["lon"], radius, detail))
        self.remote, self.plans = None, {}
        await asyncio.to_thread(self._save, plan)
        self.want, self.total, self.done = want, plan["fetch"], 0
        self._run(plan)

    async def resume(self) -> None:
        if self.task and not self.task.done():
            return
        if not self.plan_file.exists():
            raise TileError("There is no unfinished download.")
        self._run(await asyncio.to_thread(self._load))

    async def pause(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        if self.plan_file.exists():
            self.state, self.says = "paused", ""

    def discard(self) -> None:
        for p in (self.part, self.plan_file, self.done_file):
            p.unlink(missing_ok=True)
        self.state, self.says, self.want, self.done, self.total = "idle", "", None, 0, 0

    def remove(self) -> None:
        self.file.unlink(missing_ok=True)
        self.about.unlink(missing_ok=True)

    def _save(self, plan: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        with open(self.part, "wb") as f:
            f.write(plan["front"])
            f.truncate(plan["size"])
            f.flush()
            os.fsync(f.fileno())
        self.done_file.write_text("")
        keep = {k: v for k, v in plan.items() if k != "front"}
        net.write(self.plan_file, gzip.compress(json.dumps(keep, separators=(",", ":")).encode(), 4))

    def _load(self) -> dict:
        plan = json.loads(inflate(self.plan_file.read_bytes(), 200_000_000))
        if self.part.stat().st_size != plan["size"]:
            raise TileError("The unfinished download is damaged.")
        return plan

    def _finished(self, plan: dict) -> set[int]:
        try:
            lines = self.done_file.read_text().split("\n")[:-1]      # a line cut short does not count
        except OSError:
            return set()
        return {int(x) for x in lines if x.isascii() and x.isdigit() and int(x) < len(plan["chunks"])}

    def _run(self, plan: dict) -> None:
        self.state, self.says, self.rate = "downloading", "", 0.0
        self.task = asyncio.get_running_loop().create_task(self._download(plan))

    async def _download(self, plan: dict) -> None:
        remote = Remote(self.http, plan["url"])
        remote.etag = plan["etag"]
        finished = await asyncio.to_thread(self._finished, plan)
        self.done = sum(plan["chunks"][i][1] for i in finished)
        todo = iter([i for i in range(len(plan["chunks"])) if i not in finished])
        began, before = time.monotonic(), self.done
        fd = os.open(self.part, os.O_RDWR)
        log_ = open(self.done_file, "a")
        lock = asyncio.Lock()

        def put(i: int, data: bytes) -> None:
            for start, n, to in plan["chunks"][i][2]:
                piece = data[start:start + n]
                if len(piece) != n or piece[:2] != GZIP:
                    raise TileError("Part of the map arrived damaged. Start the download again.")
                os.pwrite(fd, piece, to)
            os.fdatasync(fd)            # the data first, then the note that it is there
            log_.write(f"{i}\n")
            log_.flush()

        async def worker() -> None:
            for i in todo:
                off, n, _ = plan["chunks"][i]
                data = await remote.read(plan["base"] + off, n)
                async with lock:
                    await asyncio.to_thread(put, i, data)
                self.done += n
                self.rate = (self.done - before) / max(0.5, time.monotonic() - began)
        workers = [asyncio.ensure_future(worker()) for _ in range(3)]
        try:
            await asyncio.gather(*workers)
            await asyncio.to_thread(os.fsync, fd)
            await asyncio.to_thread(self._check)
            w = plan["want"]
            os.replace(self.part, self.file)
            net.write(self.about, json.dumps({**{k: w[k] for k in ("lat", "lon", "radius", "detail", "zoom", "bounds")},
                                              "build": plan.get("build", ""), "at": int(time.time())}).encode())
            self.discard()
            self.state = "done"
        except Gone as err:
            self.discard()
            self.state, self.says = "failed", str(err)
        except TileError as err:
            self.state, self.says = "paused", str(err)
        except OSError as err:
            log.warning("map download: %s", err)
            self.state, self.says = "paused", "The map could not be written. The storage may be full."
        finally:
            for w_ in workers:
                w_.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            os.close(fd)
            log_.close()

    def _check(self) -> None:
        """Read the new file as a map before it takes the old one's place."""
        with open(self.part, "rb") as f:
            start = f.read(ROOT)
            h = read_header(start)
            entries = read_index(start[h["root_at"]:h["root_at"] + h["root_len"]])
            for e in [e for e in entries if e[1] == 0]:
                f.seek(h["leaf_at"] + e[2])
                entries += read_index(f.read(e[3]))
            tiles = [e for e in entries if e[1]]
            if len(tiles) != h["entries"]:
                raise TileError("The finished map did not check out. Start the download again.")
            for e in tiles[::max(1, len(tiles) // 60)]:
                f.seek(h["data_at"] + e[2])
                inflate(f.read(e[3]))


def lookup(path: Path, z: int, x: int, y: int) -> bytes | None:
    """One tile of a map file, unpacked. For tests and checks."""
    want = tile_id(z, x, y)
    with open(path, "rb") as f:
        start = f.read(ROOT)
        h = read_header(start)
        entries = read_index(start[h["root_at"]:h["root_at"] + h["root_len"]])
        for _ in range(4):
            i = bisect.bisect_right([e[0] for e in entries], want) - 1
            if i < 0:
                return None
            e = entries[i]
            if e[1]:
                if want >= e[0] + e[1]:
                    return None
                f.seek(h["data_at"] + e[2])
                return inflate(f.read(e[3]))
            f.seek(h["leaf_at"] + e[2])
            entries = read_index(f.read(e[3]))
    return None
