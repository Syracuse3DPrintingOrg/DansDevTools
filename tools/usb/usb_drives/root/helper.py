"""USB and Drives' root helper: the only program here that opens a drive.

It listens on a Unix socket only the tool's user can open, takes one JSON object
per connection and answers with one. Every command is in COMMANDS below. A drive
is named by what the kernel said about it (guard.py), never by a path, and every
command decides again for itself whether that drive may be touched.

    look      the USB drives, what is on them, the work going on, what the kernel said about USB
    job, stop one piece of work: how far it is; end it
    start     quick, full, check, speed, erase, write, backup, clone; put, which copies files onto a drive
    room      how big a backup of a drive would be, and what the place for it has free
    image     what an image file is, before it is written
    dir, open the files on a drive, mounted read only; one of them, as an open file
    leave     stop looking inside a drive
    eject     let go of a drive so it can be pulled
    health    what a disk says about its own state (SMART)

What writes to a drive also needs the writes switch, which is read here as well
as in the page. Standard library only: it runs on the system's Python as root
(ddt-usb-helper.service).
"""

from __future__ import annotations

import collections
import contextlib
import errno
import json
import os
import pwd
import re
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

if __package__ in (None, ""):
    # Started by path with -I, which leaves this folder out. Last in line, so the system's modules win.
    sys.path.append(str(Path(__file__).resolve().parents[2]))

from usb_drives.root import engine, fat, guard, imaging, media  # noqa: E402
from usb_drives.root.engine import MIB, Trouble  # noqa: E402
from usb_drives.root.guard import Refused  # noqa: E402
from usb_drives.root.jobs import Job  # noqa: E402

SOCKET = "/run/ddt-usb/helper.sock"
APP_USER = "ddt-usb"
TOOL = "usb"
STATE = Path("/var/lib/usb")
FILES = Path("/var/lib/launcher/files")
FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ ()+-]{0,159}$")
LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,10}$")
CMDLINE = re.compile(r"^[ A-Za-z0-9._=;:/-]{0,400}$")
SETTINGS = {"user-data", "network-config", "meta-data", "firstrun.sh"}
SAFE = "nosuid,nodev,noexec,noatime"
KEEP_FREE = 512 * MIB
FAT_LIMIT = (4 << 30) - 1
MOST_JOBS = 4
KERNEL = re.compile(r"^(usb |usb-storage|uas |hub |xhci|sd |scsi |cdc_acm|blk_|I/O error|critical |Buffer I/O|EXT4-fs|FAT-fs|exFAT-fs|ntfs3)|undervoltage|\[sd[a-z]+\]|, dev sd[a-z]", re.I)


def run(*argv: str, timeout: float = 30) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, timeout=timeout, check=False, env={"PATH": imaging.PATH, "LC_ALL": "C.UTF-8"})


