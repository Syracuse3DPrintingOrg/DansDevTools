"""The tags: what one is, what is in it, and every change this tool can make to one.

Sources: NXP's data sheets NTAG213/215/216 (rev. 3.2), MF0ULx1 (Ultralight EV1, rev. 3.3) and MF1S50YYX_V1 (MIFARE
Classic 1K); AN1305 for NDEF on MIFARE Classic, AN10787 for its directory, AN10833 for telling kinds apart.

Two rules hold throughout. A MIFARE Classic sector is tried with the three keys NXP publishes and no others: a card
with keys of its own is somebody's access card, and is left alone. And nothing here writes the block a UID is in.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import ndef
from .pn532 import AUTH, CRC, FRAMING, TIMEOUT, Pn532, TagError

# From the NTAG21x data sheet, 8.5: pages, the last page of user memory, the capability container's size byte, the
# dynamic lock bytes' page, the first configuration page, and the lock bytes with every bit that is not reserved set.
NTAG = {0x0F: ("NTAG213", 45, 39, 0x12, 40, 41, b"\xff\x0f\x3f"),
        0x11: ("NTAG215", 135, 129, 0x3E, 130, 131, b"\xff\x00\x0f"),
        0x13: ("NTAG216", 231, 225, 0x6D, 226, 227, b"\xff\x3f\x7f")}
# How many pages one dynamic lock bit covers (figures 10 to 12).
LOCK_STEP = {"NTAG213": 2, "NTAG215": 16, "NTAG216": 16}
DEFAULT, PUBLIC_NDEF, PUBLIC_MAD = b"\xff" * 6, bytes.fromhex("d3f7d3f7d3f7"), bytes.fromhex("a0a1a2a3a4a5")
KEYS = (("ndef", PUBLIC_NDEF), ("default", DEFAULT), ("mad", PUBLIC_MAD))
# Sector trailers from AN1305, annex A, and its read-only state (table 5): access bits and the general purpose byte.
MAD_TRAILER, NDEF_TRAILER = bytes.fromhex("787788c1"), bytes.fromhex("7f078840")
MAD_LOCKED, NDEF_LOCKED = bytes.fromhex("078f0fc1"), bytes.fromhex("078f0f43")
FACTORY = bytes.fromhex("ff0780")
NDEF_APP = b"\x03\xe1"


class Refused(RuntimeError):
    """Why something is not done, as a sentence for the screen."""


class NeedsPassword(Refused):
    """It could be done with the tag's password."""

    def __init__(self) -> None:
        super().__init__("This tag has a password. Type it, and this can go on.")


class Left(RuntimeError):
    """The tag went away in the middle."""

    def __init__(self, says: str = "The tag left the reader before it was done. Put it back and hold it still.") -> None:
        super().__init__(says)


@dataclass
class Reading:
    uid: bytes
    family: str                          # ntag, ultralight, classic, card, felica, b
    title: str
    size: int = 0                        # bytes a person can use
    room: int = 0                        # the longest message that fits
    state: str = "empty"                 # content, empty, blank (never set up), hidden (password), private (own keys), odd
    locked: str = "no"                   # no, part, yes
    guard: str = ""                      # "", write, read: what a password is asked for
    message: bytes | None = None
    says: list[dict] = field(default_factory=list)
    memory: list[list] = field(default_factory=list)   # [[label, bytes or None]]
    notes: list[str] = field(default_factory=list)
    tries: int | None = 0                # wrong passwords until it locks itself, 0 for never, None when it does not say
    taps: int | None = None
    can: dict = field(default_factory=dict)            # what -> "" or why not

    @property
    def used(self) -> int:
        return len(self.message) if self.message else 0


def hexed(uid: bytes) -> str:
    return ":".join(f"{b:02X}" for b in uid)


