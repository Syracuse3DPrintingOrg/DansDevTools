"""USB from Python with nothing in between: the kernel's own usbfs (linux/usbdevice_fs.h), through ioctl.

Only what a scope needs: which devices there are (read from sysfs, which opens nothing), control transfers, and bulk
reads queued ahead of time. Queuing ahead is the point. The scope has 2 KB of memory for what the host is late to take,
40 microseconds at 48 MB/s, so a read that is asked for only after the last one was dealt with loses samples every time.
Here the kernel always has a stretch of the ring to fill next (Stream in stream.py keeps 60 ms of them queued).

Why not libusb: it does the same with callbacks into Python from a thread of its own, and hides nothing we need hidden."""

from __future__ import annotations

import ctypes
import errno
import fcntl
import os
import select
import time
from dataclasses import dataclass
from pathlib import Path

SYSFS = Path("/sys/bus/usb/devices")
DEV = Path("/dev/bus/usb")


class UsbError(OSError):
    """A request the device did not carry out. gone is True when it is no longer plugged in."""

    @property
    def gone(self) -> bool:
        return self.errno in (errno.ENODEV, errno.ESHUTDOWN, errno.ENOENT)


# linux/usbdevice_fs.h: struct usbdevfs_ctrltransfer and struct usbdevfs_urb.
class _Control(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_uint8), ("request", ctypes.c_uint8), ("value", ctypes.c_uint16), ("index", ctypes.c_uint16),
                ("length", ctypes.c_uint16), ("timeout", ctypes.c_uint32), ("data", ctypes.c_void_p)]


class _Urb(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ubyte), ("endpoint", ctypes.c_ubyte), ("status", ctypes.c_int), ("flags", ctypes.c_uint),
                ("buffer", ctypes.c_void_p), ("buffer_length", ctypes.c_int), ("actual_length", ctypes.c_int),
                ("start_frame", ctypes.c_int), ("stream_id", ctypes.c_uint), ("error_count", ctypes.c_int),
                ("signr", ctypes.c_uint), ("usercontext", ctypes.c_void_p)]


def _ioc(way: int, nr: int, size: int) -> int:
    """_IOC() of asm-generic/ioctl.h for usbfs, whose letter is U."""
    return way << 30 | size << 16 | ord("U") << 8 | nr


NONE, OUT, IN = 0, 1, 2                       # _IOC_NONE, _IOC_WRITE, _IOC_READ
CONTROL = _ioc(IN | OUT, 0, ctypes.sizeof(_Control))
SUBMITURB = _ioc(IN, 10, ctypes.sizeof(_Urb))
DISCARDURB = _ioc(NONE, 11, 0)
REAPURBNDELAY = _ioc(OUT, 13, ctypes.sizeof(ctypes.c_void_p))
CLAIMINTERFACE = _ioc(IN, 15, 4)
RELEASEINTERFACE = _ioc(IN, 16, 4)
CLEAR_HALT = _ioc(IN, 21, 4)
BULK = 3                                      # USBDEVFS_URB_TYPE_BULK

_libc = ctypes.CDLL(None, use_errno=True)
_libc.ioctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_void_p]
_libc.ioctl.restype = ctypes.c_int


@dataclass(frozen=True)
class Entry:
    """One device as sysfs describes it."""
    vid: int
    pid: int
    version: int                              # bcdDevice
    path: str                                 # the port, such as 1-1.3: it stays the same when the device comes back
    node: str
    product: str = ""
    serial: str = ""
    speed: int = 480                          # Mbit/s


def listing(sysfs: Path = SYSFS) -> list[Entry]:
    """Every USB device, without opening one."""
    out = []
    try:
        folders = sorted(sysfs.iterdir())
    except OSError:
        return out
    for d in folders:
        if ":" in d.name:
            continue                          # an interface, not a device

        def read(name: str, d=d) -> str:
            try:
                return (d / name).read_text(errors="replace").strip()
            except OSError:
                return ""
        try:
            out.append(Entry(int(read("idVendor"), 16), int(read("idProduct"), 16), int(read("bcdDevice") or "0", 16), d.name,
                             str(DEV / f"{int(read('busnum')):03d}" / f"{int(read('devnum')):03d}"),
                             read("product")[:80], read("serial")[:80], int(float(read("speed") or 0))))
        except ValueError:
            continue                          # it went away while it was read
    return out


