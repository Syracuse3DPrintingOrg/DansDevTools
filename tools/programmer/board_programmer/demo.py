"""Made-up boards, for looking around without any and for the tests.

/panel?demo=1 runs the whole tool on them: a sysfs of their own, pseudo-terminals that talk like the
real firmware does (the logs are from real boots), and pretend.py in place of the flashing station.
Nothing here can reach a real board: its bench has its own folders for all three.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import pty
import shutil
import struct
import sys
import tempfile
import threading
import time
import tty
from pathlib import Path

from benchkit import builtin

from . import images, improv, known, serialport
from .ports import HelperError

MB = 1024 * 1024
ROM = ("ets Jul 29 2019 12:21:46\r\n\r\nrst:0x1 (POWERON_RESET),boot:0x13 (SPI_FAST_FLASH_BOOT)\r\nconfigsip: 0, SPIWP:0xee\r\nclk_drv:0x00,q_drv:0x00,d_drv:0x00,cs0_drv:0x00,hd_drv:0x00,wp_drv:0x00\r\n"
       "mode:DIO, clock div:2\r\nload:0x3fff0030,len:6148\r\nload:0x40078000,len:15920\r\nho 0 tail 12 room 4\r\nload:0x40080400,len:3852\r\nentry 0x40080638\r\n")
ESPHOME = ("\x1b[0;32mI (359) boot: ESP-IDF v5.5.6 2nd stage bootloader\x1b[0m\r\n\x1b[0;32mI (421) boot.esp32: SPI Flash Size : {flash}MB\x1b[0m\r\n\x1b[0;32mI (962) boot: Loaded app from partition at offset 0x10000\x1b[0m\r\n",
           "\x1b[0;32m[I][logger:171]: Log initialized\x1b[0m\r\n\x1b[0;35m[C][component:209]: Setup safe_mode took 1ms\x1b[0m\r\n\x1b[0;32m[I][app:029]: Running through setup()\x1b[0m\r\n",
           "\x1b[0;35m[C][wifi:617]: Setting up Wi-Fi\x1b[0m\r\n\x1b[0;33m[W][wifi:801]: No Wi-Fi network is set. Waiting for one over USB\x1b[0m\r\n\x1b[0;32m[I][app:062]: setup() finished successfully!\x1b[0m\r\n",
           "\x1b[0;32m[I][app:100]: ESPHome version {version} compiled on 2026-11-24 01:00:11 +0000\x1b[0m\r\n")
ESPHOME_ON = ("\x1b[0;36m[D][sensor:131]: 'Uptime': Sending state {n}.00000 s with 0 decimals of accuracy\x1b[0m\r\n", "\x1b[0;36m[D][sensor:131]: 'Wi-Fi Signal': Sending state -{r}.00000 dBm with 0 decimals of accuracy\x1b[0m\r\n",
              "\x1b[0;36m[D][binary_sensor:048]: 'Door': New state is OFF\x1b[0m\r\n", "\x1b[0;33m[W][component:522]: ethernet_info took a long time for an operation (68 ms)\x1b[0m\r\n")
TASMOTA = ("\r\n00:00:00.013 HDW: ESP32-D0WDQ6 v3.1 \r\n00:00:00.379 UFS: FlashFS mounted with 312 kB free\r\n00:00:00.521 CFG: Loaded from file, Count 41\r\n",
           "00:00:00.435 QPC: Count 1\r\n00:00:00.255 BRY: Berry initialized, RAM used 5018 bytes\r\n", "00:00:01.074 Project tasmota - Tasmota Version {version}(release-tasmota32)-3.3.12(2026-12-17T15:32:06)\r\n",
           "00:00:04.688 WIF: Connected\r\n00:00:05.120 HTP: Web server active on tasmota-4F21A0 with IP address 192.0.2.44\r\n")
TASMOTA_ON = ("00:0{m}:{s:02d}.{n:03d} RSL: SENSOR = {{\"Time\":\"2026-12-22T10:0{m}:{s:02d}\",\"ENERGY\":{{\"Power\":{r},\"Voltage\":121}}}}\r\n",)
PYTHON = ("Performing initial setup\r\nMicroPython v{version} on 2026-08-24; Generic ESP32 module with ESP32\r\nType \"help()\" for more information.\r\n>>> ",)
WLED = ("Ada\r\n",)
GRBL = ("\r\nGrbl 1.1h ['$' for help]\r\n",)
BLANK = ("invalid header: 0xffffffff\r\n",) * 6
IMAGE_LOOP = "assert failed: do_core_init startup.c:328 (flash_ret == ESP_OK)\r\n\r\nBacktrace: 0x40081a55:0x3ffe3b30 0x4008705d:0x3ffe3b50\r\n\r\nRebooting...\r\n"


# Firmware files with real structure and made-up insides ------------------------------------------

def segment(where: int, body: bytes) -> bytes:
    body += b"\0" * (-len(body) % 4)
    return struct.pack("<II", where, len(body)) + body


def esp_app(chip: str, project: str = "", version: str = "", words: bytes = b"", size: int = 4096, flash: int = 4, desc: bool = True, seed: int = 1) -> bytes:
    """An Espressif image whose checksums are right. desc: with the app's own name and version in it."""
    info = (struct.pack("<4I", images.APP_MAGIC, 0, 0, 0) + version.encode()[:31].ljust(32, b"\0") + project.encode()[:31].ljust(32, b"\0") + b"01:00:11".ljust(16, b"\0")
            + b"Nov 24 2026".ljust(16, b"\0") + b"v5.5.6".ljust(32, b"\0") + bytes(32) + bytes(80)) if desc else b""
    filler = hashlib.shake_128(f"{project}{version}{seed}".encode()).digest(max(0, size - len(info) - len(words) - 200))
    segments = [segment(0x3F400020, info + b"\0" + words + b"\0" + filler), segment(0x40080000, bytes(64))]
    power = {1: 0, 2: 1, 4: 2, 8: 3, 16: 4}[flash]
    number = next(n for n, c in known.ESP_IDS.items() if c == chip)
    head = bytes([0xE9, len(segments), 2, power << 4]) + struct.pack("<I", 0x40080000) + bytes([0xEE, 0, 0, 0]) + struct.pack("<H", number) + bytes(9) + b"\1"
    out = head + b"".join(segments)
    check = 0xEF
    for s in segments:
        for b in s[8:]:
            check ^= b
    out += b"\0" * (15 - len(out) % 16) + bytes([check])
    return out + hashlib.sha256(out).digest()


