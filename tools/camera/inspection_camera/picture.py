"""Frames and pictures: making a camera's frame a JPEG a browser reads, and checking what comes in at the door.

A camera that offers JPEG has done the work already, and its bytes are passed
on. Only a camera that sends raw pictures costs an encoding here.
"""

from __future__ import annotations

import io
import warnings

from PIL import Image, ImageDraw, ImageFilter, ImageOps

MOST_BYTES = 24 * 1024 * 1024
MOST_SIDE = 8192
MOST_PIXELS = 40_000_000
Image.MAX_IMAGE_PIXELS = MOST_PIXELS

# Studio levels (16 to 235, and 16 to 240 for colour), which cameras send, to the full range JPEG expects.
LUMA = bytes(max(0, min(255, round((v - 16) * 255 / 219))) for v in range(256))
CHROMA = bytes(max(0, min(255, round((v - 128) * 255 / 224 + 128))) for v in range(256))


def _table(kind: int, counts: list[int], values: bytes) -> bytes:
    body = bytes([kind]) + bytes(counts) + values
    return b"\xff\xc4" + (len(body) + 2).to_bytes(2, "big") + body


# The Huffman tables of the JPEG standard (Annex K.3), which many cameras leave out of their frames to save room.
_AC_LUMA = bytes.fromhex(
    "0102030004110512213141061351610722711432 8191a1082342b1c11552d1f02433627282090a161718191a25262728292a3435363738393a"
    "434445464748494a535455565758595a636465666768696a737475767778797a838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aa"
    "b2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9fa".replace(" ", ""))
_AC_CHROMA = bytes.fromhex(
    "0001020311040521310612415107617113223281081442 91a1b1c109233352f0156272d10a162434e125f11718191a262728292a35363738393a"
    "434445464748494a535455565758595a636465666768696a737475767778797a82838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aa"
    "b2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae2e3e4e5e6e7e8e9eaf2f3f4f5f6f7f8f9fa".replace(" ", ""))
HUFFMAN = b"".join((
    _table(0x00, [0, 1, 5, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0], bytes(range(12))),
    _table(0x10, [0, 2, 1, 3, 3, 2, 4, 3, 5, 5, 4, 4, 0, 0, 1, 0x7D], _AC_LUMA),
    _table(0x01, [0, 3, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0], bytes(range(12))),
    _table(0x11, [0, 2, 1, 2, 4, 4, 3, 4, 7, 5, 4, 4, 0, 1, 2, 0x77], _AC_CHROMA),
))


class NotAPicture(ValueError):
    pass


def segments(data: bytes):
    """(marker, where it starts, where its body starts, where it ends) up to the start of the scan."""
    at = 2
    while at + 4 <= len(data):
        if data[at] != 0xFF:
            return
        mark = data[at + 1]
        if mark == 0xFF:                       # padding
            at += 1
            continue
        if mark == 0x01 or 0xD0 <= mark <= 0xD8:
            at += 2
            continue
        size = int.from_bytes(data[at + 2:at + 4], "big")
        if size < 2:
            return
        yield mark, at, at + 4, at + 2 + size
        if mark == 0xDA:
            return
        at += 2 + size


def whole(data: bytes) -> tuple[bytes, int, int] | None:
    """A camera's JPEG frame with its Huffman tables, and its size. None when it is not a frame at all."""
    if data[:2] != b"\xff\xd8":
        return None
    w = h = 0
    tables = False
    for mark, at, body, _ in segments(data):
        if mark in (0xC0, 0xC1, 0xC2) and body + 5 <= len(data):
            h, w = int.from_bytes(data[body + 1:body + 3], "big"), int.from_bytes(data[body + 3:body + 5], "big")
        elif mark == 0xC4:
            tables = True
        elif mark == 0xDA:
            if not (w and h):
                return None
            return (data if tables else data[:at] + HUFFMAN + data[at:]), w, h
    return None


def _rows(data: bytes, line: int, want: int, h: int) -> bytes:
    """Rows without the padding some drivers put behind each one."""
    if not line or line == want:
        return data[:want * h]
    return b"".join(data[r * line:r * line + want] for r in range(h))


