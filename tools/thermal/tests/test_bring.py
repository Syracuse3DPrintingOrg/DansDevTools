"""FLIR's JPEGs and the way into the camera that saved them. The pictures are made here, byte by byte."""

import struct
import zlib

import numpy as np
import pytest
from test_app import nothing
from fastapi.testclient import TestClient
from test_flir import CAL, tail

from thermal_camera import fff, ptp
from thermal_camera.app import create_app

PHOTO = b"\xff\xd8\xff\xe0" + b"photo" * 20


def png(numbers, filters=(0, 1, 2, 3, 4)):
    """A 16-bit grey PNG as FLIR writes it, low byte first, with every filter in turn."""
    h, w = numbers.shape
    lines, above = [], bytes(w * 2)
    for r in range(h):
        now, how, out = numbers[r].astype("<u2").tobytes(), filters[r % len(filters)], bytearray()
        for i, v in enumerate(now):
            a, b, c = now[i - 2] if i > 1 else 0, above[i], above[i - 2] if i > 1 else 0
            pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
            out.append(v - (0, a, b, a + b >> 1, a if pa <= pb and pa <= pc else b if pb <= pc else c)[how] & 255)
        lines.append(bytes([how]) + bytes(out))
        above = now
    part = lambda kind, body: struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))  # noqa: E731
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", w, h, 16, 0, 0, 0, 0)) + part(b"IDAT", zlib.compress(b"".join(lines))) + part(b"IEND", b"")


def jpeg(numbers=None, celsius=30.0, cal=CAL, photo=PHOTO, pip=(1.5, 8, -4), body=None, taken=1_800_000_000, piece=30_000):
    """A FLIR JPEG: an FFF with its numbers high byte first, cut into APP1 segments."""
    if numbers is None:
        numbers = np.round(fff.counts(cal, np.broadcast_to(np.asarray(celsius, dtype=float), (120, 160)))).astype(np.uint16)
    h, w = numbers.shape
    info = bytearray(tail(cal)[128:128 + 2476])
    info[:2] = b"\2\0"
    struct.pack_into("<I", info, 0x384, taken)
    raw = struct.pack("<HHH", 2, w, h).ljust(32, b"\0") + (png(numbers) if body is None else body)
    parts = [(0x20, bytes(info)), (0x01, raw), (0x2A, struct.pack("<fhh", *pip).ljust(96, b"\0"))]
    if photo:
        parts.append((0x0E, struct.pack("<HHH", 3, 640, 480).ljust(32, b"\0") + photo))
    head, index, data, at = b"FFF\0".ljust(20, b"\0") + struct.pack(">III", 100, 64, len(parts)), b"", b"", 64 + 32 * len(parts)
    for kind, one in parts:
        index += struct.pack(">HHIIII", kind, 1, 100, 1, at + len(data), len(one)).ljust(32, b"\0")
        data += one
    whole = head.ljust(64, b"\0") + index + data
    cut = [whole[i:i + piece] for i in range(0, len(whole), piece)]
    app1 = lambda b: b"\xff\xe1" + struct.pack(">H", len(b) + 2) + b  # noqa: E731
    return b"\xff\xd8" + app1(b"Exif\0\0rest") + b"".join(app1(b"FLIR\0\1" + bytes([i, len(cut) - 1]) + c) for i, c in enumerate(cut)) + b"\xff\xda\0\2picture\xff\xd9"


def test_the_numbers_come_out_as_they_went_in():
    numbers = np.random.default_rng(1).integers(0, 65536, (24, 32)).astype(np.uint16)
    got = fff.still(jpeg(numbers))
    assert (got.numbers == numbers).all() and got.photo == PHOTO and got.cal.taken == 1_800_000_000 and got.cal.model == "FLIR Test"
    plain = fff.still(jpeg(numbers, body=numbers.astype("<u2").tobytes()))
    assert (plain.numbers == numbers).all()


def test_the_photo_lies_as_the_camera_says():
    """It sees 1.5 times as wide, and the thermal picture's middle is 8 points right of its own and 4 above."""
    align = fff.still(jpeg()).align
    assert align["thermal"] == [[0.1, 0.1], [0.9, 0.9]] and align["aspect"] == pytest.approx(4 / 3, abs=1e-3)
    assert align["photo"][0] == pytest.approx([0.5 + 8 / 640 - 0.4 / 1.5, 0.5 - 4 / 480 - 0.4 / 1.5], abs=1e-3)
    assert fff.still(jpeg(pip=(0.0, 0, 0))).align is None and fff.still(jpeg(photo=None)).photo is None


