import io
import struct

import pytest
from PIL import Image, ImageChops, ImageStat

from inspection_camera import demo, picture


@pytest.fixture(scope="module")
def board():
    return demo.board(640, 360)


def far(a, b):
    """The mean difference of two pictures, in steps of 255."""
    return max(ImageStat.Stat(ImageChops.difference(a.convert("RGB"), b.convert("RGB"))).mean)


def test_the_tables_put_back_are_the_ones_left_out(board):
    out = io.BytesIO()
    board.save(out, "JPEG", quality=82, subsampling=1)
    bare = demo.jpeg_without_tables(board)
    data, w, h = picture.whole(bare)
    assert (w, h) == (640, 360) and Image.open(io.BytesIO(data)).tobytes() == Image.open(io.BytesIO(out.getvalue())).tobytes()
    assert picture.whole(data)[0] is data                         # one that has them is passed on as it is


@pytest.mark.parametrize("bad", [b"", b"\xff\xd8", b"\xff\xd8\xff\xe0\x00", b"\xff\xd8\xff\xe0\x00\x01\x00\x00", b"GIF89a", b"\xff\xd8" + b"\xff" * 40, b"\xff\xd8\xff\xda\x00\x04\x00\x00"])
def test_a_torn_frame_is_no_frame(bad):
    assert picture.whole(bad) is None


def test_raw_pictures_keep_their_colours(board):
    raw = demo.yuyv(board)
    assert far(Image.open(io.BytesIO(picture.encode(raw, "YUYV", 640, 360))), board) < 4
    swapped = bytearray(len(raw))
    swapped[0::2], swapped[1::2] = raw[1::2], raw[0::2]
    assert picture.encode(bytes(swapped), "UYVY", 640, 360) == picture.encode(raw, "YUYV", 640, 360)
    padded = b"".join(raw[r * 1280:(r + 1) * 1280] + b"\0" * 64 for r in range(360))
    assert picture.encode(padded, "YUYV", 640, 360, 1344) == picture.encode(raw, "YUYV", 640, 360)      # rows with padding
    y, cb, cr = board.convert("YCbCr").split()
    half = (320, 180)
    uv = bytearray(320 * 180 * 2)
    uv[0::2], uv[1::2] = cb.resize(half).point(lambda v: 128 + (v - 128) * 224 / 255).tobytes(), cr.resize(half).point(lambda v: 128 + (v - 128) * 224 / 255).tobytes()
    nv12 = y.point(lambda v: 16 + v * 219 / 255).tobytes() + bytes(uv)
    assert far(Image.open(io.BytesIO(picture.encode(nv12, "NV12", 640, 360))), board) < 5
    assert Image.open(io.BytesIO(picture.encode(board.convert("L").tobytes(), "GREY", 640, 360))).mode == "L"
    assert picture.encode(raw[:-10], "YUYV", 640, 360) is None and picture.encode(raw, "H264", 640, 360) is None


def test_what_comes_in_is_checked_before_it_is_opened(board):
    out = io.BytesIO()
    board.save(out, "JPEG")
    good = out.getvalue()
    assert picture.opened(good).size == (640, 360)
    png = io.BytesIO()
    board.save(png, "PNG")
    for bad in (b"", b"<script>", png.getvalue(), good[:300], b"\xff\xd8\xff" + b"\0" * 5000, b"x" * (picture.MOST_BYTES + 1)):
        with pytest.raises(picture.NotAPicture):
            picture.opened(bad)
    # A small file that says it is enormous: refused by its header, not after filling the memory.
    at = next(b for m, _, b, _ in picture.segments(good) if m == 0xC0)
    with pytest.raises(picture.NotAPicture, match="size"):
        picture.opened(good[:at + 1] + struct.pack(">HH", 30000, 30000) + good[at + 5:])


def test_small_copies(board):
    out = io.BytesIO()
    board.save(out, "JPEG")
    assert max(Image.open(io.BytesIO(picture.thumbnail(board))).size) == 360
    assert picture.shrunk(out.getvalue(), 800)[0] == out.getvalue()
    data, w, h = picture.shrunk(out.getvalue(), 320)
    assert (w, h) == (320, 180) == Image.open(io.BytesIO(data)).size


def test_a_marking_is_made_dark_on_light_and_its_edges_wiped():
    im = Image.new("L", (60, 40), 40)
    im.paste(230, (0, 0, 8, 40))                                  # the metal end of a chip resistor
    im.paste(220, (25, 12, 35, 28))                               # a letter
    def dark(pgm):
        head, size, _, data = pgm.split(b"\n", 3)
        w, h = map(int, size.split())
        im = Image.frombytes("L", (w, h), data)
        assert im.getpixel((2, 2)) == 255                         # a white margin
        k = (w - 48) // 60
        return im.getpixel((24 + 4 * k, 24 + 20 * k)) < 100, im.getpixel((24 + 30 * k, 24 + 20 * k)) < 100
    assert dark(picture.for_text(im)) == (True, True) and dark(picture.for_text(im, clear=True)) == (False, True)
    assert picture.for_text(im, 90).split(b"\n")[1] != picture.for_text(im).split(b"\n")[1]
