"""The Hantek 6022 and its relatives: a Cypress FX2 with an 8-bit two-channel converter, which streams and does nothing
else. No trigger, no memory, no AC coupling.

Sources, by table:
- which USB ids are which scope, and what each is called after its firmware runs: libsigrok
  src/hardware/hantek-6xxx/api.c (dev_profiles); the ids Hantek's own driver leaves behind (04b5): the same file, and
  Hantek6022API's udev rules, which add 04b5:0120 for the DDS120
- loading the firmware: libsigrok src/ezusb.c, and the Cypress EZ-USB manual's request 0xA0
- the requests 0xE0 to 0xE5, the codes for rates and ranges, and that every request stops the sampling:
  sigrok-firmware-fx2lafw 0.1.7, include/scope.inc and hw/<model>/fw.c
- volts per step and the converter's middle: Hantek6022API LibUsbScope.py says (code - 128) x 10 V / 256 at the widest
  range; libsigrok's send_chunk says code x 10 V / 255 - 5 V. They differ by half a step. The first is used, and the zero
  and gain calibration takes care of the rest, which is far larger (5 to 10 % from the resistors, says Hantek6022API)
- what the link carries: OpenHantek6022 docs/limitations.md: 30 MB/s for one channel without loss, not 48; and that the
  first 2,000 samples after a start are not to be believed
- 20 MHz, 17.5 ns, +/-5 V, 35 V peak: Hantek6022BE manual, appendix A
- the 6022BL's H/P button: OpenHantek6022 README

The firmware is GPL and is not part of this tool: it is read from the Debian package sigrok-firmware-fx2lafw."""

from __future__ import annotations

import errno
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

FIRMWARE = Path(os.environ.get("SCOPE_FIRMWARE", "/usr/share/sigrok-firmware"))
WARM = (0x1D50, 0x608E)                       # every one of them, once the firmware runs. The version tells them apart
ANALYZER = (0x0925, 0x3881)                   # a 6022BL with its button on logic analyzer, and every cheap 24 MHz analyzer
ENDPOINT = 0x86
CPUCS = 0xE600                                # the 8051's reset, in the FX2's memory
LOAD = 0xA0
RANGE1, RANGE2, RATE, RUN, CHANNELS, COUPLING = 0xE0, 0xE1, 0xE2, 0xE3, 0xE4, 0xE5

RATES = {48e6: 48, 30e6: 30, 24e6: 24, 16e6: 16, 12e6: 12, 8e6: 8, 4e6: 4, 2e6: 2, 1e6: 1, 500e3: 50, 200e3: 20, 100e3: 10}
RANGES = {5.0: 1, 2.5: 2, 1.0: 5, 0.5: 10}    # volts either side of zero at the socket -> the code for it
ZERO = 128.0
FIFO = 2048                                   # bytes the scope can hold: four packets of 512
STREAM_MOST = 24e6                            # bytes a second taken without a break. OpenHantek loses none up to 30e6
BURST_MOST = 48e6                             # bytes a second for the first moments after a start, while the 2 KB last
BURST_SURE = 6144                             # bytes that come through whole then: 2048 / (1 - 33/48), at 33 MB/s drained
SETTLE = 2048                                 # bytes to throw away after a start
BANDWIDTH, RISE = 20e6, 17.5e-9
INPUT_LIMIT = 35.0


class ScopeError(OSError):
    """Something about the scope that a person can do something about. Its text says what."""

    def __str__(self) -> str:                 # without the number that OSError puts in front
        return str(self.strerror or "")


@dataclass(frozen=True)
class Model:
    id: str
    name: str
    cold: tuple                               # USB ids before the firmware
    version: int                              # bcdDevice after it
    firmware: str
    couples: bool = False                     # AC and DC can be switched
    note: str = ""


MODELS = (
    Model("6022be", "Hantek 6022BE", ((0x04B4, 0x6022), (0x04B5, 0x6022)), 1, "fx2lafw-hantek-6022be.fw"),
    Model("dso2020", "Voltcraft DSO-2020", ((0x04B4, 0x2020),), 1, "fx2lafw-hantek-6022be.fw",
          note="The same circuit as a Hantek 6022BE, and it calls itself one once it runs."),
    Model("6022bl", "Hantek 6022BL", ((0x04B4, 0x602A), (0x04B5, 0x602A)), 3, "fx2lafw-hantek-6022bl.fw"),
    Model("dds120", "SainSmart DDS120", ((0x8102, 0x8102), (0x04B5, 0x0120)), 2, "fx2lafw-sainsmart-dds120.fw", couples=True),
    Model("mdso", "YiXingDianZi MDSO", ((0xD4A2, 0x5660),), 4, "fx2lafw-yixingdianzi-mdso.fw"),
)


def model_of(entry) -> tuple[Model | None, bool]:
    """(which scope a USB device is, whether its firmware runs). (None, True) is this firmware on something unknown."""
    if (entry.vid, entry.pid) == WARM:
        return next((m for m in MODELS if m.version == entry.version), None), True
    return next((m for m in MODELS if (entry.vid, entry.pid) in m.cold), None), False


