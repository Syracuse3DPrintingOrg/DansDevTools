"""Catching the first second after a load comes on, with a sensor that can be read fast enough.

One capture at a time for a channel: arm it, switch the load on, and read the
peak, when it came, and how long the current took to settle.
"""

from __future__ import annotations

import threading
import time

SECONDS = 1.0
WAIT = 60.0


def measure(rows: list[list[float]], quiet: float) -> dict:
    """Peak, settled current and how long it took, from [[ms, amps], ...] with 0 at the step."""
    after = [r for r in rows if r[0] >= 0]
    tail = sorted(r[1] for r in after if r[0] >= after[-1][0] * 0.8)
    settled = tail[len(tail) // 2]
    peak_ms, peak = max(after, key=lambda r: abs(r[1]))
    band = max(0.1 * abs(peak - settled), 0.05 * abs(settled), 0.01)
    settle = next((r[0] for r in reversed(after) if abs(r[1] - settled) > band), 0.0)
    return {"peak": round(peak, 4), "peak_ms": round(peak_ms, 1), "settled": round(settled, 4), "settle_ms": round(settle, 1),
            "quiet": round(quiet, 4), "times": round(abs(peak / settled), 1) if abs(settled) > 0.005 else None,
            "rate": round(len(after) / max(after[-1][0] / 1000, 0.001))}


def thin(rows: list[list[float]], most: int = 1200) -> list[list[float]]:
    """Fewer points for a chart, keeping each step's lowest and highest so the peak stays."""
    if len(rows) <= most:
        return rows
    size = -(-len(rows) * 2 // most)
    out = []
    for i in range(0, len(rows), size):
        part = rows[i:i + size]
        out += sorted({tuple(min(part, key=lambda r: r[1])), tuple(max(part, key=lambda r: r[1]))})
    return [list(r) for r in out]


class Inrush:
    def __init__(self, poller) -> None:
        self.poller = poller
        self.jobs: dict[str, dict] = {}
        self.lock = threading.Lock()

    def arm(self, cid: str, wait: float = WAIT) -> dict:
        with self.lock:
            job = self.jobs.get(cid)
            if job and job["state"] in ("starting", "waiting"):
                return job
            job = self.jobs[cid] = {"state": "starting", "at": time.time(), "until": time.time() + wait, "quiet": None}
        threading.Thread(target=self._go, args=(cid, job, wait), name=f"inrush-{cid}", daemon=True).start()
        return job

    def _go(self, cid: str, job: dict, wait: float) -> None:
        def ready(level: float) -> None:
            job.update(state="waiting", quiet=round(level, 4))

        try:
            got = self.poller.burst(cid, SECONDS, wait, ready)
        except Exception as err:  # noqa: BLE001 - shown on the page, in words
            job.update(state="failed", error=str(err))
            return
        if not got["rows"]:
            job["state"] = "stopped" if time.time() < job["until"] - 0.5 else "missed"
            return
        found = measure(got["rows"], got["quiet"])
        job.update(found, state="caught", caught_at=time.time(), rows=thin(got["rows"]))
        self.poller.log.add_event(cid, "inrush", {k: found[k] for k in ("peak", "peak_ms", "settled", "settle_ms")})

    def stop(self, cid: str) -> None:
        run = self.poller.run(cid)
        if run and run.halt:
            run.halt.set()

    def get(self, cid: str) -> dict:
        return self.jobs.get(cid) or {"state": "idle"}
