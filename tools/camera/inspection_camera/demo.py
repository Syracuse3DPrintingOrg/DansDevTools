"""A made-up bench: a circuit board of known sizes under two made-up cameras, for the tests and /panel?demo=1.

The board is drawn from sizes in millimetres, so what a measurement should say
is known. One camera sends JPEG and has a focus to turn, the other sends raw
YUYV. Both can be unplugged in the middle of a frame.
"""

from __future__ import annotations

import errno
import io
import math
import threading
import time

import zxingcpp
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from . import controls as K

WIDE = 32.0                      # millimetres across the picture at zoom 100
HEADER = {"at": (3.4, 2.6), "pins": 8, "pitch": 2.54}
CHIP = {"at": (9.0, 9.4), "size": (8.65, 3.9), "pitch": 1.27, "pins": 14, "text": ("74HC14D", "2514 TW")}
AMP = {"at": (22.5, 9.7), "size": (4.9, 3.9), "pitch": 1.27, "pins": 8, "text": ("LM358", "KA51")}
HOLE = {"at": (28.3, 14.2), "size": 3.2, "ring": 5.2}
PARTS = {"R1": (3.2, 15.4, "103"), "R2": (6.4, 15.4, "103"), "R3": (9.6, 15.4, "4702"), "C1": (12.8, 15.4, ""), "C2": (16.0, 15.4, ""), "C3": (19.2, 15.4, "")}
BODY = (1.6, 0.8)                # an 0603 part
TAG = {"at": (16.6, 8.4), "size": 4.6, "text": "[)>\x1e06\x1dP296-1577-1-ND\x1d1PSN74HC14DR\x1d30P296-1577-1-ND\x1dK\x1d1K10000001\x1d10K20000002\x1d9D2514\x1d1T4500123\x1d11K1\x1d4LTW\x1dQ250\x1d11ZPICK\x1d12Z1\x1d13Z1\x1d20Z000000\x1e\x04"}
QR = {"at": (28.0, 4.6), "size": 4.6, "text": "https://example.com/board/1042"}
BEST_FOCUS = 118


def _font(px: float) -> ImageFont.FreeTypeFont:
    return ImageFont.load_default(max(6, round(px)))


def _symbol(text: str, kind) -> Image.Image:
    kw = {"force_square": True} if kind == zxingcpp.BarcodeFormat.DataMatrix else {}
    return Image.fromarray(zxingcpp.create_barcode(text, kind, **kw).to_image(scale=1, add_quiet_zones=False)).convert("L")


def _words(im: Image.Image, at: tuple[float, float], text: str, px: float, fill, turn: int = 0) -> None:
    """Text centred on a point, turned if asked."""
    font = _font(px)
    left, top, right, bottom = font.getbbox(text)
    mask = Image.new("L", (right - left + 4, bottom - top + 4), 0)
    ImageDraw.Draw(mask).text((2 - left, 2 - top), text, font=font, fill=255)
    if turn:
        mask = mask.rotate(turn, expand=True)
    im.paste(fill, (round(at[0] - mask.width / 2), round(at[1] - mask.height / 2)), mask)


