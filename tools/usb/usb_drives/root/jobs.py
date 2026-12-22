"""One piece of work on a drive: how far it is, how fast it goes, where the bad spots are, and how it ended."""

from __future__ import annotations

import statistics
import sys
import threading
import time
import traceback
import uuid

from .engine import Stopped, Trouble

BINS = 200


class Job:
    def __init__(self, kind: str, drive: dict, other: dict | None = None, about: dict | None = None, clock=time.monotonic) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.kind, self.drive, self.other, self.about = kind, drive, other, about or {}
        self.state, self.says, self.why = "running", "", ""
        self.result: dict = {}
        self.started, self.ended = time.time(), 0.0
        self.clock = clock
        self.cancel, self.over = threading.Event(), threading.Event()
        self.firm = False           # true once stopping would leave the drive half written
        self.phases: list[dict] = []
        self.size = max(1, drive.get("size") or 1)
        self.recent: list[tuple[float, int, int]] = []      # when, how far the phase was, bytes moved in all
        self.tally = 0
        self.clear()

    # For the work -------------------------------------------------------------------------

    def clear(self) -> None:
        """Forget what was drawn, when a second pass draws the same chart anew."""
        self.curves: dict[str, list[list[float]]] = {}
        self.sums: dict[str, list[float]] = {}
        self.areas: list[list[int]] = []

    def check(self) -> None:
        if self.cancel.is_set():
            raise Stopped

    def phase(self, ident: str, says: str, total: int) -> None:
        self.check()
        for p in self.phases:
            if p["state"] == "now":
                p["state"], p["done"] = "done", p["total"]
        self.phases.append({"id": ident, "says": says, "state": "now", "done": 0, "total": max(1, total)})
        self.recent = [(self.clock(), 0, self.tally)]

    def step(self, done: int) -> None:
        """How far the phase is, when it is not counted in bytes moved."""
        self.phases[-1]["done"] = min(done, self.phases[-1]["total"])

    def moved(self, way: str, at: int, size: int, took: float, far: int | None = None) -> None:
        """Bytes that went to or came from the drive. `far` when the phase is not counted in bytes."""
        p = self.phases[-1]
        p["done"] = min(p["total"], p["done"] + size if far is None else far)
        self.tally += size
        took = max(took, 1e-9)
        total = self.sums.setdefault(way, [0.0, 0.0])
        total[0] += size
        total[1] += took
        bins = self.curves.setdefault(way, [[0.0, 0.0] for _ in range(BINS)])
        first, last = min(BINS - 1, at * BINS // self.size), min(BINS - 1, max(at, at + size - 1) * BINS // self.size)
        for i in range(first, last + 1):
            bins[i][0] += size / (last + 1 - first)
            bins[i][1] += took / (last + 1 - first)
        now = self.clock()
        self.recent.append((now, p["done"], self.tally))
        while len(self.recent) > 3 and self.recent[1][0] < now - 8:
            self.recent.pop(0)

    def bad(self, start: int, end: int) -> None:
        if self.areas and self.areas[-1][0] <= start <= self.areas[-1][1]:
            self.areas[-1][1] = max(self.areas[-1][1], end)
        elif len(self.areas) < 4000:
            self.areas.append([start, end])

    def average(self, way: str) -> float:
        size, took = self.sums.get(way, (0.0, 0.0))
        return size / took if took else 0.0

    def slow(self) -> list[list[int]]:
        """Stretches that run at less than a quarter of what is usual for this drive."""
        out: list[list[int]] = []
        for bins in self.curves.values():
            rates = [(i, a / b) for i, (a, b) in enumerate(bins) if b]
            if len(rates) < 20:
                continue
            usual = statistics.median(r for _, r in rates)
            for i, r in rates:
                if r < usual / 4:
                    a, b = i * self.size // BINS, (i + 1) * self.size // BINS
                    if out and out[-1][1] == a:
                        out[-1][1] = b
                    elif [a, b] not in out:
                        out.append([a, b])
        return out[:50]

    # Running it --------------------------------------------------------------------------------

    def run(self, work, after=lambda: None) -> None:
        def body() -> None:
            try:
                self.result = work(self) or {}
                self.state = "done"
                for p in self.phases:
                    p["state"], p["done"] = "done", p["total"]
            except Stopped:
                self.state = "stopped"
            except Trouble as err:
                self.state, self.says, self.why = "failed", str(err), err.why
            except Exception:  # noqa: BLE001  the page gets a sentence, the log the reason
                traceback.print_exc(file=sys.stderr)
                self.state, self.says, self.why = "failed", "Something in this tool went wrong. The drive may be half written.", "tool"
            for p in self.phases:
                if p["state"] == "now":
                    p["state"] = "stopped" if self.state == "stopped" else "bad"
            try:
                after()
            except Exception:  # noqa: BLE001
                traceback.print_exc(file=sys.stderr)
            self.ended = time.time()
            self.over.set()
        threading.Thread(target=body, name=f"job-{self.kind}", daemon=True).start()

    def view(self, full: bool = False) -> dict:
        now = self.phases[-1] if self.phases else {"id": "", "says": "Starting", "done": 0, "total": 1, "state": "now"}
        rate = left = None
        recent = self.recent
        if self.state == "running" and len(recent) > 1 and recent[-1][0] > recent[0][0]:
            took, went = recent[-1][0] - recent[0][0], recent[-1][1] - recent[0][1]
            rate = (recent[-1][2] - recent[0][2]) / took
            if went > 0:
                left = (now["total"] - now["done"]) * took / went
        out = {"id": self.id, "kind": self.kind, "drive": self.drive, "other": self.other, "about": self.about, "state": self.state, "says": self.says, "why": self.why,
               "phase": now["says"], "phase_id": now["id"], "at": len(self.phases), "pct": round(100 * now["done"] / now["total"], 1),
               "done": now["done"], "total": now["total"], "rate": rate, "left": left, "firm": self.firm, "started": self.started, "ended": self.ended,
               "bad": len(self.areas), "result": self.result}
        if full:
            out["phases"] = [dict(p) for p in self.phases]
            out["areas"] = self.areas[:400]
            out["curves"] = {way: [round(a / b / 1e6, 2) if b else None for a, b in bins] for way, bins in self.curves.items()}
            out["size"] = self.size
        return out
