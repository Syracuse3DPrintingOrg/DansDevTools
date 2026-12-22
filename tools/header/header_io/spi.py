"""SPI through /dev/spidevN.M: what flash chip is there, and a copy of it in a file.

Only reads: 9F asks a chip who it is, 5A reads its own description, 03 (or 13 on a chip over 16 MB) reads memory.
Sending anything else goes through the writes switch in app.py.
"""

from __future__ import annotations

import fcntl
import glob
import hashlib
import os
import re
import struct
import threading
import time
import zlib
from pathlib import Path

from .hardware import BoardError

WR_MODE, WR_BITS, WR_SPEED, MESSAGE = 0x40016B01, 0x40016B03, 0x40046B04, 0x40206B00
CHUNK = 4000            # under the driver's buffer of 4096 with the command in front
MAX_BYTES = 64 * 1024 * 1024
PINS = {(0, 0): "chip select on GPIO 8", (0, 1): "chip select on GPIO 7", (1, 0): "chip select on GPIO 18",
        (1, 1): "chip select on GPIO 17", (1, 2): "chip select on GPIO 16"}
MAKERS = {0xEF: "Winbond", 0xC2: "Macronix", 0x20: "Micron or XMC", 0x01: "Spansion or Infineon", 0xBF: "Microchip (SST)",
          0x1F: "Adesto or Renesas", 0xC8: "GigaDevice", 0x9D: "ISSI", 0x1C: "Eon", 0x0B: "XTX", 0x85: "Puya", 0x5E: "Zbit",
          0x68: "Boya", 0xA1: "Fudan", 0x8C: "ESMT", 0xBA: "Zetta", 0x25: "Boya", 0x7F: "ISSI", 0x04: "Fujitsu (FRAM)",
          0x37: "AMIC", 0x62: "Sanyo", 0xAD: "Hynix", 0x2C: "Micron", 0x4A: "ISSI", 0xCD: "Tsingteng", 0x54: "Zbit"}
FAMILY = {(0xEF, 0x40): "W25Q", (0xEF, 0x60): "W25Q (1.8 V)", (0xEF, 0x70): "W25Q", (0xEF, 0x30): "W25X", (0xC2, 0x20): "MX25L",
          (0xC2, 0x25): "MX25U (1.8 V)", (0xC2, 0x28): "MX25R", (0x20, 0xBA): "N25Q or MT25QL", (0x20, 0x40): "XM25QH",
          (0x20, 0x71): "M25PX", (0x20, 0x20): "M25P", (0xC8, 0x40): "GD25Q", (0xC8, 0x60): "GD25LQ (1.8 V)", (0x9D, 0x60): "IS25LP",
          (0x9D, 0x70): "IS25WP (1.8 V)", (0x01, 0x02): "S25FL", (0x01, 0x40): "S25FL", (0xBF, 0x25): "SST25VF",
          (0xBF, 0x26): "SST26VF", (0x1C, 0x70): "EN25QH", (0x1C, 0x30): "EN25Q", (0x0B, 0x40): "XT25F", (0x85, 0x60): "P25Q",
          (0x68, 0x40): "BY25Q"}


class Spi:
    def __init__(self, path: str) -> None:
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_CLOEXEC)
        except OSError as err:
            if err.errno in (1, 13):
                raise BoardError("This tool is not allowed to use SPI. Its user needs the spi group.") from None
            raise BoardError("That SPI port is not there. It may be switched off in the device's settings.") from None

    def transfer(self, data: bytes, hz: int = 1_000_000, mode: int = 0) -> bytes:
        out, into = bytearray(data), bytearray(len(data))
        import ctypes
        a, b = (ctypes.c_uint8 * len(out)).from_buffer(out), (ctypes.c_uint8 * len(into)).from_buffer(into)
        try:
            fcntl.ioctl(self.fd, WR_MODE, struct.pack("B", mode))
            fcntl.ioctl(self.fd, WR_BITS, struct.pack("B", 8))
            fcntl.ioctl(self.fd, WR_SPEED, struct.pack("I", hz))
            fcntl.ioctl(self.fd, MESSAGE, struct.pack("<QQIIHBBBBBB", ctypes.addressof(a), ctypes.addressof(b), len(out), hz,
                                                      0, 8, 0, 0, 0, 0, 0))
        except OSError:
            raise BoardError("The SPI transfer did not go through. Try a lower speed.") from None
        del a, b
        return bytes(into)

    def close(self) -> None:
        os.close(self.fd)


def ports(dev: str = "/dev") -> list[dict]:
    """The header's SPI ports. Bus 10 on a Raspberry Pi 5 is the board's own start-up memory and is left out."""
    out = []
    for path in sorted(glob.glob(f"{dev}/spidev*.*")):
        m = re.fullmatch(r"spidev(\d+)\.(\d+)", Path(path).name)
        if m and int(m[1]) < 10:
            bus, chip = int(m[1]), int(m[2])
            out.append({"id": f"{bus}.{chip}", "name": f"SPI {bus}, chip select {chip}",
                        "where": PINS.get((bus, chip), "see the pins"), "path": path})
    return out


OFF = {"title": "SPI is off on this device",
       "text": "The SPI pins (GPIO 7 to 11) are ordinary pins until SPI is switched on in the device's start-up settings. It takes "
               "one line and a restart.", "steps": [["/boot/firmware/config.txt", "dtparam=spi=on"]]}


