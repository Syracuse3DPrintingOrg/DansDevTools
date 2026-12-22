"""Which drives may be touched, decided here and nowhere else, from what the kernel says at that moment.

A drive is only ever opened by take(), which answers these before it hands over
the open descriptor, and asks every one of them of that descriptor, not of a name:

1. Is it a whole disk on USB? Its place in sysfs says so. The device's own card
   slot, its built-in storage and anything made of other disks never pass.
2. Does the system run from it, or has anything on it mounted, in any mount
   namespace? Opening with O_EXCL makes the kernel refuse both as well.
3. Is it the very drive the person chose? The kernel gives every disk a new
   sequence number each time one appears or a card is changed in a reader. That
   number, the size, the serial number and the model all have to be the same.

While the descriptor is held nothing can mount the drive, and its name cannot
pass to another one. The unit adds a fourth: it may open SCSI disks only, so
the card slot is shut off whatever this file thinks (deploy/usb-helper.service).
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import json
import os
import re
import stat
import struct
import threading
import time
from pathlib import Path

from .engine import PAGE, Disk, aligned

NAME = re.compile(r"^sd[a-z]{1,2}$")
PART = re.compile(r"^sd[a-z]{1,2}[0-9]{1,3}$")
USB = re.compile(r"/usb[0-9]{1,3}/")
SD_MAJORS = {8, *range(65, 72), *range(128, 136)}
GETSIZE, GETRO, REREAD, GETSEQ, FLUSH = 0x80081272, 0x125E, 0x125F, 0x80081280, 0x1261
MEDIA = Path("/run/ddt-usb/media")
ROOTS = ("/", "/boot", "/boot/firmware", "/boot/efi", "/usr", "/var", "/home", "/etc", "/opt", "/srv")


class Refused(ValueError):
    """Said to the person as it is."""


def _text(path: Path, most: int = 200) -> str:
    try:
        with open(path, "rb") as f:
            raw = f.read(most)
    except OSError:
        return ""
    return "".join(c for c in raw.decode("utf-8", "replace") if c.isprintable() and c != "\ufffd").strip()[:80]


def _int(path: Path, default: int = 0) -> int:
    text = _text(path, 24)
    return int(text) if text.isascii() and text.isdecimal() else default


class Held:
    """A drive that passed, open. Everything done to it goes through this one descriptor until close()."""

    def __init__(self, fd: int, info: dict, alive) -> None:
        self.fd, self.info = fd, info
        flags = fcntl.fcntl(fd, fcntl.F_GETFL)
        self.disk = Disk(fd, info["size"], alive, bool(flags & os.O_DIRECT), info["sector"])

    def peek(self, at: int, size: int) -> bytes:
        """Bytes from anywhere, whatever the alignment."""
        if at < 0 or at >= self.disk.size or size <= 0:
            return b""
        size = min(size, self.disk.size - at)
        start = at // PAGE * PAGE
        end = min(-(-(at + size) // PAGE) * PAGE, self.disk.size)
        buf = aligned(end - start)
        self.disk.read(buf, start)
        return bytes(memoryview(buf)[at - start:at - start + size])

    @contextlib.contextmanager
    def small(self):
        """For a few small writes at odd places: through the kernel's memory, then out to the drive and out of memory."""
        flags = fcntl.fcntl(self.fd, fcntl.F_GETFL)
        if self.disk.direct:
            fcntl.fcntl(self.fd, fcntl.F_SETFL, flags & ~os.O_DIRECT)
        self.disk.direct, was = False, self.disk.direct
        try:
            yield lambda at, data: self.disk.write(data, at)
            self.disk.forget()
            self.flush()
        finally:
            if was:
                fcntl.fcntl(self.fd, fcntl.F_SETFL, flags)
            self.disk.direct = was

    def flush(self) -> None:
        with contextlib.suppress(OSError):
            fcntl.ioctl(self.fd, FLUSH, 0)

    def reread(self) -> None:
        """Have the kernel read the new partition table."""
        for _ in range(10):
            try:
                fcntl.ioctl(self.fd, REREAD, 0)
                return
            except OSError as err:
                if err.errno != errno.EBUSY:
                    return
                time.sleep(0.2)

    def close(self) -> None:
        if self.fd >= 0:
            fd, self.fd = self.fd, -1
            os.close(fd)


