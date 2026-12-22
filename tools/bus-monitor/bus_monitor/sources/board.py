"""Board buses: I2C (smbus2), SPI (spidev, or the kernel's ioctl directly) and 1-Wire (sysfs).

On I2C and SPI the Pi is the controller: it scans and reads registers. It
cannot listen in on a bus another controller drives; a logic analyzer does
that. A scan reads one byte from each address (no quick-write probe), and
leaves 0x30-0x37 and 0x50-0x5F out unless asked, like i2cdetect.
"""

from __future__ import annotations

import errno
import fcntl
import os
import re
import struct
import threading
from pathlib import Path

from ..decoders.base import make_item
from ..decoders.custom import decode_frame
from .base import Source

RESERVED = set(range(0x30, 0x38)) | set(range(0x50, 0x60))


def open_i2c(path: str):
    from smbus2 import SMBus  # lazy

    return SMBus(int(path.rsplit("-", 1)[1]))


def scan_addresses(include_reserved: bool) -> list[int]:
    return [a for a in range(0x03, 0x78) if include_reserved or a not in RESERVED]


def block_item(defn: dict | None, data: bytes, reg: int, where: str) -> dict:
    if defn:
        item = decode_frame(defn, data)
        item["summary"] = f"{where}: {item['summary']}"
        return item
    fields = {f"reg_{reg + i:02X}": b for i, b in enumerate(data)}
    return make_item(f"{where} from 0x{reg:02X}: {data.hex(' ')}", data, fields, [], decoder="raw")


class I2cSource(Source):
    can_send = True

    def __init__(self, cfg: dict, ctx) -> None:
        super().__init__(cfg, ctx)
        self.bus = None
        self.lock = threading.Lock()
        self.present: list[int] | None = None

    def extra(self) -> dict:
        return {"present": [f"0x{a:02X}" for a in self.present or []]}

    def run(self) -> None:
        cfg = self.cfg
        opener = self.ctx.openers.get("i2c", open_i2c)
        self.bus = opener(cfg["bus"])
        self.running(f"opened {cfg['bus']}")
        while not self.stopping.is_set():
            if cfg["mode"] == "scan":
                self.emit(self.scan_once())
            else:
                self.emit(self.poll_once())
            if self.stopping.wait(cfg["interval"] if cfg["mode"] == "poll" else max(cfg["interval"], 5)):
                return

    def scan_once(self) -> dict:
        found = []
        with self.lock:
            for addr in scan_addresses(self.cfg["include_reserved"]):
                try:
                    self.bus.read_byte(addr)
                except OSError:
                    continue
                found.append(addr)
        faults = []
        before = self.present
        if before is not None:
            for addr in sorted(set(before) - set(found)):
                faults.append(f"device at 0x{addr:02X} no longer answers")
        self.present = found
        fields = {"found": [f"0x{a:02X}" for a in found]}
        appeared = sorted(set(found) - set(before or []))
        if appeared and before is not None:
            fields["new"] = [f"0x{a:02X}" for a in appeared]
        return make_item(f"{self.cfg['bus']}: {len(found)} devices " + " ".join(fields["found"]), b"", fields, faults,
                         ok=True, decoder="i2c-scan")

    def poll_once(self) -> dict:
        cfg = self.cfg
        addr, reg, count = cfg["i2c_address"], cfg["register"], cfg["count"]
        where = f"0x{addr:02X}"
        try:
            with self.lock:
                data = bytes(self.bus.read_i2c_block_data(addr, reg, count))
        except OSError as err:
            text = "no answer (NACK)" if err.errno in (errno.EREMOTEIO, errno.ENXIO, errno.EIO) else str(err)
            return make_item(f"{where}: {text}", b"", {"address": where}, [f"I2C {where}: {text}"], ok=False,
                             decoder="i2c")
        defn = self.ctx.frames.get(cfg["decoder"][7:]) if cfg["decoder"].startswith("custom:") else None
        item = block_item(defn, data, reg, where)
        item["fields"] = {"address": where, **item["fields"]}
        return item

    def write(self, addr: int, reg: int, data: bytes) -> str:
        if self.bus is None or self.state != "running":
            raise RuntimeError("the bus is not open")
        with self.lock:
            self.bus.write_i2c_block_data(addr, reg, list(data))
        return "written"

    def cleanup(self) -> None:
        bus, self.bus = self.bus, None
        if bus is not None:
            try:
                bus.close()
            except Exception:  # noqa: BLE001
                pass