def board(w: int, h: int, faults: bool = False, zoom: float = 1.0, move: tuple[float, float, float] = (0, 0, 0)) -> Image.Image:
    """The board as a perfect camera would see it. `faults` leaves C3 out and turns the amplifier round.
    `move` is how it lies under the camera: millimetres right and down, and degrees."""
    over = 2
    s = w / WIDE * over              # pixels a millimetre while drawing
    im = Image.new("RGB", (w * over, h * over), (24, 78, 52))
    d = ImageDraw.Draw(im)

    def box(x, y, bw, bh):
        return [(x - bw / 2) * s, (y - bh / 2) * s, (x + bw / 2) * s, (y + bh / 2) * s]

    silk, tin, gold = (226, 232, 226), (188, 192, 196), (206, 168, 82)
    for n in range(11):              # traces, so an empty part of the board still has something to focus on
        y = 11.9 + n * 0.32
        d.line([(0, y * s), (11 * s + n * 9, y * s), ((13.5 + n * 0.32) * s, (y + 2.2) * s), (40 * s, (y + 2.2) * s)], fill=(34, 104, 68), width=round(0.15 * s))
    for n in range(26):
        x, y = 0.9 + (n * 7.3) % 31, 0.7 + (n * 4.1) % 16.8
        d.ellipse(box(x, y, 0.55, 0.55), fill=(150, 142, 84))
        d.ellipse(box(x, y, 0.26, 0.26), fill=(20, 26, 24))

    x0, y0 = HEADER["at"]
    for n in range(HEADER["pins"]):
        x = x0 + n * HEADER["pitch"]
        (d.rectangle if n == 0 else d.ellipse)(box(x, y0, 1.7, 1.7), fill=gold)
        d.rectangle(box(x, y0, 0.64, 0.64), fill=(236, 226, 190), outline=(96, 80, 40), width=max(1, round(0.04 * s)))
    d.rectangle(box(x0 + 3.5 * 2.54, y0, 20.6, 2.7), outline=silk, width=round(0.12 * s))
    _words(im, ((x0 + 21.6 - 1.6) * s, (y0 + 2.2) * s), "J1", 0.9 * s, silk)

    def chip(c: dict, turned: bool, name: str) -> None:
        cx, cy = c["at"]
        bw, bh = c["size"]
        half = c["pins"] // 2
        for n in range(half):
            px = cx + (n - (half - 1) / 2) * c["pitch"]
            for side in (-1, 1):
                d.rectangle(box(px, cy + side * (bh / 2 + 0.75), 0.6, 1.7), fill=(150, 154, 158))
                d.rectangle(box(px, cy + side * (bh / 2 + 0.5), 0.42, 1.05), fill=tin)
        d.rectangle(box(cx, cy, bw, bh), fill=(34, 34, 37), outline=(58, 58, 62), width=round(0.08 * s))
        way = -1 if turned else 1
        d.ellipse(box(cx - way * (bw / 2 - 0.6), cy + way * (bh / 2 - 0.6), 0.6, 0.6), fill=(74, 74, 80))
        _words(im, (cx * s, (cy - way * 0.62) * s), c["text"][0], 1.25 * s, (196, 198, 200), 180 if turned else 0)
        _words(im, (cx * s, (cy + way * 0.86) * s), c["text"][1], 0.95 * s, (180, 182, 184), 180 if turned else 0)
        _words(im, ((cx - bw / 2 - 0.9) * s, (cy - bh / 2) * s), name, 0.8 * s, silk)

    chip(CHIP, False, "U1")
    chip(AMP, faults, "U2")

    for name, (x, y, text) in PARTS.items():
        for side in (-1, 1):
            d.rectangle(box(x + side * 0.8, y, 0.95, 1.0), fill=(166, 170, 174))
        _words(im, (x * s, (y + 1.25) * s), name, 0.75 * s, silk)
        if faults and name == "C3":
            continue
        d.rectangle(box(x, y, *BODY), fill=(206, 208, 210))
        d.rectangle(box(x, y, 1.0, BODY[1]), fill=(28, 28, 32) if text else (178, 140, 104))
        if text:
            _words(im, (x * s, y * s), text, (0.6 if len(text) < 4 else 0.42) * s, (232, 232, 232))

    hx, hy = HOLE["at"]
    d.ellipse(box(hx, hy, HOLE["ring"], HOLE["ring"]), fill=gold)
    d.ellipse(box(hx, hy, HOLE["size"], HOLE["size"]), fill=(12, 12, 14))

    for what, kind in ((TAG, zxingcpp.BarcodeFormat.DataMatrix), (QR, zxingcpp.BarcodeFormat.QRCode)):
        code, (cx, cy) = _symbol(what["text"], kind), what["at"]
        d.rectangle(box(cx, cy, what["size"] * 1.18, what["size"] * 1.18), fill=(240, 240, 236))
        px = round(what["size"] * s)
        im.paste(code.resize((px, px), Image.Resampling.NEAREST).convert("RGB"), (round(cx * s - px / 2), round(cy * s - px / 2)))

    if any(move) or zoom != 1.0:
        a = math.radians(-move[2])
        cx, cy, k = w * over / 2, h * over / 2, 1 / zoom
        dx, dy = cx + move[0] * s, cy + move[1] * s
        ca, sa = math.cos(a) * k, math.sin(a) * k
        im = im.transform(im.size, Image.Transform.AFFINE, (ca, -sa, cx - ca * dx + sa * dy, sa, ca, cy - sa * dx - ca * dy), Image.Resampling.BILINEAR, fillcolor=(24, 78, 52))
    return im.resize((w, h), Image.Resampling.BOX)


def _control(ident, name, kind, low, high, default, step=1, options=None):
    c = {"id": ident, "name": name, "kind": kind, "min": low, "max": high, "step": step, "default": default, "value": default, "held": False, "busy": False}
    if options:
        c["options"] = [{"value": v, "label": t} for v, t in options]
    return c