def table(rows: list[tuple[str, int, int, int, int]]) -> bytes:
    return b"".join(images.TABLE_MAGIC + struct.pack("<BBII", kind, sub, at, size) + name.encode().ljust(16, b"\0") + bytes(4) for name, kind, sub, at, size in rows).ljust(0xC00, b"\xff")


USUAL = [("nvs", 1, 2, 0x9000, 0x5000), ("otadata", 1, 0, 0xE000, 0x2000), ("app0", 0, 0x10, 0x10000, 0x140000), ("app1", 0, 0x11, 0x150000, 0x140000), ("spiffs", 1, 0x82, 0x290000, 0x160000)]


def esp_full(chip: str, project: str, version: str, words: bytes = b"", size: int = 600_000, flash: int = 4, rows=None, seed: int = 1) -> bytes:
    """A factory image: bootloader, partition table, app."""
    rows, boot = rows or USUAL, known.ESP_BOOT_AT.get(chip, 0)
    app_at = next(at for _, kind, _, at, _ in rows if kind == 0)
    out = bytearray(b"\xff" * app_at)
    first = esp_app(chip, desc=False, size=2000, flash=flash)
    out[boot:boot + len(first)] = first
    out[0x8000:0x8C00] = table(rows)
    return bytes(out) + esp_app(chip, project, version, words, size, flash, seed=seed)


def uf2(data: bytes, family: int = 0xE48BFF56, at: int = 0x10000000) -> bytes:
    data += b"\0" * (-len(data) % 256)
    n = len(data) // 256
    return b"".join(struct.pack("<8I", 0x0A324655, 0x9E5D5157, 0x2000, at + i * 256, 256, i, n, family) + data[i * 256:i * 256 + 256] + bytes(220) + struct.pack("<I", 0x0AB16F30) for i in range(n))


