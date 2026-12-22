"""FLIR's compact cameras of the C5 kind (USB 09cb:100b), which send their raw measurement beside the webcam picture.

They offer two video formats. The first is the grey picture with FLIR's logo on it, which Linux shows as an ordinary
webcam. The second, F7M0, is 160 x 132 numbers of 16 bits, and the kernel's driver does not know it: "Unknown video
format 304d3746". So this file borrows the camera from that driver, reads the format through usbfs, and gives it back.

The first 120 rows are the measurement. The other 12 hold the start of an FFF file, the one FLIR puts into its JPEGs:
a header, an index, and the CameraInfo record with this camera's own calibration (Planck's R1, R2, B, F and O), its
range and its lens (fff.py). Worked out with it, the picture agrees with the numbers the camera prints on its own screen.
"""

from __future__ import annotations

import ctypes
import errno
import fcntl
import glob
import math
import os
import re
import select
import struct
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .fff import CAMERA, Info, camera, records, temperatures
from .sensors import Frame, Sensor, SensorError, Silent
from .usbcam import CAPTURE, MMAP, REQBUFS

EXTRA_ROWS = 12
UNPLUGGED = "The camera was unplugged."
IN_USE = "Another program is using the camera. Close it there first."
NOT_ALLOWED = "This tool is not allowed to open the camera. Its user needs the video group, and the rule for USB that comes with the tool."
NO_START = "The camera could not be started. Unplug it and plug it in again."

# USB ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Layout:
    """How this camera offers its measurement, from its descriptors."""
    control: int             # interface numbers
    video: int
    setting: int             # the alternate setting with the endpoint
    endpoint: int
    packet: int              # bytes in one packet at most
    raw: int                 # format numbers: the measurement, and the picture for people
    plain: int
    width: int
    height: int


def layout(descriptors: bytes) -> Layout | None:
    """None when the camera has no F7M0 format."""
    at, where, got, kind = 0, (0, 0), {"control": 0, "plain": 1}, 0
    while at + 2 <= len(descriptors):
        size = descriptors[at]
        if size < 2 or at + size > len(descriptors):
            break
        d = descriptors[at:at + size]
        at += size
        if d[1] == 4 and size >= 9:                              # an interface
            where, kind = (d[2], d[3]), d[5] << 8 | d[6]
            if kind == 0x0E01:
                got["control"] = d[2]
        elif d[1] == 0x24 and kind == 0x0E02 and size >= 21 and d[2] in (0x04, 0x10):      # a format, uncompressed or frame based
            is_raw = d[5:9] == b"F7M0"
            got["raw" if is_raw else "plain"] = d[3]
            got["last_raw"] = is_raw
        elif d[1] == 0x24 and kind == 0x0E02 and size >= 9 and d[2] in (0x05, 0x11) and got.get("last_raw"):
            got["width"], got["height"] = struct.unpack_from("<HH", d, 5)
        elif d[1] == 5 and kind == 0x0E02 and d[3] & 3 == 1 and d[2] & 0x80 and "endpoint" not in got:
            got.update(video=where[0], setting=where[1], endpoint=d[2], packet=struct.unpack_from("<H", d, 4)[0] & 0x7FF)
    got.pop("last_raw", None)
    if not {"raw", "endpoint", "width"} <= set(got) or got["height"] <= EXTRA_ROWS:
        return None
    return Layout(**got)


class Joiner:
    """Puts the packets of a UVC stream together. Each starts with its own length, and a byte of flags."""

    def __init__(self, size: int) -> None:
        self.size, self.body, self.turn, self.bad = size, bytearray(), None, True      # the first one is joined halfway

    def add(self, packet) -> bytes | None:
        """A whole frame, when this packet ended one."""
        out = None
        if len(packet) < 2 or not 2 <= packet[0] <= len(packet):
            self.bad = True
            return None
        flags = packet[1]
        if flags & 1 != self.turn:                               # the frame bit turns over with each new frame
            out = self._end() if self.turn is not None else None
            self.turn = flags & 1
        self.bad = self.bad or bool(flags & 0x40)
        if len(self.body) <= self.size:
            self.body += packet[packet[0]:]
        if flags & 2:                                            # the last of its frame
            out = self._end() or out
        return out

    def lost(self) -> None:
        self.bad = True

    def _end(self) -> bytes | None:
        whole = bytes(self.body) if len(self.body) == self.size and not self.bad else None
        self.body, self.bad = bytearray(), False
        return whole


