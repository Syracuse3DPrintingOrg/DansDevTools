"""A serial port, on termios alone.

Two things a general library does not do matter here. Both control lines change in one request
(TIOCMSET): dropped one after the other, the usual ESP32 auto-reset circuit sees RTS on its own for
a moment and restarts the board. And any speed can be set (74880, which an ESP8266 starts at).
Opening a port still raises DTR, which restarts an Arduino: Linux does that before a program can ask
it not to.
"""

from __future__ import annotations

import errno
import fcntl
import os
import select
import struct
import termios
import time

from benchkit import ports as locks

TCGETS2, TCSETS2, BOTHER, CBAUD = 0x802C542A, 0x402C542B, 0o010000, 0o010017
DTR, RTS = termios.TIOCM_DTR, termios.TIOCM_RTS
SPEEDS = (300, 1200, 2400, 4800, 9600, 14400, 19200, 28800, 38400, 57600, 74880, 115200, 128000, 230400, 250000, 256000, 460800, 500000,
          921600, 1000000, 1500000, 2000000, 3000000)
# What moves the lines of a pretend board (demo.py): a pseudo-terminal has none of its own.
PRETEND: dict[str, object] = {}
BITS = {5: termios.CS5, 6: termios.CS6, 7: termios.CS7, 8: termios.CS8}


class PortError(OSError):
    """Said to the person as it is. gone is true when the board was unplugged."""

    def __init__(self, says: str, gone: bool = False) -> None:
        super().__init__(says)
        self.gone = gone


def words(err: OSError) -> PortError:
    if isinstance(err, PortError):
        return err
    if err.errno is None and str(err).startswith("port in use by "):
        by = str(err)[15:]
        return PortError(f"{by[:1].upper() + by[1:]} is using this port. Stop it there first.")
    if err.errno in (errno.ENOENT, errno.ENODEV, errno.ENXIO, errno.EIO):
        return PortError("The board is not there any more. Plug it in again.", gone=True)
    if err.errno in (errno.EBUSY, errno.EAGAIN):
        return PortError("Another program has this port open. Close it there first.")
    if err.errno in (errno.EACCES, errno.EPERM):
        return PortError("This tool is not allowed to open the port. Set up the flashing station from the DDT console (Set Up), then restart the tool.")
    return PortError("The port could not be opened. Unplug the board, plug it in again and try once more.")


class Port:
    def __init__(self, path: str, baud: int = 115200, bits: int = 8, parity: str = "N", stop: int = 1) -> None:
        self.path, self.baud, self.lines_work = path, baud, True
        try:
            locks.require_free(path)   # before it is opened: opening alone restarts many boards
            self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError as err:
            raise words(err) from None
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.ioctl(self.fd, termios.TIOCEXCL)   # nobody else opens it while it is in use here
            self.setup(baud, bits, parity, stop)
            termios.tcflush(self.fd, termios.TCIFLUSH)   # what was said before this began is not an answer to it
        except (OSError, termios.error) as err:
            os.close(self.fd)
            self.fd = -1
            raise words(err if isinstance(err, OSError) else OSError(*err.args)) from None

    def setup(self, baud: int, bits: int = 8, parity: str = "N", stop: int = 1) -> None:
        a = termios.tcgetattr(self.fd)
        a[0] = a[1] = a[3] = 0                                   # nothing translated, nothing echoed
        a[2] = termios.CREAD | termios.CLOCAL | BITS[bits] | (termios.CSTOPB if stop == 2 else 0)   # no HUPCL: closing changes no line
        if parity != "N":
            a[2] |= termios.PARENB | (termios.PARODD if parity == "O" else 0)
        a[6][termios.VMIN], a[6][termios.VTIME] = 0, 0
        termios.tcsetattr(self.fd, termios.TCSANOW, a)
        raw = bytearray(fcntl.ioctl(self.fd, TCGETS2, bytes(44)))
        flags = struct.unpack_from("<I", raw, 8)[0]
        struct.pack_into("<I", raw, 8, flags & ~CBAUD | BOTHER)
        struct.pack_into("<II", raw, 36, baud, baud)
        fcntl.ioctl(self.fd, TCSETS2, bytes(raw))
        self.baud = baud

    def read(self, wait: float = 0.1, most: int = 4096) -> bytes:
        """What has come in, waiting up to wait seconds. Empty when nothing has."""
        try:
            ready, _, _ = select.select([self.fd], [], [], wait)
            if not ready:
                return b""
            got = os.read(self.fd, most)
        except BlockingIOError:
            return b""
        except (OSError, ValueError) as err:
            raise words(err if isinstance(err, OSError) else OSError(errno.ENODEV, "")) from None
        if not got:   # ready, and nothing to read: the port has gone
            raise PortError("The board was unplugged.", gone=True)
        return got

    def write(self, data: bytes, within: float = 5.0) -> None:
        until = time.monotonic() + within
        while data:
            try:
                _, ready, _ = select.select([], [self.fd], [], max(0.0, until - time.monotonic()))
                if not ready:
                    raise PortError("The board is not taking what is sent. Its firmware may not read this port.")
                data = data[os.write(self.fd, data):]
            except BlockingIOError:
                continue
            except OSError as err:
                raise words(err) from None

    def lines(self) -> dict | None:
        """{dtr, rts}, or None when the port has none (a socket or a pseudo-terminal)."""
        if self.path in PRETEND:
            return PRETEND[self.path].lines()
        try:
            v = struct.unpack("I", fcntl.ioctl(self.fd, termios.TIOCMGET, b"\0\0\0\0"))[0]
        except OSError:
            self.lines_work = False
            return None
        return {"dtr": bool(v & DTR), "rts": bool(v & RTS)}

    def set_lines(self, dtr: bool, rts: bool) -> bool:
        if self.path in PRETEND:
            PRETEND[self.path].set_lines(dtr, rts)
            return True
        try:
            v = struct.unpack("I", fcntl.ioctl(self.fd, termios.TIOCMGET, b"\0\0\0\0"))[0]
            v = v & ~(DTR | RTS) | (DTR if dtr else 0) | (RTS if rts else 0)
            fcntl.ioctl(self.fd, termios.TIOCMSET, struct.pack("I", v))
        except OSError as err:
            if err.errno in (errno.ENOTTY, errno.EINVAL):
                self.lines_work = False
                return False
            raise words(err) from None
        return True

    def _walk(self, steps: list[tuple[bool, bool, float]]) -> bool:
        for dtr, rts, wait in steps:
            if not self.set_lines(dtr, rts):
                return False
            time.sleep(wait)
        return True

    def restart(self) -> bool:
        """Restart the board. RTS on its own holds an Espressif chip in reset; DTR rising resets an Arduino."""
        return self._walk([(False, True, 0.12), (False, False, 0.05), (True, True, 0)])

    def bootloader(self, jtag: bool = False) -> bool:
        """Restart an Espressif board into its bootloader, as esptool does."""
        if jtag:
            return self._walk([(False, False, 0.1), (True, False, 0.1), (True, True, 0), (False, True, 0.1), (False, False, 0)])
        return self._walk([(False, False, 0), (True, True, 0), (False, True, 0.1), (True, False, 0.05), (False, False, 0)])

    def close(self) -> None:
        if self.fd >= 0:
            fd, self.fd = self.fd, -1
            try:
                fcntl.ioctl(fd, termios.TIOCNXCL)   # the lock belongs to the port, not to this program: leave none behind
            except OSError:
                pass
            os.close(fd)

    def __enter__(self) -> "Port":
        return self

    def __exit__(self, *_) -> None:
        self.close()
