"""What is plugged in, from sysfs alone. Nothing here opens a port.

| USB id    | Who                                                                     | Source |
|-----------|-------------------------------------------------------------------------|--------|
| 0483:5740 | NanoVNA, -H, -H4, -F, tinySA, and every other STM32 with a serial port   | usbcfg.c of ttrftech/NanoVNA, DiSlord/NanoVNA-D, erikkaashoek/tinySA |
| 04b4:0008 | NanoVNA V2 (S-A-A-2), V2 Plus4, LiteVNA                                  | NanoVNA V2 user manual; NanoVNA-Saver, Hardware.py |
| 1781:0a44 | tinySA Ultra from firmware 1.4-273                                       | tinySA usbcfg.c and wiki, USB Interface |

The first is shared by thousands of boards. The name the device gives itself tells the newer firmware apart
("NanoVNA-H4", "tinySA4"). The original firmware only says "ChibiOS/RT Virtual COM Port", and then a person decides
whether to ask it, since asking means opening the port.
"""

from __future__ import annotations

import re
from pathlib import Path

DEVICE = re.compile(r"^[0-9]{1,3}-[0-9]{1,2}(\.[0-9]{1,2}){0,6}$")
TTY = re.compile(r"^tty(ACM|USB)[0-9]{1,3}$")


def _read(path: Path) -> str:
    try:
        with open(path, "rb") as f:
            raw = f.read(200)
    except OSError:
        return ""
    return "".join(c for c in raw.decode("utf-8", "replace") if c.isprintable() and c != "\ufffd").strip()[:80]


def _names(folder: Path) -> list[str]:
    try:
        return sorted(p.name for p in folder.iterdir())
    except OSError:
        return []


def family(vid: str, pid: str, product: str, maker: str) -> tuple[str, bool]:
    """(vna, v2 or sa, whether that is certain). ("", False) is no analyzer at all."""
    said = f"{maker} {product}".lower()
    if (vid, pid) == ("04b4", "0008"):
        return "v2", True
    if (vid, pid) == ("1781", "0a44") or "tinysa" in said:
        return "sa", True
    if (vid, pid) == ("0483", "5740") or "nanovna" in said:
        if "nanovna" in said:
            return "vna", True
        if "chibios" in said or "virtual com" in said or not product:
            return "vna", False                       # one shell for both kinds: asking tells which
        return "", False                              # it says what it is, and it is something else
    return "", False


def scan(sys_root: Path = Path("/sys"), dev_root: Path = Path("/dev")) -> list[dict]:
    """[{"id", "port", "family", "sure", "name", "serial", "usb"}], one for each analyzer or what could be one."""
    out = []
    base = sys_root / "bus/usb/devices"
    for name in _names(base):
        if not DEVICE.match(name):
            continue
        dev = base / name
        vid, pid = _read(dev / "idVendor").lower(), _read(dev / "idProduct").lower()
        product, maker = _read(dev / "product"), _read(dev / "manufacturer")
        what, sure = family(vid, pid, product, maker)
        if not what:
            continue
        ttys = [t for face in _names(dev) if face.startswith(name + ":") for t in _names(dev / face) + _names(dev / face / "tty") if TTY.match(t)]
        if not ttys:
            continue
        serial = _read(dev / "serial")
        out.append({"id": f"{name}/{_read(dev / 'devnum')}", "port": str(dev_root / ttys[0]), "family": what, "sure": sure, "name": product or maker or "USB serial port",
                    "serial": "" if serial in ("000", "0", "400") else serial, "usb": f"{vid}:{pid}"})
    return out[:16]