def microscope_controls() -> list[dict]:
    return [
        _control(K.BRIGHTNESS, "Brightness", "int", -64, 64, 0), _control(0x980901, "Contrast", "int", 0, 64, 32), _control(0x980902, "Saturation", "int", 0, 128, 64),
        _control(K.WB_AUTO, "White Balance, Automatic", "bool", 0, 1, 1), _control(K.GAIN, "Gain", "int", 0, 100, 10),
        _control(0x980918, "Power Line Frequency", "menu", 0, 2, 1, options=[(0, "Disabled"), (1, "50 Hz"), (2, "60 Hz")]),
        _control(K.WB, "White Balance Temperature", "int", 2800, 6500, 4600, 10),
        _control(K.EXPOSURE_AUTO, "Auto Exposure", "menu", 0, 3, 3, options=[(1, "Manual Mode"), (3, "Aperture Priority Mode")]),
        _control(K.EXPOSURE, "Exposure Time, Absolute", "int", 3, 2047, 250),
        _control(K.FOCUS, "Focus, Absolute", "int", 0, 250, BEST_FOCUS), _control(K.ZOOM, "Zoom, Absolute", "int", 100, 400, 100, 10),
        _control(K.TORCH, "Intensity, Torch Mode", "int", 0, 10, 8),
    ]


class FakeCamera:
    """What stays the same while a program opens and closes it: the plug, the controls and what is under it."""

    def __init__(self, ident: str, title: str, formats: list[dict], ctrls: list[dict], faults: bool = False, move=(0, 0, 0), noise: float = 4, still: bool = False) -> None:
        self.about = {"id": ident, "model": ident, "title": title, "path": f"demo:{ident}", "node": ident, "port": "", "why": "", "again": False}
        self.formats, self.controls = formats, ctrls
        self.faults, self.move, self.noise = faults, move, noise
        self.plugged, self.held_by, self.wrong = True, "", 0
        self.opened = 0
        self.still = still
        self.lock = threading.Lock()
        self.cache: dict[tuple, list[bytes]] = {}
        self.boards: dict[tuple, Image.Image] = {}

    def value(self, ident: int, default: int = 0) -> int:
        return next((c["value"] for c in self.controls if c["id"] == ident), default)

    def looks(self) -> tuple:
        """Everything that changes the picture."""
        auto = self.value(K.EXPOSURE_AUTO, 1) == 3
        light = 0.35 + self.value(K.TORCH, 8) / 8 * 0.65
        bright = light if auto else light * self.value(K.EXPOSURE, 250) / 250 * (1 + self.value(K.GAIN, 10) / 40) / 1.25
        if auto:
            bright = 0.55 + 0.45 * light       # the camera evens out most of it
        return (round(max(0.02, min(4.0, bright)), 3), abs(self.value(K.FOCUS, BEST_FOCUS) - BEST_FOCUS), self.value(K.ZOOM, 100), self.value(K.BRIGHTNESS), self.value(0x980901, 32),
                self.value(0x980902, 64), self.value(K.WB, 4600) if not self.value(K.WB_AUTO, 1) else 4600, self.faults, self.move)

    def picture(self, w: int, h: int, seed: int = 0) -> Image.Image:
        bright, off, zoom, up, contrast, colour, white, faults, move = self.looks()
        key = (w, h, zoom, faults, move)
        if key not in self.boards:
            self.boards = {key: board(w, h, faults, zoom / 100, move)}
        im = self.boards[key]
        if off:
            im = im.filter(ImageFilter.GaussianBlur(off * 0.09 * w / 1280))
        if abs(bright - 1) > 0.01:
            im = ImageEnhance.Brightness(im).enhance(bright)
        if contrast != 32:
            im = ImageEnhance.Contrast(im).enhance(contrast / 32)
        if colour != 64:
            im = ImageEnhance.Color(im).enhance(colour / 64)
        if up or white != 4600:
            warm = (white - 4600) / 1900 * 30
            im = Image.merge("RGB", [c.point(lambda v, a=a: v + a) for c, a in zip(im.split(), (up + warm, up, up - warm), strict=True)])
        if self.noise:
            # Noise from one frame moved about looks as new as noise made each time, at a tenth of the work.
            base = self.boards.setdefault(("noise", w, h), Image.effect_noise((w, h), self.noise).convert("RGB"))
            im = ImageChops.add(im, ImageChops.offset(base, (seed * 131) % w, (seed * 77) % h), 1, -128)
        return im

    def frame(self, form: str, w: int, h: int, n: int) -> bytes:
        """Frame n. Eight different ones are made for each setting, as they are asked for, then go round."""
        key = (form, w, h, self.looks())
        with self.lock:
            made = self.cache.get(key)
            if made is None:
                self.cache = {key: (made := [])}
            if len(made) < (1 if self.still else 8):
                im = self.picture(w, h, len(made))
                made.append(jpeg_without_tables(im) if form == "MJPG" else yuyv(im))
                return made[-1]
            return made[n % len(made)]


def jpeg_without_tables(im: Image.Image, quality: int = 82) -> bytes:
    """As many webcams send it: a JPEG that leaves out the Huffman tables everybody knows."""
    from .picture import segments
    out = io.BytesIO()
    im.save(out, "JPEG", quality=quality, subsampling=1)
    data = out.getvalue()
    keep, last = [data[:2]], 2
    for mark, at, _, end in segments(data):
        if mark != 0xC4:
            keep.append(data[at:end])
        last = end
    return b"".join(keep) + data[last:]


