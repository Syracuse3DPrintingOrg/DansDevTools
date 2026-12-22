"""The inspection station: the camera, what is kept, what is being recorded, and the reports made from it."""

from __future__ import annotations

import io
import logging
import threading
import time
from pathlib import Path

from benchkit import gate, report

from . import clips, demo, picture, read
from .cameras import Finder, holder, is_heat
from .shelf import ID, Settings, Shelf, ShelfError, area, line, number
from .stream import Hub, NoCamera

log = logging.getLogger("camera")
WORDS = {"pass": ("ok", "Pass"), "fail": ("bad", "Fail"), "skip": ("", "Skipped"), "": ("", "Not Looked At")}
CHECKLISTS = [
    ("Soldered Board", [("Whole Board, Top", "Nothing missing, nothing loose, no burnt places"), ("Largest Chip", "Pin 1 in the right corner, no bridges between pins"), ("Small Parts", "Straight, both ends soldered, none standing up"),
                        ("Connectors", "Flat on the board, every pin wetted, housing not melted"), ("Polarised Parts", "Diodes and electrolytic capacitors the right way round"), ("Whole Board, Underside", "No solder balls, no flux left, no scratched traces")]),
    ("Repair, Before and After", [("Before", "The whole area, before anything is touched"), ("The Fault", "Close, so the cause can be seen"), ("Pads After Removal", "No lifted pads, all solder off"), ("After", "The new part, both ends or every pin"), ("Whole Board", "Nothing else disturbed")]),
    ("Incoming Parts", [("Bag Label", "Part number, date code and quantity"), ("Marking on the Part", "It matches the label"), ("Leads", "Straight, clean, not soldered before"), ("Packing", "Sealed, dry, the humidity card not pink")]),
]