class Device:
    """An open device. queue() and reap() read a bulk endpoint; the arrays given to queue() are filled in order."""

    def __init__(self, entry: Entry, interface: int = 0) -> None:
        self.entry, self.interface = entry, interface
        self.fd = os.open(entry.node, os.O_RDWR | os.O_CLOEXEC)
        try:
            # Nobody else has to honour this lock. It is how benchkit.ports finds out who has the device.
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._ioctl(CLAIMINTERFACE, ctypes.byref(ctypes.c_uint(interface)))
        except OSError:
            os.close(self.fd)
            raise
        self.poll = select.poll()
        self.poll.register(self.fd, select.POLLOUT)
        self.flying: dict[int, tuple] = {}    # address of the request -> (request, tag, the array it fills)

    def _ioctl(self, request: int, arg) -> int:
        got = _libc.ioctl(self.fd, request, arg)
        if got < 0:
            code = ctypes.get_errno()
            raise UsbError(code, os.strerror(code))
        return got

    def control(self, request: int, value: int, data: bytes, timeout: float = 1.0) -> None:
        """A vendor request that sends data (bmRequestType 0x40)."""
        body = ctypes.create_string_buffer(data, len(data))
        self._ioctl(CONTROL, ctypes.byref(_Control(0x40, request, value, 0, len(data), int(timeout * 1000), ctypes.addressof(body))))

    def queue(self, tag, array, endpoint: int) -> None:
        """Ask for the endpoint's next bytes into array, a writable run of bytes that numpy owns."""
        urb = _Urb(type=BULK, endpoint=endpoint, buffer=array.ctypes.data, buffer_length=array.nbytes)
        self._ioctl(SUBMITURB, ctypes.byref(urb))
        self.flying[ctypes.addressof(urb)] = (urb, tag, array)

    def reap(self, timeout: float) -> list[tuple]:
        """What has been filled: (tag, bytes) in order. Waits for the first at most timeout, and then takes all there is."""
        out, where = [], ctypes.c_void_p()
        end = time.monotonic() + timeout
        while self.flying:
            if _libc.ioctl(self.fd, REAPURBNDELAY, ctypes.byref(where)) == 0:
                urb, tag, _ = self.flying.pop(where.value)
                if urb.status not in (0, -errno.ENOENT, -errno.ECONNRESET, -errno.EREMOTEIO):
                    raise UsbError(-urb.status, os.strerror(-urb.status))
                out.append((tag, urb.actual_length))
                continue
            code = ctypes.get_errno()
            if code != errno.EAGAIN:
                raise UsbError(code, os.strerror(code))
            left = end - time.monotonic()
            if out or left <= 0:
                break
            for _, event in self.poll.poll(left * 1000):
                if event & (select.POLLHUP | select.POLLERR) and not event & select.POLLOUT:
                    raise UsbError(errno.ENODEV, os.strerror(errno.ENODEV))
        return out

    def cancel(self) -> None:
        """Take back everything queued, and wait for the kernel to let go of the arrays."""
        for address in list(self.flying):
            _libc.ioctl(self.fd, DISCARDURB, address)
        end = time.monotonic() + 1.0
        while self.flying and time.monotonic() < end:
            try:
                self.reap(0.1)
            except OSError:
                break

    def clear_halt(self, endpoint: int) -> None:
        self._ioctl(CLEAR_HALT, ctypes.byref(ctypes.c_uint(endpoint)))

    def close(self) -> None:
        if self.fd >= 0:
            self.cancel()
            os.close(self.fd)                 # which also ends whatever would not be cancelled
            self.fd = -1


class Bus:
    """The computer's USB, as the finder sees it. The fake has the same two calls."""

    def list(self) -> list[Entry]:
        return listing()

    def open(self, entry: Entry) -> Device:
        return Device(entry)
