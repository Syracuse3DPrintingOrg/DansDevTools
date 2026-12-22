"""The tool on made-up drives and sockets: /panel?demo=1. Everything works, sixty times faster than life, and nothing real is touched."""

from __future__ import annotations

import hashlib
import io
import lzma
import shutil
import tempfile
import threading
import time
from pathlib import Path

from .bench import Bench
from .link import Direct
from .lists import Lists, row
from .pretend import GB, Machine, Virtual, boot_sector, pi_image
from .root.helper import Helper
from .shelf import Shelf
from .store import Store

LAPSE = 60
IDLE = 900


def face(number: int, cls: tuple, driver: str = "", **links) -> dict:
    from . import names
    return {"number": number, "class": list(cls), "name": names.full(*cls) or "Unknown", "says": "", "driver": driver, "links": links}


def device(path: str, vid: int, pid: int, maker: str, product: str, speed: int, number: int, faces: list[dict], serial: str = "", can: int = 0, power: int = 100, cls: tuple = (0, 0, 0), ports: int = 0, own: bool = False) -> dict:
    from . import names
    links: dict[str, list[str]] = {}
    for f in faces:
        for k, v in f["links"].items():
            links[k] = links.get(k, []) + v
    return {"path": path, "vid": vid, "pid": pid, "maker": maker, "product": product, "serial": serial, "known_maker": names.maker(vid), "known_product": names.product(vid, pid), "class": list(cls), "speed": speed, "can": max(can, speed),
            "version": "3.20" if speed >= 5000 else "2.10" if can >= 5000 else "2.00", "release": "1.00", "power": power, "own_supply": own, "bus": int(path.split("-")[0]), "number": number, "ports": ports, "faces": faces, "links": links, "asleep": False}


DISK, HUB = (8, 6, 0x50), (9, 0, 0)
USB = [
    device("1-1", 0x2109, 0x3431, "", "USB2.0 Hub", 480, 2, [face(0, HUB, "hub")], can=5000, cls=(9, 0, 1), ports=4),
    device("1-1.3", 0x10C4, 0xEA60, "Silicon Labs", "CP2102N USB to UART Bridge Controller", 12, 5, [face(0, (255, 0, 0), "cp210x", tty=["ttyUSB0"])], "7a3f0c51"),
    device("1-1.2", 0x0781, 0x5581, "SanDisk", "Ultra", 480, 9, [face(0, DISK, "usb-storage", disk=["sda"])], "4C530001240717112345", can=5000, power=224),
    device("1-1.1", 0x05E3, 0x0610, "GenesysLogic", "USB2.1 Hub", 480, 6, [face(0, HUB, "hub")], can=5000, cls=(9, 0, 1), ports=4),
    device("2-1", 0x05E3, 0x0620, "GenesysLogic", "USB3.1 Hub", 5000, 2, [face(0, HUB, "hub")], cls=(9, 0, 3), ports=4, power=0, own=True),
    device("2-1.1", 0x05E3, 0x0749, "Generic", "USB3.0 Card Reader", 5000, 3, [face(0, DISK, "usb-storage", disk=["sdb", "sdc"])], "000000001539", power=896),
    device("2-1.2", 0x090C, 0x1000, "Samsung", "Flash Drive FIT", 5000, 4, [face(0, DISK, "usb-storage", disk=["sdd"])], "0375022080012345", power=896),
    device("1-1.1.4", 0x046D, 0xC52B, "Logitech", "USB Receiver", 12, 8, [face(0, (3, 1, 1), "usbhid", input=["input5"]), face(1, (3, 1, 2), "usbhid", input=["input6"])], power=98),
]


