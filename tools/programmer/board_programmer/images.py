"""Reads firmware files: what a file is, which chips it is for, where it goes, and whether it is whole.

Nothing here trusts a name. A file comes from an upload, a USB stick or the internet, so every
count and length in it is checked against the bytes that are there before it is used.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import struct
import zipfile

from . import known

MOST_BYTES = 64 * 1024 * 1024
ZIP_FILES = 400
APP_MAGIC = 0xABCD5432
TABLE_MAGIC = b"\xaa\x50"
TABLE_AT = 0x8000
FLASH_SIZES = {0: 1, 1: 2, 2: 4, 3: 8, 4: 16, 5: 32, 6: 64, 7: 128}   # MB, the top half of byte 3
MB = 1024 * 1024
WORD = re.compile(rb"[\x20-\x7e]{1,60}")

# Words in a program's own text that say what it is. The first that is there wins.
MARKS = [(b"ESPHome version", "ESPHome"), (b"esphome", "ESPHome"), (b"Tasmota", "Tasmota"), (b"WLED", "WLED"), (b"Meshtastic", "Meshtastic"),
         (b"meshtastic", "Meshtastic"), (b"CircuitPython", "CircuitPython"), (b"MicroPython", "MicroPython"), (b"ESPEasy", "ESPEasy"),
         (b"esp-sdr", "ESP-SDR"), (b"Marlin", "Marlin"), (b"Klipper", "Klipper"), (b"Grbl", "Grbl"), (b"Arduino", "Arduino")]


class ImageError(ValueError):
    """Said to the person as it is."""


def text(raw: bytes) -> str:
    """A name of a fixed width out of a file: up to its first zero, printable only."""
    return "".join(c for c in raw.split(b"\0", 1)[0].decode("utf-8", "replace") if c.isprintable() and c != "\ufffd").strip()[:64]


# Espressif --------------------------------------------------------------------------

def app_info(data: bytes, at: int = 0) -> dict | None:
    """The name, version and build an ESP-IDF app carries, 32 bytes into it."""
    d = data[at + 32:at + 32 + 256]
    if len(d) < 176 or struct.unpack_from("<I", d)[0] != APP_MAGIC:
        return None
    more = data[at + 288:at + 344]
    if more[:4] == b"STSW":   # WLED's own record, straight after it
        return {"version": text(more[8:56]), "project": "WLED", "built": "", "idf": ""}
    return {"version": text(d[16:48]), "project": text(d[48:80]), "built": " ".join(x for x in (text(d[96:112]), text(d[80:96])) if x),
            "idf": text(d[112:144])}


def partitions(data: bytes, at: int = 0) -> list[dict]:
    """A partition table, or an empty list."""
    out = []
    for n in range(95):
        row = data[at + n * 32:at + n * 32 + 32]
        if len(row) < 32 or row[:2] != TABLE_MAGIC:
            break
        kind, sub, offset, size = struct.unpack_from("<BBII", row, 2)
        if offset % 0x1000 or not size or offset + size > 256 * MB:
            return []
        out.append({"name": text(row[12:28]), "type": kind, "sub": sub, "offset": offset, "size": size})
    return out


def layout(table: list[dict]) -> list[list[int]]:
    """A partition table without its names, to tell whether two are the same."""
    return [[p["type"], p["sub"], p["offset"], p["size"]] for p in table]


def settings(parts: list[dict]) -> tuple[list[list[int]], bool]:
    """(the layout a set of files brings, whether it leaves the place for settings empty)."""
    table = next((t for p in parts for t in [partitions(p["data"], TABLE_AT - p["offset"])] if t), []) if parts and parts[0]["offset"] <= TABLE_AT else []
    for area in (p for p in table if p["type"] == 1 and p["sub"] == 2):
        for p in parts:
            lo, hi = max(area["offset"] - p["offset"], 0), area["offset"] + area["size"] - p["offset"]
            if hi > 0 and p["data"][lo:hi].strip(b"\xff"):
                return layout(table), False
    return layout(table), True


def running(table: list[dict], otadata: bytes) -> dict | None:
    """The app partition a board starts from: what the update record picks, else the factory app, else the first."""
    apps = sorted((p for p in table if p["type"] == 0), key=lambda p: p["sub"])
    slots = [p for p in apps if 0x10 <= p["sub"] <= 0x1F]
    best = 0
    for at in (0, 0x1000):
        entry = otadata[at:at + 32]
        if len(entry) == 32:
            seq, state = struct.unpack_from("<I", entry)[0], struct.unpack_from("<I", entry, 24)[0]
            crc = struct.unpack_from("<I", entry, 28)[0]
            # The bootloader's own check: a CRC of the number, and a slot not marked as failed.
            if seq not in (0, 0xFFFFFFFF) and crc == crc32_le(struct.pack("<I", seq)) and state not in (3, 4):
                best = max(best, seq)
    if best and slots:
        return slots[(best - 1) % len(slots)]
    factory = [p for p in apps if p["sub"] == 0]
    return (factory or slots or [None])[0]


def inside(read) -> dict:
    """What is in an ESP32's flash: its partitions, the app it starts and what that calls itself. read(at, count) gives its bytes."""
    out = {"partitions": [], "blank": False, "running": "", "firmware": "", "project": "", "version": "", "built": ""}
    raw = read(TABLE_AT, 0x18000)   # with the usual layout this holds the update record and the start of the first app as well
    table = partitions(raw)
    out.update(partitions=table, blank=raw == b"\xff" * len(raw))

    def part(at: int, count: int) -> bytes:
        lo = at - TABLE_AT
        return raw[lo:lo + count] if lo + min(count, 0x1000) <= len(raw) else read(at, count)
    ota = next((p for p in table if p["type"] == 1 and p["sub"] == 0), None)
    app = running(table, part(ota["offset"], 0x2000) if ota else b"")
    if app:
        head = part(app["offset"], 0x10000)
        out["running"] = app["name"] if head[:1] == b"\xe9" else ""
        info = app_info(head) if out["running"] else None
        if info:
            got = _named({"firmware": "", "version": "", "project": "", "built": "", "idf": ""}, info, head)
            out.update({k: got[k] for k in ("firmware", "version", "project", "built")})
    return out


