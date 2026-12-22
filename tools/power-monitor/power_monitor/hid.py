"""Gear on its own USB port that is a HID device: found in sysfs, and opened through /dev/hidraw to be used.

Standard library only. Nothing here opens a device to see what it is: its USB
id and its name are in /sys/class/hidraw. deploy/power-monitor.rules gives the
nodes of exactly these ids to this tool's group.

Where the USB ids come from (looked up December 2026):

| Id | What | Seen in |
|---|---|---|
| 2e3c:5558 | FNIRSI FNB58 | baryluk/fnirsi-usb-power-data-logger, khromov/fnirsi-reader, blakelton/FNIRSI-FNB-Web-Server, yeckel/OpenFNB58 |
| 2e3c:0049 | FNIRSI FNB48S and FNB48P | the first three, and LHX369963/fnb48s-cli |
| 0483:003a | FNIRSI FNB48 | the first three |
| 0483:003b | FNIRSI C1, and the FNAC-28 | the first three, and hello-world-dot-c/fnirsi-usb-power-meter |
| 5fc9:0063 | ChargerLAB POWER-Z KM003C | okhsunrog/km003c-protocol-research, and Linux's own powerz driver |
| 10c4:ea80 | Silicon Labs CP2110, in UNI-T's cable and in much else | ljakob/unit_ut61eplus, antoinecellerier/dmm-tools |
| 1a86:e429 | WCH CH9329, in UNI-T's newer cable | antoinecellerier/dmm-tools |
| 1a86:e729 | WCH CH9329, on some meters at 19200 baud | 1v14RK05/UT61E-Plus-USB-HID-Protocol |
| 0483:5750 | Atorch DL24 without a serial port. ST's example id, so its name has to say so too | sophusand/atorch-dl24p-python, FearTheDude/atorch-dl24p-web |

One review names 2e3c:5555 for a FNIRSI tester. No project that reads one has it, so it is not here.
"""

from __future__ import annotations

import errno
import fcntl
import os
import re
import select
from pathlib import Path

from benchkit.ports import holder

DEV = Path("/dev")
SYS = Path("/sys")
USB = 3                    # bus type in a HID_ID
REPORT = 64

# (vendor, product): what reads it. `says` is what its own name has to match, for an id that other gear has too.
KNOWN = {
    (0x2E3C, 0x5558): {"type": "usbtester", "model": "fnb58"},
    (0x2E3C, 0x0049): {"type": "usbtester", "model": "fnb48s"},
    (0x0483, 0x003A): {"type": "usbtester", "model": "fnb48"},
    (0x0483, 0x003B): {"type": "usbtester", "model": "c1"},
    (0x5FC9, 0x0063): {"type": "usbtester", "model": "km003c"},
    (0x10C4, 0xEA80): {"type": "dmm", "model": "ut61eplus", "shared": True},
    (0x1A86, 0xE429): {"type": "dmm", "model": "ut61eplus", "shared": True},
    (0x1A86, 0xE729): {"type": "dmm", "model": "ut61eplus", "shared": True},
    (0x0483, 0x5750): {"type": "eload", "model": "dl24-usb", "says": r"atorch|dl24|bw150"},
}
# HIDIOCSFEATURE(len) from linux/hidraw.h: _IOC(READ | WRITE, 'H', 0x06, len).
SET_FEATURE = (3 << 30) | (ord("H") << 8) | 0x06


class HidError(OSError):
    """A HID device is not there, went away, or cannot be opened. The text is what words.plain() knows."""


def _fields(text: str) -> dict[str, str]:
    return dict(line.split("=", 1) for line in text.splitlines()[:40] if "=" in line)


def known_id(vendor: int, product: int, name: str = "") -> dict | None:
    """What reads a USB id, or None. An id that other gear has too counts only when its name fits."""
    gear = KNOWN.get((vendor, product))
    if gear and gear.get("says") and not re.search(gear["says"], name, re.I):
        return None
    return gear


