"""A USB serial port, on termios alone. These analyzers are USB devices all through: the speed set here means nothing.

A port is asked about before it is opened (benchkit.ports) and locked while it is open, so that other tools see who
has it and nobody else reads from it.
"""

from __future__ import annotations

import errno
import fcntl
import os
import select
import termios
import time

from benchkit import ports as locks


class PortError(OSError):
    """Said to the person as it is. gone is true when the analyzer was unplugged."""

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
        return PortError("The analyzer was unplugged. Plug it in again.", gone=True)
    if err.errno in (errno.EBUSY, errno.EAGAIN):
        return PortError("Another program has this port open. Close it there first.")
    if err.errno in (errno.EACCES, errno.EPERM):
        return PortError("This tool is not allowed to open the port. Install the tool again from the DDT console, which gives it that right.")
    return PortError("The port could not be opened. Unplug the analyzer, plug it in again and try once more.")


class Port:
    def __init__(self, path: str) -> None:
        self.path = path
        try:
            locks.require_free(path)
            self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError as err:
            raise words(err) from None
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.ioctl(self.fd, termios.TIOCEXCL)
            a = termios.tcgetattr(self.fd)
            a[0] = a[1] = a[3] = 0                      # raw: the V2's answers are bytes, not text
            a[2] = termios.CREAD | termios.CLOCAL | termios.CS8
            a[4] = a[5] = termios.B115200
            a[6][termios.VMIN], a[6][termios.VTIME] = 0, 0
            termios.tcsetattr(self.fd, termios.TCSANOW, a)
            termios.tcflush(self.fd, termios.TCIFLUSH)
        except (OSError, termios.error) as err:
            os.close(self.fd)
            self.fd = -1
            raise words(err if isinstance(err, OSError) else OSError(*err.args)) from None

    def read(self, wait: float = 0.1, most: int = 65536) -> bytes:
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
        if not got:
            raise PortError("The analyzer was unplugged. Plug it in again.", gone=True)
        return got

    def write(self, data: bytes, within: float = 3.0) -> None:
        until = time.monotonic() + within
        while data:
            try:
                _, ready, _ = select.select([], [self.fd], [], max(0.0, until - time.monotonic()))
                if not ready:
                    raise PortError("The analyzer is not taking commands. Unplug it, plug it in again and wait for its screen.")
                data = data[os.write(self.fd, data):]
            except BlockingIOError:
                continue
            except (OSError, ValueError) as err:
                raise words(err if isinstance(err, OSError) else OSError(errno.ENODEV, "")) from None

    def drain(self, quiet: float = 0.05, most: float = 1.0) -> bytes:
        """Take what is still coming until nothing has for a moment."""
        out, until = b"", time.monotonic() + most
        while time.monotonic() < until:
            got = self.read(quiet)
            if not got:
                break
            out = (out + got)[-4096:]
        return out

    def close(self) -> None:
        if self.fd >= 0:
            fd, self.fd = self.fd, -1
            try:
                fcntl.ioctl(fd, termios.TIOCNXCL)
            except OSError:
                pass
            os.close(fd)
