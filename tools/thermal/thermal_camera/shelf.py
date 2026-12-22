"""Pictures that were kept: the temperatures themselves, and beside them how they were looked at.

<id>.json has the name, the notes, the marks, the colours and what the sensor was set to. <id>.bin has the picture in
16-bit steps of 0.02 C. <id>.photo is the ordinary photo whose outlines were laid over it, when there was one. What
leaves the device (a PNG with the scale, a CSV, a report) is drawn from these when it is asked for."""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path

import numpy as np

from .record import pack, stamp, unpack
from .record_errors import ShelfError

IDENT = re.compile(r"^[0-9a-f]{12}$")
MOST = 400
KEPT = ("name", "note", "marks", "palette", "lo", "hi", "emissivity", "surface", "reflected", "ambient", "sensor", "t", "why", "align", "spots", "says", "distance", "private", "source", "band")


class Shelf:
    def __init__(self, folder: Path) -> None:
        self.folder, self.lock = folder, threading.RLock()
        folder.mkdir(parents=True, exist_ok=True)
        self.facts: dict[str, dict] = {}
        self.gone: dict[str, tuple[dict, bytes, bytes | None]] = {}       # the last ones deleted, for Undo
        for path in folder.glob("*.json"):
            if IDENT.match(path.stem) and (folder / f"{path.stem}.bin").is_file():
                try:
                    self.facts[path.stem] = json.loads(path.read_text())
                except (OSError, ValueError):
                    continue

    def _write(self, ident: str) -> None:
        tmp = self.folder / f"{ident}.part"
        tmp.write_text(json.dumps(self.facts[ident]))
        tmp.replace(self.folder / f"{ident}.json")

    def add(self, picture: np.ndarray, facts: dict, photo: bytes | None = None) -> str:
        with self.lock:
            if len(self.facts) >= MOST:
                raise ShelfError(f"{MOST} pictures are kept here already. Delete some first.")
            ident = uuid.uuid4().hex[:12]
            stored = pack(picture)
            (self.folder / f"{ident}.bin").write_bytes(stored.tobytes())
            if photo:
                (self.folder / f"{ident}.photo").write_bytes(photo)
            at = np.unravel_index(int(stored.argmax()), stored.shape)
            self.facts[ident] = {**{k: facts.get(k) for k in KEPT}, "width": picture.shape[1], "height": picture.shape[0], "saved": time.time(),
                                 "hot": round(float(stored.max()) * 0.02, 2), "cold": round(float(stored.min()) * 0.02, 2),
                                 "mid": round(float(np.median(stored)) * 0.02, 2), "at": [int(at[1]), int(at[0])], "photo": bool(photo)}
            self._write(ident)
            return ident

    def get(self, ident: str) -> dict:
        if not IDENT.match(ident) or ident not in self.facts:
            raise ShelfError("That picture is not here any more.")
        return self.facts[ident]

    def picture(self, ident: str) -> np.ndarray:
        f = self.get(ident)
        try:
            return unpack(np.fromfile(self.folder / f"{ident}.bin", dtype="<i2").reshape(f["height"], f["width"]))
        except (OSError, ValueError):
            raise ShelfError("That picture cannot be read.") from None

    def photo(self, ident: str) -> bytes | None:
        self.get(ident)
        try:
            return (self.folder / f"{ident}.photo").read_bytes()
        except OSError:
            return None

    def same(self, source: str) -> str:
        """The picture that was brought in from this one before, or ""."""
        with self.lock:
            return next((i for i, f in self.facts.items() if source and f.get("source") == source), "")

    def mark(self, ident: str, body: dict) -> dict:
        """Put a mark on a kept picture, change one or take it away, and measure them all."""
        from .marks_rules import MarkError, change, make
        with self.lock:
            marks, what = list(self.get(ident).get("marks") or []), body.get("do")
            at = next((i for i, m in enumerate(marks) if m["id"] == body.get("id")), None)
            if what == "add":
                marks.append(make(body, marks))
            elif at is None:
                raise MarkError("That mark is not there any more.")
            elif what == "change":
                marks[at] = change(marks[at], {k: body[k] for k in ("name", "x", "y", "x2", "y2") if k in body})
            elif what == "remove":
                del marks[at]
            else:
                raise MarkError("Choose what to do with the mark.")
            return self.change(ident, {"marks": remeasure(marks, self.picture(ident))})

    def listing(self) -> list[dict]:
        with self.lock:
            keep = ("name", "note", "says", "t", "hot", "cold", "mid", "width", "height", "palette", "lo", "hi", "sensor", "why")
            return sorted(({"id": i, **{k: f.get(k) for k in keep}} for i, f in self.facts.items()), key=lambda f: -(f["t"] or 0))

    def change(self, ident: str, changes: dict) -> dict:
        with self.lock:
            self.get(ident).update(changes)
            self._write(ident)
            return self.facts[ident]

    def delete(self, ident: str) -> None:
        with self.lock:
            facts = self.get(ident)
            self.gone[ident] = (facts, (self.folder / f"{ident}.bin").read_bytes(), self.photo(ident))
            while len(self.gone) > 10:
                self.gone.pop(next(iter(self.gone)))
            del self.facts[ident]
            for end in ("json", "bin", "photo"):
                (self.folder / f"{ident}.{end}").unlink(missing_ok=True)

    def restore(self, ident: str) -> None:
        with self.lock:
            if ident not in self.gone:
                raise ShelfError("It cannot be brought back any more.")
            facts, stored, photo = self.gone.pop(ident)
            (self.folder / f"{ident}.bin").write_bytes(stored)
            if photo:
                (self.folder / f"{ident}.photo").write_bytes(photo)
            self.facts[ident] = facts
            self._write(ident)

    def csv(self, ident: str) -> str:
        """The temperatures as a grid, with what is known about them on the lines above, each starting with #."""
        f, picture = self.get(ident), self.picture(ident)
        lines = [f"# {plain(f['name'])}", f"# taken {stamp(f['t'])}", f"# sensor {plain(f.get('sensor'))}",
                 f"# emissivity {f.get('emissivity')}, surroundings {f.get('reflected')} C", "# degrees C, first row is the top, first column the left"]
        if f.get("note"):
            lines.append(f"# {plain(f['note'])}")
        return "\n".join(lines) + "\n" + "\n".join(",".join(f"{v:.2f}" for v in row) for row in picture) + "\n"


