"""Gear that is read all the time by a thread of its own, faster than the poller asks.

The poller still calls read_sync() at the source's interval and logs what it
gets, so such a source is charted, logged and watched like any other. In
between, the newest samples are kept in memory (Ring) for the pages that show
them as they come.

What is stored: one figure per reading and interval, and only when it moved
(`thins`, see poller.Sieve). The fast samples themselves are never written to
the log: a USB tester sends 100 a second, which would be 26 million rows a day.
"""

from __future__ import annotations

import math
import os
import threading
import time
from array import array

from ..units import Reading


class Ring:
    """The newest samples: a time and some numbers each. None is kept as NaN. The oldest are dropped."""

    def __init__(self, columns: int, size: int) -> None:
        self.size, self.n = size, 0
        self.t = array("d", bytes(8 * size))
        self.cols = [array("f", bytes(4 * size)) for _ in range(columns)]
        self.lock = threading.Lock()

    def add(self, t: float, values) -> None:
        with self.lock:
            i = self.n % self.size
            self.t[i] = t
            for col, v in zip(self.cols, values):
                col[i] = math.nan if v is None else v
            self.n += 1

    def clear(self) -> None:
        with self.lock:
            self.n += self.size              # a reader's place stays good, and everything before it is gone
            self.t = array("d", bytes(8 * self.size))

    def after(self, seen: int) -> tuple[int, list[tuple]]:
        """(the place to ask from next time, [(t, value, ...)]) for what came after `seen`."""
        with self.lock:
            first = max(seen, self.n - self.size, 0)
            out = [(self.t[i % self.size], *(c[i % self.size] for c in self.cols)) for i in range(first, self.n)]
            return self.n, [row for row in out if row[0]]

    def between(self, lo: float, hi: float) -> list[tuple]:
        """The samples of a stretch of time. Times only grow, so both ends are found by halving."""
        with self.lock:
            a, b = max(self.n - self.size, 0), self.n

            def at(want: float) -> int:
                i, j = a, b
                while i < j:
                    m = (i + j) // 2
                    if self.t[m % self.size] < want:
                        i = m + 1
                    else:
                        j = m
                return i

            return [(self.t[i % self.size], *(c[i % self.size] for c in self.cols)) for i in range(at(lo), at(hi)) if self.t[i % self.size]]


def thin(rows: list[tuple], points: int) -> list[tuple]:
    """Fewer rows for a chart, two for each step: every column's lowest and then its highest, so a dip or a peak stays."""
    if len(rows) <= points:
        return rows
    size = -(-len(rows) * 2 // points)
    out = []
    for i in range(0, len(rows), size):
        part = rows[i:i + size]
        cols = [[v for v in col if v == v] or [math.nan] for col in list(zip(*part))[1:]]
        out.append((part[0][0], *(min(c) for c in cols)))
        if len(part) > 1:
            out.append((part[len(part) // 2][0], *(max(c) for c in cols)))
    return out


class Stream:
    """The base of such a driver. A kind says how to open its device, and how to read the next of it.

    connect() -> port       open it (raises)
    begin(port)             say hello; may be nothing
    step(port)              read some and put it in the ring; blocks for a short time at most
    end(port)               leave it as it likes to be left
    take() -> Reading       what the poller logs, from what came since the last time
    """

    blocking = True
    thins = True              # the poller leaves out what has not moved
    grain: dict[str, float] = {}   # by unit, what is only noise
    gear = ""                 # usbtester, dmm or eload: how the pages find their devices
    simulated = False
    speed = 1.0               # a demo's hours pass faster
    columns: tuple[str, ...] = ()
    size = 1000
    patience = 3.0            # how long the first reading may take

    def __init__(self, cfg: dict, ctx) -> None:
        self.cfg, self.ctx = cfg, ctx
        self.clock, self.sleep = time.time, time.sleep
        self.ring = Ring(len(self.columns), self.size)
        self.gate = threading.RLock()           # who may start and stop the thread
        self.io = threading.RLock()             # who may talk to the device
        self.port = None
        self.thread: threading.Thread | None = None
        self.halt = threading.Event()
        self.fresh = threading.Event()          # something was read since the last take()
        self.failed: Exception | None = None
        self.watched = 0.0                      # when a page last looked, for a kind that only hurries then

    # For a kind to fill in ------------------------------------------------------------

    def connect(self):
        raise NotImplementedError

    def begin(self, port) -> None:
        pass

    def step(self, port) -> None:
        raise NotImplementedError

    def end(self, port) -> None:
        pass

    def take(self) -> Reading:
        raise NotImplementedError

    def silence(self) -> Exception:
        """The error for a device that is there and says nothing."""
        return RuntimeError("no answer from the device")

    @property
    def retry(self) -> float:
        """The longest wait before it is looked for again. A look in /sys costs nothing; opening a serial port that is there might."""
        port = self.cfg.get("port")
        return 30.0 if self.cfg.get("host") or port and os.path.exists(port) else 5.0

    # The thread ----------------------------------------------------------------------------

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self) -> None:
        with self.gate:
            if self.running:
                return
            self.halt.clear()
            self.fresh.clear()
            self.failed = None
            self.port = self.connect()
            self.thread = threading.Thread(target=self._go, args=(self.port,), name=f"stream-{self.cfg.get('id', '')}", daemon=True)
            self.thread.start()

    def _go(self, port) -> None:
        try:
            with self.io:
                self.begin(port)
            while not self.halt.is_set():
                self.step(port)
        except Exception as err:  # noqa: BLE001 - whatever ended it is what the source shows
            self.failed = err
        finally:
            try:
                if self.failed is None:
                    self.end(port)
            except Exception:  # noqa: BLE001 - it is being closed anyway
                pass
            self.port = None
            port.close()
            self.fresh.set()               # nobody waits for a reading that will not come

    def read_sync(self) -> Reading:
        self.start()
        self.fresh.wait(self.patience)
        if self.failed is not None:
            self.close_sync()              # let it finish letting go, so the next read starts anew
            err, self.failed = self.failed, None
            raise err
        if not self.fresh.is_set():
            self.close_sync()              # a fresh start does more for a device that hangs than waiting does
            raise self.silence()
        self.fresh.clear()
        return self.take()

    def close_sync(self) -> None:
        with self.gate:
            self.halt.set()
            thread, self.thread = self.thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(4)
