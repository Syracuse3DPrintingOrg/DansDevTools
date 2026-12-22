"""Switches a CAN interface on at a bitrate, which needs the right to change network settings.

Only a small helper process has that right (CAP_NET_ADMIN), and it does two
fixed things to interfaces that are CAN: on, at a bitrate from a list,
listen-only or not, and off. start() forks it before anything else runs and
then gives the right up in this process, the one that answers web requests,
so nothing that gets into the page can touch another network interface.

Without the capability (a machine where the tool runs by hand) start()
returns None and CAN interfaces are used as they are found.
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

IFACE = re.compile(r"(can|slcan)[0-9]{1,2}")
BITRATES = (10000, 20000, 33333, 50000, 83333, 100000, 125000, 250000, 500000, 800000, 1000000)
DATA_BITRATES = (1000000, 2000000, 4000000, 5000000, 8000000)
CAP_NET_ADMIN = 12


class LinkError(OSError):
    pass


def commands(request: dict, ip: str = "ip") -> list[list[str]]:
    """The ip commands for a request. Raises ValueError on anything that is not one of the two."""
    iface = request.get("iface")
    if not isinstance(iface, str) or not IFACE.fullmatch(iface):
        raise ValueError("not a CAN interface")
    off = [ip, "link", "set", iface, "down"]
    if request.get("op") == "down":
        return [off]
    if request.get("op") != "up" or request.get("bitrate") not in BITRATES:
        raise ValueError("up needs a bitrate from the list")
    setup = [ip, "link", "set", iface, "type", "can", "bitrate", str(request["bitrate"])]
    data = request.get("data_bitrate") or 0
    if data:
        if data not in DATA_BITRATES:
            raise ValueError("the data bitrate is not one from the list")
        setup += ["dbitrate", str(data), "fd", "on"]
    setup += ["listen-only", "off" if request.get("listen_only") is False else "on", "restart-ms", "100"]
    return [off, setup, [ip, "link", "set", iface, "up"]]


def is_can(iface: str, root: Path = Path("/")) -> bool:
    try:
        return (root / "sys/class/net" / iface / "type").read_text().strip() == "280"  # ARPHRD_CAN
    except OSError:
        return False


def act(request: dict, run=subprocess.run, root: Path = Path("/")) -> dict:
    try:
        ip = shutil.which("ip", path="/usr/sbin:/sbin:/usr/bin:/bin") or "ip"
        todo = commands(request, ip)
    except ValueError as err:
        return {"error": str(err)}
    if not is_can(request["iface"], root):
        return {"error": f"{request['iface']} does not exist"}
    for argv in todo:
        try:
            done = run(argv, capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.TimeoutExpired) as err:
            return {"error": f"could not run ip: {err.__class__.__name__}"}
        if done.returncode:
            return {"error": (done.stderr or done.stdout or "ip refused").strip()[:200]}
    return {"ok": True}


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
        sock.settimeout(20)

    def _ask(self, request: dict) -> None:
        with self.lock:
            try:
                self.sock.send(json.dumps(request).encode())
                reply = json.loads(self.sock.recv(4096) or b"{}")
            except (OSError, ValueError) as err:
                raise LinkError("the helper that switches CAN interfaces has stopped; restart this tool") from err
        if not reply.get("ok"):
            raise LinkError(f"{request['iface']}: {reply.get('error', 'refused')}")

    def up(self, iface: str, bitrate: int, listen_only: bool = True, data_bitrate: int = 0) -> None:
        self._ask({"op": "up", "iface": iface, "bitrate": bitrate, "listen_only": listen_only,
                   "data_bitrate": data_bitrate})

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
    """Fork the helper. Call it first thing, before any thread is made."""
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