class Tag:
    """One tag in the field, by its UID. Every error that means it is not there becomes Left."""

    def __init__(self, reader: Pn532, target: dict) -> None:
        self.reader, self.target, self.uid = reader, target, target["uid"]
        self.key: bytes | None = None        # an NTAG's password, once it has worked

    def again(self) -> None:
        """Select it once more: after a refusal a tag stops listening until that is done, and forgets a password."""
        for _ in range(3):
            found = [t for t in self.reader.look(1) if t["uid"] == self.uid]
            if found:
                self.target = found[0]
                if self.key is not None:
                    self.reader.raw(b"\x1b" + self.key)
                return
        raise Left()

    def ask(self, data: bytes, most: int = 40) -> bytes | None:
        """A command that a tag may refuse: None then, with the tag selected again."""
        try:
            return self.reader.raw(data, most)
        except TagError:
            self.again()
            return None

    def read(self, address: int) -> bytes | None:
        """16 bytes: four pages of a Type 2 tag, or one block of a MIFARE Classic."""
        for attempt in (0, 1):
            try:
                got = self.reader.exchange(self.target["tg"], bytes([0x30, address]))
                if len(got) == 16:
                    return got
            except TagError as err:
                self.again()
                if err.code not in (CRC, FRAMING) and attempt:
                    break
        return None

    def write(self, address: int, data: bytes) -> None:
        try:
            self.reader.exchange(self.target["tg"], (b"\xa2" if len(data) == 4 else b"\xa0") + bytes([address]) + data)
        except TagError:
            self.again()             # raises Left when it is gone, else it refused or missed it: once more
            try:
                self.reader.exchange(self.target["tg"], (b"\xa2" if len(data) == 4 else b"\xa0") + bytes([address]) + data)
            except TagError:
                self.again()
                raise Refused("The tag did not take what was written. It may be locked or worn out.") from None


# ---------- Which kind ----------

def inspect(reader: Pn532, target: dict, password: bytes | None = None) -> Reading:
    """Everything about the tag that can be known without changing it."""
    sak = target["sak"]
    if sak & 0x20 or sak & 0x40:
        return card(target)
    tag = Tag(reader, target)
    if sak & 0x08 or sak in (0x01, 0x10, 0x11):
        return Classic(tag).reading() if sak in (0x08, 0x18, 0x88, 0x09) else card(target)
    if sak == 0:
        return Type2(tag, password).reading()
    return card(target)


def card(target: dict) -> Reading:
    uid = target["uid"]
    random = len(uid) == 4 and uid[0] == 0x08
    r = Reading(uid, "card", "Phone or Smart Card" if random else "Smart Card", state="odd")
    r.notes = ["It gives a new number each time, as phones, watches and bank cards do." if random else
               "Bank cards, passports and access cards are like this. They run programs of their own."]
    why = "This is not a plain tag, so this tool leaves it alone."
    r.can = {k: why for k in ("write", "erase", "copy", "lock", "password")}
    return r


def named(kind: str) -> Reading:
    """The kinds the reader hears and this tool cannot read."""
    r = Reading(b"", kind, "FeliCa Card" if kind == "felica" else "Type B Card", state="odd")
    r.notes = ["Transit and payment cards in Japan are like this." if kind == "felica" else "Some ID cards, passports and transit cards are like this."]
    r.can = {k: "This tool does not work with this kind." for k in ("write", "erase", "copy", "lock", "password")}
    return r