def identify(port, hz: int = 1_000_000) -> dict:
    """What answers to 9F on this port: {"found", "says", "maker", "part", "size", "id"}."""
    raw = port.transfer(b"\x9f" + bytes(5), hz)[1:]
    ident = raw[:3]
    out = {"found": False, "id": ident.hex(" ").upper(), "maker": "", "part": "", "size": 0, "says": "", "more": ""}
    if set(raw) == {0xFF}:
        return {**out, "says": "Nothing answered.", "more": "The data line stayed high. Check that the chip has power, and that "
                "MISO (GPIO 9) goes to its DO pin."}
    if set(raw) == {0x00}:
        return {**out, "says": "Nothing answered.", "more": "The data line stayed low, as it does with nothing connected. Check the "
                "chip select wire, power and ground. A display or a sensor often does not answer this question at all."}
    if port.transfer(b"\x9f" + bytes(5), hz)[1:4] != ident:
        return {**out, "says": "Something answered, differently each time.", "more": "The wires may be too long or loose for this "
                "speed. Shorten them, or read slower."}
    maker, kind, capacity = ident
    size = 1 << capacity if 0x10 <= capacity <= 0x19 else 1 << (capacity - 6) if 0x20 <= capacity <= 0x25 else 0
    described = _described_size(port, hz)
    size = described or size
    name = MAKERS.get(maker, "")
    family = FAMILY.get((maker, kind), "")
    # The number in a part's name is its size in Mbit, with a 0 after it under 16: a W25Q80 holds 1 MB.
    stem, _, volts = family.partition(" (")
    mbit = size // 131072
    part = f"{stem}{mbit}{'0' if mbit < 16 else ''}{' (' + volts if volts else ''}" if stem and mbit and " or " not in stem else family
    if not name and not size:
        return {**out, "says": "Something answered, but not a memory chip this tool knows.", "more": f"It said {out['id']}."}
    return {**out, "found": bool(size), "maker": name, "part": part, "size": size,
            "says": f"{name or 'A flash chip'} {part}".strip() + (f", {size_text(size)}" if size else ""),
            "more": "" if size else "It did not say how big it is, so it cannot be copied here."}


def size_text(size: int) -> str:
    return f"{size // 1048576} MB" if size >= 1048576 else f"{size // 1024} kB"


def _described_size(port, hz: int) -> int:
    """The size from the chip's own table (SFDP), which most made since about 2011 have."""
    head = port.transfer(b"\x5a\x00\x00\x00\x00" + bytes(16), hz)[5:]
    if head[:4] != b"SFDP":
        return 0
    at = head[12:15]
    table = port.transfer(b"\x5a" + bytes([at[2], at[1], at[0], 0]) + bytes(8), hz)[5:]
    bits = int.from_bytes(table[4:8], "little")
    size = (1 << (bits & 0x7FFFFFFF)) // 8 if bits >> 31 and bits & 0x7FFFFFFF < 40 else (bits + 1) // 8
    return size if 4096 <= size <= 1 << 28 and size & (size - 1) == 0 else 0


class Copy:
    """Reads a whole chip into a file, twice, so that a bad wire shows as two different copies."""

    def __init__(self, folder: Path) -> None:
        self.folder, self.lock = folder, threading.Lock()
        self.state = {"state": "idle", "done": 0, "size": 0, "says": ""}
        self.stop = threading.Event()

    def path(self) -> Path:
        return self.folder / "flash.bin"

    def start(self, port, size: int, hz: int, name: str) -> None:
        with self.lock:
            if self.state["state"] == "running":
                raise BoardError("A chip is being copied. Stop that first.")
            if not 4096 <= size <= MAX_BYTES:
                raise BoardError("A chip from 4 kB to 64 MB can be copied here.")
            self.stop = threading.Event()
            self.state = {"state": "running", "done": 0, "size": size, "says": "", "name": name, "began": time.time(), "hz": hz}
        threading.Thread(target=self._run, args=(port, size, hz), daemon=True).start()

    def _pass(self, port, size: int, hz: int, start: int, out=None) -> tuple[str, int, int]:
        sha, crc, blank = hashlib.sha256(), 0, 0
        for at in range(0, size, CHUNK):
            if self.stop.is_set():
                raise BoardError("Stopped.")
            n = min(CHUNK, size - at)
            head = b"\x13" + at.to_bytes(4, "big") if size > 1 << 24 else b"\x03" + at.to_bytes(3, "big")
            data = port.transfer(head + bytes(n), hz)[len(head):]
            sha.update(data)
            crc = zlib.crc32(data, crc)
            blank += data.count(0xFF)
            if out:
                out.write(data)
            self.state["done"] = start + at + n
        return sha.hexdigest(), crc, blank

    def _run(self, port, size: int, hz: int) -> None:
        part = self.folder / "flash.part"
        try:
            with open(part, "wb") as out:
                sha, crc, blank = self._pass(port, size, hz, 0, out)
            again, _, _ = self._pass(port, size, hz, size)
            os.replace(part, self.path())
            same = sha == again
            self.state.update(state="done", sha256=sha, crc32=f"{crc:08X}", same=same, blank=round(100 * blank / size, 1),
                              took=round(time.time() - self.state["began"], 1),
                              says="Read twice, and both copies are the same." if same else
                              "Read twice, and the two copies differ. Shorten the wires or read slower, then copy it again.")
        except (BoardError, OSError) as err:
            part.unlink(missing_ok=True)
            self.state.update(state="failed", says=str(err) if isinstance(err, BoardError) else
                              "The copy could not be kept: the device's storage may be full.")
        finally:
            port.close()
