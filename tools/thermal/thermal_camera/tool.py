"""The tool behind the page: it finds the sensor, reads it while somebody looks or a watch is on, and hands every
picture to whatever is going on (marks, watch, recording, the board check).

One thread owns the sensor. With nobody looking and nothing running it lets the sensor be, and with no sensor it looks
for one every few seconds: neither costs anything worth counting. This file does not load numpy; the parts that need it
are loaded when a sensor turns up."""

from __future__ import annotations

import json
import logging
import math
import os
import struct
import threading
import time
from pathlib import Path

from . import gear, guides, surfaces, words
from .i2c import BusError, NoAnswer
from .marks_rules import MarkError, change, make, number, turn
from .surfaces import BY_ID as SURFACE
from .visible import Photo
from .watch import ALL, Watch

log = logging.getLogger("thermal")
LOOK_EVERY = 5.0           # seconds between looks for a sensor
LINGER = 12.0              # seconds the sensor goes on after the last page has gone
STALE = 10.0               # seconds without a picture, while one is wanted, before it is said
PALETTES = ("iron", "clear", "rainbow", "white", "black")
CHOICES = {"unit": ("C", "F"), "palette": PALETTES, "turn": (0, 90, 180, 270), "speed": ("steady", "normal", "fast"), "calm": ("off", "normal", "strong")}
DEFAULTS = {"unit": "C", "palette": "iron", "turn": 0, "mirror": False, "speed": "normal", "calm": "normal", "surface": "board", "emissivity": None,
            "reflected": None, "distance": 100.0, "lens": "", "use": "", "outlines": 0.7, "follow": True}
MAGIC = b"THRM"


class ToolError(ValueError):
    """Something the person asked for cannot be done. Its text says why."""


