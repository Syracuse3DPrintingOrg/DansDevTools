"""Made-up drives that behave like good, fake, worn and pulled ones, for the demo and the tests.

They take the place of guard.Drives and of what is behind it, so the engine, the
images and the helper's commands that run on them are the real ones. A drive of
32 GB takes no memory to speak of: the marked data of a test is remembered as
"test 7 wrote here from page 512 on", not as bytes. Time goes by faster by
`lapse`, while the speeds the engine measures are those of the drive it plays.
"""

from __future__ import annotations

import bisect
import contextlib
import errno
import os
import shutil
import threading
import time
from pathlib import Path

from .root import guard, media
from .root.engine import MAGIC, MIB, ONES, PAGE, STAMP, Disk, Marks
from .root.guard import Refused

GB = 1_000_000_000


class Store:
    """What is written where: stretches of zeros, of marked data, and of bytes."""

    def __init__(self) -> None:
        self.starts: list[int] = []
        self.rows: list[tuple[int, object]] = []        # (end, what): None for zeros, (run, page offset) or bytes
        self.marks: dict[bytes, Marks] = {}
        self.lock = threading.Lock()

    def write(self, view, at: int) -> None:
        size, what = len(view), bytes(view)
        magic, run, page, check = STAMP.unpack_from(view)
        if magic == MAGIC and page ^ ONES == check:
            if run not in self.marks:
                self.marks[run] = Marks(run)
            what = (run, page - at // PAGE)
        elif not any(view[:PAGE]) and what == bytes(size):
            what = None
        with self.lock:
            self._cut(at, at + size)
            i = bisect.bisect(self.starts, at)
            if i and not isinstance(what, bytes) and self.rows[i - 1] == (at, what):
                self.rows[i - 1] = (at + size, what)
            else:
                self.starts.insert(i, at)
                self.rows.insert(i, (at + size, what))

    def _cut(self, a: int, b: int) -> None:
        """Take [a, b) out of what is stored."""
        i = max(0, bisect.bisect(self.starts, a) - 1)
        while i < len(self.starts) and self.starts[i] < b:
            s, (e, what) = self.starts[i], self.rows[i]
            if e <= a:
                i += 1
                continue
            del self.starts[i], self.rows[i]
            for x, y in ((s, a), (b, e)):
                if x < y:
                    self.starts.insert(i, x)
                    self.rows.insert(i, (y, what[x - s:y - s] if isinstance(what, bytes) else what))
                    i += 1

    def read(self, view, at: int) -> None:
        a, b = at, at + len(view)
        view[:] = bytes(len(view))
        with self.lock:
            i = max(0, bisect.bisect(self.starts, a) - 1)
            while i < len(self.starts) and self.starts[i] < b:
                s, (e, what) = self.starts[i], self.rows[i]
                x, y = max(s, a), min(e, b)
                if x < y and what is not None:
                    if isinstance(what, bytes):
                        view[x - a:y - a] = what[x - s:y - s]
                    else:
                        run, off = what
                        first, last = x // PAGE, -(-y // PAGE)
                        data = self.marks[run].make(first + off, (last - first) * PAGE)
                        view[x - a:y - a] = memoryview(data)[x - first * PAGE:y - first * PAGE]
                i += 1


class Virtual(Disk):
    """A drive of any size and any character."""

    def __init__(self, size: int, real: int | None = None, how: str = "", bad: tuple = (), slow: tuple = (), write_speed: float = 20e6, read_speed: float = 42e6,
                 seek: float = 0.0008, small: float = 0.0012, lapse: float = 0.0, locked: bool = False) -> None:
        super().__init__(-1, size)
        self.real, self.how, self.spots, self.slow_at = real or size, how, bad, slow
        self.rates, self.seek, self.small, self.lapse, self.locked = (write_speed, read_speed), seek, small, lapse, locked
        self.store, self.now, self.last, self.owed = Store(), time.monotonic(), 0, 0.0
        self.here = True

    def clock(self) -> float:
        return self.now

    def _spend(self, at: int, size: int, way: int) -> None:
        rate = self.rates[way]
        for a, b, share in self.slow_at:
            if a <= at < b:
                rate *= share
        # Flash gives a little and takes a little, differently in every stretch.
        rate *= 0.94 + 0.12 * ((at // (self.size // 97 + 1)) * 2654435761 % 97) / 97
        took = size / rate + (0 if at == self.last else self.seek + (self.small if way == 0 and size <= PAGE else 0))
        self.last = at + size
        self.now += took
        if self.lapse:
            self.owed += took / self.lapse
            if self.owed > 0.01:
                time.sleep(self.owed)
                self.owed = 0.0

    def _ready(self, at: int, size: int) -> None:
        if not self.here:
            raise OSError(errno.ENODEV, "pulled out")
        for a, b in self.spots:
            if at < b and at + size > a:
                self.now += 0.5
                raise OSError(errno.EIO, "bad spot")

    def read(self, buf, at: int) -> None:
        view = memoryview(buf)
        self._ready(at, len(view))
        self._spend(at, len(view), 1)
        for off, spot, n in self._where(at, len(view)):
            if spot is None:
                view[off:off + n] = bytes(n)
            else:
                self.store.read(view[off:off + n], spot)

    def _where(self, at: int, size: int):
        """(offset, where it really is, how much) for each stretch. None for what the drive only claims to have."""
        off = 0
        while off < size:
            spot = at + off
            if spot >= self.real and self.how != "wraps":
                yield off, None, size - off
                return
            spot %= self.real
            n = min(size - off, self.real - spot)
            yield off, spot, n
            off += n

    def write(self, buf, at: int) -> None:
        view = memoryview(buf)
        if self.locked:
            raise OSError(errno.EROFS, "locked")
        self._ready(at, len(view))
        self._spend(at, len(view), 0)
        for off, spot, n in self._where(at, len(view)):
            if spot is not None:
                self.store.write(view[off:off + n], spot)

    def sync(self) -> None:
        if not self.here:
            raise OSError(errno.ENODEV, "pulled out")

    def forget(self) -> None:
        self.sync()

    def alive(self) -> bool:        # type: ignore[override]
        return self.here


class Held:
    """What guard.Held is for a real drive."""

    fd = -1

    def __init__(self, disk: Virtual, info: dict, done) -> None:
        self.disk, self.info, self._done = disk, info, done

    def peek(self, at: int, size: int) -> bytes:
        return peek(self.disk, at, size)

    @contextlib.contextmanager
    def small(self):
        def put(at: int, data: bytes) -> None:
            start, end = at // PAGE * PAGE, -(-(at + len(data)) // PAGE) * PAGE
            whole = bytearray(self.peek(start, end - start))
            whole[at - start:at - start + len(data)] = data
            self.disk.write(whole, start)
        yield put

    def reread(self) -> None:
        pass

    def close(self) -> None:
        self._done()


def peek(disk: Virtual, at: int, size: int) -> bytes:
    if at >= disk.size or size <= 0:
        return b""
    size = min(size, disk.size - at)
    start, end = at // PAGE * PAGE, min(-(-(at + size) // PAGE) * PAGE, disk.size // PAGE * PAGE)
    out = bytearray(max(0, end - start))
    lapse, disk.lapse = disk.lapse, 0
    try:
        if out:
            disk.read(out, start)
    finally:
        disk.lapse = lapse
    return bytes(out[at - start:at - start + size]).ljust(size, b"\0")


class Kernel:
    def __init__(self) -> None:
        self.lines: list[dict] = []

    def say(self, text: str, ago: float = 0.0) -> None:
        self.lines.append({"n": len(self.lines) + 1, "t": time.time() - ago, "text": text})

    def after(self, n: int) -> list[dict]:
        return [x for x in self.lines if x["n"] > n][-300:]


class Machine:
    """What helper.Machine is for the real device."""

    def __init__(self, home: Path) -> None:
        self.home, self.images, self.files = home, home / "images", home / "files"
        for folder in (self.images, self.files):
            folder.mkdir(parents=True, exist_ok=True)
        self.user, self.kernel, self.on = None, Kernel(), True
        self.drives: dict[str, dict] = {}
        self.count = 100
        self.tune: dict[str, dict] = {}
        self.taken: set[str] = set()
        self.smart: dict[str, dict] = {}
        self.lock = threading.RLock()

    def writes(self) -> bool:
        return self.on

    def plug(self, name: str, disk: Virtual, maker: str = "", model: str = "", serial: str = "", path: str = "1-1.2", files: Path | None = None, **more) -> dict:
        self.count += 1
        info = {"name": name, "seq": self.count, "size": disk.size, "sector": 512, "locked": disk.locked, "removable": True, "spins": False, "maker": maker, "model": model,
                "serial": serial, "path": path, "speed": 480, "product": f"{maker} {model}".strip(), "unit": "0:0:0:0", "system": False, "used": "", **more}
        with self.lock:
            self.drives[name] = {"info": info, "disk": disk, "files": files}
        return info

    def pull(self, name: str) -> None:
        with self.lock:
            row = self.drives.pop(name, None)
        if row:
            row["disk"].here = False

    def _info(self, name: str) -> dict:
        row = self.drives[name]
        parts = media.table(lambda at, size: peek(row["disk"], at, size), row["info"]["size"])[1] if row["info"]["size"] and row["disk"].here else []
        return {**row["info"], "parts": [{"name": f"{name}{p['number']}", "number": p["number"], "start": p["start"], "size": p["size"]} for p in parts]}

    def list(self) -> list[dict]:
        return [self._info(n) for n in sorted(self.drives)]

    def find(self, chosen) -> dict:
        name = chosen.get("name") if isinstance(chosen, dict) else None
        if name not in self.drives or not guard.Drives.same(chosen, self.drives[name]["info"]):
            raise Refused("That is not the drive that was chosen any more. It was taken out or changed: choose again.")
        return self._info(name)

    def take(self, chosen, write: bool) -> Held:
        info = self.find(chosen)
        if info["system"]:
            raise Refused("This device runs from that disk. It is never written to.")
        if info["used"]:
            raise Refused(f"{info['used']} has this drive open. Take it out and put it back in, and use it here first.")
        if info["name"] in self.taken:
            raise Refused("Something on this device has the drive open.")
        if write and info["locked"]:
            raise Refused("This drive is locked against writing. A card or its adapter has a small lock switch on the side: slide it, and put the card back in.")
        self.taken.add(info["name"])
        return Held(self.drives[info["name"]]["disk"], info, lambda: self.taken.discard(info["name"]))

    def contents(self, info: dict) -> dict:
        disk = self.drives[info["name"]]["disk"]
        return media.look(lambda at, size: peek(disk, at, size), info["size"])

    def folder(self, chosen, number: int, write: bool = False) -> Path:
        info = self.find(chosen)
        part = next((p for p in self.contents(info)["parts"] if p["number"] == number), None)
        if not part or part["fs"] not in media.OPENS:
            raise Refused("What is on this drive cannot be opened.")
        at = self.drives[info["name"]]["files"] or self.home / "drives" / info["name"]
        at.mkdir(parents=True, exist_ok=True)
        return at

    def quiet(self, at: Path) -> None:
        pass

    def leave(self, name: str) -> None:
        pass

    def eject(self, chosen) -> None:
        self.pull(self.find(chosen)["name"])

    def health(self, chosen) -> dict:
        return self.smart.get(self.find(chosen)["name"], {"smartctl": {"messages": [{"string": "/dev/sda: Unknown USB bridge", "severity": "error"}]}})

    def format(self, held: Held, fs: str, label: str) -> None:
        start = 4 * MIB
        table, size = media.new_table(held.info["size"], {"fat32": 0x0C, "exfat": 0x07, "ext4": 0x83}[fs], start)
        with held.small() as put:
            put(0, table)
            put(start, boot_sector(fs, size, label))
        at = self.home / "drives" / held.info["name"]
        shutil.rmtree(at, ignore_errors=True)
        self.drives[held.info["name"]]["files"] = at


def boot_sector(fs: str, size: int, label: str = "") -> bytes:
    """Enough of a new file system to be recognised as one."""
    import struct
    b = bytearray(4096)
    if fs == "exfat":
        b[:11] = b"\xeb\x76\x90EXFAT   "
        struct.pack_into("<III", b, 88, 8, 100, 2)
        b[108:110] = bytes([9, 0])
        name = label.encode("utf-16-le")[:22]
        row = bytes([0x83, len(name) // 2]) + name
        return bytes(b[:510] + b"\x55\xaa" + bytes(4096 - 512) + row.ljust(4096, b"\0"))
    if fs == "ext4":
        struct.pack_into("<HI", b, 0x438, 0xEF53, 0)
        struct.pack_into("<II", b, 0x45C, 4, 0x2C2)
        b[0x478:0x488] = label.encode()[:16].ljust(16, b"\0")
        return bytes(b)
    total = size // 512
    per = 64
    fat = (total // per * 4) // 512 + 1
    struct.pack_into("<3s8sHBHBHHBHHHII", b, 0, b"\xeb\x58\x90", b"mkfs.fat", 512, per, 32, 2, 0, 0, 0xF8, 0, 63, 255, 0, min(total, 0xFFFFFFFF))
    struct.pack_into("<IHHIHH", b, 36, fat, 0, 0, 2, 0, 6)
    b[66], b[71:82], b[82:90] = 0x29, label.upper().encode()[:11].ljust(11) or b"NO NAME    ", b"FAT32   "
    b[510:512] = b"\x55\xaa"
    return bytes(b)


def fat_image(files: dict[str, bytes], size: int, label: str) -> bytes:
    """A small FAT16 or FAT32 partition with these files in its first folder, written by fat.py itself."""
    import struct

    from .root.fat import Fat
    out = bytearray(size)
    per = 1
    big = size // 512 // per >= 68000        # sizes near the border between the two kinds are not made here
    reserved, roots = (32, 0) if big else (4, 512)
    clusters = size // 512 // per
    length = clusters * (4 if big else 2) // 512 + 1
    struct.pack_into("<3s8sHBHBHHBHHHII", out, 0, b"\xeb\x58\x90", b"mkfs.fat", 512, per, reserved, 2, roots, size // 512 if size // 512 < 65536 else 0, 0xF8, 0 if big else length, 63, 255, 0, size // 512 if size // 512 >= 65536 else 0)
    name = label.encode()[:11].ljust(11)
    fats = [reserved * 512 + i * length * 512 for i in range(2)]
    if big:
        struct.pack_into("<IHHIHH", out, 36, length, 0, 0, 2, 1, 6)
        out[66], out[71:82], out[82:90] = 0x29, name, b"FAT32   "
        out[512:516], out[996:1000] = b"RRaA", b"rrAa"
        for at in fats:
            struct.pack_into("<III", out, at, 0x0FFFFFF8, 0x0FFFFFFF, 0x0FFFFFFF)
    else:
        out[38], out[43:54], out[54:62] = 0x29, name, b"FAT16   "
        for at in fats:
            struct.pack_into("<HH", out, at, 0xFFF8, 0xFFFF)
    out[510:512] = b"\x55\xaa"
    root = fats[1] + length * 512
    out[root:root + 32] = name + b"\x08" + bytes(20)

    def put(at: int, data: bytes) -> None:
        out[at:at + len(data)] = data
    f = Fat(lambda at, n: bytes(out[at:at + n]), put, 0, size)
    for n, data in files.items():
        f.write(n, data)
    return bytes(out)


def pi_image(day: str = "2026-12-22", boot: int = 34 * MIB, root: int = 24 * MIB) -> bytes:
    """An image laid out as Raspberry Pi OS is: a FAT boot partition with cmdline.txt, and an ext4 one."""
    import struct
    start = 4 * MIB
    table = bytearray(start)
    for i, (kind, at, size) in enumerate(((0x0C, start, boot), (0x83, start + boot, root))):
        struct.pack_into("<B3xB3xII", table, 446 + i * 16, 0, kind, at // 512, size // 512)
    table[510:512] = b"\x55\xaa"
    first = fat_image({"cmdline.txt": b"console=serial0,115200 console=tty1 root=PARTUUID=0a1b2c3d-02 rootfstype=ext4 fsck.repair=yes rootwait\n", "config.txt": b"dtparam=audio=on\n",
                       "issue.txt": f"Raspberry Pi reference {day}\nGenerated using pi-gen\n".encode()}, boot, "bootfs")
    # Not random all through: an image packs well, and so does this one.
    body = bytearray(root)
    body[:4096] = boot_sector("ext4", root, "rootfs")
    for at in range(MIB, root, 2 * MIB):
        body[at:at + 65536] = os.urandom(65536)
    return bytes(table) + first + bytes(body)
