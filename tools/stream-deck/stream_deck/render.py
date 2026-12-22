"""Key faces drawn with Pillow, for any key size. No hardware here.

A face has an icon, a name under it, and sometimes a smaller line. Colour says what kind of thing it is, and light says
how it is: what is on is lit in its colour, what is off is dark with a coloured icon, what does not answer is grey with
an amber dot. A held key fills from the left while it counts, and one whose tool takes its time shows a turning arc."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .icons import ASSETS, Icons

INTER = ASSETS / "inter-latin-600-normal.woff2"
OTHER = ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")     # letters that Inter's file here lacks

# The deck is its own screen, not a web page: these are its colours. For each kind: lit from top to bottom, and the icon while it is off.
TONES = {"neutral": ((92, 107, 134), (66, 78, 101), (170, 184, 208)), "heat": ((244, 98, 32), (200, 58, 10), (255, 138, 76)), "light": ((255, 214, 92), (240, 178, 40), (255, 207, 92)),
         "plug": ((22, 180, 140), (10, 135, 104), (62, 211, 170)), "danger": ((214, 52, 40), (160, 28, 20), (255, 120, 108)), "nav": ((62, 70, 84), (44, 50, 61), (196, 204, 216)),
         "tool": ((58, 116, 240), (32, 80, 200), (122, 166, 255)), "teal": ((18, 170, 190), (10, 124, 142), (74, 208, 226)), "violet": ((140, 98, 240), (102, 62, 200), (178, 150, 255)),
         "pink": ((232, 84, 150), (188, 48, 112), (255, 140, 188))}
STATES = ("on", "off", "action", "unknown", "up", "down", "open")
DARK_TOP, DARK = (38, 43, 54), (22, 25, 32)
WHITE, INK, MUTED, AMBER = (246, 247, 250), (30, 26, 12), (158, 166, 180), (244, 180, 26)
BUSY_FRAMES = 12


@dataclass(frozen=True)
class Look:
    """Everything a face is drawn from: equal looks need no redraw."""
    label: str = ""
    detail: str = ""
    icon: str = ""
    tone: str = "neutral"
    state: str = "action"
    hold: bool = False
    show: str = "both"                 # both, icon or label
    big: str = ""                      # words in the icon's place, such as the time
    version: str = ""                  # of the icon (icons.version)

    @property
    def blank(self) -> bool:
        return not (self.label or self.icon or self.big)


@lru_cache(maxsize=96)
def font(size: int, latin: bool = True):
    for path in (INTER, *OTHER) if latin else OTHER:
        if Path(path).exists():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size)


def face_font(text: str, size: int):
    return font(size, all(ord(c) < 0x100 or c in "\u2013\u2014\u2018\u2019\u201c\u201d\u2026\u20ac" for c in text))


def write(img: Image.Image, x: float, y: float, text: str, px: int, colour, middle: bool = False) -> None:
    """A line of text around x, its top at y (or its middle). Drawn four times as large and made small: at 10 pixels the
    letters would otherwise each be moved to a whole pixel, and the gaps between words close."""
    k = 4
    f = face_font(text, px * k)
    w, h = int(f.getlength(text)) + 2 * k, round(px * 1.4) * k
    mask = Image.new("L", (w + -w % k, h))
    ImageDraw.Draw(mask).text((mask.width / 2, h / 2), text, font=f, fill=255, anchor="mm")
    mask = mask.resize((mask.width // k, h // k), Image.LANCZOS)
    img.paste(colour, (round(x - mask.width / 2), round(y - (mask.height / 2 if middle else px * 0.2))), mask)


@lru_cache(maxsize=64)
def ground(size: int, top: tuple, bottom: tuple) -> Image.Image:
    strip = Image.new("RGB", (1, size))
    for y in range(size):
        f = y / max(1, size - 1)
        strip.putpixel((0, y), tuple(round(a + (b - a) * f) for a, b in zip(top, bottom)))
    return strip.resize((size, size))


def wrap(text: str, size: int, width: int, lines: int, least: int = 9) -> tuple[list[str], int]:
    """Text in at most `lines` lines that fit, at the largest size that does it. A word that is too long at the smallest is cut."""
    for px in range(size, least - 1, -1):
        f, out, now = face_font(text, px), [], ""
        for word in text.split():
            trial = f"{now} {word}".strip()
            if f.getlength(trial) <= width:
                now = trial
                continue
            if now:
                out.append(now)
            now = word
        out.append(now)
        if len(out) <= lines and all(f.getlength(x) <= width for x in out):
            return out, px
    f, words = face_font(text, least), text.split()
    out = [words[0]] if lines > 1 and len(words) > 1 else []
    out.append(" ".join(words[len(out):]))
    return [cut(x, f, width) for x in out[:lines]], least


def cut(text: str, f, width: int) -> str:
    if f.getlength(text) <= width:
        return text
    while text and f.getlength(text + "\u2026") > width:
        text = text[:-1]
    return text.rstrip() + "\u2026"


def face(look: Look, size: int, icons: Icons, fill: float = 0.0, note: str = "", busy: int = -1) -> Image.Image:
    """One key, size x size pixels. fill (0 to 1) shows a hold counting, note takes the small line's place, busy is a frame of the turning arc."""
    if look.blank and not note:
        return Image.new("RGB", (size, size), (0, 0, 0))
    top, bottom, tint = TONES.get(look.tone, TONES["neutral"])
    lit = look.state == "on" or look.tone == "danger" and look.state != "down"
    ink = INK if lit and look.tone == "light" else WHITE
    img = ground(size, top, bottom).copy() if lit and not fill else ground(size, DARK_TOP, DARK).copy()
    d = ImageDraw.Draw(img)
    if fill:
        w = int(size * min(fill, 1.0))
        img.paste(ground(size, top, bottom).crop((0, 0, w, size)), (0, 0))
    dead = look.state in ("down", "unknown")
    colour = ink if lit else MUTED if dead else tint
    pad, detail = max(4, size // 16), note or look.detail
    words = look.show != "icon" and bool(look.label)
    has_icon = bool(look.icon) and look.show != "label" and not look.big
    small_px = max(9, round(size * 0.135))
    room = size - 2 * pad

    if has_icon or look.big:
        lines, px = wrap(look.label, round(size * 0.165), room, 1 if detail else 2, max(9, round(size * 0.125))) if words else ([], 0)
        under = len(lines) * (px + 2) + (small_px + 2 if detail else 0)
        logo = look.icon.startswith(("tool:", "image:"))
        space = size - 2 * pad - under - (3 if under else 0)
        side = min(space, round(size * (0.62 if logo else 0.5)) if under else round(size * (0.82 if logo else 0.62)))
        y = pad + max(0, (size - 2 * pad - under - (3 if under else 0) - side) // 2)
        if look.big:
            put, bpx = wrap(look.big, round(size * 0.36), room, 1)
            write(img, size / 2, y + side / 2, put[0], bpx, ink if lit else WHITE, True)
        else:
            pic = icons.draw(look.icon, side, colour, 2.0 if size < 90 else 1.85)
            if pic is None and logo:
                pic = icons.draw("app-window", side, colour)
            if pic is not None:
                if dead and logo:
                    grey = pic.convert("LA").convert("RGBA")
                    grey.putalpha(pic.getchannel("A").point(lambda a: a * 45 // 100))
                    pic = grey
                img.paste(pic, ((size - side) // 2, y), pic)
        y = size - pad - under
    else:
        lines, px = wrap(look.label, round(size * 0.21), room, 2 if detail else 3, max(9, round(size * 0.125))) if look.label else ([], 0)
        y = (size - len(lines) * (px + 2) - (small_px + 3 if detail else 0)) // 2
    for line in lines:
        write(img, size / 2, y, line, px, MUTED if dead else ink)
        y += px + 2
    if detail:
        write(img, size / 2, y + 1, cut(detail, face_font(detail, small_px), room), small_px, AMBER if note else ink if lit else MUTED)
    if look.state == "open":                                    # the tool that is on the screen
        d.rectangle((0, size - max(3, size // 24), size, size), fill=tint)
    if look.state == "down":
        r = max(3, size // 18)
        d.ellipse((size - pad - 2 * r, pad, size - pad, pad + 2 * r), fill=AMBER)
    if busy >= 0:
        turning(img, size, busy)
    return img


def turning(img: Image.Image, size: int, frame: int) -> None:
    """A dim key with an arc on it, drawn large and made small so that it is round."""
    img.paste(Image.blend(img, Image.new("RGB", img.size, DARK), 0.62))
    k, r = 4, round(size * 0.24)
    big = Image.new("RGBA", (2 * r * k, 2 * r * k))
    w, start = max(3, size // 16) * k, frame % BUSY_FRAMES * 360 // BUSY_FRAMES
    ImageDraw.Draw(big).arc((w // 2, w // 2, 2 * r * k - w // 2, 2 * r * k - w // 2), start, start + 270, fill=(*WHITE, 255), width=w)
    arc = big.resize((2 * r, 2 * r), Image.LANCZOS)
    img.paste(arc, ((size - 2 * r) // 2, (size - 2 * r) // 2), arc)
