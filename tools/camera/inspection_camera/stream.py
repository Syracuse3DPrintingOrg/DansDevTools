"""One camera, opened while somebody looks, shared by everyone who does.

A camera streams to one program at a time, so there is one capture and one
thread that reads it. Viewers (pages, a time lapse, a clip) say that they want
frames; the first one opens the camera, and it is closed a moment after the
last one has gone. The thread keeps the newest frame only: a slow viewer skips
frames, it never falls behind.
"""

from __future__ import annotations

import errno
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from . import controls as words
from . import picture
from .cameras import FORMATS, is_heat

log = logging.getLogger("camera")
LINGER = 2.0          # seconds the camera stays on after the last viewer, so that changing pages does not blink it
QUIET = 6.0           # seconds without a frame before it counts as a fault
MOST_FRAME = 32 * 1024 * 1024


@dataclass
class Frame:
    seq: int
    jpeg: bytes
    w: int
    h: int
    at: float


class NoCamera(RuntimeError):
    """What to tell the person, as a sentence."""


def fault(err: OSError, camera: dict, holder: str = "") -> dict:
    """An error from the camera, in words. `code` is for the page, to pick a picture for it."""
    name, code = camera.get("title", "The camera"), err.errno
    if code == errno.EBUSY:
        who = holder or "another program"
        return {"code": "busy", "title": f"In use by {who}", "text": f"{name} can be used by one program at a time. Close it there, and it comes on here by itself."}
    if code in (errno.ENODEV, errno.ENOENT, errno.ENXIO, errno.ESHUTDOWN):
        return {"code": "gone", "title": f"{name} was unplugged", "text": "Plug it in again and the picture comes back by itself."}
    if code in (errno.EACCES, errno.EPERM):
        return {"code": "denied", "title": "This tool is not allowed to open the camera", "text": "It has to be in the video group. Install the tool again from the DDT console."}
    if code == errno.ENOSPC:
        return {"code": "usb", "title": "Not enough USB bandwidth", "text": "Other USB devices are using it. Choose a smaller picture or a lower rate, or move the camera to a port of its own."}
    if code == errno.ETIMEDOUT:
        return {"code": "silent", "title": f"{name} is on but sends no picture", "text": "Unplug it and plug it in again. If that does not help, choose a smaller picture or another USB port."}
    if code == errno.ENOTSUP:
        return {"code": "format", "title": f"{name} has no picture this tool can show", "text": "It offers neither JPEG nor plain pictures. Another camera will work."}
    return {"code": "fault", "title": f"{name} stopped", "text": "Unplug it and plug it in again. It is tried again by itself every few seconds."}


def best_mode(formats: list[dict], want: dict | None = None) -> dict | None:
    """The mode asked for when the camera has it, else a good one to start with: JPEG, 1280 by 720 or the nearest
    below, at its best rate."""
    usable = [f for f in formats if f["format"] in FORMATS]
    if want:
        for f in usable:
            if (f["format"], f["w"], f["h"]) == (want.get("format"), want.get("w"), want.get("h")):
                rates = f["rates"] or [30.0]
                return {"format": f["format"], "w": f["w"], "h": f["h"], "fps": want["fps"] if want.get("fps") in rates else rates[0]}
    if not usable:
        return None

    def rank(f: dict) -> tuple:
        rate = (f["rates"] or [30.0])[0]
        raw = f["format"] not in ("MJPG", "JPEG")
        area = f["w"] * f["h"]
        return (rate < 15, raw, area > 1280 * 960, abs(1280 * 720 - area), FORMATS.index(f["format"]))
    f = min(usable, key=rank)
    return {"format": f["format"], "w": f["w"], "h": f["h"], "fps": (f["rates"] or [30.0])[0]}


