"""Job folders: what every tool saved about one board, one repair or one customer's device, under one name.

A job is a small file with a name, notes and a list. The files themselves stay in Files, so nothing is there twice and
a tool needs to know nothing of jobs. While a job collects, whatever a tool saves is added to it, with the tool that it
came from. One job collects at a time. A report puts the notes, the pictures and what is in the tables on paper."""

from __future__ import annotations

import csv
import io
import json
import math
import re
import threading
import time
import uuid
from pathlib import Path

from benchkit import report

from .files import FileError, Files

IDENT = re.compile(r"^[0-9a-f]{12}$")
MOST_JOBS, MOST_ITEMS, MOST_NOTES, MOST_CAPTION = 500, 200, 4000, 400
PICTURES = (".png", ".jpg", ".jpeg", ".webp")
WORDS = (".txt", ".log", ".md", ".toml", ".json", ".jsonl")
MOST_READ = 4 * 1024 * 1024             # of a table or a text, for the report
MOST_POINTS, MOST_JPEG_POINTS = 12_000_000, 50_000_000
IN_REPORT = 1500                        # points along the longer side of a picture


class JobError(ValueError):
    """What to tell the person."""


def line(value, most: int) -> str:
    return "".join(c for c in " ".join(str(value or "").split()) if c.isprintable())[:most]


def area(value, most: int = MOST_NOTES) -> str:
    return "".join(c for c in str(value or "") if c.isprintable() or c == "\n").strip()[:most]


