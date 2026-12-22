"""A pretend 6022 on a pretend USB bus, with the ways of the real one (sources in hantek.py):

- it turns up without firmware, takes it with request 0xA0, leaves the bus and comes back a second later as 1d50:608e
- every request stops the sampling and ends a packet early, and what its 2 KB still held comes out first
- when the 2 KB are full it drops samples and says nothing: at 48 MB/s after the first 6 KB, and whenever the host is late
- the first samples after a start are off, and zero and gain are off by a few per cent, on each channel its own
- it can be pulled out in the middle

Tests drive it on a clock of their own; the demo runs it in real time."""

from __future__ import annotations

import errno
import os
import threading
import time
from collections import OrderedDict, deque
from dataclasses import replace

import numpy as np

from . import hantek, signals
from .usbfs import Entry, UsbError

LINK = 33e6                                   # bytes a second a Raspberry Pi 4's USB takes from a bulk endpoint, about
COMES_BACK = 1.2                              # seconds from the end of the firmware to the new device
GAINS = (1.04, 0.97)                          # what the resistors do to it
OFFS = (3.0, -2.0)                            # steps


def _gone(code=errno.ENODEV):
    return UsbError(code, os.strerror(code))


class FakeBus:
    def __init__(self, scene: str = "square", model: str = "6022be", cold: bool = False, clock=time.monotonic, sleep=time.sleep) -> None:
        self.clock, self.sleep = clock, sleep
        self.model = next(m for m in hantek.MODELS if m.id == model)
        self.scene, self.link, self.busy = scene, LINK, False
        self.probes = lambda: (1, 1)          # how the switches on the two probes stand
        self.stumbles = 0                     # how many of the next reads end early
        self.capacitor = False                # one in front of channel 1's tip, as for the ripple test
        self.perfect = False                  # no errors of zero and gain, for tests of the arithmetic
        self.lock = threading.RLock()
        self.others: list[Entry] = []         # whatever else is plugged in
        self.number, self.appears = 7, 0.0
        self.loaded = b""
        self.entry: Entry | None = self._cold() if cold else self._warm()
        self.device: FakeFx2 | None = None
        self.tables: OrderedDict = OrderedDict()

    def _cold(self) -> Entry:
        vid, pid = self.model.cold[0]
        return Entry(vid, pid, 0, "1-1.2", f"/dev/bus/usb/001/{self.number:03d}")

    def _warm(self) -> Entry:
        return Entry(*hantek.WARM, self.model.version, "1-1.2", f"/dev/bus/usb/001/{self.number:03d}", "fx2lafw", self.model.name)

    def list(self) -> list[Entry]:
        with self.lock:
            there = self.entry is not None and self.clock() >= self.appears
            return self.others + ([self.entry] if there else [])

    def open(self, entry: Entry) -> "FakeFx2":
        with self.lock:
            if entry not in self.list():
                raise _gone()
            if self.busy or (self.device and not self.device.closed):
                raise _gone(errno.EBUSY)
            self.device = FakeFx2(self, warm=(entry.vid, entry.pid) == hantek.WARM)
            return self.device

    def booted(self) -> None:
        """The firmware runs: this device goes, and another one comes."""
        self.number += 1
        self.entry, self.appears = self._warm(), self.clock() + COMES_BACK

    def unplug(self) -> None:
        with self.lock:
            if self.device:
                self.device.pulled = True
            self.entry = None

    def plug(self, cold: bool = True) -> None:
        with self.lock:
            self.number += 1
            self.entry = self._cold() if cold else self._warm()

    def show(self, scene: str) -> None:
        if scene not in signals.SCENES:
            raise KeyError(scene)
        self.scene = scene

    def volts(self, rate: float) -> list[np.ndarray]:
        key = (self.scene, rate)
        with self.lock:
            if key not in self.tables:
                self.tables[key] = signals.table(self.scene, rate)
                while len(self.tables) > 3:
                    self.tables.popitem(last=False)
            self.tables.move_to_end(key)
            return self.tables[key]


