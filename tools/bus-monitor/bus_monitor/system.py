"""What this device has: serial ports with their USB ids, I2C and SPI buses, CAN interfaces,
1-Wire devices, which tester it is, and which adapters suit each kind of source.

Everything is read from /dev, /sys and /proc under `root`, so tests can point
it at a folder of fake files.
"""

from __future__ import annotations

import os
import socket
from pathlib import Path

from benchkit import hardware

from .config import SCHEMA

TESTERS = [("Raspberry Pi 5", "pi5"), ("Raspberry Pi 4", "pi4"), ("Compute Module 5", "cm5"),
           ("Zero 2", "pi-zero-2w")]


def _read(path: Path, limit: int = 200) -> str:
    try:
        return path.read_text(errors="replace")[:limit].strip().strip("\x00")
    except OSError:
        return ""


def tester_id(root: Path = Path("/")) -> tuple[str, str]:
    model = _read(root / "proc/device-tree/model")
    for text, tid in TESTERS:
        if text in model:
            return tid, model
    return "linux-pc", model or "Linux computer"


def address() -> dict:
    """This device's host name and the IPv4 address of its default route (an empty string offline).

    Connecting a UDP socket only picks the route; nothing is sent."""
    ip = ""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
    except OSError:
        pass
    return {"hostname": socket.gethostname()[:64], "address": "" if ip.startswith("127.") or ip == "0.0.0.0" else ip}


def usb_info(tty: str, root: Path = Path("/")) -> dict:
    """USB vendor, product and names for a tty such as ttyUSB0, from sysfs."""
    dev = root / "sys/class/tty" / tty / "device"
    try:
        here = dev.resolve()
    except OSError:
        return {}
    for _ in range(6):
        if (here / "idVendor").exists():
            return {"usb": f"{_read(here / 'idVendor')}:{_read(here / 'idProduct')}".lower(),
                    "manufacturer": _read(here / "manufacturer"), "product": _read(here / "product"),
                    "serial": _read(here / "serial")}
        if here.parent == here:
            break
        here = here.parent
    return {}


def serial_ports(root: Path = Path("/")) -> list[dict]:
    """Ports a serial source can open: adapters by id first, then UARTs and ports not listed by id."""
    out = []
    seen = set()
    by_id = root / "dev/serial/by-id"
    if by_id.is_dir():
        for link in sorted(by_id.iterdir()):
            target = os.path.basename(os.path.realpath(link)) if link.is_symlink() else link.name
            seen.add(target)
            out.append({"path": f"/dev/serial/by-id/{link.name}", "device": f"/dev/{target}",
                        **usb_info(target, root)})
    dev = root / "dev"
    for pattern in ("ttyUSB*", "ttyACM*", "ttyAMA*", "ttyS0"):
        for path in sorted(dev.glob(pattern)) if dev.is_dir() else []:
            if path.name in seen:
                continue
            out.append({"path": f"/dev/{path.name}", "device": f"/dev/{path.name}", **usb_info(path.name, root)})
    return out[:64]


def buses(root: Path = Path("/")) -> dict:
    dev = root / "dev"
    net = root / "sys/class/net"
    cans = []
    if net.is_dir():
        for iface in sorted(net.iterdir()):
            if _read(iface / "type") == "280":  # ARPHRD_CAN
                cans.append({"name": iface.name, "state": _read(iface / "operstate")})
    w1 = root / "sys/bus/w1/devices"
    return {
        "serial": serial_ports(root),
        "i2c": [f"/dev/{p.name}" for p in sorted(dev.glob("i2c-*"))] if dev.is_dir() else [],
        "spi": [f"/dev/{p.name}" for p in sorted(dev.glob("spidev*"))] if dev.is_dir() else [],
        "can": cans,
        # A pin with nothing on it makes the kernel find sensors of family 00, which does not exist.
        "one_wire": [p.name for p in sorted(w1.iterdir()) if not p.name.startswith(("w1_bus", "00-"))] if w1.is_dir() else [],
    }


