"""I2C on the header, through the kernel's /dev/i2c-N, with nothing but ioctl.

Which buses count as the header's is decided by what they are, not by number. On these boards the display and
camera connectors have an I2C bus of their own (10, behind the multiplexer 22 that also makes bus 0), and so do
the HDMI ports (20 and 21). A touch screen lives on one of those: they are left out here, and nothing in this tool
can be pointed at one. A bus behind a USB adapter is the person's own and is listed.
"""

from __future__ import annotations

import ctypes
import errno
import fcntl
import glob
import os
import re
import threading
from pathlib import Path

from .hardware import BoardError

I2C_SLAVE, I2C_RDWR, I2C_SMBUS, I2C_TIMEOUT, I2C_RETRIES = 0x0703, 0x0707, 0x0720, 0x0702, 0x0701
M_RD = 0x0001
# The controllers that can be on header pins, by the end of their address: Pi 1 to 4 and CM4, then Pi 5's RP1.
HEADER_CONTROLLERS = {
    "804000": "GPIO 2 and 3", "205600": "extra bus 3", "205800": "extra bus 4", "205a00": "extra bus 5",
    "205a80": "extra bus 5", "205c00": "extra bus 6", "074000": "GPIO 2 and 3", "070000": "extra bus 0",
    "078000": "extra bus 2", "07c000": "extra bus 3"}
USB = re.compile(r"usb|cp2112|mcp2221|ft260|tiny|ch341|dln2|diolan", re.I)


class Msg(ctypes.Structure):
    _fields_ = [("addr", ctypes.c_uint16), ("flags", ctypes.c_uint16), ("len", ctypes.c_uint16),
                ("buf", ctypes.POINTER(ctypes.c_uint8))]


class Rdwr(ctypes.Structure):
    _fields_ = [("msgs", ctypes.POINTER(Msg)), ("nmsgs", ctypes.c_uint32)]


class SmbusData(ctypes.Union):
    _fields_ = [("byte", ctypes.c_uint8), ("word", ctypes.c_uint16), ("block", ctypes.c_uint8 * 34)]


class Smbus(ctypes.Structure):
    _fields_ = [("read_write", ctypes.c_uint8), ("command", ctypes.c_uint8), ("size", ctypes.c_uint32),
                ("data", ctypes.POINTER(SmbusData))]


class NoAnswer(BoardError):
    """Nothing took the address or the byte."""


class BusStuck(BoardError):
    """The lines did not move as they should."""


def trouble(err: OSError, address: int, bus: int) -> BoardError:
    if err.errno in (errno.EREMOTEIO, errno.ENXIO, errno.EIO, errno.EINVAL):
        return NoAnswer(f"Nothing answers at 0x{address:02X} on bus {bus}. Check its power and its wires.")
    if err.errno in (errno.ETIMEDOUT, errno.EAGAIN, errno.EBUSY):
        return BusStuck(f"Bus {bus} is held up. A part without power, a loose cable or swapped SDA and SCL can hold a line "
                        "low. Unplug the last thing you added.")
    if err.errno in (errno.EACCES, errno.EPERM):
        return BoardError("This tool is not allowed to use the I2C bus. Its user needs the i2c group.")
    return BoardError(f"Bus {bus} could not be used. It may have been unplugged.")


class Bus:
    """One bus. Every call holds its lock, so a page that reads a sensor cannot land in the middle of a scan."""

    def __init__(self, number: int, dev: str = "/dev") -> None:
        self.number, self.lock = number, threading.RLock()
        try:
            self.fd = os.open(f"{dev}/i2c-{number}", os.O_RDWR | os.O_CLOEXEC)
        except OSError as err:
            raise trouble(err, 0, number) from None
        try:
            fcntl.ioctl(self.fd, I2C_TIMEOUT, 10)   # in 10 ms: a stuck bus gives up after 0.1 s, not 1 s
            fcntl.ioctl(self.fd, I2C_RETRIES, 1)
        except OSError:
            pass

    def close(self) -> None:
        with self.lock:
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
        with self.lock:
            try:
                fcntl.ioctl(self.fd, I2C_RDWR, Rdwr(packed, len(messages)))
            except OSError as err:
                raise trouble(err, address, self.number) from None
        return bytes(buffers[-1]) if read else b""

    def _smbus(self, address: int, read_write: int, size: int, data=None) -> None:
        with self.lock:
            fcntl.ioctl(self.fd, I2C_SLAVE, address)   # EBUSY when a kernel driver has this address
            fcntl.ioctl(self.fd, I2C_SMBUS, Smbus(read_write, 0, size, data))

    def answers(self, address: int) -> bool:
        """Whether anything takes this address, asked the way i2cdetect does: an empty write, or a one-byte read
        where an empty write could upset an EEPROM or a clock chip."""
        try:
            if 0x30 <= address <= 0x37 or 0x50 <= address <= 0x5F:
                self._smbus(address, 1, 1, ctypes.pointer(SmbusData()))
            else:
                self._smbus(address, 0, 0)
            return True
        except OSError as err:
            if err.errno in (errno.ETIMEDOUT, errno.EAGAIN):
                raise trouble(err, address, self.number) from None
            if err.errno == errno.EBUSY:
                return False
            if err.errno in (errno.EOPNOTSUPP, errno.EINVAL):   # an adapter without empty writes
                try:
                    self._smbus(address, 1, 1, ctypes.pointer(SmbusData()))
                    return True
                except OSError:
                    return False
            return False


