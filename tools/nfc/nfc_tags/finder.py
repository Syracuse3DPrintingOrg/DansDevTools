"""Where a reader can be: on the I2C pins, or behind a USB serial adapter.

Neither says what it is by itself. The PN532's address on I2C, 0x24, is also one of the addresses of the most common
I/O expanders (PCF8574, MCP23017, TCA9555), and what this tool sends would switch their outputs. Opening a serial port
restarts many boards. So the first time, a person says that it is the reader, and it is remembered: for the pins until
something there turns out not to be one, and for an adapter as long as it has a serial number to know it by.
"""

from __future__ import annotations

import glob
import os
import re
from pathlib import Path

from benchkit import ports

from . import i2c
from .pn532 import ADDRESS, I2cLink, ReaderError, SerialLink, trouble

PORT = re.compile(r"^tty(USB|ACM)[0-9]{1,3}$")


def _read(path: Path) -> str:
    try:
        raw = path.read_bytes()[:200]
    except OSError:
        return ""
    return "".join(c for c in raw.decode("utf-8", "replace") if c.isprintable() and c != "\ufffd").strip()[:60]


class Finder:
    def __init__(self, sys_root: str = "/sys", dev: str = "/dev") -> None:
        self.sys, self.dev = Path(sys_root), Path(dev)

    def pins(self) -> dict:
        """{"on", "there", "says"}: whether I2C is on, and whether anything answers where a reader would."""
        path = i2c.header_bus(str(self.sys), str(self.dev))
        if not path:
            return {"on": False, "there": False, "says": "I2C is switched off on this device. It takes the line dtparam=i2c_arm=on in "
                    "/boot/firmware/config.txt and a restart. A reader on a USB serial adapter works without."}
        try:
            bus = i2c.Bus(path)
        except OSError as err:
            return {"on": False, "there": False, "says": str(trouble(err))}
        try:
            return {"on": True, "there": bus.answers(ADDRESS), "says": ""}
        except OSError as err:
            return {"on": True, "there": False, "says": str(trouble(err))}
        finally:
            bus.close()

    def adapters(self) -> list[dict]:
        """USB serial ports, by what the kernel knows of them. None is opened."""
        out = []
        for node in sorted(glob.glob(str(self.sys / "class/tty/tty*"))):
            name = Path(node).name
            if not PORT.match(name):
                continue
            at = Path(os.path.realpath(node)) / "device"
            usb = next((p for p in [at, *at.resolve().parents][:6] if (p / "idVendor").exists()), None)
            if usb is None:
                continue
            serial = _read(usb / "serial")
            path = str(self.dev / name)
            by = ports.holder(path)
            title = _read(usb / "product") or _read(usb / "manufacturer") or "USB serial adapter"
            out.append({"id": f"usb:{_read(usb / 'idVendor')}:{_read(usb / 'idProduct')}:{serial or usb.name}", "title": title, "port": name,
                        "by": by, "sure": bool(serial)})
        return out

    def open(self, ident: str):
        """A link to the reader that was chosen."""
        if ident == "i2c":
            path = i2c.header_bus(str(self.sys), str(self.dev))
            if not path:
                raise ReaderError("I2C is switched off on this device.", gone=True)
            try:
                return I2cLink(i2c.Bus(path))
            except OSError as err:
                raise trouble(err) from None
        found = next((a for a in self.adapters() if a["id"] == ident), None)
        if not found:
            raise ReaderError("That adapter is not plugged in any more.", gone=True)
        if found["by"]:
            raise ReaderError(f"{found['by']} is using this adapter. Stop it there first.")
        import serial
        try:
            return SerialLink(serial.Serial(str(self.dev / found["port"]), 115200, timeout=0.05, write_timeout=1, exclusive=True))
        except (OSError, ValueError) as err:
            if getattr(err, "errno", None) in (1, 13):
                raise ReaderError("This tool is not allowed to open that adapter. Its user needs the dialout group.") from None
            raise ReaderError("That adapter could not be opened. Another program may be using it.") from None
