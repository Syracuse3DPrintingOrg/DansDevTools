"""Recordings: one file each, a page of facts in front and then pictures of one size, one after the other.

Every picture is stored with its time and its hottest and coldest point first, so the hottest moment of a night is found
by reading those and not the pictures. Temperatures are 16-bit steps of 0.02 C, as they go to the page."""

from __future__ import annotations

import json
import re
import shutil
import time
import uuid
from pathlib import Path

import numpy as np

from .record_errors import RecordError

HEAD = 4096
MOST_BYTES = 192 * 1024 * 1024       # one recording
MOST_ALL = 1024 * 1024 * 1024        # all of them
KEEP_FREE = 1024 * 1024 * 1024
STEP = 0.02
IDENT = re.compile(r"^[0-9a-f]{12}$")
EVERY = {"all": 0.0, "second": 1.0, "ten": 10.0}


def pack(picture: np.ndarray) -> np.ndarray:
    return np.clip(np.round(picture / STEP), -32767, 32767).astype("<i2")


def unpack(stored: np.ndarray) -> np.ndarray:
    return stored.astype(np.float32) * STEP


def kind(width: int, height: int) -> np.dtype:
    return np.dtype([("t", "<f8"), ("hot", "<i2"), ("cold", "<i2"), ("spare", "<i4"), ("picture", "<i2", (height, width))])