class _Read:
    __slots__ = ("tag", "array", "fill", "at")

    def __init__(self, tag, array, at: float) -> None:
        self.tag, self.array, self.fill, self.at = tag, array, 0, at


class FakeFx2:
    """The same calls as usbfs.Device."""

    def __init__(self, bus: FakeBus, warm: bool) -> None:
        self.bus, self.warm, self.closed, self.pulled = bus, warm, False, False
        self.regs = {hantek.RATE: 1, hantek.RANGE1: 1, hantek.RANGE2: 1, hantek.CHANNELS: 2, hantek.COUPLING: 0x11}
        self.flying: deque[_Read] = deque()
        self.done: list[tuple] = []
        self.stale: list[int] = []            # packets left in the 2 KB from the run before
        self.running, self.held = False, False
        self.lost = 0                         # samples dropped so far, for the tests to compare with

    # What the host sees -------------------------------------------------------------------

    def _check(self) -> None:
        if self.pulled or self.closed:
            raise _gone()

    def control(self, request: int, value: int, data: bytes, timeout: float = 1.0) -> None:
        self._check()
        if request == hantek.LOAD:
            if value == hantek.CPUCS:
                self.held = bool(data[0])
                if self.held:
                    self.bus.loaded = b""
                elif len(self.bus.loaded) >= 1024:
                    self.bus.booted()
                    self.pulled = True
            else:
                if not self.held or value != len(self.bus.loaded):
                    raise _gone(errno.EPIPE)
                self.bus.loaded += data
            return
        if not self.warm or not hantek.RANGE1 <= request <= 0xE6:
            raise _gone(errno.EPIPE)          # the endpoint stalls: nobody there knows the request
        if self.running:
            self.running = False
            self.stale = [512] * 4 if self.flow > self.bus.link or not self.flying else [int(self.bus.clock() * 1e6) % 512]
        else:
            self.stale.append(0)
        self._pump()
        if request == hantek.RUN:
            if data[0] == 1:
                self.stale = []
                self._start()
        else:
            self.regs[request] = data[0]

    def queue(self, tag, array, endpoint: int) -> None:
        self._check()
        if endpoint != hantek.ENDPOINT:
            raise _gone(errno.EINVAL)
        self.flying.append(_Read(tag, array, self.bus.clock()))
        if not self.running:
            self._pump()

    def reap(self, timeout: float) -> list[tuple]:
        end = self.bus.clock() + timeout
        while True:
            self._check()
            self._deliver()
            if self.done:
                out, self.done = self.done, []
                return out
            now = self.bus.clock()
            if now >= end or not self.flying:
                if self.flying or not self.running:
                    self.bus.sleep(max(0.0, end - now))
                return []
            ready = self._ready(self.flying[0])[0] if self.running else end
            self.bus.sleep(max(1e-5, min(end, ready) - now))

    def cancel(self) -> None:
        self.flying.clear()
        self.done = []

    def clear_halt(self, endpoint: int) -> None:
        self._check()

    def close(self) -> None:
        self.closed = True

    # What the scope does ------------------------------------------------------------------

    def _pump(self) -> None:
        while self.stale and self.flying:
            size, head = self.stale.pop(0), self.flying[0]
            head.array[head.fill:head.fill + size] = 90
            head.fill += min(size, head.array.nbytes - head.fill)
            if size < 512 or head.fill >= head.array.nbytes:
                self.done.append((head.tag, head.fill))
                self.flying.popleft()

    @property
    def rate(self) -> float:
        return next(r for r, code in hantek.RATES.items() if code == self.regs[hantek.RATE])

    @property
    def flow(self) -> float:
        return self.rate * self.regs[hantek.CHANNELS]

    def _held(self) -> tuple:
        """What the probes are on, and how."""
        return self.bus.scene, tuple(self.bus.probes()), self.bus.capacitor

    def _start(self) -> None:
        rate, n = self.rate, self.regs[hantek.CHANNELS]
        volts = self.bus.volts(rate)          # before the clock starts: drawing it takes a moment
        self.scene = self._held()
        self.codes = np.empty((volts[0].size, n), np.uint8)
        for ch in range(n):
            span = next(r for r, code in hantek.RANGES.items() if code == self.regs[hantek.RANGE1 + ch])
            v = volts[ch] / self.scene[1][ch]
            if self.bus.model.couples and not self.regs[hantek.COUPLING] & (0x01, 0x10)[ch] or self.bus.capacitor and ch == 0:
                v = v - v.mean()
            gain, off = (1.0, 0.0) if self.bus.perfect else (GAINS[ch], OFFS[ch])
            np.clip(np.rint(v * (gain * 128 / span) + hantek.ZERO + off), 0, 255, out=v if v is not volts[ch] else (v := v.copy()))
            self.codes[:, ch] = v
        self.began = self.free = self.bus.clock()
        self.sent = 0                         # bytes
        self.frame = 0                        # the sample that goes out next, counted from the start
        self.running = True

    def _ready(self, read: _Read) -> tuple[float, int]:
        """When this read will be full, and which sample it begins with."""
        n, rate = self.regs[hantek.CHANNELS], self.rate
        begin = max(self.free, read.at)
        made = int((begin - self.began) * rate)
        room = hantek.FIFO // n
        frame = self.frame
        if self.flow <= self.bus.link and made - frame > room:
            frame = made - room               # nobody asked for a while, and the 2 KB ran over
        size = read.array.nbytes
        by_link = begin + size / self.bus.link
        if self.flow > self.bus.link:
            return by_link, frame
        return max(by_link, self.began + (frame + size // n) / rate), frame

    def _deliver(self) -> None:
        if not self.running:
            return
        if self.scene != self._held():
            self._restart()
        while self.flying:
            head = self.flying[0]
            ready, frame = self._ready(head)
            if ready > self.bus.clock():
                return
            if self.bus.stumbles:             # a packet that ends early, for no reason the host will ever know
                self.bus.stumbles -= 1
                self.done.append((self.flying.popleft().tag, 100))
                return
            n, size = self.regs[hantek.CHANNELS], head.array.nbytes
            self.lost += frame - self.frame
            if self.flow <= self.bus.link:
                self._copy(head.array, frame, size // n)
                self.frame = frame + size // n
            else:
                whole = hantek.FIFO / (1 - self.bus.link / self.flow)
                for at in range(0, size, 512):
                    s = self.sent + at
                    late = max(0.0, s - whole) * (self.flow / self.bus.link - 1)
                    place = int((s + late) // n)
                    self.lost += max(0, place - self.frame)
                    self._copy(head.array[at:at + 512], place, 512 // n)
                    self.frame = place + 512 // n
            self.sent += size
            self.free = ready
            self.flying.popleft()
            self.done.append((head.tag, size))

    def _restart(self) -> None:
        """Somebody put the probe on something else."""
        keep = (self.began, self.free, self.sent, self.frame)
        self._start()
        self.began, self.free, self.sent, self.frame = keep

    def _copy(self, out: np.ndarray, frame: int, count: int) -> None:
        total, n = self.codes.shape
        flat, at, put = self.codes, frame % total, 0
        out = out.reshape(-1, n)
        while put < count:
            run = min(count - put, total - at)
            out[put:put + run] = flat[at:at + run]
            put, at = put + run, 0
        if frame < 2400:                      # the converter settles
            k = np.arange(frame, frame + count)
            out[:] = np.clip(out + (70 * np.exp(-k / 150))[:, None], 0, 255)

    def __repr__(self) -> str:
        return f"<FakeFx2 {replace(self.bus.entry) if self.bus.entry else 'gone'}>"