def encode(data: bytes, form: str, w: int, h: int, line: int = 0, quality: int = 88) -> bytes | None:
    """A raw frame as a JPEG. The planes go to the encoder as they are, so no pixel is turned into red, green and blue
    and back. None when the frame is short."""
    out = io.BytesIO()
    if form in ("YUYV", "UYVY"):
        raw = _rows(data, line, w * 2, h)
        if len(raw) < w * h * 2:
            return None
        y, c = (0, 1) if form == "YUYV" else (1, 0)
        planes = [Image.frombuffer("L", (w, h), raw[y::2].translate(LUMA), "raw", "L", 0, 1)]
        planes += [Image.frombuffer("L", (w // 2, h), raw[c + 2 * n::4].translate(CHROMA), "raw", "L", 0, 1).resize((w, h), Image.Resampling.NEAREST) for n in (0, 1)]
    elif form == "NV12":
        if len(data) < (line or w) * h * 3 // 2:
            return None
        step = line or w
        uv = _rows(data[step * h:], step, w, h // 2)
        planes = [Image.frombuffer("L", (w, h), _rows(data, step, w, h).translate(LUMA), "raw", "L", 0, 1)]
        planes += [Image.frombuffer("L", (w // 2, h // 2), uv[n::2].translate(CHROMA), "raw", "L", 0, 1).resize((w, h), Image.Resampling.NEAREST) for n in (0, 1)]
    elif form == "GREY":
        raw = _rows(data, line, w, h)
        if len(raw) < w * h:
            return None
        Image.frombuffer("L", (w, h), raw, "raw", "L", 0, 1).save(out, "JPEG", quality=quality)
        return out.getvalue()
    else:
        return None
    Image.merge("YCbCr", planes).save(out, "JPEG", quality=quality, subsampling=1)
    return out.getvalue()


def opened(data: bytes) -> Image.Image:
    """A picture somebody sent, decoded in full, or NotAPicture. Its size is checked before anything is decoded."""
    if not data or len(data) > MOST_BYTES:
        raise NotAPicture("That picture is too big (24 MB is the most).")
    if data[:3] != b"\xff\xd8\xff":
        raise NotAPicture("That is not a JPEG picture.")
    huge = NotAPicture("That picture has a size this tool cannot keep (8192 pixels a side is the most).")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            im = Image.open(io.BytesIO(data), formats=("JPEG",))
            if max(im.size) > MOST_SIDE or im.size[0] * im.size[1] > MOST_PIXELS or min(im.size) < 16:
                raise huge
            im.load()
    except NotAPicture:
        raise
    except (Image.DecompressionBombWarning, Image.DecompressionBombError):
        raise huge from None
    except Exception:                          # Pillow raises many kinds on a damaged file, and none of them is ours
        raise NotAPicture("That picture is damaged and cannot be read.") from None
    return im


def thumbnail(im: Image.Image, side: int = 360) -> bytes:
    small = im.convert("RGB")
    small.thumbnail((side, side), Image.Resampling.BILINEAR, reducing_gap=2.0)
    out = io.BytesIO()
    small.save(out, "JPEG", quality=80)
    return out.getvalue()


def shrunk(data: bytes, side: int, quality: int = 82) -> tuple[bytes, int, int]:
    """No bigger than `side` either way, for a report. A picture that fits already is left as it is."""
    im = Image.open(io.BytesIO(data), formats=("JPEG",))
    if max(im.size) <= side and im.mode in ("RGB", "L"):
        return data, *im.size
    im = im.convert("RGB")
    im.thumbnail((side, side), Image.Resampling.LANCZOS, reducing_gap=2.0)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=quality)
    return out.getvalue(), *im.size


def is_grey(data: bytes) -> bool:
    return Image.open(io.BytesIO(data), formats=("JPEG",)).mode == "L"


def grey(data: bytes) -> Image.Image:
    """For the readers: brightness only, straight out of the decoder."""
    im = Image.open(io.BytesIO(data), formats=("JPEG",))
    if im.size[0] * im.size[1] > MOST_PIXELS:
        raise NotAPicture("That picture is too big.")
    im.draft("L", im.size)
    return im if im.mode == "L" else im.convert("L")


def _level(hist: list[int]) -> int:
    """Otsu's threshold: where dark and light part best."""
    total, sum_all = sum(hist), sum(i * n for i, n in enumerate(hist))
    best, level, dark, sum_dark = -1.0, 128, 0, 0
    for i, n in enumerate(hist):
        dark += n
        sum_dark += i * n
        light = total - dark
        if dark and light:
            apart = dark * light * (sum_dark / dark - (sum_all - sum_dark) / light) ** 2
            if apart > best:
                best, level = apart, i
    return level


def for_text(im: Image.Image, turn: int = 0, clear: bool = False) -> bytes:
    """A piece of a picture the way a text reader likes it: dark on light, large, with a margin, as a PGM. `clear`
    wipes what runs in from the edge of the piece: the metal ends of a chip resistor, the rim of a label."""
    im = ImageOps.autocontrast(im.convert("L"), cutoff=1)
    if turn:
        im = im.transpose({90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_270}[turn])
    # Paper is most of a label and package is most of a chip: whichever is more is the background.
    hist = im.histogram()
    if sum(hist[:128]) > sum(hist[128:]):
        im = ImageOps.invert(im)
    if clear:
        level = _level(im.histogram())
        bw = im.point([0] * (level + 1) + [255] * (255 - level))
        w, h = bw.size
        px = bw.load()
        for x, y in [*((x, y) for x in range(w) for y in (0, h - 1)), *((x, y) for y in range(h) for x in (0, w - 1))]:
            if px[x, y] == 0:
                ImageDraw.floodfill(bw, (x, y), 128)
        im.paste(255, mask=bw.point([0] * 128 + [255] + [0] * 127).filter(ImageFilter.MaxFilter(3)))
    grow = max(1, min(6, round(900 / max(1, im.width)), round(300 / max(1, im.height)) or 1))
    if grow > 1:
        im = im.resize((im.width * grow, im.height * grow), Image.Resampling.BICUBIC)
    im = ImageOps.expand(im, 24, 255)
    return b"P5\n%d %d\n255\n" % im.size + im.tobytes()