class Station:
    def __init__(self, folder: Path, finder=None, holder_=holder, linger: float | None = None) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.folder = folder
        self.shelf = Shelf(folder)
        self.settings = Settings(folder / "settings.json")
        self.hub = Hub(finder or Finder(), self.settings, holder_, **({} if linger is None else {"linger": linger}))
        self.recording: clips.Recording | None = None
        self.lock = threading.Lock()
        self.ocr = threading.Lock()
        self.notes: list[dict] = []            # what a finished recording has to say, for the page and the launcher
        self.index: tuple[str, list] = ("", [])
        self.demo = False
        if not self.settings.get("begun"):
            for name, places in reversed(CHECKLISTS):
                self.shelf.save_template({"name": name, "places": [{"name": n, "look": t} for n, t in places]})
            self.settings.put("begun", True)
        try:
            clips.recover(folder / "clips", self.shelf)
        except (OSError, ShelfError):
            log.exception("an unfinished recording could not be put in order")

    def close(self) -> None:
        r = self.recording
        if r:
            r.stop()
            r.join(5)
        self.hub.close()
        self.shelf.close()

    # State ----------------------------------------------------------------------------

    def busy(self) -> clips.Recording | None:
        """The recording that is going on. One that has just ended is written up here."""
        with self.lock:
            r = self.recording
            if r and not r.is_alive():
                self.recording = None
                if r.doc:
                    d = r.doc
                    what = "Time Lapse" if d["kind"] == "lapse" else "Clip"
                    self.notes.append({"id": f"rec-{d['id']}", "title": f"{what} Saved", "text": f"{d['name']}: {d['count']} pictures. {r.ended}".strip(), "tone": "ok", "at": time.time(), "clip": d["id"], "kind": d["kind"], "ended": r.ended})
                else:
                    self.notes.append({"id": f"rec-{int(r.began)}", "title": "Nothing Was Recorded", "text": r.ended or "No picture came from the camera.", "tone": "warn", "at": time.time(), "clip": "", "kind": r.kind, "ended": r.ended})
                self.notes = [n for n in self.notes if time.time() - n["at"] < 3600][-10:]
                r = None
            return r

    def state(self) -> dict:
        r = self.busy()
        return {"cameras": [{k: c[k] for k in ("id", "model", "title", "why", "port")} for c in self.hub.cameras()], "live": {**self.hub.view(), "fps": self.hub.fps()}, "recording": r.view() if r else None,
                "notes": self.notes[-3:], "text": bool(read.reader()), "reference": (gate.etc_dir() / "reference.json").is_file(), "rev": self.shelf.rev, "demo": self.demo,
                "counts": {k: self.shelf.count(k) for k in ("picture", "clip", "walk", "template", "scale", "read")}}

    def summary(self) -> dict:
        r, live, n = self.busy(), self.hub.view(), self.shelf.count("picture")
        alerts = [{"id": x["id"], "title": x["title"], "text": x["text"], "tone": x["tone"]} for x in self.notes if x["kind"] == "lapse" and time.time() - x["at"] < 600]
        if r and r.kind == "lapse":
            v = r.view()
            text = f"Time lapse: {v['taken']}" + (f" of {v['of']}" if v["of"] else "") + " pictures"
            if v["waiting"]:
                alerts.append({"id": f"lapse-waits-{int(r.began)}", "title": "Time Lapse Waits", "text": live["why"]["title"] if live["why"] else "There is no picture from the camera.", "tone": "warn"})
            return {"text": text, "tone": "warn" if v["waiting"] else "ok", "alerts": alerts}
        if live["state"] in ("on", "opening") and live["camera"]:
            return {"text": f"Camera on: {live['camera']['title']}", "tone": "ok", "alerts": alerts}
        return {"text": f"{n} picture{'' if n == 1 else 's'}" if n else "Camera off", "tone": "", "alerts": alerts}

    # Recording ------------------------------------------------------------------------

    def record(self, body: dict) -> dict:
        kind = body.get("kind")
        if kind not in ("clip", "lapse"):
            raise ShelfError("A recording is a clip or a time lapse.")
        self.shelf.room(clips.MOST_BYTES)
        every, count = 0.0, 0
        if kind == "lapse":
            every, count = number(body.get("every"), 1, 86400, "The time between pictures"), int(number(body.get("count", 0), 0, clips.MOST_FRAMES, "The number of pictures"))
        name = line(body.get("name"), 80)
        if self.busy():
            raise ShelfError("Something is being recorded already. Stop it first.")
        if not self.hub.cameras():
            raise NoCamera("Plug a camera in first.")
        name = name or self.shelf.next_name("Time Lapse" if kind == "lapse" else "Clip")
        with self.lock:
            self.recording = r = clips.Recording(self.hub, self.shelf, kind, name, every, count)
            r.start()
        return r.view()

    def stop_recording(self) -> dict:
        r = self.busy()
        if r:
            r.stop()
            r.join(8)
        self.busy()
        last = self.notes[-1] if self.notes else None
        return {"note": last if r else None}

    def clip(self, ident: str) -> tuple[dict, Path]:
        doc = self.shelf.get("clip", ident)
        path = self.shelf.folder / "clips" / f"{doc['id']}.avi"
        if not path.is_file():
            raise ShelfError("That clip is not here any more.")
        return doc, path

    def clip_frame(self, ident: str, n: int) -> bytes:
        doc, path = self.clip(ident)
        if self.index[0] != doc["id"]:
            self.index = (doc["id"], clips.frames(path))
        index = self.index[1]
        if not 0 <= n < len(index):
            raise ShelfError("The clip has no such picture.")
        return clips.one(path, n, index)

    # Reading --------------------------------------------------------------------------

    def source(self, data: bytes, ident: str = "") -> bytes:
        """The picture to read from: one that was sent, one that is kept, or what the camera sees now."""
        if data:
            try:
                picture.opened(data)
            except picture.NotAPicture as err:
                raise ShelfError(str(err)) from None
            return data
        if ident:
            self.shelf.get("picture", ident)
            return self.shelf.path(ident).read_bytes()
        frame = self.hub.next_frame(0, 1.5)
        if not frame:
            raise NoCamera("There is no picture from the camera to read from.")
        return frame.jpeg

    def still(self) -> bytes:
        """What the camera sees now, for another tool on this device: the Thermal Camera draws its outlines."""
        hub = self.hub
        with hub.cond:
            off = hub.thread is None or not hub.thread.is_alive()
            now = hub.camera
        if off:
            cams = [c for c in hub.cameras() if not c["why"] and not is_heat(c)]
            if not cams:
                raise NoCamera("Plug in a second camera, such as a USB webcam, and fix it beside the thermal one.")
            want = hub.settings.get("camera", "")
            hub.chosen = want if want in [c["id"] for c in cams] else cams[0]["id"]
        elif now and is_heat(now):
            raise NoCamera("The Inspection Camera is showing the thermal camera's own screen. Choose the other camera there.")
        hub.join()
        try:
            # A camera that was off sends its first pictures too dark or too bright.
            frame = hub.next_frame(hub.seq + (8 if off else 0), 5.0)
        finally:
            hub.leave()
        if not frame:
            why = hub.view()["why"]
            raise NoCamera(f"{why['title']}. {why['text']}" if why else "The camera sends no picture. Try again in a moment.")
        return frame.jpeg

    def read_text(self, data: bytes, box, turn: int) -> dict:
        if not self.ocr.acquire(timeout=20):
            raise read.NoReader("Another text is being read. Try again in a moment.")
        try:
            return read.text(data, box, turn)
        finally:
            self.ocr.release()

    def keep_read(self, body: dict) -> dict:
        fields = body.get("fields")
        if not isinstance(fields, list) or len(fields) > 30:
            raise ShelfError("That is not something that was read.")
        doc = {"what": line(body.get("what"), 40), "from": line(body.get("from"), 40), "text": line(body.get("text"), 1000),
               "fields": [{"id": line(f.get("id"), 20), "label": line(f.get("label"), 40), "value": line(f.get("value"), 200)} for f in fields if isinstance(f, dict)]}
        if not doc["text"] and not doc["fields"]:
            raise ShelfError("There is nothing in it to keep.")
        return self.shelf.put("read", doc)

    # Reports --------------------------------------------------------------------------

    def _item(self, ident: str, name: str = "", **more) -> dict:
        doc = self.shelf.get("picture", ident)
        data, w, h = picture.shrunk(self.shelf.best(ident), 1600)
        first = more.pop("first", None)
        # In an inspection the head of the report has the day and the board: each place says only what is its own.
        lines = first if first is not None else [time.strftime("%Y-%m-%d %H:%M", time.localtime(doc["at"])) + (f", {doc['camera']}" if doc["camera"] else "")]
        said = [f"{m['name'] or m['kind'].capitalize()}: {m['says']}" for m in doc["marks"] if m.get("says")]
        if said and doc.get("scale"):
            lines.append(f"Calibration: {doc['scale']['name']}")
        if doc["tags"] and first is None:
            lines.append("Tags: " + ", ".join(doc["tags"]))
        return {"name": name or doc["name"], "lines": [*lines, *said], "notes": doc["notes"], "jpeg": data, "w": w, "h": h, "grey": picture.is_grey(data), **more}

    def report(self, body: dict) -> tuple[bytes, str, str]:
        """(the file, its type, its name)"""
        paper, form = body.get("paper", "letter"), body.get("format", "pdf")
        if paper not in report.PAPER or form not in ("pdf", "html"):
            raise ShelfError("A report is a PDF on Letter or A4 paper, or a web page.")
        now = time.strftime("%Y-%m-%d %H:%M")
        if body.get("walk"):
            w = self.shelf.get("walk", body["walk"])
            v = self.shelf.verdict(w)
            items = []
            for p in w["places"]:
                tone, word = WORDS[p["result"]]
                first = [x for x in (p["look"], ) if x]
                if p["picture"]:
                    item = self._item(p["picture"], p["name"], first=first, tone=tone, word=word)
                    item["notes"] = "\n".join(x for x in (p["note"], item["notes"]) if x)
                else:
                    item = {"name": p["name"], "lines": first, "notes": p["note"], "jpeg": None, "tone": tone, "word": word}
                items.append(item)
            doc = {"title": w["name"], "lines": [f"Inspection: {w['checklist']}", time.strftime("%Y-%m-%d %H:%M", time.localtime(w["done"] or w["at"])) + (f", by {w['who']}" if w["who"] else "")], "notes": w["notes"], "verdict": v, "items": items}
        else:
            ids = body.get("pictures")
            if not isinstance(ids, list) or not 1 <= len(ids) <= 40 or not all(isinstance(i, str) and ID.match(i) for i in ids):
                raise ShelfError("Choose 1 to 40 pictures for a report.")
            doc = {"title": line(body.get("title"), 80) or "Inspection Report", "lines": [now + f", {len(ids)} picture{'' if len(ids) == 1 else 's'}"], "notes": area(body.get("notes")), "verdict": None, "items": [self._item(i) for i in ids]}
        name = "".join(c if c.isascii() and (c.isalnum() or c in " ._-()") else "-" for c in doc["title"]).strip(" .-")[:80] or "Report"
        return (report.pdf(doc, paper, "Inspection Camera"), "application/pdf", name + ".pdf") if form == "pdf" else (report.page(doc), "text/html; charset=utf-8", name + ".html")