def hexed(data: bytes, start: int = 0) -> bytes:
    out, high = [], -1
    for i in range(0, len(data), 16):
        at = start + i
        if at >> 16 != high:
            high = at >> 16
            row = bytes([2, 0, 0, 4]) + high.to_bytes(2, "big")
            out.append(row)
        body = data[i:i + 16]
        out.append(bytes([len(body)]) + (at & 0xFFFF).to_bytes(2, "big") + b"\0" + body)
    out.append(bytes([0, 0, 0, 1]))
    return b"".join(b":" + (r + bytes([-sum(r) & 0xFF])).hex().upper().encode() + b"\n" for r in out)


def garble(data: bytes, sent: int, read: int) -> bytes:
    """What a port set to one speed makes of bytes sent at another: the line's levels, sampled at the wrong times."""
    if abs(sent - read) / sent < 0.02:
        return data
    levels = [1] * 3
    for b in data[:600]:
        levels += [0, *((b >> i) & 1 for i in range(8)), 1]
    levels += [1] * 12
    out, t, step = bytearray(), 0.0, sent / read
    while t < len(levels):
        if levels[int(t)]:
            t += step / 8
            continue
        bits = [levels[min(len(levels) - 1, int(t + step * (i + 1.5)))] for i in range(8)]
        out.append(sum(b << i for i, b in enumerate(bits)))
        t += step * 9.5
    return bytes(out)


# A board --------------------------------------------------------------------------------------------

