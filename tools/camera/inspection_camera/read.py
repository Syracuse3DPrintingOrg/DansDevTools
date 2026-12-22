"""Codes and printed text in a picture. zxing-cpp reads the codes; the Debian program tesseract, when installed, the text."""

from __future__ import annotations

import csv
import io
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor

import zxingcpp
from PIL import Image

from . import labels, picture

# A stripe of dust or a comb of pins can pass for these short codes, which have little or no check of their own.
WEAK = {"ITF", "Codabar", "Code 39", "EAN-8", "UPC-E", "DX Film Edge", "Telepen", "Pharmazentralnummer"}
SURE = 45            # the reader's confidence, of 100, below which a word is shown as a guess
WELL = 75            # above this on the whole, it is not turned round to try again
CLEARED = 70         # the most a reading gets after the edges were wiped: a letter that touched them is gone, and the rest reads well
SMALL = 60_000       # pixels of a box in which the edges can be wiped quickly
MOST_SIDE = 2000


def codes(data: bytes) -> dict:
    """{"codes": [...], "reel": label or None}. Each code has its four corners in the picture's own pixels."""
    im = picture.grey(data)
    out = []
    for b in zxingcpp.read_barcodes(im)[:40]:
        name = str(b.symbology)
        plain = b.bytes.decode("utf-8", "replace") if b.bytes else b.text
        if not plain.strip() or (name in WEAK and len(plain) < 5):
            continue
        p = b.position
        out.append({"format": name, "at": [[c.x, c.y] for c in (p.top_left, p.top_right, p.bottom_right, p.bottom_left)],
                    **labels.explain(plain, name, b.text)})
    return {"codes": out, "reel": labels.reel(out), "w": im.width, "h": im.height}


def qr_svg(text: str) -> str:
    """A QR code to show on the screen, with the white margin a phone needs."""
    im = Image.fromarray(zxingcpp.create_barcode(text, zxingcpp.BarcodeFormat.QRCode).to_image(scale=1, add_quiet_zones=False)).convert("L")
    w, h, px = im.width, im.height, im.load()
    dots = "".join(f"M{x + 4} {y + 4}h1v1h-1z" for y in range(h) for x in range(w) if px[x, y] < 128)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w + 8} {h + 8}" shape-rendering="crispEdges">'
            f'<rect width="{w + 8}" height="{h + 8}" fill="#fff"/><path d="{dots}" fill="#000"/></svg>')


# Text ---------------------------------------------------------------------------------


class NoReader(RuntimeError):
    pass


def reader() -> str:
    return shutil.which("tesseract") or ""


def _words(tsv: str) -> list[dict]:
    rows = csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE)
    if "conf" not in (rows.fieldnames or []):
        raise NoReader("The text reader answered with something else than text.")
    out = []
    for r in rows:
        try:
            sure = float(r["conf"])
            line = (int(r["block_num"]), int(r["par_num"]), int(r["line_num"]))
        except (TypeError, ValueError):
            continue
        word = (r.get("text") or "").strip()
        if sure >= 0 and any(c.isalnum() for c in word):
            out.append({"line": line, "text": word[:80], "sure": round(sure)})
    return out[:200]


def _run(program: str, pgm: bytes, timeout: float) -> list[dict]:
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "OMP_THREAD_LIMIT": "1", "LC_ALL": "C.UTF-8"}
    if os.environ.get("TESSDATA_PREFIX"):
        env["TESSDATA_PREFIX"] = os.environ["TESSDATA_PREFIX"]
    try:
        r = subprocess.run([program, "stdin", "stdout", "-l", "eng", "--oem", "1", "--psm", "6", "--dpi", "300", "tsv"],
                           input=pgm, capture_output=True, timeout=timeout, env=env, check=False)
    except subprocess.TimeoutExpired:
        raise NoReader("Reading the text took too long. Draw a smaller box around it.") from None
    except OSError:
        raise NoReader("The text reader could not be started.") from None
    if r.returncode:
        raise NoReader("The text reader stopped with a fault. Try again with a sharper picture.")
    return _words(r.stdout.decode("utf-8", "replace"))


def _worth(words: list[dict]) -> float:
    return sum(w["sure"] * len(w["text"]) for w in words if w["sure"] >= SURE)


def _well(words: list[dict]) -> bool:
    return bool(words) and _worth(words) / sum(len(w["text"]) for w in words) >= WELL


def text(data: bytes, box: tuple[float, float, float, float] | None = None, turn: int = 0, program: str = "", timeout: float = 12.0) -> dict:
    """The words in a box of the picture. Chips lie any way round, so the other three ways are tried when the first
    makes little sense. {"lines": [{"text", "sure", "marking"}], "turn": degrees}"""
    program = program or reader()
    if not program:
        raise NoReader("Reading text needs the program Tesseract, which is not on this device. Install this tool again from the DDT console and it is added.")
    im = picture.grey(data)
    if box:
        x, y, w, h = box
        area = (max(0, int(x)), max(0, int(y)), min(im.width, round(x + w)), min(im.height, round(y + h)))
        if area[2] - area[0] < 8 or area[3] - area[1] < 8:
            raise NoReader("That box is too small to read. Draw it around the whole text.")
        im = im.crop(area)
    if max(im.size) > MOST_SIDE:
        im.thumbnail((MOST_SIDE, MOST_SIDE))
    ways = (False, True) if im.width * im.height <= SMALL else (False,)

    def one(job: tuple[int, bool]) -> tuple[int, bool, list[dict]]:
        words = _run(program, picture.for_text(im, *job), timeout)
        if job[1]:
            words = [{**w, "sure": min(CLEARED, w["sure"])} for w in words]
        return *job, words

    # Three at a time: the fourth core of a small computer goes on with the picture.
    with ThreadPoolExecutor(3) as pool:
        found = list(pool.map(one, [(turn % 360, c) for c in ways]))
        if not _well(found[0][2]) and not (len(found) > 1 and _worth(found[1][2]) >= CLEARED * sum(len(w["text"]) for w in found[1][2]) > 0):
            found += pool.map(one, [((turn + add) % 360, c) for add in (180, 90, 270) for c in ways])
    best = max(found, key=lambda f: (_worth(f[2]), not f[1]))
    lines: dict[tuple, list[dict]] = {}
    for w in best[2]:
        lines.setdefault(w["line"], []).append(w)
    out, guesses = [], []
    for words in lines.values():
        # Between the words of a chip stand pins, dots and lines that read as letters nobody is sure of.
        sure = [w for w in words if w["sure"] >= SURE]
        if sure and (len(sure) == len(words) or sum(len(w["text"]) for w in sure) > 1):
            said = " ".join(w["text"] for w in sure)
            out.append({"text": said, "sure": min(w["sure"] for w in sure), "marking": labels.marking(said)})
        elif max(w["sure"] for w in words) >= 20:
            guesses.append({"text": " ".join(w["text"] for w in words), "sure": min(w["sure"] for w in words), "marking": ""})
    return {"lines": (out or guesses)[:20], "turn": best[0], "guess": not out}
