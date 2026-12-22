"""What is plugged in that can talk to a car, found without opening anything.

A CAN adapter with candleLight firmware shows as a network interface, and is known
by that. A CANable with the firmware it ships with and an ELM327 are serial ports.
An ELM327 hides behind the same USB chips as every other cable, so those are only
offered: a person says which one it is, because opening a port restarts some boards.
"""

from __future__ import annotations

import errno
import json
import os
import urllib.request
from pathlib import Path

from benchkit import ports

GS_USB = {"1d50:606f": "CANable or candleLight adapter", "1209:2323": "candleLight adapter", "1cd2:606f": "CANext FD adapter", "16d0:10b8": "ABE CANdebugger", "16d0:0f30": "Xylanta SAINT3 adapter",
          "1209:ca01": "CANnectivity adapter"}      # linux/drivers/net/can/usb/gs_usb.c
SLCAN = {"16d0:117e": "CANable 2.0", "ad50:60c4": "CANable"}                     # usbd_desc.c of both firmwares
ELM = ("obdlink", "vlinker", "elm327", "obd", "scantool")
CHIPS = {"0403:6001": "FTDI", "0403:6015": "FTDI", "0403:6010": "FTDI", "1a86:7523": "CH340", "1a86:55d4": "CH9102", "10c4:ea60": "CP210x", "067b:2303": "PL2303", "067b:23a3": "PL2303"}

# Looked up in December 2026: canable.io's maker and resellers, obdlink.com, vgatemall.com, eBay and Newegg.
PRICES_AS_OF = "December 2026"
PRICES = {"can": "$16 to $40", "cable": "about $10", "elm": "$30 to $60", "clone": "$10 to $25"}
SHOP = [
    {"id": "can", "title": "CAN adapter and cable", "best": True, "price": f"{PRICES['can']}, and {PRICES['cable']} for the cable", "for": "Cars from 2008 on, and many from 2003",
     "buy": "A CANable 2.0, or any adapter that says candleLight or gs_usb. Clones of it work. Add an OBD-II plug with bare wires.",
     "does": ["Everything in this tool, on the Bus page and address by address on Modules as well", "Fast enough for smooth charts"],
     "not": ["Cars from before CAN", "The names PCAN, Kvaser and \"USB-CAN Analyzer\" (a blue or clear case with a CH340) are other things and do not work here"]},
    {"id": "elm", "title": "OBD-II plug with an STN chip", "best": False, "price": PRICES["elm"], "for": "Every car since 1996",
     "buy": "An OBDLink SX or EX, or a vLinker FS, with a USB plug. Not the Bluetooth or Wi-Fi kind.",
     "does": ["Reads codes, live values and most modules", "The only way into cars from before CAN"], "not": ["The Bus page: it cannot keep up with a whole bus"]},
    {"id": "clone", "title": "ELM327 copy", "best": False, "price": PRICES["clone"], "for": "Reading codes now and then",
     "buy": "A blue or clear USB plug marked ELM327. The company that made the real chip closed in 2022, so nearly all of these are copies.",
     "does": ["Reads codes and a few live values"], "not": ["Many say version 1.5, which was never made, or 2.1, and do not know commands that a real one has. This tool checks, and says so", "Slow, and long answers can lose a part", "Often cannot reach the brakes or airbags"]},
]


def _read(path: Path) -> str:
    try:
        return path.read_text(errors="replace")[:200].strip()
    except OSError:
        return ""


def _usb(start: Path) -> dict:
    """The USB device a /sys entry belongs to."""
    try:
        here = start.resolve(strict=True)
    except OSError:
        return {}
    for _ in range(8):
        if (here / "idVendor").exists():
            return {"usb": f"{_read(here / 'idVendor')}:{_read(here / 'idProduct')}".lower(), "maker": _read(here / "manufacturer"), "product": _read(here / "product"), "serial": _read(here / "serial")}
        if here.parent == here:
            break
        here = here.parent
    return {}


def bus_monitor(iface: str, etc: Path) -> bool:
    """Whether Bus Monitor has a source on this interface. Asked on this device only."""
    try:
        port = int(json.loads((etc / "bus-monitor.json").read_text())["port"])
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/sources", timeout=1.5) as r:
            rows = json.loads(r.read(400_000)).get("sources", [])
        return any(s.get("type") == "can" and s.get("interface") == iface and s.get("enabled", True) for s in rows)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