def test_what_is_no_flir_picture_is_said():
    for data, words in ((b"", "not a JPEG"), (b"\x89PNG", "not a JPEG"), (b"\xff\xd8\xff\xda\0\2x", "no temperatures"), (b"\xff\xd8\xff\xe1\0\1", "no temperatures")):
        with pytest.raises(fff.NotRadiometric, match=words):
            fff.still(data)


def test_a_damaged_picture_never_does_more_than_say_so():
    whole, rng = jpeg(), np.random.default_rng(2)
    for cut in range(10, whole.rindex(b"\xff\xda") - 1, 97):
        with pytest.raises(fff.NotRadiometric):
            fff.still(whole[:cut])
    for _ in range(400):
        bad = bytearray(whole)
        for at in rng.integers(2, 3200, 4):
            bad[at] = rng.integers(0, 256)
        try:
            got = fff.still(bytes(bad))
            assert np.isfinite(fff.temperatures(got.cal, got.numbers, got.cal.emissivity, got.cal.around)).all()
        except fff.NotRadiometric:
            pass


def test_a_picture_that_unpacks_to_too_much_is_refused():
    head = struct.pack(">I", 13) + b"IHDR" + struct.pack(">IIBBBBB", 160, 120, 16, 0, 0, 0, 0) + b"0000"
    bomb = zlib.compress(b"\0" * 50_000_000)
    body = b"\x89PNG\r\n\x1a\n" + head + struct.pack(">I", len(bomb)) + b"IDAT" + bomb + b"0000"
    assert (fff.still(jpeg(body=body)).numbers == 0).all()           # it stops at the size it was said to have
    with pytest.raises(fff.NotRadiometric):
        fff.still(jpeg(np.zeros((8, 2047), dtype=np.uint16), body=b"x" * 100))


# The camera's own store ------------------------------------------------------------------------------

class Pipe:
    """A camera with DCIM/100_FLIR and two pictures, as the C5 answers."""

    files = {5: ("FLIR0001.jpg", jpeg(celsius=30.0)), 6: ("FLIR0002.jpg", jpeg(celsius=50.0)), 7: ("notes.txt", b"x")}
    closed = 0

    def __init__(self, port="1-1", open_already=False, split=16384):
        self.left, self.split, self.busy, self.open_already = [], split, False, open_already

    def write(self, data):
        size, kind, code, turn = struct.unpack_from("<IHHI", data)
        args = struct.unpack_from(f"<{(size - 12) // 4}I", data, 12)
        many = lambda v: struct.pack(f"<I{len(v)}I", len(v), *v)  # noqa: E731
        text = lambda s: bytes([len(s) + 1]) + (s + "\0").encode("utf-16-le")  # noqa: E731
        answer, body = 0x2001, None
        if code == ptp.OPEN and self.open_already:
            answer, self.open_already = 0x201E, False
        elif code == ptp.STORAGES:
            body = many([0xFFFF0001])
        elif code == ptp.HANDLES:
            body = many({0xFFFFFFFF: [1, 2], 1: [3], 3: [5, 6, 7]}.get(args[2], []))
        elif code == ptp.INFO:
            name, folder, n = {1: ("DCIM", 1, 0), 2: ("doupdate", 1, 0), 3: ("100_FLIR", 1, 0)}.get(args[0]) or (self.files[args[0]][0], 0, len(self.files[args[0]][1]))
            body = struct.pack("<IHHI", 1, 0x3001 if folder else 0x3801, 0, n).ljust(52, b"\0") + text(name) + text(f"2026122{args[0]}T084622") * 2 + b"\0"
        elif code == ptp.GET:
            body = self.files[args[0]][1]
        if body is not None:
            whole = struct.pack("<IHHI", 12 + len(body), 2, code, turn) + body
            self.left += [whole[i:i + self.split] for i in range(0, len(whole), self.split)]
        self.left.append(struct.pack("<IHHI", 12, 3, answer, turn))

    def read(self):
        return self.left.pop(0)

    def close(self):
        Pipe.closed += 1


