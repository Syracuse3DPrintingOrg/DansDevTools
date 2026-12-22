"""The pictures on the keys: Lucide's line icons, the tools' own logos, and pictures somebody sent.

An icon is named by a short text: "flame" is a line icon, "tool:workbench" a tool's logo, "image:<id>" a picture of the
person's own. The editor and the deck both get it from here, drawn by the same code."""

from __future__ import annotations

import hashlib
import io
import json
import re
import threading
from collections import OrderedDict
from pathlib import Path

from PIL import Image

ASSETS = Path(__file__).parent / "assets"
LINE = re.compile(r"^[a-z][a-z0-9-]{0,50}$")
TOOL = re.compile(r"^tool:[a-z][a-z0-9-]{1,40}$")
IMAGE = re.compile(r"^image:[0-9a-f]{12}$")
OUTSIDE = re.compile(r"<(image|feImage|use)\b[^>]*href\s*=\s*[\"'](?!#)|<!ENTITY|@import|url\(\s*[\"']?(?!#)[a-z/.]", re.I)
MOST_IMAGE_BYTES, MOST_IMAGE_POINTS, MOST_IMAGES = 8 * 1024 * 1024, 24_000_000, 300
IMAGE_SIZE = 192

# Names that tools use for what they switch, in Lucide's.
ALSO = {"iron": "soldering-iron", "hot-air": "wind", "desolder": "pipette", "heater": "heater", "light": "lightbulb", "lamp": "lamp-desk", "overhead": "lamp-ceiling", "strip": "rows-3",
        "supply": "plug-zap", "cleaner": "waves", "scene": "sparkles", "kill": "octagon-x"}
BY_TONE = {"heat": "flame", "light": "lightbulb", "plug": "plug", "danger": "octagon-x", "nav": "circle-chevron-right", "tool": "app-window", "neutral": "circle-dot"}


# What Lucide has no drawing of, in its manner: 24 x 24, lines 2 wide.
OURS = {"soldering-iron": ['<path d="m3 21 5.5-5.5"/> <path d="m8 12.5 3.500 3.500 9-9a2.470 2.470 0 0 0-3.500-3.500z"/> <path d="m14 6.500 3.500 3.500"/> <path d="M4 14c-1.500-1.500 1.500-2.500 0-4s1.500-2.500 0-4"/>',
                           "solder iron soldering station tip heat electronics bench tool"]}


class IconError(ValueError):
    pass


