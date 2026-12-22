"""The header's I2C bus, through the kernel's /dev/i2c-N, with nothing but ioctl.

Only the bus on GPIO 2 and 3 is ever used, and it is chosen by which controller it is, not by its number: the display,
the camera connector and the HDMI ports have I2C buses too, and a touch screen lives on one of them. The kernel lets
several programs use one bus, a transfer at a time.

The time a transfer may take is a setting of the bus, shared by every program on it: another tool may have set it to
0.1 s, and a whole picture takes longer than that at the usual 100 kHz. So reads are cut into pieces that are done well
inside it, which also lets the others in between, and the setting is left alone.
"""

from __future__ import annotations

import ctypes
import errno
import fcntl
import glob
import os
import re
from pathlib import Path

I2C_SLAVE, I2C_RDWR, I2C_SMBUS = 0x0703, 0x0707, 0x0720
M_RD = 0x0001
# The controller behind GPIO 2 and 3, by the end of its address: Pi 1 to 4 and CM4, then Pi 5's RP1.
HEADER = ("804000", "074000")
USUAL_CLOCK = 100_000
PIECE = 256          # bytes in one read: 23 ms at 100 kHz


class BusError(OSError):
    """The bus or a part on it did not do as asked. Its text is for the person."""


class NoAnswer(BusError):
    """Nothing took the address."""


class Msg(ctypes.Structure):
    _fields_ = [("addr", ctypes.c_uint16), ("flags", ctypes.c_uint16), ("len", ctypes.c_uint16), ("buf", ctypes.POINTER(ctypes.c_uint8))]


class Rdwr(ctypes.Structure):
    _fields_ = [("msgs", ctypes.POINTER(Msg)), ("nmsgs", ctypes.c_uint32)]


class SmbusData(ctypes.Union):
    _fields_ = [("byte", ctypes.c_uint8), ("word", ctypes.c_uint16), ("block", ctypes.c_uint8 * 34)]


class Smbus(ctypes.Structure):
    _fields_ = [("read_write", ctypes.c_uint8), ("command", ctypes.c_uint8), ("size", ctypes.c_uint32), ("data", ctypes.POINTER(SmbusData))]


def trouble(err: OSError) -> BusError:
    if err.errno in (errno.EREMOTEIO, errno.ENXIO, errno.EIO, errno.EINVAL):
        return NoAnswer("The sensor does not answer. Check its power and its wires.")
    if err.errno in (errno.ETIMEDOUT, errno.EAGAIN, errno.EBUSY):
        return BusError("The I2C bus is held up. A loose cable, or SDA and SCL swapped, can hold a line low.")
    if err.errno in (errno.EACCES, errno.EPERM):
        return BusError("This tool is not allowed to use the I2C bus. Its user needs the i2c group.")
    return BusError("The I2C bus could not be used.")


class Bus:
    def __init__(self, number: int, dev: str = "/dev") -> None:
        self.number = number
        try:
            self.fd = os.open(f"{dev}/i2c-{number}", os.O_RDWR | os.O_CLOEXEC)
        except OSError as err:
            raise trouble(err) from None

    def close(self) -> None:
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def transfer(self, address: int, write: bytes = b"", read: int = 0) -> bytes:
        """A write, a read, or both with a repeated start between them."""
        messages, buffers = [], []
        if write or not read:
            out = (ctypes.c_uint8 * max(1, len(write)))(*write)
            buffers.append(out)
            messages.append(Msg(address, 0, len(write), out))
        if read:
            into = (ctypes.c_uint8 * read)()
            buffers.append(into)
            messages.append(Msg(address, M_RD, read, into))
        packed = (Msg * len(messages))(*messages)
        try:
            fcntl.ioctl(self.fd, I2C_RDWR, Rdwr(packed, len(messages)))
        except OSError as err:
            raise trouble(err) from None
        return bytes(buffers[-1]) if read else b""

    def answers(self, address: int) -> bool:
        """Whether anything takes this address, asked the way i2cdetect does: an empty write."""
        try:
            fcntl.ioctl(self.fd, I2C_SLAVE, address)     # EBUSY when a kernel driver has this address
            fcntl.ioctl(self.fd, I2C_SMBUS, Smbus(0, 0, 0, None))
            return True
        except OSError as err:
            if err.errno in (errno.ETIMEDOUT, errno.EAGAIN, errno.EACCES, errno.EPERM):
                raise trouble(err) from None
            return False


# The Melexis arrays: a 16-bit address, then 16-bit words, both with the high byte first.

def read_words(bus, address: int, start: int, count: int) -> bytes:
    """count words from start, big-endian, in pieces."""
    out = b""
    for at in range(0, count * 2, PIECE):
        out += bus.transfer(address, (start + at // 2).to_bytes(2, "big"), min(PIECE, count * 2 - at))
    return out


def write_word(bus, address: int, register: int, value: int) -> None:
    bus.transfer(address, register.to_bytes(2, "big") + value.to_bytes(2, "big"))


def _read(path: str) -> str:
    try:
        return Path(path).read_text().strip("\0 \n")
    except OSError:
        return ""


def header_bus(sys_root: str = "/sys", dev: str = "/dev") -> dict | None:
    """The bus on GPIO 2 and 3: {"n", "open", "clock", "taken": {address: driver}}, or None when it is switched off."""
    for path in sorted(glob.glob(f"{sys_root}/bus/i2c/devices/i2c-*")):
        n, real, name = int(path.rsplit("-", 1)[1]), os.path.realpath(path), _read(f"{path}/name")
        if "mux" in name or len(re.findall(r"/i2c-\d+(?=/|$)", real)) > 1 or glob.glob(f"{real}/i2c-[0-9]*"):
            continue     # a channel of the display's multiplexer, or the bus behind it
        controller = re.search(r"/([0-9a-f]+)\.i2c/", real + "/") or re.search(r"i2c@([0-9a-f]+)", name)
        if not controller or controller[1][-6:] not in HEADER:
            continue
        try:
            clock = int.from_bytes(Path(f"{path}/of_node/clock-frequency").read_bytes()[:4], "big") or USUAL_CLOCK
        except OSError:
            clock = USUAL_CLOCK
        taken = {}
        for child in glob.glob(f"{real}/{n}-00*"):
            if os.path.exists(f"{child}/driver"):
                taken[int(Path(child).name.split("-")[1], 16)] = Path(os.path.realpath(f"{child}/driver")).name
        return {"n": n, "open": os.path.exists(f"{dev}/i2c-{n}"), "clock": clock, "taken": taken}
    return None
