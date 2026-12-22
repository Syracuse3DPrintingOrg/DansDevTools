"""What is plugged into the USB sockets, read from sysfs. No device is opened or asked anything."""

from __future__ import annotations

import re
from pathlib import Path

from . import descriptors, names

DEVICE = re.compile(r"^[0-9]{1,3}-[0-9]{1,2}(\.[0-9]{1,2}){0,6}$")
SPEEDS = {1: "1.5 Mb/s", 12: "12 Mb/s", 480: "480 Mb/s", 5000: "5 Gb/s", 10000: "10 Gb/s", 20000: "20 Gb/s"}
GENERATIONS = {1: "USB 1 low speed", 12: "USB full speed", 480: "USB 2 high speed", 5000: "USB 3, 5 Gb/s", 10000: "USB 3, 10 Gb/s", 20000: "USB 3, 20 Gb/s"}

# USB serial chips, which say little of what they are in. (vendor, product or None) to the chip's own name.
SERIAL = {(0x10C4, 0xEA60): "CP210x", (0x10C4, 0xEA70): "CP2105", (0x10C4, 0xEA71): "CP2108", (0x1A86, 0x7523): "CH340", (0x1A86, 0x5523): "CH341", (0x1A86, 0x55D4): "CH9102", (0x1A86, 0x55D3): "CH343",
          (0x0403, 0x6001): "FT232R", (0x0403, 0x6010): "FT2232", (0x0403, 0x6011): "FT4232", (0x0403, 0x6014): "FT232H", (0x0403, 0x6015): "FT-X", (0x067B, 0x2303): "PL2303", (0x067B, 0x23A3): "PL2303GS",
          (0x04D8, 0x00DF): "MCP2200", (0x04D8, 0x00DD): "MCP2221"}


def _raw(path: Path, limit: int) -> bytes:
    try:
        with open(path, "rb") as f:
            return f.read(limit)
    except OSError:
        return b""


def _read(path: Path, limit: int = 200) -> str:
    # Whatever a device calls itself: shown to people, so printable text only.
    return " ".join("".join(c for c in _raw(path, limit).decode("utf-8", "replace") if c.isprintable() and c != "\ufffd").split())[:80]


def _num(path: Path, base: int = 10) -> int:
    try:
        return int(float(_read(path, 24)) if base == 10 else int(_read(path, 24), base))
    except (ValueError, OverflowError):
        return 0


def _names(folder: Path) -> list[str]:
    try:
        return sorted(p.name for p in folder.iterdir())
    except OSError:
        return []


def _links(face: Path) -> dict[str, list[str]]:
    """What the kernel made of an interface: serial ports, disks, network cards, inputs, sound cards, cameras."""
    out: dict[str, list[str]] = {}
    for kind, spots in (("tty", ("tty/*", "ttyUSB*")), ("disk", ("host*/target*/*/block/*",)), ("net", ("net/*",)), ("input", ("input/input*", "*/input/input*", "*/*/input/input*")), ("sound", ("sound/card*",)), ("video", ("video4linux/video*",)), ("bt", ("bluetooth/hci?",)), ("wifi", ("ieee80211/phy*",)), ("printer", ("usbmisc/lp*",)), ("hidraw", ("*/hidraw/hidraw*",))):
        found = sorted({p.name for spot in spots for p in face.glob(spot)})
        if found:
            out[kind] = found[:8]
    return out


