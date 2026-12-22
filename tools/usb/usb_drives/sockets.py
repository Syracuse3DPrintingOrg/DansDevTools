"""The picture of the device's USB sockets, and which of the kernel's ports is which.

A Raspberry Pi 4 has two USB 3 sockets and two USB 2 ones, all behind one chip.
The kernel numbers its ports, and nothing in sysfs says which number is which
socket. The numbers here for a Pi 4 are the usual ones and are shown as not
checked until a person has gone round the sockets once ("Check the Sockets"):
then what was seen is kept, whatever the board.

A USB 3 socket is two ports to the kernel, one on the USB 2 side and one on the
USB 3 side (1-1.2 and 2-2). A device is in whichever of the two it runs on.
"""

from __future__ import annotations

import re
from pathlib import Path

PORT = re.compile(r"^[0-9]{1,3}-[0-9]{1,2}(\.[0-9]{1,2}){0,6}$")

# Seen from the sockets' side with the board lying on its feet, left to right, top to bottom.
BOARDS = {
    "Raspberry Pi 4 Model B": {"name": "Raspberry Pi 4", "ethernet": "right", "power": 1200, "sockets": [
        {"id": "a", "name": "Upper USB 2 socket", "col": 0, "row": 0, "blue": False, "ports": ["1-1.3"]},
        {"id": "b", "name": "Lower USB 2 socket", "col": 0, "row": 1, "blue": False, "ports": ["1-1.4"]},
        {"id": "c", "name": "Upper USB 3 socket", "col": 1, "row": 0, "blue": True, "ports": ["1-1.1", "2-1"]},
        {"id": "d", "name": "Lower USB 3 socket", "col": 1, "row": 1, "blue": True, "ports": ["1-1.2", "2-2"]}]},
    "Raspberry Pi 5 Model B": {"name": "Raspberry Pi 5", "ethernet": "left", "power": 1600, "sockets": [
        {"id": "a", "name": "Upper USB 3 socket", "col": 1, "row": 0, "blue": True, "ports": []},
        {"id": "b", "name": "Lower USB 3 socket", "col": 1, "row": 1, "blue": True, "ports": []},
        {"id": "c", "name": "Upper USB 2 socket", "col": 2, "row": 0, "blue": False, "ports": []},
        {"id": "d", "name": "Lower USB 2 socket", "col": 2, "row": 1, "blue": False, "ports": []}]},
}


def model(root: Path = Path("/proc/device-tree")) -> str:
    try:
        return (root / "model").read_bytes()[:100].decode("ascii", "replace").strip("\0 \n")
    except OSError:
        return ""


def board(name: str, learned: dict | None = None) -> dict:
    """{"name", "sockets", "checked", "power"} for this device. No sockets when the board is not one that is drawn."""
    found = next((b for key, b in BOARDS.items() if name.startswith(key)), None)
    if not found:
        return {"name": name, "sockets": [], "checked": True, "power": 0, "ethernet": ""}
    sockets = [{**s, "ports": list(s["ports"])} for s in found["sockets"]]
    learned = {k: [p for p in v if isinstance(p, str) and PORT.match(p)] for k, v in (learned or {}).items() if isinstance(v, list)}
    if learned:
        said = {p for ports in learned.values() for p in ports}
        for s in sockets:
            s["ports"] = learned.get(s["id"]) or [p for p in s["ports"] if p not in said]
    return {**found, "sockets": sockets, "checked": all(learned.get(s["id"]) for s in sockets)}


def pair(path: str) -> list[str]:
    """A device's port and the other half of the same socket, where the numbers run alike: on a Pi 4, 1-1.2 and 2-2."""
    m = re.match(r"^1-1\.([1-4])$", path) or re.match(r"^2-([1-4])$", path)
    return [f"1-1.{m[1]}", f"2-{m[1]}"] if m else [path]


def place(picture: dict, path: str) -> tuple[str, bool]:
    """(the socket a device is in, whether it is in it directly rather than on a hub)."""
    for s in picture["sockets"]:
        for port in s["ports"]:
            if path == port:
                return s["id"], True
            if path.startswith(port + "."):
                return s["id"], False
    return "", False


def inside(d: dict, picture: dict) -> bool:
    """The hub that is part of the board, which is nothing a person plugged in."""
    return bool(d["ports"]) and any(p.startswith(d["path"] + ".") for s in picture["sockets"] for p in s["ports"])
