"""Clips and time lapses: the camera's JPEG frames one after another in an AVI file (Motion JPEG).

No encoder is needed, every frame can be taken out again as it was, and VLC,
Windows and video editors play it. A recording that a power cut ended is put in
order at the next start.
"""

from __future__ import annotations

import struct
import threading
import time
from pathlib import Path

from . import picture

MOST_BYTES = 60 * 1024 * 1024        # the device's Files take 64 MB at most
MOST_FRAMES = 4000
CLIP_SECONDS, CLIP_RATE = 60, 15
HEAD = 224                           # where the frames begin


def header(w: int, h: int, rate: float, count: int, movi: int, biggest: int) -> bytes:
    """Everything before the first frame. `movi` is how many bytes the frames take with their own small headers."""
    us = round(1_000_000 / rate)
    avih = struct.pack("<14I", us, round(biggest * rate), 0, 0x10, count, 0, 1, biggest, w, h, 0, 0, 0, 0)
    strh = struct.pack("<4s4sIHHIIIIIIIIhhhh", b"vids", b"MJPG", 0, 0, 0, 0, us, 1_000_000, 0, count, biggest, 0xFFFFFFFF, 0, 0, 0, w, h)
    strf = struct.pack("<IiiHH4sIiiII", 40, w, h, 1, 24, b"MJPG", w * h * 3, 0, 0, 0, 0)

    def chunk(name: bytes, body: bytes) -> bytes:
        return name + struct.pack("<I", len(body)) + body

    def group(kind: bytes, body: bytes) -> bytes:
        return chunk(b"LIST", kind + body)
    lists = group(b"hdrl", chunk(b"avih", avih) + group(b"strl", chunk(b"strh", strh) + chunk(b"strf", strf)))
    index = 8 + 16 * count
    riff = 4 + len(lists) + 12 + movi + index
    out = b"RIFF" + struct.pack("<I", riff) + b"AVI " + lists + b"LIST" + struct.pack("<I", 4 + movi) + b"movi"
    assert len(out) == HEAD
    return out


class Writer:
    def __init__(self, path: Path, w: int, h: int) -> None:
        self.path, self.w, self.h = path, w, h
        self.file = open(path, "wb")
        self.file.write(header(w, h, 10, 0, 0, 0))
        self.index: list[tuple[int, int]] = []       # from the word "movi", as old players want it
        self.size = 0
        self.biggest = 0

    def add(self, jpeg: bytes) -> bool:
        """False when the file is as long as it may get."""
        if self.size + len(jpeg) + 64 > MOST_BYTES or len(self.index) >= MOST_FRAMES:
            return False
        self.file.write(b"00dc" + struct.pack("<I", len(jpeg)) + jpeg + (b"\0" if len(jpeg) & 1 else b""))
        self.file.flush()
        self.index.append((4 + self.size, len(jpeg)))
        self.size += 8 + len(jpeg) + (len(jpeg) & 1)
        self.biggest = max(self.biggest, len(jpeg))
        return True

    def close(self, rate: float) -> int:
        """Write the index and the true header. Answers the file's size."""
        self.file.write(b"idx1" + struct.pack("<I", 16 * len(self.index)))
        for at, size in self.index:
            self.file.write(struct.pack("<4sIII", b"00dc", 0x10, at, size))
        self.file.seek(0)
        self.file.write(header(self.w, self.h, max(0.5, min(60.0, rate)), len(self.index), self.size, self.biggest))
        self.file.close()
        return self.path.stat().st_size


def frames(path: Path) -> list[tuple[int, int]]:
    """(offset, size) of every whole frame, by walking the chunks. It works on a file that was never finished."""
    out, end = [], path.stat().st_size
    with open(path, "rb") as f:
        at = HEAD
        while at + 8 <= end and len(out) < MOST_FRAMES:
            f.seek(at)
            name, size = struct.unpack("<4sI", f.read(8))
            if name != b"00dc" or at + 8 + size > end:
                break
            out.append((at + 8, size))
            at += 8 + size + (size & 1)
    return out


def one(path: Path, n: int, index: list[tuple[int, int]]) -> bytes:
    at, size = index[n]
    with open(path, "rb") as f:
        f.seek(at)
        return f.read(size)


def recover(folder: Path, shelf) -> int:
    """Finish what a power cut or a restart left unfinished, and keep it."""
    n = 0
    for part in folder.glob("*.part"):
        found = frames(part) if part.stat().st_size > HEAD else []
        info = picture.whole(one(part, 0, found)) if found else None
        if info:
            w = Writer(folder / "mending.tmp", info[1], info[2])
            for k in range(len(found)):
                w.add(one(part, k, found))
            size = w.close(10)
            doc = shelf.put("clip", {"name": time.strftime("Recording found again %Y-%m-%d"), "kind": "lapse", "w": info[1], "h": info[2], "fps": 10, "count": len(found), "bytes": size, "every": 0, "notes": "The device stopped while this was being recorded."})
            (folder / "mending.tmp").replace(folder / f"{doc['id']}.avi")
            n += 1
        part.unlink(missing_ok=True)
    return n