def make_demo(folder: Path) -> Station:
    """The made-up bench, with a board somebody has looked at already."""
    cams = demo.cameras()
    st = Station(folder, demo.FakeFinder(cams), holder_=lambda path: "")
    st.demo, st.cams = True, cams
    rate = 1280 / demo.WIDE
    good = demo.FakeCamera("good", "Demo Microscope", [], demo.microscope_controls())
    out = io.BytesIO()
    good.picture(1280, 720).save(out, "JPEG", quality=90)
    scale = st.shelf.add_scale({"name": "Demo Microscope at 1x", "model": "demo-microscope", "camera": "Demo Microscope", "w": 1280, "h": 720, "zoom": 100, "px": 7 * 2.54 * rate, "mm": 7 * 2.54, "how": "Pin header, 7 gaps of 2.54 mm", "rel": 0.0031})
    used = {"name": scale["name"], "ppmm": scale["ppmm"], "rel": scale["rel"]}
    x, y = demo.HEADER["at"]
    hx, hy = demo.HOLE["at"]
    r = demo.HOLE["size"] / 2
    st.shelf.add_picture(out.getvalue(), {"name": "Good Board", "notes": "The board everything else is compared with.", "tags": ["reference"], "camera": "Demo Microscope", "scale": used, "marks": [
        {"kind": "pitch", "n": 8, "name": "J1", "says": "2.54 mm \u00b10.02", "pts": [[x * rate, y * rate, 1], [(x + 7 * 2.54) * rate, y * rate, 1]]},
        {"kind": "circle", "name": "Hole", "says": "3.20 mm \u00b10.06", "pts": [[(hx - r) * rate, hy * rate, 1], [hx * rate, (hy - r) * rate, 1], [(hx + r) * rate, hy * rate, 1]]}]})
    return st
