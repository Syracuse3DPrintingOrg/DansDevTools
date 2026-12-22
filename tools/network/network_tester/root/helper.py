"""The Network Tester's root helper: sets a USB network adapter aside as a test port, and nothing else.

A test port is moved into a network namespace of its own, where one program of the tool lives, as the tool's own user.
In there it may do what it likes to the port: no address, route or frame of it can reach this device's own connection,
and a wrong DHCP answer or a loop on the test network cannot either. When that program ends, whatever ended it, the
namespace goes and the kernel gives the port back.

It listens on a Unix socket that only the tool's user can open, takes one JSON object per connection and answers with one:

    look                     the network adapters on USB, and why one cannot be taken
    take {"ports": [names]}  one adapter, or two in one namespace. The answer brings the socket to the program inside

Only adapters on USB are ever taken, never the port this device is reached by. Standard library only: it runs on the
system's Python as root (ddt-network-helper.service).
"""

from __future__ import annotations

import ctypes
import json
import os
import pwd
import re
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

SOCKET = "/run/ddt-network/helper.sock"
APP_USER = "ddt-network"
FOLDER = Path("/opt/ddt/network")
SYS = Path("/sys/class/net")
NAME = re.compile(r"^[A-Za-z0-9_.-]{1,15}$")
CLONE_NEWNS, CLONE_NEWNET = 0x00020000, 0x40000000
MS_REC, MS_PRIVATE, MS_NOSUID, MS_NODEV, MS_NOEXEC = 0x4000, 1 << 18, 2, 4, 8
NET_ADMIN, NET_RAW = 12, 13
PATH = "/usr/sbin:/usr/bin:/sbin:/bin"
MOST = 4
_libc = ctypes.CDLL(None, use_errno=True)


class Refused(Exception):
    """What to tell the person."""


def read(path: Path) -> str:
    try:
        return path.read_text(errors="replace").strip()[:200]
    except OSError:
        return ""


def ip(*argv: str) -> None:
    done = subprocess.run(["ip", *argv], capture_output=True, timeout=15, check=False, env={"PATH": PATH, "LC_ALL": "C"})
    if done.returncode:
        raise Refused("The adapter could not be set aside. Unplug it and plug it in again.")


# Which adapters ---------------------------------------------------------------------------------


def usb_of(name: str) -> dict | None:
    """What USB says about the device behind a port, or None when it is not on USB."""
    here = Path(os.path.realpath(SYS / name / "device"))
    if "/usb" not in str(here):
        return None
    for up in (here, *here.parents[:4]):
        if read(up / "idVendor"):
            return {"usb": f"{read(up / 'idVendor')}:{read(up / 'idProduct')}", "product": read(up / "product"), "maker": read(up / "manufacturer"), "bus_speed": int(float(read(up / "speed") or 0)), "socket": up.name}
    return None


def default_ports(table: str = "/proc/net/route") -> list[str]:
    """The ports with a way out, the preferred first."""
    found = []
    for line in read_all(table).splitlines()[1:]:
        f = line.split()
        if len(f) > 7 and f[1] == "00000000" and int(f[3], 16) & 1:
            found.append((int(f[6]), f[0]))
    return [name for _, name in sorted(found)]


def read_all(path: str) -> str:
    try:
        return Path(path).read_text()
    except OSError:
        return ""


def talking(name: str) -> bool:
    """Whether somebody is connected to this device through this port right now: a page, or a remote shell."""
    import fcntl
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            own = fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", name.encode()))[20:24]
        except OSError:
            return False
    mine = f"{struct.unpack('=I', own)[0]:08X}"
    return any(f[1].split(":")[0] == mine and f[3] == "01" for f in (line.split() for line in read_all("/proc/net/tcp").splitlines()[1:]) if len(f) > 3)


def why_not(name: str) -> str:
    """"" when this port may be taken."""
    if not NAME.match(name) or not (SYS / name).exists():
        return "That adapter is not here any more."
    if read(SYS / name / "type") != "1" or (SYS / name / "phy80211").exists() or (SYS / name / "wireless").exists():
        return "Only Ethernet adapters can be test ports."
    if usb_of(name) is None:
        return "This port is built in. Only a USB adapter can be a test port, so that this device keeps its own connection."
    others = [p for p in default_ports() if p != name]
    if name in default_ports() and not others:
        return "This device is reached through this adapter. Connect it to the network another way first."
    if talking(name):
        return "Somebody is connected to this device through this adapter right now. Use another way in first."
    return ""


