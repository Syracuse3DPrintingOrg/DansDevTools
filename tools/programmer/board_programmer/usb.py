"""What is plugged in, from sysfs alone. Nothing here opens a port: reading a folder never restarts a board."""

from __future__ import annotations

import re
from pathlib import Path

from . import known

BOARD = re.compile(r"^[0-9]{1,3}-[0-9]{1,2}(\.[0-9]{1,2}){0,6}$")
TTY = re.compile(r"^tty(USB|ACM)[0-9]{1,3}$")
MAC = re.compile(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$")
# A drive this small on USB is a bootloader's, not a stick.
SMALL_DRIVE = 300_000_000


def _read(path: Path, limit: int = 200) -> str:
    try:
        with open(path, "rb") as f:
            raw = f.read(limit)
    except OSError:
        return ""
    # Descriptors are whatever the device says: shown to people, so printable text only.
    return "".join(c for c in raw.decode("utf-8", "replace") if c.isprintable() and c != "\ufffd").strip()[:80]


def _hex(path: Path) -> int:
    try:
        return int(_read(path) or "0", 16)
    except ValueError:
        return 0


def _names(folder: Path) -> list[str]:
    try:
        return sorted(p.name for p in folder.iterdir())
    except OSError:
        return []


def _interfaces(dev: Path) -> list[dict]:
    out = []
    for name in _names(dev):
        if not name.startswith(dev.name + ":"):
            continue
        at = dev / name
        ttys = [n for n in _names(at) + _names(at / "tty") if TTY.match(n)]
        disks = []
        for host in _names(at):
            if host.startswith("host"):
                disks += [p.name for p in (at / host).glob("target*/*/block/*") if re.match(r"^sd[a-z]{1,2}$", p.name)]
        out.append({"class": _hex(at / "bInterfaceClass"), "ttys": ttys, "disks": disks})
    return out


def scan(sys_root: Path = Path("/sys"), dev_root: Path = Path("/dev")) -> tuple[list[dict], list[dict]]:
    """(boards, everything else on USB). A board has the shape classify() gives it."""
    boards, others = [], []
    base = sys_root / "bus/usb/devices"
    for name in _names(base):
        if not BOARD.match(name):
            continue
        dev = base / name
        vid, pid = _hex(dev / "idVendor"), _hex(dev / "idProduct")
        if not vid or _hex(dev / "bDeviceClass") == 9:   # hubs
            continue
        faces = _interfaces(dev)
        raw = {"path": name, "vid": vid, "pid": pid, "maker": _read(dev / "manufacturer"), "product": _read(dev / "product"),
               "serial": _read(dev / "serial"), "bus": int(_read(dev / "busnum") or 0), "dev": int(_read(dev / "devnum") or 0),
               "ttys": [t for f in faces for t in f["ttys"]], "disks": [], "nodes": []}
        for disk in dict.fromkeys(d for f in faces for d in f["disks"]):
            size = _read(sys_root / "class/block" / disk / "size")
            if size.isdecimal() and 0 < int(size) * 512 <= SMALL_DRIVE:
                raw["disks"].append(disk)
        # Device numbers, to ask who has them open: the serial ports, the raw USB device and the drive.
        raw["nodes"] = [n for n in ([_read(sys_root / "class/tty" / t / "dev") for t in raw["ttys"]] + [_read(dev / "dev")]
                                    + [_read(sys_root / "class/block" / d / "dev") for d in raw["disks"]]) if re.match(r"^[0-9]+:[0-9]+$", n)]
        raw["ports"] = [str(dev_root / t) for t in raw["ttys"]]
        board = classify(raw)
        (boards if board else others).append(board or {"name": " ".join(x for x in (raw["maker"], raw["product"]) if x) or "USB device",
                                                       "usb": f"{vid:04x}:{pid:04x}", "path": name})
    return boards, others


def classify(raw: dict) -> dict | None:
    """A board in words, or None when a USB device is not one."""
    vid, pid = raw["vid"], raw["pid"]
    hit = known.usb(vid, pid)
    name, kind, extra = hit if hit else ("", "", {})
    maker = known.UF2_VENDORS.get(vid, "")
    if raw["disks"] and kind not in ("pico",) and maker and not (vid == 0x239A and pid & 0x8000):
        name, kind, extra = f"{raw['product'] or maker + ' board'} in its bootloader", "uf2", {}
    elif not hit and vid == 0x239A:
        name, kind, extra = f"{raw['product'] or 'Adafruit board'}", "named", {"with": "its bootloader: tap RESET twice, and it shows up as a drive"}
    elif not hit and raw["ttys"]:
        # A serial port nobody has a name for can still be listened to, and asked.
        name, kind = raw["product"] or raw["maker"] or "USB serial port", "uart"
    if not kind:
        return None
    ports = raw["ports"]
    if kind == "uart" and not ports:
        return None
    serial = raw["serial"]
    # Told apart from the next board in the same socket: by its own serial number where the board has
    # one, by the plugging in where it is only the adapter that is known.
    own = serial if kind != "uart" and serial and not (kind == "pico" and vid == 0x2E8A and pid == 0x0003) else ""
    return {"path": raw["path"], "usb": f"{vid:04x}:{pid:04x}", "name": name, "kind": kind, "chips": list(extra.get("chips", [])),
            "maker": raw["maker"], "product": raw["product"], "serial": serial, "ports": ports, "disk": raw["disks"][0] if raw["disks"] else "",
            "bus": raw["bus"], "dev": raw["dev"], "nodes": raw["nodes"], "extra": extra, "identity": [vid, own or raw["dev"], own and 1],
            "mac": serial if kind == "esp" and MAC.match(serial) else ""}