class Web:
    """The internet, for the demo's downloads: one small image that unpacks to a real one."""

    def __init__(self) -> None:
        self.plain = pi_image()
        self.packed = lzma.compress(self.plain, preset=0)
        self.pad = 0

    def open(self, url: str, start: int = 0):
        data = self.packed

        class Answer(io.BytesIO):
            status = 206 if start else 200
            headers = {"Content-Length": str(len(data) - start)}

            def read(self, n: int = -1) -> bytes:
                time.sleep(0.12)
                return super().read(min(n, 48_000) if n > 0 else n)
        return Answer(data[start:])

    def rows(self, _get=None) -> list[dict]:
        sha, plain = hashlib.sha256(self.packed).hexdigest(), hashlib.sha256(self.plain).hexdigest()
        size, packed = len(self.plain), len(self.packed)
        base = "https://downloads.example.com/"
        out = []
        for name, text, group, file, date, init, boards, first in (
                ("Raspberry Pi OS (64-bit)", "A port of Debian Trixie with the Raspberry Pi Desktop (Recommended)", "Raspberry Pi OS", "2026-12-22-raspios-trixie-arm64.img.xz", "2026-12-22", "cloudinit-rpi", ["pi5-64bit", "pi4-64bit", "pi3-64bit"], True),
                ("Raspberry Pi OS Lite (64-bit)", "A port of Debian Trixie with no desktop environment", "Raspberry Pi OS (other)", "2026-12-22-raspios-trixie-arm64-lite.img.xz", "2026-12-22", "cloudinit-rpi", ["pi5-64bit", "pi4-64bit", "pi3-64bit"], True),
                ("Raspberry Pi OS Lite (32-bit)", "A port of Debian Trixie with no desktop environment", "Raspberry Pi OS (other)", "2026-12-22-raspios-trixie-armhf-lite.img.xz", "2026-12-22", "cloudinit-rpi", ["pi4-32bit", "pi3-32bit", "pi2-32bit", "pi1-32bit"], False),
                ("Raspberry Pi OS (Legacy, 64-bit) Lite", "A port of Debian Bookworm with no desktop environment", "Raspberry Pi OS (other)", "2026-12-20-raspios-bookworm-arm64-lite.img.xz", "2026-12-20", "systemd", ["pi5-64bit", "pi4-64bit", "pi3-64bit"], False),
                ("Home Assistant OS 18.5 (RPi 4/400)", "Open source home automation that puts local control and privacy first.", "Home Assistant", "haos_rpi4-64-18.5.img.xz", "2026-11-06", "", ["pi4-64bit"], False),
                ("Home Assistant OS 18.4, PC (x86-64)", "Home automation that runs at home", "Home Assistant", "haos_generic-x86-64-18.4.img.xz", "2026-10-27", "", [], False),
                ("Debian 13.8 installer, PC (x86-64)", "Starts from the stick and installs over the network", "Installers", "debian-13.8.0-amd64-netinst.img.xz", "", "", [], False),
                ("LibreELEC (RPi4)", "A fast and user-friendly Kodi mediacenter distro", "LibreELEC", "LibreELEC-RPi4.aarch64.img.xz", "2025-11-01", "", ["pi4-64bit"], False)):
            r = row(name, text, group, base + file, packed, size, sha, plain, date, init, boards)
            out.append({**r, "first": first})
        return out