def devices(dev: Path = DEV, sys: Path = SYS) -> list[dict]:
    """The HID gear this tool can read, plugged in now: {"path", "vendor", "product", "name", "serial", "place", "type", "model", "which"}.

    Read from sysfs. Opens none. `which` tells it from another of its kind: its serial number, or the USB port it is on
    when it has none (or shares one with its twin). It is blank while there is only one, so it may move to another port.
    """
    out = []
    try:
        nodes = sorted((sys / "class/hidraw").iterdir(), key=lambda p: (len(p.name), p.name))
    except OSError:
        return []
    for node in nodes[:64]:
        if not re.fullmatch(r"hidraw\d{1,3}", node.name):
            continue
        try:
            about = _fields((node / "device/uevent").read_text(errors="replace")[:4000])
            bus, vendor, product = (int(x, 16) for x in about["HID_ID"].split(":"))
        except (OSError, KeyError, ValueError):
            continue
        name = re.sub(r"[^\x20-\x7e]", "", about.get("HID_NAME", "")).strip()[:80]
        gear = known_id(vendor, product, name) if bus == USB else None
        if gear is None:
            continue
        out.append({"path": str(dev / node.name), "vendor": vendor, "product": product, "name": name,
                    "serial": re.sub(r"[^\x20-\x7e]", "", about.get("HID_UNIQ", "")).strip()[:64],
                    "place": re.sub(r"[^\x20-\x7e]", "", about.get("HID_PHYS", "").split("/")[0]).strip()[:80],
                    "type": gear["type"], "model": gear["model"], "shared": bool(gear.get("shared"))})
    for one in out:
        twins = [o for o in out if o is not one and (o["vendor"], o["product"]) == (one["vendor"], one["product"])]
        same = any(o["serial"] == one["serial"] for o in twins)
        one["which"] = one["serial"] if one["serial"] and not same else one["place"] if twins else ""
    return out


def pick(found: list[dict], kind: str, model: str, which: str = "") -> dict | None:
    """The device a source means. Without `which` it is the first of its model that no other program has."""
    mine = [d for d in found if d["type"] == kind and d["model"] == model]
    if which:
        return next((d for d in mine if which in (d["serial"], d["place"])), None)
    return next((d for d in mine if not holder(d["path"])), mine[0] if mine else None)


class HidPort:
    """One open HID device. Reports go out as they are written and come in one at a time."""

    def __init__(self, path: str) -> None:
        self.path = path
        who = holder(path)
        if who:
            raise HidError(f"port in use by {who}")
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError as err:
            if err.errno in (errno.ENOENT, errno.ENODEV, errno.ENXIO):
                raise HidError("The device is not plugged in") from err
            raise HidError(f"Could not open {path}: {err}") from err
        try:
            # hidraw lets any number of programs in at once, and each reads the others' answers. The lock is what the
            # serial ports here use, so benchkit.ports can say who has it.
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as err:
            os.close(self.fd)
            raise HidError(f"Another source has {path} open: Resource busy") from err

    @staticmethod
    def _lost(err: OSError) -> HidError:
        if err.errno in (errno.ENODEV, errno.EIO, errno.EPIPE, errno.ESHUTDOWN, errno.EPROTO, errno.ENXIO):
            return HidError("The device was unplugged")
        return HidError(f"no answer over USB: {err}")

    def write(self, data: bytes, report: int = 0) -> None:
        """Send one output report. `report` is its number, 0 for a device that does not number them."""
        try:
            os.write(self.fd, bytes([report]) + data)
        except OSError as err:
            raise self._lost(err) from err

    def feature(self, data: bytes) -> None:
        """Set a feature report. Its first byte is the report's number."""
        try:
            fcntl.ioctl(self.fd, SET_FEATURE | (len(data) << 16), bytearray(data))
        except OSError as err:
            raise self._lost(err) from err

    def read(self, timeout: float) -> bytes:
        """The next report, or nothing when none came in time. One from a device that numbers them begins with its number."""
        try:
            ready, _, _ = select.select([self.fd], [], [], max(0.0, timeout))
            return os.read(self.fd, REPORT + 1) if ready else b""
        except BlockingIOError:
            return b""
        except OSError as err:
            raise self._lost(err) from err

    def close(self) -> None:
        try:
            os.close(self.fd)
        except OSError:
            pass
