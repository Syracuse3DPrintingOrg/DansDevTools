"""Fakes for the internet. Every request a test makes goes to World, which answers from memory and keeps a list.

The places are made up: the middle of an empty square of the map, 40.12345 N, 100.54321 W.
"""

import gzip
import io
import json
import re
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient

from ddt_map import tiles
from ddt_map.app import create_app

LAT, LON = 40.12345, -100.54321
HERE = {"lat": LAT, "lon": LON, "source": "person"}


def planet(top: int = 9, only=None, step: int = 1) -> tuple[bytes, dict]:
    """A small build of the world, laid out like the real one: a root index, indexes under it, then tiles."""
    entries, body, made, at = [], [], {}, 0
    sea = gzip.compress(b"open water")
    sea_at = None
    for z in range(top + 1):
        n = 1 << z
        want = ((x, y) for x in range(n) for y in range(n)) if only is None or z < 5 else only(z)
        for i, (x, y) in enumerate(sorted(want, key=lambda t: tiles.tile_id(z, *t))):
            if i % 7 == 3:                  # the same tile over and over
                if sea_at is None:
                    sea_at = at
                    body.append(sea)
                    at += len(sea)
                off, data = sea_at, sea
            else:
                data = gzip.compress(f"{z}/{x}/{y} ".encode() * 9, mtime=0)
                off = at
                body.append(data)
                at += len(data)
            made[z, x, y] = data
            entries.append((tiles.tile_id(z, x, y), 1, off, len(data)))
    leaves, root = b"", []
    for i in range(0, len(entries), 500):
        leaf = tiles.write_index(entries[i:i + 500])
        root.append((entries[i][0], 0, len(leaves), len(leaf)))
        leaves += leaf
    top_index, meta = tiles.write_index(root), gzip.compress(b'{"attribution":"test"}')
    data = b"".join(body)
    start = tiles.HEAD.size
    a = start + len(top_index)
    b = a + len(meta)
    c = b + len(leaves)
    head = tiles.HEAD.pack(b"PMTiles", 3, start, len(top_index), a, len(meta), b, len(leaves), c, len(data), len(entries), len(entries),
                           len(entries), 1, 2, 2, 1, 0, top, -1800000000, -850000000, 1800000000, 850000000, 0, 0, 0)
    return head + top_index + meta + leaves + data, made


class World:
    """Answers by the start of the address. An answer is bytes, JSON, a status number, or a function of the request."""

    def __init__(self) -> None:
        self.answers: dict = {}
        self.asked: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        url = str(request.url)
        for start in sorted(self.answers, key=len, reverse=True):
            if url.startswith(start):
                a = self.answers[start]
                a = a(request) if callable(a) else a
                if isinstance(a, httpx.Response):
                    return a
                if isinstance(a, int):
                    return httpx.Response(a)
                return httpx.Response(200, content=a if isinstance(a, bytes) else json.dumps(a).encode())
        raise httpx.ConnectError("offline", request=request)

    def urls(self, part: str = "") -> list[str]:
        return [str(r.url) for r in self.asked if part in str(r.url)]

    @staticmethod
    def file(data: bytes, etag: str = '"one"'):
        """A file read by range."""
        def answer(request):
            m = re.fullmatch(r"bytes=([0-9]+)-([0-9]+)", request.headers.get("range", ""))
            assert m, "the whole file was asked for"
            a, b = int(m.group(1)), min(int(m.group(2)) + 1, len(data))
            return httpx.Response(206, content=data[a:b], headers={"etag": etag})
        return answer


@pytest.fixture
def world():
    return World()


@pytest.fixture
def device(tmp_path, monkeypatch):
    """The folders other tools are found in."""
    (tmp_path / "opt").mkdir()
    (tmp_path / "etc").mkdir()
    monkeypatch.setenv("MAP_TOOLS_DIR", str(tmp_path / "opt"))
    monkeypatch.setenv("DDT_ETC", str(tmp_path / "etc"))
    return tmp_path


@pytest.fixture
def client(world, device):
    """The app as the device's own screen sees it."""
    app = create_app(device / "state", httpx.MockTransport(world), watch=False)
    with TestClient(app, base_url="http://127.0.0.1:8840", client=("127.0.0.1", 50000)) as c:
        yield c


def fm_line(call="KAAA", mhz="98.5", service="FM", status="LIC", kw="50.", haat="150.", lat=(40, 0, 0), lon=(100, 30, 0), agl="120.", amsl="900.", fac="1", country="US"):
    p = [""] * 40
    for i, v in {1: call, 2: f"{mhz}  MHz", 3: service, 4: "253", 5: "ND", 9: status, 10: "NORTH PLATTE", 11: "NE", 12: country, 14: f"{kw}    kW", 15: f"{kw}    kW", 16: haat,
                 17: haat, 18: fac, 19: "N", 20: lat[0], 21: lat[1], 22: lat[2], 23: "W", 24: lon[0], 25: lon[1], 26: lon[2], 27: "SOMEBODY", 31: f"{amsl}  m", 36: agl}.items():
        p[i] = str(v)
    return "|".join(p) + "|"


def am_line(call, khz, hours, kw, status="LIC", fac="9"):
    p = fm_line(call, fac=fac, status=status).split("|")
    p[2], p[3], p[6], p[14] = f"{khz}   kHz", "AM", hours, f"{kw}   kW"
    return "|".join(p)


def tv_line(call, channel, virtual, service="DTV", kw="1000.", fac="20", status="LIC", lat=(40, 10, 0)):
    p = fm_line(call, service=service, kw=kw, fac=fac, status=status, lat=lat).split("|")
    p[2], p[4], p[38] = "-", str(channel), str(virtual)
    return "|".join(p)


def tower_zip(rows) -> bytes:
    """rows: (number, status, dismantled, height, top, owner type, owner, lat, lon)"""
    ra, co, en = [], [], []
    for n, status, gone, height, top, kind, owner, lat, lon in rows:
        r = [""] * 40
        r[0:9] = ["RA", "REG", "A1", str(n), "1", "OC", "", "", status]
        r[12], r[13], r[24], r[25], r[28], r[30], r[31], r[32] = "01/02/1999", gone, "SMALL TOWN", "NE", str(height), str(height), str(top), "LTOWER"
        ra.append("|".join(r))
        c = [""] * 18
        c[0:6] = ["CO", "REG", "A1", str(n), "1", "T"]
        c[6:10], c[11:15] = [str(int(lat)), "0", f"{(lat % 1) * 3600:.1f}", "N"], [str(int(-lon)), "0", f"{(-lon % 1) * 3600:.1f}", "W"]
        co.append("|".join(c))
        e = [""] * 20
        e[0:7], e[9], e[10], e[12] = ["EN", "REG", "A1", str(n), "1", "O", kind], owner, "Pat", "Private"
        en.append("|".join(e))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, lines in (("RA.dat", ra), ("CO.dat", co), ("EN.dat", en)):
            z.writestr(name, "\r\n".join(lines) + "\r\n")
    return out.getvalue()