class Demo:
    def __init__(self) -> None:
        self.home = Path(tempfile.mkdtemp(prefix="usb-demo-"))
        self.over = False
        m = self.machine = Machine(self.home)
        pi, exfat = pi_image(), boot_sector("exfat", 128_000_000_000, "BENCH")
        fine = {"lapse": LAPSE}
        a = Virtual(30_765_219_840, write_speed=24e6, read_speed=38e6, slow=((21 * GB, 21.6 * GB, 0.2),), **fine)
        a.write(boot_sector("fat32", a.size, "UPDATES"), 0)
        b = Virtual(31_914_983_424, write_speed=34e6, read_speed=88e6, seek=0.0004, small=0.0009, **fine)
        b.write(pi, 0)
        c = Virtual(512_110_190_592, 31_104_958_464, "wraps", write_speed=11e6, read_speed=19e6, **fine)
        c.write(boot_sector("exfat", c.size, ""), 0)
        d = Virtual(128_320_801_792, write_speed=62e6, read_speed=180e6, seek=0.0002, small=0.0004, **fine)
        d.write(exfat, 0)
        for folder, files in {"stick": {"Photos": {"Panel 1.jpg": 2_400_000, "Panel 2.jpg": 2_100_000}, "Firmware": {"gateway-2.4.1.img.gz": 9_800_000, "notes.txt": 1200}, "workshop.pub": 0, "Meter readings.csv": 48_000}, "small": {"update.zip": 700_000}}.items():
            self._fill(self.home / folder, files)
        (self.home / "stick/workshop.pub").write_text("ssh-ed25519 " + "AAAAC3NzaC1lZDI1NTE5AAAAIAnotherMadeUpKeyForTheDemoAnotherMadeUpKeyF" + " workshop\n")
        m.plug("sda", a, "SanDisk", "Ultra", "4C530001240717112345", "1-1.2", self.home / "small")
        m.plug("sdb", b, "Generic", "STORAGE DEVICE", "000000001539", "2-1.1", speed=5000, product="Generic USB3.0 Card Reader", unit="0:0:0:0")
        m.plug("sdc", c, "Generic", "STORAGE DEVICE", "000000001539", "2-1.1", speed=5000, product="Generic USB3.0 Card Reader", unit="0:0:0:1")
        m.plug("sdd", d, "Samsung", "Flash Drive FIT", "0375022080012345", "2-1.2", self.home / "stick", speed=5000)
        m.kernel.say("usb 1-1-port4: over-current change #1", 7300)
        m.kernel.say("usb 1-1.4: device descriptor read/64, error -71", 40)
        m.kernel.say("usb 1-1-port4: Cannot enable. Maybe the USB cable is bad?", 38)
        m.kernel.say("usb 1-1-port4: unable to enumerate USB device", 30)
        self.web = Web()
        (m.images / "2026-12-20-raspios-bookworm-arm64-lite.img.xz").write_bytes(self.web.packed)
        store = Store(":memory:")
        shelf = Shelf(m.images, store, self.web.open)
        shelf.note("2026-12-20-raspios-bookworm-arm64-lite.img.xz", title="Raspberry Pi OS (Legacy, 64-bit) Lite", size=len(self.web.plain), init="systemd", checked=True, **{"from": "Raspberry Pi OS (other)"})
        lists = Lists(self.home / "lists.json", sources={"Demo": self.web.rows})
        lists.refresh(True)
        gone = time.time()
        for ago, kind, title, text, tone, path in ((9000, "in", "Generic USB3.0 Card Reader plugged in", "Card reader, 5 Gb/s. Hub in the upper USB 3 socket.", "", "2-1.1"), (5200, "in", "Samsung Flash Drive FIT plugged in", "USB drive, 5 Gb/s. Hub in the upper USB 3 socket.", "", "2-1.2"),
                                                   (600, "in", "SanDisk Ultra plugged in", "USB drive, 480 Mb/s. Lower USB 3 socket. Running at USB 2 speed.", "warn", "1-1.2")):
            store.event(kind, title, text, tone, path, gone - ago)

        self.bench = Bench(self.home, Direct(Helper(m)), scan=self.scan, model="Raspberry Pi 4 Model B Rev 1.5", lists=lists, shelf=shelf, store=store, writes=m.writes, holder=lambda tty: "Power Monitor" if tty.endswith("ttyUSB0") else "")
        self.bench.raw = lambda path: bytes.fromhex("12010002000000 40c410 60ea 0001 0102 0301 09022000 010100 8032 09040000 02ff0000 02 07058102 400000 07050102 400000".replace(" ", ""))
        self.bench.look()       # so the first page is not an empty one
        self.bench.begin()
        self.last = time.monotonic()
        threading.Thread(target=self._idle, name="demo", daemon=True).start()

    @staticmethod
    def _fill(at: Path, files: dict) -> None:
        at.mkdir(parents=True, exist_ok=True)
        for name, what in files.items():
            if isinstance(what, dict):
                Demo._fill(at / name, what)
            else:
                with open(at / name, "wb") as f:
                    f.truncate(what)

    def scan(self) -> list[dict]:
        """The made-up sockets, less what was pulled. An ejected drive's stick is still in its socket."""
        have, out = set(self.machine.drives), []
        for d in USB:
            faces = [{**f, "links": {k: [x for x in v if k != "disk" or x in have] for k, v in f["links"].items()}} for f in d["faces"]]
            links = {k: [x for x in v if k != "disk" or x in have] for k, v in d["links"].items()}
            out.append({**d, "faces": faces, "links": links})
        return out

    def touch(self) -> Bench:
        self.last = time.monotonic()
        return self.bench

    def _idle(self) -> None:
        while not self.over and time.monotonic() - self.last < IDLE:
            time.sleep(5)
        self.close()

    def close(self) -> None:
        if self.over:
            return
        self.over = True
        for job in list(self.bench.link.helper.jobs.values()):
            job.cancel.set()
        self.bench.close()
        shutil.rmtree(self.home, ignore_errors=True)