def find(bus) -> list[tuple]:
    """[(entry, model, running)] of every scope plugged in."""
    out = []
    for e in bus.list():
        model, warm = model_of(e)
        if model:
            out.append((e, model, warm))
    return out


def in_analyzer_mode(bus) -> bool:
    return any((e.vid, e.pid) == ANALYZER for e in bus.list())


def explain(err: OSError, node: str = "") -> ScopeError:
    """What went wrong with the USB device, in words."""
    if err.errno in (errno.EBUSY, errno.EWOULDBLOCK, errno.EAGAIN):
        from benchkit import ports
        who = ports.holder(node) if node else ""
        return ScopeError(err.errno, f"The scope is in use by {who or 'another program'}. Close it there, and it shows up here within a few seconds.")
    if err.errno in (errno.EACCES, errno.EPERM):
        return ScopeError(err.errno, "This device is not allowed to use the scope yet. Installing the tool again sets that up, then unplug the scope and plug it back in.")
    if err.errno in (errno.ENODEV, errno.ENOENT, errno.ESHUTDOWN):
        return ScopeError(errno.ENODEV, "The scope was unplugged.")
    if err.errno == errno.ENOMEM:
        return ScopeError(err.errno, "There is not enough memory for USB left. Close another tool that uses a USB camera or radio.")
    return ScopeError(err.errno or errno.EIO, "The scope stopped answering. Unplug it, wait two seconds and plug it back in. A cable or hub that drops out does this too.")


def load_firmware(bus, entry, model: Model, folder: Path | None = None) -> None:
    """Give the scope the program it runs. It lives in the scope's memory until the plug is pulled; nothing in it lasts."""
    path = (folder or FIRMWARE) / model.firmware
    try:
        code = path.read_bytes()
    except OSError:
        raise ScopeError(errno.ENOENT, "The program the scope needs is missing on this device. It comes with the package "
                                       "sigrok-firmware-fx2lafw: install the tool again to get it.") from None
    if not 1024 <= len(code) <= 0x4000:
        raise ScopeError(errno.EINVAL, "The program for the scope on this device is damaged. Install the tool again.")
    dev = bus.open(entry)
    try:
        dev.control(LOAD, CPUCS, b"\x01")
        for at in range(0, len(code), 4096):
            dev.control(LOAD, at, code[at:at + 4096])
        dev.control(LOAD, CPUCS, b"\x00")     # it starts, and a moment later leaves the bus and comes back as itself
    finally:
        dev.close()


@dataclass
class Setup:
    """How the scope is to sample."""
    rate: float = 1e6
    channels: int = 2                         # 1 sends only channel 1, in half the bytes
    ranges: list = field(default_factory=lambda: [5.0, 5.0])
    ac: list = field(default_factory=lambda: [False, False])

    @property
    def flow(self) -> float:
        """Bytes a second."""
        return self.rate * self.channels


class Hantek:
    """An open scope whose firmware runs."""

    def __init__(self, bus, entry, model: Model) -> None:
        self.entry, self.model = entry, model
        self.dev = bus.open(entry)
        self.now: Setup | None = None

    def setup(self, s: Setup) -> None:
        """Every one of these requests also stops the sampling, so the order does not matter and start() comes last."""
        self.dev.control(RATE, 0, bytes([RATES[s.rate]]))
        self.dev.control(RANGE1, 0, bytes([RANGES[s.ranges[0]]]))
        self.dev.control(RANGE2, 0, bytes([RANGES[s.ranges[1]]]))
        self.dev.control(CHANNELS, 0, bytes([s.channels]))
        if self.model.couples:
            self.dev.control(COUPLING, 0, bytes([(0 if s.ac[0] else 0x01) | (0 if s.ac[1] else 0x10)]))
        self.now = s

    def start(self) -> None:
        self.dev.control(RUN, 0, b"\x01")

    def stop(self) -> None:
        self.dev.control(RUN, 0, b"\x00")

    def burst(self, room, catchers) -> int:
        """Start, and take the first bytes into room at once. Returns how many of them are good, from SETTLE on; 0 when the
        start was not clean and it has to be done again.

        The requests that end one run and begin the next each end a packet early, and the scope still holds up to 2 KB of
        the run before. So first those are taken away, and two small reads stand in front of the large one to catch what is
        left over."""
        self.stop()
        self.dev.queue("old", catchers[0], ENDPOINT)
        self.dev.reap(0.0012)
        self.dev.cancel()
        self.dev.queue("a", catchers[1], ENDPOINT)
        self.dev.queue("b", catchers[2], ENDPOINT)
        self.dev.queue("room", room, ENDPOINT)
        try:
            self.start()
            end = time.monotonic() + 0.5
            while time.monotonic() < end:
                for tag, got in self.dev.reap(0.1):
                    if tag == "room":
                        return got if got == room.nbytes else 0
            return 0
        finally:
            self.dev.cancel()

    def close(self) -> None:
        try:
            self.stop()
        except OSError:
            pass
        self.dev.close()