PACKETS, QUEUED = 32, 32     # 4 ms in each request and 128 ms of them ahead: as long as this program may be late


# linux/usbdevice_fs.h
class _Control(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_uint8), ("request", ctypes.c_uint8), ("value", ctypes.c_uint16), ("index", ctypes.c_uint16),
                ("length", ctypes.c_uint16), ("timeout", ctypes.c_uint32), ("data", ctypes.c_void_p)]


class _Urb(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ubyte), ("endpoint", ctypes.c_ubyte), ("status", ctypes.c_int), ("flags", ctypes.c_uint),
                ("buffer", ctypes.c_void_p), ("buffer_length", ctypes.c_int), ("actual_length", ctypes.c_int),
                ("start_frame", ctypes.c_int), ("packets", ctypes.c_int), ("error_count", ctypes.c_int),
                ("signr", ctypes.c_uint), ("usercontext", ctypes.c_void_p)]


class _IsoUrb(ctypes.Structure):
    _fields_ = [("head", _Urb), ("each", ctypes.c_uint * (3 * PACKETS))]          # length, actual length, status


class _Driver(ctypes.Structure):
    _fields_ = [("interface", ctypes.c_int), ("code", ctypes.c_int), ("data", ctypes.c_void_p)]


def _ioc(way: int, nr: int, size: int) -> int:
    return way << 30 | size << 16 | ord("U") << 8 | nr


CONTROL, SETINTERFACE = _ioc(3, 0, ctypes.sizeof(_Control)), _ioc(2, 4, 8)
SUBMITURB, DISCARDURB, REAPURBNDELAY = _ioc(2, 10, ctypes.sizeof(_Urb)), _ioc(0, 11, 0), _ioc(1, 13, ctypes.sizeof(ctypes.c_void_p))
CLAIM, RELEASE, IOCTL = _ioc(2, 15, 4), _ioc(2, 16, 4), _ioc(3, 18, ctypes.sizeof(_Driver))
DISCONNECT, CONNECT = _ioc(0, 22, 0), _ioc(0, 23, 0)
ISO, ISO_ASAP = 0, 2
SET_CUR, GET_CUR, PROBE, COMMIT = 0x01, 0x81, 0x0100, 0x0200

_libc = ctypes.CDLL(None, use_errno=True)
# Not fcntl.ioctl: it hands the kernel a copy of a small structure, and the kernel writes to where that copy was.
_libc.ioctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_void_p]
_libc.ioctl.restype = ctypes.c_int


def video_node(port: str, sys_root: str = "/sys", dev: str = "/dev") -> str:
    """The webcam the kernel makes of the camera at this port, or "" while its driver does not have it."""
    names = [os.path.basename(p) for p in glob.glob(f"{sys_root}/bus/usb/devices/{port}/{port}:*/video4linux/video*")]
    return f"{dev}/{min(names, key=lambda n: int(re.sub(r'[^0-9]', '', n) or 0))}" if names else ""


