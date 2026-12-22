"""The two pins: a 38 kHz receiver on a header pin, and an infrared LED on SPI's data pin.

Receiving. The receiver module takes the carrier off, so what reaches the pin is marks (low) and spaces (high) of
half a millisecond and more. The kernel puts a time on every change (libgpiod), which is far finer than that needs.

Sending. The carrier has to be steady to a percent, which no program's own timing is. SPI's clock is: each bit on MOSI
(GPIO 10) lasts exactly one tick, so the carrier is drawn as bits, three to a period: 1 0 0 is 38 kHz at a third on.
What the kernel's driver (drivers/spi/spi-bcm2835.c) and a Raspberry Pi 4 say about that, measured on one with 6.18:

- The clock is the core clock divided by an even number from 2 to 65536: 500 MHz / 4386 = 114.0 kHz, three times
  38.0 kHz to a hundredth of a percent.
- From 96 bytes on the driver uses DMA, and the bytes follow each other without a pause. Shorter messages it feeds by
  interrupt, and then the controller rests for one tick after each byte, which would break up the carrier. So nothing
  shorter is ever sent: a short signal is filled up with silence.
- One message is at most 4096 bytes (spidev.bufsiz), 0.29 s at that rate. Longer signals are cut in their silences.
- MOSI is low at rest and goes back to low after a transfer that ended in ones, so the LED is off between signals.
- The driver divides the core clock as it was when it started. An idle Raspberry Pi 4 slows that clock from 500 to
  200 MHz (core_freq_min; rpi_ws281x, which draws with SPI too, warns of it), and the carrier with it. So 7 ms of
  silence are sent and timed before a signal: when they took longer than they should, the processor is given something
  to do until the clock is back, and if it does not come back the division is corrected by what was measured.
"""

from __future__ import annotations

import ctypes
import errno
import fcntl
import glob
import os
import re
import select
import struct
import threading
import time
from pathlib import Path

CONSUMER = "ddt-remote"
SPI_MESSAGE, SPI_MODE, SPI_BITS = 0x40206B00, 0x40016B01, 0x40016B03
SPI_LEAST, SPI_MOST = 96, 4096      # bytes in one message
PER_PERIOD = 3                      # bits in one period of the carrier, one of them on
SEND_GPIO, SEND_PIN = 10, 19
CALL_S = 0.0003                     # what a message costs besides its bits, which comes off the silence before it
# Header pins that carry nothing else on a stock device, by GPIO, with their place. 24 lies between 3.3 V and ground.
RECEIVE = {24: 18, 23: 16, 25: 22, 17: 11, 27: 13, 22: 15, 5: 29, 6: 31, 16: 36, 26: 37}
EVENT = struct.Struct("<QIIII24x")  # struct gpio_v2_line_event: time, 1 rising 2 falling, line, counts
BUFFER = 1024


class WireError(RuntimeError):
    """A sentence for the screen."""


# ---------- Receiving ----------