class Jobs:
    def __init__(self, folder: Path, files: Files) -> None:
        self.folder, self.files, self.lock, self.busy = folder, files, threading.RLock(), threading.Lock()
        folder.mkdir(parents=True, exist_ok=True)
        self.jobs: dict[str, dict] = {}
        for path in folder.glob("*.json"):
            if IDENT.match(path.stem):
                try:
                    job = json.loads(path.read_text())
                    self.jobs[path.stem] = {"name": line(job["name"], 80), "notes": area(job.get("notes")), "made": float(job["made"]), "changed": float(job["changed"]),
                                            "items": [{"file": str(i["file"]), "tool": line(i.get("tool"), 41), "title": line(i.get("title"), 80), "caption": line(i.get("caption"), MOST_CAPTION), "at": float(i["at"])}
                                                      for i in job["items"]][:MOST_ITEMS]}
                except (OSError, ValueError, KeyError, TypeError):
                    continue
        self.current = ""
        try:
            now = (folder / "current").read_text().strip()
            self.current = now if now in self.jobs else ""
        except OSError:
            pass

    # Keeping ------------------------------------------------------------------------------------

    def _write(self, ident: str) -> None:
        self.jobs[ident]["changed"] = time.time()
        tmp = self.folder / f"{ident}.part"
        tmp.write_text(json.dumps(self.jobs[ident]))
        tmp.replace(self.folder / f"{ident}.json")

    def _job(self, ident) -> dict:
        job = self.jobs.get(ident) if isinstance(ident, str) else None
        if job is None:
            raise JobError("That job is not here any more.")
        return job

    def collect(self, ident: str) -> None:
        """Which job takes what is saved from now on. "" for none."""
        with self.lock:
            if ident:
                self._job(ident)
            self.current = ident
            (self.folder / "current").write_text(ident)

    def make(self, name, notes="") -> str:
        with self.lock:
            name = line(name, 80)
            if not name:
                raise JobError("Give the job a name.")
            if len(self.jobs) >= MOST_JOBS:
                raise JobError(f"There are {MOST_JOBS} jobs already. Delete some first.")
            ident, now = uuid.uuid4().hex[:12], time.time()
            self.jobs[ident] = {"name": name, "notes": area(notes), "made": now, "changed": now, "items": []}
            self._write(ident)
            self.collect(ident)
            return ident

    def edit(self, ident: str, body: dict) -> None:
        with self.lock:
            job = self._job(ident)
            if "name" in body:
                name = line(body["name"], 80)
                if not name:
                    raise JobError("Give the job a name.")
                job["name"] = name
            if "notes" in body:
                job["notes"] = area(body["notes"])
            self._write(ident)

    def delete(self, ident: str) -> None:
        """The job only. Its files stay in Files."""
        with self.lock:
            self._job(ident)
            if self.current == ident:
                self.collect("")
            del self.jobs[ident]
            (self.folder / f"{ident}.json").unlink(missing_ok=True)

    # What is in it --------------------------------------------------------------------------------

    def add(self, ident: str, names, tool: str = "", title: str = "") -> int:
        with self.lock:
            job = self._job(ident)
            if not isinstance(names, list) or not names:
                raise JobError("Choose the files to add.")
            here, new = {i["file"] for i in job["items"]}, 0
            for name in names:
                try:
                    self.files.path(str(name))
                except FileError as err:
                    raise JobError(str(err)) from None
                if name in here:
                    continue
                if len(job["items"]) >= MOST_ITEMS:
                    raise JobError(f"{MOST_ITEMS} files is the most a job holds. Start another one.")
                job["items"].append({"file": name, "tool": tool, "title": title, "caption": "", "at": time.time()})
                here.add(name)
                new += 1
            self._write(ident)
            return new

    def saved(self, name: str, tool: str, title: str) -> str:
        """A tool has saved a file. The name of the job it went into, or "". Never a reason for the saving to fail."""
        with self.lock:
            if not self.current:
                return ""
            try:
                self.add(self.current, [name], tool, title)
            except (JobError, OSError):
                return ""
            return self.jobs[self.current]["name"]

    def item(self, ident: str, body: dict) -> None:
        """Say something about a file, move it up or down, or take it out of the job."""
        with self.lock:
            items = self._job(ident)["items"]
            at = next((n for n, i in enumerate(items) if i["file"] == body.get("file")), None)
            if at is None:
                raise JobError("That file is not in this job any more.")
            what = body.get("do")
            if what == "caption":
                items[at]["caption"] = line(body.get("caption"), MOST_CAPTION)
            elif what == "remove":
                del items[at]
            elif what in ("up", "down"):
                to = at + (-1 if what == "up" else 1)
                if 0 <= to < len(items):
                    items[at], items[to] = items[to], items[at]
            else:
                raise JobError("Choose what to do with the file.")
            self._write(ident)

    def gone(self, names: list[str]) -> None:
        """Files were deleted: no job points at them any more. Another file may get the same name later."""
        with self.lock:
            for ident, job in self.jobs.items():
                left = [i for i in job["items"] if i["file"] not in names]
                if len(left) != len(job["items"]):
                    job["items"] = left
                    self._write(ident)

    def holding(self) -> dict[str, list[str]]:
        """For each file, the jobs it is in."""
        with self.lock:
            out: dict[str, list[str]] = {}
            for job in self.jobs.values():
                for i in job["items"]:
                    out.setdefault(i["file"], []).append(job["name"])
            return out

    # Looking ------------------------------------------------------------------------------------------

    def now(self) -> dict | None:
        with self.lock:
            return {"id": self.current, "name": self.jobs[self.current]["name"]} if self.current else None

    def listing(self) -> list[dict]:
        with self.lock:
            return sorted(({"id": k, "name": j["name"], "notes": j["notes"].split("\n")[0][:120], "made": j["made"], "changed": j["changed"], "count": len(j["items"]), "current": k == self.current}
                           for k, j in self.jobs.items()), key=lambda j: (not j["current"], -j["changed"]))

    def view(self, ident: str) -> dict:
        with self.lock:
            job = self._job(ident)
            items = []
            for i in job["items"]:
                try:
                    st = self.files.path(i["file"]).stat()
                except (FileError, OSError):
                    continue
                items.append({**i, "size": st.st_size, "time": st.st_mtime, "type": self.files.kind(i["file"]), "picture": i["file"].lower().endswith(PICTURES)})
            return {"id": ident, "name": job["name"], "notes": job["notes"], "made": job["made"], "changed": job["changed"], "current": ident == self.current, "items": items}

    # Taking away ----------------------------------------------------------------------------------------

    def report(self, ident: str, form: str = "pdf", paper: str = "letter") -> tuple[bytes, str]:
        """(the file, its name)"""
        if form not in ("pdf", "html") or paper not in report.PAPER:
            raise JobError("A report is a PDF on Letter or A4 paper, or a web page.")
        job = self.view(ident)
        if not job["items"] and not job["notes"]:
            raise JobError("There is nothing in this job yet. Save something from a tool, or write notes.")
        if not self.busy.acquire(timeout=60):
            raise JobError("Another report is being made. Try again in a moment.")
        try:
            day = lambda t: time.strftime("%Y-%m-%d %H:%M", time.localtime(t))  # noqa: E731
            n = len(job["items"])
            doc = {"title": job["name"], "lines": [f"Started {day(job['made'])}, report made {day(time.time())}", f"{n} file{'' if n == 1 else 's'}"], "notes": job["notes"], "verdict": None,
                   "items": [entry(self.files.path(i["file"]), i, day) for i in job["items"]]}
            data = report.pdf(doc, paper) if form == "pdf" else report.page(doc)
        finally:
            self.busy.release()
        return data, f"{file_name(job['name'])} report.{form}"