def in_use(node: str) -> bool:
    """Whether a program is taking pictures from the webcam. Borrowing the camera would end that without a word."""
    try:
        fd = os.open(node, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return False
    try:
        fcntl.ioctl(fd, REQBUFS, bytearray(struct.pack("<III", 1, CAPTURE, MMAP).ljust(20, b"\0")))
        return False
    except OSError as err:
        return err.errno == errno.EBUSY
    finally:
        os.close(fd)


class Stream:
    """The camera's measurement, borrowed from the kernel's driver from here until close()."""

    def __init__(self, port: str, sys_root: str = "/sys", dev: str = "/dev") -> None:
        self.fd, self.flying, self.claimed, self.on = -1, {}, [], False
        here = Path(f"{sys_root}/bus/usb/devices/{port}")
        try:
            self.plan = layout((here / "descriptors").read_bytes())
            node = f"{dev}/bus/usb/{int((here / 'busnum').read_text()):03d}/{int((here / 'devnum').read_text()):03d}"
        except (OSError, ValueError):
            raise SensorError(UNPLUGGED) from None
        if self.plan is None:
            raise SensorError("This FLIR camera does not send its temperatures over USB.")
        webcam = video_node(port, sys_root, dev)
        if webcam and in_use(webcam):
            raise SensorError(IN_USE)
        self.size = self.plan.width * self.plan.height * 2
        self.join = Joiner(self.size)
        try:
            self.fd = os.open(node, os.O_RDWR | os.O_CLOEXEC)
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)      # nobody has to honour it: it tells benchkit.ports who has it
            self._driver(DISCONNECT)
            for n in (self.plan.control, self.plan.video):
                self._ioctl(CLAIM, ctypes.byref(ctypes.c_uint(n)))
                self.claimed.append(n)
            self._setting(0)
            self._choose(self.plan.raw)
            self._setting(self.plan.setting)
            self.on = True
            self.poll = select.poll()
            self.poll.register(self.fd, select.POLLOUT)
            for _ in range(QUEUED):
                self._queue(_IsoUrb(), np.zeros(PACKETS * self.plan.packet, dtype=np.uint8))
        except OSError as err:
            self.close()
            if err.errno in (errno.EACCES, errno.EPERM):
                raise SensorError(NOT_ALLOWED) from None
            if err.errno in (errno.EBUSY, errno.EAGAIN):
                raise SensorError(IN_USE) from None
            raise SensorError(UNPLUGGED if err.errno in (errno.ENODEV, errno.ENOENT) else NO_START) from None

    # Calls ---------------------------------------------------------------------------------------

    def _ioctl(self, request: int, arg) -> int:
        got = _libc.ioctl(self.fd, request, arg)
        if got < 0:
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code))
        return got

    def _driver(self, code: int) -> None:
        """Take the kernel's driver off the camera, or let it have it again. Its video interface follows by itself."""
        try:
            self._ioctl(IOCTL, ctypes.byref(_Driver(self.plan.control, code, None)))
        except OSError as err:
            if err.errno not in (errno.ENODATA, errno.EBUSY):        # there was none, or it is there already
                raise

    def _setting(self, n: int) -> None:
        self._ioctl(SETINTERFACE, ctypes.byref((ctypes.c_uint * 2)(self.plan.video, n)))

    def _control(self, kind: int, request: int, value: int, data: bytes) -> bytes:
        body = ctypes.create_string_buffer(data, len(data))
        got = self._ioctl(CONTROL, ctypes.byref(_Control(kind, request, value, self.plan.video, len(data), 1000, ctypes.addressof(body))))
        return body.raw[:got]

    def _choose(self, number: int) -> None:
        """Agree on a format, as the USB video class has it: propose, read what the camera makes of it, commit to that."""
        ask = struct.pack("<HBBI", 1, number, 1, 333333).ljust(26, b"\0")
        self._control(0x21, SET_CUR, PROBE, ask)
        self._control(0x21, SET_CUR, COMMIT, self._control(0xA1, GET_CUR, PROBE, bytes(26)))

    def _queue(self, urb: _IsoUrb, buffer) -> None:
        urb.head = _Urb(type=ISO, endpoint=self.plan.endpoint, flags=ISO_ASAP, buffer=buffer.ctypes.data, buffer_length=buffer.nbytes, packets=PACKETS)
        each = np.frombuffer(urb.each, dtype=np.uint32).reshape(PACKETS, 3)
        each[:] = (self.plan.packet, 0, 0)
        self._ioctl(SUBMITURB, ctypes.byref(urb))
        self.flying[ctypes.addressof(urb)] = (urb, buffer, each)

    # Frames --------------------------------------------------------------------------------------

    def frame(self, timeout: float) -> bytes | None:
        """The newest whole frame, or None when none was finished in time."""
        newest, end, where = None, time.monotonic() + timeout, ctypes.c_void_p()
        while True:
            if _libc.ioctl(self.fd, REAPURBNDELAY, ctypes.byref(where)) == 0:
                urb, buffer, each = self.flying.pop(where.value)
                if urb.head.status in (-errno.ENODEV, -errno.ESHUTDOWN):
                    raise SensorError(UNPLUGGED)
                newest = self._packets(buffer, each) or newest
                try:
                    self._queue(urb, buffer)
                except OSError as err:
                    raise SensorError(UNPLUGGED if err.errno == errno.ENODEV else "The camera stopped.") from None
                continue
            code = ctypes.get_errno()
            if code != errno.EAGAIN:
                raise SensorError(UNPLUGGED if code == errno.ENODEV else "The camera stopped.")
            left = end - time.monotonic()
            if newest or left <= 0:
                return newest
            for _, event in self.poll.poll(left * 1000):
                if event & (select.POLLHUP | select.POLLERR) and not event & select.POLLOUT:
                    raise SensorError(UNPLUGGED)

    def _packets(self, buffer, each) -> bytes | None:
        """Of 8,000 packets a second 7,600 are empty: only those with something in them are looked at one by one."""
        newest = None
        for k in np.flatnonzero((each[:, 1] > 0) | (each[:, 2] != 0)):
            if each[k, 2]:
                self.join.lost()
                continue
            start = int(k) * self.plan.packet
            newest = self.join.add(buffer[start:start + int(each[k, 1])].tobytes()) or newest
        return newest

    def close(self) -> None:
        """Stop, and give the camera back as the webcam it was."""
        if self.fd < 0:
            return
        for address in list(self.flying):
            _libc.ioctl(self.fd, DISCARDURB, address)
        end, where = time.monotonic() + 1.0, ctypes.c_void_p()
        while self.flying and time.monotonic() < end:                # the kernel writes into these until it has let go of them
            if _libc.ioctl(self.fd, REAPURBNDELAY, ctypes.byref(where)) == 0:
                self.flying.pop(where.value, None)
            elif ctypes.get_errno() == errno.EAGAIN:
                time.sleep(0.002)
            else:
                break
        try:
            if self.on:
                self._setting(0)
                # Left on F7M0, the webcam would come back and send no pictures.
                self._choose(self.plan.plain)
        except OSError:
            pass
        try:
            for n in self.claimed:
                self._ioctl(RELEASE, ctypes.byref(ctypes.c_uint(n)))
            self._driver(CONNECT)
        except OSError:
            pass                                                     # it is unplugged
        os.close(self.fd)
        self.fd, self.claimed, self.on = -1, [], False
        self.flying.clear()