class Drives:
    """The USB drives of this device."""

    def __init__(self, sys_root: Path = Path("/sys"), proc: Path = Path("/proc"), dev: Path = Path("/dev"), etc: Path = Path("/etc/ddt"), media: Path = MEDIA) -> None:
        self.sys, self.proc, self.dev, self.etc, self.media = sys_root, proc, dev, etc, media
        self._mounts: tuple[float, list] = (0.0, [])
        self.lock = threading.Lock()

    # Mounts ---------------------------------------------------------------------------------

    def _disks_of(self, node: Path, deep: int = 0) -> set[str]:
        """The whole disks behind a block device: a partition's disk, and all of those under a mapped or striped one."""
        try:
            real = node.resolve(strict=True)
        except OSError:
            return set()
        if (real / "partition").exists():
            real = real.parent
        under = []
        with contextlib.suppress(OSError):
            under = list((real / "slaves").iterdir())
        backing = _text(real / "loop/backing_file", 4096)
        out = set()
        if deep < 6:
            for x in under:
                out |= self._disks_of(self.sys / "class/block" / x.name, deep + 1)
            if backing:
                with contextlib.suppress(OSError):
                    st = os.stat(backing).st_dev
                    out |= self._disks_of(self.sys / "dev/block" / f"{os.major(st)}:{os.minor(st)}", deep + 1)
        return out or {real.name}

    def mounts(self, fresh: bool = False) -> list[tuple[str, str, int]]:
        """(disk, where, a process that sees it) for every mount of a block device, in every mount namespace."""
        then, rows = self._mounts
        if not fresh and time.monotonic() - then < 2:
            return rows
        out, seen = {}, set()
        pids = sorted((int(p) for p in os.listdir(self.proc) if p.isdecimal()))
        for pid in pids:
            try:
                space = os.readlink(self.proc / str(pid) / "ns/mnt")
            except OSError:
                continue
            if space in seen:
                continue
            seen.add(space)
            try:
                lines = (self.proc / str(pid) / "mountinfo").read_text(errors="replace").splitlines()
            except OSError:
                continue
            for line in lines:
                left, _, right = line.partition(" - ")
                a, b = left.split(" "), right.split(" ")
                if len(a) < 5 or len(b) < 2:
                    continue
                where = a[4].replace("\\040", " ")
                nodes = [self.sys / "dev/block" / a[2]]
                # Some file systems show a number of their own: then the name of the device is what there is.
                if a[2].startswith("0:") and b[1].startswith("/dev/"):
                    with contextlib.suppress(OSError):
                        st = os.stat(b[1])
                        if stat.S_ISBLK(st.st_mode):
                            nodes = [self.sys / "dev/block" / f"{os.major(st.st_rdev)}:{os.minor(st.st_rdev)}"]
                for node in nodes:
                    if node.exists():
                        for disk in self._disks_of(node):
                            out.setdefault((disk, where), pid)
        rows = [(disk, where, pid) for (disk, where), pid in out.items()]
        self._mounts = (time.monotonic(), rows)
        return rows

    def system(self, fresh: bool = False) -> set[str] | None:
        """The disks this device runs from. None when that cannot be told, and then nothing at all is written."""
        rows = self.mounts(fresh)
        out = {disk for disk, where, _ in rows if where in ROOTS or where.startswith("/boot/")}
        root = {disk for disk, where, _ in rows if where == "/"}
        with contextlib.suppress(OSError):
            for line in (self.proc / "swaps").read_text().splitlines()[1:]:
                name = line.split()[0]
                with contextlib.suppress(OSError):
                    st = os.stat(name)
                    number = st.st_rdev if stat.S_ISBLK(st.st_mode) else st.st_dev
                    out |= self._disks_of(self.sys / "dev/block" / f"{os.major(number)}:{os.minor(number)}")
        # The kernel's own command line names the root even when an overlay hides it.
        with contextlib.suppress(OSError):
            m = re.search(r"\broot=(\S+)", (self.proc / "cmdline").read_text())
            if m:
                found = self._named(m[1])
                out |= found
                root |= found
        return out if root else None

    def _named(self, root: str) -> set[str]:
        if root.startswith("/dev/"):
            node = self.sys / "class/block" / os.path.basename(os.path.realpath(root))
            return self._disks_of(node) if node.exists() else set()
        key, _, value = root.partition("=")
        if key.upper() == "PARTUUID":
            for at in (self.sys / "class/block").iterdir():
                with contextlib.suppress(OSError):
                    if f"PARTUUID={value}".lower() in (at / "uevent").read_text().lower().splitlines():
                        return self._disks_of(at)
        link = Path("/dev/disk") / f"by-{key.lower()}" / value
        if key.upper() in ("UUID", "LABEL", "PARTLABEL") and link.exists():
            return self._disks_of(self.sys / "class/block" / link.resolve().name)
        return set()

    def user_of(self, pid: int) -> str:
        """Who has it mounted, in words."""
        try:
            m = re.search(r"/ddt-([a-z0-9][a-z0-9-]{0,40})\.service", (self.proc / str(pid) / "cgroup").read_text())
        except OSError:
            m = None
        if not m:
            return "the device itself"
        name = m[1]
        if name.startswith("launcher"):
            return "Files on the home screen"
        try:
            return str(json.loads((self.etc / f"{name.removesuffix('-helper')}.json").read_text()).get("title") or name)[:60]
        except (OSError, ValueError, AttributeError):
            return name

    # What there is ------------------------------------------------------------------------------

    def fits(self, real: str, name: str) -> bool:
        """A whole SCSI disk that hangs on USB."""
        return bool(NAME.match(name) and USB.search(real))

    @staticmethod
    def part(name: str, number: int | str) -> str:
        return f"{name}{number}"

    def info(self, name: str) -> dict | None:
        """What sysfs says about a drive, or None when it is not one of ours."""
        at = self.sys / "block" / name
        real = os.path.realpath(at)
        if not at.exists() or not self.fits(real, name):
            return None
        out = {"name": name, "seq": _int(at / "diskseq"), "size": _int(at / "size") * 512, "sector": _int(at / "queue/logical_block_size", 512) or 512,
               "locked": _int(at / "ro") == 1, "removable": _int(at / "removable") == 1, "spins": _int(at / "queue/rotational") == 1,
               "maker": _text(at / "device/vendor"), "model": _text(at / "device/model"), "serial": "", "path": "", "speed": 0, "product": ""}
        node = Path(real).parent
        while len(node.parts) > 3:
            if (node / "idVendor").exists():
                out.update(serial=_text(node / "serial"), path=node.name, speed=_int(node / "speed"), product=" ".join(x for x in (_text(node / "manufacturer"), _text(node / "product")) if x)[:80])
                break
            node = node.parent
        out["unit"] = Path(real).parents[1].name        # the slot, in a reader with several: 0:0:0:1 is the second
        out["parts"] = [{"name": p.name, "number": _int(p / "partition"), "start": _int(p / "start") * 512, "size": _int(p / "size") * 512}
                        for p in sorted(at.glob(self.part(name, "") + "[0-9]*"), key=lambda p: _int(p / "partition")) if PART.match(p.name)][:64]
        return out

    def list(self) -> list[dict]:
        out = []
        try:
            names = sorted(n for n in os.listdir(self.sys / "block") if NAME.match(n))
        except OSError:
            return []
        if not names:
            return []
        system = self.system()
        for name in names:
            info = self.info(name)
            if not info:
                continue
            # When the system's own disk cannot be told, all are shown and take() refuses each with that reason.
            info["system"] = name in (system or ())
            info["used"] = "" if info["system"] else self.used(name)
            out.append(info)
        return out

    def used(self, name: str, fresh: bool = False) -> str:
        """Who has something on this drive mounted, other than this tool."""
        for disk, where, pid in self.mounts(fresh):
            if disk == name and not where.startswith(str(self.media) + "/"):
                return self.user_of(pid)
        return ""

    # Taking one ------------------------------------------------------------------------------------

    @staticmethod
    def same(chosen: dict, info: dict) -> bool:
        return bool(info["seq"]) and all(chosen.get(k) == info[k] for k in ("name", "seq", "size", "serial", "model"))

    def find(self, chosen) -> dict:
        """The drive that was chosen, if it is still that one. Opens nothing."""
        name = chosen.get("name") if isinstance(chosen, dict) else None
        if not isinstance(name, str) or not NAME.match(name):
            raise Refused("Choose a drive first.")
        info = self.info(name)
        if not info or not self.same(chosen, info):
            raise Refused("That is not the drive that was chosen any more. It was taken out or changed: choose again.")
        if not info["size"]:
            raise Refused("There is no card in that reader.")
        return info

    def take(self, chosen, write: bool) -> Held:
        """Open the chosen drive, or say why not. See the top of this file."""
        info = self.find(chosen)
        self.clear(info, fresh=True)
        if write and info["locked"]:
            raise Refused("This drive is locked against writing. A card or its adapter has a small lock switch on the side: slide it, and put the card back in.")
        try:
            fd = os.open(self.dev / info["name"], (os.O_RDWR if write else os.O_RDONLY) | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC | self.how())
        except OSError as err:
            raise Refused(self._words(err)) from None
        try:
            self._claim(fd, info, write)
            self.clear(info, fresh=True)       # once more, now that nothing new can be mounted from it
        except BaseException:
            os.close(fd)
            raise
        number = self.facts(fd)["number"]
        return Held(fd, info, lambda: (self.sys / "dev/block" / number).exists())

    how = staticmethod(lambda: os.O_DIRECT)

    @staticmethod
    def facts(fd: int) -> dict:
        """What the kernel says of an open descriptor. Empty when it is not a disk."""
        st = os.fstat(fd)
        if not stat.S_ISBLK(st.st_mode):
            return {}
        try:
            return {"major": os.major(st.st_rdev), "number": f"{os.major(st.st_rdev)}:{os.minor(st.st_rdev)}", "seq": struct.unpack("Q", fcntl.ioctl(fd, GETSEQ, bytes(8)))[0],
                    "size": struct.unpack("Q", fcntl.ioctl(fd, GETSIZE, bytes(8)))[0], "locked": bool(struct.unpack("i", fcntl.ioctl(fd, GETRO, bytes(4)))[0])}
        except OSError:
            raise Refused("This drive does not answer as a drive should. Take it out and put it back in.") from None

    def clear(self, info: dict, fresh: bool = False) -> None:
        system = self.system(fresh)
        if system is None:
            raise Refused("This device cannot tell which disk it runs from, so nothing is written to any.")
        if info["name"] in system:
            raise Refused("This device runs from that disk. It is never written to.")
        who = self.used(info["name"])
        if who:
            raise Refused(f"{who[0].upper()}{who[1:]} has this drive open. Take it out and put it back in, and use it here first.")

    def _claim(self, fd: int, info: dict, write: bool) -> None:
        """Everything again, of the descriptor itself."""
        if self.prove(fd, info)["locked"] and write:
            raise Refused("This drive is locked against writing.")
        try:
            # What asks systemd's udev to leave a disk alone while it is being worked on.
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Refused("Another program is working on this drive. Wait until it is done.") from None

    def prove(self, fd: int, info: dict) -> dict:
        """That an open descriptor is a USB disk, and the one `info` is about."""
        got = self.facts(fd)
        real = os.path.realpath(self.sys / "dev/block" / got["number"]) if got else ""
        if not got or not self.major_fits(got["major"]) or not self.fits(real, os.path.basename(real)) or real != os.path.realpath(self.sys / "block" / info["name"]):
            raise Refused("That is not a USB drive.")
        if got["seq"] != info["seq"] or got["size"] != info["size"]:
            raise Refused("The drive was changed just now. Choose it again.")
        return got

    @staticmethod
    def major_fits(major: int) -> bool:
        return major in SD_MAJORS

    @staticmethod
    def _words(err: OSError) -> str:
        if err.errno == errno.EBUSY:
            return "Something on this device has the drive open. Take it out and put it back in, and use it here first."
        if err.errno in (errno.ENOMEDIUM, errno.ENXIO, errno.ENODEV, errno.ENOENT):
            return "There is no card in that reader, or it was just taken out."
        if err.errno in (errno.EROFS, errno.EACCES):
            return "This drive is locked against writing. A card or its adapter has a small lock switch on the side: slide it, and put the card back in."
        return "The drive could not be opened. Take it out and put it back in."