def locked_page(model: str, static: bytes, dynamic: bytes | None, page: int) -> bool:
    """Whether a page can never be written again, from the lock bytes (data sheet 8.5.2 and 8.5.3)."""
    if 3 <= page < 8:
        return bool(static[0] >> page & 1)
    if 8 <= page < 16:
        return bool(static[1] >> (page - 8) & 1)
    step = LOCK_STEP.get(model)
    if step and dynamic and page >= 16:
        bit = (page - 16) // step
        return bool(dynamic[bit // 8] >> (bit % 8) & 1)
    return False


# ---------- NTAG and Ultralight ----------

class Type2:
    """NFC Forum Type 2: pages of 4 bytes, the first four for the tag itself."""

    def __init__(self, tag: Tag, password: bytes | None = None) -> None:
        self.tag, self.password = tag, password
        self.name, self.pages, self.last, self.cc, self.lock, self.config, self.all = "", 0, 0, 0, None, None, b""
        self.family, self.auth0, self.access, self.cfg0 = "ntag", 0xFF, 0, None
        self.memory: dict[int, bytes] = {}
        self.authed = False
        self._which()

    def _which(self) -> None:
        got = self.tag.ask(b"\x60")
        if got and len(got) == 8 and got[1] == 4 and got[2] == 4 and got[3] in (2, 4) and got[6] in NTAG:
            self.name, self.pages, self.last, self.cc, self.lock, self.config, self.all = NTAG[got[6]]
            return
        if got and len(got) == 8 and got[2] == 3:
            self.family, self.name = "ultralight", "MIFARE Ultralight EV1"
            self.pages, self.last = (20, 15) if got[6] == 0x0B else (41, 35)
            return
        head = self.tag.read(0)
        size = head[14] * 2 if head and head[12] == 0xE1 else 0
        if got and len(got) == 8:
            self.name = "NTAG of another kind" if got[2] == 4 else "NFC tag"
        elif self._ultralight_c():
            self.family, self.name = "ultralight", "MIFARE Ultralight C"
        else:
            self.family, self.name = ("ntag", "NTAG203 or alike") if size > 12 else ("ultralight", "MIFARE Ultralight")
        self.last = 3 + (size or 12)
        self.pages = self.last + 1

    def _ultralight_c(self) -> bool:
        """It is the one that answers the start of a 3DES sign-in, which changes nothing."""
        got = self.tag.ask(b"\x1a\x00")
        self.tag.again()
        return bool(got) and len(got) == 9 and got[0] == 0xAF

    def unlock(self) -> None:
        """Say the password. A wrong one may count (AUTHLIM), so it is said once."""
        try:
            got = self.tag.reader.raw(b"\x1b" + self.password)
            if len(got) != 2:
                raise TagError(TIMEOUT)
        except TagError:
            self.tag.again()
            raise Refused("That is not this tag's password.") from None
        self.tag.key, self.authed = self.password, True

    def load(self) -> None:
        if self.password is not None:
            self.unlock()
        end = self.pages
        if self.config is not None:
            got = self.tag.read(self.config)
            if got:
                self.cfg0, self.auth0, self.access = got[0:4], got[3], got[4]
            else:
                self.auth0, self.access = -1, 0x80     # its settings are behind the password too
            if self.access & 0x80 and not self.authed:
                end = min(end, self.auth0) if self.auth0 >= 0 else -1
        if end >= 0:
            for page in range(0, end, 4):
                got = self.tag.read(page)
                if not got:
                    break
                for i in range(min(4, end - page)):    # past the end, or past AUTH0, it starts over from page 0
                    self.memory[page + i] = got[4 * i:4 * i + 4]
            return
        for page in range(self.pages):                 # where the password begins is not known: until it says no
            got = self.tag.read(page)
            if not got:
                self.auth0 = page
                break
            self.memory[page] = got[:4]

    def area(self) -> bytes:
        return b"".join(self.memory.get(p, b"") for p in range(4, self.last + 1))[:self.room_bytes()]

    def container(self) -> bytes:
        return self.memory.get(3, b"")

    def room_bytes(self) -> int:
        cc = self.container()
        whole = 4 * (self.last - 3)
        return min(whole, cc[2] * 8) if len(cc) == 4 and cc[0] == 0xE1 else min(whole, self.cc * 8 or whole)

    def locks(self) -> tuple[bytes, bytes | None]:
        return self.memory.get(2, bytes(4))[2:4], self.memory.get(self.lock) if self.lock else None

    def start(self) -> int:
        """Where the message goes: behind the lock control TLV an NTAG213 comes with, else at the beginning."""
        area = self.area()
        try:
            at, message = ndef.find(area)
        except ndef.NdefError:
            return 0
        if message is not None:
            return at
        return 5 if area[:1] == b"\x01" and area[1:2] == b"\x03" else 0

    def reading(self) -> Reading:
        if not self.memory:
            self.load()
        r = Reading(self.tag.uid, self.family, self.name, size=4 * (self.last - 3))
        static, dynamic = self.locks()
        user = range(4, self.last + 1)
        shut = [p for p in user if locked_page(self.name, static, dynamic, p)]
        cc = self.container()
        r.locked = "yes" if len(shut) == len(user) else "part" if shut else "no"
        if len(cc) == 4 and cc[0] == 0xE1 and cc[3] & 0x0F == 0x0F and r.locked != "yes":
            r.locked = "yes"
            if not shut:
                r.notes.append("It is marked read-only for phones, though its memory itself is not locked.")
        if self.auth0 <= self.last:
            r.guard = "read" if self.access & 0x80 else "write"
        r.tries = None if self.auth0 >= 0 and self.cfg0 is None and self.config else self.access & 7
        r.memory = [[f"{p}", self.memory.get(p)] for p in range(self.pages)]
        hidden = r.guard == "read" and not self.authed
        r.room = ndef.most(self.room_bytes() - (5 if hidden and self.name == "NTAG213" else self.start()))
        if hidden:
            r.state = "hidden"
        elif len(cc) == 4 and cc[0] != 0xE1:
            r.state = "blank" if cc == bytes(4) else "odd"
            if r.state == "odd":
                r.notes.append("Its first pages were set up by another system, so phones do not read it as a tag.")
        else:
            _content(r, self.area())
        if self.access & 0x10 and not hidden:
            got = self.tag.ask(b"\x39\x02")
            r.taps = int.from_bytes(got, "little") if got and len(got) == 3 else None
        self._can(r, cc)
        return r

    def _can(self, r: Reading, cc: bytes) -> None:
        shut = "This tag is locked for good. Nothing can change it." if r.locked == "yes" else \
            "Part of this tag is locked for good, so it cannot be written as a whole." if r.locked == "part" else ""
        odd = "It was set up by another system, and that part of a tag cannot be changed back." if r.state == "odd" else ""
        own = self.name in LOCK_STEP
        r.can = {"write": shut or odd, "erase": shut or odd,
                 "copy": "" if r.message else "There is nothing on it to copy." if r.state != "hidden" else "What is on it is behind its password.",
                 "lock": shut or odd or ("" if own or self.name in ("MIFARE Ultralight",) else f"This tool does not know how a {self.name} locks."),
                 "password": ("This tag's settings are locked, so its password cannot be changed." if self.access & 0x40 and self.cfg0 else
                              shut) if own else "Only an NTAG213, 215 or 216 can have a password."}

    # Changing it --------------------------------------------------------------------------

    def _open(self, r: Reading) -> None:
        if r.guard and not self.authed:
            raise NeedsPassword()

    def write(self, message: bytes, progress=lambda share: None) -> None:
        """Set the length to nothing, write, then set the length: a tag that leaves half way reads as empty."""
        r = self.reading()
        self._open(r)
        if r.can["write"]:
            raise Refused(r.can["write"])
        if self.container()[:1] != b"\xe1":
            if not self.cc:
                self.cc = 6 if self.name == "MIFARE Ultralight" else (4 * (self.last - 3)) // 8
            self.tag.write(3, bytes([0xE1, 0x10, self.cc, 0]))
            self.memory[3] = self.tag.read(3)[:4]
        at = self.start()
        area = bytearray(self.area())
        if len(message) > ndef.most(len(area) - at):
            raise Refused(f"It does not fit: it takes {len(message)} bytes, and this tag has room for {ndef.most(len(area) - at)}.")
        data = ndef.wrap(message, len(area) - at)
        new = area[:at] + data
        new += bytes(-len(new) % 4)
        first = 4 + at // 4
        ends = 4 + len(new) // 4
        hold = bytearray(new)
        hold[at + 1] = 0                                  # the length: nothing yet
        steps = [(p, bytes(hold[4 * (p - 4):4 * (p - 3)])) for p in range(first, ends)]
        # The page the length is in is written first with nothing in it, and last with the truth.
        long = 4 + (at + 1) // 4
        steps = [s for s in steps if s[0] == long] + [s for s in steps if s[0] != long] + [(long, bytes(new[4 * (long - 4):4 * (long - 3)]))]
        for i, (page, data) in enumerate(steps):
            self.tag.write(page, data)
            progress((i + 1) / len(steps) * 0.7)
        self.check(bytes(new), lambda share: progress(0.7 + 0.3 * share))

    def check(self, new: bytes, progress=lambda share: None) -> None:
        """Read it back and compare."""
        got = bytearray()
        for page in range(4, 4 + len(new) // 4, 4):
            part = self.tag.read(page)
            if part is None:
                raise Refused("It was written, and could not be read back. Hold the tag still and write it again.")
            got += part
            progress(len(got) / len(new) if len(got) < len(new) else 1)
        if bytes(got[:len(new)]) != new:
            if self.cfg0 and self.cfg0[0] >> 6 and self.cfg0[2] > 3:
                raise Refused("It was written. It could not be checked, because this tag is set to show its own number inside what is on it.")
            raise Refused("What was read back is not what was written. This tag is worn out or damaged.")

    def erase(self, progress=lambda share: None) -> None:
        """An empty message, and nothing behind it."""
        self.write(b"", lambda share: progress(share * 0.2))
        at = 4 + -(-(self.start() + 3) // 4)
        for page in range(at, self.last + 1):
            if self.memory.get(page) != bytes(4):
                self.tag.write(page, bytes(4))
            progress(0.2 + 0.8 * (page - at + 1) / (self.last + 1 - at))

    def lock_for_good(self, settings: bool = True) -> None:
        """Read-only for ever: the container says so to phones, and the lock bits see to it (8.5.2 to 8.5.4)."""
        r = self.reading()
        self._open(r)
        if r.can["lock"]:
            raise Refused(r.can["lock"])
        if self.container()[:1] != b"\xe1":
            raise Refused("There is nothing on this tag. Write it first, then lock it.")
        if settings and self.config is not None and not self.access & 0x40:
            # CFGLCK: otherwise a stranger could still put a password on the locked tag and hide what is on it.
            self.tag.write(self.config + 1, bytes([self.access | 0x40, 0, 0, 0]))
        if self.lock:
            self.tag.write(self.lock, self.all + b"\x00")
        self.tag.write(3, b"\x00\x00\x00\x0f")             # these two pages only ever gain bits
        self.tag.write(2, b"\x00\x00\xff\xff")
        self.memory = {}
        self.cfg0 = None
        self.tag.reader.field(False)
        self.tag.reader.field(True)
        self.tag.again()
        self.load()
        if self.reading().locked != "yes":
            raise Refused("The tag did not lock. Try again, and use another one if it goes on.")

    def set_password(self, new: bytes, reading_too: bool) -> None:
        """The password goes in first and the page from which it counts last, so nothing is shut behind a password
        that did not arrive. The number of tries is set to no limit."""
        self._settings_open()
        self.tag.write(self.config + 2, new)
        self.tag.write(self.config + 3, b"\x44\x44\x00\x00")   # PACK: what the tag says back
        self.tag.write(self.config + 1, bytes([(self.access & 0x78) | (0x80 if reading_too else 0), 0, 0, 0]))
        # From page 2 when only changes are guarded, so that the lock bytes are behind it as well. From page 4 when
        # reading is too, so that a phone still sees a tag and not a broken one.
        self.tag.write(self.config, self.cfg0[:3] + bytes([4 if reading_too else 2]))
        self._fresh(new)
        if self.auth0 != (4 if reading_too else 2) or bool(self.access & 0x80) != reading_too:
            raise Refused("The password was not taken. Try again with the tag flat on the reader.")

    def clear_password(self) -> None:
        self._settings_open()
        self.tag.write(self.config, self.cfg0[:3] + b"\xff")
        self.tag.write(self.config + 1, bytes([self.access & 0x78, 0, 0, 0]))
        self.tag.write(self.config + 3, bytes(4))
        self.tag.write(self.config + 2, b"\xff" * 4)
        self._fresh(None)
        if self.auth0 != 0xFF:
            raise Refused("The password is still on. Try again with the tag flat on the reader.")

    def _settings_open(self) -> None:
        r = self.reading()
        if r.can["password"]:
            raise Refused(r.can["password"])
        if self.cfg0 is None or r.guard and not self.authed:
            raise NeedsPassword()

    def _fresh(self, password: bytes | None) -> None:
        """Start it anew, as a phone would find it, and read its settings."""
        self.tag.key, self.authed, self.password, self.cfg0, self.memory = None, False, password, None, {}
        self.tag.reader.field(False)
        self.tag.reader.field(True)
        self.tag.again()
        self.load()


def _content(r: Reading, area: bytes) -> None:
    try:
        at, r.message = ndef.find(area)
        r.message = r.message or None
        if r.message:
            r.says = [ndef.words(x) for x in ndef.decode(r.message)]
        r.state = "content" if r.says else "empty"
        if not r.says and any(area) and r.message is None and area[:1] not in (b"\x03", b"\x01", b"\x00", b"\xfe"):
            r.state = "odd"
            r.notes.append("There is data on it that is not in the form phones use.")
    except ndef.NdefError as err:
        r.message, r.says, r.state = None, [], "odd"
        r.notes.append(str(err))


# ---------- MIFARE Classic ----------

def access_bits(data: tuple[int, int, int], trailer: tuple[int, int, int]) -> bytes:
    """The three access bytes for one setting of the data blocks and one of the trailer (MF1S50YYX, 8.7.1)."""
    c = [(0b0111 * data[i]) | (0b1000 * trailer[i]) for i in range(3)]
    return bytes([(~c[1] & 15) << 4 | (~c[0] & 15), c[0] << 4 | (~c[2] & 15), c[2] << 4 | c[1]])


def mad_crc(data: bytes) -> int:
    """AN10787, 3.7: polynomial 1D, preset E3... which only gives its own example when the preset is C7, the same
    bits the other way round."""
    crc = 0xC7
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc << 1 ^ 0x1D) & 0xFF if crc & 0x80 else crc << 1
    return crc


def directory() -> bytes:
    """Blocks 1 and 2 of sector 0: sectors 1 to 15 all hold NDEF."""
    rest = b"\x01" + NDEF_APP * 15
    return bytes([mad_crc(rest)]) + rest


class Classic:
    """Sixteen sectors of four blocks, the last of each holding its keys and who may do what."""

    def __init__(self, tag: Tag) -> None:
        self.tag = tag
        self.sectors: list[dict] = []
        sak = tag.target["sak"]
        self.big = sak == 0x18
        self.count = 5 if sak == 0x09 else 16     # of a 4K card, the first 16: the rest is counted and not used
        self.name = "MIFARE Classic 4K" if self.big else "MIFARE Mini" if sak == 0x09 else "MIFARE Classic 1K"

    def open(self, sector: int, key: bytes, b: bool = False) -> bool:
        uid = self.tag.uid[-4:]                  # of a 7-byte UID, the last four (AN10927)
        for _ in range(2):
            try:
                self.tag.reader.exchange(self.tag.target["tg"], bytes([0x61 if b else 0x60, 4 * sector + 3]) + key + uid)
                return True
            except TagError as err:
                self.tag.again()                 # a card that was given a wrong key stops listening
                if err.code == AUTH:
                    return False                 # anything else can be a finger that moved: once more
        return False

    def load(self) -> None:
        order = [k for k in KEYS]
        for n in range(self.count):
            if n == 4 and not any(s["key"] for s in self.sectors):
                # An access card. Asking the other twelve sectors would take seconds and say the same.
                self.sectors += [{"key": "", "b": False, "blocks": [None] * 4} for _ in range(n, self.count)]
                break
            first = [("mad", PUBLIC_MAD), ("default", DEFAULT), ("ndef", PUBLIC_NDEF)] if n == 0 else order
            sector = {"key": "", "b": False, "blocks": [None] * 4}
            for name, key in first:
                if self.open(n, key):
                    sector["key"] = name
                    break
            else:
                if self.open(n, DEFAULT, True):
                    sector["key"], sector["b"] = "default", True
            if sector["key"]:
                for i in range(4):
                    sector["blocks"][i] = self.tag.read(4 * n + i)
                    if sector["blocks"][i] is None and not self._reopen(n, sector):
                        break
                order.sort(key=lambda k: k[0] != sector["key"])
            self.sectors.append(sector)

    def _reopen(self, n: int, sector: dict) -> bool:
        return self.open(n, dict(KEYS)[sector["key"]], sector["b"])

    def access(self, n: int) -> bytes:
        trailer = self.sectors[n]["blocks"][3]
        return trailer[6:9] if trailer else b""

    def ndef_sectors(self) -> list[int]:
        """The sectors its directory says hold NDEF, from the first of them on without a gap."""
        blocks = self.sectors[0]["blocks"]
        if not blocks[1] or not blocks[2]:
            return []
        mad = blocks[1] + blocks[2]
        if mad[0] != mad_crc(mad[1:]):
            return []
        mine = [n for n in range(1, self.count) if mad[2 * n:2 * n + 2] == NDEF_APP]
        return [n for i, n in enumerate(mine) if n == mine[0] + i]

    def area(self) -> bytes:
        return b"".join(b or b"" for n in self.ndef_sectors() for b in self.sectors[n]["blocks"][:3])

    def reading(self) -> Reading:
        if not self.sectors:
            self.load()
        r = Reading(self.tag.uid, "classic", self.name, size=(self.count - 1) * 48)
        own = [n for n, s in enumerate(self.sectors) if not s["key"]]
        r.memory = [[f"{n}.{i}", s["blocks"][i]] for n, s in enumerate(self.sectors) for i in range(4)]
        mine = self.ndef_sectors()
        r.room = ndef.most(48 * (len(mine) or self.count - 1))
        phones = "iPhones and some Android phones cannot read this kind of tag. NTAG stickers work with all of them."
        if own and not mine:
            r.state = "private"
            r.notes = ["Its memory is behind keys of its own, as it is on access, hotel and transit cards."]
            why = "This card has keys of its own, so it is somebody's access card. This tool leaves those alone."
            r.can = {k: why for k in ("write", "erase", "copy", "lock", "password")}
            return r
        fixed = all(self.access(n) == NDEF_LOCKED[:3] for n in mine) if mine else False
        r.locked = "yes" if fixed else "no"
        if mine:
            _content(r, self.area())
            r.notes.append(phones)
        elif all(s["key"] for s in self.sectors) and not any(any(b) for n, s in enumerate(self.sectors) for b in s["blocks"][n == 0:3] if b):
            r.state = "blank"
            r.notes.append(phones)
        else:
            r.state = "odd"
            r.notes = ["There is data on it that is not in the form phones use. Writing it replaces that data.", phones]
        shut = "This tag is locked for good. Nothing can change it." if fixed else ""
        if not shut and mine and any(not self._may_write(n) for n in mine):
            shut = "Its access settings do not allow changes with the keys NXP publishes."
        # Sectors that are set up already, without a directory, are what is left of a set-up that was cut short.
        if not shut and not mine and any(self.access(n) not in (FACTORY, *([NDEF_TRAILER[:3]] if n else [])) for n in range(self.count)):
            shut = "Its sectors are set up in a way this tool does not change."
        r.can = {"write": shut, "erase": shut if mine or shut else "There is nothing to erase in the form phones use." if r.state == "blank" else "",
                 "copy": "" if r.message else "There is nothing on it to copy.",
                 "lock": shut or ("" if mine else "Write it first, then lock it."),
                 "password": "Only an NTAG213, 215 or 216 can have a password."}
        return r

    def _may_write(self, n: int) -> bool:
        return self.access(n) in (NDEF_TRAILER[:3], FACTORY)

    # Changing it --------------------------------------------------------------------------

    def _put(self, block: int, data: bytes) -> None:
        if block == 0 or len(data) != 16:
            raise Refused("That block holds the card's number and is never written.")
        self.tag.write(block, data)

    def _open_for(self, n: int) -> None:
        s = self.sectors[n]
        if not self.open(n, dict(KEYS)[s["key"]], s["b"]):
            raise Refused("The tag did not open for writing. Hold it still and try again.")

    def write(self, message: bytes, progress=lambda share: None) -> None:
        r = self.reading()
        if r.can["write"]:
            raise Refused(r.can["write"])
        mine = self.ndef_sectors()
        if len(message) > ndef.most(48 * (len(mine) or self.count - 1)):
            raise Refused(f"It does not fit: it takes {len(message)} bytes, and this tag has room for {ndef.most(48 * (len(mine) or self.count - 1))}.")
        if not mine:
            self._set_up(lambda share: progress(share * 0.5))
            mine = self.ndef_sectors()
        room = 48 * len(mine)
        new = ndef.wrap(message, room)
        new += bytes(-len(new) % 16)
        blocks = [(n, 4 * n + i) for n in mine for i in range(3)][:len(new) // 16]
        first = new[:1] + b"\x00" + new[2:16]
        steps = [(blocks[0], first)] + [(b, new[16 * i:16 * i + 16]) for i, b in enumerate(blocks) if i] + [(blocks[0], new[:16])]
        at = None
        for i, ((n, block), data) in enumerate(steps):
            if n != at:
                self._open_for(n)
                at = n
            self._put(block, data)
            progress(0.5 + 0.35 * (i + 1) / len(steps))
        at, got = None, b""
        for i, (n, block) in enumerate(blocks):
            if n != at:
                self._open_for(n)
                at = n
            got += self.tag.read(block) or b""
            progress(0.85 + 0.15 * (i + 1) / len(blocks))
        if got != new:
            raise Refused("What was read back is not what was written. This tag is worn out or damaged.")
        self.sectors = []

    def _set_up(self, progress) -> None:
        """From the factory's settings to a tag phones read (AN1305, 6.5.1). The directory comes last: until it is
        there the card counts as not set up, and this can be done again from wherever it stopped."""
        for n in [*range(1, self.count), 0]:
            ready = self.access(n) == NDEF_TRAILER[:3]
            self._open_for(n)
            if n:
                for i in range(3):
                    if self.sectors[n]["blocks"][i] != bytes(16):
                        self._put(4 * n + i, bytes(16))
                key, trailer = PUBLIC_NDEF, NDEF_TRAILER
            else:
                mad = directory()
                self._put(1, mad[:16])
                self._put(2, mad[16:])
                key, trailer = PUBLIC_MAD, MAD_TRAILER
            if not ready:
                self._put(4 * n + 3, key + trailer + DEFAULT)
            progress((n or self.count) / self.count)
        self.sectors = []
        self.load()

    def erase(self, progress=lambda share: None) -> None:
        self.write(b"", lambda share: progress(share * 0.4))
        self.load()
        mine = self.ndef_sectors()
        for k, n in enumerate(mine):
            for i in range(3):
                if (n, i) != (mine[0], 0) and self.sectors[n]["blocks"][i] != bytes(16):
                    self._open_for(n)
                    self._put(4 * n + i, bytes(16))
            progress(0.4 + 0.6 * (k + 1) / len(mine))

    def lock_for_good(self, settings: bool = True) -> None:
        """AN1305's read-only state. After it the trailers cannot be written with any key."""
        r = self.reading()
        if r.can["lock"]:
            raise Refused(r.can["lock"])
        for n in [*self.ndef_sectors(), 0]:
            if self.open(n, DEFAULT, True):              # key B may write the trailer in both settings
                self._put(4 * n + 3, (PUBLIC_NDEF + NDEF_LOCKED if n else PUBLIC_MAD + MAD_LOCKED) + DEFAULT)
            elif self.access(n) not in (NDEF_LOCKED[:3], MAD_LOCKED[:3]):
                raise Refused("The tag did not open for locking. Hold it still and try again.")
        self.sectors = []
        self.tag.again()
        if self.reading().locked != "yes":
            raise Refused("The tag did not lock. Try again, and use another one if it goes on.")


def handler(reader: Pn532, target: dict, password: bytes | None = None) -> Type2 | Classic:
    """The one that can change this tag."""
    if target["sak"] in (0x08, 0x18, 0x88, 0x09):
        return Classic(Tag(reader, target))
    if target["sak"] == 0:
        return Type2(Tag(reader, target), password)
    raise Refused("This is not a plain tag, so this tool leaves it alone.")


def password_bytes(text: str) -> bytes:
    """Four characters, or eight hex digits."""
    if re.fullmatch(r"[0-9A-Fa-f]{8}", text):
        return bytes.fromhex(text)
    if len(text) == 4 and all(32 < ord(c) < 127 for c in text):
        return text.encode()
    raise Refused("An NTAG's password is 4 characters, or 8 digits of 0 to 9 and A to F.")