class PinReceiver:
    """Changes of a header pin with the kernel's time for each."""

    how = "pin"

    def __init__(self, gpio: int) -> None:
        try:
            import gpiod
        except ImportError:
            raise WireError("The library this tool reads pins with is not installed. Install the tool again.") from None
        self.gpio, line = gpio, gpiod.line
        path = header_chip(gpiod)
        self.listen = gpiod.LineSettings(direction=line.Direction.INPUT, bias=line.Bias.PULL_UP, edge_detection=line.Edge.BOTH, event_clock=line.Clock.MONOTONIC)
        self.probe = gpiod.LineSettings(direction=line.Direction.INPUT, bias=line.Bias.PULL_DOWN)
        try:
            self.request = gpiod.request_lines(path, consumer=CONSUMER, event_buffer_size=BUFFER, config={gpio: self.listen})
        except OSError as err:
            if err.errno == errno.EBUSY:
                by = holder(gpiod, path, gpio)
                raise WireError(f"GPIO {gpio} is in use{' by ' + by if by else ''}. Release it there, or pick another pin.") from None
            if err.errno in (errno.EACCES, errno.EPERM):
                raise WireError("This tool is not allowed to use the pins. Its user needs the gpio group.") from None
            raise WireError(f"GPIO {gpio} could not be set up. Pick another pin.") from None
        self.level = lambda: int(self.request.get_value(gpio).value)

    def read(self, timeout: float) -> list[tuple[int, int]]:
        """[(time in µs, 1 for the start of a mark, 0 for its end)]. A receiver pulls the pin low for a mark."""
        if not select.select([self.request.fd], [], [], timeout)[0]:
            return []
        raw = os.read(self.request.fd, EVENT.size * BUFFER)
        return [(t // 1000, 1 if kind == 2 else 0) for t, kind, *_ in EVENT.iter_unpack(raw[:len(raw) // EVENT.size * EVENT.size])]

    def connected(self) -> bool:
        """Whether something holds the pin up against its own pull-down, as a receiver's output does with the 30 k\u03a9
        inside it (TSOP382, block diagram). A pin with nothing on it follows the pull."""
        self.request.reconfigure_lines({self.gpio: self.probe})
        time.sleep(0.002)
        up = self.level() == 1
        self.request.reconfigure_lines({self.gpio: self.listen})
        time.sleep(0.001)
        while self.read(0):
            pass                # the changes this made itself
        return up

    def close(self) -> None:
        try:
            self.request.release()
        except Exception:   # noqa: BLE001 - released already
            pass


def header_chip(gpiod) -> str:
    for path in sorted(glob.glob("/dev/gpiochip*")):
        if os.path.islink(path):
            continue
        try:
            with gpiod.Chip(path) as chip:
                info = chip.get_info()
                if info.label.startswith("pinctrl-") and info.num_lines >= 28:
                    return path
        except OSError as err:
            if err.errno in (errno.EACCES, errno.EPERM):
                raise WireError("This tool is not allowed to use the pins. Its user needs the gpio group.") from None
    raise WireError("This device has no 40-pin header that this tool knows. It is made for a Raspberry Pi.")


def holder(gpiod, path: str, gpio: int) -> str:
    """Who has the pin, in words."""
    try:
        with gpiod.Chip(path) as chip:
            by = chip.get_line_info(gpio).consumer or ""
    except OSError:
        return ""
    return {"ddt-header": "Pins and Buses", "": "", "kernel": "the system"}.get(by, "another program" if not by.startswith("onewire") else "the 1-Wire driver")


# From linux/lirc.h
LIRC_FEATURES, LIRC_SEND_MODE, LIRC_REC_MODE, LIRC_CARRIER, LIRC_DUTY = 0x80046900, 0x40046911, 0x40046912, 0x40046913, 0x40046915
CAN_SEND_PULSE, CAN_REC_MODE2, CAN_CARRIER = 0x2, 0x4 << 16, 0x100


class LircReceiver:
    """The kernel's own infrared receiver, where one is set up (gpio-ir and the like)."""

    how = "lirc"

    def __init__(self, path: str) -> None:
        self.path = path
        try:
            self.fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
            fcntl.ioctl(self.fd, LIRC_REC_MODE, struct.pack("I", 0x4))
        except OSError as err:
            raise lirc_trouble(err) from None
        self.at = 0

    def connected(self) -> bool:
        return True

    def read(self, timeout: float) -> list[tuple[int, int]]:
        if not select.select([self.fd], [], [], timeout)[0]:
            return []
        try:
            raw = os.read(self.fd, 4096)
        except BlockingIOError:
            return []
        except OSError as err:
            raise lirc_trouble(err) from None
        out = []
        now = time.monotonic_ns() // 1000
        for word in struct.unpack(f"<{len(raw) // 4}I", raw[:len(raw) // 4 * 4]):
            kind, value = word >> 24, word & 0xFFFFFF
            if kind == 1:
                out.append((self.at, 1))
                self.at += value
                out.append((self.at, 0))
            elif kind in (0, 3):
                self.at += value
        if self.at < now - 2_000_000:       # these are lengths and no times: keep near the clock the others use
            shift = now - self.at
            out = [(t + shift, k) for t, k in out]
            self.at = now
        return out

    def close(self) -> None:
        os.close(self.fd)


def lirc_trouble(err: OSError) -> WireError:
    if err.errno in (errno.EACCES, errno.EPERM):
        return WireError("This tool is not allowed to use the system's infrared device. Its user needs the video group.")
    if err.errno == errno.EBUSY:
        return WireError("Another program is using the system's infrared device.")
    return WireError("The system's infrared device could not be used.")


def lirc(features=None) -> dict[str, str]:
    """{"receive": path, "send": path} of the kernel's infrared devices, whichever there are."""
    out = {}
    for path in sorted(glob.glob("/dev/lirc*")):
        if not re.fullmatch(r"/dev/lirc\d{1,2}", path):
            continue
        try:
            fd = os.open(path, os.O_RDWR | os.O_CLOEXEC)
            try:
                can = struct.unpack("I", fcntl.ioctl(fd, LIRC_FEATURES, bytes(4)))[0]
            finally:
                os.close(fd)
        except OSError:
            continue
        if can & CAN_REC_MODE2:
            out.setdefault("receive", path)
        if can & CAN_SEND_PULSE:
            out.setdefault("send", path)
    return out


# ---------- Sending ----------

def draw(times: list[int], hz: int) -> tuple[bytes, int]:
    """Marks and spaces as bits, and the rate to send them at. Every edge is put where the sum of the times says, so
    rounding does not add up."""
    rate = hz * PER_PERIOD
    out, at, bits = [], 0, 0
    for i, us in enumerate(times):
        at += us
        if i % 2 == 0:
            n = max(1, round((at * hz) / 1e6 - bits / PER_PERIOD)) * PER_PERIOD    # whole periods of the carrier
            out.append("1" + "0" * (PER_PERIOD - 1))
            out[-1] *= n // PER_PERIOD
        else:
            n = max(1, round(at * rate / 1e6) - bits)
            out.append("0" * n)
        bits += n
    text = "".join(out)
    text += "0" * (8 + -len(text) % 8)       # and always an end in the dark
    return int(text, 2).to_bytes(len(text) // 8, "big").ljust(SPI_LEAST, b"\0"), rate


def pieces(times: list[int], hz: int, most: int = SPI_MOST) -> list[tuple[list[int], int]]:
    """A signal as parts that fit in one message, each with the silence after it, cut at the longest silences."""
    longest = int((most - 8) * 8 * 1e6 / (hz * PER_PERIOD))
    out: list[tuple[list[int], int]] = []
    todo = [(times, 0)]
    while todo:
        part, after = todo.pop(0)
        gaps = [(d, i) for i, d in enumerate(part) if i % 2]
        big = max(gaps, default=(0, 0))
        if big[0] < 20_000 and sum(part) <= longest:
            out.append((part, after))
        elif not gaps:
            raise WireError("That signal has a mark that is too long to send.")
        else:
            i = big[1]
            todo[:0] = [(part[:i], part[i]), (part[i + 1:], after)]
    return out


class SpiSender:
    """An LED on MOSI. port(data, rate) sends and returns the seconds it took."""

    how = "spi"

    def __init__(self, path: str = "", port=None, sleep=time.sleep, clock=time.perf_counter) -> None:
        self.port, self.sleep, self.clock = port or SpiPort(path), sleep, clock
        self.fix, self.checked, self.slow = 1.0, -1.0, False
        self.off = 0.0                  # how far the last signal's length was from what it should be

    def ready(self, rate: int) -> None:
        """Time a silence. Too long means the core clock is down: wake it, and if that fails allow for it."""
        if self.clock() - self.checked < 0.25:
            return                          # the last part was right, and the clock stays up for seconds after work
        n = 100
        want = n * 8 / rate + 0.00015
        end = self.clock() + 0.4
        while True:
            ratio = self.port(bytes(n), rate) / want
            if ratio < 1.12:
                self.fix, self.slow = 1.0, False
                return
            if self.clock() > end:
                break
            stop = self.clock() + 0.03
            while self.clock() < stop:
                pass                    # work: the clock follows the processor's load
        # The best of three, so that a moment without the processor does not count as a slow clock.
        ratio = min(self.port(bytes(400), rate) for _ in range(3)) / (3200 / rate + 0.00015)
        self.fix, self.slow = (max(1.0, min(4.0, ratio)), True) if ratio > 1.05 else (1.0, False)

    def send(self, times: list[int], hz: int) -> None:
        for part, after in pieces(times, hz):
            data, rate = draw(part, hz)
            for attempt in (0, 1):
                self.ready(rate)
                took = self.port(data, round(rate * self.fix))
                self.off = (took - 0.00015) / (len(data) * 8 / rate) - 1
                self.checked = self.clock() if abs(self.off) < 0.06 else -1.0
                if self.off < 0.3:
                    break               # a few percent are the call coming back late. More is the clock: once more
            if after:
                self.sleep(max(0.0, after / 1e6 - CALL_S))

    def close(self) -> None:
        self.port.close()


class SpiPort:
    def __init__(self, path: str) -> None:
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_CLOEXEC)
            fcntl.ioctl(self.fd, SPI_MODE, b"\0")
            fcntl.ioctl(self.fd, SPI_BITS, b"\x08")
        except OSError as err:
            if err.errno in (errno.EACCES, errno.EPERM):
                raise WireError("This tool is not allowed to use SPI. Its user needs the spi group.") from None
            raise WireError("SPI could not be opened, so the LED on GPIO 10 cannot be driven.") from None

    def __call__(self, data: bytes, rate: int) -> float:
        out = (ctypes.c_uint8 * len(data)).from_buffer_copy(data)
        began = time.perf_counter()
        try:
            fcntl.ioctl(self.fd, SPI_MESSAGE, struct.pack("<QQIIHBBBBBB", ctypes.addressof(out), 0, len(data), rate, 0, 8, 0, 0, 0, 0, 0))
        except OSError:
            raise WireError("The signal could not be sent: SPI did not take it.") from None
        return time.perf_counter() - began

    def close(self) -> None:
        os.close(self.fd)


class LircSender:
    how = "lirc"
    slow, off = False, 0.0

    def __init__(self, path: str) -> None:
        self.path = path
        try:
            self.fd = os.open(path, os.O_WRONLY | os.O_CLOEXEC)
            fcntl.ioctl(self.fd, LIRC_SEND_MODE, struct.pack("I", 0x2))
        except OSError as err:
            raise lirc_trouble(err) from None

    def send(self, times: list[int], hz: int) -> None:
        try:
            for request, value in ((LIRC_CARRIER, hz), (LIRC_DUTY, 33)):
                try:
                    fcntl.ioctl(self.fd, request, struct.pack("I", value))
                except OSError:
                    pass                # a transmitter with one carrier of its own
            os.write(self.fd, struct.pack(f"<{len(times)}I", *times))
        except OSError as err:
            raise lirc_trouble(err) from None

    def close(self) -> None:
        os.close(self.fd)


class Hardware:
    """What this device has to receive and send with."""

    demo = False

    def __init__(self, dev: str = "/dev") -> None:
        self.dev = Path(dev)

    def receiver(self, gpio: int):
        found = lirc()
        return LircReceiver(found["receive"]) if "receive" in found else PinReceiver(gpio)

    def sender(self):
        found = lirc()
        if "send" in found:
            return LircSender(found["send"])
        path = self.dev / "spidev0.0"
        if not path.exists():
            raise WireError("SPI is switched off on this device, and the LED hangs on its data pin. It takes the line dtparam=spi=on in "
                            "/boot/firmware/config.txt and a restart.")
        return SpiSender(str(path))


class Ear(threading.Thread):
    """Follows the receiver and hands over each press of a key: times from its first mark to its last."""

    QUIET = 0.13                # s of silence after which a key is let go: longer than any gap between repeats
    MOST = 4000

    def __init__(self, receiver, heard, stirred) -> None:
        super().__init__(name="receiver", daemon=True)
        self.receiver, self.heard, self.stirred = receiver, heard, stirred
        self.stopping, self.trouble = False, ""
        self.there: bool | None = None          # whether a receiver is on the pin, as far as that can be told

    def run(self) -> None:
        edges: list[tuple[int, int]] = []
        last = looked = 0.0
        while not self.stopping:
            try:
                if not edges and time.monotonic() - max(last, looked) > 2.5:
                    looked = time.monotonic()
                    self.there = self.receiver.connected()
                got = self.receiver.read(0.05 if edges else 0.4)
            except (WireError, OSError, ValueError) as err:
                self.trouble = str(err) if isinstance(err, WireError) else "The receiver's pin was taken away."
                return
            now = time.monotonic()
            if got:
                last = now
                self.stirred(len(got))
                if len(edges) < self.MOST:
                    edges += got
                self.there = True
            elif edges and now - last > self.QUIET:
                times = times_of(edges)
                edges = []
                if times:
                    self.heard(times)
            if edges and len(edges) >= self.MOST and got:
                self.heard(times_of(edges))         # something that never stops: a lamp, or a wire in the air
                edges = []

    def stop(self) -> None:
        self.stopping = True
        if threading.current_thread() is not self:
            self.join(1.0)
        self.receiver.close()


def times_of(edges: list[tuple[int, int]]) -> list[int]:
    """Changes as times, mark first. Two changes the same way in a row mean that one between them was missed: both are
    left out, as a change too short to follow."""
    out: list[int] = []
    begin, at, level = None, 0, 0
    for t, mark in edges:
        if mark == level:
            continue
        if begin is not None:
            out.append(max(1, t - at))
        elif not mark:
            continue
        else:
            begin = t
        at, level = t, mark
    if level and len(out) % 2 == 0 and out:
        out.pop()                                   # it ends inside a mark: the last whole one is what counts
    return out