class Pretend:
    """One board: its place in sysfs, its folder for pretend.py, and its serial port with firmware behind it."""

    def __init__(self, home: Path, path: str, vid: int, pid: int, maker: str, product: str, serial: str = "", tty_name: str = "", dev: int = 5, speed: int = 115200, disk: str = "", **board) -> None:
        self.home, self.path, self.tty, self.speed = home, path, tty_name, speed
        self.usb = {"idVendor": f"{vid:04x}", "idProduct": f"{pid:04x}", "manufacturer": maker, "product": product, "serial": serial, "busnum": path.split("-")[0], "devnum": str(dev), "bDeviceClass": "00"}
        self.folder = home / "boards" / path
        self.folder.mkdir(parents=True, exist_ok=True)
        self.info = {"path": path, "tty": tty_name, "dev": dev, "flash": 4 * MB, "mac": "", "chip": "", **board}
        self.flash = self.folder / "flash.bin"
        self.disk = disk
        self.save()
        if not self.flash.exists():
            self.flash.write_bytes(b"\xff" * self.info["flash"])
        self.dtr = self.rts = True
        self.master, self.quit, self.thread = -1, threading.Event(), None
        self.queue: list[tuple[float, bytes]] = []
        self.running, self.joined, self.reset_at = "", False, 0.0
        self.sent: list[bytes] = []
        self.plug()

    def save(self, **more) -> None:
        self.info.update(more)
        tmp = self.folder / "board.tmp"
        tmp.write_text(json.dumps(self.info))
        tmp.replace(self.folder / "board.json")

    @property
    def port(self) -> str:
        return str(self.home / "dev" / self.tty)

    # Plugged in or not --------------------------------------------------------------------------------

    def plug(self) -> None:
        base = self.home / "sys/bus/usb/devices"
        dev = base / self.path
        tmp = base / f".{self.path}"
        shutil.rmtree(tmp, ignore_errors=True)
        face = tmp / f"{self.path}:1.0"
        face.mkdir(parents=True)
        for k, v in self.usb.items():
            if v:
                (tmp / k).write_text(v + "\n")
        (tmp / "dev").write_text(f"189:{self.info['dev']}\n")
        (face / "bInterfaceClass").write_text("08\n" if self.disk else "ff\n")
        if self.tty:
            (face / self.tty).mkdir()
            cls = self.home / "sys/class/tty" / self.tty
            cls.mkdir(parents=True, exist_ok=True)
            (cls / "dev").write_text(f"188:{int(self.tty[6:])}\n" if "USB" in self.tty else f"166:{int(self.tty[6:])}\n")
        if self.disk:
            (face / f"host0/target0:0:0/0:0:0:0/block/{self.disk}").mkdir(parents=True)
            cls = self.home / "sys/class/block" / self.disk
            cls.mkdir(parents=True, exist_ok=True)
            (cls / "size").write_text("65536\n")
            (cls / "dev").write_text("8:16\n")
        if self.tty and self.master < 0:
            self.master, slave = pty.openpty()
            tty.setraw(slave)
            os.set_blocking(self.master, False)
            link = Path(self.port)
            link.parent.mkdir(exist_ok=True)
            link.unlink(missing_ok=True)
            link.symlink_to(os.ttyname(slave))
            self.slave = slave   # kept open here, so the terminal outlives whoever opens and closes it
            serialport.PRETEND[self.port] = self
        if not self.thread or not self.thread.is_alive():
            self.quit.clear()
            self.thread = threading.Thread(target=self.live, name=f"pretend-{self.path}", daemon=True)
            self.thread.start()
        shutil.rmtree(dev, ignore_errors=True)
        tmp.replace(dev)
        self.save(away=False)

    def unplug(self) -> None:
        shutil.rmtree(self.home / "sys/bus/usb/devices" / self.path, ignore_errors=True)
        self.save(away=True)
        serialport.PRETEND.pop(self.port, None)
        self.quit.set()
        self.thread.join(2)
        if self.master >= 0:
            Path(self.port).unlink(missing_ok=True)
            os.close(self.slave)
            os.close(self.master)
            self.master = -1

    def become(self, **usb) -> None:
        """Show up as something else in the same place, as a board does when it changes mode."""
        self.usb.update({k: v for k, v in usb.items() if k in self.usb})
        self.info["dev"] = self.info["dev"] + 1
        self.usb["devnum"] = str(self.info["dev"])
        self.plug()

    def swap(self, **board) -> None:
        """Another board on the same adapter."""
        self.save(**board)
        self.flash.write_bytes(b"\xff" * self.info["flash"])
        self.running = ""

    # Its lines and its firmware ------------------------------------------------------------------------

    def lines(self) -> dict:
        return {"dtr": self.dtr, "rts": self.rts}

    def set_lines(self, dtr: bool, rts: bool) -> None:
        held, self.dtr, self.rts = self.rts and not self.dtr, dtr, rts
        if held and not (rts and not dtr) and self.info["chip"].startswith("ESP"):
            self.start("bootloader" if dtr and not rts else "boot")

    def start(self, how: str = "boot") -> None:
        """Restart, and say what the firmware in its flash says."""
        now, self.queue, self.joined = time.monotonic(), [], False
        self.reset_at = now
        if how == "bootloader":
            self.running = ""
            if self.info["chip"].startswith("ESP"):
                self.queue.append((now + 0.05, (ROM.replace("0x13 (SPI_FAST_FLASH_BOOT)", "0x3 (DOWNLOAD_BOOT(UART0/UART1/SDIO_REI_REO_V2))").split("configsip")[0] + "waiting for download\r\n").encode()))
            return
        rom, texts, at = ROM, (), now + 0.05
        got = self.image()
        if not self.info["chip"].startswith("ESP"):
            rom, texts = "", GRBL if b"Grbl" in self.flash.read_bytes()[:40000] else ()
            self.running = "Grbl" if texts else ""
        elif got is None:
            rom, texts, self.running = ROM.split("configsip")[0], BLANK, ""
        elif got["flash"] > self.info["flash"]:
            self.running = ""
            big = f"E (412) spi_flash: Detected size({self.info['flash'] // 1024}k) smaller than the size in the binary image header({got['flash'] // 1024}k). Probe failed.\r\n" + IMAGE_LOOP
            texts = (big, ROM, big, ROM, big)
        else:
            self.running = got["firmware"] or got["project"]
            texts = {"ESPHome": ESPHOME, "Tasmota": TASMOTA, "MicroPython": PYTHON, "WLED": WLED}.get(got["firmware"], ())
            if self.info.get("crashes"):
                texts = (*texts[:1], *[x for _ in range(4) for x in ("Guru Meditation Error: Core  1 panic'ed (LoadProhibited). Exception was unhandled.\r\n\r\nBacktrace: 0x400d1a2b:0x3ffb1f50\r\n\r\nRebooting...\r\n", ROM)])
        if self.info.get("mute"):
            return
        if rom:
            self.queue.append((at, rom.encode()))
        for text in texts:
            at += 0.35 if not self.info.get("quick") else 0.02
            words = {"version": got["version"] if got else "", "flash": self.info["flash"] // MB, "n": 0, "r": 0}
            for k, v in words.items():
                text = text.replace("{" + k + "}", str(v))
            self.queue.append((at, text.encode()))

    def image(self) -> dict | None:
        """What is in its flash, when that can start."""
        raw = self.flash.read_bytes()
        rows = images.partitions(raw, images.TABLE_AT)
        boot = known.ESP_BOOT_AT.get(self.info["chip"], 0)
        if not rows or raw[boot:boot + 1] != b"\xe9":
            return None
        app = next((p for p in rows if p["type"] == 0), None)
        try:
            got = images.esp_image(raw, app["offset"]) if app else None
        except images.ImageError:
            got = None
        if not got or not got["app"]:
            return None
        named = images._named({"firmware": "", "version": "", "project": "", "built": "", "idf": ""}, got["app"], raw[app["offset"]:got["end"]])
        return {**named, "flash": images.FLASH_SIZES.get(raw[boot + 3] >> 4, 0) * MB}

    def baud(self) -> int:
        raw = fcntl.ioctl(self.master, serialport.TCGETS2, bytes(44))
        return struct.unpack_from("<I", raw, 40)[0]

    def say(self, data: bytes) -> None:
        out = data if "ACM" in self.tty else garble(data, self.speed, self.baud())
        # Nobody reading: the bytes are lost, as they are on a wire.
        waiting = struct.unpack("i", fcntl.ioctl(self.slave, 0x541B, bytes(4)))[0]
        if waiting < 3000:
            os.write(self.master, out)

    def live(self) -> None:
        begun, last, n = time.monotonic(), 0.0, 0
        reader = improv.Reader()
        while not self.quit.wait(0.02):
            order = self.folder / "do"
            if order.exists():
                how = order.read_text()
                order.unlink(missing_ok=True)
                self.done(how)
            if self.master < 0:
                continue
            now = time.monotonic()
            try:
                while self.queue and self.queue[0][0] <= now:
                    self.say(self.queue.pop(0)[1])
                if self.running in ("ESPHome", "Tasmota") and not self.queue and not self.info.get("quiet") and now - last > 1.7 and now - self.reset_at > 3:
                    last, n = now, n + 1
                    rows = ESPHOME_ON if self.running == "ESPHome" else TASMOTA_ON
                    t = int(now - begun)
                    self.say(rows[n % len(rows)].format(n=t, r=40 + n * 7 % 23, m=t // 60 % 10, s=t % 60).encode())
                try:
                    got = os.read(self.master, 4096)
                except (BlockingIOError, OSError):
                    got = b""
                if got:
                    self.sent.append(got)
                    self.answer(got, reader)
            except OSError:
                continue

    def done(self, how: str) -> None:
        """A program let go of the board."""
        if self.info["chip"].startswith("RP") and how == "boot":
            self.save(bootsel=False)
            self.become(idProduct="000a", product="Pico")
        elif self.info["chip"].startswith("RP"):
            self.save(bootsel=True)
            self.become(idProduct="0003" if self.info["chip"] == "RP2040" else "000f", product="RP2 Boot")
        else:
            self.start(how)

    def answer(self, got: bytes, reader: improv.Reader) -> None:
        for kind, data in reader.feed(got):
            if kind != improv.CALL or self.running not in ("ESPHome", "WLED") or time.monotonic() - self.reset_at < (0 if self.info.get("quick") else 1):
                continue
            command = data[0]
            if command == improv.CURRENT:
                self.say(improv.packet(improv.STATE, bytes([4 if self.joined else 2])))
            elif command == improv.INFO:
                self.say(result(improv.INFO, [self.running, (self.image() or {}).get("version", ""), self.info["chip"], "garage-door"]))
            elif command == improv.SCAN:
                for row in (["Workshop", "-52", "YES"], ["Guest", "-61", "NO"], ["Printer Setup", "-79", "YES"]):
                    self.say(result(improv.SCAN, row))
                self.say(result(improv.SCAN, []))
            elif command == improv.JOIN:
                self.say(improv.packet(improv.STATE, b"\3"))
                n = data[2]
                password = data[4 + n:4 + n + data[3 + n]].decode()
                if password == "wrong-password":
                    self.queue.append((time.monotonic() + 0.6, improv.packet(improv.ERROR, b"\3")))
                else:
                    self.joined = True
                    self.queue.append((time.monotonic() + 0.8, improv.packet(improv.STATE, b"\4") + result(improv.JOIN, ["http://192.0.2.51"])))
        if b"IMPROV" in got:
            return
        if self.running == "MicroPython":
            self.say(got.replace(b"\r", b"\r\n>>> ") if b"\r" in got else got)
        elif self.running == "Grbl":
            self.say(b"ok\r\n" if b"?" not in got else b"<Idle|MPos:0.000,0.000,0.000|FS:0,0>\r\n")


def result(command: int, rows: list[str]) -> bytes:
    body = b"".join(bytes([len(r.encode())]) + r.encode() for r in rows)
    return improv.packet(improv.RESULT, bytes([command, len(body)]) + body)


class World:
    """A folder with a sysfs, serial ports, programs and boards in it."""

    def __init__(self, home: Path | None = None, pace: float = 1.0) -> None:
        self.made = home is None
        self.home = home or Path(tempfile.mkdtemp(prefix="programmer-demo-"))
        for name in ("sys/bus/usb/devices", "dev", "boards", "bin", "state"):
            (self.home / name).mkdir(parents=True, exist_ok=True)
        script = Path(__file__).with_name("pretend.py")
        for name in ("esptool", "espefuse", "avrdude", "picotool", "openocd", "dfu-util", "stm32flash", "flashrom"):
            p = self.home / "bin" / name
            p.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I "{script}" {name} "$@"\n')
            p.chmod(0o755)
        self.env = {"PROGRAMMER_PRETEND": str(self.home), "PROGRAMMER_PRETEND_PACE": str(pace)}
        self.boards: dict[str, Pretend] = {}
        self.open: list[dict] = []     # what other programs have open
        self.blind = False

    def add(self, path: str, *args, **more) -> Pretend:
        self.boards[path] = Pretend(self.home, path, *args, **more)
        return self.boards[path]

    def holders(self) -> dict:
        if self.blind:
            raise OSError("cannot look")
        return {"holders": self.open, "mounted": []}

    def helper(self, m: dict, timeout: float = 5.0) -> dict:
        """The root helper's answers for a bootloader drive."""
        if m["do"] == "built-in":
            try:
                if m["op"] == "remove":
                    return {"board": builtin.remove(m["id"], self.home / "etc")}
                titles = {"sdr-monitor": "SDR Monitor"}
                return {"board": builtin.add(m, m["name"], m["tool"], titles.get(m["tool"], m["tool"]), "the demo", self.home / "etc")}
            except builtin.BuiltInError as err:
                raise HelperError(str(err)) from None
        b = next((b for b in self.boards.values() if b.disk), None)
        if m["do"] == "drives":
            return {"drives": [{"disk": b.disk, "bootloader": "UF2 Bootloader v3.10.0", "model": b.info["model"], "board": b.info["board"]}] if b else []}
        data = (self.home / "state/waiting.uf2").read_bytes()
        fits = set(images.uf2(data)["chips"]) & {b.info["chip"]}
        if fits:
            b.disk = ""
            b.tty = "ttyACM7"
            b.become(idProduct="8011", product="Feather M4")
        return {"left": bool(fits)}

    def bench(self, **more):
        from .bench import Bench
        from .ports import Watch
        return Bench(self.home / "state", self.home / "sys", self.home / "dev", watch=Watch(self.holders, every=0.2), helper=self.helper, writes=lambda: True,
                     built_in=lambda: builtin.entries(self.home / "etc"), programs=str(self.home / "bin"), env=self.env, **more)

    def close(self) -> None:
        for b in self.boards.values():
            if (self.home / "sys/bus/usb/devices" / b.path).exists() or b.master >= 0:
                b.unplug()
        if self.made:
            shutil.rmtree(self.home, ignore_errors=True)


class Demo:
    """A bench with six boards on it, one of them another tool's."""

    def __init__(self) -> None:
        w = self.world = World()
        s3 = w.add("1-1.1", 0x303A, 0x1001, "Espressif", "USB JTAG/serial debug unit", "34:85:18:AA:10:01", "ttyACM0", dev=11, chip="ESP32-S3", mac="34:85:18:AA:10:01", flash=8 * MB,
                   features="Wi-Fi, BT 5 (LE), Dual Core + LP Core, 240MHz, Embedded PSRAM 8MB (AP_3v3)")
        tas = w.add("1-1.2", 0x10C4, 0xEA60, "Silicon Labs", "CP2102N USB to UART Bridge Controller", "4a1e02", "ttyUSB0", dev=12, chip="ESP32", mac="08:3A:F2:AA:20:02", features="Wi-Fi, BT, Dual Core + LP Core, 240MHz")
        uno = w.add("1-1.3", 0x1A86, 0x7523, "", "USB Serial", "", "ttyUSB1", dev=13, chip="ATmega328P", signature="1e950f", part="m328p", baud=115200, flash=32768)
        w.add("1-1.4", 0x2E8A, 0x0003, "Raspberry Pi", "RP2 Boot", "E0C9125B0D9B", dev=14, chip="RP2040", bootsel=True, flash=2 * MB)
        w.boards["1-1.4"].save(serial="E66138935F5A2C27", program={"name": "blink", "version": "0.1", "features": "UART stdin / stdout"})
        w.add("1-2", 0x10C4, 0xEA60, "Silicon Labs", "CP2102 USB to UART Bridge Controller", "0001", "ttyUSB2", dev=15, chip="ESP32-C6", mac="54:32:04:AA:30:03")
        w.add("1-3", 0x0483, 0x3748, "STMicroelectronics", "STM32 STLink", "", dev=16, chip="STM32F1", probe=True, code="6410", flash=128 * 1024)
        s3.flash.write_bytes(esp_full("ESP32-S3", "garage-door", "2026.11.0", b"ESPHome version 2026.11.0\0", flash=8).ljust(8 * MB, b"\xff"))
        tas.flash.write_bytes(esp_full("ESP32", "tasmota32", "16.1.0", b"Tasmota").ljust(4 * MB, b"\xff"))
        uno.flash.write_bytes((struct.pack("<4H", 0x940C, 0x34, 0x940C, 0x51) + b"Grbl 1.1h ['$' for help]").ljust(29920, b"\x5a").ljust(32768, b"\xff"))
        w.open = [{"node": "188:2", "pid": 1, "name": "python", "unit": "", "parents": [], "title": ("sdr-monitor", "SDR Monitor")}]
        builtin.add({"usb": "10c4:ea60", "serial": "0001", "socket": "1-2"}, "Radio receiver", "sdr-monitor", "SDR Monitor", "the demo", w.home / "etc")
        self.bench = w.bench()
        self.stock()
        for b in (s3, tas, uno):
            b.start()
        self.used = time.monotonic()
        self.quit = threading.Event()
        threading.Thread(target=self.idle, name="demo", daemon=True).start()

    def stock(self) -> None:
        shelf = self.bench.shelf
        shelf.add("garage-door.factory.bin", esp_full("ESP32-S3", "garage-door", "2026.12.0", b"ESPHome version 2026.12.0\0", 900_000, 8, seed=2), source="upload")
        shelf.add("tasmota32.factory.bin", esp_full("ESP32", "tasmota32", "16.1.0", b"Tasmota", 1_100_000), title="Tasmota 16.1.0", source="tasmota", licence="GPL-3.0", checked="published")
        shelf.add("ESP32_GENERIC_S3.bin", esp_full("ESP32-S3", "micropython", "v1.29.0", b"MicroPython v1.29.0 on 2026-08-24", 1_000_000), title="MicroPython 1.29.0", source="micropython", licence="MIT", checked="none")
        shelf.add("wled.bin", esp_app("ESP32", "WLED", "16.0.1", b"WLED", 700_000), title="WLED 16.0.1, update", source="upload")
        shelf.add("debugprobe_on_pico.uf2", uf2(b"debugprobe" + hashlib.shake_128(b"probe").digest(50_000)), title="Debug Probe 2.3.1", source="debugprobe", licence="MIT", checked="published")
        grbl = shelf.add("grbl_v1.1h.hex", hexed((struct.pack("<4H", 0x940C, 0x34, 0x940C, 0x51) + b"Grbl 1.1h ['$' for help]").ljust(29920, b"\x5a")), source="grbl", licence="GPL-3.0", checked="none")
        shelf.edit(grbl["id"], {"chips": ["ATmega328P"]})

    def touch(self):
        self.used = time.monotonic()
        return self.bench

    def idle(self) -> None:
        """The boards rest while nobody looks: they say nothing more after a while."""
        while not self.quit.wait(20):
            quiet = time.monotonic() - self.used > 120
            for b in self.world.boards.values():
                if b.info.get("quiet", False) != quiet:
                    b.save(quiet=quiet)

    def close(self) -> None:
        self.quit.set()
        self.bench.close()
        self.world.close()
