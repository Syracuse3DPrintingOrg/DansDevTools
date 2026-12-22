"""A camera through the kernel's own interface (V4L2), with the standard library.

The structures are those of <linux/videodev2.h> on a 64-bit Linux. x86-64 and
arm64 lay them out the same way; tests/test_v4l2.py asks the C compiler where
there is one, and keeps what both answered. A 32-bit system lays out
v4l2_buffer differently and is refused.
"""

from __future__ import annotations

import errno
import fcntl
import mmap
import os
import select
import struct
import sys
import time

CAPTURE = 1          # V4L2_BUF_TYPE_VIDEO_CAPTURE
MMAP = 1             # V4L2_MEMORY_MMAP
CAP_CAPTURE, CAP_CAPTURE_MPLANE, CAP_OUTPUT, CAP_OUTPUT_MPLANE = 0x1, 0x1000, 0x2, 0x2000
CAP_M2M, CAP_M2M_MPLANE, CAP_META, CAP_STREAMING, CAP_DEVICE_CAPS = 0x8000, 0x4000, 0x800000, 0x4000000, 0x80000000
FLAG_ERROR = 0x40    # V4L2_BUF_FLAG_ERROR: the driver knows this frame is broken
PER_FRAME = 0x1000   # V4L2_CAP_TIMEPERFRAME

NEXT_CTRL = 0x80000000
DISABLED, GRABBED, READ_ONLY, INACTIVE, WRITE_ONLY = 0x1, 0x2, 0x4, 0x10, 0x40
KINDS = {1: "int", 2: "bool", 3: "menu", 4: "button", 9: "menu"}

# name: (direction, number, size). 1 is write (to the kernel), 2 is read, 3 is both.
STRUCTS = {
    "QUERYCAP": struct.Struct("16s32s32sIII12x"),
    "ENUM_FMT": struct.Struct("III32sII12x"),
    "ENUM_FRAMESIZES": struct.Struct("III6I8x"),
    "ENUM_FRAMEINTERVALS": struct.Struct("IIIII6I8x"),
    "FORMAT": struct.Struct("I4xIIIIIIII168x"),
    "PARM": struct.Struct("IIIIIII176x"),
    "REQBUFS": struct.Struct("III8x"),
    # index, type, bytesused, flags, field, (timestamp, timecode), sequence, memory, m.offset, length, reserved2, request_fd
    "BUFFER": struct.Struct("IIIII4x16x16xIIQIIi4x"),
    "QUERYCTRL": struct.Struct("II32siiiiI8x"),
    "QUERYMENU": struct.Struct("=II32sI"),
    "CONTROL": struct.Struct("Ii"),
    "INT": struct.Struct("i"),
}
IOCTLS = {
    "QUERYCAP": (2, 0, "QUERYCAP"), "ENUM_FMT": (3, 2, "ENUM_FMT"), "S_FMT": (3, 5, "FORMAT"),
    "REQBUFS": (3, 8, "REQBUFS"), "QUERYBUF": (3, 9, "BUFFER"), "QBUF": (3, 15, "BUFFER"), "DQBUF": (3, 17, "BUFFER"),
    "STREAMON": (1, 18, "INT"), "STREAMOFF": (1, 19, "INT"), "S_PARM": (3, 22, "PARM"),
    "G_CTRL": (3, 27, "CONTROL"), "S_CTRL": (3, 28, "CONTROL"), "QUERYCTRL": (3, 36, "QUERYCTRL"), "QUERYMENU": (3, 37, "QUERYMENU"),
    "ENUM_FRAMESIZES": (3, 74, "ENUM_FRAMESIZES"), "ENUM_FRAMEINTERVALS": (3, 75, "ENUM_FRAMEINTERVALS"),
}


def number(name: str) -> int:
    """The ioctl's number: _IOC(direction, 'V', nr, size), the same on x86 and arm."""
    way, nr, shape = IOCTLS[name]
    return way << 30 | STRUCTS[shape].size << 16 | ord("V") << 8 | nr