# USB serial chips by vendor and product (or vendor alone): what they are, and what they are usually part of.
CHIPS = {
    "0403:6001": ("FTDI FT232R", ""), "0403:6010": ("FTDI FT2232", ""), "0403:6011": ("FTDI FT4232", ""),
    "0403:6014": ("FTDI FT232H", ""), "0403:6015": ("FTDI FT-X", ""), "1a86:7523": ("CH340", ""),
    "1a86:5523": ("CH341", ""), "1a86:55d3": ("CH343", ""), "1a86:55d4": ("CH9102", "board"),
    "10c4:ea60": ("CP210x", ""), "067b:2303": ("PL2303", ""), "04e2:1410": ("XR21V1410", ""),
    "1546": ("u-blox", "gps"), "303a": ("ESP32", "board"), "2341": ("Arduino", "board"), "2e8a": ("Raspberry Pi Pico", "board"),
    "239a": ("Adafruit", "board"),
}


def port_title(p: dict) -> tuple[str, str]:
    """A serial port in words, and what it probably is: board, gps, solar, or empty for a plain adapter."""
    usb = p.get("usb", "")
    product = (p.get("product") or "").strip()
    chip, guess = CHIPS.get(usb) or CHIPS.get(usb[:4]) or ("", "")
    if "ve direct" in product.lower() or "ve.direct" in product.lower():
        return "VE.Direct cable", "solar"
    if guess == "gps":
        return "GPS receiver (u-blox)", "gps"
    if guess == "board":
        return f"{chip} board", "board"
    if usb:
        return f"USB serial or RS-485 adapter ({chip or product or usb})"[:80], ""
    return "Serial pins on this device", ""


def found(root: Path = Path("/")) -> dict:
    """What is plugged in, from /sys and /dev alone. No port is opened."""
    has = buses(root)
    out = []
    for p in has["serial"]:
        title, guess = port_title(p)
        out.append({"path": p["path"], "device": p["device"], "title": title, "guess": guess, "usb": bool(p.get("usb")),
                    "serial": p.get("serial", "")})
    out.sort(key=lambda p: not p["usb"])
    # Bus 1 is the one on a Pi's header. The others go to its display, camera and HDMI sockets.
    i2c = sorted(has["i2c"], key=lambda b: (not b.endswith("-1"), len(b), b))
    return {**has, "serial": out, "i2c": i2c}


def usb_plugged(root: Path = Path("/")) -> set[str]:
    out = set()
    usb = root / "sys/bus/usb/devices"
    if usb.is_dir():
        for dev in usb.iterdir():
            vid, pid = _read(dev / "idVendor"), _read(dev / "idProduct")
            if vid and pid:
                out.add(f"{vid}:{pid}".lower())
    return out


def adapter_hints(root: Path = Path("/"), hw: dict | None = None) -> dict:
    """Per source type: the protocols it covers and the adapters for each on this tester."""
    hw = hw or hardware.load()
    tid, model = tester_id(root)
    plugged = usb_plugged(root)
    out = {}
    for kind, spec in SCHEMA.items():
        protos = []
        for pid in spec["protocols"]:
            p = hw["protocols"].get(pid)
            if not p:
                continue
            adapters = [{"id": key, "title": a["title"], "usb": a.get("usb", ""), "notes": a.get("notes", ""),
                         "onboard": bool(a.get("onboard")), "popular": bool(a.get("popular")),
                         "plugged": bool(a.get("usb")) and a.get("usb", "").lower() in plugged}
                        for key, a in hardware.adapters_for(hw, pid, tid)]
            protos.append({"id": pid, "title": p["title"], "notes": p.get("notes", ""), "adapters": adapters})
        out[kind] = protos
    return {"tester": tid, "model": model, "tester_title": hw["testers"].get(tid, {}).get("title", tid),
            "types": out}