def bounded(value, low: int, high: int, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise Refused(f"{what} is not right.")
    return value


def steps(path) -> list[str]:
    """The folders of a place on a drive, one name each. Nothing that climbs out."""
    if not isinstance(path, list) or len(path) > 40:
        raise Refused("That folder is not there.")
    for name in path:
        if not isinstance(name, str) or not name or name in (".", "..") or "/" in name or "\0" in name or len(name.encode("utf-8", "surrogateescape")) > 255:
            raise Refused("That folder is not there.")
    return path


def walk(top: Path, path: list[str], last: int) -> int:
    """Open a place under `top` one name at a time, following no links. `last` is how the final one is opened."""
    fd = os.open(top, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        for i, name in enumerate(path):
            how = last if i == len(path) - 1 else os.O_RDONLY | os.O_DIRECTORY
            new = os.open(name, how | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            os.close(fd)
            fd = new
        return fd
    except OSError:
        os.close(fd)
        raise Refused("That is not there any more.") from None


# The machine ----------------------------------------------------------------------------------

class Kernel:
    """What the kernel says about USB and disks, kept as it comes."""

    def __init__(self, path: str = "/dev/kmsg") -> None:
        self.lines: collections.deque = collections.deque(maxlen=600)
        self.path = path
        threading.Thread(target=self._read, name="kmsg", daemon=True).start()

    def _read(self) -> None:
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_CLOEXEC)
        except OSError:
            return
        while True:
            try:
                raw = os.read(fd, 8192)
            except BrokenPipeError:     # it wrote faster than this reads: carry on with the oldest there is
                continue
            except OSError:
                return
            head, _, text = raw.decode("utf-8", "replace").partition(";")
            parts = head.split(",")
            text = text.split("\n", 1)[0][:300]
            if len(parts) > 2 and parts[1].isdecimal() and parts[2].isdecimal() and KERNEL.search(text):
                self.lines.append({"n": int(parts[1]), "t": round(time.time() - time.monotonic() + int(parts[2]) / 1e6, 2), "text": "".join(c for c in text if c.isprintable())})

    def after(self, n: int) -> list[dict]:
        return [x for x in list(self.lines) if x["n"] > n][-300:]


class Machine:
    """What the helper does to the real device. demo.py has one that does it to made-up drives."""

    images, files = STATE / "images", FILES

    def __init__(self, drives: guard.Drives | None = None, user: int | None = None) -> None:
        self.drives = drives or guard.Drives()
        self.user = user
        self.kernel = Kernel()
        self.media = self.drives.media
        self.used: dict[str, float] = {}        # our mount to when it was last looked at
        self.lock = threading.RLock()

    def writes(self) -> bool:
        return (self.drives.etc / f"{TOOL}.allow-writes").exists()

    def list(self) -> list[dict]:
        self.tidy()
        return self.drives.list()

    def find(self, chosen) -> dict:
        return self.drives.find(chosen)

    def take(self, chosen, write: bool):
        info = self.drives.find(chosen)
        self.leave(info["name"])
        return self.drives.take(chosen, write)

    def contents(self, info: dict) -> dict:
        """What is on a drive, read without claiming it."""
        fd = os.open(self.drives.dev / info["name"], os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            self.drives.prove(fd, info)
            return media.look(lambda at, size: os.pread(fd, size, at).ljust(size, b"\0"), info["size"], info["sector"])
        finally:
            os.close(fd)

    # Looking inside --------------------------------------------------------------------------------

    def folder(self, chosen, number: int, write: bool = False) -> Path:
        """Mount one partition under this tool's own folder, read only unless a file is about to be stored."""
        with self.lock:
            info = self.drives.find(chosen)
            system = self.drives.system()
            if system is None or info["name"] in system:
                raise Refused("This device runs from that disk.")
            if write and self.drives.used(info["name"], fresh=True):
                raise Refused("Files on the home screen has this drive open. Take it out and put it back in, and use it here first.")
            node = info["name"] if number == 0 else next((p["name"] for p in info["parts"] if p["number"] == number), "")
            part = next((p for p in self.contents(info)["parts"] if p["number"] == number), None)
            if not node or not part:
                raise Refused("That partition is not there any more.")
            how = media.OPENS.get(part["fs"])
            if not how:
                raise Refused(f"This device cannot open {media.WORDS.get(part['fs'], 'this kind of')} drives.")
            at = self.media / node
            if not any(where == str(at) for _, where, _ in self.drives.mounts(fresh=True)):
                at.mkdir(parents=True, exist_ok=True)
                # noload: replaying a journal would write to a drive that was only to be read.
                options = f"ro,{SAFE}" + {"ext4": ",noload", "vfat": ",utf8", "exfat": ",iocharset=utf8", "ntfs3": ",iocharset=utf8"}.get(how, "")
                if run("mount", "-t", how, "-o", options, "--", f"/dev/{node}", str(at)).returncode:
                    raise Refused("What is on this drive cannot be opened. It may be damaged. A check without changes shows whether the drive itself is.")
                if self.drives.info(info["name"]) is None or not self.drives.same(chosen, self.drives.info(info["name"])):
                    run("umount", "-l", "--", str(at))
                    raise Refused("The drive was changed just now. Choose it again.")
            if write:
                if how == "ext4":       # noload cannot be taken off again in place
                    run("umount", "--", str(at))
                    done = run("mount", "-t", how, "-o", f"rw,{SAFE}", "--", f"/dev/{node}", str(at))
                else:
                    done = run("mount", "-o", f"remount,rw,{SAFE}", "--", str(at))
                if done.returncode:
                    raise Refused("This drive cannot be written to. It may be locked, damaged, or open in Files on the home screen.")
            self.used[str(at)] = time.monotonic()
            return at

    def quiet(self, at: Path) -> None:
        """Back to read only, everything on the drive: from here on it can be pulled."""
        with self.lock:
            run("sync", "-f", str(at), timeout=300)
            if run("mount", "-o", f"remount,ro,{SAFE}", "--", str(at), timeout=60).returncode:
                run("umount", "--", str(at), timeout=60)

    def leave(self, name: str) -> None:
        """Unmount what this tool has mounted of a drive."""
        with self.lock:
            for disk, where, _ in self.drives.mounts(fresh=True):
                if disk == name and where.startswith(str(self.media) + "/"):
                    if run("umount", "--", where, timeout=60).returncode:
                        raise Refused("A file on this drive is still being read. Wait a moment and try again.")
                    self.used.pop(where, None)

    def tidy(self) -> None:
        """Let go of drives nobody has looked into for a while, and of mounts whose drive was pulled."""
        if not self.used:
            return
        with self.lock:
            for where, then in list(self.used.items()):
                gone = not (self.drives.sys / "class/block" / Path(where).name).exists()
                # One a file is being read from refuses, and is asked again later.
                if (gone or time.monotonic() - then > 90) and not run(*(("umount", "-l") if gone else ("umount",)), "--", where).returncode:
                    self.used.pop(where, None)

    def eject(self, chosen) -> None:
        info = self.drives.find(chosen)
        self.leave(info["name"])
        who = self.drives.used(info["name"], fresh=True)
        if who:
            raise Refused(f"{who[0].upper()}{who[1:]} has this drive open. Eject it there.")
        self.drives.clear(info, fresh=True)
        run("sync", timeout=120)
        (self.drives.sys / "block" / info["name"] / "device/delete").write_text("1")

    # The rest ----------------------------------------------------------------------------------------

    def health(self, chosen) -> dict:
        info = self.drives.find(chosen)
        if not shutil.which("smartctl", path=imaging.PATH):
            raise Refused("The program that asks a disk about itself (smartmontools) is not on this device. Installing this tool again brings it.")
        try:
            return json.loads(run("smartctl", "--json=c", "-a", f"/dev/{info['name']}", timeout=40).stdout or b"{}")
        except ValueError:
            return {}

    def format(self, held, fs: str, label: str) -> None:
        """One partition over the whole drive, with a file system for ordinary use."""
        info, start = held.info, 4 * MIB if held.info["size"] > 256 * MIB else MIB
        if info["size"] > 2 << 40:
            raise Trouble("Drives of more than 2 TB are erased here, but not formatted.", "tool")
        table, _ = media.new_table(info["size"], {"fat32": 0x0C, "exfat": 0x07, "ext4": 0x83}[fs], start, info["sector"])
        with held.small() as put:
            put(0, table.ljust(4096, b"\0"))
        held.reread()
        node = self.drives.part(info["name"], 1)
        for _ in range(50):
            if (self.drives.sys / "class/block" / node).exists() and (self.drives.dev / node).exists():
                break
            time.sleep(0.1)
        else:
            raise Trouble("The new partition did not show up. Take the drive out, put it back in, and try again.", "tool")
        # The program that makes the file system wants the partition to itself, so the claim on the whole drive is
        # given up. A plain descriptor stays open: while it is, the kernel gives this drive's name to no other.
        keep = os.open(self.drives.dev / info["name"], os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            self.drives.prove(keep, info)
            held.close()
            argv = {"fat32": ["mkfs.fat", "-F", "32", "-n", label.upper() or "NO NAME"], "exfat": ["mkfs.exfat", *(["-L", label] if label else [])],
                    "ext4": ["mkfs.ext4", "-q", "-F", *(["-L", label] if label else [])]}[fs]
            if run(*argv, f"/dev/{node}", timeout=900).returncode:
                raise Trouble("The file system could not be made. Test the drive: it may be worn out.", "bad")
            run("sync", timeout=120)
            os.fsync(keep)
        finally:
            os.close(keep)


# The commands --------------------------------------------------------------------------------------

class Helper:
    def __init__(self, machine) -> None:
        self.m = machine
        self.jobs: collections.OrderedDict[str, Job] = collections.OrderedDict()
        self.busy: dict[str, Job] = {}                      # the drives work is going on with
        self.known: dict[tuple, dict] = {}                  # (name, number the kernel gave it) to what is on it
        self.asking: set[tuple] = set()
        self.lock = threading.RLock()

    # Drives ----------------------------------------------------------------------------------------

    def _read(self, info: dict, key: tuple) -> None:
        """What is on a drive, on a thread of its own: a failing card can take half a minute to say anything."""
        try:
            found = self.m.contents(info)
        except (OSError, Refused):
            found = {"table": "", "parts": [], "end": 0, "is": "unreadable", "says": "Its beginning cannot be read"}
        with self.lock:
            self.asking.discard(key)
            if info["name"] not in self.busy:
                self.known[key] = found

    def look(self, m: dict) -> dict:
        after = bounded(m.get("after", 0), 0, 1 << 60, "The place in the log")
        rows, live = [], set()
        for info in self.m.list():
            key = (info["name"], info["seq"])
            live.add(key)
            with self.lock:
                job = self.busy.get(info["name"])
                if key not in self.known and key not in self.asking and info["size"] and not job and not info["system"]:
                    self.asking.add(key)
                    threading.Thread(target=self._read, args=(info, key), daemon=True).start()
                rows.append({**info, "contents": self.known.get(key), "job": job.id if job else ""})
        with self.lock:
            for key in [k for k in self.known if k not in live]:
                self.known.pop(key, None)
            jobs = [j.view() for j in self.jobs.values()]
        return {"drives": rows, "jobs": jobs, "kernel": self.m.kernel.after(after), "writes": self.m.writes()}

    def room(self, m: dict) -> dict:
        """How big a backup would be, and what the place it goes to can take."""
        with self.lock:
            if self._name(m.get("drive")) in self.busy:
                raise Refused("Work is going on with this drive. Wait until it is done.")
            held = self.m.take(m["drive"], False)
        try:
            found = media.look(held.peek, held.info["size"], held.info["sector"])
            end = self._end(found, held.info["size"])
            size = imaging.guess(held.disk, end)
        except Trouble as err:
            raise Refused(str(err)) from None
        except OSError:
            raise Refused("The beginning of this drive cannot be read, so nothing can be copied from it.") from None
        finally:
            held.close()
        return {"size": held.info["size"], "end": end, "guess": size, "is": found["is"], "says": found["says"]}

    @staticmethod
    def _end(found: dict, size: int) -> int:
        """As far as anything is kept on a drive: what lies past the last partition is nothing.

        A GPT has its second copy at the very end, so such a drive is taken whole.
        """
        return found["end"] if found["table"] == "mbr" and 0 < found["end"] <= size else size

    @staticmethod
    def _name(chosen) -> str:
        return chosen.get("name", "") if isinstance(chosen, dict) and isinstance(chosen.get("name"), str) else ""

    def eject(self, m: dict) -> dict:
        with self.lock:
            if self._name(m.get("drive")) in self.busy:
                raise Refused("Work is going on with this drive. Stop it first.")
            self.m.eject(m.get("drive"))
        return {}

    def leave(self, m: dict) -> dict:
        with self.lock:
            name = self._name(m.get("drive"))
            if name and name not in self.busy and guard.NAME.match(name):
                with contextlib.suppress(Refused):
                    self.m.leave(name)
        return {}

    def health(self, m: dict) -> dict:
        if self._name(m.get("drive")) in self.busy:
            raise Refused("Work is going on with this drive. Ask again when it is done.")
        return {"smart": self.m.health(m.get("drive"))}

    # Files on a drive ---------------------------------------------------------------------------------

    def _folder(self, m: dict, write: bool = False) -> Path:
        name = self._name(m.get("drive"))
        job = self.busy.get(name)
        # The drive an image is read from, or a backup goes to, can still be looked into.
        if job and (write or job.drive.get("name") == name):
            raise Refused("Work is going on with this drive. Wait until it is done.")
        return self.m.folder(m.get("drive"), bounded(m.get("number", 0), 0, 999, "The partition"), write)

    def dir(self, m: dict) -> dict:
        path = steps(m.get("path", []))
        top = self._folder(m)
        fd = walk(top, path, os.O_RDONLY | os.O_DIRECTORY) if path else os.open(top, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        rows = []
        try:
            with os.scandir(fd) as found:
                for x in found:
                    if len(rows) >= 3000:
                        break
                    try:
                        st = x.stat(follow_symlinks=False)
                        x.name.encode()
                    except (OSError, UnicodeEncodeError):
                        continue
                    if stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode):
                        rows.append({"name": x.name, "dir": stat.S_ISDIR(st.st_mode), "size": st.st_size, "time": st.st_mtime})
            space = os.statvfs(top)
        except OSError:
            raise Refused("That folder cannot be read. The drive may be failing, or was pulled out.") from None
        finally:
            os.close(fd)
        rows.sort(key=lambda r: (not r["dir"], r["name"].lower()))
        return {"rows": rows, "free": space.f_bavail * space.f_frsize, "size": space.f_blocks * space.f_frsize, "more": len(rows) >= 3000}

    def _open(self, m: dict) -> int:
        path = steps(m.get("path"))
        if not path:
            raise Refused("Choose a file.")
        fd = walk(self._folder(m), path, os.O_RDONLY)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            raise Refused("That is not a file.")
        os.set_blocking(fd, True)
        return fd

    def open(self, m: dict) -> dict:
        fd = self._open(m)
        return {"size": os.fstat(fd).st_size, "fd": fd}

    def _own(self, folder: str, name) -> int:
        """A file this device keeps: an image, or one in its Files."""
        top = {"images": self.m.images, "files": self.m.files}.get(folder)
        if top is None or not isinstance(name, str) or not FILE.match(name):
            raise Refused("Choose a file.")
        fd = walk(top, [name], os.O_RDONLY)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            raise Refused("That is not a file.")
        os.set_blocking(fd, True)
        return fd

    def _source(self, spec) -> int:
        if not isinstance(spec, dict):
            raise Refused("Choose an image first.")
        return self._open(spec) if spec.get("in") == "drive" else self._own(spec.get("in"), spec.get("name"))

    def image(self, m: dict) -> dict:
        fd = self._source(m.get("source"))
        try:
            src = imaging.Source(fd, self.m.user)
            says = {}
            if src.kind == "raw" and src.size:
                says = media.look(lambda at, size: os.pread(fd, size, at).ljust(size, b"\0"), src.size)
            return {"kind": src.kind, "size": src.size, "packed": src.packed, "is": says.get("is", ""), "says": says.get("says", "")}
        except Trouble as err:
            raise Refused(str(err)) from None
        finally:
            os.close(fd)

    def _put(self, kind: str, drive, o: dict) -> Job:
        """Copy files of this device onto a drive."""
        self._writing()
        names, path = o.get("names"), steps(o.get("path", []))
        if not isinstance(names, list) or not 1 <= len(names) <= 200:
            raise Refused("Choose the files to copy.")
        info = self.m.find(drive)
        top = self._folder({"drive": drive, "number": o.get("number", 0)}, True)
        fds: list[int] = []
        into = -1
        try:
            into = walk(top, path, os.O_RDONLY | os.O_DIRECTORY) if path else os.open(top, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            fds += [self._own(o.get("from"), n) for n in names]
        except BaseException:
            for fd in fds + ([into] if into >= 0 else []):
                os.close(fd)
            self.m.quiet(top)
            raise

        def work(job: Job) -> dict:
            total = sum(os.fstat(fd).st_size for fd in fds)
            space = os.fstatvfs(into)
            if total > space.f_bavail * space.f_frsize:
                raise Trouble("There is not enough room on the drive for these files.", "full")
            job.phase("copy", "Copying", total)
            for fd, name in zip(fds, names, strict=True):
                self._store(job, fd, into, name)
            return {"verdict": "stored", "copied": len(names)}

        def close() -> None:
            for fd in (*fds, into):
                os.close(fd)
            self.m.quiet(top)
        return self._begin(kind, info, work, about={"files": len(names), "file": names[0]}, close=close)

    @staticmethod
    def _store(job: Job, fd: int, into: int, name: str) -> None:
        """Under a name of its own until it is whole, and never over a file that is there."""
        stem, dot, end = name.rpartition(".")
        final, n = name, 1
        have = set(os.listdir(into))
        while final in have:
            n += 1
            final = f"{stem} ({n}){dot}{end}" if dot else f"{name} ({n})"
        try:
            out = os.open(final + ".part", os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o644, dir_fd=into)
            try:
                with os.fdopen(os.dup(fd), "rb") as a, os.fdopen(out, "wb") as b:
                    at = 0
                    while part := a.read(MIB):
                        job.check()
                        t = job.clock()
                        b.write(part)
                        b.flush()
                        os.fdatasync(b.fileno())
                        job.moved("copy", at, len(part), job.clock() - t)
                        at += len(part)
                    os.fsync(b.fileno())
                os.rename(final + ".part", final, src_dir_fd=into, dst_dir_fd=into)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(final + ".part", dir_fd=into)
                raise
        except OSError as err:
            raise Trouble("The drive is full." if err.errno in (errno.ENOSPC, errno.EFBIG) else "The copy did not finish. The drive may be failing, or was pulled out.", "full") from None

    # Work ------------------------------------------------------------------------------------------------

    def _writing(self) -> None:
        if not self.m.writes():
            raise Refused("Writes are off for this tool on this device. Turn them on from the DDT console (Allow writes, on a Dev device only).")

    def job(self, m: dict) -> dict:
        job = self.jobs.get(m.get("id")) if isinstance(m.get("id"), str) else None
        if not job:
            raise Refused("That work is over.")
        return {"job": job.view(True)}

    def stop(self, m: dict) -> dict:
        job = self.jobs.get(m.get("id")) if isinstance(m.get("id"), str) else None
        if job:
            job.cancel.set()
        return {}

    def start(self, m: dict) -> dict:
        kind, o = m.get("kind"), m.get("options") or {}
        begin = {"quick": self._test, "full": self._test, "check": self._test, "speed": self._test, "erase": self._erase, "write": self._write, "backup": self._backup, "clone": self._clone, "put": self._put}.get(kind)
        if begin is None or not isinstance(o, dict):
            raise Refused("Unknown kind of work.")
        with self.lock:
            if sum(j.state == "running" for j in self.jobs.values()) >= MOST_JOBS:
                raise Refused("Enough work is going on at once. Wait until some of it is done.")
            for chosen in (m.get("drive"), o.get("onto"), o.get("to")):
                if chosen is not None and self._name(chosen) in self.busy:
                    raise Refused("Work is already going on with that drive.")
            job = begin(kind, m.get("drive"), o)
            self.jobs[job.id] = job
            while len(self.jobs) > 24:
                old = next((k for k, j in self.jobs.items() if j.state != "running"), None)
                if old is None:
                    break
                del self.jobs[old]
        return {"id": job.id}

    def _begin(self, kind: str, held, work, also: tuple = (), about: dict | None = None, other: dict | None = None, close=lambda: None) -> Job:
        """Put the work on its way. `held` is the drive, open and claimed, or what is known of one that is only
        mounted. Everything is let go of when the work ends, however it ends."""
        info, clock = (held, time.monotonic) if isinstance(held, dict) else (held.info, held.disk.clock)
        says = (self.known.get((info["name"], info["seq"])) or {}).get("says", "")
        keep = ("name", "seq", "size", "maker", "model", "product", "serial", "path", "speed", "unit")
        job = Job(kind, {**{k: info[k] for k in keep}, "was": says}, other, about, clock)
        names = [info["name"], *also]
        for n in names:
            self.busy[n] = job

        def after() -> None:
            if not isinstance(held, dict):
                held.close()
            close()
            with self.lock:
                for n in names:
                    self.busy.pop(n, None)
                    for key in [k for k in self.known if k[0] == n]:
                        del self.known[key]
        job.run(work, after)
        return job

    def _test(self, kind: str, drive, o: dict) -> Job:
        if kind != "check":
            self._writing()
        held = self.m.take(drive, kind != "check")
        work = {"quick": engine.quick, "full": engine.whole, "check": engine.look, "speed": engine.speed}[kind]
        tune = getattr(self.m, "tune", {}).get(kind, {})
        return self._begin(kind, held, lambda job: work(job, held.disk, **tune))

    def _erase(self, kind: str, drive, o: dict) -> Job:
        self._writing()
        fs, label, whole = o.get("fs", ""), o.get("label", ""), o.get("whole") is True
        if fs not in ("", "fat32", "exfat", "ext4") or not isinstance(label, str) or label and not LABEL.match(label):
            raise Refused("A drive's name has up to 11 letters, numbers, spaces and dashes.")
        held = self.m.take(drive, True)

        def work(job: Job) -> dict:
            job.firm = True
            if whole:
                out = engine.wipe(job, held.disk)
            else:
                engine.blank(job, held.disk, engine.ends(held.disk.size, [p["start"] for p in held.info["parts"]]))
                out = {"verdict": "erased"}
            if fs and out["verdict"] == "erased":
                job.phase("format", f"Making a new {media.WORDS[fs]} file system", 1)
                self.m.format(held, fs, label)
                out["fs"] = fs
            elif held.fd >= 0:
                held.reread()
            job.firm = False
            return out
        return self._begin(kind, held, work, about={"whole": whole, "fs": fs})

    def _write(self, kind: str, drive, o: dict) -> Job:
        self._writing()
        spec, settings = o.get("source"), o.get("settings")
        files, cmdline = {}, ""
        if settings is not None:
            files, cmdline = settings.get("files"), settings.get("cmdline", "")
            if not isinstance(files, dict) or set(files) - SETTINGS or not all(isinstance(v, str) and len(v) < 65536 for v in files.values()) or not isinstance(cmdline, str) or not CMDLINE.match(cmdline):
                raise Refused("The settings for the first start are not right.")
        other = self._name(spec.get("drive")) if isinstance(spec, dict) and spec.get("in") == "drive" else ""
        if other and other == self._name(drive):
            raise Refused("The image is on the drive it would be written to. Copy it to another first.")
        fd = self._source(spec)
        try:
            source = imaging.Source(fd, self.m.user)
            held = self.m.take(drive, True)
        except Trouble as err:
            os.close(fd)
            raise Refused(str(err)) from None
        except BaseException:
            os.close(fd)
            raise
        if source.size and source.size > held.info["size"]:
            os.close(fd)
            held.close()
            raise Refused(f"The image needs {source.size / 1e9:.1f} GB and this drive holds {held.info['size'] / 1e9:.1f} GB. Use a bigger one.")
        out_after = o.get("eject") is True

        def work(job: Job) -> dict:
            job.size = source.size or job.size      # what the curve is drawn over
            out = imaging.write(job, held.disk, source)
            if files or cmdline:
                job.phase("settings", "Storing the settings for the first start", 1)
                out["settings"] = self._settle(held, files, cmdline)
            held.reread()
            if out_after:
                chosen = {k: held.info[k] for k in ("name", "seq", "size", "serial", "model")}
                held.close()
                with contextlib.suppress(Refused, OSError):
                    self.m.eject(chosen)
                    out["ejected"] = True
            return out
        name = spec["path"][-1] if other else spec["name"]
        return self._begin(kind, held, work, (other,) if other else (), {"image": name[:160]}, close=lambda: os.close(fd))

    @staticmethod
    def _settle(held, files: dict[str, str], cmdline: str) -> bool:
        """Put the first-boot files into the image's boot partition, and read them back from the drive."""
        try:
            _, parts = media.table(held.peek, held.info["size"], held.info["sector"])
            part = next((p for p in parts if media.filesystem(held.peek, p["start"], p["size"])[0] in ("fat16", "fat32")), None)
            if not part:
                raise fat.FatError("The image has no boot partition that takes settings.")
            made = {name: text.encode() for name, text in files.items()}
            with held.small() as put:
                f = fat.Fat(held.peek, put, part["start"], part["size"])
                if cmdline:
                    made["cmdline.txt"] = f.read("cmdline.txt").strip() + cmdline.encode()
                for name, data in made.items():
                    f.write(name, data)
            again = fat.Fat(held.peek, None, part["start"], part["size"])
            if any(again.read(name) != data for name, data in made.items()):
                raise fat.FatError("They did not read back the same.")
        except (fat.FatError, OSError) as err:
            says = str(err) if isinstance(err, fat.FatError) else "The drive failed."
            raise Trouble(f"The image is written and checked, but the settings for the first start could not be stored. {says}", "settings") from None
        return True

    def _backup(self, kind: str, drive, o: dict) -> Job:
        how, name, to = o.get("how", "zst"), o.get("name"), o.get("to")
        if how not in imaging.PACK or not isinstance(name, str) or not FILE.match(name) or len(name) > 100:
            raise Refused("A backup needs a name of letters, numbers, spaces, dots and dashes.")
        final = name + {"zst": ".img.zst", "gz": ".img.gz", "raw": ".img"}[how]
        if to is not None:
            self._writing()
            if self._name(to) == self._name(drive):
                raise Refused("A backup goes to another drive than the one it is of.")
        held = self.m.take(drive, False)
        top = folder = None
        try:
            if to is not None:
                top = self.m.folder(to, bounded(o.get("number", 1), 0, 999, "The partition"), True)
                kinds = (self.known.get((to["name"], to["seq"])) or self.m.contents(self.m.find(to)))["parts"]
                fs = next((p["fs"] for p in kinds if p["number"] == o.get("number", 1)), "")
            else:
                self.m.images.mkdir(parents=True, exist_ok=True)
                top, fs = self.m.images, ""
            folder = os.open(top, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW)
            if final in os.listdir(folder):
                raise Refused("There is a backup of that name already. Give this one another.")
            out = os.open(final + ".part", os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o644, dir_fd=folder)
        except BaseException as err:
            held.close()
            if folder is not None:
                os.close(folder)
            if to is not None and top:
                self.m.quiet(top)
            if isinstance(err, OSError):
                raise Refused("The backup cannot be stored there. The drive may be full or locked.") from None
            raise
        spare = KEEP_FREE if to is None else 8 * MIB

        def left() -> int:
            s = os.fstatvfs(folder)
            return s.f_bavail * s.f_frsize - spare

        def work(job: Job) -> dict:
            done = False
            try:
                job.phase("plan", "Working out how big it will be", 1)
                found = media.look(held.peek, held.info["size"], held.info["sector"])
                end = self._end(found, held.info["size"])
                need, free = end if how == "raw" else imaging.guess(held.disk, end), left()
                if need > free:
                    raise Trouble(f"The backup will be about {need / 1e9:.1f} GB and there is room for {max(0, free) / 1e9:.1f} GB. Choose a drive with more room.", "full")
                if fs.startswith("fat") and need > FAT_LIMIT:
                    raise Trouble(f"The backup will be about {need / 1e9:.1f} GB, and a drive formatted as FAT32 holds files up to 4 GB. Use one formatted as exFAT: Erase makes one.", "full")
                job.size = end
                result = imaging.save(job, held.disk, end, out, how, self.m.user, left)
                if to is None and self.m.user is not None:
                    os.fchown(out, self.m.user, -1)
                os.fsync(out)
                os.rename(final + ".part", final, src_dir_fd=folder, dst_dir_fd=folder)
                done = True
                return {**result, "file": final, "says": found["says"], "is": found["is"]}
            finally:
                os.close(out)
                if not done:
                    with contextlib.suppress(OSError):
                        os.unlink(final + ".part", dir_fd=folder)
                os.close(folder)
                if to is not None:
                    self.m.quiet(top)
        return self._begin(kind, held, work, (to["name"],) if to is not None else (), {"file": final, "to": "drive" if to is not None else "device"},
                           {k: to.get(k) for k in ("name", "size", "maker", "model")} if to is not None else None)

    def _clone(self, kind: str, drive, o: dict) -> Job:
        self._writing()
        onto = o.get("onto")
        if not self._name(onto) or self._name(onto) == self._name(drive):
            raise Refused("Choose the drive to copy to.")
        held = self.m.take(drive, False)
        try:
            second = self.m.take(onto, True)
        except BaseException:
            held.close()
            raise

        def work(job: Job) -> dict:
            job.size = end = self._end(media.look(held.peek, held.info["size"], held.info["sector"]), held.info["size"])
            out = imaging.clone(job, held.disk, second.disk, end)
            second.reread()
            return out
        return self._begin(kind, held, work, (second.info["name"],), other={k: second.info[k] for k in ("name", "size", "maker", "model", "product", "serial", "path")}, close=second.close)


COMMANDS = ("look", "job", "stop", "start", "room", "image", "dir", "open", "leave", "eject", "health")


def answer(helper: Helper, m) -> dict:
    try:
        name = m.get("do") if isinstance(m, dict) else None
        if name not in COMMANDS:
            raise Refused("Unknown command.")
        return {"ok": True, **getattr(helper, name)(m)}
    except Refused as err:
        return {"ok": False, "says": str(err)}
    except Trouble as err:
        return {"ok": False, "says": str(err)}
    except subprocess.TimeoutExpired:
        return {"ok": False, "says": "The drive took too long to answer. Take it out and put it back in."}
    except Exception as err:  # noqa: BLE001  the helper outlives a bad request
        print(f"{type(err).__name__}: {err}", file=sys.stderr, flush=True)
        return {"ok": False, "says": "The device could not do that. The drive may have been pulled out."}


def serve_one(helper: Helper, conn: socket.socket, allowed: set[int]) -> None:
    with conn:
        conn.settimeout(10)
        _, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid not in allowed:
            return
        raw, fd = b"", None
        try:
            while not raw.endswith(b"\n") and len(raw) < 400_000:
                part = conn.recv(65536)
                if not part:
                    break
                raw += part
            try:
                m = json.loads(raw)
            except ValueError:
                m = None
            out = answer(helper, m)
            fd = out.pop("fd", None)
            conn.settimeout(60)
            line = json.dumps(out).encode() + b"\n"
            if fd is not None:
                socket.send_fds(conn, [line[:1]], [fd])
                line = line[1:]
            conn.sendall(line)
        except OSError:
            pass
        finally:
            if fd is not None:
                os.close(fd)


def main() -> None:
    who = pwd.getpwnam(APP_USER)
    helper = Helper(Machine(user=who.pw_uid))
    path = Path(SOCKET)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o177)
    server.bind(SOCKET)
    os.umask(old)
    os.chown(SOCKET, who.pw_uid, who.pw_gid)
    server.listen(16)

    def leave(*_) -> None:
        """Asked to stop: every piece of work ends at its next step, so the drives are let go of in good order."""
        for job in helper.jobs.values():
            job.cancel.set()
        for job in list(helper.jobs.values()):
            job.over.wait(20)
        os._exit(0)
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=leave).start())
    while True:
        conn, _ = server.accept()
        threading.Thread(target=serve_one, args=(helper, conn, {who.pw_uid, 0}), daemon=True).start()


if __name__ == "__main__":
    main()