def scan(sys_root: Path = Path("/sys")) -> list[dict]:
    """Every device but the controllers themselves, hubs first and what hangs on them after."""
    base, out = sys_root / "bus/usb/devices", []
    for name in _names(base):
        if not DEVICE.match(name):
            continue
        dev = base / name
        vid, pid = _num(dev / "idVendor", 16), _num(dev / "idProduct", 16)
        if not (dev / "idVendor").exists():
            continue
        faces, links = [], {}
        for face in _names(dev):
            if not face.startswith(name + ":"):
                continue
            at = dev / face
            got = _links(at)
            for k, v in got.items():
                links[k] = links.get(k, []) + v
            try:
                driver = (at / "driver").resolve(strict=True).name
            except OSError:
                driver = ""
            c = [_num(at / f"bInterface{x}", 16) for x in ("Class", "SubClass", "Protocol")]
            faces.append({"number": _num(at / "bInterfaceNumber", 16), "class": c, "name": names.full(*c) or "Unknown", "says": _read(at / "interface"), "driver": driver, "links": got})
        speed = _num(dev / "speed")
        attributes = _num(dev / "bmAttributes", 16)
        d = {"path": name, "vid": vid, "pid": pid, "maker": _read(dev / "manufacturer"), "product": _read(dev / "product"), "serial": _read(dev / "serial"),
             "known_maker": names.maker(vid), "known_product": names.product(vid, pid), "class": [_num(dev / f"bDevice{x}", 16) for x in ("Class", "SubClass", "Protocol")],
             "speed": speed, "can": descriptors.best_speed(_raw(dev / "bos_descriptors", 4096)), "version": _read(dev / "version"), "release": _release(_read(dev / "bcdDevice")),
             "power": _num_ma(_read(dev / "bMaxPower")), "own_supply": bool(attributes & 0x40), "bus": _num(dev / "busnum"), "number": _num(dev / "devnum"),
             "ports": _num(dev / "maxchild"), "faces": faces, "links": links, "asleep": _read(dev / "power/runtime_status") == "suspended"}
        if d["version"].startswith("3") and d["can"] < 5000:
            d["can"] = 5000
        d["can"] = max(d["can"], speed)
        out.append(d)
    return sorted(out, key=lambda d: [int(x) for x in re.split(r"[-.]", d["path"])])


def _release(text: str) -> str:
    """0101 is release 1.01."""
    return f"{int(text[:2])}.{text[2:]}" if re.match(r"^[0-9]{4}$", text) else text


def _num_ma(text: str) -> int:
    m = re.match(r"(\d{1,5})", text)
    return int(m[1]) if m else 0


def raw(path: str, sys_root: Path = Path("/sys")) -> bytes:
    """A device's descriptors as it gave them."""
    return _raw(sys_root / "bus/usb/devices" / path / "descriptors", 65536) if DEVICE.match(path) else b""


# In words -----------------------------------------------------------------------------------------------

def kind(d: dict) -> tuple[str, str]:
    """(what it is, an icon) from what the kernel made of it first, then from its class."""
    faces, links = d["faces"], d["links"]
    classes = {f["class"][0] for f in faces} | {d["class"][0]}
    if d["class"][0] == 9 or 9 in classes:
        return ("USB 3 hub" if d["speed"] >= 5000 else "USB hub"), "network"
    chip = SERIAL.get((d["vid"], d["pid"]))
    if chip or (links.get("tty") and any(t.startswith("ttyUSB") for t in links["tty"])):
        return "USB serial adapter" + (f" with a {chip} chip" if chip else ""), "terminal"
    if 8 in classes:
        disks = len(links.get("disk", []))
        name = f"{d['product']} {d['known_product']}".lower()
        if "reader" in name or disks > 1:
            return "Card reader", "card"
        uas = any(f["driver"] == "uas" for f in faces)
        big = uas or any(w in name for w in ("ssd", "nvme", "sata", "hdd", "passport", "expansion", "elements", "bridge"))
        return ("USB disk or SSD", "disk") if big else ("USB drive", "stick")
    if links.get("bt") or 0xE0 in classes and not links.get("net"):
        return "Bluetooth adapter", "bluetooth"
    if links.get("wifi"):
        return "Wi-Fi adapter", "wifi"
    if links.get("net"):
        return "Network adapter", "ethernet"
    if 14 in classes or links.get("video"):
        return "Camera", "camera"
    if 3 in classes:
        keys = [f["class"][2] for f in faces if f["class"][0] == 3 and f["class"][1] == 1]
        if 1 in keys and 2 in keys:
            return "Keyboard and mouse", "keyboard"
        if 1 in keys:
            return "Keyboard", "keyboard"
        if 2 in keys:
            return "Mouse", "target"
        return ("Sound card with buttons" if 1 in classes else "Control device (HID)"), ("volume" if 1 in classes else "sliders")
    if 1 in classes:
        return "Sound card", "volume"
    if 7 in classes:
        return "Printer", "printer"
    if 6 in classes:
        return "Camera or phone", "phone"
    if 0x0B in classes:
        return "Smart card reader", "shield"
    if 2 in classes or 0x0A in classes or links.get("tty"):
        return "Device with a serial port", "terminal"
    if 0x11 in classes or 0x12 in classes:
        return "USB-C adapter", "plug"
    if 0xFE in classes and any(f["class"][:2] == [0xFE, 1] for f in faces):
        return "Board waiting for firmware (DFU)", "chip"
    if 0xDC in classes:
        return "Measuring or debug device", "scope"
    return "USB device", "usb"