# ---------- Which buses there are ----------

def _read(path: Path) -> str:
    try:
        return path.read_text().strip("\0 \n")
    except OSError:
        return ""


def buses(sys_root: str = "/sys", dev: str = "/dev") -> list[dict]:
    """The header's buses and USB ones: [{"n", "name", "where", "open", "taken": {address: driver}}]."""
    out = []
    for path in sorted(glob.glob(f"{sys_root}/bus/i2c/devices/i2c-*"), key=lambda p: int(p.rsplit("-", 1)[1])):
        n, node = int(path.rsplit("-", 1)[1]), Path(path)
        real, name = os.path.realpath(path), _read(node / "name")
        if "mux" in name or len(re.findall(r"/i2c-\d+(?=/|$)", real)) > 1:
            continue   # a channel of a multiplexer: the display's, the camera's, or behind a part of the user's own
        if glob.glob(f"{real}/i2c-[0-9]*"):
            continue   # the bus behind such a multiplexer (every bus has an i2c-dev folder, which is not one)
        controller = re.search(r"/([0-9a-f]+)\.i2c/", real + "/") or re.search(r"i2c@([0-9a-f]+)", name)
        where = HEADER_CONTROLLERS.get(controller[1][-6:], "") if controller else ""
        usb = bool(USB.search(name)) or "/usb" in real
        software = "i2c-gpio" in name or re.search(r"/i2c@\d+/", real) is not None and "gpio" in name
        if not (where or usb or software):
            continue
        taken = {}
        for child in glob.glob(f"{real}/{n}-00*"):
            driver = os.path.realpath(f"{child}/driver") if os.path.exists(f"{child}/driver") else ""
            if driver:
                taken[int(Path(child).name.split("-")[1], 16)] = Path(driver).name
        out.append({"n": n, "name": f"I2C bus {n}", "where": where or ("USB adapter" if usb else "software bus on GPIO pins"),
                    "open": os.path.exists(f"{dev}/i2c-{n}"), "taken": taken})
    return out


def why_none(found: list[dict]) -> dict | None:
    """What stands between the person and a bus, and what puts it right."""
    if not found:
        return {"title": "I2C is off on this device",
                "text": "The two I2C pins (GPIO 2 and 3) are ordinary pins until I2C is switched on in the device's start-up "
                        "settings. It takes two lines and a restart.",
                "steps": [["/boot/firmware/config.txt", "dtparam=i2c_arm=on"], ["/etc/modules-load.d/i2c.conf", "i2c-dev"]]}
    if not any(b["open"] for b in found):
        return {"title": "The I2C bus is on, but programs cannot reach it",
                "text": "The bus is there. The part of the system that lets programs use it (i2c-dev) is not loaded. It takes one "
                        "line and a restart.",
                "steps": [["/etc/modules-load.d/i2c.conf", "i2c-dev"]]}
    return None


# ---------- Scanning ----------

FIRST, LAST = 0x08, 0x77    # the addresses outside are kept for other uses


def scan(bus, taken: dict[int, str], level=None) -> list[dict]:
    """Every address that answers. level(gpio) is asked first for a line that is held low."""
    if level is not None:
        low = [name for gpio, name in ((2, "SDA (GPIO 2)"), (3, "SCL (GPIO 3)")) if level(gpio) == 0]
        if low:
            raise BusStuck(f"{' and '.join(low)} {'is' if len(low) == 1 else 'are'} held low, so nothing can talk on this bus. "
                           "Look for a part without power, a loose cable, or a short to ground.")
    out = []
    for address in range(FIRST, LAST + 1):
        if address in taken:
            out.append({"address": address, "driver": taken[address]})
        elif bus.answers(address):
            out.append({"address": address, "driver": ""})
    return out
