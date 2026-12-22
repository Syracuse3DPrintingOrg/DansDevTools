"""The drive engine: test, measure, wipe. It works on anything with offsets, so its tests need no drive.

How a fake card is caught in minutes. A card that claims more than it has does
one of two things with what is written past its real end: it throws it away, or
it wraps round and writes over the beginning. The quick test writes marked
blocks and reads them back. The first W blocks are written without a gap and
then one block at every multiple of W up to the claimed end. Wherever the real
end R is, the first multiple of W past it lands in [0, W) once R is taken off,
on a block that was written before. So a wrap always shows, for any R, and the
number in the mark says how far off it is, which is the real size. W is about
the square root of the number of blocks: a 64 GB card takes 500 blocks of 1 MiB.

Every page of 4 KiB written by a test starts with a mark: this test's own
number and the page's place. What comes back says whether it is right, is from
another place, or was never written.
"""

from __future__ import annotations

import errno
import math
import mmap
import os
import random
import struct
import time

MIB = 1 << 20
PAGE = 4096
MAGIC = b"DDTcard1"
STAMP = struct.Struct("<8s8sQQ")
ONES = (1 << 64) - 1
GONE = {errno.ENODEV, errno.ENXIO, errno.ENOMEDIUM, errno.ESHUTDOWN, errno.ENOENT}
LOCKED = {errno.EROFS, errno.EPERM, errno.EACCES}


class Stopped(Exception):
    """Somebody pressed Stop."""


class Trouble(Exception):
    """Work that cannot go on, as a sentence. `why` is for the program: gone, locked, small, bad, source, full."""

    def __init__(self, says: str, why: str = "bad") -> None:
        super().__init__(says)
        self.why = why


PULLED = "The drive was pulled out, or its connection failed. What was on it can no longer be trusted: start again with it plugged in firmly."


def aligned(size: int) -> mmap.mmap:
    """Memory that starts on a page, which reading past the kernel's cache needs."""
    return mmap.mmap(-1, size)


class Disk:
    """Reads and writes at an offset. One already opened and checked descriptor, from the check to the last write."""

    def __init__(self, fd: int, size: int, alive=None, direct: bool = False, block: int = 512) -> None:
        self.fd, self.size, self.direct, self.block = fd, size, direct, block
        self.alive = alive or (lambda: True)

    clock = staticmethod(time.monotonic)

    def read(self, buf, at: int) -> None:
        view, done = memoryview(buf), 0
        while done < len(view):
            n = os.preadv(self.fd, [view[done:]], at + done)
            if n <= 0:
                raise OSError(errno.EIO, "nothing there")
            done += n

    def write(self, buf, at: int) -> None:
        view, done = memoryview(buf), 0
        while done < len(view):
            n = os.pwritev(self.fd, [view[done:]], at + done)
            if n <= 0:
                raise OSError(errno.EIO, "nothing written")
            done += n

    def sync(self) -> None:
        os.fsync(self.fd)

    def forget(self) -> None:
        """What is read next comes from the drive, not from the memory it was written through."""
        self.sync()
        if not self.direct:
            os.posix_fadvise(self.fd, 0, 0, os.POSIX_FADV_DONTNEED)

    def why(self, err: OSError) -> str:
        if err.errno in GONE or not self.alive():
            return "gone"
        return "locked" if err.errno in LOCKED else "bad"

    def failed(self, err: OSError) -> str:
        """"bad" for a bad spot, which the caller counts. A drive that went away or is locked ends the work here."""
        why = self.why(err)
        if why == "gone":
            raise Trouble(PULLED, "gone") from None
        if why == "locked":
            raise Trouble("The drive refuses to be written. A card or its adapter has a small lock switch on the side: slide it, and put the card back in.", "locked") from None
        return why