def look() -> dict:
    out = []
    for path in sorted(SYS.iterdir()):
        usb = usb_of(path.name)
        if usb and read(path / "type") == "1" and not (path / "phy80211").exists():
            driver = os.path.basename(os.path.realpath(path / "device" / "driver"))
            out.append({"name": path.name, "mac": read(path / "address"), "driver": driver, "up": read(path / "carrier") == "1", "speed": read(path / "speed"), "why_not": why_not(path.name), **usb})
    return {"ports": out}


# The program inside --------------------------------------------------------------------------------


class _Head(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int)]


class _Caps(ctypes.Structure):
    _fields_ = [("effective", ctypes.c_uint32), ("permitted", ctypes.c_uint32), ("inheritable", ctypes.c_uint32)]


def check(done: int, what: str) -> None:
    if done < 0:
        raise OSError(ctypes.get_errno(), what)


def become(user: pwd.struct_passwd) -> None:
    """The tool's user, with the two rights that the program needs for the ports in its namespace and no others."""
    check(_libc.prctl(8, 1, 0, 0, 0), "keep")                   # PR_SET_KEEPCAPS
    os.setgroups([])
    os.setresgid(user.pw_gid, user.pw_gid, user.pw_gid)
    os.setresuid(user.pw_uid, user.pw_uid, user.pw_uid)
    bits = 1 << NET_ADMIN | 1 << NET_RAW
    head, caps = _Head(0x20080522, 0), (_Caps * 2)(_Caps(bits, bits, bits), _Caps(0, 0, 0))
    check(_libc.capset(ctypes.byref(head), caps), "capset")
    for one in (NET_ADMIN, NET_RAW):
        check(_libc.prctl(47, 2, one, 0, 0), "ambient")         # PR_CAP_AMBIENT_RAISE
    check(_libc.prctl(38, 1, 0, 0, 0), "no new rights")         # PR_SET_NO_NEW_PRIVS


def inside(ready: int, go: int, line: socket.socket, ports: list[str], user: pwd.struct_passwd, argv: list[str]) -> None:
    """In the child: a namespace, the word that it is there, and once the port has come, the tool's program."""
    os.setsid()
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    check(_libc.unshare(CLONE_NEWNET | CLONE_NEWNS), "unshare")
    check(_libc.mount(b"none", b"/", None, MS_REC | MS_PRIVATE, None), "private")
    # /sys shows the network of whoever mounted it.
    check(_libc.mount(b"sysfs", b"/sys", b"sysfs", MS_NOSUID | MS_NODEV | MS_NOEXEC, None), "sysfs")
    # A new network lets nobody ping without a raw socket, and the tool's pings are plain ones.
    Path("/proc/sys/net/ipv4/ping_group_range").write_text(f"{user.pw_gid} {user.pw_gid}")
    os.write(ready, b"1")
    if os.read(go, 1) != b"1":
        os._exit(0)
    fd = os.dup2(line.fileno(), 3, inheritable=True)
    become(user)
    os.closerange(4, 256)
    os.chdir(FOLDER if FOLDER.is_dir() else "/")
    os.execve(argv[0], [*argv, *ports], {"PATH": PATH, "LC_ALL": "C.UTF-8", "HOME": "/nonexistent", "DDT_LINE": str(fd), "NETWORK_STATE_DIR": os.environ.get("NETWORK_STATE_DIR", "/var/lib/network"), "PYTHONDONTWRITEBYTECODE": "1", **({"PYTHONPATH": os.environ["PYTHONPATH"]} if "PYTHONPATH" in os.environ else {})})


