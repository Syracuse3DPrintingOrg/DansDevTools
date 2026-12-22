"""FLIR's own file format, FFF: in the JPEGs its cameras save, and at the end of each frame a FLIR C5 sends over USB.

A header, an index, and records: CameraInfo has the calibration and how the camera was set, RawData the sensor's numbers,
EmbeddedImage the ordinary photo taken at the same moment, and PiP how the two lie on each other. Where each value lies
is from ExifTool's description of FLIR's files. In a JPEG the header's numbers have the high byte first and those in the
records the low byte; over USB all of them have the low byte first. A record says for itself which way it is.

A picture may come from anywhere, so every length and offset is checked before it is used."""

from __future__ import annotations

import math
import struct
import zlib
from dataclasses import dataclass

import numpy as np

from .radiometry import KELVIN

RAW, CAMERA, PHOTO, PIP = 0x01, 0x20, 0x0E, 0x2A
MOST_POINTS = 1024 * 1024


class NotRadiometric(ValueError):
    """The picture has no temperatures in it. Its text is for the person."""


NONE = "There are no temperatures in that picture. Only the original JPEG of a FLIR camera has them: one that was edited, sent by a messenger or saved as a screenshot has lost them."
DAMAGED = "That FLIR picture is damaged, or of a kind that this tool cannot read."


@dataclass(frozen=True)
class Info:
    """What the camera says about itself."""
    r1: float
    r2: float
    b: float
    f: float
    o: int
    low: float               # C, the range it is set to
    high: float
    around: float            # C, what it takes the surroundings to be
    view: float              # degrees across
    model: str
    emissivity: float = 0.95
    taken: int = 0           # unix seconds, or 0


@dataclass
class Still:
    """One FLIR JPEG."""
    numbers: np.ndarray      # the sensor's, height x width
    cal: Info
    photo: bytes | None      # the ordinary photo, a JPEG or a PNG
    align: dict | None       # how it lies on the thermal picture, as visible.Photo keeps it


def records(data: bytes) -> dict[int, bytes]:
    """The first record of each kind. ValueError when this is no FFF."""
    if data[:4] != b"FFF\0" or len(data) < 64:
        raise ValueError("no FFF header")
    way = ">" if 100 <= struct.unpack_from(">I", data, 20)[0] < 200 else "<"
    index, count = struct.unpack_from(way + "II", data, 24)
    out: dict[int, bytes] = {}
    for at in range(index, index + 32 * min(count, 64), 32):
        if at + 32 > len(data):
            break
        kind, _, _, _, start, size = struct.unpack_from(way + "HHIIII", data, at)
        if kind and size and start + size <= len(data):
            out.setdefault(kind, data[start:start + size])
    return out


def order(record: bytes) -> str:
    """Each of these records begins with the number 2, which says which byte comes first."""
    return ">" if record[:2] == b"\0\2" else "<"


def camera(record: bytes | None) -> Info:
    """The CameraInfo record. ValueError when it is not there or cannot be true."""
    if not record or len(record) < 0x310:
        raise ValueError("no CameraInfo record")
    way = order(record)
    real = lambda offset: struct.unpack_from(way + "f", record, offset)[0]  # noqa: E731
    e = real(0x20)
    taken = struct.unpack_from(way + "I", record, 0x384)[0] if len(record) >= 0x388 else 0
    got = Info(real(0x58), real(0x30C), real(0x5C), real(0x60), struct.unpack_from(way + "i", record, 0x308)[0], real(0x94) - KELVIN, real(0x90) - KELVIN,
               real(0x28) - KELVIN, real(0x1B4), record[0xD4:0xF4].split(b"\0")[0].decode("ascii", "replace").strip(), e if 0.01 <= e <= 1 else 0.95,
               taken if 946684800 < taken < 4102444800 else 0)
    if not (1 < got.r1 < 1e7 and 0 < got.r2 < 100 and 500 < got.b < 5000 and 0 <= got.f < 100 and -100 <= got.low < got.high <= 3000 and -100 < got.around < 3000):
        raise ValueError("a calibration that cannot be true")
    return got


def counts(cal: Info, celsius):
    """What the sensor reads for a black surface of this temperature."""
    return cal.r1 / (cal.r2 * (np.exp(cal.b / (np.asarray(celsius, dtype=float) + KELVIN)) - cal.f)) - cal.o


def temperatures(cal: Info, raw, emissivity: float = 1.0, around: float = 20.0) -> np.ndarray:
    """C from the sensor's numbers. What the surface reflects of its surroundings is taken off in numbers, not in C, as
    FLIR does. The air between is left out: over a few metres it takes less than the camera's own error."""
    own = (np.asarray(raw, dtype=float) - (1 - emissivity) * counts(cal, around)) / emissivity
    inside = np.maximum(cal.r1 / (cal.r2 * np.maximum(own + cal.o, 1e-3)) + cal.f, 1.0 + 1e-9)
    return np.maximum(cal.b / np.log(inside), 1.0) - KELVIN


# The JPEG ------------------------------------------------------------------------------------------


