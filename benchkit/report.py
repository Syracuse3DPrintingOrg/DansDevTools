"""A report: a title, some notes, and pictures with what was said about each, as one PDF or one web page.

The PDF is written here, by hand. The pictures go in as the JPEG files they
are, and the text uses Helvetica, which every reader has and which knows the
Western European letters. The web page takes any letter there is.
"""

from __future__ import annotations

import base64
import html
import re
import time
import zlib

PAPER = {"letter": (612.0, 792.0), "a4": (595.28, 841.89)}
MARGIN = 48.0
TALL = 250.0                     # the most a picture takes of a page's height, so that two go on one
# Widths of Helvetica and Helvetica-Bold for the characters 32 to 126, in thousandths of the type size (Adobe's own figures).
_PLAIN = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, *[556] * 10, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667,
          556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
          556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]
_BOLD = [278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278, *[556] * 10, 333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722,
         611, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556, 333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611,
         611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584]
WORDS = {"\u2126": "ohm", "\u03a9": "ohm", "\u03bc": "\u00b5", "\u2192": "to", "\u2264": "at most", "\u2265": "at least", "\u2212": "-", "\u2300": "\u00d8", "\u2009": " ", "\u202f": " "}
TONES = {"ok": (0.10, 0.45, 0.22), "bad": (0.72, 0.11, 0.11), "": (0.35, 0.37, 0.40)}


def known(text: str) -> str:
    """Text in the letters the PDF's type has; what it lacks is a question mark, never a wrong letter."""
    return "".join(WORDS.get(c, c) for c in text).encode("cp1252", "replace").decode("cp1252")


def width(text: str, size: float, bold: bool = False) -> float:
    table = _BOLD if bold else _PLAIN
    return sum(table[ord(c) - 32] if 32 <= ord(c) <= 126 else 600 for c in text) * size / 1000


def wrap(text: str, size: float, room: float, bold: bool = False) -> list[str]:
    out = []
    for para in known(text).split("\n"):
        now = ""
        for word in para.split(" "):
            while width(word, size, bold) > room:            # one long word: a part number, a web address
                n = len(word)
                while n > 1 and width(word[:n], size, bold) > room:
                    n -= 1
                if now:
                    out.append(now)
                    now = ""
                out.append(word[:n])
                word = word[n:]
            add = f"{now} {word}" if now else word
            if width(add, size, bold) > room:
                out.append(now)
                now = word
            else:
                now = add
        out.append(now)
    return out


class PDF:
    def __init__(self, paper: str, title: str, maker: str = "DDT") -> None:
        self.w, self.h = PAPER[paper]
        self.objects: list[bytes] = []
        self.pages: list[tuple[list[bytes], dict[str, int]]] = []
        self.title, self.maker = title, maker
        self.root, self.tree, self.info = self._add(b""), self._add(b""), self._add(b"")
        self.fonts = [self._add(b"<< /Type /Font /Subtype /Type1 /BaseFont /" + n + b" /Encoding /WinAnsiEncoding >>") for n in (b"Helvetica", b"Helvetica-Bold")]
        self.y = 0.0
        self.page()

    def _add(self, body: bytes) -> int:
        self.objects.append(body)
        return len(self.objects)

    @staticmethod
    def _text(text: str) -> bytes:
        return re.sub(rb"([\\()])", rb"\\\1", text.encode("cp1252", "replace"))

    @property
    def room(self) -> float:
        return self.w - 2 * MARGIN

    def page(self) -> None:
        self.pages.append(([], {}))
        self.y = self.h - MARGIN

    def need(self, height: float) -> None:
        if self.y - height < MARGIN + 14 and self.pages[-1][0]:
            self.page()

    def say(self, text: str, size: float = 10, bold: bool = False, colour=(0.1, 0.1, 0.12), gap: float = 0.0, x: float = 0.0) -> None:
        for one in wrap(text, size, self.room - x, bold):
            self.need(size * 1.35)
            self.y -= size * 1.35
            self.put(one, MARGIN + x, self.y + size * 0.3, size, bold, colour)
        self.y -= gap

    def put(self, text: str, x: float, y: float, size: float, bold: bool = False, colour=(0.1, 0.1, 0.12)) -> None:
        self.pages[-1][0].append(b"BT %.3f %.3f %.3f rg /F%d %.1f Tf %.2f %.2f Td (%s) Tj ET" % (*colour, 2 if bold else 1, size, x, y, self._text(known(text))))

    def rule(self, gap: float = 8) -> None:
        self.y -= gap
        self.pages[-1][0].append(b"0.8 0.82 0.84 RG 0.7 w %.2f %.2f m %.2f %.2f l S" % (MARGIN, self.y, self.w - MARGIN, self.y))
        self.y -= gap

    def image(self, jpeg: bytes, w: int, h: int, grey: bool, most: float) -> None:
        k = min(self.room / w, most / h)
        iw, ih = w * k, h * k
        self.need(ih + 6)
        ident = self._add(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /%s /BitsPerComponent 8 /Filter /DCTDecode /Length %d >>\nstream\n" % (
            w, h, b"DeviceGray" if grey else b"DeviceRGB", len(jpeg)) + jpeg + b"\nendstream")
        name = f"I{ident}"
        self.pages[-1][1][name] = ident
        self.y -= ih + 4
        self.pages[-1][0].append(b"q %.2f 0 0 %.2f %.2f %.2f cm /%s Do Q" % (iw, ih, MARGIN, self.y, name.encode()))
        self.y -= 4

    def done(self) -> bytes:
        kids = []
        for n, (ops, images) in enumerate(self.pages):
            foot = known(f"{self.title}   {n + 1} of {len(self.pages)}")
            ops = [*ops, b"BT 0.45 0.47 0.5 rg /F1 8 Tf %.2f %.2f Td (%s) Tj ET" % (MARGIN, MARGIN - 18, self._text(foot))]
            packed = zlib.compress(b"\n".join(ops))
            stream = self._add(b"<< /Filter /FlateDecode /Length %d >>\nstream\n" % len(packed) + packed + b"\nendstream")
            res = b"/Font << /F1 %d 0 R /F2 %d 0 R >>" % tuple(self.fonts)
            if images:
                res += b" /XObject << " + b" ".join(b"/%s %d 0 R" % (k.encode(), v) for k, v in images.items()) + b" >>"
            kids.append(self._add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.2f %.2f] /Resources << %s >> /Contents %d 0 R >>" % (self.tree, self.w, self.h, res, stream)))
        self.objects[self.tree - 1] = b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(kids), b" ".join(b"%d 0 R" % k for k in kids))
        self.objects[self.root - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % self.tree
        self.objects[self.info - 1] = b"<< /Title (%s) /Producer (%s) /CreationDate (D:%s) >>" % (self._text(known(self.title)), self._text(known(self.maker)), time.strftime("%Y%m%d%H%M%S").encode())
        out, places = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), []
        for n, body in enumerate(self.objects, 1):
            places.append(len(out))
            out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
        at = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(places) + 1) + b"".join(b"%010d 00000 n \n" % p for p in places)
        out += b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(places) + 1, self.root, self.info, at)
        return bytes(out)