class Helper:
    def __init__(self, user: str = APP_USER, argv: list[str] | None = None, judge=why_not) -> None:
        self.user, self.judge = pwd.getpwnam(user), judge
        self.argv = argv or [str(FOLDER / ".venv/bin/python"), "-m", "network_tester.worker"]
        self.held: dict[int, list[str]] = {}
        self.lock = threading.Lock()

    def take(self, ports) -> tuple[dict, int]:
        if not isinstance(ports, list) or not 1 <= len(ports) <= 2 or len(set(map(str, ports))) != len(ports) or not all(isinstance(p, str) for p in ports):
            raise Refused("Choose one adapter, or two.")
        with self.lock:
            for name in ports:
                why = self.judge(name)
                if why:
                    raise Refused(why)
            if len(self.held) >= MOST:
                raise Refused(f"{MOST} test ports is the most at once.")
            ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
            ready_r, ready_w = os.pipe()
            go_r, go_w = os.pipe()
            pid = os.fork()
            if not pid:
                try:
                    ours.close()
                    os.close(ready_r)
                    os.close(go_w)
                    inside(ready_w, go_r, theirs, ports, self.user, self.argv)
                except BaseException as err:  # noqa: BLE001 (nothing of the parent may run on in the child)
                    print(f"test port: {err!r}", file=sys.stderr, flush=True)
                os._exit(1)
            theirs.close()
            os.close(ready_w)
            os.close(go_r)
            try:
                if os.read(ready_r, 1) != b"1":
                    raise Refused("This device does not allow test ports. Install the tool again from the DDT console.")
                for name in ports:
                    ip("link", "set", "dev", name, "down")
                    ip("link", "set", "dev", name, "netns", str(pid))
                os.write(go_w, b"1")
            except (Refused, OSError, subprocess.TimeoutExpired) as err:
                os.kill(pid, signal.SIGKILL)
                ours.close()
                self.reap(pid)
                raise err if isinstance(err, Refused) else Refused("The adapter could not be set aside. Try again.") from None
            finally:
                os.close(ready_r)
                os.close(go_w)
            self.held[pid] = ports
        threading.Thread(target=self.reap, args=(pid,), daemon=True).start()
        return {"ok": True, "pid": pid}, ours.detach()

    def reap(self, pid: int) -> None:
        try:
            os.waitpid(pid, 0)
        except ChildProcessError:
            pass
        try:
            os.killpg(pid, signal.SIGKILL)                      # anything it started would hold the port
        except (ProcessLookupError, PermissionError):
            pass
        self.held.pop(pid, None)

    def answer(self, ask: dict) -> tuple[dict, int | None]:
        if ask.get("do") == "look":
            got = look()
            taken = [p for ports in self.held.values() for p in ports]
            return {**got, "taken": taken}, None
        if ask.get("do") == "take":
            return self.take(ask.get("ports"))
        raise Refused("Unknown request.")

    def serve(self, path: str = SOCKET) -> None:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            Path(path).unlink(missing_ok=True)
            old = os.umask(0o177)
            try:
                s.bind(path)
            finally:
                os.umask(old)
            os.chown(path, self.user.pw_uid, self.user.pw_gid)
            s.listen(8)
            while True:
                c, _ = s.accept()
                threading.Thread(target=self.one, args=(c,), daemon=True).start()

    def one(self, c: socket.socket) -> None:
        with c:
            c.settimeout(20)
            fd = None
            try:
                _pid, uid, _gid = struct.unpack("3i", c.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                if uid not in (0, self.user.pw_uid):
                    return
                raw = c.recv(4096)
                ask = json.loads(raw)
                out, fd = self.answer(ask if isinstance(ask, dict) else {})
            except Refused as err:
                out = {"refused": str(err)}
            except (ValueError, OSError):
                out = {"refused": "The request was not understood."}
            try:
                body = json.dumps(out).encode()
                if fd is None:
                    c.sendall(body)
                else:
                    socket.send_fds(c, [body], [fd])
            except OSError:
                pass
            finally:
                if fd is not None:
                    os.close(fd)

    def close(self) -> None:
        for pid in list(self.held):
            try:
                os.killpg(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass


def main() -> None:
    helper = Helper()

    def stop(*_):
        helper.close()
        time.sleep(0.2)
        os._exit(0)
    signal.signal(signal.SIGTERM, stop)
    helper.serve()


if __name__ == "__main__":
    main()
