"""Board Programmer's root helper: two things an ordinary user cannot do.

It listens on a Unix socket only the tool's user can open, takes one JSON object
per connection and answers with one. Every command is in DO below. None takes a
path or a command line.

    holders   which programs have a USB serial port, a USB device or a USB drive open
    drives    the bootloader drives that are plugged in, and what they say they are
    uf2       copy the one waiting UF2 file onto a bootloader drive
    built-in  mark a board as built into this tester, or take the mark off (benchkit/builtin.py checks every field)

The first is why it exists: a port another program has open must not be touched,
and Linux only tells root who that is. It looks in /proc and opens no port.

Standard library only: it runs on the system's Python as root
(ddt-programmer-helper.service).
"""

from __future__ import annotations

import errno
import glob
import json
import os
import pwd
import re
import socket
import stat
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

SOCKET = "/run/ddt-programmer/helper.sock"
APP_USER = "ddt-programmer"
WAITING = Path("/var/lib/programmer/waiting.uf2")   # the only file it copies
MOUNT = Path("/run/ddt-programmer/drive")
# Major numbers: USB serial, USB modem (CDC ACM), raw USB devices, SCSI disks.
SERIAL, MODEM, USB, DISK = 188, 166, 189, 8
DRIVE = re.compile(r"^sd[a-z]$")
SMALL_DRIVE = 300_000_000
MOST_BYTES = 64 * 1024 * 1024
SAFE = "nosuid,nodev,noexec,noatime"
drive_lock = threading.Lock()


class Refused(ValueError):
    """Said to the person as it is."""


def run(*argv: str, timeout: float = 20) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, timeout=timeout, check=False,
                          env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C.UTF-8"})


# Who has what open -----------------------------------------------------------------

