"""The scope's samples without a break: a ring the kernel fills, the thread that keeps it queued, and the meter that says
when samples went missing.

The scope has no way to say it lost something: when its 2 KB are full it drops what comes, and the stream goes on as if
nothing had happened. What gives it away is time. Its clock is a crystal, so after a second at 24 MB/s there have to be 24
MB. Losses (below) watches for the stream falling behind the clock and not catching up again."""

from __future__ import annotations

import errno
import logging
import threading
import time

import numpy as np

from .hantek import ENDPOINT, Hantek, ScopeError, explain

log = logging.getLogger("scope")
RING = 16 * 1024 * 1024                       # bytes: 0.7 s at 24 MB/s, 80 s at 200 kB/s
AHEAD = 0.2                                   # seconds of reads queued at the kernel, for when everything else is busy
MOST_AHEAD = 5_000_000                        # bytes of them: the kernel allows 16 MB for all USB programs together
SKIP = 8192                                   # bytes after a start that are not shown: the converter settles, and the first
#                                               packets came while nothing was queued yet


class Ring:
    """The last RING bytes. Positions count bytes since the start and never go back."""

    def __init__(self, size: int = RING) -> None:
        self.data = np.zeros(size, np.uint8)
        self.size, self.written, self.guard = size, 0, 0

    def clear(self, guard: int = 0) -> None:
        self.written, self.guard = 0, guard

    @property
    def oldest(self) -> int:
        """The first byte that is still there, less the stretch the kernel may be filling."""
        return max(0, self.written + self.guard - self.size)

    def take(self, a: int, b: int, step: int = 1) -> np.ndarray:
        """Bytes a to b, every step-th, in one piece. A view when it can be, so use it before it is written over."""
        size = self.size
        i, j = a % size, a % size + (b - a)
        if j <= size:
            return self.data[i:j:step]
        first = self.data[i:size:step]
        return np.concatenate((first, self.data[(-(size - i)) % step:j - size:step]))


class Losses:
    """How far the stream has fallen behind the scope's clock.

    Data arrives late by whatever the computer was busy with, and catches up; only what is lost stays lost. So of the
    lateness seen in each stretch of time the least counts, and when that least grows, samples are missing. A break
    shorter than SMALLEST cannot be told from an unlucky stretch."""

    STRETCH = 0.2
    SMALLEST = 0.001

    def __init__(self, flow: float, slack: float = 0.0) -> None:
        self.flow = flow                      # bytes a second
        self.smallest = max(self.SMALLEST, slack)
        self.began: float | None = None
        self.least = self.before = None
        self.until = 0.0
        self.seconds = 0.0                    # lost in all
        self.recent: list[tuple] = []         # (first byte, last byte, seconds lost, when)
        self.at = self.at_before = 0

    def note(self, total: int, now: float) -> float:
        """Bytes received so far. Returns the seconds of signal found missing just now, usually 0."""
        if self.began is None:
            self.began, self.first, self.until = now, total, now + self.STRETCH / 8        # a short one, to start from
            self.at = self.at_before = total
            return 0.0
        late = (now - self.began) - (total - self.first) / self.flow
        self.least = late if self.least is None else min(self.least, late)
        if now < self.until:
            return 0.0
        gone, least = 0.0, self.least
        if self.before is None:
            self.before = least
        elif least - self.before > self.smallest:
            gone = least - self.before
            self.seconds += gone
            self.recent = [r for r in self.recent if now - r[3] < 60][-50:] + [(self.at_before, total, gone, now)]
            self.before = least
        elif least < self.before:
            self.before = least               # the first stretch was a late one
        else:
            self.before += (least - self.before) * 0.2          # the two clocks are not quite alike
        # A break in the middle of a stretch shows only in the next, which has nothing from before it.
        self.until, self.least, self.at, self.at_before = now + self.STRETCH, None, total, self.at
        return gone

    def often(self, now: float, seconds: float = 2.0) -> int:
        """In how many stretches lately something went missing. A link that is too slow loses in every one."""
        return sum(1 for r in self.recent if now - r[3] <= seconds)

    def share(self, now: float, seconds: float = 3.0) -> float:
        """What part of the signal went missing lately."""
        span = min(seconds, max(self.STRETCH, now - (self.began or now)))
        return min(1.0, sum(r[2] for r in self.recent if now - r[3] <= seconds) / span)

    def inside(self, a: int, b: int) -> bool:
        """Whether something is missing between two places in the stream."""
        return any(r[0] < b and r[1] > a for r in self.recent)


def slot_for(flow: float) -> int:
    """Bytes in one read: about 5 ms of them, so a slow picture moves smoothly and a fast one costs few turns."""
    size = 512
    while size < 65536 and size * 2 <= flow * 0.005:
        size *= 2
    return size


class Stream(threading.Thread):
    """Reads a started scope into a ring until stopped. tell() is called after each arrival."""

    def __init__(self, scope: Hantek, ring: Ring, tell, clock=time.monotonic) -> None:
        super().__init__(name="scope-stream", daemon=True)
        self.scope, self.ring, self.tell, self.clock = scope, ring, tell, clock
        flow = scope.now.flow
        self.slot = slot_for(flow)
        self.slots = ring.size // self.slot
        self.depth = max(4, min(self.slots // 4, MOST_AHEAD // self.slot, int(AHEAD * flow / self.slot) + 2))
        self.losses = Losses(flow, slack=1.5 * self.slot / flow if self.slot / flow > 0.004 else 0.0)
        self.error: ScopeError | None = None
        self.stumbled = False                 # a packet came short, and what follows would not line up: start again
        self.halt = threading.Event()
        self.lost_now = 0
        ring.clear(guard=2 * self.slot)

    def run(self) -> None:
        dev, ring, slot = self.scope.dev, self.ring, self.slot
        scrap = [np.zeros(512, np.uint8) for _ in range(2)]
        try:
            self.scope.start()
            for i, s in enumerate(scrap):     # the packets that end the run before
                dev.queue(-1 - i, s, ENDPOINT)
            ahead = 0
            for ahead in range(self.depth):
                try:
                    dev.queue(ahead, self.room(ahead), ENDPOINT)
                except OSError as err:
                    if err.errno != errno.ENOMEM or ahead < 6:
                        raise
                    ahead -= 1                # another USB program has the memory: go on with less
                    break
            ahead += 1
            silent = self.clock()
            while not self.halt.is_set():
                got = dev.reap(0.25)
                now = self.clock()
                if not got:
                    if now - silent > 1.5:
                        raise OSError(errno.ETIMEDOUT, "no data")
                    continue
                silent = now
                for tag, size in got:
                    if tag < 0:
                        continue
                    if size != slot:
                        self.stumbled = True
                        self.tell()
                        return
                    ring.written += slot
                    dev.queue(ahead, self.room(ahead), ENDPOINT)
                    ahead += 1
                if self.losses.note(ring.written, now):
                    self.lost_now += 1
                self.tell()
        except OSError as err:
            if not self.halt.is_set():
                self.error = err if isinstance(err, ScopeError) else explain(err, self.scope.entry.node)
                self.tell()
        finally:
            try:
                dev.cancel()
            except OSError:
                pass

    def room(self, n: int) -> np.ndarray:
        at = n % self.slots * self.slot
        return self.ring.data[at:at + self.slot]

    def stop(self) -> None:
        self.halt.set()
        if self.is_alive():
            self.join(3.0)
        try:
            self.scope.stop()
        except OSError:
            pass
