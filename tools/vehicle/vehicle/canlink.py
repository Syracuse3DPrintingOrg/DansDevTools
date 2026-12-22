"""Switches a CAN adapter on for a car's socket, which needs the right to change network settings.

The same arrangement as Bus Monitor's: start() forks a small helper that keeps
CAP_NET_ADMIN and does two fixed things to interfaces that are CAN (on, at a
bitrate from a list, and off), and gives the right up in this process, the one
that answers web requests. state() needs no right and is asked here.

The bit timing is the one ISO 15765-4 allows a tester at 250 and 500 kbit/s, a
sample point of 80 % (tables 9 and 11). The kernel's own choice is 87.5 %, which
loses frames on some cars.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import socket
import subprocess
import threading
from pathlib import Path

IFACE = re.compile(r"(can|slcan|vcan)[0-9]{1,2}")
BITRATES = (125000, 250000, 500000, 1000000)
CAP_NET_ADMIN = 12
PATH = "/usr/sbin:/sbin:/usr/bin:/bin"


class LinkError(OSError):
    pass


def commands(request: dict, ip: str = "ip") -> list[list[list[str]]]:
    """The ways to do a request, best first: each a list of ip commands. ValueError on anything else."""
    iface = request.get("iface")
    if not isinstance(iface, str) or not IFACE.fullmatch(iface):
        raise ValueError("not a CAN interface")
    off = [ip, "link", "set", iface, "down"]
    if request.get("op") == "down":
        return [[off]]
    if request.get("op") != "up" or request.get("bitrate") not in BITRATES:
        raise ValueError("up needs a bitrate from the list")
    base = [ip, "link", "set", iface, "type", "can", "bitrate", str(request["bitrate"])]
    listen = ["listen-only", "off" if request.get("listen_only") is False else "on"]
    # One shot: a question nobody acknowledges is sent once, not over and over at a speed that may be wrong.
    shot = ["one-shot", "on" if request.get("one_shot") is True else "off"]
    # No restart by the kernel after a bus-off: in a car the tool stops and says so.
    rest, point, on = ["restart-ms", "0"], ["sample-point", "0.800"], [ip, "link", "set", iface, "up"]
    ways = [point + listen + shot + rest, point + listen + shot, point + listen, listen]
    return [[off, base + way, on] for way in ways]


def is_can(iface: str, root: Path = Path("/")) -> bool:
    try:
        return (root / "sys/class/net" / iface / "type").read_text().strip() == "280"  # ARPHRD_CAN
    except OSError:
        return False


def act(request: dict, run=subprocess.run, root: Path = Path("/")) -> dict:
    ip = shutil.which("ip", path=PATH) or "ip"
    try:
        ways = commands(request, ip)
    except ValueError as err:
        return {"error": str(err)}
    if not is_can(request["iface"], root):
        return {"error": "it is not plugged in"}
    said = ""
    for way in ways:
        for argv in way:
            try:
                done = run(argv, capture_output=True, text=True, timeout=5)
            except (OSError, subprocess.TimeoutExpired) as err:
                return {"error": f"could not run ip: {err.__class__.__name__}"}
            if done.returncode:
                said = (done.stderr or done.stdout or "ip refused").strip()[:200]
                break
        else:
            return {"ok": True}
    return {"error": said}


def state(iface: str, run=subprocess.run) -> dict:
    """What the interface is set to now: {"up", "bitrate", "listen_only", "state", "tx", "rx"}. Empty when it is gone."""
    if not IFACE.fullmatch(iface):
        return {}
    try:
        done = run([shutil.which("ip", path=PATH) or "ip", "-details", "-json", "link", "show", "dev", iface], capture_output=True, text=True, timeout=5)
        row = json.loads(done.stdout or "[]")[0]
        data = (row.get("linkinfo") or {}).get("info_data") or {}
        count = data.get("berr_counter") or {}
        return {"up": "UP" in (row.get("flags") or []), "bitrate": int((data.get("bittiming") or {}).get("bitrate") or 0),
                "listen_only": "LISTEN-ONLY" in (data.get("ctrlmode") or []), "state": str(data.get("state") or ""),
                "tx": int(count.get("tx") or 0), "rx": int(count.get("rx") or 0)}
    except (OSError, ValueError, IndexError, AttributeError, TypeError, subprocess.TimeoutExpired):
        return {}


def serve(sock: socket.socket) -> None:
    """The helper: one JSON request in, one answer out, until the tool closes its end."""
    while True:
        data = sock.recv(4096)
        if not data:
            return
        try:
            request = json.loads(data)
            reply = act(request) if isinstance(request, dict) else {"error": "not a request"}
        except ValueError:
            reply = {"error": "not a request"}
        sock.send(json.dumps(reply).encode())


class Link:
    def __init__(self, sock: socket.socket) -> None:
        self.sock = sock
        self.lock = threading.Lock()
        sock.settimeout(30)

    def _ask(self, request: dict) -> None:
        with self.lock:
            try:
                self.sock.send(json.dumps(request).encode())
                reply = json.loads(self.sock.recv(4096) or b"{}")
            except (OSError, ValueError) as err:
                raise LinkError("The part of this tool that switches the adapter on has stopped. Restart the tool.") from err
        if not reply.get("ok"):
            raise LinkError(f"The adapter could not be switched on ({reply.get('error', 'refused')}). Pull it out and plug it back in.")

    def up(self, iface: str, bitrate: int, listen_only: bool = True, one_shot: bool = False) -> None:
        self._ask({"op": "up", "iface": iface, "bitrate": bitrate, "listen_only": listen_only, "one_shot": one_shot})

    def down(self, iface: str) -> None:
        self._ask({"op": "down", "iface": iface})


def has_capability(status: str = "/proc/self/status") -> bool:
    try:
        m = re.search(r"^CapEff:\s*([0-9a-f]+)", Path(status).read_text(), re.M)
    except OSError:
        return False
    return bool(m and int(m[1], 16) >> CAP_NET_ADMIN & 1)


def drop_capabilities() -> None:
    """Give up every capability this process has, for good."""
    libc = ctypes.CDLL(None, use_errno=True)

    class Header(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int)]

    class Data(ctypes.Structure):
        _fields_ = [("effective", ctypes.c_uint32), ("permitted", ctypes.c_uint32), ("inheritable", ctypes.c_uint32)]

    libc.prctl(47, 4, 0, 0, 0)  # PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL: children start without them too
    header, data = Header(0x20080522, 0), (Data * 2)()  # _LINUX_CAPABILITY_VERSION_3, this process, nothing
    if libc.capset(ctypes.byref(header), ctypes.byref(data)):
        raise OSError(ctypes.get_errno(), "could not give up the capability")


def start() -> Link | None:
    """Fork the helper. Call it first thing, before any thread is made. None where the right is missing."""
    if not has_capability():
        return None
    ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    if os.fork() == 0:
        ours.close()
        try:
            serve(theirs)
        finally:
            os._exit(0)
    theirs.close()
    drop_capabilities()
    return Link(ours)