class Icons:
    def __init__(self, folder: Path | None = None, logo=None) -> None:
        """folder: where the person's pictures are kept. logo(name) gives a tool's SVG, or None."""
        kept = json.loads((ASSETS / "icons.json").read_text())
        self.lines: dict[str, list[str]] = kept["icons"] | OURS
        self.also: dict[str, str] = kept["also"]         # other names of the same drawings
        self.other = {name: other.replace("-", " ") for other, name in sorted(self.also.items(), key=lambda x: -len(x[0]))}     # the shortest of them
        self.folder, self.logo = folder, logo or (lambda name: None)
        self.lock, self.made = threading.Lock(), OrderedDict()
        self.logos: dict[str, tuple[str, bytes]] = {}
        self.tried: dict[str, int] = {}

    # Names -----------------------------------------------------------------------------------

    def known(self, name) -> bool:
        if not isinstance(name, str):
            return False
        if LINE.match(name):
            return name in self.lines or name in self.also
        return bool(TOOL.match(name)) or bool(IMAGE.match(name) and self.folder and (self.folder / f"{name[6:]}.png").is_file())

    def pick(self, name, tone: str = "neutral") -> str:
        """The icon for what a tool said: a name of ours, one that tools use, or one that suits the key's kind."""
        if isinstance(name, str):
            name = ALSO.get(name, name)
            name = self.also.get(name, name)
            if LINE.match(name) and name in self.lines:
                return name
        return BY_TONE.get(tone, "circle-dot")

    def find(self, text: str, most: int = 120) -> list[str]:
        """Icons by name first, then by the words that describe them."""
        text = text.lower()
        words = [w for w in re.split(r"[^a-z0-9]+", text) if w][:6]
        if not words:
            return []
        out = []
        for name, (_, tags) in self.lines.items():
            parts, score = name.split("-"), 0
            for w in words:
                if w in parts:
                    score += 0 if parts[0] == w else 1
                elif any(p.startswith(w) for p in parts):
                    score += 2
                elif f" {w}" in f" {tags}":
                    score += 3 if f" {w} " in f" {tags} " else 4
                else:
                    break
            else:
                out.append((0 if " ".join(words) in (name.replace("-", " "), self.other.get(name)) else score + 1, len(parts), name))
        return [name for _, _, name in sorted(out)[:most]]

    # Pictures of the person's own ----------------------------------------------------------------

    def keep(self, data: bytes, used: set[str] = frozenset()) -> str:
        """Keep a picture, cut to nothing but made small. used: the ones on some key, which stay when room is needed."""
        if len(data) > MOST_IMAGE_BYTES:
            raise IconError("That picture is over 8 MB. Use a smaller one.")
        try:
            with Image.open(io.BytesIO(data)) as im:
                if im.format not in ("PNG", "JPEG", "WEBP", "GIF", "BMP"):
                    raise IconError("Use a PNG, JPEG or WebP picture.")
                if im.width * im.height > MOST_IMAGE_POINTS:
                    raise IconError("That picture has too many points. Make it smaller first.")
                im.draft("RGB", (IMAGE_SIZE * 2, IMAGE_SIZE * 2))
                im = im.convert("RGBA")
        except IconError:
            raise
        except Exception:                         # Pillow has many ways to say that this is no picture
            raise IconError("That is not a picture this tool can read.") from None
        im.thumbnail((IMAGE_SIZE, IMAGE_SIZE), Image.LANCZOS)
        out = Image.new("RGBA", (IMAGE_SIZE, IMAGE_SIZE))
        out.paste(im, ((IMAGE_SIZE - im.width) // 2, (IMAGE_SIZE - im.height) // 2))
        buffer = io.BytesIO()
        out.save(buffer, "PNG")
        ident = hashlib.sha256(buffer.getvalue()).hexdigest()[:12]
        self.folder.mkdir(parents=True, exist_ok=True)
        old = sorted(self.folder.glob("*.png"), key=lambda p: p.stat().st_mtime)
        for path in [p for p in old if f"image:{p.stem}" not in used][:max(0, len(old) - MOST_IMAGES + 1)]:
            path.unlink(missing_ok=True)
        tmp = self.folder / f"{ident}.part"
        tmp.write_bytes(buffer.getvalue())
        tmp.replace(self.folder / f"{ident}.png")
        return f"image:{ident}"

    def images(self) -> list[str]:
        if not self.folder or not self.folder.is_dir():
            return []
        return [f"image:{p.stem}" for p in sorted(self.folder.glob("*.png"), key=lambda p: -p.stat().st_mtime) if IMAGE.match(f"image:{p.stem}")]

    # Drawing -----------------------------------------------------------------------------------------

    def version(self, name: str) -> str:
        """Changes when what the name stands for does: a tool's new logo is drawn anew."""
        if TOOL.match(name or ""):
            got = self._logo(name[5:])
            return got[0] if got else "none"
        return ""

    def load_logos(self, tools: list[str], anew: bool = False) -> bool:
        """Read the tools' logos. Takes requests, so it is called away from the deck; a logo that does not come is tried
        again a few times. True when there is a new one."""
        if anew:
            self.tried = {}
        found = False
        for name in tools:
            if (name in self.logos and not anew) or self.tried.get(name, 0) >= 5:
                continue
            self.tried[name] = self.tried.get(name, 0) + 1
            svg = self.logo(name)
            if svg:
                got = (hashlib.sha256(svg).hexdigest()[:8], svg)
                found = found or self.logos.get(name) != got
                self.logos[name] = got
        return found

    def _logo(self, tool: str) -> tuple[str, bytes] | None:
        return self.logos.get(tool)

    def draw(self, name: str, size: int, colour: tuple[int, int, int], weight: float = 2.0) -> Image.Image | None:
        """The icon as size x size RGBA. A line icon takes the colour; a logo and a picture have their own. None when there is none."""
        key = (name, self.version(name), size, colour, weight)
        with self.lock:
            if key in self.made:
                self.made.move_to_end(key)
                return self.made[key]
        im = self._draw(name, size, colour, weight)
        with self.lock:
            self.made[key] = im
            while len(self.made) > 400:
                self.made.popitem(last=False)
        return im

    def _draw(self, name: str, size: int, colour, weight: float) -> Image.Image | None:
        try:
            if IMAGE.match(name):
                with Image.open(self.folder / f"{name[6:]}.png") as im:
                    return im.convert("RGBA").resize((size, size), Image.LANCZOS)
            if TOOL.match(name):
                got = self._logo(name[5:])
                return raster(got[1].decode("utf-8", "replace"), size) if got else None
            name = self.also.get(name, name)
            if name in self.lines:
                return raster(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#{colour[0]:02x}{colour[1]:02x}{colour[2]:02x}" stroke-width="{weight}" '
                              f'stroke-linecap="round" stroke-linejoin="round">{self.lines[name][0]}</svg>', size)
        except Exception:                          # a logo that cannot be drawn leaves the key with its words
            return None
        return None


def raster(svg: str, size: int) -> Image.Image:
    import resvg_py
    if OUTSIDE.search(svg):                        # a drawing may point at parts of itself, not at files
        raise ValueError("a drawing that needs other files")
    png = bytes(resvg_py.svg_to_bytes(svg_string=svg, width=size, height=size, skip_system_fonts=True))
    with Image.open(io.BytesIO(png)) as im:
        im = im.convert("RGBA")
    if im.size != (size, size):                    # one that is not square is put in the middle
        im.thumbnail((size, size), Image.LANCZOS)
        out = Image.new("RGBA", (size, size))
        out.paste(im, ((size - im.width) // 2, (size - im.height) // 2))
        return out
    return im
