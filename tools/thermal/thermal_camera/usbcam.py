"""USB thermal cameras that Linux takes for a webcam and that put temperatures in the picture.

The InfiRay P2 Pro and the Topdon TC001 (USB 0bda:5830) offer a picture of 256 x 384 YUYV at 25 a second. The upper half
is a grey picture for people. The lower half is not colour at all: each pair of bytes is a temperature, little-endian,
in 1/64 K. Two open projects and the thread where it was worked out agree on that: LeoDJ/P2Pro-Viewer,
leswright1977/PyThermalCamera and "Infiray and their P2 Pro" on the EEVblog forum (January 2023). The makers document
neither. Webcams from the same chip maker share the number, so a camera counts only when it offers that odd size.

Pictures are taken with the kernel's V4L2 calls and nothing else. The camera's own settings are left alone.
"""

from __future__ import annotations

import errno
import fcntl
import mmap
import os
import select
import struct
import time

import numpy as np

from .radiometry import reemit
from .sensors import Frame, Sensor, SensorError, Silent

WIDTH, HEIGHT = 256, 192
SIZE = WIDTH * HEIGHT * 2 * 2
YUYV = 0x56595559
# linux/videodev2.h, for 64-bit machines.
QUERYCAP, ENUM_FMT, ENUM_FRAMESIZES, S_FMT = 0x80685600, 0xC0405602, 0xC02C564A, 0xC0D05605
REQBUFS, QUERYBUF, QBUF, DQBUF, STREAMON, STREAMOFF = 0xC0145608, 0xC0585609, 0xC058560F, 0xC0585611, 0x40045612, 0x40045613
CAPTURE, MMAP, BUFFERS = 1, 1, 4


