import errno
import os

import pytest

from usb_drives.root.engine import MIB, Disk
from usb_drives.root.jobs import Job


class File(Disk):
    """A sparse file that acts as a card."""

    def __init__(self, path, size):
        self.path = path
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_TRUNC)
        os.ftruncate(fd, size)
        super().__init__(fd, size)
        self.wrote = 0

    def write(self, buf, at):
        self.wrote += len(buf)
        super().write(buf, at)


class Wraps(File):
    """Claims `size` and has `real`: what is written past the end lands at the beginning."""

    def __init__(self, path, size, real):
        super().__init__(path, size)
        self.real = real

    def _each(self, buf, at, run):
        view, step = memoryview(buf), 65536 if len(buf) % 65536 == 0 else 4096
        for off in range(0, len(view), step):
            run(view[off:off + step], (at + off) % self.real)

    def read(self, buf, at):
        self._each(buf, at, super().read)

    def write(self, buf, at):
        self._each(buf, at, super().write)


class Ends(File):
    """Claims `size` and throws away what is written past `real`."""

    def __init__(self, path, size, real, errors=False):
        super().__init__(path, size)
        self.real, self.errors = real, errors

    def write(self, buf, at):
        n = max(0, min(len(buf), self.real - at))
        if self.errors and n < len(buf):
            raise OSError(errno.EIO, "past the end")
        if n:
            super().write(memoryview(buf)[:n], at)


class Bad(File):
    """Has places that cannot be read."""

    def __init__(self, path, size, spots):
        super().__init__(path, size)
        self.spots = spots

    def read(self, buf, at):
        if any(at < b and at + len(buf) > a for a, b in self.spots):
            raise OSError(errno.EIO, "bad spot")
        super().read(buf, at)


class Pulled(File):
    """Goes away once this much was moved, first with the error a USB drive gives and then for good."""

    def __init__(self, path, size, after):
        super().__init__(path, size)
        self.after, self.gone = after, False
        self.alive = lambda: not self.gone

    def _count(self, n):
        self.after -= n
        if self.after < 0:
            self.gone = True
            raise OSError(errno.EIO, "gone")

    def read(self, buf, at):
        self._count(len(buf))
        super().read(buf, at)

    def write(self, buf, at):
        self._count(len(buf))
        super().write(buf, at)


def job(disk, kind="test"):
    return Job(kind, {"name": "sda", "size": disk.size})


@pytest.fixture
def card(tmp_path):
    made = []

    def make(kind, *args, **more):
        disk = kind(tmp_path / f"card{len(made)}.img", *args, **more)
        made.append(disk)
        return disk
    yield make
    for d in made:
        os.close(d.fd)


__all__ = ["MIB", "Bad", "Ends", "File", "Pulled", "Wraps", "job"]
