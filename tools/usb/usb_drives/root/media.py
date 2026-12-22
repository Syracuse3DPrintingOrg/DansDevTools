"""What is on a drive: its partition table, the file systems in it, and what that adds up to.

It takes a function read(offset, size) and nothing else, so a drive, an image
file and a test all go through the same code. Every number read from the drive
is somebody else's: each is checked against the size before it is used.
"""

from __future__ import annotations

import binascii
import struct
import uuid

from . import fat
from .engine import MAGIC

MOST_PARTS = 64
TYPES = {0x05: "extended", 0x0F: "extended", 0x85: "extended", 0x82: "swap"}
WORDS = {"vfat": "FAT", "fat32": "FAT32", "fat16": "FAT16", "fat12": "FAT12", "exfat": "exFAT", "ntfs": "NTFS", "ext2": "ext2", "ext3": "ext3", "ext4": "ext4", "swap": "swap",
         "squashfs": "SquashFS", "btrfs": "Btrfs", "iso9660": "ISO 9660", "luks": "encrypted (LUKS)", "bitlocker": "encrypted (BitLocker)", "xfs": "XFS", "f2fs": "F2FS",
         "lvm": "LVM", "apfs": "APFS", "hfsplus": "HFS+", "erofs": "EROFS", "raid": "RAID member"}
# What the root helper can mount to look inside: file system to the kernel's name for it.
OPENS = {"fat12": "vfat", "fat16": "vfat", "fat32": "vfat", "exfat": "exfat", "ntfs": "ntfs3", "ext2": "ext4", "ext3": "ext4", "ext4": "ext4", "iso9660": "iso9660"}


def _text(raw: bytes, how: str = "utf-8") -> str:
    text = raw.decode(how, "replace").split("\0", 1)[0]
    return "".join(c for c in text if c.isprintable() and c != "\ufffd").strip()[:60]


def filesystem(read, at: int, size: int) -> tuple[str, str]:
    """(kind, label) of the file system that begins at this offset, or ("", "")."""
    if size < 4096:
        return "", ""
    head = read(at, 4096)
    if head[3:11] == b"EXFAT   ":
        return "exfat", _exfat_label(read, at, size, head)
    if head[3:11] == b"NTFS    ":
        return "ntfs", ""
    if head[3:11] == b"-FVE-FS-":
        return "bitlocker", ""
    if head[:6] == b"LUKS\xba\xbe":
        return "luks", ""
    if head[:4] == b"hsqs":
        return "squashfs", ""
    if head[:4] == b"XFSB":
        return "xfs", _text(head[108:120])
    if head[32:36] == b"NXSB":
        return "apfs", ""
    if head[512:520] == b"LABELONE":
        return "lvm", ""
    if head[0x438:0x43A] == b"\x53\xef":
        compat, incompat = struct.unpack_from("<II", head, 0x45C)
        kind = "ext4" if incompat & 0x2C0 else "ext3" if compat & 4 else "ext2"
        return kind, _text(head[0x478:0x488])
    if head[1024:1028] == b"\x10\x20\xf5\xf2":
        return "f2fs", ""
    if head[1024:1026] in (b"H+", b"HX"):
        return "hfsplus", ""
    if head[1024:1028] == b"\xe2\xe1\xf5\xe0":
        return "erofs", ""
    if head[4086:4096] == b"SWAPSPACE2":
        return "swap", _text(head[1052:1068])
    try:
        f = fat.Fat(read, None, at, size)
        return f.kind, f.label()
    except fat.FatError:
        pass
    if size > 0x10100 and (b := read(at + 0x10000, 4096))[0x40:0x48] == b"_BHRfS_M":
        return "btrfs", _text(b[0x12B:0x22B])
    if size > 0x8800 and (b := read(at + 0x8000, 2048))[1:6] == b"CD001":
        return "iso9660", _text(b[40:72])
    return "", ""


def _exfat_label(read, at: int, size: int, head: bytes) -> str:
    sector, cluster = 1 << min(head[108], 12), min(head[109], 16)
    heap, _, root = struct.unpack_from("<III", head, 88)
    place = heap * sector + (root - 2) * (sector << cluster)
    if root < 2 or place + 4096 > size:
        return ""
    folder = read(at + place, 4096)
    for i in range(0, 4096, 32):
        if folder[i] == 0x83 and folder[i + 1] <= 11:
            return _text(folder[i + 2:i + 2 + folder[i + 1] * 2], "utf-16-le")
    return ""


def table(read, size: int, sector: int = 512) -> tuple[str, list[dict]]:
    """("gpt" | "mbr" | "", partitions). Each has number, start, size, kind and, on a GPT, a name."""
    if size < 2 * sector:
        return "", []
    first = read(0, 4096 if size >= 4096 else 512)
    if first[510:512] != b"\x55\xaa":
        return "", []
    rows = [struct.unpack_from("<B3xB3xII", first, 446 + i * 16) for i in range(4)]
    if any(kind == 0xEE for _, kind, _, _ in rows):
        for unit in dict.fromkeys((sector, 512, 4096)):
            got = _gpt(read, size, unit)
            if got is not None:
                return "gpt", got
        return "gpt", []
    if any(boot & 0x7F for boot, *_ in rows) or not any(kind for _, kind, _, _ in rows):
        return "", []           # a boot sector with a file system in it, not a table
    parts, seen = [], 0
    for i, (_, kind, start, count) in enumerate(rows):
        if not kind or not count or start * sector >= size:
            continue
        if kind in (0x05, 0x0F, 0x85):
            base, link, number = start, start, 5
            while link and seen < MOST_PARTS and link * sector < size - 512:
                seen += 1
                ebr = read(link * sector, 512)
                if ebr[510:512] != b"\x55\xaa":
                    break
                a, b = struct.unpack_from("<B3xB3xII", ebr, 446), struct.unpack_from("<B3xB3xII", ebr, 462)
                if a[1] and a[3]:
                    parts.append({"number": number, "start": (link + a[2]) * sector, "size": a[3] * sector, "type": a[1], "name": ""})
                    number += 1
                link = base + b[2] if b[1] else 0
            continue
        parts.append({"number": i + 1, "start": start * sector, "size": count * sector, "type": kind, "name": ""})
    return "mbr", sorted(parts, key=lambda p: p["number"])