# SPI ----------------------------------------------------------------------

SPI_IOC_WR_MODE = 0x40016B01
SPI_IOC_WR_BITS = 0x40016B03
SPI_IOC_WR_MAX_SPEED_HZ = 0x40046B04
SPI_IOC_MESSAGE_1 = 0x40206B00


class IoctlSpi:
    """A full-duplex transfer through /dev/spidevN.M with the kernel's ioctl, for when spidev is not installed."""

    def __init__(self, path: str, mode: int, speed: int) -> None:
        import ctypes

        self._ctypes = ctypes
        self.fd = os.open(path, os.O_RDWR)
        self.speed = speed
        fcntl.ioctl(self.fd, SPI_IOC_WR_MODE, struct.pack("B", mode))
        fcntl.ioctl(self.fd, SPI_IOC_WR_BITS, struct.pack("B", 8))
        fcntl.ioctl(self.fd, SPI_IOC_WR_MAX_SPEED_HZ, struct.pack("I", speed))

    def xfer(self, data: list[int]) -> list[int]:
        ctypes = self._ctypes
        n = len(data)
        tx = ctypes.create_string_buffer(bytes(data), n)
        rx = ctypes.create_string_buffer(n)
        # struct spi_ioc_transfer: tx_buf, rx_buf (u64), len, speed_hz (u32), delay_usecs (u16),
        # bits_per_word, cs_change, tx_nbits, rx_nbits, word_delay_usecs, pad (u8 each): 32 bytes.
        msg = struct.pack("QQIIHBBBBBB", ctypes.addressof(tx), ctypes.addressof(rx), n, self.speed, 0, 8, 0, 0, 0, 0, 0)
        buf = bytearray(msg)
        fcntl.ioctl(self.fd, SPI_IOC_MESSAGE_1, buf)
        return list(rx.raw[:n])

    def close(self) -> None:
        os.close(self.fd)


def open_spi(path: str, mode: int, speed: int):
    m = re.match(r"^/dev/spidev(\d+)\.(\d+)$", path)
    try:
        import spidev  # optional
    except ImportError:
        return IoctlSpi(path, mode, speed)
    dev = spidev.SpiDev()
    dev.open(int(m.group(1)), int(m.group(2)))
    dev.mode = mode
    dev.max_speed_hz = speed
    return dev


class SpiSource(Source):
    can_send = True

    def __init__(self, cfg: dict, ctx) -> None:
        super().__init__(cfg, ctx)
        self.dev = None
        self.lock = threading.Lock()

    def run(self) -> None:
        cfg = self.cfg
        opener = self.ctx.openers.get("spi", open_spi)
        self.dev = opener(cfg["device"], cfg["spi_mode"], cfg["speed"])
        self.running(f"opened {cfg['device']} mode {cfg['spi_mode']} at {cfg['speed']} Hz")
        defn = self.ctx.frames.get(cfg["decoder"][7:]) if cfg["decoder"].startswith("custom:") else None
        while not self.stopping.is_set():
            tx = [cfg["register"] | cfg["read_flag"]] + [0] * cfg["count"]
            with self.lock:
                rx = self.dev.xfer(list(tx))
            data = bytes(rx[1:])
            self.counts["bytes"] += len(data)
            self.emit(block_item(defn, data, cfg["register"], cfg["device"]))
            if self.stopping.wait(cfg["interval"]):
                return

    def transfer(self, data: bytes) -> bytes:
        if self.dev is None or self.state != "running":
            raise RuntimeError("the device is not open")
        with self.lock:
            return bytes(self.dev.xfer(list(data)))

    def cleanup(self) -> None:
        dev, self.dev = self.dev, None
        if dev is not None:
            try:
                dev.close()
            except Exception:  # noqa: BLE001
                pass


