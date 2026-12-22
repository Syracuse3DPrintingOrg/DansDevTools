"""Images: write one to a drive, read a drive into one, copy a drive to another. Each ends by reading every byte back.

The beginning of the drive (its partition table) is blanked first and written
last, once everything else has been read back. A write that is stopped, pulled
or wrong part way leaves a drive that looks empty, not one that boots halfway.

Compressed images are unpacked by the usual programs (xz, zstd, gzip), started
as the tool's own user with nothing but the open file and a pipe.
"""

from __future__ import annotations

import binascii
import fcntl
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

from .engine import MIB, PAGE, Disk, Trouble, aligned, blank

CHUNK = 4 * MIB
PATH = "/usr/sbin:/usr/bin:/sbin:/bin"
ENDS = {".img": "raw", ".iso": "raw", ".raw": "raw", ".xz": "xz", ".gz": "gz", ".zst": "zst", ".zip": "zip"}


def kind(name: str) -> str:
    """How an image file is packed, from its name. The first bytes are checked when it is opened."""
    return next((k for end, k in ENDS.items() if name.lower().endswith(end)), "")


def real_kind(fd: int) -> str:
    """How a file is packed, from what is in it: a name proves nothing."""
    head = os.pread(fd, 6, 0)
    return "xz" if head == b"\xfd7zXZ\0" else "gz" if head[:2] == b"\x1f\x8b" else "zst" if head[:4] == b"\x28\xb5\x2f\xfd" else "zip" if head[:4] == b"PK\3\4" else "raw"


def _member(fd: int) -> zipfile.ZipInfo:
    """The image in a zip: the biggest file with the right name."""
    with os.fdopen(os.dup(fd), "rb") as f:
        try:
            rows = zipfile.ZipFile(f).infolist()
        except (zipfile.BadZipFile, ValueError, OSError, struct.error):
            raise Trouble("That zip file is damaged. Get it again.", "source") from None
    rows = [r for r in rows[:5000] if r.filename.lower().endswith((".img", ".iso", ".raw", ".bin")) and not r.is_dir()]
    if not rows:
        raise Trouble("There is no image in that zip file.", "source")
    return max(rows, key=lambda r: r.file_size)


def _run(argv: list[str], user: int | None, **more) -> subprocess.Popen:
    who = {"user": user, "group": user, "extra_groups": []} if user is not None else {}
    try:
        return subprocess.Popen(argv, env={"PATH": PATH, "LC_ALL": "C"}, stderr=subprocess.DEVNULL, close_fds=True, **who, **more)
    except FileNotFoundError:
        raise Trouble(f"The program {argv[0]} is missing on this device. Installing this tool again brings it.", "tool") from None


class Source:
    """An image file as a stream of plain bytes."""

    def __init__(self, fd: int, user: int | None = None) -> None:
        self.fd, self.kind, self.child, self.user = fd, real_kind(fd), None, user
        self.packed = os.fstat(fd).st_size
        self.size = self._size()        # unpacked, or None when the file does not say

    def _size(self) -> int | None:
        if self.kind == "raw":
            return self.packed
        if self.kind == "zip":
            return _member(self.fd).file_size
        if self.kind == "xz":
            return _xz_size(self.fd, self.packed)
        if self.kind == "zst":
            return _zstd_size(os.pread(self.fd, 18, 0))
        return None

    def start(self) -> None:
        os.lseek(self.fd, 0, os.SEEK_SET)
        if self.kind == "raw":
            os.posix_fadvise(self.fd, 0, 0, os.POSIX_FADV_SEQUENTIAL)
            return
        if self.kind == "zip":
            argv = [sys.executable or "/usr/bin/python3", "-I", str(Path(__file__).with_name("unzip.py")), _member(self.fd).filename]
        else:
            argv = {"xz": ["xz", "-dc", "-T3"], "gz": ["gzip", "-dc"], "zst": ["zstd", "-dcq", "--long=31"]}[self.kind]
            if self.kind == "gz" and shutil.which("pigz", path=PATH):
                argv = ["pigz", "-dc"]
        self.child = _run(argv, self.user, stdin=self.fd, stdout=subprocess.PIPE)
        try:
            fcntl.fcntl(self.child.stdout, fcntl.F_SETPIPE_SZ, MIB)
        except OSError:
            pass

    def fill(self, buf) -> int:
        """As much as there is, up to the size of buf. 0 at the end."""
        view, done = memoryview(buf), 0
        fd = self.child.stdout.fileno() if self.child else self.fd
        while done < len(view):
            n = os.readv(fd, [view[done:]])
            if not n:
                break
            done += n
        return done

    def far(self) -> float:
        """How much of the file has been read, 0 to 1. The unpacker reads through the same open file, so its place is ours."""
        return min(1.0, os.lseek(self.fd, 0, os.SEEK_CUR) / max(1, self.packed))

    def end(self) -> None:
        """The unpacker has to have been content: its checksums cover what it gave."""
        if self.child and self.child.wait(timeout=60):
            raise Trouble("The image file is damaged: it does not unpack to the end. Get it again.", "source")

    def close(self) -> None:
        if self.child:
            self.child.stdout.close()
            if self.child.poll() is None:
                self.child.kill()
            self.child.wait()
            self.child = None


