"""A source tried out before it is saved: it runs, shows what it hears, and leaves no trace.

The page that asked keeps asking how it goes. When it stops (closed, or the
screen went elsewhere) the preview ends by itself, and a source that lent its
port goes on.
"""

from __future__ import annotations

import threading
import time
from collections import deque

from . import config, plain, words
from .readout import Meter, Values
from .sources import CLASSES

LEFT_ALONE = 12.0  # seconds without anybody asking before it ends
KEEP = 40


class Ctx:
    """Stands in for the manager: the same maps and openers, but what is recorded goes to the preview."""

    def __init__(self, manager, preview, password: str, sid: str) -> None:
        self._manager, self._preview, self._password, self._sid = manager, preview, password, sid

    def __getattr__(self, name):
        return getattr(self._manager, name)

    def record(self, source: str, item: dict, kind: str | None = None, limit: bool = True) -> None:
        self._preview.record(item, kind)

    def password(self, sid: str) -> str:
        return self._password or self._manager.password(self._sid)


class Preview:
    def __init__(self, manager) -> None:
        self.manager = manager
        self.lock = threading.RLock()
        self.source = None
        self.loan = None
        self.cfg: dict | None = None
        self.seen = 0.0
        self.serial = 0
        self._clear()

    def _clear(self) -> None:
        self.items: deque = deque(maxlen=KEEP)
        self.meter, self.values = Meter(), Values()
        self.units: set[int] = set()
        self.n = 0

    def record(self, item: dict, kind: str | None) -> None:
        ts = time.time()
        kind = kind or ("fault" if item.get("faults") or not item.get("ok", True) else "frame")
        self.n += 1
        if kind in ("frame", "fault"):
            src = self.source
            if src is not None:
                src.counts["items"] += 1
            self.meter.add("preview", not item.get("ok", True), bool(item.get("faults")), ts)
            self.values.add("preview", item, ts)
            unit = (item.get("fields") or {}).get("unit")
            if item.get("ok", True) and isinstance(unit, int) and len(self.units) < 32:
                self.units.add(unit)
        self.items.append({"id": self.n, "ts": ts, "kind": kind,
                           "words": words.line({**item, "simulated": None}, kind, self.cfg, self.manager.maps)})

    def start(self, raw: dict, loan=None) -> dict:
        """Check the settings as saving would, then run them. Raises ConfigError."""
        cfg = config.check({**raw, "name": raw.get("name") or "Preview", "enabled": True, "capture": False}, self.manager.check_ctx())
        password = raw.get("password") if isinstance(raw.get("password"), str) else ""
        with self.lock:
            self.stop()
            self._clear()
            sid = cfg["id"]
            self.cfg = {**cfg, "id": f"preview-{sid}"[:40]}
            ctx = Ctx(self.manager, self, password[:200], sid)
            self.source = CLASSES[cfg["type"]](self.cfg, ctx)
            self.loan, self.seen = loan, time.monotonic()
            self.serial += 1
            self.source.start()
            threading.Thread(target=self._watch, args=(self.serial,), name="preview-watch", daemon=True).start()
        return self.status()

    def _watch(self, serial: int) -> None:
        while True:
            time.sleep(0.5)
            with self.lock:
                if self.serial != serial or self.source is None:
                    return
                if time.monotonic() - self.seen > LEFT_ALONE:
                    self.stop()
                    return

    def stop(self) -> None:
        with self.lock:
            src, self.source = self.source, None
            loan, self.loan = self.loan, None
            if src is not None:
                src.stop()
            if loan is not None:
                loan.restore()

    def status(self) -> dict:
        self.seen = time.monotonic()
        src = self.source
        if src is None or self.cfg is None:
            return {"running": False}
        row = src.status()
        traffic = self.meter.read("preview")
        says = plain.verdict(self.cfg, row, traffic, time.time())
        values, _ = self.values.list(limit=8, spark=0)
        return {"running": True, "state": row["state"], "verdict": self.manager.with_link(self.cfg, says), "traffic": traffic,
                "items": list(self.items)[-8:][::-1], "values": values, "units": sorted(self.units), "count": self.n}
