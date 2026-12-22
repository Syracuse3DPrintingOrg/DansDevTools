"""The tool on a reader and tags that are not there, for /panel?demo=1. Everything about them is made up."""

from __future__ import annotations

import tempfile
import threading
import time
from pathlib import Path

from . import ndef
from .bench import Bench, Refused
from .pn532 import I2cLink
from .pretend import PretendBus, PretendCard, PretendChip, PretendClassic, PretendNtag, PretendOther

BINS = "Bin,Holds,Page\nA-01,M3 x 8 screws,shelf/a01\nA-02,M3 x 12 screws,shelf/a02\nA-03,M3 nuts,shelf/a03\nA-04,M4 x 10 screws,shelf/a04\nB-01,Heat shrink,shelf/b01\nB-02,Ferrules,shelf/b02\n"


def say(kind: str, **values) -> bytes:
    return ndef.compose(kind, values)


class DemoFinder:
    def __init__(self, chip: PretendChip) -> None:
        self.bus = PretendBus(chip)

    def pins(self) -> dict:
        return {"on": True, "there": self.bus.there, "says": ""}

    def adapters(self) -> list[dict]:
        return []

    def open(self, ident: str):
        return I2cLink(self.bus)


class Demo:
    def __init__(self) -> None:
        self.folder = tempfile.TemporaryDirectory(prefix="nfc-demo-")
        self.chip = PretendChip()
        self.finder = DemoFinder(self.chip)
        self.bench = Bench(Path(self.folder.name), self.finder, demo=True, start=False)
        book = self.bench.book
        book.set("i2c", True)
        self.tags = [
            ("new", "New NTAG213 Sticker", "Nothing on it yet", PretendNtag("04:5C:1A:92:7B:64:80")),
            ("web", "Shelf Label", "An NTAG213 with an address", PretendNtag("04:A2:17:3E:91:5D:80", message=say("url", url="https://example.com/shelf/12"))),
            ("wifi", "Guest Wi-Fi Card", "An NTAG215 a phone can join from", PretendNtag("04:B8:44:0A:6C:2F:81", 0x11, say("wifi", ssid="Workshop Guest", password="made-up-password"))),
            ("contact", "Business Card", "An NTAG216 with a contact", PretendNtag("04:77:E1:5B:20:9A:81", 0x13, say("contact", name="Robin Sample", phone="+1 555 0142", email="robin@example.com", company="Example Machine Works", url="https://example.com"))),
            ("ha", "Home Assistant Tag", "Runs an automation when a phone taps it", PretendNtag("04:0D:93:C8:41:7E:80", message=say("ha", tag="7f3c2a10-5b1e-4f0e-9a37-2c61d8b0e4aa"))),
            ("locked", "Locked Sticker", "Nobody can change it any more", PretendNtag("04:E9:26:71:3A:58:80", message=say("text", text="Fire extinguisher 3. Checked in March.")).frozen()),
            ("password", "Tag With a Password", "Try reading it. The password is 1234", PretendNtag("04:31:6F:84:0B:D7:80", message=say("text", text="Spare key: second drawer")).password(b"1234", True)),
            ("classic", "New MIFARE Classic Card", "The kind sold with cheap readers", PretendClassic("5A:91:3C:E7")),
            ("access", "Office Access Card", "This tool leaves it alone", PretendClassic("C3:18:7D:42", {n: b"\x4b\x79\x1b\xea\x7b\xcc" for n in range(16)})),
            ("phone", "A Phone", "Not a tag at all", PretendCard()),
            ("felica", "Transit Card From Japan", "FeliCa, which this tool only names", PretendOther("felica")),
            ("worn", "Worn-Out Sticker", "One page no longer keeps what is written", self._worn("04:62:0E:B5:97:13:80"))]
        for ident, name in (("web", "Shelf 12"), ("ha", "Front Door"), ("locked", "Extinguisher 3")):
            tag = next(t for i, _, _, t in self.tags if i == ident)
            self._remember(tag, name)
        self.bench.thread.start()
        self.used, self.stop = time.monotonic(), threading.Event()
        self.feeder = threading.Thread(target=self._feed, daemon=True)
        self.feeder.start()

    @staticmethod
    def _worn(uid: str) -> PretendNtag:
        tag = PretendNtag(uid)
        tag.worn = 9
        return tag

    def _remember(self, tag: PretendNtag, name: str) -> None:
        at, message = ndef.find(bytes(tag.mem[16:]))
        says = [ndef.words(r) for r in ndef.decode(message)]
        uid = ":".join(f"{b:02X}" for b in tag.uid)
        self.bench.book.seen(uid, tag.name, ndef.headline(says), says[0]["icon"], "content", message)
        self.bench.book.rename(uid, name)

    def touch(self) -> "Demo":
        self.used = time.monotonic()
        return self

    def listing(self) -> dict:
        on = next((i for i, _, _, t in self.tags if t in self.chip.field), "")
        return {"tags": [{"id": i, "title": title, "text": text, "on": i == on} for i, title, text, _ in self.tags], "reader": self.finder.bus.there}

    def do(self, op: str, ident: str = "") -> dict:
        if op == "put":
            tag = next((t for i, _, _, t in self.tags if i == ident), None)
            if tag is None:
                raise Refused("There is no such tag in the demo.")
            self.chip.field = []
            time.sleep(0.5)
            self.chip.field = [tag]
        elif op == "two":
            self.chip.field = [self.tags[0][3], self.tags[1][3]]
        elif op == "take":
            self.chip.field = []
        elif op == "reader":
            self.finder.bus.there = not self.finder.bus.there
            self.chip.asleep = True
        else:
            raise Refused("The demo cannot do that.")
        self.bench.wake.set()
        return self.listing()

    def _feed(self) -> None:
        """Puts one tag after another on the reader while a stack is written, with the troubles a real roll has."""
        n = 0
        while not self.stop.wait(0.3):
            s = self.bench.stack
            if not s or not s.on:
                n = 0
                continue
            if s.slot["state"] in ("working",):
                continue
            n += 1
            uid = "04" + bytes([0x40 + n % 64, 0x9A, n * 37 & 0xFF, n * 11 & 0xFF, 0x3C]).hex() + "80"
            tag = PretendNtag(uid)
            if n % 7 == 4:
                tag.worn = 7
            if n % 9 == 6:
                tag.frozen()
            self.chip.field = []
            if self.stop.wait(1.1):
                return
            self.chip.field = [tag]
            end = time.monotonic() + 4
            while time.monotonic() < end and not self.stop.wait(0.2) and s.on and (s.slot["uid"] != ":".join(uid[i:i + 2].upper() for i in range(0, 14, 2)) or s.slot["state"] == "working"):
                pass
            self.stop.wait(1.3)

    def files(self) -> list[dict]:
        return [{"name": "bins.csv", "size": len(BINS), "time": time.time() - 86400}]

    def file(self, name: str) -> bytes:
        return BINS.encode()

    def close(self) -> None:
        self.stop.set()
        self.bench.close()
        self.folder.cleanup()
