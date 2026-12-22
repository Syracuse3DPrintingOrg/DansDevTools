"""What a USB device says about itself, byte for byte, turned into rows to read.

The kernel keeps the device's descriptors in sysfs, so nothing is asked of the
device. They come from the device all the same: every length is checked.
"""

from __future__ import annotations

from . import names

TRANSFER = ("Control", "Isochronous", "Bulk", "Interrupt")
KINDS = {1: "Device", 2: "Configuration", 4: "Interface", 5: "Endpoint", 11: "Interface group", 0x21: "Class", 0x24: "Class interface", 0x25: "Class endpoint", 0x30: "SuperSpeed endpoint", 0x31: "SuperSpeedPlus endpoint"}


def _bcd(n: int) -> str:
    return f"{n >> 8:x}.{n >> 4 & 15:x}{n & 15:x}"


def _word(b: bytes, at: int) -> int:
    return int.from_bytes(b[at:at + 2], "little") if len(b) >= at + 2 else 0


def split(raw: bytes) -> list[bytes]:
    out, at = [], 0
    while at + 2 <= len(raw) and raw[at] >= 2 and at + raw[at] <= len(raw) and len(out) < 600:
        out.append(raw[at:at + raw[at]])
        at += raw[at]
    return out


def rows(raw: bytes, speed: int = 480) -> list[dict]:
    """[{"title", "depth", "facts": [[name, value]], "hex"}] for each descriptor."""
    out = []
    for d in split(raw):
        kind, facts, depth, title = d[1], [], 1, KINDS.get(d[1], f"Type {d[1]:02x}")
        if kind == 1 and len(d) >= 18:
            depth = 0
            facts = [["USB version", _bcd(_word(d, 2))], ["Class", names.kind(d[4], d[5], d[6]) if d[4] else "Told by each interface"], ["Largest control packet", f"{d[7]} bytes" if d[7] != 9 else "512 bytes"],
                     ["Vendor", f"{_word(d, 8):04x} {names.maker(_word(d, 8))}".strip()], ["Product", f"{_word(d, 10):04x} {names.product(_word(d, 8), _word(d, 10))}".strip()],
                     ["Device release", _bcd(_word(d, 12))], ["Configurations", str(d[17])]]
        elif kind == 2 and len(d) >= 9:
            depth, title = 0, f"Configuration {d[5]}"
            facts = [["Interfaces", str(d[4])], ["Power", "its own supply" if d[7] & 0x40 else "from the socket"], ["Can wake this device", "yes" if d[7] & 0x20 else "no"], ["Asks for", f"{d[8] * (8 if speed >= 5000 else 2)} mA"]]
        elif kind == 4 and len(d) >= 9:
            title = f"Interface {d[2]}" + (f", setting {d[3]}" if d[3] else "")
            facts = [["Class", f"{names.full(d[5], d[6], d[7]) or 'Unknown'} ({d[5]:02x} {d[6]:02x} {d[7]:02x})"], ["Endpoints", str(d[4])]]
        elif kind == 5 and len(d) >= 7:
            depth, size = 2, _word(d, 4)
            title = f"Endpoint {d[2] & 15} {'in' if d[2] & 0x80 else 'out'}"
            facts = [["Transfer", TRANSFER[d[3] & 3]], ["Largest packet", f"{size & 0x7FF} bytes" + (f", {(size >> 11 & 3) + 1} at a time" if size >> 11 & 3 else "")], ["Interval", str(d[6])]]
        elif kind == 11 and len(d) >= 8:
            facts = [["Interfaces", f"{d[2]} to {d[2] + max(1, d[3]) - 1}"], ["Class", names.kind(d[4], d[5], d[6]) or "Unknown"]]
        elif kind == 0x30 and len(d) >= 6:
            depth, facts = 2, [["Burst", f"{d[2] + 1} packets"]]
        elif kind in (0x21, 0x24, 0x25):
            depth = 2
            if kind == 0x21 and len(d) >= 9:
                title, facts = "HID", [["HID version", _bcd(_word(d, 2))], ["Report descriptor", f"{_word(d, 7)} bytes"]]
        out.append({"title": title, "depth": depth, "facts": facts, "hex": d.hex(" ")})
    return out


def best_speed(bos: bytes) -> int:
    """The fastest a device says it can run, in Mb/s, from its BOS descriptor. 0 when it does not say.

    A USB 3 device in a USB 2 socket still carries this, which is how a slow link is told from a slow device.
    """
    best = 0
    for d in split(bos):
        if d[1] != 0x10 or len(d) < 4:
            continue
        if d[2] == 3 and len(d) >= 10 and _word(d, 4) & 8:
            best = max(best, 5000)
        elif d[2] == 0x0A and len(d) >= 12:
            count = (int.from_bytes(d[4:8], "little") & 0x1F) + 1
            for i in range(min(count, (len(d) - 12) // 4)):
                v = int.from_bytes(d[12 + 4 * i:16 + 4 * i], "little")
                best = max(best, (v >> 16) * {0: 1e-6, 1: 1e-3, 2: 1, 3: 1000}[v >> 4 & 3])
            best = 5000 if best < 5000 else best
    return int(best)