def inside(jpeg: bytes) -> bytes:
    """The FFF file in a JPEG: cut into pieces of 64 KB, each in an APP1 segment with its number."""
    if jpeg[:2] != b"\xff\xd8":
        raise NotRadiometric("That is not a JPEG picture.")
    at, parts, last = 2, {}, 0
    while at + 4 <= len(jpeg) and jpeg[at] == 0xFF:
        kind, size = jpeg[at + 1], struct.unpack_from(">H", jpeg, at + 2)[0]
        if kind == 0xDA or size < 2:                                # the picture itself begins
            break
        body = jpeg[at + 4:at + 2 + size]
        if len(body) != size - 2:
            raise NotRadiometric(DAMAGED if parts or body[:5] == b"FLIR\0" else NONE)
        if kind == 0xE1 and body[:5] == b"FLIR\0" and len(body) > 8:
            parts.setdefault(body[6], body[8:])
            last = max(last, body[7])
        at += 2 + size
    if not parts:
        raise NotRadiometric(NONE)
    if set(parts) != set(range(last + 1)):
        raise NotRadiometric(DAMAGED)
    return b"".join(parts[i] for i in range(last + 1))


def still(jpeg: bytes) -> Still:
    try:
        have = records(inside(jpeg))
        cal = camera(have.get(CAMERA))
        numbers = raw_picture(have.get(RAW))
    except NotRadiometric:
        raise
    except (ValueError, struct.error, zlib.error):
        raise NotRadiometric(DAMAGED) from None
    photo, size = ordinary(have.get(PHOTO))
    return Still(numbers, cal, photo, lay(have.get(PIP), size) if photo else None)


def raw_picture(record: bytes | None) -> np.ndarray:
    if not record or len(record) < 34:
        raise ValueError("no RawData record")
    way = order(record)
    width, height = struct.unpack_from(way + "HH", record, 2)
    if not 8 <= width <= 2048 or not 8 <= height <= 2048 or width * height > MOST_POINTS:
        raise ValueError("a size that cannot be true")
    body = record[32:]
    if body[:8] == b"\x89PNG\r\n\x1a\n":
        # A PNG has its high byte first, and FLIR puts the low one there.
        return png16(body, width, height).byteswap()
    if len(body) < width * height * 2:
        raise ValueError("a picture that ends early")
    return np.frombuffer(body, dtype=way + "u2", count=width * height).reshape(height, width).astype(np.uint16)


def png16(data: bytes, width: int, height: int) -> np.ndarray:
    """A grey PNG of 16 bits and exactly this size."""
    at, packed, head = 8, [], b""
    while at + 12 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, at)
        body = data[at + 8:at + 8 + size]
        if len(body) != size:
            raise ValueError("a PNG that ends early")
        if kind == b"IHDR":
            head = body
        elif kind == b"IDAT":
            packed.append(body)
        elif kind == b"IEND":
            break
        at += 12 + size
    if head != struct.pack(">IIBBBBB", width, height, 16, 0, 0, 0, 0):
        raise ValueError("a PNG of another kind")
    line = width * 2
    most = (line + 1) * height
    flat = zlib.decompressobj().decompress(b"".join(packed), most)
    if len(flat) != most:
        raise ValueError("a PNG of another size")
    rows, above = np.zeros((height, line), dtype=np.uint8), np.zeros(line, dtype=np.uint8)
    for r in range(height):
        start = r * (line + 1)
        how, now = flat[start], np.frombuffer(flat, dtype=np.uint8, count=line, offset=start + 1)
        if how == 0:
            above = now
        elif how == 1:
            above = np.cumsum(now.reshape(-1, 2), axis=0, dtype=np.uint8).reshape(-1)
        elif how == 2:
            above = now + above
        elif how in (3, 4):
            above = np.frombuffer(unfilter(how, bytes(now), bytes(above)), dtype=np.uint8)
        else:
            raise ValueError("a PNG with an unknown filter")
        rows[r] = above
    return np.frombuffer(rows.tobytes(), dtype=">u2").reshape(height, width).astype(np.uint16)


def unfilter(how: int, now: bytes, up: bytes) -> bytes:
    """PNG's Average (3) and Paeth (4), where each byte needs the one before it."""
    out = bytearray(len(now))
    for i, v in enumerate(now):
        a, b = out[i - 2] if i > 1 else 0, up[i]
        if how == 3:
            out[i] = v + (a + b >> 1) & 255
            continue
        c = up[i - 2] if i > 1 else 0
        pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
        out[i] = v + (a if pa <= pb and pa <= pc else b if pb <= pc else c) & 255
    return bytes(out)


def ordinary(record: bytes | None) -> tuple[bytes | None, tuple[int, int]]:
    """The photo of the camera's second eye, and its size. A PNG here has FLIR's own colours in it and is left."""
    if not record or len(record) < 40 or record[32:35] != b"\xff\xd8\xff":
        return None, (0, 0)
    size = struct.unpack_from(order(record) + "HH", record, 2)
    return (record[32:], size) if min(size) >= 16 else (None, (0, 0))


def lay(record: bytes | None, size: tuple[int, int]) -> dict | None:
    """Two places that are the same in both pictures. PiP says how much wider the photo sees, and by how many of its
    points the thermal picture's middle lies beside its own."""
    if not record or len(record) < 8:
        return None
    wider, dx, dy = struct.unpack_from("<fhh", record, 0)
    w, h = size
    if not math.isfinite(wider) or not 0.2 < wider < 10 or abs(dx) > w or abs(dy) > h:
        return None
    place = lambda x, y: [round(0.5 + dx / w + (x - 0.5) / wider, 4), round(0.5 + dy / h + (y - 0.5) / wider, 4)]  # noqa: E731
    return {"thermal": [[0.1, 0.1], [0.9, 0.9]], "photo": [place(0.1, 0.1), place(0.9, 0.9)], "aspect": round(w / h, 4)}