def _xz_size(fd: int, size: int) -> int | None:
    """The unpacked size from the index at the end of an .xz file."""
    foot = os.pread(fd, 12, max(0, size - 12))
    if len(foot) < 12 or foot[10:] != b"YZ" or binascii.crc32(foot[4:10]) != int.from_bytes(foot[:4], "little"):
        return None
    length = (int.from_bytes(foot[4:8], "little") + 1) * 4
    if length > min(size - 24, 16 * MIB):
        return None
    index = os.pread(fd, length, size - 12 - length)
    if len(index) < 8 or index[0] or binascii.crc32(index[:-4]) != int.from_bytes(index[-4:], "little"):
        return None
    at = 1

    def number() -> int:
        nonlocal at
        value = shift = 0
        while True:
            c = index[at]
            at += 1
            value |= (c & 0x7F) << shift
            shift += 7
            if not c & 0x80 or shift > 63:
                return value
    try:
        return sum((number(), number())[1] for _ in range(number()))
    except IndexError:
        return None


def _zstd_size(head: bytes) -> int | None:
    """The size a Zstandard frame says it unpacks to, if it does."""
    if len(head) < 14:
        return None
    flags = head[4]
    at = 5 + (0 if flags & 0x20 else 1) + (0, 1, 2, 4)[flags & 3]
    width = (1 if flags & 0x20 else 0, 2, 4, 8)[flags >> 6]
    if not width:
        return None
    return int.from_bytes(head[at:at + width], "little") + (256 if width == 2 else 0)


# Reading back ---------------------------------------------------------------------------------

def digest(view) -> bytes:
    return hashlib.blake2b(view, digest_size=16).digest()


def compare(job, disk: Disk, digests: list[bytes], length: int, start: int, says: str) -> None:
    """Read chunk `start` and on, and compare each with what was written."""
    buf = aligned(CHUNK)
    job.phase("back", says, max(1, length - start * CHUNK))
    for i in range(start, len(digests)):
        job.check()
        at = i * CHUNK
        view = memoryview(buf)[:min(CHUNK, length - at)]
        t = disk.clock()
        try:
            disk.read(view, at)
            fine = digest(view) == digests[i]
        except OSError as err:
            disk.failed(err)
            fine = False
        job.moved("read", at, len(view), disk.clock() - t)
        if not fine:
            job.bad(at, at + len(view))
            raise Trouble(f"What was written did not read back the same, {at / 1e9:.2f} GB in. The drive is worn out or fake: test it before trusting it with anything.", "bad")