class Marks:
    """The marked data of one test: what page n must hold, and what a page that holds something else says."""

    def __init__(self, run: bytes | None = None) -> None:
        self.run = run or os.urandom(8)
        body = random.Random(self.run).randbytes(MIB)
        self.body = body + body
        self.want = bytearray()
        self.at = -1

    def make(self, page: int, size: int) -> bytearray:
        """The data for `size` bytes from this page on."""
        off = page % 256 * PAGE
        if len(self.want) != size or self.at % 256 != page % 256 or self.at < 0:
            self.want = bytearray(size)
            for i in range(0, size, MIB):
                n = min(MIB, size - i)
                self.want[i:i + n] = self.body[off:off + n]
        want, pack, run = self.want, STAMP.pack_into, self.run
        for i in range(size // PAGE):
            pack(want, i * PAGE, MAGIC, run, page + i, (page + i) ^ ONES)
        self.at = page
        return want

    def right(self, buf, page: int, size: int) -> bool:
        return self.make(page, size) == memoryview(buf)[:size]

    def read(self, buf, page: int, size: int) -> tuple[int, int, int, list[int]]:
        """(pages lost, pages from elsewhere, pages with wrong bits, how far off the ones from elsewhere are)."""
        view, want = memoryview(buf), self.make(page, size)
        lost = moved = bits = 0
        off: list[int] = []
        for i in range(size // PAGE):
            got = view[i * PAGE:(i + 1) * PAGE]
            if want[i * PAGE:(i + 1) * PAGE] == got:
                continue
            magic, run, number, check = STAMP.unpack_from(got)
            if magic == MAGIC and run == self.run and number ^ ONES == check:
                if number == page + i:
                    bits += 1
                else:
                    moved += 1
                    off.append(number - page - i)
            elif magic == MAGIC and number ^ ONES == check or bytes(got[:64]) in (bytes(64), b"\xff" * 64):
                lost += 1       # from an earlier test, or blank: what was written never arrived
            elif bytes(got[32:PAGE // 2]) == bytes(want[i * PAGE + 32:i * PAGE + PAGE // 2]):
                bits += 1       # the mark itself is what is damaged
            else:
                lost += 1
        return lost, moved, bits, off


# The quick test --------------------------------------------------------------------------

def spread(blocks: int) -> tuple[list[int], list[int]]:
    """(the blocks at the beginning, the blocks further out). See the top of this file."""
    w = min(blocks, max(16, math.isqrt(blocks) + 1))
    far = list(range(w, blocks, w))
    if blocks - 1 >= w and (not far or far[-1] != blocks - 1):
        far.append(blocks - 1)
    return list(range(w)), far


def judge(blocks: int, seen: list[tuple[int, str, list[int]]], block: int = MIB) -> dict:
    """What the samples mean. Each is (block, "ok"|"lost"|"moved"|"bits"|"error", pages it is off by).

    {"verdict": good|fake|short|bad|dead, "real": bytes or None, "gap": the last good and the first bad block}
    """
    off = [abs(d) for _, kind, ds in seen if kind == "moved" for d in ds if d]
    if off:
        real = math.gcd(*off) * PAGE
        return {"verdict": "fake", "how": "wraps", "real": real if real < blocks * block else None, "gap": None}
    good = sorted(b for b, kind, _ in seen if kind == "ok")
    wrong = sorted((b, kind) for b, kind, _ in seen if kind != "ok")
    if not wrong:
        return {"verdict": "good", "how": "", "real": None, "gap": None}
    if not good:
        return {"verdict": "dead", "how": "", "real": 0, "gap": None}
    past = [(b, kind) for b, kind in wrong if b > good[-1]]
    # Everything past one point is gone and next to nothing before it: that point is the end of the memory.
    if len(past) >= 3 and len(wrong) - len(past) <= len(past) // 8:
        lost = sum(kind == "lost" for _, kind in past)
        return {"verdict": "fake" if lost * 2 >= len(past) else "short", "how": "ends", "real": (good[-1] + 1) * block, "gap": (good[-1], past[0][0])}
    return {"verdict": "bad", "how": "", "real": None, "gap": None}


def _put(job, disk: Disk, marks: Marks, buf, blocks: list[int], block: int) -> dict[int, str]:
    wrong = {}
    for b in blocks:
        job.check()
        n = min(block, disk.size - b * block) // PAGE * PAGE
        view = memoryview(buf)[:n]
        view[:] = marks.make(b * block // PAGE, n)
        t = disk.clock()
        try:
            disk.write(view, b * block)
        except OSError as err:
            disk.failed(err)
            wrong[b] = "error"
        job.moved("write", b * block, n, disk.clock() - t)
    return wrong


def _get(job, disk: Disk, marks: Marks, buf, blocks: list[int], block: int, wrong: dict[int, str]) -> list[tuple[int, str, list[int]]]:
    seen = []
    for b in blocks:
        job.check()
        n = min(block, disk.size - b * block) // PAGE * PAGE
        view, kind, off = memoryview(buf)[:n], "ok", []
        t = disk.clock()
        try:
            disk.read(view, b * block)
            if not marks.right(view, b * block // PAGE, n):
                lost, moved, bits, off = marks.read(view, b * block // PAGE, n)
                kind = "moved" if moved else "lost" if lost >= bits else "bits"
        except OSError as err:
            disk.failed(err)
            kind = "error"
        job.moved("read", b * block, n, disk.clock() - t)
        if wrong.get(b) and kind != "moved":
            kind = "error"
        if kind != "ok":
            job.bad(b * block, b * block + n)
        seen.append((b, kind, off))
    return seen


def quick(job, disk: Disk, block: int = MIB) -> dict:
    """Is the card as big as it says? Writes over parts of the whole card."""
    blocks = disk.size // block
    if blocks < 4:
        raise Trouble("This drive is too small to test.", "small")
    marks, buf = Marks(), aligned(block)
    near, far = spread(blocks)
    size = (len(near) + len(far)) * block
    job.phase("write", "Writing marked blocks", size)
    wrong = _put(job, disk, marks, buf, near, block)
    speed = job.average("write")
    wrong.update(_put(job, disk, marks, buf, far, block))
    disk.forget()
    job.phase("read", "Reading them back", size)
    seen = _get(job, disk, marks, buf, near + far, block, wrong)
    out = judge(blocks, seen, block)
    # A card that ends: find where, with two more rounds of blocks between the last good one and the first bad one.
    gap = out["gap"]
    for turn in range(2):
        if not gap or gap[1] - gap[0] < 2:
            break
        step = max(1, (gap[1] - gap[0]) // 33)
        more = list(range(gap[0] + 1, gap[1], step))
        job.phase(f"edge{turn}", "Finding where the memory ends", 2 * len(more) * block)
        wrong = _put(job, disk, marks, buf, more, block)
        disk.forget()
        good = [b for b, kind, _ in _get(job, disk, marks, buf, more, block, wrong) if kind == "ok"]
        last = max(good, default=gap[0])
        gap = (last, next((b for b in more if b > last), gap[1]))
        out["real"] = (last + 1) * block
    # The first W are written without a gap, so a tiny card shows there with the exact size.
    kinds: dict[str, int] = {}
    for _, kind, _ in seen:
        kinds[kind] = kinds.get(kind, 0) + 1
    return {**out, "gap": None, "claims": disk.size, "samples": len(seen), "kinds": kinds, "write": speed, "read": job.average("read"), "tested": size}


# Every block -----------------------------------------------------------------------------

def _pieces(disk: Disk, at: int, size: int, piece: int = 65536):
    """Read a stretch that failed again in small pieces: (offset, size, worked)."""
    buf = aligned(piece)
    for off in range(at, at + size, piece):
        n = min(piece, at + size - off)
        try:
            disk.read(memoryview(buf)[:n], off)
            yield off, n, True
        except OSError as err:
            disk.failed(err)
            yield off, n, False


MOST_BAD = 400     # stretches that fail before a card is called dead and the rest is not waited for


def whole(job, disk: Disk, chunk: int = 4 * MIB, block: int = MIB) -> dict:
    """Every byte written and read back. The quick test runs first, so a fake is told within minutes."""
    first = quick(job, disk, block)
    if first["verdict"] in ("fake", "short", "dead"):
        return first
    marks, buf, end = Marks(), aligned(chunk), disk.size // PAGE * PAGE
    job.clear()
    job.phase("fill", "Writing every block", end)
    failed, given_up = [], False
    for at in range(0, end, chunk):
        job.check()
        n = min(chunk, end - at)
        view = memoryview(buf)[:n]
        view[:] = marks.make(at // PAGE, n)
        t = disk.clock()
        try:
            disk.write(view, at)
        except OSError as err:
            disk.failed(err)
            failed.append(at)
            job.bad(at, at + n)
        job.moved("write", at, n, disk.clock() - t)
        if len(failed) >= MOST_BAD:
            given_up = True
            break
    disk.forget()
    lost = moved = bits = unread = errors = 0
    off: list[int] = []
    if not given_up:
        job.phase("back", "Reading every block back", end)
        for at in range(0, end, chunk):
            job.check()
            n = min(chunk, end - at)
            view = memoryview(buf)[:n]
            t = disk.clock()
            try:
                disk.read(view, at)
                fine = marks.right(view, at // PAGE, n)
            except OSError as err:
                disk.failed(err)
                fine, errors = True, errors + 1
                for spot, size, worked in _pieces(disk, at, n):
                    if not worked:
                        unread += size
                        job.bad(spot, spot + size)
            job.moved("read", at, n, disk.clock() - t)
            if not fine:
                a, b, c, d = marks.read(view, at // PAGE, n)
                lost, moved, bits = lost + a, moved + b, bits + c
                off += [abs(x) for x in d[:8] if x]
                job.bad(at, at + n)
            if errors + len(job.areas) >= MOST_BAD * 4:
                given_up = True
                break
    bad = (lost + moved + bits) * PAGE + unread + len(failed) * chunk
    out = {"verdict": "bad" if bad else "good", "how": "", "real": None, "claims": disk.size, "bad_bytes": bad, "given_up": given_up,
           "write": job.average("write"), "read": job.average("read"), "slow": job.slow(), "tested": end, "kinds": {"lost": lost, "moved": moved, "bits": bits, "error": unread // PAGE}}
    if off and len(set(off)) <= 4:
        real = math.gcd(*off) * PAGE
        out.update(verdict="fake", how="wraps", real=real)
    return out


def look(job, disk: Disk, chunk: int = 4 * MIB) -> dict:
    """Reads the whole drive and changes nothing: what cannot be read, and where it is slow."""
    buf, end = aligned(chunk), disk.size // disk.block * disk.block
    job.phase("back", "Reading every block", end)
    unread = 0
    given_up = False
    for at in range(0, end, chunk):
        job.check()
        n = min(chunk, end - at)
        t = disk.clock()
        try:
            disk.read(memoryview(buf)[:n], at)
        except OSError as err:
            disk.failed(err)
            for spot, size, worked in _pieces(disk, at, n):
                if not worked:
                    unread += size
                    job.bad(spot, spot + size)
        job.moved("read", at, n, disk.clock() - t)
        if len(job.areas) >= MOST_BAD:
            given_up = True
            break
    return {"verdict": "bad" if unread else "good", "claims": disk.size, "bad_bytes": unread, "given_up": given_up, "read": job.average("read"), "slow": job.slow(), "tested": end}


# How fast ----------------------------------------------------------------------------------

def speed(job, disk: Disk, amount: int = 512 * MIB, chunk: int = 4 * MIB, seconds: float = 8.0) -> dict:
    """Steady writing and reading, then 4 KiB at random places in 256 MiB, which is what the A classes measure."""
    amount = min(amount, disk.size // 2) // chunk * chunk
    if amount < 4 * chunk:
        raise Trouble("This drive is too small to measure.", "small")
    marks, buf, out = Marks(), aligned(chunk), {}
    for way, says in (("write", "Writing steadily"), ("read", "Reading steadily")):
        job.phase(way, says, amount)
        turns = []
        for at in range(0, amount, chunk):
            job.check()
            if way == "write":
                memoryview(buf)[:] = marks.make(at // PAGE, chunk)
            t = disk.clock()
            try:
                disk.write(buf, at) if way == "write" else disk.read(buf, at)
            except OSError as err:
                disk.failed(err)
                raise Trouble("The drive failed while it was being measured. Test it for bad blocks.") from None
            took = max(1e-6, disk.clock() - t)
            turns.append(took)
            job.moved(way, at, chunk, took)
        if way == "write":
            t = disk.clock()
            disk.forget()
            turns[-1] += disk.clock() - t
        out[way] = amount / sum(turns)
        # What it holds even at its worst: the slowest stretch of 32 MiB, which is what a V class promises.
        span = max(1, 32 * MIB // chunk)
        out[f"{way}_worst"] = min(span * chunk / sum(turns[i:i + span]) for i in range(0, max(1, len(turns) - span + 1)))
    area, small, rng = min(256 * MIB, amount) // PAGE, aligned(PAGE), random.Random(marks.run)
    for way, says in (("random_read", "Reading at random"), ("random_write", "Writing at random")):
        job.phase(way, says, int(seconds * 100))
        start, count = disk.clock(), 0
        while (gone := disk.clock() - start) < seconds:
            if count % 16 == 0:
                job.check()
                job.step(int(gone * 100))
            page = rng.randrange(area)
            if way == "random_write":
                small[:] = bytes(marks.make(page, PAGE))
            try:
                disk.write(small, page * PAGE) if way == "random_write" else disk.read(small, page * PAGE)
            except OSError as err:
                disk.failed(err)
                raise Trouble("The drive failed while it was being measured. Test it for bad blocks.") from None
            count += 1
        disk.sync()
        out[way] = count / max(1e-6, disk.clock() - start)
    return {"verdict": "measured", "claims": disk.size, **out}


# Wiping -------------------------------------------------------------------------------------

def blank(job, disk: Disk, spots: list[tuple[int, int]], chunk: int = 4 * MIB) -> None:
    """Zeros over these stretches."""
    zero = aligned(chunk)
    spots = [(at, min(size, disk.size - at) // disk.block * disk.block) for at, size in spots if 0 <= at < disk.size]
    job.phase("wipe", "Erasing", sum(size for _, size in spots))
    for start, size in spots:
        for at in range(start, start + size, chunk):
            job.check()
            n = min(chunk, start + size - at)
            t = disk.clock()
            try:
                disk.write(memoryview(zero)[:n], at)
            except OSError as err:
                disk.failed(err)
                raise Trouble("Part of the drive cannot be written, so it is not erased. Test it: it may be worn out.") from None
            job.moved("write", at, n, disk.clock() - t)
    disk.forget()


def wipe(job, disk: Disk, chunk: int = 4 * MIB) -> dict:
    """Zeros over all of it, then every byte read back."""
    end = disk.size // disk.block * disk.block
    blank(job, disk, [(0, end)], chunk)
    buf, zero, wrong = aligned(chunk), bytearray(chunk), 0   # a bytearray compares with memory in one go
    job.phase("back", "Reading it back", end)
    for at in range(0, end, chunk):
        job.check()
        n = min(chunk, end - at)
        view = memoryview(buf)[:n]
        t = disk.clock()
        try:
            disk.read(view, at)
            fine = (zero if n == chunk else bytearray(n)) == view
        except OSError as err:
            disk.failed(err)
            fine = False
        job.moved("read", at, n, disk.clock() - t)
        if not fine:
            wrong += n
            job.bad(at, at + n)
    return {"verdict": "bad" if wrong else "erased", "claims": disk.size, "bad_bytes": wrong, "write": job.average("write"), "read": job.average("read")}


def ends(size: int, starts: list[int]) -> list[tuple[int, int]]:
    """What a quick erase covers: the tables at both ends and the beginning of every partition."""
    lead = min(16 * MIB, size)
    out = [(0, lead)]
    out += [(at // PAGE * PAGE, MIB) for at in sorted(set(starts)) if lead <= at < size]
    if size > 2 * lead:
        out.append(((size - 2 * MIB) // PAGE * PAGE, 2 * MIB))
    return out