# The sensor ---------------------------------------------------------------------------------------


class Flir(Sensor):
    kind, title = "flir", "FLIR camera"
    width, height = 160, 120
    lenses = {"54": (54.0, 42.0)}
    low, high = -20.0, 150.0
    accuracy = "Within 3 \u00b0C or 3 %"
    noise = 0.02                                     # it averages by itself before it sends
    warmup = 60.0

    def __init__(self, port: str, stream=Stream, wall=time.time, clock=time.monotonic) -> None:
        self.port, self.make, self.wall, self.clock = port, stream, wall, clock
        self.stream, self.rate, self.next, self.cal = None, 8.7, 0.0, None
        self.bus = "USB"

    def open(self) -> None:
        self.stream = self.make(self.port)

    def close(self) -> None:
        if self.stream:
            self.stream.close()
            self.stream = None

    def set_speed(self, speed: str) -> None:
        self.rate = 4.0 if speed == "steady" else 8.7                # it sends 8.7

    def learn(self, tail: bytes) -> None:
        """The calibration comes with every frame, and changes when somebody changes the range on the camera."""
        cal: Info = camera(records(tail).get(CAMERA))
        self.cal, self.band = cal, [cal.b, cal.f]
        self.low, self.high, self.title = round(cal.low, 1), round(cal.high, 1), cal.model or type(self).title
        if 5 < cal.view < 120:
            down = 2 * math.degrees(math.atan(math.tan(math.radians(cal.view) / 2) * self.height / self.width))
            self.lenses = {f"{cal.view:.0f}": (cal.view, down)}

    def read(self, emissivity: float, reflected: float | None, stop) -> Frame | None:
        end, spoilt = self.clock() + 6.0, False      # it closes its shutter now and then
        while not stop():
            raw = self.stream.frame(0.25)            # taken even when it is too early for one: what waits too long is lost
            now = self.clock()
            if raw is None or now < self.next:
                if raw is None and now > end:
                    if spoilt:
                        raise SensorError("The camera sends pictures without its calibration, so there are no temperatures in them.")
                    raise Silent("The camera has stopped sending pictures. Wake it, or unplug it and plug it in again.")
                continue
            cut = self.width * self.height * 2
            try:
                self.learn(raw[cut:])
            except ValueError:
                spoilt = True
                if now > end:
                    raise SensorError("The camera sends pictures without its calibration, so there are no temperatures in them.") from None
                continue
            self.next = now + 1 / self.rate - 0.03
            around = self.cal.around if reflected is None else reflected
            numbers = np.frombuffer(raw, dtype="<u2", count=self.width * self.height).reshape(self.height, self.width)
            return Frame(self.wall(), temperatures(self.cal, numbers, emissivity, around).astype(np.float32), None, around, around)
        return None


def give_back(port: str) -> None:
    """A program that was killed while it had the camera leaves it without a driver. This makes it a webcam again."""
    try:
        Stream(port).close()
    except SensorError:
        pass
