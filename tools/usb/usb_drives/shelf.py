"""The images kept on this device, and downloads onto it. A download counts once its checksum was right."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from .lists import AGENT
from .root import imaging
from .root.engine import MIB, Trouble, aligned

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ ()+-]{0,159}$")
KEEP_FREE = 512 * MIB
log = logging.getLogger("usb")


class ShelfError(ValueError):
    pass


class Stopped(Exception):
    pass


def clean(name: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._ ()+-]+", "-", str(name).replace("\\", "/").rsplit("/", 1)[-1]).strip(" .-")[-150:].lstrip(" .-")
    if not NAME.match(name) or not imaging.kind(name):
        raise ShelfError("That is not an image. Images end in .img, .iso, .img.xz, .img.gz, .img.zst or .zip.")
    return name


class Download:
    def __init__(self, item: dict, name: str) -> None:
        self.id, self.item, self.name = uuid.uuid4().hex[:12], item, name
        self.state, self.says, self.phase = "running", "", "Downloading"
        self.done, self.total = 0, item.get("packed") or 0
        self.started, self.ended = time.time(), 0.0
        self.recent: list[tuple[float, int]] = [(time.monotonic(), 0)]
        self.cancel, self.over = threading.Event(), threading.Event()
        self.then: dict | None = None       # what to write it to once it is here

    def moved(self, n: int) -> None:
        self.done += n
        now = time.monotonic()
        if now - self.recent[-1][0] > 0.5:
            self.recent = [*self.recent[-20:], (now, self.done)]

    def step(self, phase: str, total: int) -> None:
        self.phase, self.done, self.total, self.recent = phase, 0, total, [(time.monotonic(), 0)]

    def view(self) -> dict:
        a, b = self.recent[0], self.recent[-1]
        rate = (b[1] - a[1]) / (b[0] - a[0]) if b[0] > a[0] and self.state == "running" else None
        return {"id": self.id, "kind": "download", "name": self.item["name"], "file": self.name, "state": self.state, "says": self.says, "phase": self.phase, "done": self.done, "total": self.total,
                "pct": round(100 * self.done / self.total, 1) if self.total else None, "rate": rate, "left": (self.total - self.done) / rate if rate and self.total else None, "started": self.started, "ended": self.ended,
                "then": {"drive": self.then["drive"]} if self.then else None}


class Shelf:
    def __init__(self, folder: Path, store, opener=None) -> None:
        self.folder, self.store = folder, store
        folder.mkdir(parents=True, exist_ok=True)
        self.open = opener or self._open
        self.now: Download | None = None
        self.lock = threading.Lock()
        for p in folder.glob("*.part"):         # left by a download or a backup that was cut off
            p.unlink(missing_ok=True)

    # What is here ------------------------------------------------------------------------------------

    def items(self) -> list[dict]:
        about, out = self.store.get("images", {}), []
        for p in self.folder.iterdir():
            if p.is_symlink() or not p.is_file() or not NAME.match(p.name) or not imaging.kind(p.name):
                continue
            st = p.stat()
            a = about.get(p.name) or {}
            out.append({"name": p.name, "title": a.get("title") or p.name, "packed": st.st_size, "size": a.get("size"), "time": st.st_mtime, "init": a.get("init", ""), "checked": bool(a.get("checked")), "from": a.get("from", "")})
        return sorted(out, key=lambda r: -r["time"])

    def free(self) -> int:
        return max(0, shutil.disk_usage(self.folder).free - KEEP_FREE)

    def path(self, name: str) -> Path:
        p = self.folder / name
        if not NAME.match(name) or p.is_symlink() or not p.is_file():
            raise ShelfError("That image is not here any more.")
        return p

    def delete(self, name: str) -> None:
        self.path(name).unlink()
        about = self.store.get("images", {})
        about.pop(name, None)
        self.store.set("images", about)

    def note(self, name: str, **more) -> None:
        about = self.store.get("images", {})
        about[name] = {**about.get(name, {}), **more}
        self.store.set("images", {k: v for k, v in about.items() if (self.folder / k).exists()})

    # Downloads ------------------------------------------------------------------------------------------

    @staticmethod
    def _open(url: str, start: int = 0):
        headers = {"User-Agent": AGENT, "Accept-Encoding": "identity", **({"Range": f"bytes={start}-"} if start else {})}
        return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30)

    def fetch(self, item: dict, then: dict | None = None, after=lambda d: None) -> Download:
        with self.lock:
            if self.now and self.now.state == "running":
                raise ShelfError("Another download is going on. Wait until it is done, or stop it.")
            name = clean(urllib.parse.unquote(urllib.parse.urlsplit(item["url"]).path))
            if (self.folder / name).exists():
                raise ShelfError("That image is on this device already.")
            need = item.get("packed") or 0
            if need > self.free():
                raise ShelfError(f"It takes {need / 1e9:.1f} GB and there is {self.free() / 1e9:.1f} GB of room for images on this device. Delete some that are kept here first.")
            d = self.now = Download(item, name)
            d.then = then
        threading.Thread(target=self._run, args=(d, after), name="download", daemon=True).start()
        return d

    def _run(self, d: Download, after) -> None:
        part = self.folder / (d.name[:150] + ".part")
        try:
            sha = self._get(d, part)
            if d.item["sha256"]:
                right = sha == d.item["sha256"]
            else:
                # Only the unpacked image has a published checksum: unpack it here, before any drive is touched.
                d.step("Checking what it unpacks to", d.item.get("size") or 0)
                right = self._plain(d, part) == d.item["plain_sha256"]
            if not right:
                raise ShelfError("The download does not match the checksum its project publishes, so it was thrown away. Try again.")
            part.replace(self.folder / d.name)
            self.note(d.name, title=d.item["name"], size=d.item.get("size"), init=d.item.get("init", ""), checked=True, **{"from": d.item.get("group", "")})
            d.state = "done"
        except Stopped:
            d.state = "stopped"
        except (ShelfError, Trouble) as err:
            d.state, d.says = "failed", str(err)
        except Exception as err:  # noqa: BLE001  the page gets a sentence, the log the reason
            log.warning("download: %s: %s", type(err).__name__, err)
            d.state, d.says = "failed", "The download did not finish. Check this device's network and try again."
        finally:
            part.unlink(missing_ok=True)
            d.ended = time.time()
            try:
                after(d)
            except Exception:  # noqa: BLE001
                log.exception("after a download")
            d.over.set()

    def _get(self, d: Download, part: Path) -> str:
        """Fetch it, and carry on where it was when the connection drops. Gives the SHA-256."""
        sha, tries = hashlib.sha256(), 0
        with open(part, "wb") as out:
            while True:
                before = d.done
                try:
                    with self.open(d.item["url"], d.done) as r:
                        length = r.headers.get("Content-Length") or ""
                        if d.done and getattr(r, "status", 200) != 206:     # it starts over
                            out.seek(0)
                            out.truncate()
                            sha, d.done = hashlib.sha256(), 0
                        if length.isascii() and length.isdecimal():
                            d.total = d.done + int(length)
                        if d.total - d.done > self.free():
                            raise ShelfError(f"It takes {d.total / 1e9:.1f} GB and there is not that much room for images on this device. Delete some that are kept here first.")
                        while block := r.read(1 << 18):
                            if d.cancel.is_set():
                                raise Stopped
                            out.write(block)
                            sha.update(block)
                            d.moved(len(block))
                            if d.done % (64 * MIB) < 1 << 18 and self.free() <= 0:
                                raise ShelfError("There is no room left on this device for the rest of it.")
                    if not d.total or d.done >= d.total:
                        out.flush()
                        os.fsync(out.fileno())
                        return sha.hexdigest()
                except urllib.error.HTTPError as err:
                    if err.code in (403, 404, 410):
                        raise ShelfError("The project's server does not have this file any more. Read the list again.") from None
                except (OSError, ValueError) as err:
                    if isinstance(err, ShelfError):
                        raise
                tries = tries + 1 if d.done == before else 0
                if tries > 4 or d.cancel.wait(min(20, 2 ** tries)):
                    if d.cancel.is_set():
                        raise Stopped
                    raise ShelfError("The connection to the project's server keeps dropping. Try again later.")

    @staticmethod
    def _plain(d: Download, part: Path) -> str:
        sha, buf = hashlib.sha256(), aligned(4 * MIB)
        fd = os.open(part, os.O_RDONLY)
        src = imaging.Source(fd)
        d.total = d.total or src.size or 0
        src.start()
        try:
            while n := src.fill(buf):
                if d.cancel.is_set():
                    raise Stopped
                sha.update(memoryview(buf)[:n])
                d.moved(n)
            src.end()
        finally:
            src.close()
            os.close(fd)
        return sha.hexdigest()

    # From a browser at a desk ---------------------------------------------------------------------------

    async def take(self, name: str, parts) -> str:
        name = clean(name)
        if (self.folder / name).exists():
            raise ShelfError("There is an image of that name here already.")
        part = self.folder / (uuid.uuid4().hex + ".part")
        try:
            with open(part, "wb") as out:
                n = 0
                async for block in parts:
                    n += len(block)
                    if n % (32 * MIB) < len(block) and self.free() <= 0:
                        raise ShelfError("There is no room left on this device for that image.")
                    out.write(block)
            part.replace(self.folder / name)
        finally:
            part.unlink(missing_ok=True)
        return name