def fourcc(text: str) -> int:
    return int.from_bytes(text.encode("ascii").ljust(4)[:4], "little")


def fourcc_text(code: int) -> str:
    return code.to_bytes(4, "little").decode("latin-1").strip()


def text(raw: bytes) -> str:
    return raw.split(b"\0", 1)[0].decode("utf-8", "replace").strip()


class Device:
    """One open camera. Not thread safe: stream.py keeps one lock around it."""

    BUFFERS = 4

    def __init__(self, path: str, ioctl=None) -> None:
        if sys.maxsize < 2**32:
            raise OSError(errno.ENOSYS, "needs a 64-bit system")
        self._ioctl = ioctl or fcntl.ioctl
        self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
        self.maps: list[mmap.mmap] = []
        self.on = False
        self.format = ""

    def call(self, name: str, *values) -> tuple:
        shape = STRUCTS[IOCTLS[name][2]]
        buf = bytearray(shape.pack(*values))
        while True:
            try:
                self._ioctl(self.fd, number(name), buf, True)
                return shape.unpack(buf)
            except InterruptedError:
                continue

    # What it is ---------------------------------------------------------------------

    def about(self) -> dict:
        driver, card, bus, version, caps, device = self.call("QUERYCAP", b"", b"", b"", 0, 0, 0)
        # `capabilities` describes the whole device, a metadata node included; device_caps is this node's own.
        return {"driver": text(driver), "card": text(card), "bus": text(bus), "caps": device if caps & CAP_DEVICE_CAPS else caps}

    def _each(self, name: str, *rest, most: int = 64):
        for n in range(most):
            try:
                yield self.call(name, n, *rest)
            except OSError as err:
                if err.errno in (errno.EINVAL, errno.ENOTTY):
                    return
                raise

    def formats(self) -> list[dict]:
        """[{"format": "MJPG", "w": 1280, "h": 720, "rates": [30.0, 15.0]}], as the camera lists them."""
        out = []
        for f in self._each("ENUM_FMT", CAPTURE, 0, b"", 0, 0):
            code, sizes = f[4], []
            for s in self._each("ENUM_FRAMESIZES", code, 0, *[0] * 6):
                if s[2] == 1:
                    sizes.append((s[3], s[4]))
                else:      # any size between two: offer the usual ones that fit
                    low_w, high_w, _, low_h, high_h, _ = s[3:9]
                    sizes += [(w, h) for w, h in ((640, 480), (800, 600), (1280, 720), (1600, 1200), (1920, 1080), (2592, 1944))
                              if low_w <= w <= high_w and low_h <= h <= high_h]
                    break
            for w, h in sizes:
                rates = []
                for r in self._each("ENUM_FRAMEINTERVALS", code, w, h, 0, *[0] * 6):
                    if r[5]:
                        rates.append(round(r[6] / r[5], 2))
                    if r[4] != 1:
                        break
                out.append({"format": fourcc_text(code), "w": w, "h": h, "rates": sorted(set(rates), reverse=True)})
        return out

    # The picture controls ------------------------------------------------------------

    def controls(self) -> list[dict]:
        out, ident = [], 0
        for _ in range(200):
            try:
                c = self.call("QUERYCTRL", ident | NEXT_CTRL, 0, b"", 0, 0, 0, 0, 0)
            except OSError as err:
                if err.errno in (errno.EINVAL, errno.ENOTTY):
                    break
                raise
            ident, kind, name, low, high, step, default, flags = c
            if kind not in KINDS or flags & (DISABLED | READ_ONLY) or (flags & WRITE_ONLY and KINDS[kind] != "button"):
                continue
            item = {"id": ident, "name": text(name), "kind": KINDS[kind], "min": low, "max": high, "step": max(1, step),
                    "default": default, "held": bool(flags & INACTIVE), "busy": bool(flags & GRABBED)}
            if KINDS[kind] == "menu":
                item["options"] = self._menu(ident, low, high, kind == 9)
            if KINDS[kind] != "button":
                try:
                    item["value"] = self.get(ident)
                except OSError:
                    continue
            out.append(item)
        return out

    def _menu(self, ident: int, low: int, high: int, numbers: bool) -> list[dict]:
        out = []
        for n in range(max(0, low), min(high, low + 64) + 1):
            try:
                m = self.call("QUERYMENU", ident, n, b"", 0)
            except OSError:
                continue       # a camera leaves out the entries it does not have
            out.append({"value": n, "label": str(int.from_bytes(m[2][:8], "little", signed=True)) if numbers else text(m[2])})
        return out

    def get(self, ident: int) -> int:
        return self.call("G_CTRL", ident, 0)[1]

    def set(self, ident: int, value: int) -> int:
        """Set it, and answer what the camera made of it."""
        return self.call("S_CTRL", ident, value)[1]

    # Frames --------------------------------------------------------------------------

    def start(self, form: str, w: int, h: int, fps: float) -> dict:
        """Ask for a picture and begin. Answers what the camera agreed to, which may differ."""
        try:       # the kernel lists its locks for everyone to read: that is how another tool can say who has the camera
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise OSError(errno.EBUSY, "another tool has it") from None
        got = self.call("S_FMT", CAPTURE, w, h, fourcc(form), 0, 0, 0, 0, 0)
        self.format, line = fourcc_text(got[3]), got[5]
        rate = fps
        try:
            p = self.call("S_PARM", CAPTURE, PER_FRAME, 0, 1000, max(1, round(fps * 1000)), 0, 0)
            if p[3] and p[4]:
                rate = p[4] / p[3]
        except OSError as err:
            if err.errno not in (errno.EINVAL, errno.ENOTTY):
                raise          # a camera with one fixed rate has nothing to set
        count = self.call("REQBUFS", self.BUFFERS, CAPTURE, MMAP)[0]
        if count < 2:
            raise OSError(errno.ENOMEM, "the camera gave no buffers")
        for n in range(count):
            b = self._buffer("QUERYBUF", n)
            self.maps.append(mmap.mmap(self.fd, b[8], mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=b[7]))
            self._buffer("QBUF", n)
        self.call("STREAMON", CAPTURE)
        self.on = True
        return {"format": self.format, "w": got[1], "h": got[2], "fps": round(rate, 2), "line": line}

    def _buffer(self, name: str, index: int = 0) -> tuple:
        return self.call(name, index, CAPTURE, 0, 0, 0, 0, MMAP, 0, 0, 0, 0)

    def frame(self, timeout: float = 1.0) -> bytes | None:
        """The newest whole frame, or None when none came in time. Older ones that wait are given back unread, so a
        slow reader sees now and not a second ago."""
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return None
            ready = select.poll()
            ready.register(self.fd, select.POLLIN)
            if not ready.poll(left * 1000):
                return None
            newest = None
            while True:
                try:
                    b = self._buffer("DQBUF")
                except BlockingIOError:
                    break
                if newest is not None:
                    self._buffer("QBUF", newest[0])
                newest = b
            if newest is None:
                time.sleep(0.005)      # an error is waiting, not a frame: do not spin
                continue
            good = not newest[3] & FLAG_ERROR and newest[2] > 0
            data = self.maps[newest[0]][:newest[2]] if good else None
            self._buffer("QBUF", newest[0])
            if data:
                return data

    def stop(self) -> None:
        if self.on:
            self.on = False
            try:
                self.call("STREAMOFF", CAPTURE)
            except OSError:
                pass       # already unplugged
        for m in self.maps:
            m.close()
        self.maps = []

    def close(self) -> None:
        self.stop()
        if self.fd >= 0:
            fd, self.fd = self.fd, -1
            os.close(fd)