class Store:
    """Small JSON files in the state folder, written whole."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)

    def load(self, name: str, default=None):
        try:
            return json.loads((self.folder / f"{name}.json").read_text())
        except (OSError, ValueError):
            return default

    def save(self, name: str, data) -> None:
        tmp = self.folder / f"{name}.part"
        try:
            tmp.write_text(json.dumps(data))
            os.replace(tmp, self.folder / f"{name}.json")
        except OSError as err:
            log.warning("could not save %s: %s", name, err)


def settings_from(changes: dict, now: dict, lenses: dict | None = None) -> dict:
    """The settings with what the page changed, each value checked."""
    if not isinstance(changes, dict):
        raise ToolError("Nothing to change.")
    out = dict(now)
    for key, value in changes.items():
        if key in CHOICES:
            if value not in CHOICES[key] or isinstance(value, bool):
                raise ToolError("That is not one of the choices.")
        elif key in ("mirror", "follow"):
            value = value is True
        elif key == "surface":
            if value != "own" and (value not in SURFACE or SURFACE[value]["e"] is None):
                raise ToolError(surfaces.SHINY if value == "shiny" else "Choose a surface from the list.")
        elif key == "emissivity":
            value = None if value is None else number(value, 0.1, 1.0, "The emissivity")
        elif key == "reflected":
            value = None if value is None else number(value, -40, 300, "The temperature of the surroundings")
        elif key == "distance":
            value = number(value, 10, 20000, "The distance")
        elif key == "outlines":
            value = number(value, 0, 1, "The strength")
        elif key == "lens":
            if value and value not in (lenses or {}):
                raise ToolError("Choose a lens from the list.")
        elif key == "use":
            value = str(value or "")[:20]
        else:
            raise ToolError("There is no such setting.")
        out[key] = value
    if out["surface"] == "own" and out["emissivity"] is None:
        out["emissivity"] = 0.95
    return out


class Shot:
    """One picture as it is shown, with everything that was worked out from it."""

    __slots__ = ("n", "t", "picture", "facts", "body")

    def __init__(self, n: int, t: float, picture, facts: dict) -> None:
        self.n, self.t, self.picture, self.facts, self.body = n, t, picture, facts, None


def packet(picture, facts: dict) -> bytes:
    """A picture for the page: "THRM", width, height, the length of the JSON, the JSON, then 16-bit steps of 0.02 C."""
    from .record import pack
    head = json.dumps(facts, separators=(",", ":")).encode()
    head += b" " * (-len(head) % 4)
    h, w = picture.shape
    return struct.pack("<4sHHI", MAGIC, w, h, len(head)) + head + pack(picture).tobytes()


class Tool:
    def __init__(self, folder: Path, finder, demo=None, clock=time.monotonic, wall=time.time) -> None:
        self.folder, self.finder, self.demo, self.clock, self.wall = folder, finder, demo, clock, wall
        self.store = Store(folder)
        self.lock = threading.RLock()
        self.settings = dict(DEFAULTS)
        try:
            self.settings = settings_from({k: v for k, v in (self.store.load("settings") or {}).items() if k in DEFAULTS and k != "lens"}, DEFAULTS)
        except (MarkError, ToolError):
            pass
        self.settings["lens"] = str((self.store.load("settings") or {}).get("lens", ""))[:4]
        self.marks: list[dict] = []
        for m in (self.store.load("marks") or [])[:8]:
            try:
                self.marks.append(change(make(m, self.marks), {k: m.get(k) for k in ("above", "below")}))
            except (MarkError, AttributeError, TypeError):
                continue
        self.guide = ""
        self.watch = Watch(lambda: self.store.load("watch"), lambda data: self.store.save("watch", data))
        self.photo = Photo(folder)
        self._recorder = self._shelf = self._board = self._calm = None
        self.sensor, self.found, self.others = None, None, []
        self.met = 0.0                       # when this sensor was first seen, for its warm-up
        self.problem, self.lost, self.since_problem = "", "", 0.0
        self.shot: Shot | None = None
        self.n, self.last_take, self.open_since = 0, 0.0, 0.0
        self.until = 0.0                     # somebody looks until then
        self.quit, self.wake = threading.Event(), threading.Event()
        self.listeners: list = []            # called, from the reading thread, when there is a new picture
        self.jobs: list = []                 # what the reading thread is to do to the sensor between two pictures
        self.thread: threading.Thread | None = None

    # Parts that need numpy, made when first used -------------------------------------------------

    @property
    def recorder(self):
        with self.lock:
            if self._recorder is None:
                from .record import Recorder
                self._recorder = Recorder(self.folder / "recordings")
            return self._recorder

    @property
    def shelf(self):
        with self.lock:
            if self._shelf is None:
                from .shelf import Shelf
                self._shelf = Shelf(self.folder / "pictures")
            return self._shelf

    @property
    def board(self):
        with self.lock:
            if self._board is None:
                from .board import Board
                self._board = Board()
            return self._board

    # The thread -----------------------------------------------------------------------------------

    def start(self) -> "Tool":
        self.thread = threading.Thread(target=self.run, name="thermal", daemon=True)
        self.thread.start()
        return self

    def close(self) -> None:
        self.quit.set()
        self.wake.set()
        if self.thread:
            self.thread.join(5)
        if self._recorder:
            self._recorder.end()
        if self.watch.on:
            self.watch.write(self.wall())
        self.drop()
        self.finder.close()

    def look(self) -> None:
        """Somebody is looking at pictures."""
        was = self.clock() < self.until
        self.until = self.clock() + LINGER
        if not was:
            self.wake.set()

    def wanted(self) -> bool:
        if self.demo:                         # a watch on a pretend sensor does not go on for ever
            return self.clock() < self.until + 60
        return self.clock() < self.until or self.watch.on or bool(self._recorder and self._recorder.on) or bool(self._board and self._board.busy)

    def run(self) -> None:
        while not self.quit.is_set():
            try:
                self.step()
            except Exception:                 # a fault in one picture must not end the thread that watches a limit
                log.exception("while measuring")
                self.wake.wait(1)
                self.wake.clear()

    def step(self) -> None:
        """One turn: find a sensor, let it rest, or take a picture."""
        while self.jobs:
            self.jobs.pop(0)()
        if self.sensor is None:
            if not self.meet():
                self.wake.wait(LOOK_EVERY)
                self.wake.clear()
            return
        if not self.wanted():
            if self.open_since:
                self.rest()
            self.wake.wait(LOOK_EVERY)
            self.wake.clear()
            if not self.quit.is_set() and not self.wanted() and not self.finder.there(self.found):
                self.drop("")
            return
        if not self.open_since and not self.open():
            self.wake.wait(LOOK_EVERY)
            self.wake.clear()
            return
        self.measure()

    def meet(self) -> bool:
        """Look for a sensor and take the one that was chosen, or the best there is."""
        found = self.finder.look()
        self.others = found
        if not found:
            self.problem = self.finder.problem
            return False
        pick = next((f for f in found if f["id"] == self.settings["use"]), found[0])
        if self.found is None or self.found["id"] != pick["id"] or not self.met:
            self.met = self.clock()
        sensor = self.finder.make(pick)
        with self.lock:
            self.sensor, self.found = sensor, pick
            self.open_since = 0.0
        return True

    def open(self) -> bool:
        from .sensors import SensorError
        try:
            self.sensor.open()
            self.sensor.set_speed(self.settings["speed"])
        except (SensorError, BusError) as err:
            self.problem = str(err)
            log.info("%s: %s", self.found["title"], err)
            self.drop(str(err))
            return False
        from .radiometry import Calm
        self._calm = Calm(self.settings["calm"])
        self.problem, self.lost, self.shot = "", "", None
        self.open_since = self.last_take = self.clock()
        log.info("measuring with %s on %s", self.sensor.title, self.found["where"])
        return True

    def rest(self) -> None:
        """Nobody looks: a camera's stream is closed, a sensor on the bus is left alone."""
        self.sensor.close()
        self.open_since = 0.0
        if self._calm:
            self._calm.reset()

    def drop(self, why: str = "") -> None:
        with self.lock:
            sensor, self.sensor, self.open_since = self.sensor, None, 0.0
            if why:
                self.lost, self.since_problem = why, self.wall()
        if sensor:
            try:
                sensor.close()
            except (OSError, BusError):
                pass

    def measure(self) -> None:
        from .sensors import SensorError
        frame = None
        for attempt in range(3):              # one answer that was missed is a loose wire, three are a sensor that is gone
            try:
                frame = self.sensor.read(self.emissivity(), self.settings["reflected"], self.stop)
                break
            except NoAnswer as err:
                if attempt == 2:
                    self.problem = "The sensor was unplugged, or a wire came loose."
                    log.info("lost %s: %s", self.sensor.title, err)
                    self.drop(self.problem)
                    self.met = 0.0
                    return
                time.sleep(0.1)
            except (BusError, SensorError) as err:
                self.problem = str(err)
                log.info("lost %s: %s", self.sensor.title, err)
                self.drop(self.problem)
                return
        if frame is not None:
            self.take(frame)

    def stop(self) -> bool:
        return self.quit.is_set() or bool(self.jobs)

    # A picture ------------------------------------------------------------------------------------

    def emissivity(self, mark: dict | None = None) -> float:
        s = self.settings
        return s["emissivity"] if s["surface"] == "own" else SURFACE[s["surface"]]["e"]

    def orient(self, picture):
        import numpy as np
        if self.settings["mirror"]:
            picture = np.fliplr(picture)
        return np.rot90(picture, -self.settings["turn"] // 90) if self.settings["turn"] else picture

    def take(self, frame) -> None:
        import numpy as np

        from . import marks
        picture = self.orient(frame.picture)
        fresh = None if frame.fresh is None else self.orient(frame.fresh)
        flicker = self.sensor.noise * math.sqrt(max(1.0, self.sensor.rate))
        if self.sensor.flicker is not None:
            flicker = flicker * self.orient(self.sensor.flicker)
        raw, picture = picture, np.array(self._calm(picture, flicker, fresh))       # a copy: the next one is worked into the same place
        with self.lock:
            self.n += 1
            self.last_take, self.problem, self.lost = self.clock(), "", ""
            h, w = picture.shape
            hot, cold = int(picture.argmax()), int(picture.argmin())
            top, low, middle = float(picture.flat[hot]), float(picture.flat[cold]), float(np.median(picture))
            values = {m["id"]: marks.measure(m, picture) for m in self.marks}
            series = {ALL: top, **{k: v["v"] for k, v in values.items()}}
            begun = self.watch.take(frame.t, self.marks, series)
            if self._board and self._board.busy:
                self._board.take(frame.t, raw, flicker, fresh)
            unit, on = self.settings["unit"], {a["mark"] for a in self.watch.alarms.on.values()}
            facts = {
                "n": self.n, "t": round(frame.t, 3), "hot": {"x": (hot % w + 0.5) / w, "y": (hot // w + 0.5) / h, "v": round(top, 2)},
                "cold": {"x": (cold % w + 0.5) / w, "y": (cold // w + 0.5) / h, "v": round(low, 2)}, "mid": round(middle, 2), "avg": round(float(picture.mean()), 2),
                "says": words.picture(top, low, middle, self.sensor.high, self.sensor.low, unit, w * h == 1),
                "marks": [{"id": k, **{a: round(b, 2) if a in ("v", "max", "min", "avg") else b for a, b in v.items()}, "alarm": k in on} for k, v in values.items()],
                "ambient": round(frame.ambient, 1), "around": round(frame.reflected, 1), "e": round(self.emissivity(), 3), "rate": self.sensor.rate,
                "limit": self.sensor.limit, "settle": round(self.settle())}
            pair = [m for m in self.marks if m.get("guide")] if self.guide else []
            if len(pair) == 2:
                waiting = [m["name"] for m in pair if m["guide"] != "placed"]
                facts["guide"] = {"id": self.guide, **(guides.verdict(self.guide, *(values[m["id"]]["v"] for m in pair), unit) if not waiting else
                                                      {"text": f"Drag {' and '.join(waiting)} to {'its place' if len(waiting) == 1 else 'their places'}.", "tone": ""})}
            self.shot = Shot(self.n, frame.t, picture, facts)
            if self._recorder and self._recorder.on:
                self._recorder.add(frame.t, picture)
        for alarm in begun:
            self.keep_alarm(alarm)
        for tell in list(self.listeners):
            tell()

    def settle(self) -> float:
        """Seconds until the sensor is as good as it gets, counted from when it was first seen."""
        return max(0.0, self.met + self.sensor.warmup - self.clock()) if self.met else 0.0

    def keep_alarm(self, alarm: dict) -> None:
        """A picture of the moment a limit was passed."""
        try:
            self.keep(f"{alarm['name']} passed its limit", why="alarm")
        except Exception as err:             # a full shelf must not stop the watch
            log.info("no picture of the alarm: %s", err)

    def body(self) -> tuple[int, bytes] | None:
        """The newest picture for the page, made once however many look."""
        shot = self.shot
        if shot is None or self.sensor is None or not self.open_since:
            return None
        if shot.body is None:
            facts = dict(shot.facts)
            with self.lock:
                facts["watch"] = {"on": self.watch.on, "since": self.watch.start, "alarms": len(self.watch.alarms.on)}
                facts["rec"] = self._recorder.view() if self._recorder else {"on": False}
                if self._board and self._board.state != "aim":
                    facts["board"] = self._board.view()
            shot.body = packet(shot.picture, facts)
        return shot.n, shot.body

    def rise(self) -> bytes | None:
        """What warmed up since the cold picture, for the board page."""
        with self.lock:
            b = self._board
            if not b or b.shown is None:
                return None
            return packet(b.shown, {"n": self.n, "board": b.view()})

    # What is asked for ------------------------------------------------------------------------------

    def state(self) -> dict:
        with self.lock:
            sensor = None
            if self.sensor:
                facts = self.sensor.facts()
                lens = self.settings["lens"] if self.settings["lens"] in facts["lenses"] else (facts["lenses"][0] if facts["lenses"] else "")
                view = self.sensor.lenses.get(lens, (55.0, 35.0))
                view = view[::-1] if self.settings["turn"] % 180 else view
                sensor = {**facts, "id": self.found["id"], "where": self.found["where"], "lens": lens, "view": view,
                          "lens_known": lens == self.settings["lens"] or len(facts["lenses"]) < 2, "rate": self.sensor.rate, "limit": self.sensor.limit, "measuring": bool(self.open_since)}
            info = self.finder.info
            return {"demo": self.demo.view() if self.demo else None, "sensor": sensor, "others": [{"id": f["id"], "title": f["title"], "where": f["where"]} for f in self.others],
                    "problem": self.problem or self.lost, "off": self.finder.off(), "clock": info["clock"] if info else None,
                    "settings": {**self.settings, "e": self.emissivity()}, "marks": self.marks, "guide": self.guide,
                    "watch": self.watch.view(), "photo": self.photo.view(), "n": self.n}

    def set(self, changes: dict) -> None:
        with self.lock:
            lenses = self.sensor.lenses if self.sensor else {}
            new = settings_from(changes, self.settings, lenses)
            quarter, mirrored = (new["turn"] - self.settings["turn"]) // 90, new["mirror"] != self.settings["mirror"]
            if quarter % 4 or mirrored:
                # Undo the old turn, mirror, then turn as asked: what a mark lay on stays under it.
                old = self.settings["turn"] // 90
                self.marks = [turn(turn(m, -old), new["turn"] // 90, mirrored) for m in self.marks]
                self.store.save("marks", self.marks)
                if self._board:
                    self._board.again()
                self.shot = None
            old, self.settings = self.settings, new
            if self._calm and any(old[k] != new[k] for k in ("turn", "mirror", "surface", "emissivity", "reflected", "calm")):
                from .radiometry import Calm
                self._calm = Calm(new["calm"])
            self.store.save("settings", {k: v for k, v in new.items()})
            chosen = old["use"] != new["use"] and self.found and new["use"] != self.found["id"]
            speed = old["speed"] != new["speed"]
        if speed and self.sensor and self.open_since:
            self.jobs.append(lambda: self.sensor and self.sensor.set_speed(new["speed"]))
        if chosen:
            self.jobs.append(self.drop)
            self.wake.set()

    def mark(self, body: dict) -> list[dict]:
        what = body.get("do")
        with self.lock:
            if what == "add":
                self.marks = self.marks + [make(body, self.marks)]
            elif what == "clear":
                self.marks, self.guide = [], ""
            elif what in ("change", "remove"):
                at = next((i for i, m in enumerate(self.marks) if m["id"] == body.get("id")), None)
                if at is None:
                    raise MarkError("That mark is not there any more.")
                if what == "change":
                    new = change(self.marks[at], body)
                    if new.get("guide") and "x" in body:
                        new["guide"] = "placed"
                    self.marks = [new if i == at else m for i, m in enumerate(self.marks)]
                else:
                    self.marks = [m for i, m in enumerate(self.marks) if i != at]
            elif what == "put":                       # back after Undo
                old = body.get("mark")
                if not isinstance(old, dict) or len(self.marks) >= 8:
                    raise MarkError("It cannot be brought back.")
                fresh = change(make({**old, "name": old.get("name")}, self.marks), {k: old.get(k) for k in ("above", "below")})
                self.marks = self.marks + [fresh]
            else:
                raise MarkError("Choose what to do with the mark.")
            self.store.save("marks", self.marks)
            return self.marks

    def set_guide(self, ident: str) -> None:
        """Put a guide's two marks on the picture, side by side in the middle, or leave the guide."""
        with self.lock:
            if not ident:
                self.guide = ""
                self.marks = [{k: v for k, v in m.items() if k != "guide"} for m in self.marks]
            else:
                g = guides.BY_ID.get(ident)
                if not g:
                    raise ToolError("There is no such guide.")
                self.marks = []
                for x, label in zip((0.4, 0.6), g["mark"]):
                    self.marks.append({**make({"kind": "spot", "x": x, "y": 0.5, "name": label}, self.marks), "guide": "new"})
                self.guide = ident
            self.store.save("marks", self.marks)

    def keep(self, title: str = "", why: str = "", extra: dict | None = None, photo: bool = True) -> str:
        """Keep the picture that is on the screen, with everything around it."""
        with self.lock:
            shot = self.shot
            if shot is None or self.sensor is None:
                raise ToolError("There is no picture to keep yet.")
            s, extra = self.settings, extra or {}
            measured = {v["id"]: v for v in shot.facts["marks"]}
            facts = {"name": title or time.strftime("%b %d, %H:%M", time.localtime(shot.t)), "note": "", "why": why, "t": shot.t, "sensor": self.sensor.title,
                     "marks": [{**{k: v for k, v in m.items() if k != "guide"}, **{k: measured.get(m["id"], {}).get(k) for k in ("v", "max", "min", "avg") if k in measured.get(m["id"], {})}} for m in self.marks],
                     "palette": extra.get("palette") or s["palette"], "lo": extra.get("lo"), "hi": extra.get("hi"), "emissivity": shot.facts["e"], "surface": s["surface"],
                     "reflected": shot.facts["around"], "ambient": shot.facts["ambient"], "says": shot.facts["says"], "distance": s["distance"],
                     "spots": extra.get("spots"), "align": self.photo.align if photo and self.photo.align else None, "private": self.photo.live, "band": self.sensor.band}
            picture, over = shot.picture, self.photo.data() if facts["align"] else None
        return self.shelf.add(picture, facts, over)

    def start_record(self, every: str, title: str) -> str:
        with self.lock:
            if self.sensor is None or self.shot is None:
                raise ToolError("There is no picture to record yet.")
            h, w = self.shot.picture.shape
            while w * h > 25000:                  # a USB camera's picture is kept at half its width and height
                w, h = w // 2, h // 2
            return self.recorder.begin({"name": title or "Recording", "start": self.wall(), "width": w, "height": h, "sensor": self.sensor.title, "palette": self.settings["palette"],
                                        "emissivity": round(self.emissivity(), 3), "marks": [{k: v for k, v in m.items() if k != "guide"} for m in self.marks]}, every)

    # What the launcher asks -------------------------------------------------------------------------

    def summary(self) -> dict:
        """The line on the tool's tile and its alerts. From memory, whatever the sensor is doing."""
        unit, w, alerts = self.settings["unit"], self.watch, []
        for a in list(w.alarms.on.values()):
            over = a["side"] == "above"
            alerts.append({"id": f"limit-{a['mark']}-{int(a['t'])}", "title": f"{a['name']} is {'over' if over else 'under'} its limit", "tone": "bad",
                           "text": f"It reached {words.temp(a['worst'], unit)}. The limit is {words.temp(a['limit'], unit)}."})
        blind = self.sensor is None or (self.open_since and self.clock() - self.last_take > STALE)
        if w.on and blind:
            alerts.append({"id": f"blind-{int(w.start)}", "title": "The thermal camera has stopped measuring", "tone": "bad",
                           "text": "A watch is running and no pictures come in. " + (self.problem or self.lost or "Check the sensor.")})
        out = {"alerts": alerts}
        if w.on:
            values = [v["v"] for v in self.shot.facts["marks"]] or [self.shot.facts["hot"]["v"]] if self.shot else []
            if blind:
                return {**out, "text": "Watching, but the camera is silent", "tone": "bad", "badge": "!"}
            if alerts:
                return {**out, "text": alerts[0]["title"], "tone": "bad", "badge": str(len(alerts))}
            return {**out, "text": f"Watching, {words.temp(max(values), unit)} now" if values else "Watching", "tone": "ok"}
        if self.sensor is None:
            return {**out, "text": self.problem or "No thermal camera plugged in", "tone": "warn" if self.problem else ""}
        if self._recorder and self._recorder.on:
            return {**out, "text": "Recording", "tone": "ok"}
        if self.shot and self.clock() - self.last_take < 60:
            return {**out, "text": f"Hottest {words.temp(self.shot.facts['hot']['v'], unit)}", "tone": "ok"}
        return {**out, "text": f"{self.found['title']} ready", "tone": "ok"}


def start_facts() -> dict:
    """What never changes: the lists the page builds itself from."""
    return {"surfaces": surfaces.SURFACES, "shiny": surfaces.SHINY, "parts": surfaces.PARTS, "gear": gear.GEAR, "prices": gear.PRICES_FROM, "wires": gear.WIRES,
            "guides": guides.GUIDES, "palettes": PALETTES}