def pour(job, disk: Disk, fill, size: int | None, far=None, end=lambda: None, check: bool = True, says: str = "Writing") -> dict:
    """Write a stream to the drive. fill(buf) gives the next bytes; size is how many there will be, if that is known."""
    if size is not None and size > disk.size:
        raise Trouble(f"The image needs {size / 1e9:.1f} GB and this drive holds {disk.size / 1e9:.1f} GB. Use a bigger one.", "small")
    head, buf, digests, at = aligned(CHUNK), aligned(CHUNK), [], 0
    job.firm = True
    # The old table goes first, both copies, so nothing takes a half written drive for a good one.
    blank(job, disk, [(0, CHUNK), ((disk.size - MIB) // PAGE * PAGE, MIB)] if disk.size > 2 * CHUNK else [(0, disk.size)])
    job.clear()
    job.phase("write", says, size or 1000)
    while True:
        job.check()
        into = head if at == 0 else buf
        n = fill(into)
        if not n:
            break
        full = -(-n // PAGE) * PAGE
        if at + full > disk.size:
            full = -(-n // disk.block) * disk.block
        view = memoryview(into)[:full]
        view[n:] = bytes(full - n)
        if at + full > disk.size:
            raise Trouble(f"The image is bigger than this drive, which holds {disk.size / 1e9:.1f} GB. Use a bigger one.", "small")
        digests.append(digest(view))
        t = disk.clock()
        if at:
            try:
                disk.write(view, at)
            except OSError as err:
                disk.failed(err)
                raise Trouble(f"The drive could not be written, {at / 1e9:.2f} GB in. It is worn out or fake: test it before trusting it with anything.", "bad") from None
        job.moved("write", at, full, disk.clock() - t, int(1000 * far()) if far and not size else None)
        at += full
        if n < CHUNK:
            break
    end()
    if not at:
        raise Trouble("That image file is empty.", "source")
    disk.forget()
    if check:
        compare(job, disk, digests, at, 1, "Reading it back")
    job.phase("table", "Writing the beginning", CHUNK)
    first = memoryview(head)[:min(CHUNK, at)]
    try:
        disk.write(first, 0)
        disk.forget()
        disk.read(memoryview(buf)[:len(first)], 0)
    except OSError as err:
        disk.failed(err)
        raise Trouble("The beginning of the drive could not be written. It is worn out: use another.", "bad") from None
    if digest(memoryview(buf)[:len(first)]) != digests[0]:
        raise Trouble("The beginning of the drive did not read back the same. It is worn out: use another.", "bad")
    job.firm = False
    return {"verdict": "written", "bytes": at, "checked": check, "write": job.average("write"), "read": job.average("read")}


def write(job, disk: Disk, source: Source, check: bool = True) -> dict:
    source.start()
    try:
        return pour(job, disk, source.fill, source.size, source.far, source.end, check)
    finally:
        source.close()


# Backup -----------------------------------------------------------------------------------------

class Rescue:
    """Reads a drive from the beginning, going round what cannot be read: zeros there, and a count of it."""

    def __init__(self, job, disk: Disk, end: int, piece: int = PAGE) -> None:
        self.job, self.disk, self.end, self.piece, self.at, self.lost = job, disk, end, piece, 0, 0

    def fill(self, buf) -> int:
        n = min(len(buf), self.end - self.at)
        if n <= 0:
            return 0
        full = min(-(-n // PAGE) * PAGE, self.disk.size - self.at)
        view = memoryview(buf)[:full]
        try:
            self.disk.read(view, self.at)
        except OSError as err:
            self.disk.failed(err)
            self._round(view)
        self.at += full
        return full

    def _round(self, view) -> None:
        small = aligned(self.piece)
        for off in range(0, len(view), self.piece):
            self.job.check()
            n = min(self.piece, len(view) - off)
            try:
                self.disk.read(memoryview(small)[:n], self.at + off)
                view[off:off + n] = memoryview(small)[:n]
            except OSError as err:
                self.disk.failed(err)
                view[off:off + n] = bytes(n)
                self.lost += n
                self.job.bad(self.at + off, self.at + off + n)
                if self.lost > 64 * MIB:
                    raise Trouble("Too much of the drive cannot be read to make a copy worth keeping (64 MB so far).", "bad") from None


PACK = {"zst": ["zstd", "-q", "-3", "-T3", "-c"], "gz": ["pigz", "-3", "-c"], "raw": ["cat"]}
UNPACK = {"zst": ["zstd", "-dcq"], "gz": ["pigz", "-dc"], "raw": ["cat"]}


def guess(disk: Disk, end: int, samples: int = 96) -> int:
    """About how big a backup will be, from how well pieces from all over the drive pack. On the high side: a backup that
    turns out bigger than there is room for is stopped, after an hour's work."""
    import zlib
    buf, packed, size = aligned(256 * 1024), 0, 0
    for i in range(samples):
        at = (end - len(buf)) * i // max(1, samples - 1) // PAGE * PAGE
        if at < 0:
            return end
        try:
            disk.read(buf, at)
        except OSError as err:
            disk.failed(err)
            continue
        packed += len(zlib.compress(buf, 1))
        size += len(buf)
    return min(end, int(end * packed / size * 1.15) + 16 * MIB) if size else end


def save(job, disk: Disk, end: int, out: int, how: str, user: int | None = None, left=lambda: 1) -> dict:
    """The first `end` bytes of the drive into the open file `out`, packed, then unpacked again and compared."""
    rescue, buf, digests, at = Rescue(job, disk, end), aligned(CHUNK), [], 0
    job.phase("read", "Reading the drive", end)
    child = _run(PACK[how], user, stdin=subprocess.PIPE, stdout=out)
    try:
        while True:
            job.check()
            if left() <= 0:
                raise Trouble("There is no room left for the rest of the copy. Choose a drive with more room.", "full")
            t = disk.clock()
            n = rescue.fill(buf)
            if not n:
                break
            view = memoryview(buf)[:n]
            job.moved("read", at, n, disk.clock() - t)
            digests.append(digest(view))
            done = 0
            while done < n:
                done += os.write(child.stdin.fileno(), view[done:done + MIB])
            at += n
        child.stdin.close()
        if child.wait(timeout=600):
            raise BrokenPipeError
        os.fsync(out)
    except (BrokenPipeError, OSError):
        raise Trouble("The copy could not be stored. The drive it goes to is full, or was pulled out.", "full") from None
    finally:
        if child.poll() is None:
            child.kill()
        child.wait()
    job.phase("back", "Checking the copy", at)
    os.posix_fadvise(out, 0, 0, os.POSIX_FADV_DONTNEED)
    os.lseek(out, 0, os.SEEK_SET)
    child = _run(UNPACK[how], user, stdin=out, stdout=subprocess.PIPE)
    try:
        for i, want in enumerate(digests):
            job.check()
            view, done = memoryview(buf)[:min(CHUNK, at - i * CHUNK)], 0
            while done < len(view):
                n = os.readv(child.stdout.fileno(), [view[done:]])
                if not n:
                    break
                done += n
            if done < len(view) or digest(view) != want:
                raise Trouble("The copy does not read back the same as the drive. The place it was stored is failing: use another.", "bad")
            job.phases[-1]["done"] += done
    finally:
        child.stdout.close()
        if child.poll() is None:
            child.kill()
        child.wait()
    return {"verdict": "saved", "bytes": at, "packed": os.fstat(out).st_size, "lost": rescue.lost, "read": job.average("read")}


def clone(job, disk: Disk, onto: Disk, end: int) -> dict:
    """One drive onto another, as far as `end`."""
    if end > onto.size:
        raise Trouble(f"What is on the first drive reaches {end / 1e9:.1f} GB and the second holds {onto.size / 1e9:.1f} GB. Use a bigger one.", "small")
    rescue = Rescue(job, disk, end)
    out = pour(job, onto, rescue.fill, -(-end // PAGE) * PAGE if end % PAGE else end, says="Copying")
    return {**out, "verdict": "copied", "lost": rescue.lost}
