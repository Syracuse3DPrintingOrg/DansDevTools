"""The I2C bus on header pins 3 and 5, through the kernel's /dev/i2c-N, with nothing but ioctl.

The bus is chosen by what its controller is, never by number (tools/header does the same): the display and the
HDMI ports have I2C buses of their own, and a touch screen lives on one of those.
"""

from __future__ import annotations

import ctypes
import errno
import fcntl
import glob
import os
import re
from pathlib import Path

I2C_SLAVE, I2C_RDWR, I2C_SMBUS, M_RD = 0x0703, 0x0707, 0x0720, 0x0001
# The controller on GPIO 2 and 3, by the end of its address: Raspberry Pi 1 to 4, then 5.
PINS_3_AND_5 = ("804000", "074000")


class Msg(ctypes.Structure):
    _fields_ = [("addr", ctypes.c_uint16), ("flags", ctypes.c_uint16), ("len", ctypes.c_uint16),
                ("buf", ctypes.POINTER(ctypes.c_uint8))]


class Rdwr(ctypes.Structure):
    _fields_ = [("msgs", ctypes.POINTER(Msg)), ("nmsgs", ctypes.c_uint32)]


class Smbus(ctypes.Structure):
    _fields_ = [("read_write", ctypes.c_uint8), ("command", ctypes.c_uint8), ("size", ctypes.c_uint32),
                ("data", ctypes.c_void_p)]


class Bus:
    """One bus. Errors are the kernel's own OSErrors: what they mean depends on who asks (see pn532.I2cLink)."""

    def __init__(self, path: str) -> None:
        self.fd = os.open(path, os.O_RDWR | os.O_CLOEXEC)

    def close(self) -> None:
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def _one(self, address: int, flags: int, buffer) -> None:
        fcntl.ioctl(self.fd, I2C_RDWR, Rdwr((Msg * 1)(Msg(address, flags, len(buffer), buffer)), 1))

    def write(self, address: int, data: bytes) -> None:
        self._one(address, 0, (ctypes.c_uint8 * len(data))(*data))

    def read(self, address: int, count: int) -> bytes:
        into = (ctypes.c_uint8 * count)()
        self._one(address, M_RD, into)
        return bytes(into)

    def answers(self, address: int) -> bool:
        """Whether anything takes this address, asked with an empty write as i2cdetect does."""
        try:
            fcntl.ioctl(self.fd, I2C_SLAVE, address)   # EBUSY when a driver of the kernel has this address
            fcntl.ioctl(self.fd, I2C_SMBUS, Smbus(0, 0, 0, None))
            return True
        except OSError as err:
            if err.errno in (errno.ETIMEDOUT, errno.EAGAIN):
                raise
            return False


def header_bus(sys_root: str = "/sys", dev: str = "/dev") -> str:
    """The path of the bus on pins 3 and 5, or "" when I2C is switched off or programs cannot reach it."""
    for path in glob.glob(f"{sys_root}/bus/i2c/devices/i2c-*"):
        real = os.path.realpath(path)
        if len(re.findall(r"/i2c-\d+(?=/|$)", real)) > 1 or glob.glob(f"{real}/i2c-[0-9]*"):
            continue   # behind a multiplexer, or the bus such a multiplexer hangs on: the display's
        controller = re.search(r"/([0-9a-f]+)\.i2c/", real + "/")
        if not controller:
            try:
                controller = re.search(r"i2c@([0-9a-f]+)", (Path(path) / "name").read_text())
            except OSError:
                continue
        node = f"{dev}/{Path(path).name}"
        if controller and controller[1].endswith(PINS_3_AND_5) and os.path.exists(node):
            return node
    return ""