# 1-Wire -------------------------------------------------------------------

# Family 00 does not exist: the kernel makes such sensors up when the pin has nothing on it.
W1_NAME = re.compile(r"^(?!00)[0-9a-f]{2}-[0-9a-f]{12}$")
FAMILIES = {"10": "DS18S20", "22": "DS1822", "28": "DS18B20", "3b": "MAX31850", "42": "DS28EA00"}


def read_w1(folder: Path) -> dict:
    """One device folder: its temperature and the CRC check from w1_slave, or the temperature file."""
    name = folder.name
    fields: dict = {"device": name, "family": FAMILIES.get(name[:2], f"family {name[:2]}")}
    faults: list[str] = []
    slave = folder / "w1_slave"
    raw = b""
    if slave.exists():
        text = slave.read_text(errors="replace")[:400]
        raw = text.encode()
        lines = text.strip().splitlines()
        if len(lines) < 2 or "crc=" not in lines[0]:
            return make_item(f"{name}: no reading", raw, fields, [f"1-Wire {name}: unreadable w1_slave"], ok=False,
                             decoder="w1")
        if not lines[0].strip().endswith("YES"):
            faults.append(f"1-Wire {name}: CRC check failed (noise, a long cable, or a weak pull-up)")
        m = re.search(r"t=(-?\d+)", lines[1])
        milli = int(m.group(1)) if m else None
    elif (folder / "temperature").exists():
        text = (folder / "temperature").read_text().strip()
        raw = text.encode()
        milli = int(text) if re.fullmatch(r"-?\d+", text) else None
    else:
        return make_item(f"{name}: present", b"", fields, [], decoder="w1")
    if milli is None:
        faults.append(f"1-Wire {name}: no temperature in the reading")
        return make_item(f"{name}: no temperature", raw, fields, faults, ok=False, decoder="w1")
    temp = milli / 1000
    fields["temperature"] = temp
    if milli == 85000:
        faults.append(f"1-Wire {name}: 85.0 °C is the power-on value: the conversion did not run (power or wiring)")
    return make_item(f"{name} {FAMILIES.get(name[:2], '')}: {temp:.3f} °C", raw, fields, faults,
                     ok=not any("CRC" in f for f in faults), units={"temperature": "°C"}, decoder="w1")


class OneWireSource(Source):
    def __init__(self, cfg: dict, ctx) -> None:
        super().__init__(cfg, ctx)
        self.known: set[str] = set()

    def run(self) -> None:
        folder = self.ctx.root / "sys/bus/w1/devices"
        if not folder.is_dir():
            raise OSError("no 1-Wire bus: add dtoverlay=w1-gpio to /boot/firmware/config.txt and restart")
        self.running("reading /sys/bus/w1/devices")
        while not self.stopping.is_set():
            names = {p.name for p in folder.iterdir() if W1_NAME.match(p.name)}
            for gone in sorted(self.known - names):
                self.emit(make_item(f"{gone}: gone from the bus", b"", {"device": gone},
                                    [f"1-Wire {gone}: no longer on the bus"], ok=True, decoder="w1"))
            self.known = names
            if not names:
                self.emit(make_item("no 1-Wire devices found", b"", {}, [], decoder="w1"))
            for name in sorted(names):
                try:
                    self.emit(read_w1(folder / name))
                except OSError as err:
                    self.emit(make_item(f"{name}: {err}", b"", {"device": name}, [f"1-Wire {name}: {err}"],
                                        ok=False, decoder="w1"))
            if self.stopping.wait(self.cfg["interval"]):
                return