def modes(formats: list[dict]) -> list[dict]:
    """What to offer: each size once, by the cheapest format that has it at a useful rate."""
    best: dict[tuple, dict] = {}
    for f in formats:
        if f["format"] not in FORMATS:
            continue
        key, rate = (f["w"], f["h"]), (f["rates"] or [30.0])[0]
        was = best.get(key)
        if not was or (FORMATS.index(f["format"]), -rate) < (FORMATS.index(was["format"]), -(was["rates"] or [30.0])[0]):
            best[key] = {"format": f["format"], "w": f["w"], "h": f["h"], "rates": f["rates"] or [30.0]}
    return sorted(best.values(), key=lambda m: m["w"] * m["h"], reverse=True)[:40]


@dataclass
class Hub:
    """`settings` remembers, for each model of camera, its mode and what was set by hand (see station.py)."""

    finder: object
    settings: object
    holder: object = lambda path: ""
    changed: object = lambda: None               # called from the capture thread when there is something new
    linger: float = LINGER
    retry: float = 1.5                           # seconds before a camera that refused is asked again

    state: str = "off"                           # off, opening, on, waiting
    why: dict | None = None
    camera: dict | None = None
    mode: dict | None = None
    offers: list = field(default_factory=list)
    frame: Frame | None = None
    rev: int = 0                                 # goes up when anything but the frame changes

    def __post_init__(self) -> None:
        self.cond = threading.Condition()
        self.dev_lock = threading.RLock()        # around every call on the open camera
        self.dev = None
        self.viewers = 0
        self.wants = 0                           # viewers ready for a frame now: a raw picture is not made for nobody
        self.last_left = 0.0
        self.times: deque[float] = deque(maxlen=60)
        self.thread: threading.Thread | None = None
        self.closing = False
        self.restart = False
        self.chosen = ""
        self.seq = 0

    # Who looks ----------------------------------------------------------------------

    def join(self) -> None:
        with self.cond:
            self.viewers += 1
            if not self.thread or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._run, name="camera", daemon=True)
                self.thread.start()
            self.cond.notify_all()

    def leave(self) -> None:
        with self.cond:
            self.viewers -= 1
            self.last_left = time.monotonic()
            self.cond.notify_all()

    def close(self) -> None:
        with self.cond:
            self.closing = True
            self.cond.notify_all()
            thread = self.thread
        if thread:
            thread.join(5)

    def next_frame(self, after: int, timeout: float) -> Frame | None:
        """The newest frame that is newer than `after`, for a thread that wants one. None when none came."""
        end = time.monotonic() + timeout
        with self.cond:
            self.wants += 1
            try:
                while not (self.state == "on" and self.frame and self.frame.seq > after):
                    left = end - time.monotonic()
                    if left <= 0 or self.closing:
                        return None
                    self.cond.wait(left)
                return self.frame
            finally:
                self.wants -= 1

    def fps(self) -> float:
        with self.cond:
            t = list(self.times)
        return round((len(t) - 1) / (t[-1] - t[0]), 1) if len(t) > 2 and t[-1] > t[0] and time.monotonic() - t[-1] < 2 else 0.0

    # What to look at -----------------------------------------------------------------

    def cameras(self) -> list[dict]:
        return self.finder.find()

    def pick(self) -> dict | None:
        """The camera to open. One that was in use and is unplugged is waited for: another is not put in its place
        behind somebody's back."""
        found = self.finder.find()
        want = self.chosen or self.settings.get("camera", "")
        cam = next((c for c in found if c["id"] == want), None)
        if not cam and found and not self.chosen:
            cam = next((c for c in found if not c["why"] and not is_heat(c)), None) or next((c for c in found if not c["why"]), found[0])
        if cam:
            self.chosen = cam["id"]
        return cam

    def choose(self, ident: str) -> None:
        if ident not in [c["id"] for c in self.finder.find()]:
            raise NoCamera("That camera is not plugged in any more.")
        self.settings.put("camera", ident)
        with self.cond:
            again = self.chosen != ident or not self.camera or self.camera["id"] != ident
            self.chosen = ident
            self.restart = self.restart or again
            self.cond.notify_all()

    def set_mode(self, want: dict) -> None:
        with self.cond:
            cam, offers = self.camera, self.offers
        if not cam or not offers:
            raise NoCamera("Look at the camera first: it says which sizes it has when it is on.")
        for m in offers:
            if (m["w"], m["h"]) == (want.get("w"), want.get("h")) and want.get("fps") in m["rates"]:
                self.settings.put_model(cam["model"], "mode", {"format": m["format"], "w": m["w"], "h": m["h"], "fps": want["fps"]})
                with self.cond:
                    self.restart = True
                    self.cond.notify_all()
                return
        raise NoCamera("The camera does not offer that size and rate.")

    # The picture controls --------------------------------------------------------------

    def controls(self) -> list[dict]:
        with self.dev_lock:
            if not self.dev:
                raise NoCamera("The camera is off. Go to Live first.")
            try:
                return words.described(self.dev.controls())
            except OSError as err:
                raise NoCamera(fault(err, self.camera or {})["title"] + ".") from None

    def control(self, ident: int, value) -> list[dict]:
        with self.dev_lock:
            if not self.dev:
                raise NoCamera("The camera is off. Go to Live first.")
            try:
                raw = self.dev.controls()
                for i, v in words.steps(raw, ident, value):
                    self.dev.set(i, v)
                    kind = next(c["kind"] for c in raw if c["id"] == i)
                    if kind != "button":
                        self.settings.put_model(self.camera["model"], f"control.{i}", v)
                return self._note()
            except OSError as err:
                if err.errno in (errno.EACCES, errno.EINVAL, errno.ERANGE, errno.EIO, errno.EBUSY):
                    raise NoCamera("The camera did not take that setting.") from None
                raise NoCamera(fault(err, self.camera or {})["title"] + ".") from None

    def reset_controls(self) -> list[dict]:
        with self.dev_lock:
            if not self.dev:
                raise NoCamera("The camera is off. Go to Live first.")
            try:
                self._set_all(words.defaults(self.dev.controls()))
                self.settings.forget_model(self.camera["model"], "control.")
                return self._note()
            except OSError as err:
                raise NoCamera(fault(err, self.camera or {})["title"] + ".") from None

    _zoom: int | None = None                     # the camera's own zoom: a scale made at another one does not hold

    def _set_all(self, pairs: list[tuple[int, int]]) -> None:
        for ident, value in pairs:
            try:
                self.dev.set(ident, value)
            except OSError as err:
                if err.errno in (errno.ENODEV, errno.ENOENT):
                    raise
                # One that an automatic control holds is refused: that is as it should be.

    def _note(self) -> list[dict]:
        """The controls as they are now. Each one is a question to the camera over USB, so it is asked once."""
        now = self.dev.controls()
        self._zoom = next((c["value"] for c in now if c["id"] == words.ZOOM), None)
        self._tell()
        return words.described(now)

    # The thread --------------------------------------------------------------------------

    def _tell(self) -> None:
        self.rev += 1
        self.changed()

    def _set_state(self, state: str, why: dict | None = None) -> None:
        with self.cond:
            if state == self.state and why == self.why:
                return
            self.state, self.why = state, why
            if state != "on":
                self.times.clear()
            self.cond.notify_all()
        self._tell()

    def _wanted(self) -> bool:
        return not self.closing and (self.viewers > 0 or time.monotonic() - self.last_left < self.linger)

    def _run(self) -> None:
        while True:
            with self.cond:
                if not self._wanted():
                    self.chosen, self.thread = "", None
                    self._set_state("off")
                    return
                self.restart = False
            pause = self.retry
            try:
                cam = self.pick()
                if not cam:
                    self._set_state("waiting", fault(OSError(errno.ENODEV, ""), self.camera) if self.chosen and self.camera else
                                    {"code": "none", "title": "No camera plugged in", "text": "Plug a USB microscope or webcam into the device. The picture comes up by itself."})
                    pause = min(0.7, self.retry)
                elif cam["why"]:
                    self._show(cam)
                    self._set_state("waiting", {"code": "denied", "title": f"{cam['title']} cannot be shown here", "text": cam["why"]})
                else:
                    self._watch(cam)
                    pause = 0.0
            except OSError as err:
                who = ""
                if err.errno == errno.EBUSY:
                    try:
                        who = self.holder((self.camera or {}).get("path", ""))
                    except OSError:
                        who = ""
                why = fault(err, self.camera or {}, who)
                log.info("camera: %s (%s)", why["title"], err)
                self._set_state("waiting", why)
            except Exception:
                log.exception("the camera's thread")
                self._set_state("waiting", fault(OSError(errno.EIO, ""), self.camera or {}))
            if pause:
                with self.cond:
                    self.cond.wait_for(lambda: self.restart or self.closing, pause)

    def _show(self, cam: dict) -> None:
        with self.cond:
            self.camera = cam
            self.mode, self.offers = None, []

    def _watch(self, cam: dict) -> None:
        self._show(cam)
        self._set_state("opening")
        with self.dev_lock:
            self.dev = dev = self.finder.open_device(cam)
        try:
            with self.dev_lock:
                formats = dev.formats()
                want = best_mode(formats, self.settings.model(cam["model"]).get("mode"))
                if not want:
                    raise OSError(errno.ENOTSUP, "no usable format")
                with self.cond:
                    self.offers = modes(formats)      # before the start: a size that does not fit the bus must not take the choice away
                got = dev.start(want["format"], want["w"], want["h"], want["fps"])
                if got["format"] not in FORMATS:
                    raise OSError(errno.ENOTSUP, "no usable format")
                saved = self.settings.model(cam["model"])
                mine = [(int(k[8:]), v) for k, v in saved.items() if k.startswith("control.")]
                bosses = set(words.AUTO.values())
                self._set_all(sorted(mine, key=lambda p: p[0] not in bosses))
                with self.cond:
                    self.mode = {k: got[k] for k in ("format", "w", "h", "fps")}
                self._note()
            self._read(dev, got)
        finally:
            with self.dev_lock:
                self.dev = None
                try:
                    dev.close()
                except OSError:
                    pass

    def _read(self, dev, got: dict) -> None:
        heard = time.monotonic()
        raw = got["format"] not in ("MJPG", "JPEG")
        while True:
            with self.cond:
                if self.restart or not self._wanted():
                    return
            data = dev.frame(0.5)
            now = time.monotonic()
            if now - heard > QUIET:           # nothing, or nothing that is a picture
                raise OSError(errno.ETIMEDOUT, "no frames")
            if data is None or len(data) > MOST_FRAME:
                continue
            if raw:
                if not self.wants and self.frame and self.state == "on" and now - self.frame.at < 1.0:
                    heard = now
                    continue              # nobody is ready for it: do not make a JPEG of it
                jpeg, w, h = picture.encode(data, got["format"], got["w"], got["h"], got.get("line", 0)), got["w"], got["h"]
                if not jpeg:
                    continue
            else:
                good = picture.whole(data)
                if not good:
                    continue              # the first frames after a start are often cut short
                jpeg, w, h = good
            heard = now
            with self.cond:
                self.seq += 1
                self.frame = Frame(self.seq, jpeg, w, h, now)
                self.times.append(now)
                fresh = self.state != "on"
                self.cond.notify_all()
            if fresh:
                self._set_state("on")
            else:
                self.changed()

    def view(self) -> dict:
        with self.cond:
            return {"state": self.state, "why": self.why, "camera": {k: self.camera[k] for k in ("id", "model", "title")} if self.camera else None,
                    "mode": self.mode, "offers": self.offers, "rev": self.rev, "viewers": self.viewers, "zoom": self._zoom}
