import asyncio
import gzip
import random

import httpx
import pytest

from conftest import HERE, World, planet
from ddt_map import net, tiles

BUILD = tiles.BUILD + "20300101.pmtiles"
TINY = {"radius": 10, "detail": "roads"}


@pytest.fixture
def small(monkeypatch):
    """Detail levels a test can hold: the build below stops at zoom 9."""
    monkeypatch.setattr(tiles, "DETAIL", {"roads": 7, "streets": 8, "buildings": 9})
    monkeypatch.setattr(tiles, "RADII", (10, 25, 50, 100))
    monkeypatch.setattr(tiles, "GAP", 40)
    monkeypatch.setattr(tiles, "CHUNK", 2000)


@pytest.fixture
def build(world, small):
    data, made = planet(9, only=lambda z: [(x, y) for x in range(1 << z) for y in range(1 << z) if abs(x / (1 << z) - 0.22) < 0.05 and abs(y / (1 << z) - 0.378) < 0.05])
    world.answers[tiles.BUILDS] = [{"key": "20291231.pmtiles", "version": "4.1.0"}, {"key": "20300101.pmtiles", "version": "4.15.2"},
                                   {"key": "20300102.pmtiles", "version": "5.0.0"}, {"key": "../../etc/passwd", "version": "4.9"}]
    world.answers[BUILD] = World.file(data)
    return made


def run(folder, world, work):
    async def go():
        async with net.client(httpx.MockTransport(world)) as http:
            return await work(tiles.Area(folder, http))
    return asyncio.run(go())


async def finish(a):
    await asyncio.wait_for(asyncio.shield(a.task), 20)


# From the PMTiles specification.
def test_tile_numbers():
    known = {(0, 0, 0): 0, (1, 0, 0): 1, (1, 0, 1): 2, (1, 1, 1): 3, (1, 1, 0): 4, (2, 0, 0): 5, (12, 3423, 1763): 19078479}
    assert {k: tiles.tile_id(*k) for k in known} == known


def test_the_runs_wanted_are_exactly_the_tiles_of_the_square():
    rng = random.Random(4)
    for _ in range(30):
        west, south = rng.uniform(-179, 170), rng.uniform(-80, 75)
        bounds = (west, south, west + rng.uniform(0.1, 8), south + rng.uniform(0.1, 8))
        got = {n for a, b in tiles.wanted(bounds, 4, 8) for n in range(a, b)}
        want = set()
        for z in range(4, 9):
            x0, y0 = tiles.tile_at(z, bounds[3], bounds[0])
            x1, y1 = tiles.tile_at(z, bounds[1], bounds[2])
            want |= {tiles.tile_id(z, x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)}
        assert got == want


def test_an_index_survives_the_round_trip_and_damage_is_noticed():
    entries = [(5, 1, 0, 300), (6, 4, 300, 20), (90, 0, 0, 999), (91, 1, 0, 300), (300000, 2, 5000000000, 1)]
    packed = tiles.write_index(entries)
    assert tiles.read_index(packed) == entries
    for bad in (packed[:-9], b"nonsense", gzip.compress(b"\xff" * 40), gzip.compress(b"\x05\x01")):
        with pytest.raises(tiles.TileError):
            tiles.read_index(bad)


def test_many_tiles_get_indexes_under_the_root():
    rng = random.Random(1)
    entries, at = [], 0
    for i in range(60000):
        n = rng.randrange(50, 90000)
        entries.append((1000 + i * 3, 1, at, n))
        at += n
    root, leaves = tiles.indexes(entries)
    assert len(root) + tiles.HEAD.size <= tiles.ROOT and leaves
    got = []
    for e in tiles.read_index(root):
        got += tiles.read_index(leaves[e[2]:e[2] + e[3]])
    assert got == entries


def test_download_holds_every_tile_and_nothing_else_is_fetched(tmp_path, world, build):
    async def work(a):
        size = await a.size(HERE, 100, "buildings")
        before = len(world.asked)
        await a.start(HERE, 100, "buildings")
        await finish(a)
        return size, before, a.status()
    size, before, status = run(tmp_path, world, work)
    assert status["state"] == "done" and status["have"]["build"] == "20300101" and status["have"]["size"] == size["size"]
    assert not list(tmp_path.glob("area.p*[!s]")) or [p.name for p in tmp_path.glob("area.*")].count("area.part") == 0
    bounds, n = status["have"]["bounds"], 0
    for z in range(tiles.OVERVIEW + 1, 10):
        x0, y0 = tiles.tile_at(z, bounds[3], bounds[0])
        x1, y1 = tiles.tile_at(z, bounds[1], bounds[2])
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                assert tiles.lookup(tmp_path / "area.pmtiles", z, x, y) == gzip.decompress(build[z, x, y])
                n += 1
        assert tiles.lookup(tmp_path / "area.pmtiles", z, x1 + 1, y1) is None
    assert n == size["tiles"]


def test_the_middle_that_is_asked_for_is_rounded(world, build, tmp_path):
    a = tiles.area(HERE, 25, "roads")
    b = tiles.area({"lat": 40.09, "lon": -100.46}, 25, "roads")
    assert a["bounds"] == b["bounds"] and (a["lat"], a["lon"]) == (40.1, -100.5)
    # And it still reaches 25 km from where the device really is.
    west, south, east, north = a["bounds"]
    assert south < HERE["lat"] - 25 / 111.2 and north > HERE["lat"] + 25 / 111.2


