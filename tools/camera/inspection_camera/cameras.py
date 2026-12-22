"""Which of the /dev/video nodes are cameras.

A Raspberry Pi has a dozen that are codecs and image processors, and some of
those say "video capture" like a camera does. A USB camera brings a second node
that carries only data about its frames. What a node is comes from its own
answer (VIDIOC_QUERYCAP) and the bus it is on, and a node is asked once: again
only when it was plugged in anew.
"""

from __future__ import annotations

import errno
import os
import re
from pathlib import Path

from benchkit import ports

from . import v4l2

# Processors that take frames from memory, by driver or name. None of them has a lens.
PROCESSORS = ("bcm2835-codec", "bcm2835-isp", "rpi-hevc-dec", "rpivid", "pispbe", "rp1-cfe", "unicam", "hantro", "rkvdec", "rockchip-rga")
# What can sit on no USB port and still show a picture.
VIRTUAL = ("v4l2 loopback", "vivid")
# What this tool can turn into a picture for the page, the cheapest first.
FORMATS = ("MJPG", "JPEG", "YUYV", "UYVY", "NV12", "GREY")
# The size of picture that small thermal cameras offer: a grey picture above, and below it numbers that are no picture.
THERMAL = (256, 384)


# FLIR's compact cameras are a webcam too, whose picture is their own screen. It is shown when somebody chooses it, never
# by itself: while it runs, the Thermal Camera tool cannot have the camera.
HEAT = ("09cb-100b",)


def is_heat(camera: dict) -> bool:
    return camera["model"].startswith(HEAT)


def is_camera(about: dict) -> bool:
    """Whether a node's answer to QUERYCAP is a camera's."""
    caps, names = about["caps"], (about["driver"].lower(), about["card"].lower())
    if not caps & v4l2.CAP_CAPTURE or not caps & v4l2.CAP_STREAMING:
        return False
    if caps & (v4l2.CAP_M2M | v4l2.CAP_M2M_MPLANE | v4l2.CAP_META | v4l2.CAP_OUTPUT | v4l2.CAP_OUTPUT_MPLANE):
        return False
    if any(n.startswith(p) for n in names for p in PROCESSORS):
        return False
    return about["bus"].lower().startswith(("usb", "pci")) or names[0] in VIRTUAL


def _read(path: Path) -> str:
    try:
        return path.read_text(errors="replace").strip()[:120]
    except OSError:
        return ""


def _word(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40]


class Finder:
    """The cameras plugged in now. `find()` is cheap when nothing has changed."""

    def __init__(self, sys: Path = Path("/sys/class/video4linux"), dev: Path = Path("/dev"), open_=v4l2.Device) -> None:
        self.sys, self.dev, self.open = sys, dev, open_
        self.known: dict[tuple, dict | None] = {}

    def open_device(self, camera: dict) -> v4l2.Device:
        return self.open(camera["path"])

    def find(self) -> list[dict]:
        out, seen = [], {}
        try:
            nodes = sorted((p for p in self.sys.iterdir() if re.fullmatch(r"video\d{1,3}", p.name)), key=lambda p: int(p.name[5:]))
        except OSError:
            nodes = []
        for node in nodes[:64]:
            try:
                st = os.stat(node)
            except OSError:
                continue
            key = (node.name, st.st_ino, st.st_ctime_ns)      # a camera plugged in again has a new folder under the old name
            found = self.known[key] if key in self.known else self._ask(node)
            if found is None or not found.get("again"):
                seen[key] = found
            if found:
                out.append(found)
        self.known = seen
        twice = [c["id"] for c in out]
        for n, c in enumerate(out):       # two of one model with no serial number, on ports that could not be told
            if twice.index(c["id"]) != n:
                c["id"] = f"{c['id'][:50]}-{c['node']}"
        return out

    def _ask(self, node: Path) -> dict | None:
        name = _read(node / "name")
        if any(name.lower().startswith(p) for p in PROCESSORS):
            return None
        path = self.dev / node.name
        about, why, again = None, "", False
        try:
            d = self.open(str(path))
            try:
                about = d.about()
                if is_camera(about) and any((f["w"], f["h"]) == THERMAL for f in d.formats()):
                    why = "It is a thermal camera: half of its picture is temperatures. The Thermal Camera tool shows them."
            finally:
                d.close()
        except PermissionError:
            again = True
            why = "This tool is not allowed to open it. It has to be in the video group: install the tool again from the DDT console."
        except OSError as err:
            if err.errno in (errno.ENOENT, errno.ENODEV, errno.ENXIO):
                return None
            again = True
            why = "It does not answer. Unplug it and plug it in again."
        if about and not is_camera(about):
            return None
        usb = self._usb(node)
        if not about and not usb:
            return None                    # not a USB device, and it would not say what it is
        title = " ".join(x for x in (usb.get("maker"), usb.get("product")) if x) or (about or {}).get("card") or name or "Camera"
        if usb.get("maker") and usb.get("product", "").lower().startswith(usb["maker"].lower()):
            title = usb["product"]
        model = "-".join(x for x in (usb.get("ids"), _word(usb.get("serial", ""))) if x) or _word(title)
        return {"id": "-".join(x for x in (model, _word(usb.get("port", ""))) if x)[:80], "model": model, "title": title[:60],
                "path": str(path), "node": node.name, "port": usb.get("port", ""), "why": why, "again": again}

    @staticmethod
    def _usb(node: Path) -> dict:
        """The USB device a node belongs to: the first folder upwards that has a vendor number."""
        try:
            at = (node / "device").resolve(strict=True)
        except OSError:
            return {}
        for p in [at, *at.parents][:6]:
            vendor = _read(p / "idVendor")
            if vendor:
                return {"ids": f"{vendor}-{_read(p / 'idProduct')}", "maker": _read(p / "manufacturer"), "product": _read(p / "product"),
                        "serial": _read(p / "serial"), "port": p.name}
        return {}


def holder(path: str) -> str:
    """The title of the DDT tool that holds this camera, "another program", or ""."""
    return ports.holder(path)
