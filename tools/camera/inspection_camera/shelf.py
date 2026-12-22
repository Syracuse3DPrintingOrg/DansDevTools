"""What this device keeps: pictures, clips, scales, inspections and what was read. Records in SQLite, pictures as files.

A record is a small JSON document. Everything in it came from a page, so every
field is checked here on its way in.
"""

from __future__ import annotations

import json
import math
import re
import secrets
import shutil
import sqlite3
import threading
import time
from pathlib import Path

from . import picture

KEEP_FREE = 512 * 1024 * 1024
MOST = {"picture": 5000, "clip": 500, "scale": 200, "template": 100, "walk": 2000, "read": 1000}
ID = re.compile(r"^[a-z0-9]{8,24}$")
MARKS = {"distance": (2, 2), "circle": (3, 3), "angle": (3, 3), "area": (3, 40), "pitch": (2, 2)}
RESULTS = ("", "pass", "fail", "skip")


class ShelfError(ValueError):
    pass


def line(v, most: int = 80, default: str = "") -> str:
    """One line of text from a page."""
    if v is None:
        return default
    if not isinstance(v, str):
        raise ShelfError("That is not text.")
    return re.sub(r"[\x00-\x1f\x7f]+", " ", v).strip()[:most]


def area(v, most: int = 2000) -> str:
    if v is None:
        return ""
    if not isinstance(v, str):
        raise ShelfError("That is not text.")
    return re.sub(r"[\x00-\x09\x0b-\x1f\x7f]+", " ", v.replace("\r\n", "\n")).strip()[:most]