def remeasure(marks: list[dict], picture) -> list[dict]:
    from .marks import measure
    out = []
    for m in marks:
        got = measure(m, picture)
        out.append({**m, **{k: round(got[k], 2) for k in ("v", "max", "min", "avg") if k in got}})
    return out


def plain(text) -> str:
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(text or ""))[:400]


def compare(a: np.ndarray, b: np.ndarray, unit: str = "C") -> tuple[np.ndarray, dict]:
    """b less a, and what changed most, in words. Only pictures of one size can be compared point by point."""
    from . import words
    if a.shape != b.shape:
        raise ShelfError("These two were taken with different cameras, so their points do not match.")
    change = b - a
    r, c = np.unravel_index(int(np.abs(change).argmax()), change.shape)
    most, typical = float(change[r, c]), float(np.median(change))
    if abs(most) < 1.5:
        says = "The two pictures are the same to within 1.5 degrees." if unit == "C" else "The two pictures are the same to within 3 degrees."
    else:
        says = f"The biggest change is {words.diff(most, unit)} \u00b0{unit} {'warmer' if most > 0 else 'colder'}, at the cross."
        if abs(typical) >= 1:
            says += f" The picture as a whole is {words.diff(typical, unit)} {'warmer' if typical > 0 else 'colder'}."
    return change, {"says": says, "x": round((c + 0.5) / a.shape[1], 4), "y": round((r + 0.5) / a.shape[0], 4), "most": round(most, 2), "typical": round(typical, 2),
                    "span": round(max(1.0, abs(most) * 0.8), 2)}