class Gear:
    """The real thing. demo.Gear stands in for it."""

    demo = False

    def __init__(self, link=None, root: Path = Path("/"), etc: Path | None = None) -> None:
        self.link, self.root = link, root
        self.etc = etc or Path(os.environ.get("DDT_ETC", "/etc/ddt"))

    def found(self) -> list[dict]:
        out = []
        net = self.root / "sys/class/net"
        for path in sorted(net.iterdir()) if net.is_dir() else []:
            if _read(path / "type") != "280":
                continue
            usb = _usb(path / "device")
            out.append({"id": path.name, "kind": "can", "title": GS_USB.get(usb.get("usb", ""), "CAN adapter"), "text": f"Ready to use, as {path.name}", "sure": True, "busy": "", "path": path.name})
        dev = self.root / "dev"
        for pattern in ("ttyUSB*", "ttyACM*"):
            for path in sorted(dev.glob(pattern)) if dev.is_dir() else []:
                usb = _usb(self.root / "sys/class/tty" / path.name / "device")
                ident, product = usb.get("usb", ""), usb.get("product", "")
                row = {"id": path.name, "path": str(path), "busy": ports.holder(path)}
                if ident in SLCAN:
                    out.append({**row, "kind": "slcan", "title": SLCAN[ident], "text": "With the firmware it ships with. It works here, and nowhere else on this device.", "sure": True})
                elif ident in GS_USB:
                    continue
                elif any(x in f"{product} {usb.get('maker', '')}".lower() for x in ELM):
                    out.append({**row, "kind": "elm", "title": product[:40], "text": "An OBD-II plug", "sure": True})
                elif ident in CHIPS:
                    out.append({**row, "kind": "elm", "title": f"USB serial adapter ({CHIPS[ident]})", "text": "It may be an ELM327, or a cable for something else. It is only asked when you say so.", "sure": False})
        return sorted(out, key=lambda a: (not a["sure"], a["kind"] == "elm", a["id"]))[:20]

    # Opening ---------------------------------------------------------------------------------

    def serial(self, path: str, speed: int):
        import serial

        ports.require_free(path)
        try:
            return serial.Serial(path, speed, timeout=0.1, write_timeout=2, exclusive=True)
        except serial.SerialException as err:
            code = getattr(err, "errno", None)
            if code in (errno.EACCES, errno.EPERM):
                raise OSError("This tool may not use that port. Reinstall it, so that it gets the right to.") from err
            if code in (errno.EBUSY, errno.EAGAIN) or "lock" in str(err).lower():
                raise OSError("Another program has that adapter open. Close it there first.") from err
            raise OSError("That adapter cannot be opened. Pull it out, plug it back in and try again.") from err

    def bus_monitor(self, iface: str) -> bool:
        return bus_monitor(iface, self.etc)

    def wire(self, row: dict):
        """The wires behind a CAN adapter."""
        if row["kind"] == "slcan":
            return SerialWire(self.serial(row["path"], 115200))
        return NetWire(row["path"], self.link)


class NetWire:
    """A CAN interface of the kernel. Every program can use it at once, but only one may choose its speed."""

    def __init__(self, iface: str, link) -> None:
        from . import canlink
        self.iface, self.link, self.canlink, self.ours = iface, link, canlink, False

    def state(self) -> dict:
        return self.canlink.state(self.iface)

    def can_set(self) -> bool:
        return self.link is not None

    def up(self, bitrate: int, listen_only: bool = True, one_shot: bool = False) -> None:
        self.link.up(self.iface, bitrate, listen_only, one_shot)
        self.ours = True

    def port(self):
        from .frames import SocketCan
        return SocketCan(self.iface)

    def trouble(self, speed: int) -> str:
        """Why nobody answers any more, when it is the adapter and not the car. Empty when the adapter is as it was set."""
        st = self.state()
        if not st:
            return "The CAN adapter was unplugged. Plug it back in and connect again."
        if st["state"] == "BUS-OFF":
            return "The adapter had too many errors on the car's wires and dropped off. Check the plug and the wires, then connect again."
        if not st["up"] or st["listen_only"] or st["bitrate"] != speed:
            return "Another program changed the adapter, and now it only listens or runs at another speed. Stop the CAN source in Bus Monitor, then connect again."
        return ""

    def close(self) -> None:
        """Off again, when it was this tool that switched it on: an adapter that is on acknowledges what the car says."""
        if self.ours:
            self.ours = False
            try:
                self.link.down(self.iface)
            except OSError:
                pass


class SerialWire:
    """A CANable with its own firmware: this tool has it alone, so its state is what was last set."""

    def __init__(self, serial_port) -> None:
        from .frames import Slcan
        self.hub, self.ours = Slcan(serial_port), True

    def state(self) -> dict:
        return {"up": False}

    def can_set(self) -> bool:
        return True

    def up(self, bitrate: int, listen_only: bool = True, one_shot: bool = False) -> None:
        self.hub.up(bitrate, listen_only, one_shot)

    def port(self):
        return self.hub.port()

    def trouble(self, speed: int) -> str:
        return self.hub.dead          # nobody else can have it

    def close(self) -> None:
        self.hub.close()