def test_a_stopped_download_goes_on_where_it_was(tmp_path, world, build):
    good = world.answers[BUILD]
    left = [0]

    def flaky(request):
        left[0] -= 1
        return good(request) if left[0] >= 0 else httpx.Response(503)

    async def first(a):
        await a.size(HERE, 100, "buildings")
        world.answers[BUILD], left[0] = flaky, 6
        await a.start(HERE, 100, "buildings")
        await finish(a)
        return a.status()

    async def again(a):
        held = a.status()
        world.answers[BUILD], world.asked = good, []
        await a.resume()
        await finish(a)
        return held, a.status()
    quick = asyncio.sleep

    async def no_wait(s):
        await quick(0)
    tiles.asyncio.sleep, keep = no_wait, tiles.asyncio.sleep
    try:
        stopped = run(tmp_path, world, first)
        assert stopped["state"] == "paused" and "carry on" in stopped["says"] and 0 < stopped["done"] < stopped["total"]
        held, done = run(tmp_path, world, again)               # as after a power cut: everything read back from the disk
    finally:
        tiles.asyncio.sleep = keep
    assert held["state"] == "paused" and held["done"] == stopped["done"]
    assert done["state"] == "done"
    fetched = sum(int(r.headers["range"].split("-")[1]) - int(r.headers["range"][6:].split("-")[0]) + 1 for r in world.asked)
    assert fetched == stopped["total"] - stopped["done"]
    x, y = tiles.tile_at(9, HERE["lat"], HERE["lon"])
    assert tiles.lookup(tmp_path / "area.pmtiles", 9, x, y) == gzip.decompress(build[9, x, y])


def test_a_half_written_note_is_not_believed(tmp_path, world, build):
    async def work(a):
        await a.size(HERE, 25, "roads")
        plan = next(iter(a.plans.values()))
        a._save(plan)
        a.done_file.write_text("0\n1")                         # the power went while "12" was being written
        return a._finished(plan)
    assert run(tmp_path, world, work) == {0}


def test_a_replaced_build_is_not_mixed_with_the_old_one(tmp_path, world, build):
    good = world.answers[BUILD]

    async def work(a):
        await a.size(HERE, 25, "roads")

        def other(request):
            r = good(request)
            r.headers["etag"] = '"two"'
            return r
        world.answers[BUILD] = other
        await a.start(HERE, 25, "roads")
        await finish(a)
        return a.status()
    status = run(tmp_path, world, work)
    assert status["have"] is None and "Start the download again" in status["says"]


def test_a_build_that_is_gone_clears_the_way_for_a_new_one(tmp_path, world, build):
    async def work(a):
        await a.size(HERE, 25, "roads")
        world.answers[BUILD] = 404
        await a.start(HERE, 25, "roads")
        await finish(a)
        return a.status()
    status = run(tmp_path, world, work)
    assert status["state"] == "failed" and "no longer offered" in status["says"] and not (tmp_path / "area.plan").exists()


def test_a_damaged_piece_never_becomes_the_map(tmp_path, world, build):
    good = world.answers[BUILD]

    async def work(a):
        await a.start(HERE, 25, "roads")
        await finish(a)
        old = (tmp_path / "area.pmtiles").read_bytes()
        await a.size(HERE, 50, "streets")
        world.answers[BUILD] = lambda r: httpx.Response(206, content=b"\0" * len(good(r).content), headers={"etag": '"one"'})
        await a.start(HERE, 50, "streets")
        await finish(a)
        return old, a.status()
    old, status = run(tmp_path, world, work)
    assert "damaged" in status["says"] and (tmp_path / "area.pmtiles").read_bytes() == old and status["have"]["radius"] == 25


def test_a_full_disk_is_said_before_the_download(tmp_path, world, build, monkeypatch):
    monkeypatch.setattr(tiles.Area, "free", lambda self: 100)

    async def work(a):
        with pytest.raises(tiles.TileError, match="is free. Pick a smaller area"):
            await a.start(HERE, 25, "roads")
        return a.status()
    assert run(tmp_path, world, work)["state"] == "idle"


def test_a_server_that_ignores_ranges_is_refused(tmp_path, world, build):
    world.answers[BUILD] = b"x" * 1000
    quick = asyncio.sleep

    async def no_wait(s):
        await quick(0)

    async def work(a):
        with pytest.raises(tiles.TileError):
            await a.size(HERE, 25, "roads")
    tiles.asyncio.sleep, keep = no_wait, tiles.asyncio.sleep
    try:
        run(tmp_path, world, work)
    finally:
        tiles.asyncio.sleep = keep


def test_the_world_that_ships_with_the_tool():
    from pathlib import Path
    file = Path(tiles.__file__).parent / "bundled" / "world.pmtiles"
    for z in range(tiles.OVERVIEW + 1):
        for x in range(1 << z):
            assert tiles.lookup(file, z, x, 0) is not None
    assert tiles.lookup(file, tiles.OVERVIEW + 1, 0, 0) is None