def crc32_le(data: bytes) -> int:
    """esp_rom_crc32_le(UINT32_MAX, data), which the update record is checked with."""
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ (0xEDB88320 if crc & 1 else 0)
    return crc ^ 0xFFFFFFFF


def esp_image(data: bytes, at: int) -> dict:
    """One Espressif image (a bootloader or an app) at an offset, walked to its end and checked."""
    head = data[at:at + 24]
    if len(head) < 24 or head[0] != 0xE9:
        raise ImageError("This is not an Espressif image.")
    count, end = head[1], at + 24
    app = app_info(data, at)
    chip = struct.unpack_from("<H", head, 12)[0]
    first = struct.unpack_from("<I", head, 8)[0]
    # The first chip's images stop after 8 bytes, where the others say which chip they are for.
    old = app is None and (0x40100000 <= first < 0x40110000 or 0x3FFE8000 <= first < 0x40000000 or 0x40200000 <= first < 0x40400000)
    if old:
        end = at + 8
    elif chip not in known.ESP_IDS:
        raise ImageError("This image is for a chip this tool does not know.")
    if not 1 <= count <= 16:
        raise ImageError("This image is damaged: its header does not make sense.")
    check = 0xEF
    for _ in range(count):
        if end + 8 > len(data):
            raise ImageError("This file is cut short. Copy or download it again.")
        size = struct.unpack_from("<I", data, end + 4)[0]
        if size > 64 * MB or end + 8 + size > len(data):
            raise ImageError("This file is cut short. Copy or download it again.")
        for b in _xor(data[end + 8:end + 8 + size]):
            check ^= b
        end += 8 + size
    end += 15 - (end - at) % 16
    if end >= len(data) or data[end] != check:
        raise ImageError("This file is damaged: its checksum is wrong. Copy or download it again.")
    end += 1
    if not old and head[23] == 1:
        if data[end:end + 32] != hashlib.sha256(data[at:end]).digest():
            raise ImageError("This file is damaged: its checksum is wrong. Copy or download it again.")
        end += 32
    return {"chip": "ESP8266" if old else known.ESP_IDS[chip], "app": app, "end": end, "flash": FLASH_SIZES.get(head[3] >> 4, 0) * MB}