def _parents(proc: Path, pid: int) -> list[int]:
    out = []
    while pid > 1 and len(out) < 24:
        try:
            # The name in brackets may hold spaces and brackets of its own: count from the last one.
            pid = int((proc / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
        out.append(pid)
    return out


def _unit(proc: Path, pid: int) -> str:
    try:
        path = (proc / str(pid) / "cgroup").read_text().splitlines()[-1].split("::", 1)[-1]
    except (OSError, IndexError):
        return ""
    names = [p for p in path.split("/") if p.endswith((".service", ".scope"))]
    return names[-1][:120] if names else ""


def look(proc: Path = Path("/proc")) -> tuple[list[dict], int]:
    """(what is open and by whom, how many processes could not be looked into)."""
    out, blind = [], 0
    for name in os.listdir(proc):
        if not name.isdecimal():
            continue
        pid, found = int(name), set()
        try:
            for fd in os.listdir(proc / name / "fd"):
                try:
                    st = os.stat(proc / name / "fd" / fd)   # of what is open: the device is not opened again
                except OSError as err:
                    if err.errno in (errno.EACCES, errno.EPERM):
                        raise
                    continue
                major = os.major(st.st_rdev)
                if stat.S_ISCHR(st.st_mode) and major in (SERIAL, MODEM, USB) or stat.S_ISBLK(st.st_mode) and major == DISK:
                    found.add(f"{major}:{os.minor(st.st_rdev)}")
        except (PermissionError, OSError) as err:
            if err.errno in (errno.EACCES, errno.EPERM):
                blind += 1
            continue
        if found:
            try:
                comm = (proc / name / "comm").read_text().strip()[:32]
            except OSError:
                comm = ""
            out += [{"node": n, "pid": pid, "name": comm, "unit": _unit(proc, pid), "parents": _parents(proc, pid)} for n in sorted(found)]
    return out, blind


def holders(m: dict) -> dict:
    found, blind = look()
    if blind:
        raise Refused("Some programs could not be looked into.")
    mounted = []
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        parts = line.split(" ")
        if len(parts) > 4 and parts[2].startswith(f"{DISK}:") and not parts[4].startswith(str(MOUNT)):
            mounted.append(parts[2])
    return {"holders": found, "mounted": sorted(set(mounted))[:50]}


# Bootloader drives --------------------------------------------------------------------

def _small(disk: str) -> bool:
    at = Path("/sys/block") / disk
    try:
        return "/usb" in os.path.realpath(at) and 0 < int((at / "size").read_text()) * 512 <= SMALL_DRIVE
    except (OSError, ValueError):
        return False


def _system() -> set[str]:
    """Disks something is mounted from, by device number: a root without an initramfs shows as /dev/root."""
    out = set()
    for line in Path("/proc/1/mountinfo").read_text().splitlines():
        number = line.split(" ")[2]
        node = Path("/sys/dev/block") / number
        if node.exists():
            real = node.resolve()
            out.add((real.parent if (real / "partition").exists() else real).name)
    return out


def _node(disk: str) -> str:
    part = Path(f"/sys/block/{disk}/{disk}1")
    return f"/dev/{disk}1" if part.exists() else f"/dev/{disk}"


def _info(at: Path) -> dict:
    """INFO_UF2.TXT, which every such bootloader has. Without it the drive is somebody's stick."""
    try:
        with open(at / "INFO_UF2.TXT", "rb") as f:
            lines = f.read(2000).decode("ascii", "replace").splitlines()
    except OSError:
        return {}
    pairs = dict((k.strip().lower(), v.strip()[:80]) for k, _, v in (line.partition(":") for line in lines) if v)
    return {"bootloader": "".join(c for c in (lines[0] if lines else "") if c.isprintable())[:80], "model": pairs.get("model", ""), "board": pairs.get("board-id", "")}


def _mounted(disk: str, how: str):
    MOUNT.mkdir(parents=True, exist_ok=True)
    return run("mount", "-t", "vfat", "-o", f"{how},{SAFE}", _node(disk), str(MOUNT)).returncode == 0


def drives(m: dict) -> dict:
    out = []
    with drive_lock:
        system = _system()
        for at in sorted(glob.glob("/sys/block/sd*")):
            disk = os.path.basename(at)
            if not DRIVE.match(disk) or disk in system or not _small(disk):
                continue
            if _mounted(disk, "ro"):
                try:
                    info = _info(MOUNT)
                finally:
                    run("umount", "-l", str(MOUNT))
                if info:
                    out.append({"disk": disk, **info})
    return {"drives": out}


def uf2(m: dict) -> dict:
    disk = m.get("disk")
    if not isinstance(disk, str) or not DRIVE.match(disk) or not _small(disk) or disk in _system():
        raise Refused("That is not a board's bootloader drive.")
    try:
        fd = os.open(WAITING, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        raise Refused("There is no file waiting to be copied.") from None
    with drive_lock, os.fdopen(fd, "rb") as src:
        data = src.read(MOST_BYTES + 1)
        if len(data) > MOST_BYTES or data[:4] != b"UF2\n":
            raise Refused("The file waiting is not a UF2 file.")
        if not _mounted(disk, "rw,sync"):
            raise Refused("The board's drive is busy. Close Files in the launcher if it is open, tap RESET twice on the board, and try again.")
        try:
            if not _info(MOUNT):
                raise Refused("That drive is not a board's bootloader.")
            sent = 0
            try:
                with open(MOUNT / "NEW.UF2", "wb", buffering=0) as out:
                    while sent < len(data):
                        sent += out.write(data[sent:sent + 65536])
                    os.fsync(out.fileno())
            except OSError as err:
                # The board restarts the moment it has the last block, which takes the drive away under the copy.
                # Short of that it is a failure, and the tool looks for the board coming back either way.
                if err.errno == errno.ENOSPC:
                    raise Refused("The file is bigger than the board's flash.") from None
                if sent < len(data) * 0.9:
                    raise Refused("The board went away part way through the copy.") from None
        finally:
            run("umount", "-l", str(MOUNT))
    for _ in range(50):   # it leaves when it has taken the file
        if not Path(f"/sys/block/{disk}").exists():
            return {"left": True}
        time.sleep(0.1)
    return {"left": False}


def built_in(m: dict) -> dict:
    if __package__:
        from benchkit import builtin
    else:   # run by its path, in Python's isolated mode: the tool's own folder, which root owns, is added for this one import
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        try:
            from benchkit import builtin
        finally:
            sys.path.pop(0)
    try:
        if m.get("op") == "remove":
            return {"board": builtin.remove(str(m.get("id")))}
        if m.get("op") != "add" or not builtin.TOOL.match(str(m.get("tool") or "")):
            raise Refused("Unknown command.")
        tool = str(m.get("tool") or "")
        return {"board": builtin.add({k: str(m.get(k) or "") for k in ("usb", "serial", "socket", "mac")}, str(m.get("name") or ""), tool,
                                     builtin.title_of(tool) if tool else "", "the Board Programmer")}
    except builtin.BuiltInError as err:
        raise Refused(str(err)) from None


DO = {"holders": holders, "drives": drives, "uf2": uf2, "built-in": built_in}


def answer(raw: bytes) -> dict:
    try:
        m = json.loads(raw)
        job = DO.get(m.get("do")) if isinstance(m, dict) else None
        if job is None:
            raise Refused("Unknown command.")
        return {"ok": True, **job(m)}
    except Refused as err:
        return {"ok": False, "says": str(err)}
    except subprocess.TimeoutExpired:
        return {"ok": False, "says": "That took too long."}
    except Exception as err:  # noqa: BLE001  the helper outlives a bad request
        print(f"{type(err).__name__}: {err}", file=sys.stderr, flush=True)
        return {"ok": False, "says": "The device could not do that."}


def serve_one(conn: socket.socket, allowed: set[int]) -> None:
    with conn:
        conn.settimeout(10)
        _, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid not in allowed:
            return
        raw = b""
        try:
            while not raw.endswith(b"\n") and len(raw) < 4096:
                part = conn.recv(4096)
                if not part:
                    break
                raw += part
            conn.settimeout(180)
            conn.sendall(json.dumps(answer(raw)).encode() + b"\n")
        except OSError:
            pass


def main() -> None:
    who = pwd.getpwnam(APP_USER)
    path = Path(SOCKET)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o177)
    server.bind(SOCKET)
    os.umask(old)
    os.chown(SOCKET, who.pw_uid, who.pw_gid)
    server.listen(16)
    while True:
        conn, _ = server.accept()
        threading.Thread(target=serve_one, args=(conn, {who.pw_uid, 0}), daemon=True).start()


if __name__ == "__main__":
    main()
