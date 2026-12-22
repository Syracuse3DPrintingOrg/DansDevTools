"""What every source shares: its thread or task, its state, errors said once, and raw captures.

A source that fails (a port unplugged, a broker down) shows the error on the
page and tries again with a growing pause, from 1 s up to 30 s. The same
error is logged once, not on every try. Nothing a source does can stop the
app or another source.
"""

from __future__ import annotations

import asyncio
import os
import threading
import time
from pathlib import Path


class Capture:
    """Raw bytes to a file in the state folder, at most `limit` bytes: the old half is kept as .1."""

    def __init__(self, path: Path, limit: int) -> None:
        self.path = path
        self.limit = max(limit // 2, 4096)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = path.open("ab")
        self._lock = threading.Lock()

    def write(self, data: bytes) -> None:
        with self._lock:
            if self._fh.closed:
                return
            self._fh.write(data)
            if self._fh.tell() >= self.limit:
                self._fh.close()
                os.replace(self.path, self.path.with_name(self.path.name + ".1"))
                self._fh = self.path.open("ab")

    def flush(self) -> None:
        with self._lock:
            if not self._fh.closed:
                self._fh.flush()

    def close(self) -> None:
        with self._lock:
            self._fh.close()


class Source:
    """One configured source. Subclasses implement run() (threads) or arun() (the bus loop)."""

    can_send = False  # which write actions it takes: see writes.py

    def __init__(self, cfg: dict, ctx) -> None:
        self.cfg = cfg
        self.id = cfg["id"]
        self.ctx = ctx
        self.state = "stopped"
        self.error = ""
        self.since = time.time()
        self.counts = {"items": 0, "faults": 0, "bytes": 0, "not_logged": 0}
        self.last_item = 0.0
        self.stopping = threading.Event()
        self.delay = 1.0
        self._said = ""
        self.capture: Capture | None = None

    # Lifecycle ---------------------------------------------------------------

    def start(self) -> None:
        self.stopping.clear()
        self.state = "starting"
        if self.cfg.get("capture"):
            name = f"{self.id}.bin"
            self.capture = Capture(self.ctx.state_dir / "captures" / name, int(self.cfg.get("capture_mb", 8)) << 20)
        self._begin()

    def _begin(self) -> None:
        self._thread = threading.Thread(target=self._loop, name=f"src-{self.id}", daemon=True)
        self._thread.start()

    def stop(self, wait: float = 3.0) -> None:
        self.stopping.set()
        self.close()
        thread = getattr(self, "_thread", None)
        if thread and thread is not threading.current_thread():
            thread.join(wait)
        if self.capture:
            self.capture.close()
            self.capture = None
        self.state = "stopped"

    def close(self) -> None:
        """Release the port or socket so a blocked read returns. Called from another thread."""

    def _loop(self) -> None:
        while not self.stopping.is_set():
            try:
                self.run()
            except Exception as err:  # noqa: BLE001 - a source must never take the app down
                if self.stopping.is_set():
                    break
                self.fail(err)
            else:
                if self.stopping.is_set():
                    break
            self.cleanup()
            self.stopping.wait(self.delay)
            self.delay = min(self.delay * 2, 30.0)
        self.cleanup()

    def run(self) -> None:
        raise NotImplementedError

    def cleanup(self) -> None:
        """Close what run() opened. Safe to call twice."""

    # State --------------------------------------------------------------------

    def running(self, note: str = "") -> None:
        """Connected and reading. Resets the retry pause and clears the error."""
        self.delay = 1.0
        if self.state != "running":
            self.state = "running"
            self.error = ""
            self.since = time.time()
            self._said = ""
            self.ctx.record(self.id, {"summary": note or "started", "bytes": "", "fields": {}, "faults": [],
                                      "ok": True}, kind="status")

    def fail(self, err) -> None:
        text = str(err) or err.__class__.__name__
        if isinstance(err, PermissionError) or "Permission denied" in text:
            text += " (is the tool's user in the right group, and the device present?)"
        self.state = "error"
        self.error = text[:300]
        if text != self._said:
            self._said = text
            self.ctx.record(self.id, {"summary": text[:300], "bytes": "", "fields": {}, "faults": [], "ok": False},
                            kind="error")

    def emit(self, item: dict) -> None:
        self.last_item = time.time()
        self.ctx.record(self.id, item)

    def got_bytes(self, data: bytes) -> None:
        self.counts["bytes"] += len(data)
        if self.capture:
            self.capture.write(data)

    def status(self) -> dict:
        return {"id": self.id, "name": self.cfg.get("name", self.id), "type": self.cfg["type"], "state": self.state,
                "error": self.error, "since": self.since, "counts": dict(self.counts), "last_item": self.last_item,
                "can_send": self.can_send and self.state == "running", "extra": self.extra()}

    def extra(self) -> dict:
        return {}


class AsyncSource(Source):
    """A source that runs as a task on the manager's bus loop (Modbus polls)."""

    def _begin(self) -> None:
        self._stop_evt: asyncio.Event | None = None
        self._future = asyncio.run_coroutine_threadsafe(self._aloop(), self.ctx.loop)

    async def _aloop(self) -> None:
        self._stop_evt = asyncio.Event()
        while not self.stopping.is_set():
            try:
                await self.arun()
            except Exception as err:  # noqa: BLE001
                if self.stopping.is_set():
                    break
                self.fail(err)
            if await self.sleep(self.delay):
                break
            self.delay = min(self.delay * 2, 30.0)
        await self.aclose()

    async def sleep(self, seconds: float) -> bool:
        """Wait, or return True at once when the source is being stopped."""
        if self._stop_evt is None:
            return self.stopping.is_set()
        try:
            await asyncio.wait_for(self._stop_evt.wait(), max(seconds, 0))
        except (asyncio.TimeoutError, TimeoutError):
            pass
        return self.stopping.is_set()

    async def arun(self) -> None:
        raise NotImplementedError

    async def aclose(self) -> None:
        pass

    def stop(self, wait: float = 3.0) -> None:
        self.stopping.set()
        evt = getattr(self, "_stop_evt", None)
        if evt is not None:
            self.ctx.loop.call_soon_threadsafe(evt.set)
        future = getattr(self, "_future", None)
        if future is not None:
            # Let a request in flight finish (never cancel mid-request); cancel only if it hangs.
            try:
                future.result(wait)
            except Exception:  # noqa: BLE001
                future.cancel()
        if self.capture:
            self.capture.close()
            self.capture = None
        self.state = "stopped"


class Sink:
    """Feeds a stream decoder and calls idle() once the line has been quiet for idle_ms."""

    def __init__(self, source: Source, decoder, idle_ms: float, extra: dict | None = None) -> None:
        self.source = source
        self.decoder = decoder
        self.idle_s = max(idle_ms, 0) / 1000
        self.last = 0.0
        self.pending = False
        self.extra = extra or {}

    def _emit(self, items: list[dict]) -> None:
        for item in items:
            if self.extra:
                item["fields"] = {**item["fields"], **self.extra}
            self.source.emit(item)

    def got(self, data: bytes) -> None:
        self.source.got_bytes(data)
        self._emit(self.decoder.feed(data))
        self.last = time.monotonic()
        self.pending = True

    def tick(self, force: bool = False) -> None:
        if self.pending and (force or time.monotonic() - self.last >= self.idle_s):
            self.pending = False
            self._emit(self.decoder.idle())