def _xor(block: bytes) -> bytes:
    """A block folded to eight bytes by exclusive or: the checksum of megabytes without a loop over each."""
    value, bits = int.from_bytes(block, "little"), len(block) * 8
    while bits > 64:
        half = (bits // 2 + 7) // 8 * 8
        value, bits = (value & ((1 << half) - 1)) ^ (value >> half), half
    return value.to_bytes(8, "little")


def marks(data: bytes) -> str:
    for word, name in MARKS:
        if word in data:
            return name
    return ""


def esp_whole(data: bytes) -> dict | None:
    """A full flash image: a bootloader, a partition table and an app, as one file. None when it is not one."""
    for boot in (0, 0x1000, 0x2000):
        if data[boot:boot + 1] != b"\xe9":
            continue
        for table_at in (TABLE_AT, 0x7000, 0x6000, 0x9000, 0xA000, 0xC000, 0x10000):
            table = partitions(data, table_at)
            if not table:
                continue
            chip = esp_image(data, boot)
            # Some projects leave off the empty space before the bootloader, so the file goes there instead of at 0.
            gap = known.ESP_BOOT_AT.get(chip["chip"], 0) - boot
            offset = gap if gap > 0 else 0
            if table_at + offset != TABLE_AT and gap > 0:
                offset = 0
            app = None
            for p in table:
                where = p["offset"] - offset
                if p["type"] == 0 and data[where:where + 1] == b"\xe9" and where >= 0:
                    app = esp_image(data, where)
                    break
            if app is None:
                raise ImageError("This file has a bootloader but no app. It may be cut short: copy or download it again.")
            if app["chip"] != chip["chip"]:
                raise ImageError(f"This file does not fit together: its bootloader is for the {chip['chip']} and its app for the {app['chip']}.")
            return {"kind": "esp", "chips": [chip["chip"]], "offset": offset, "app": app["app"], "flash": chip["flash"], "whole": True}
    return None


def esp_file(data: bytes) -> dict | None:
    if data[:1] != b"\xe9" and data[0x1000:0x1001] != b"\xe9" and data[0x2000:0x2001] != b"\xe9":
        return None
    whole = esp_whole(data)
    if whole:
        return whole
    if data[:1] != b"\xe9":
        return None
    got = esp_image(data, 0)
    if got["chip"] == "ESP8266":
        return {"kind": "esp", "chips": ["ESP8266"], "offset": 0, "app": None, "flash": 0, "whole": True}
    if got["app"] is None:
        raise ImageError("This is only a bootloader. Choose the full image, or the app.")
    return {"kind": "esp", "chips": [got["chip"]], "offset": 0x10000, "app": got["app"], "flash": 0, "whole": False}


# UF2 --------------------------------------------------------------------------------

def uf2(data: bytes) -> dict | None:
    if data[:4] != b"UF2\n":
        return None
    if len(data) % 512:
        raise ImageError("This UF2 file is cut short. Copy or download it again.")
    families, low, high, total = set(), None, 0, 0
    for at in range(0, len(data), 512):
        a, b, flags, address, size, number, blocks, family = struct.unpack_from("<8I", data, at)
        if a != 0x0A324655 or b != 0x9E5D5157 or struct.unpack_from("<I", data, at + 508)[0] != 0x0AB16F30 or size > 476:
            raise ImageError("This UF2 file is damaged. Copy or download it again.")
        # Not for the main flash; and the block an RP2350 file begins with for that chip's erratum E10.
        if flags & 1 or flags & 0x2000 and family == 0xE48BFF57:
            continue
        if flags & 0x2000:
            families.add(family)
        low = address if low is None else min(low, address)
        high = max(high, address + size)
        total += 1
    if not total:
        raise ImageError("This UF2 file has nothing in it for a board.")
    chips = sorted({c for f in families for c in known.UF2_FAMILIES.get(f, [])})
    pico = any(c in ("RP2040", "RP2350") for c in chips)
    return {"kind": "pico" if pico else "uf2", "chips": chips, "offset": low or 0, "app": None, "flash": (high - 0x10000000) if pico else 0, "whole": True,
            "families": [f"{f:08x}" for f in sorted(families)][:8]}


# Intel HEX ---------------------------------------------------------------------------

def hexfile(data: bytes) -> dict | None:
    """An Intel HEX file, unpacked: {start, data} of what is between its lowest and highest address."""
    head = data.lstrip()[:1]
    if head != b":":
        return None
    parts: dict[int, bytes] = {}
    base, ended = 0, False
    for n, line in enumerate(data.split(b"\n"), 1):
        line = line.strip()
        if not line:
            continue
        try:
            raw = bytes.fromhex(line[1:].decode("ascii")) if line[:1] == b":" else b""
        except (ValueError, UnicodeDecodeError):
            raw = b""
        if len(raw) < 5 or len(raw) != raw[0] + 5 or sum(raw) & 0xFF:
            raise ImageError(f"This HEX file is damaged on line {n}. Copy or download it again.")
        address, kind, body = int.from_bytes(raw[1:3], "big"), raw[3], raw[4:-1]
        if kind == 0:
            parts[base + address] = body
        elif kind == 1:
            ended = True
            break
        elif kind == 2 and len(body) == 2:
            base = int.from_bytes(body, "big") << 4
        elif kind == 4 and len(body) == 2:
            base = int.from_bytes(body, "big") << 16
    if not ended or not parts:
        raise ImageError("This HEX file is cut short: its last line is missing. Copy or download it again.")
    start, end = min(parts), max(a + len(b) for a, b in parts.items())
    if end - start > 16 * MB:
        raise ImageError("This HEX file covers more memory than any chip here has.")
    flat = bytearray(b"\xff" * (end - start))
    for a, b in parts.items():
        flat[a - start:a - start + len(b)] = b
    return {"start": start, "data": bytes(flat)}


def _avr(first: bytes) -> bool:
    """Whether memory begins with an AVR's table of jumps."""
    words = struct.unpack("<4H", first[:8]) if len(first) >= 8 else ()
    return bool(words) and (words[0] == 0x940C and words[2] == 0x940C or all(w & 0xF000 == 0xC000 for w in words))


def cortex(data: bytes) -> list[int] | None:
    """Whether bytes begin as a Cortex-M program does (a stack address, then where to start): the places it can have been
    linked for. A program built to sit behind a bootloader looks the same as one that does not, so there can be several."""
    if len(data) < 64:
        return None
    stack, *table = struct.unpack_from(f"<{min(64, len(data) // 4)}I", data)
    if not (0x20000000 <= stack <= 0x20200000 and stack % 4 == 0 and table[0] & 1 and 0x08000000 <= table[0] < 0x08200000):
        return None
    vectors = []
    for v in table:
        if v and not (v & 1 and 0x08000000 <= v < 0x08200000):
            break
        vectors += [v] if v else []
    steps = (0, 0x1000, 0x2000, 0x4000, 0x5000, 0x7000, 0x8000, 0x10000, 0x20000)
    return [known.STM32_FLASH + s for s in steps if known.STM32_FLASH + s <= min(vectors) and max(vectors) < known.STM32_FLASH + s + len(data)] or [known.STM32_FLASH]


# ESP32 sets in a zip --------------------------------------------------------------------

def safe(name: str) -> bool:
    return not name.startswith(("/", "\\")) and ".." not in name.replace("\\", "/").split("/") and ":" not in name


def zipped(data: bytes) -> list[tuple[int, str, bytes]] | None:
    """The parts of a firmware set: [(offset, name, bytes)]. ESP-IDF's flasher_args.json, an ESP Web Tools manifest, or names."""
    if data[:4] != b"PK\x03\x04":
        return None
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        files = [i for i in z.infolist() if not i.is_dir()]
        if len(files) > ZIP_FILES or sum(i.file_size for i in files) > MOST_BYTES * 2:
            raise ImageError("This zip holds too much to be firmware for one board.")
        if any(not safe(i.filename) for i in files):
            raise ImageError("This zip has a file in it that points outside it. It was not opened.")
        by_name = {i.filename.replace("\\", "/"): i for i in files}

        def read(name: str) -> bytes:
            hit = by_name.get(name) or next((i for n, i in by_name.items() if n.rsplit("/", 1)[-1] == name.rsplit("/", 1)[-1]), None)
            if hit is None:
                raise ImageError(f"This zip is missing {name.rsplit('/', 1)[-1][:60]}, which its own list names.")
            if hit.file_size > MOST_BYTES:
                raise ImageError("A file in this zip is too big.")
            return z.read(hit)

        for listing in ("flasher_args.json", "manifest.json"):
            found = next((n for n in by_name if n.rsplit("/", 1)[-1] == listing), None)
            if not found:
                continue
            info = json.loads(read(found))
            if listing == "flasher_args.json":
                parts = [(int(str(at), 0), str(name)) for at, name in dict(info["flash_files"]).items()]
            else:
                builds = [b for b in info["builds"] if b.get("parts")]
                if len(builds) != 1:
                    raise ImageError("This zip is for several chips. Unpack it and add the file for yours.")
                parts = [(int(p["offset"]), str(p["path"])) for p in builds[0]["parts"]]
            if not 1 <= len(parts) <= 16:
                raise ImageError("The list in this zip does not make sense.")
            return [(at, name.rsplit("/", 1)[-1], read(name)) for at, name in sorted(parts)]
        # Arduino's and PlatformIO's build folders: known by their names.
        bins = {n.rsplit("/", 1)[-1]: n for n in by_name if n.endswith(".bin")}
        table = next((n for n in bins if "partitions" in n or "partition-table" in n), None)
        boot = next((n for n in bins if "bootloader" in n), None)
        merged = next((n for n in bins if n.endswith((".merged.bin", ".factory.bin", "-factory.bin"))), None)
        if merged:
            return [(-1, merged, read(bins[merged]))]
        if table and boot:
            app = next((n for n in bins if n not in (table, boot) and "boot_app0" not in n and "spiffs" not in n and "littlefs" not in n), None)
            if app:
                raw = read(bins[boot])
                chip = esp_image(raw, 0)["chip"]
                out = [(known.ESP_BOOT_AT.get(chip, 0), boot, raw), (TABLE_AT, table, read(bins[table])), (0x10000, app, read(bins[app]))]
                if "boot_app0.bin" in bins:
                    out.insert(2, (0xE000, "boot_app0.bin", read(bins["boot_app0.bin"])))
                return out
        only = [n for n in bins]
        if len(only) == 1:
            return [(-1, only[0], read(bins[only[0]]))]
        raise ImageError("This zip does not say where its files go. Add the full image (often named factory or merged) instead.")
    except (zipfile.BadZipFile, KeyError, ValueError, TypeError, AttributeError, NotImplementedError, RuntimeError, EOFError) as err:
        if isinstance(err, ImageError):
            raise
        raise ImageError("This zip cannot be read. Copy or download it again.") from None


# Any file --------------------------------------------------------------------------------

def read(name: str, data: bytes) -> dict:
    """What a file is: {kind, chips, parts: [{offset, name, data}], version, project, firmware, note, flash, whole}.

    kind is one of known.KINDS' families: esp, pico, uf2, avr, stm32, elf or raw (nobody can tell).
    """
    if not data:
        raise ImageError("This file is empty.")
    if len(data) > MOST_BYTES:
        raise ImageError("This file is too big to be firmware (64 MB is the most).")
    if data[:2] == b"\x1f\x8b":
        raise ImageError("This file is packed (gz), for updating over Wi-Fi. Add the .bin without .gz.")
    out = {"kind": "raw", "chips": [], "version": "", "project": "", "firmware": "", "note": "", "flash": 0, "whole": True, "built": "",
           "parts": [{"offset": 0, "name": name, "data": data}]}
    if data[:4] == b"\x7fELF":
        return {**out, "kind": "elf", "firmware": "", "note": "Names the functions in a crash. It is not written to a board."}
    if data[:2] == b"MZ" or data.lstrip()[:1] in (b"<", b"{") or data[:4] == b"%PDF":
        raise ImageError("This is not firmware. A download page saved by mistake looks like this.")
    parts = zipped(data)
    if parts:
        if len(parts) == 1 and parts[0][0] < 0:
            return read(parts[0][1], parts[0][2])
        return together(parts)
    esp = esp_file(data)
    if esp:
        out.update(kind="esp", chips=esp["chips"], flash=esp["flash"], whole=esp["whole"])
        out["parts"][0]["offset"] = esp["offset"]
        return _named(out, esp["app"], data)
    pico = uf2(data)
    if pico:
        out.update(kind=pico["kind"], chips=pico["chips"], flash=pico["flash"])
        out["parts"][0]["offset"] = pico["offset"]
        out["families"] = pico["families"]
        return _named(out, None, b"".join(data[at + 32:at + 32 + 256] for at in range(0, len(data), 512)))
    hx = hexfile(data)
    if hx:
        out["parts"][0]["offset"] = hx["start"]
        if hx["start"] >= known.STM32_FLASH and hx["start"] < 0x08200000:
            out.update(kind="stm32", chips=["STM32"])
        elif hx["start"] + len(hx["data"]) <= 262144:
            out.update(kind="avr", chips=[], size=len(hx["data"]) + hx["start"])
            out["note"] = "Choose the chip it was built for."
        return _named(out, None, hx["data"])
    core = cortex(data)
    if core:
        out.update(kind="stm32", chips=["STM32"])
        out["parts"][0]["offset"], out["unsure"] = core[0], len(core) > 1
        if len(core) > 1:
            out["note"] = "This file does not say where in the chip it goes. Set that first: 08000000 for a whole program, higher for one that sits behind a printer board's or a maker's bootloader."
        return _named(out, None, data)
    if _avr(data):
        out.update(kind="avr", note="Choose the chip it was built for.", size=len(data))
        return _named(out, None, data)
    if not any(c < 9 for c in data[:4096]) and data[:4096].isascii():
        raise ImageError("This is a text file, not firmware.")
    return {**out, "note": "Nothing in this file says what it is for. Set the chip and where it goes before it can be written."}


def together(parts: list[tuple[int, str, bytes]]) -> dict:
    """An Espressif firmware that comes as several files, each with its place."""
    apps = [esp_image(b, 0) for _, n, b in parts if b[:1] == b"\xe9"]
    chips = sorted({a["chip"] for a in apps})
    if len(chips) != 1:
        raise ImageError("These files are for different chips." if chips else "There is no Espressif firmware in this zip.")
    app = next((a["app"] for a in apps if a["app"] and a["app"]["project"] != "bootloader"), None)
    out = {"kind": "esp", "chips": chips, "version": "", "project": "", "firmware": "", "note": "", "whole": True, "built": "",
           "flash": max([at + len(b) for at, _, b in parts] + [p["offset"] + p["size"] for at, _, b in parts if at <= TABLE_AT for p in partitions(b, TABLE_AT - at)]), "parts": [{"offset": at, "name": n, "data": b} for at, n, b in parts]}
    return _named(out, app, b"".join(b for _, _, b in parts))


def _named(out: dict, app: dict | None, body: bytes) -> dict:
    """Adds what the firmware calls itself."""
    out["firmware"] = marks(body)
    if app:
        out.update(version=app["version"], project=app["project"], built=app["built"], idf=app["idf"])
    found = version_in(out["firmware"], body)
    if found:
        out["version"] = found
    if out["project"] in ("arduino-lib-builder", "app-template", ""):
        out["project"] = ""
        if out["version"].startswith("esp-idf:"):   # the core's own version, not the program's
            out["version"] = ""
    return out


VERSIONS = {
    "ESPHome": rb"(?:ESPHome version |\x00)(20[0-9]{2}\.[0-9]{1,2}\.[0-9]{1,2}(?:b[0-9]+|-dev)?)\x00",
    "MicroPython": rb"MicroPython v([0-9][0-9A-Za-z.+-]{1,30})", "CircuitPython": rb"CircuitPython ([0-9][0-9A-Za-z.+-]{1,30})",
    "Grbl": rb"Grbl ([0-9]\.[0-9][a-z]?)",
}


def version_in(firmware: str, body: bytes) -> str:
    pattern = VERSIONS.get(firmware)
    m = re.search(pattern, body) if pattern else None
    return m.group(1).decode("ascii", "replace") if m else ""