def pdf(doc: dict, paper: str = "letter", maker: str = "DDT") -> bytes:
    """doc: {title, lines, notes, verdict: {tone, word, says} or None, items: [{name, tone, word, lines, notes, jpeg, w, h, grey}]}"""
    p = PDF(paper, doc["title"], maker)
    p.say(doc["title"], 20, True, gap=4)
    for one in doc["lines"]:
        p.say(one, 10, colour=(0.35, 0.37, 0.4))
    if doc.get("verdict"):
        v = doc["verdict"]
        p.y -= 6
        p.say(v["word"], 16, True, TONES.get(v["tone"], TONES[""]))
        p.say(v["says"], 11)
    if doc.get("notes"):
        p.y -= 6
        p.say(doc["notes"], 10.5)
    for item in doc["items"]:
        lines = item.get("lines", [])
        text = 30 + 14 * len(lines) + (14 * len(wrap(item["notes"], 10, p.room)) if item.get("notes") else 0)
        tall = min(TALL, p.room * item["h"] / item["w"]) if item.get("jpeg") else 0.0
        p.need(min(text + tall + 24, p.h - 2 * MARGIN - 20))        # a picture stays with what is said about it
        p.rule()
        p.say(item["name"], 13, True)
        if item.get("word"):
            p.put(item["word"], p.w - MARGIN - width(known(item["word"]), 13, True), p.y + 13 * 0.3, 13, True, TONES.get(item.get("tone", ""), TONES[""]))
        for one in lines:
            p.say(one, 10, colour=(0.3, 0.32, 0.35))
        if item.get("notes"):
            p.say(item["notes"], 10)
        if item.get("jpeg"):
            p.y -= 4
            p.image(item["jpeg"], item["w"], item["h"], item.get("grey", False), TALL)
    return p.done()


def page(doc: dict) -> bytes:
    e = html.escape
    out = [f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"><title>{e(doc['title'])}</title><style>"
           "body{font:16px/1.45 system-ui,sans-serif;max-width:60em;margin:2em auto;padding:0 1em;color:#1b1d20}h1{margin:0 0 .2em}h2{margin:0;font-size:1.2em}"
           "section{border-top:1px solid #ccd0d4;padding:1em 0;break-inside:avoid}img{max-width:100%;height:auto;display:block;margin-top:.6em}.s{color:#555a60}.v{font-weight:700;font-size:1.3em;margin:.6em 0 0}"
           ".ok{color:#1a7338}.bad{color:#b81c1c}header p{margin:.1em 0}h2 span{float:right}p{white-space:pre-wrap}</style></head><body><header>",
           f"<h1>{e(doc['title'])}</h1>", *(f"<p class=\"s\">{e(x)}</p>" for x in doc["lines"])]
    if doc.get("verdict"):
        v = doc["verdict"]
        out.append(f"<p class=\"v {e(v['tone'])}\">{e(v['word'])}</p><p>{e(v['says'])}</p>")
    if doc.get("notes"):
        out.append(f"<p>{e(doc['notes'])}</p>")
    out.append("</header>")
    for item in doc["items"]:
        word = f"<span class=\"{e(item.get('tone', ''))}\">{e(item['word'])}</span>" if item.get("word") else ""
        out.append(f"<section><h2>{word}{e(item['name'])}</h2>" + "".join(f"<div class=\"s\">{e(x)}</div>" for x in item.get("lines", [])))
        if item.get("notes"):
            out.append(f"<p>{e(item['notes'])}</p>")
        if item.get("jpeg"):
            out.append(f"<img alt=\"{e(item['name'])}\" width=\"{int(item['w'])}\" height=\"{int(item['h'])}\" src=\"data:image/jpeg;base64,{base64.b64encode(item['jpeg']).decode()}\">")
        out.append("</section>")
    out.append("</body></html>")
    return "".join(out).encode()