def title(d: dict) -> str:
    """What to call it: its own words, or the database's, without saying the maker twice."""
    maker, product = d["maker"], d["product"]
    dull = not product or product.lower() in ("usb device", "usb2.0 hub", "usb3.0 hub", "usb serial", "usb2.0-serial", "mass storage", "mass storage device", "usb storage", "device", "generic")
    if dull and d["known_product"]:
        product = d["known_product"]
    maker = d["known_maker"] if not maker or maker.lower() in ("generic", "usb", "") else maker
    name = product or kind(d)[0]
    first = re.split(r"[ ,.]", maker, maxsplit=1)[0]
    if maker and len(first) > 1 and first.lower() not in name.lower():
        name = f"{first if len(maker) > 24 else maker} {name}"
    return name[:70]


def short(d: dict) -> str:
    """A name that fits on a socket."""
    chip = SERIAL.get((d["vid"], d["pid"]))
    if chip:
        return f"{chip} serial adapter"
    name = title(d)
    maker = re.split(r"[ ,.]", d["maker"] or d["known_maker"], maxsplit=1)[0]
    return name if len(name) <= 22 or not maker or not name.startswith(maker) or len(name) - len(maker) < 4 else name[len(maker):].strip(" ,.")


def speed(n: int) -> str:
    return SPEEDS.get(n, f"{n} Mb/s" if n else "unknown speed")


def advice(d: dict, everything: list[dict] = ()) -> list[dict]:
    """What is not as it should be, and what to do about it: [{"tone", "title", "text"}]."""
    out = []
    # A USB 3 hub is two hubs to the kernel, one for each side. The slow half is only half the story.
    halved = d["class"][0] == 9 and any(x["class"][0] == 9 and x["speed"] >= 5000 and x["vid"] == d["vid"] for x in everything)
    if d["can"] >= 5000 and d["speed"] == 480 and not halved:
        out.append({"tone": "warn", "title": "Running at USB 2 speed", "text": f"It can do {speed(d['can'])} and runs at 480 Mb/s, about a tenth. Use a blue socket. If it is in one, push the plug all the way in, or try another cable: a USB 3 cable has five more contacts."})
    elif d["can"] > d["speed"] >= 5000:
        out.append({"tone": "", "title": "Faster than this socket", "text": f"It can do {speed(d['can'])}. The sockets here go up to {speed(d['speed'])}."})
    elif d["speed"] in (1, 12) and d["can"] >= 480:
        out.append({"tone": "warn", "title": "Running far below its speed", "text": "It can do 480 Mb/s and runs at 12 Mb/s. The cable or the plug is poor: try another."})
    if not d["own_supply"] and (d["power"] >= 500 and d["speed"] < 5000 or d["power"] >= 896):
        out.append({"tone": "", "title": "Asks for all the power a socket gives", "text": f"It says it may draw {d['power']} mA. If it drops out, put it on a hub with its own supply."})
    if d["faces"] and not any(f["driver"] for f in d["faces"]) and d["class"][0] != 9:
        out.append({"tone": "", "title": "No driver", "text": "The device is known by name, but nothing on this device has taken it up. Some tools work with it all the same."})
    return out