@pytest.mark.parametrize("make", [Pipe, lambda port: Pipe(port, open_already=True), lambda port: Pipe(port, split=512)])
def test_the_pictures_in_the_camera(make):
    before = Pipe.closed
    assert [p["name"] for p in ptp.listing("1-1", make)] == ["FLIR0002.jpg", "FLIR0001.jpg"]
    assert dict(ptp.fetch("1-1", ["FLIR0001.jpg"], make)) == {"FLIR0001.jpg": Pipe.files[5][1]}
    with pytest.raises(ptp.PtpError, match="not on the camera"):
        list(ptp.fetch("1-1", ["other.jpg"], make))
    assert Pipe.closed == before + 3


def test_a_camera_that_talks_nonsense():
    class Mad(Pipe):
        def read(self):
            return b"\xff" * 40
    with pytest.raises(ptp.PtpError, match="does not hand over"):
        ptp.listing("1-1", Mad)


def test_where_the_store_is():
    iface = lambda n, a, b, c: bytes([9, 4, n, 0, 0, a, b, c, 0])  # noqa: E731
    end = lambda e, kind: bytes([7, 5, e, kind, 0, 2, 0])  # noqa: E731
    assert ptp.places(iface(1, 14, 2, 0) + end(0x87, 5) + iface(2, 6, 1, 1) + end(0x82, 2) + end(0x01, 2) + end(0x83, 3)) == (2, 0x82, 0x01)
    assert ptp.places(iface(1, 14, 2, 0) + end(0x87, 5)) is None and ptp.places(b"") is None and ptp.places(b"\0" * 9) is None


# Over the wire ------------------------------------------------------------------------------------------

@pytest.fixture
def client(tmp_path, monkeypatch):
    finder = nothing()
    finder.flirs = lambda: ["1-1"]
    monkeypatch.setattr(ptp, "Pipe", Pipe)
    monkeypatch.setattr(ptp.listing, "__defaults__", (Pipe,))
    monkeypatch.setattr(ptp.fetch, "__defaults__", (Pipe,))
    app = create_app(tmp_path, finder)
    monkeypatch.setattr(app.state.tool, "start", lambda: None)
    with TestClient(app) as c:
        yield c


def test_pictures_from_the_camera(client):
    assert [(p["name"], p["kept"]) for p in client.get("/api/import/camera").json()["pictures"]] == [("FLIR0002.jpg", False), ("FLIR0001.jpg", False)]
    r = client.post("/api/import", json={"from": "camera", "names": ["FLIR0001.jpg", "FLIR0002.jpg"]}).json()
    assert len(r["new"]) == 2 and not r["failed"]
    p = client.get(f"/api/pictures/{r['new'][1]}").json()
    assert p["name"] == "FLIR0002" and p["sensor"] == "FLIR Test" and p["emissivity"] == 0.95 and p["t"] == 1_800_000_000 and p["photo"] is True
    # 50 C as the camera sees a black surface; at an emissivity of 0.95 in a room of 20 C the object is warmer.
    assert 50.5 < p["hot"] < 52.5
    assert client.get(f"/api/pictures/{r['new'][1]}/photo").content == PHOTO
    # Another surface: as exact as if the camera had been set to it.
    numbers = np.round(fff.counts(CAL, 50.0))
    client.post(f"/api/pictures/{r['new'][1]}", json={"emissivity": 0.3})
    assert client.get(f"/api/pictures/{r['new'][1]}").json()["hot"] == pytest.approx(float(fff.temperatures(CAL, numbers, 0.3, 20.0)), abs=0.1)
    again = client.post("/api/import", json={"from": "camera", "names": ["FLIR0002.jpg"]}).json()
    assert again["new"] == [] and again["had"] == [r["new"][1]]
    assert all(p["kept"] for p in client.get("/api/import/camera").json()["pictures"])


def test_pictures_from_a_browser(client):
    assert len(client.post("/api/import/file?name=FLIR0009.jpg", content=jpeg(celsius=80.0)).json()["new"]) == 1
    r = client.post("/api/import/file?name=cat.jpg", content=b"\xff\xd8\xff\xda\0\2x")
    assert r.status_code == 409 and "no temperatures" in r.json()["detail"]
    assert client.post("/api/import/file?name=big.jpg", content=b"x" * (12 * 1024 * 1024 + 1)).status_code == 413
    for bad in ({}, {"from": "camera"}, {"from": "camera", "names": []}, {"from": "camera", "names": [5]}, {"from": "moon", "names": ["a"]}):
        assert client.post("/api/import", json=bad).status_code == 409