def temperatures(raw: bytes) -> np.ndarray:
    """The lower half of a frame, in C."""
    if len(raw) != SIZE:
        raise ValueError("not a whole frame")
    return np.frombuffer(raw, dtype="<u2", offset=SIZE // 2).reshape(HEIGHT, WIDTH).astype(np.float32) / 64 - 273.15


def sizes(fd: int) -> set[tuple[int, int]]:
    out = set()
    for i in range(64):
        arg = bytearray(struct.pack("<III", i, YUYV, 0).ljust(44, b"\0"))
        try:
            fcntl.ioctl(fd, ENUM_FRAMESIZES, arg)
        except OSError:
            break
        kind, w, h = struct.unpack_from("<III", arg, 8)
        if kind == 1:
            out.add((w, h))
    return out


def has_temperatures(node: str) -> bool:
    """Whether this node offers the double-height picture. Asking disturbs nobody who is using it."""
    try:
        fd = os.open(node, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as err:
        if err.errno in (errno.EACCES, errno.EPERM):
            raise SensorError("This tool is not allowed to open the camera. Its user needs the video group.") from None
        return False
    try:
        return (WIDTH, HEIGHT * 2) in sizes(fd)
    finally:
        os.close(fd)


class Stream:
    """Frames from a V4L2 node, by mapped buffers."""

    def __init__(self, node: str) -> None:
        self.fd, self.maps, self.on = -1, [], False
        try:
            self.fd = os.open(node, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
            fmt = bytearray(208)
            struct.pack_into("<I", fmt, 0, CAPTURE)
            struct.pack_into("<IIII", fmt, 8, WIDTH, HEIGHT * 2, YUYV, 1)
            fcntl.ioctl(self.fd, S_FMT, fmt)
            if struct.unpack_from("<III", fmt, 8) != (WIDTH, HEIGHT * 2, YUYV):
                raise SensorError("The camera does not offer its temperatures.")
            ask = bytearray(struct.pack("<III", BUFFERS, CAPTURE, MMAP).ljust(20, b"\0"))
            fcntl.ioctl(self.fd, REQBUFS, ask)
            for i in range(struct.unpack_from("<I", ask)[0]):
                buf = self.buffer(i)
                fcntl.ioctl(self.fd, QUERYBUF, buf)
                offset, length = struct.unpack_from("<I", buf, 64)[0], struct.unpack_from("<I", buf, 72)[0]
                self.maps.append(mmap.mmap(self.fd, length, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=offset))
                fcntl.ioctl(self.fd, QBUF, self.buffer(i))
            fcntl.ioctl(self.fd, STREAMON, struct.pack("<i", CAPTURE))
            self.on = True
        except OSError as err:
            self.close()
            if err.errno == errno.EBUSY:
                raise SensorError("Another program is using the camera. Close it there first.") from None
            if err.errno in (errno.EACCES, errno.EPERM):
                raise SensorError("This tool is not allowed to open the camera. Its user needs the video group.") from None
            raise SensorError("The camera could not be started. Unplug it and plug it in again.") from None
        except SensorError:
            self.close()
            raise

    @staticmethod
    def buffer(index: int) -> bytearray:
        buf = bytearray(88)
        struct.pack_into("<II", buf, 0, index, CAPTURE)
        struct.pack_into("<I", buf, 60, MMAP)
        return buf

    def frame(self, timeout: float) -> bytes | None:
        """The newest whole frame, or None when none came in time. Older ones waiting are let go."""
        ready, _, failed = select.select([self.fd], [], [self.fd], timeout)
        if not ready and not failed:
            return None
        newest = None
        while True:
            buf = self.buffer(0)
            try:
                fcntl.ioctl(self.fd, DQBUF, buf)
            except BlockingIOError:
                return newest
            except OSError as err:
                raise SensorError("The camera was unplugged." if err.errno == errno.ENODEV else "The camera stopped.") from None
            index, _, used, flags = struct.unpack_from("<IIII", buf, 0)
            if used == SIZE and not flags & 0x40:               # V4L2_BUF_FLAG_ERROR: a frame with holes in it
                newest = self.maps[index][:SIZE]
            fcntl.ioctl(self.fd, QBUF, self.buffer(index))

    def close(self) -> None:
        if self.on:
            try:
                fcntl.ioctl(self.fd, STREAMOFF, struct.pack("<i", CAPTURE))
            except OSError:
                pass
        for m in self.maps:
            m.close()
        self.maps, self.on = [], False
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1


class UsbCamera(Sensor):
    kind, title = "usb", "USB thermal camera"
    width, height = WIDTH, HEIGHT
    lenses = {"56": (56.0, 42.0)}
    low, high = -20.0, 550.0
    accuracy = "Within 2 \u00b0C or 2 %"
    noise, warmup = 0.06, 60.0

    def __init__(self, node: str, stream=Stream, wall=time.time, clock=time.monotonic) -> None:
        self.node, self.make, self.wall, self.clock = node, stream, wall, clock
        self.stream, self.rate, self.next = None, 8.0, 0.0
        self.bus = "USB"

    def open(self) -> None:
        self.stream = self.make(self.node)

    def close(self) -> None:
        if self.stream:
            self.stream.close()
            self.stream = None

    def set_speed(self, speed: str) -> None:
        self.rate = {"steady": 4.0, "normal": 8.0, "fast": 12.0}.get(speed, 8.0)      # of the 25 it sends

    def read(self, emissivity: float, reflected: float | None, stop) -> Frame | None:
        end = self.clock() + 6.0            # it closes its shutter for a second or two now and then
        while not stop():
            wait = self.next - self.clock()
            if wait > 0:
                time.sleep(min(wait, 0.1))
                continue
            raw = self.stream.frame(0.5)
            if raw is None:
                if self.clock() > end:
                    raise Silent("The camera has stopped sending pictures. Unplug it and plug it in again.")
                continue
            self.next = self.clock() + 1 / self.rate - 0.01
            picture = temperatures(raw)
            if float(picture.max()) > 1000 or float(picture.min()) < -100:
                continue                    # its first frames after starting hold no temperatures yet
            around = 25.0 if reflected is None else reflected
            return Frame(self.wall(), reemit(picture, 1.0, around, emissivity, around).astype(np.float32), None, around, around)
        return None