def file_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._ ()-]+", "-", text).strip(" .-")[:80] or "Job"


# What a file is on paper -------------------------------------------------------------------------------


def entry(path: Path, item: dict, day) -> dict:
    out = {"name": Path(item["file"]).stem, "lines": [", ".join(x for x in (item["title"], day(item["time"])) if x)], "notes": item["caption"], "jpeg": None}
    low = item["file"].lower()
    try:
        if low.endswith(PICTURES):
            small = shrunk(path)
            if small:
                out["jpeg"], out["w"], out["h"], out["grey"] = small
            else:
                out["lines"].append(f"{item['file']}: this picture is too large to print here. It is with the files.")
        elif low.endswith(".csv"):
            out["lines"] += [item["file"], *table(text_of(path))]
        elif low.endswith(WORDS):
            text = text_of(path)
            rows = text.splitlines()
            out["lines"].append(item["file"])
            out["notes"] = "\n".join(x for x in (item["caption"], "\n".join(r[:160] for r in rows[:30]), f"({len(rows) - 30} more lines in the file)" if len(rows) > 30 else "") if x)
        else:
            out["lines"].append(f"{item['file']}, with the files.")
    except (OSError, ValueError):
        out["lines"].append(f"{item['file']} could not be read.")
    return out


def text_of(path: Path) -> str:
    with path.open("rb") as f:
        return f.read(MOST_READ).decode("utf-8", "replace")


def number(text: str) -> float | None:
    try:
        v = float(text)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def table(text: str) -> list[str]:
    """What a CSV holds, in a few lines: what it says of itself, how many rows, and from where to where each column goes."""
    says = [r[1:].strip()[:160] for r in text.splitlines()[:20] if r.startswith("#")]
    try:
        rows = [r for r in csv.reader(io.StringIO("\n".join(r for r in text.splitlines() if not r.startswith("#")))) if r]
    except csv.Error:
        return says
    if not rows:
        return [*says, "The table is empty."]
    head = None if all(number(c) is not None for c in rows[0]) else rows[0]
    body = rows[1:] if head else rows
    if not head and len(rows[0]) > 12:                                   # a grid, such as the temperatures of a picture
        values = [v for r in body for v in map(number, r) if v is not None]
        return [*says, f"{len(rows[0])} x {len(body)} numbers, {min(values):g} to {max(values):g}"]
    out = [*says, f"{len(body)} row{'' if len(body) == 1 else 's'}"]
    for n, name in enumerate((head or [f"Column {i + 1}" for i in range(len(rows[0]))])[:12]):
        cells = [r[n].strip() for r in body if n < len(r) and r[n].strip()]
        if not cells:
            continue
        values = [number(c) for c in cells]
        if all(v is not None for v in values):
            out.append(f"{name}: {min(values):g} to {max(values):g}, average {sum(values) / len(values):.4g}" if len(set(values)) > 1 else f"{name}: {values[0]:g}")
        else:
            out.append(f"{name}: {cells[0][:60]}" + (f" to {cells[-1][:60]}" if cells[-1] != cells[0] else ""))
    return out


def shrunk(path: Path, most: int = IN_REPORT, quality: int = 85) -> tuple[bytes, int, int, bool] | None:
    """The picture as a JPEG of a useful size: (it, width, height, whether it is grey). None when it would not fit in memory.
    Pillow is loaded here, for the one time in a while that somebody wants a report."""
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(path) as im:
            w, h = im.size
            if w * h > (MOST_JPEG_POINTS if im.format == "JPEG" else MOST_POINTS) or im.format not in ("JPEG", "PNG", "WEBP"):
                return None
            im.draft("RGB", (most, most))                                # a large JPEG is read at a half or a quarter
            if im.width * im.height > MOST_POINTS:
                return None
            im.thumbnail((most, most))
            if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
                im = im.convert("RGBA")
                paper = Image.new("RGB", im.size, "white")
                paper.paste(im, mask=im.getchannel("A"))
                im = paper
            grey = im.mode in ("1", "L", "I;16", "I")
            im = im.convert("L" if grey else "RGB")
            out = io.BytesIO()
            im.save(out, "JPEG", quality=quality)
            return out.getvalue(), im.width, im.height, grey
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None