class Recorder:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.file, self.ident, self.facts, self.count = None, "", {}, 0
        self.every, self.last, self.why = 1.0, 0.0, ""

    @property
    def on(self) -> bool:
        return self.file is not None

    def begin(self, facts: dict, every: str) -> str:
        if self.on:
            raise RecordError("It is recording already.")
        if every not in EVERY:
            raise RecordError("Choose how many pictures to keep.")
        used = sum(p.stat().st_size for p in self.folder.glob("*.thr"))
        if used > MOST_ALL:
            raise RecordError("There is 1 GB of recordings here already. Delete some first.")
        if shutil.disk_usage(self.folder).free < KEEP_FREE + 16 * 1024 * 1024:
            raise RecordError("The device's storage is nearly full. Make room first.")
        self.ident, self.facts, self.count = uuid.uuid4().hex[:12], dict(facts), 0
        self.every, self.last, self.why = EVERY[every], 0.0, ""
        head = json.dumps({"v": 1, **facts}).encode()
        if len(head) > HEAD - 1:
            raise RecordError("The name is too long.")
        self.file = open(self.path(self.ident), "wb")
        self.file.write(head.ljust(HEAD, b"\0"))
        return self.ident

    def add(self, t: float, picture: np.ndarray) -> None:
        if not self.on or t - self.last < self.every - 0.02:
            return
        h, w = self.facts["height"], self.facts["width"]
        if picture.shape != (h, w):                     # the 256 x 192 points of a USB camera, four to one
            picture = picture.reshape(h, picture.shape[0] // h, w, picture.shape[1] // w).mean(axis=(1, 3)) if picture.shape[0] % h == 0 else None
            if picture is None:
                return
        stored, one = pack(picture), np.zeros(1, dtype=kind(w, h))
        one["t"], one["hot"], one["cold"], one["picture"] = t, stored.max(), stored.min(), stored
        try:
            self.file.write(one.tobytes())
            if self.count % 20 == 0:
                self.file.flush()
            if self.count % 500 == 499 and shutil.disk_usage(self.folder).free < KEEP_FREE // 2:
                self.end("The device's storage is nearly full.")
                return
        except OSError:
            self.end("The device's storage is full.")
            return
        self.last, self.count = t, self.count + 1
        if self.file.tell() > MOST_BYTES:
            self.end("It reached the most one recording may take.")

    def end(self, why: str = "") -> str:
        if not self.on:
            return ""
        try:
            self.file.close()
        except OSError:
            pass
        self.file, self.why, ident = None, why, self.ident
        if self.count == 0:
            self.path(ident).unlink(missing_ok=True)
            return ""
        return ident

    def view(self) -> dict:
        return {"on": self.on, "id": self.ident, "count": self.count, "start": self.facts.get("start", 0) if self.on else 0, "why": self.why}

    # What was recorded -----------------------------------------------------------------------

    def path(self, ident: str) -> Path:
        if not IDENT.match(ident):
            raise RecordError("There is no such recording.")
        return self.folder / f"{ident}.thr"

    def facts_of(self, ident: str) -> dict:
        path = self.path(ident)
        try:
            with open(path, "rb") as f:
                facts = json.loads(f.read(HEAD).rstrip(b"\0"))
            w, h = int(facts["width"]), int(facts["height"])
            if not (1 <= w <= 640 and 1 <= h <= 512):
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError):
            raise RecordError("That recording is not here any more, or it cannot be read.") from None
        facts["count"] = max(0, (path.stat().st_size - HEAD) // kind(w, h).itemsize)
        return facts

    def pictures(self, ident: str) -> tuple[dict, np.ndarray]:
        """The facts and the pictures, which stay in the file until they are looked at."""
        if self.on and ident == self.ident:
            self.file.flush()
        facts = self.facts_of(ident)
        if not facts["count"]:
            raise RecordError("Nothing was recorded.")
        return facts, np.memmap(self.path(ident), dtype=kind(facts["width"], facts["height"]), mode="r", offset=HEAD, shape=(facts["count"],))

    def listing(self) -> list[dict]:
        out = []
        for path in self.folder.glob("*.thr"):
            if IDENT.match(path.stem):
                try:
                    facts = self.facts_of(path.stem)
                except RecordError:
                    continue
                size = kind(facts["width"], facts["height"]).itemsize
                if facts["count"]:
                    with open(path, "rb") as f:
                        f.seek(HEAD + (facts["count"] - 1) * size)
                        facts["end"] = float(np.frombuffer(f.read(8), dtype="<f8")[0])
                out.append({"id": path.stem, **{k: facts.get(k) for k in ("name", "start", "end", "count", "width", "height", "sensor")},
                            "bytes": path.stat().st_size, "running": self.on and path.stem == self.ident})
        return sorted(out, key=lambda r: -(r["start"] or 0))[:300]

    def outline(self, ident: str, most: int = 900) -> dict:
        """The hottest and the coldest point over the whole of it, thinned to fit a chart, keeping the peaks."""
        facts, all_ = self.pictures(ident)
        n, every = len(all_), max(1, -(-len(all_) // most))
        edges = np.arange(0, n, every)
        hot, cold = np.asarray(all_["hot"]), np.asarray(all_["cold"])
        return {**facts, "id": ident, "t": [round(float(t), 2) for t in all_["t"][edges]],
                "hot": [round(float(v) * STEP, 2) for v in np.maximum.reduceat(hot, edges)],
                "cold": [round(float(v) * STEP, 2) for v in np.minimum.reduceat(cold, edges)],
                "hottest": int(hot.argmax()), "coldest": int(cold.argmin())}

    def one(self, ident: str, i: int) -> tuple[dict, float, np.ndarray]:
        facts, all_ = self.pictures(ident)
        row = all_[max(0, min(len(all_) - 1, i))]
        return facts, float(row["t"]), unpack(np.array(row["picture"]))

    def at(self, ident: str, t: float) -> int:
        _, all_ = self.pictures(ident)
        times = np.asarray(all_["t"])
        return int(min(len(times) - 1, max(0, int(np.searchsorted(times, t)))))

    def hottest_in(self, ident: str, box: dict) -> int:
        """The moment an area was at its hottest. Looks at a part of the file at a time."""
        from .marks import cells
        facts, all_ = self.pictures(ident)
        rows, cols = cells(box, (facts["height"], facts["width"]))
        best, where = -32768, 0
        for start in range(0, len(all_), 512):
            part = np.asarray(all_["picture"][start:start + 512, rows, cols]).reshape(-1, (rows.stop - rows.start) * (cols.stop - cols.start)).max(axis=1)
            i = int(part.argmax())
            if part[i] > best:
                best, where = int(part[i]), start + i
        return where

    def csv(self, ident: str):
        """time, hottest and coldest, a line for each picture."""
        _, all_ = self.pictures(ident)
        yield "time_utc,hottest_c,coldest_c\n"
        for start in range(0, len(all_), 2000):
            part = all_[start:start + 2000]
            yield "".join(f"{stamp(float(t))},{h * STEP:.2f},{c * STEP:.2f}\n" for t, h, c in zip(part["t"], part["hot"].astype(float), part["cold"].astype(float)))

    def rename(self, ident: str, name: str) -> None:
        facts = {k: v for k, v in self.facts_of(ident).items() if k != "count"}
        facts["name"] = name
        head = json.dumps(facts).encode()
        if len(head) > HEAD - 1:
            raise RecordError("The name is too long.")
        with open(self.path(ident), "r+b") as f:
            f.write(head.ljust(HEAD, b"\0"))

    def delete(self, ident: str) -> None:
        if self.on and ident == self.ident:
            raise RecordError("That one is still being recorded. Stop it first.")
        self.path(ident).unlink(missing_ok=True)


def stamp(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + f".{int(t % 1 * 1000):03d}Z"