def yuyv(im: Image.Image) -> bytes:
    y, cb, cr = im.convert("YCbCr").split()
    w, h = im.size
    out = bytearray(w * h * 2)
    out[0::2] = y.point(lambda v: 16 + v * 219 / 255).tobytes()
    half = (w // 2, h)
    out[1::4] = cb.resize(half, Image.Resampling.BOX).point(lambda v: 128 + (v - 128) * 224 / 255).tobytes()
    out[3::4] = cr.resize(half, Image.Resampling.BOX).point(lambda v: 128 + (v - 128) * 224 / 255).tobytes()
    return bytes(out)


class FakeDevice:
    """Stands in for v4l2.Device: the same calls and the same faults."""

    def __init__(self, cam: FakeCamera) -> None:
        if not cam.plugged:
            raise OSError(errno.ENOENT, "gone")
        self.cam, self.on, self.mode, self.n, self.next = cam, False, None, 0, 0.0
        cam.opened += 1
        self.open = True

    def _here(self) -> None:
        if not self.cam.plugged:
            raise OSError(errno.ENODEV, "unplugged")

    def formats(self) -> list[dict]:
        self._here()
        return self.cam.formats

    def controls(self) -> list[dict]:
        self._here()
        out = []
        for c in self.cam.controls:
            boss = next((b for b in self.cam.controls if b["id"] == K.AUTO.get(c["id"])), None)
            out.append({**c, "held": bool(boss) and boss["value"] != K.MANUAL.get(boss["id"], 0)})
        return out

    def get(self, ident: int) -> int:
        return self.cam.value(ident)

    def set(self, ident: int, value: int) -> int:
        self._here()
        for c in self.controls():
            if c["id"] == ident:
                if c["held"]:
                    raise OSError(errno.EACCES, "the camera sets this by itself")     # what uvcvideo answers
                next(x for x in self.cam.controls if x["id"] == ident)["value"] = value
                return value
        raise OSError(errno.EINVAL, "no such control")

    def start(self, form: str, w: int, h: int, fps: float) -> dict:
        self._here()
        if self.cam.held_by:
            raise OSError(errno.EBUSY, "busy")
        if self.cam.wrong:
            raise OSError(self.cam.wrong, "wrong")
        got = next((f for f in self.cam.formats if (f["format"], f["w"], f["h"]) == (form, w, h)), self.cam.formats[0])
        rate = min(got["rates"], key=lambda r: abs(r - fps))
        self.mode, self.on, self.next = {"format": got["format"], "w": got["w"], "h": got["h"], "fps": rate, "line": 0}, True, time.monotonic()
        return dict(self.mode)

    def frame(self, timeout: float = 1.0) -> bytes | None:
        step = 1 / self.mode["fps"]
        now = time.monotonic()
        self.next = max(self.next + step, now - step)
        if self.next > now:
            time.sleep(min(self.next - now, timeout))
        self._here()
        self.n += 1
        return self.cam.frame(self.mode["format"], self.mode["w"], self.mode["h"], self.n)

    def stop(self) -> None:
        self.on = False

    def close(self) -> None:
        self.stop()
        if self.open:
            self.open = False
            self.cam.opened -= 1


class FakeFinder:
    def __init__(self, cams: list[FakeCamera]) -> None:
        self.cams = cams

    def find(self) -> list[dict]:
        return [dict(c.about) for c in self.cams if c.plugged]

    def open_device(self, camera: dict) -> FakeDevice:
        for c in self.cams:
            if c.about["id"] == camera["id"]:
                return FakeDevice(c)
        raise OSError(errno.ENOENT, "gone")


def cameras() -> list[FakeCamera]:
    """The demo's bench: the microscope looks at a board with two faults, the webcam at the same one, raw."""
    sizes = [(1280, 720, [30.0, 15.0]), (1920, 1080, [15.0]), (640, 480, [30.0, 15.0])]
    return [FakeCamera("demo-microscope", "Demo Microscope", [{"format": "MJPG", "w": w, "h": h, "rates": r} for w, h, r in sizes] + [{"format": "YUYV", "w": 640, "h": 480, "rates": [30.0]}],
                       microscope_controls(), faults=True, move=(0.35, -0.2, 0.8)),
            FakeCamera("demo-webcam", "Demo Webcam", [{"format": "YUYV", "w": 640, "h": 480, "rates": [30.0, 15.0]}, {"format": "YUYV", "w": 1280, "h": 720, "rates": [10.0]}],
                       [c for c in microscope_controls() if c["id"] in (K.BRIGHTNESS, K.WB_AUTO, K.WB, 0x980902)], faults=True)]