class Recording(threading.Thread):
    """A clip (as fast as 15 a second) or a time lapse (one picture every so many seconds), in the background."""

    def __init__(self, hub, shelf, kind: str, name: str, every: float = 0.0, count: int = 0, settle: float = 2.0) -> None:
        super().__init__(name=f"camera-{kind}", daemon=True)
        self.hub, self.shelf, self.kind, self.title = hub, shelf, kind, name
        self.every, self.count, self.settle = every, count, settle
        self.taken, self.bytes, self.began, self.next = 0, 0, time.time(), time.time()
        self.over = threading.Event()
        self.ended = ""                 # why it ended, when nobody stopped it
        self.doc: dict | None = None
        self.path = shelf.folder / "clips" / f"{kind}-{int(self.began * 1000)}.part"

    def longest(self) -> int:
        """How many seconds a clip can get: a minute, or as long as its pictures fit in the file."""
        gone = time.time() - self.began
        return CLIP_SECONDS if self.kind != "clip" or gone < 1.5 or not self.bytes else max(1, min(CLIP_SECONDS, int(MOST_BYTES / (self.bytes / gone))))

    def view(self) -> dict:
        return {"kind": self.kind, "name": self.title, "taken": self.taken, "of": self.count, "every": self.every, "bytes": self.bytes, "began": self.began, "next": self.next,
                "seconds": round(time.time() - self.began, 1), "most": self.longest() if self.kind == "clip" else 0, "waiting": self.kind == "lapse" and self.hub.state == "waiting"}

    def stop(self) -> None:
        self.over.set()

    def run(self) -> None:
        writer, first, last, looking = None, 0.0, 0.0, False
        # Between pictures far apart the camera is let go of, so its light and its chip stay cool.
        keep = self.kind == "clip" or self.every <= 20
        try:
            if keep:
                self.hub.join()
                looking = True
            seq = 0
            begin = time.monotonic()
            while not self.over.is_set():
                if self.kind == "lapse":
                    due = begin + self.taken * self.every
                    late = time.monotonic() - due - self.every / 2
                    if self.taken and late > 0:       # the camera was away: go on from now, not in a burst to catch up
                        begin += late
                        due += late
                    if not keep and not looking:
                        if self.over.wait(max(0.0, due - self.settle - time.monotonic())):
                            break
                        self.hub.join()
                        looking = True
                    self.next = time.time() + max(0.0, due - time.monotonic())
                    if self.over.wait(max(0.0, due - time.monotonic())):
                        break
                    got = self.hub.next_frame(self.hub.seq, 5.0)
                    if got is None:
                        begin += 1.0        # no camera just now: the plan moves on, and nothing is made up
                        continue
                    jpeg, w, h = picture.shrunk(got.jpeg, 1280, 78) if got.w > 1280 else (got.jpeg, got.w, got.h)
                else:
                    got = self.hub.next_frame(seq, 3.0)
                    if got is None:
                        self.ended = "The camera stopped."
                        break
                    seq = got.seq
                    if last and got.at - last < 0.92 / CLIP_RATE:
                        continue
                    jpeg, w, h = got.jpeg, got.w, got.h
                if writer is None:
                    writer, first = Writer(self.path, w, h), got.at
                elif (w, h) != (writer.w, writer.h):
                    self.ended = "The picture's size was changed."
                    break
                if not writer.add(jpeg):
                    self.ended = "It reached 60 MB, the most that fits in the device's Files."
                    break
                last = got.at
                if not self.taken:
                    begin = time.monotonic()          # a camera takes a moment to come on: the clock starts with a picture
                self.taken, self.bytes = len(writer.index), writer.size
                if self.kind == "lapse":
                    if self.count and self.taken >= self.count:
                        break
                    self.next = time.time() + begin + self.taken * self.every - time.monotonic()
                    if not keep:
                        self.hub.leave()
                        looking = False
                    self.shelf.room()
                elif last - first >= CLIP_SECONDS:
                    self.ended = "A clip is one minute at most."
                    break
        except Exception as err:                # a full disk most of all: keep what there is
            self.ended = str(err) if isinstance(err, ValueError) else "It could not be written to the device's storage."
        finally:
            if looking:
                self.hub.leave()
            if writer and writer.index:
                n = len(writer.index)
                rate = (n - 1) / (last - first) if self.kind == "clip" and n > 1 and last > first else 10.0
                size = writer.close(rate)
                self.doc = self.shelf.put("clip", {"name": self.title, "kind": self.kind, "w": writer.w, "h": writer.h, "fps": round(rate, 2), "count": n, "bytes": size, "every": self.every, "notes": ""})
                self.path.replace(self.shelf.folder / "clips" / f"{self.doc['id']}.avi")
            else:
                if writer:
                    writer.file.close()
                self.path.unlink(missing_ok=True)