def _gpt(read, size: int, sector: int) -> list[dict] | None:
    if size < 34 * sector:
        return None
    head = read(sector, 512)
    if head[:8] != b"EFI PART":
        return None
    length = struct.unpack_from("<I", head, 12)[0]
    if not 92 <= length <= 512 or binascii.crc32(head[:16] + bytes(4) + head[20:length]) != struct.unpack_from("<I", head, 16)[0]:
        return None
    lba, count, width = struct.unpack_from("<QII", head, 72)
    if width not in (128, 256, 512) or not 0 < count <= 1024 or lba * sector + count * width > size:
        return None
    rows, parts = read(lba * sector, -(-count * width // 4096) * 4096), []
    for i in range(count):
        row = rows[i * width:(i + 1) * width]
        if len(row) < 128 or row[:16] == bytes(16):
            continue
        start, last = struct.unpack_from("<QQ", row, 32)
        if start > last or start * sector >= size or len(parts) >= MOST_PARTS:
            continue
        parts.append({"number": i + 1, "start": start * sector, "size": (last - start + 1) * sector, "type": str(uuid.UUID(bytes_le=bytes(row[:16]))), "name": _text(row[56:128], "utf-16-le")})
    return parts


def look(read, size: int, sector: int = 512) -> dict:
    """{"table", "parts": [{number, start, size, fs, label, name}], "is", "says", "end"}: everything about what is on it."""
    kind, parts = table(read, size, sector)
    if not parts:
        fs, label = filesystem(read, 0, size)
        if fs:
            parts = [{"number": 0, "start": 0, "size": size, "type": "", "name": "", "fs": fs, "label": label}]
    for p in parts:
        if "fs" in p:
            continue
        try:
            p["fs"], p["label"] = filesystem(read, p["start"], min(p["size"], size - p["start"]))
        except OSError:
            p["fs"], p["label"] = "", ""
    out = {"table": kind, "parts": parts, "end": max((p["start"] + p["size"] for p in parts), default=0)}
    out["is"], out["says"] = what(read, size, out)
    if not parts and read(0, 8) == MAGIC:
        out["is"], out["says"] = "blank", "Nothing but the marks of a test"
    elif not parts and not any(read(0, 4096)) and not any(read(size // 2 // 4096 * 4096, 4096)):
        out["is"], out["says"] = "blank", "Nothing on it"
    return out


def what(read, size: int, found: dict) -> tuple[str, str]:
    """(a word for the program, words for the person)."""
    parts = found["parts"]
    labels, names = {p["label"].lower() for p in parts}, {p["name"].lower() for p in parts}
    if "hassos-boot" in names or "hassos-boot" in labels:
        return "haos", "Home Assistant OS"
    boot = next((p for p in parts if p["fs"].startswith("fat")), None)
    if boot and labels & {"rootfs"} and boot["label"].lower() in ("bootfs", "boot"):
        words = ""
        try:
            words = fat.Fat(read, None, boot["start"], boot["size"]).read("issue.txt", 2000).decode("ascii", "replace")
        except (fat.FatError, OSError):
            pass
        day = words.split("reference ", 1)[-1][:10] if "reference " in words else ""
        return "rpios", "Raspberry Pi OS" + (f" of {day}" if len(day) == 10 and day[4] == "-" and day.replace("-", "").isdecimal() else "")
    if {"system-boot", "writable"} <= labels:
        return "ubuntu", "Ubuntu for Raspberry Pi"
    if "libreelec" in labels:
        return "libreelec", "LibreELEC"
    if {"resin-boot", "balena-boot"} & labels:
        return "balena", "balenaOS"
    iso = next((p for p in parts if p["fs"] == "iso9660"), None)
    if iso or (size > 0x8800 and read(0x8000, 2048)[1:6] == b"CD001"):
        name = iso["label"] if iso else _text(read(0x8000, 2048)[40:72])
        return "installer", f"Installer or live system: {name}" if name else "Installer or live system"
    known = [p for p in parts if p["fs"]]
    if len(known) == 1:
        p = known[0]
        return "files", f"{WORDS[p['fs']]} drive" + (f" named {p['label']}" if p["label"] else "")
    if known:
        return "parts", f"{len(parts)} partitions: " + ", ".join(p["label"] or p["name"] or WORDS[p["fs"]] for p in known[:4]) + (" and more" if len(known) > 4 else "")
    if parts:
        return "parts", f"{len(parts)} partition{'s' if len(parts) > 1 else ''} of a kind this tool does not know"
    return "unknown", "No partitions or file system that this tool knows"


def new_table(size: int, kind: int, start: int, sector: int = 512) -> tuple[bytes, int]:
    """(a partition table with one partition from `start` to the end, that partition's size). For drives up to 2 TB."""
    count = min((size - start) // sector, 0xFFFFFFFF)
    count -= count % (4 << 20 >> 9 if sector == 512 else 1024)
    row = struct.pack("<B3sB3sII", 0, b"\xfe\xff\xff", kind, b"\xfe\xff\xff", start // sector, count)
    return bytes(440) + uuid.uuid4().bytes[:4] + bytes(2) + row + bytes(48) + b"\x55\xaa", count * sector