def number(v, low: float, high: float, what: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not low <= v <= high:
        raise ShelfError(f"{what} is out of range.")
    return float(v)


def tags(v) -> list[str]:
    if v is None:
        return []
    if not isinstance(v, list):
        raise ShelfError("Tags are a list of words.")
    out = []
    for t in v[:12]:
        t = line(t, 30)
        if t and t.lower() not in [x.lower() for x in out]:
            out.append(t)
    return out


def marks(v) -> list[dict]:
    """The measurements drawn on a picture: what kind, and points in the picture's own pixels."""
    if v is None:
        return []
    if not isinstance(v, list) or len(v) > 60:
        raise ShelfError("A picture takes at most 60 measurements.")
    out = []
    for m in v:
        if not isinstance(m, dict) or m.get("kind") not in MARKS or not isinstance(m.get("pts"), list):
            raise ShelfError("That is not a measurement.")
        low, high = MARKS[m["kind"]]
        if not low <= len(m["pts"]) <= high:
            raise ShelfError("That measurement has the wrong number of points.")
        pts = []
        for p in m["pts"]:
            if not isinstance(p, list) or not 2 <= len(p) <= 3:
                raise ShelfError("That is not a point.")
            pts.append([round(number(x, -20000, 20000, "A point"), 2) for x in p[:2]] + [round(number(p[2], 0.01, 100, "A point"), 3) if len(p) == 3 else 1.0])
        out.append({"kind": m["kind"], "pts": pts, "name": line(m.get("name"), 40), "says": line(m.get("says"), 80), **({"n": int(number(m.get("n"), 2, 500, "The number of pins"))} if m["kind"] == "pitch" else {})})
    return out


def scale_used(v) -> dict | None:
    """The scale a picture was measured with, copied into it: the picture stays right when the scale is changed later."""
    if v is None:
        return None
    if not isinstance(v, dict):
        raise ShelfError("That is not a calibration.")
    return {"name": line(v.get("name"), 60), "ppmm": number(v.get("ppmm"), 0.01, 100000, "The calibration"), "rel": number(v.get("rel", 0), 0, 1, "The calibration's uncertainty")}


class Shelf:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        for sub in ("pictures", "clips"):
            (folder / sub).mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(folder / "camera.db", check_same_thread=False, isolation_level=None, timeout=10)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS docs (kind TEXT NOT NULL, id TEXT NOT NULL, at REAL NOT NULL, body TEXT NOT NULL, PRIMARY KEY (kind, id))")
        self.db.execute("CREATE INDEX IF NOT EXISTS docs_at ON docs(kind, at)")
        self.rev = 0

    def close(self) -> None:
        with self.lock:
            self.db.close()

    def next_name(self, word: str) -> str:
        """Picture 14: a number that is not used twice, also after some were deleted."""
        with self.lock:
            row = self.db.execute("SELECT body FROM docs WHERE kind = 'count' AND id = ?", (word,)).fetchone()
            n = int(row[0]) + 1 if row else 1
            self.db.execute("INSERT OR REPLACE INTO docs VALUES ('count', ?, ?, ?)", (word, time.time(), str(n)))
        return f"{word} {n}"

    # Records --------------------------------------------------------------------------

    def put(self, kind: str, doc: dict) -> dict:
        with self.lock:
            fresh = "id" not in doc
            doc = {"id": secrets.token_hex(6), "at": round(time.time(), 3), **doc}
            if fresh and self.count(kind) >= MOST[kind]:
                raise ShelfError(f"This device keeps at most {MOST[kind]} of these. Delete some first.")
            self.db.execute("INSERT OR REPLACE INTO docs VALUES (?, ?, ?, ?)", (kind, doc["id"], doc["at"], json.dumps(doc)))
            self.rev += 1
            return doc

    def get(self, kind: str, ident) -> dict:
        if not isinstance(ident, str) or not ID.match(ident):
            raise ShelfError("There is nothing by that number.")
        with self.lock:
            row = self.db.execute("SELECT body FROM docs WHERE kind = ? AND id = ?", (kind, ident)).fetchone()
        if not row:
            raise ShelfError({"picture": "That picture is not here any more.", "clip": "That clip is not here any more.", "walk": "That inspection is not here any more.",
                              "scale": "That calibration is not here any more.", "template": "That checklist is not here any more."}.get(kind, "That is not here any more."))
        return json.loads(row[0])

    def all(self, kind: str, most: int = 5000) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT body FROM docs WHERE kind = ? ORDER BY at DESC LIMIT ?", (kind, most)).fetchall()
        return [json.loads(r[0]) for r in rows]

    def count(self, kind: str) -> int:
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM docs WHERE kind = ?", (kind,)).fetchone()[0]

    def drop(self, kind: str, idents) -> int:
        if not isinstance(idents, list) or len(idents) > 5000 or not all(isinstance(i, str) and ID.match(i) for i in idents):
            raise ShelfError("Choose what to delete.")
        n = 0
        with self.lock:
            if kind == "picture" and set(idents) & {p.get("picture") for w in self.all("walk") for p in w["places"]}:
                raise ShelfError("One of these pictures belongs to an inspection. Delete the inspection first.")
            for ident in idents:
                n += self.db.execute("DELETE FROM docs WHERE kind = ? AND id = ?", (kind, ident)).rowcount
                if kind == "picture":
                    for p in (self.path(ident), self.path(ident, "drawn"), self.path(ident, "thumb")):
                        p.unlink(missing_ok=True)
                elif kind == "clip":
                    (self.folder / "clips" / f"{ident}.avi").unlink(missing_ok=True)
            self.rev += 1
        return n

    # Pictures -------------------------------------------------------------------------

    def path(self, ident: str, what: str = "") -> Path:
        if not ID.match(ident) or what not in ("", "drawn", "thumb"):
            raise ShelfError("There is no such picture.")
        return self.folder / "pictures" / (f"{ident}.{what}.jpg" if what else f"{ident}.jpg")

    def room(self, need: int = 0) -> None:
        if shutil.disk_usage(self.folder).free < KEEP_FREE + need:
            raise ShelfError("The device's storage is nearly full. Delete some pictures or clips first.")

    def _write(self, path: Path, data: bytes) -> None:
        tmp = path.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(path)

    def add_picture(self, data: bytes, about: dict) -> dict:
        try:
            im = picture.opened(data)
        except picture.NotAPicture as err:
            raise ShelfError(str(err)) from None
        self.room(len(data))
        doc = {"name": line(about.get("name"), 80) or self.next_name("Picture"), "notes": area(about.get("notes")), "tags": tags(about.get("tags")), "w": im.width, "h": im.height,
               "bytes": len(data), "camera": line(about.get("camera"), 60), "scale": scale_used(about.get("scale")), "marks": marks(about.get("marks")), "drawn": False}
        doc = self.put("picture", doc)
        self._write(self.path(doc["id"]), data)
        self._write(self.path(doc["id"], "thumb"), picture.thumbnail(im))
        return doc

    def draw(self, ident: str, data: bytes) -> dict:
        """The same picture with its measurements drawn in, made by the page."""
        doc = self.get("picture", ident)
        try:
            im = picture.opened(data)
        except picture.NotAPicture as err:
            raise ShelfError(str(err)) from None
        self.room(len(data))
        self._write(self.path(ident, "drawn"), data)
        self._write(self.path(ident, "thumb"), picture.thumbnail(im))
        return self.put("picture", {**doc, "drawn": True, "drawn_at": round(time.time(), 3)})

    def edit_picture(self, ident: str, body: dict) -> dict:
        doc = self.get("picture", ident)
        if "name" in body:
            doc["name"] = line(body["name"], 80) or doc["name"]
        if "notes" in body:
            doc["notes"] = area(body["notes"])
        if "tags" in body:
            doc["tags"] = tags(body["tags"])
        if "camera" in body:
            doc["camera"] = line(body["camera"], 60)
        if "scale" in body:
            doc["scale"] = scale_used(body["scale"])
        if "marks" in body:
            doc["marks"] = marks(body["marks"])
            if not doc["marks"] and doc["drawn"]:
                doc["drawn"] = False
                self.path(ident, "drawn").unlink(missing_ok=True)
                self._write(self.path(ident, "thumb"), picture.thumbnail(picture.opened(self.path(ident).read_bytes())))
        return self.put("picture", doc)

    def best(self, ident: str) -> bytes:
        """The picture as it goes into a report: with its measurements when it has some."""
        for what in ("drawn", ""):
            try:
                return self.path(ident, what).read_bytes()
            except OSError:
                continue
        raise ShelfError("That picture is not here any more.")

    # Scales ---------------------------------------------------------------------------

    def add_scale(self, body: dict) -> dict:
        px, mm = number(body.get("px"), 5, 20000, "The distance on the picture"), number(body.get("mm"), 0.001, 10000, "The real length")
        doc = {"name": line(body.get("name"), 60) or time.strftime("Calibration %Y-%m-%d"), "model": line(body.get("model"), 80), "camera": line(body.get("camera"), 60), "how": line(body.get("how"), 80),
               "w": int(number(body.get("w"), 16, 20000, "The picture's width")), "h": int(number(body.get("h"), 16, 20000, "The picture's height")),
               "zoom": None if body.get("zoom") is None else int(number(body["zoom"], -100000, 100000, "The camera's zoom")),
               "px": round(px, 2), "mm": mm, "ppmm": px / mm, "rel": number(body.get("rel", 0.01), 0, 1, "The uncertainty")}
        if isinstance(body.get("id"), str):       # measured again under the same name
            doc = {**self.get("scale", body["id"]), **doc, "id": body["id"], "at": round(time.time(), 3)}
        return self.put("scale", doc)

    # Checklists and inspections -----------------------------------------------------------

    def places(self, v) -> list[dict]:
        if not isinstance(v, list) or not 1 <= len(v) <= 60:
            raise ShelfError("A checklist has 1 to 60 places.")
        out = []
        for p in v:
            if not isinstance(p, dict) or not line(p.get("name"), 60):
                raise ShelfError("Every place needs a name.")
            out.append({"name": line(p["name"], 60), "look": line(p.get("look"), 200), "good": p["good"] if isinstance(p.get("good"), str) and ID.match(p["good"]) else ""})
        return out

    def save_template(self, body: dict) -> dict:
        name = line(body.get("name"), 60)
        if not name:
            raise ShelfError("Give the checklist a name.")
        doc = {"name": name, "places": self.places(body.get("places"))}
        if body.get("id"):
            doc = {**self.get("template", body["id"]), **doc}
        return self.put("template", doc)

    def start_walk(self, body: dict) -> dict:
        t = self.get("template", body.get("template"))
        return self.put("walk", {"checklist": t["name"], "template": t["id"], "name": line(body.get("name"), 80) or self.next_name("Board"), "who": line(body.get("who"), 60), "notes": "", "done": None,
                                 "places": [{**p, "result": "", "note": "", "picture": "", "at": None} for p in t["places"]]})

    def edit_walk(self, ident: str, body: dict) -> dict:
        with self.lock:
            doc = self.get("walk", ident)
            for key, most in (("name", 80), ("who", 60)):
                if key in body:
                    doc[key] = line(body[key], most) or doc[key]
            if "notes" in body:
                doc["notes"] = area(body["notes"])
            if "place" in body:
                n = int(number(body["place"], 0, len(doc["places"]) - 1, "The place"))
                p = doc["places"][n]
                if "result" in body:
                    if body["result"] not in RESULTS:
                        raise ShelfError("A place passes, fails or is skipped.")
                    p["result"], p["at"] = body["result"], round(time.time(), 3)
                if "note" in body:
                    p["note"] = line(body["note"], 300)
                if "picture" in body:
                    old, p["picture"] = p["picture"], self.get("picture", body["picture"])["id"] if body["picture"] else ""
                    if old and old != p["picture"]:
                        self.put("walk", doc)
                        self.drop("picture", [old])
                doc["done"] = round(time.time(), 3) if all(x["result"] for x in doc["places"]) else None
            return self.put("walk", doc)

    def drop_walk(self, ident: str) -> None:
        doc = self.get("walk", ident)
        self.drop("walk", [ident])
        used = {p.get("good") for t in self.all("template") for p in t["places"]}
        self.drop("picture", [p["picture"] for p in doc["places"] if p["picture"] and p["picture"] not in used])

    @staticmethod
    def verdict(walk: dict) -> dict:
        """How an inspection stands, in words."""
        failed = [p["name"] for p in walk["places"] if p["result"] == "fail"]
        left = sum(1 for p in walk["places"] if not p["result"])
        skipped = sum(1 for p in walk["places"] if p["result"] == "skip")
        n = len(walk["places"])
        if failed:
            says = f"{len(failed)} of {n} failed: {', '.join(failed[:4])}" + (" and more" if len(failed) > 4 else "")
            return {"tone": "bad", "word": "Failed", "says": says}
        if left:
            return {"tone": "", "word": "Not Finished", "says": f"{n - left} of {n} places looked at"}
        return {"tone": "ok" if skipped < n else "", "word": "Passed" if skipped < n else "Skipped", "says": f"{n - skipped} of {n} places passed" + (f", {skipped} skipped" if skipped else "")}


class Settings:
    """Small things to remember, in one JSON file: the camera last used, and each model's mode and controls."""

    def __init__(self, path: Path) -> None:
        self.path, self.lock = path, threading.Lock()
        try:
            data = json.loads(path.read_text())
            self.data = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            self.data = {}

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1))
        tmp.replace(self.path)

    def get(self, key: str, default=None):
        with self.lock:
            return self.data.get(key, default)

    def put(self, key: str, value) -> None:
        with self.lock:
            if self.data.get(key) != value:
                self.data[key] = value
                self._save()

    def model(self, model: str) -> dict:
        with self.lock:
            return dict(self.data.get("models", {}).get(model, {}))

    def put_model(self, model: str, key: str, value) -> None:
        with self.lock:
            m = self.data.setdefault("models", {}).setdefault(model, {})
            if m.get(key) != value:
                m[key] = value
                self._save()

    def forget_model(self, model: str, start: str) -> None:
        with self.lock:
            m = self.data.get("models", {}).get(model, {})
            for k in [k for k in m if k.startswith(start)]:
                del m[k]
            self._save()
