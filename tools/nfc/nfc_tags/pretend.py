"""A PN532 and tags that are not there, for the tests and the demo.

The chip is imitated at the level of its frames and its two links, from UM0701-02: it starts asleep and spoils the
first exchange, does not acknowledge its address right after an exchange, says it is not ready until it is, loses what
is left of a frame that was not read whole, sends its last answer again on a NACK, and forgets a tag that did not
answer. The tags follow NXP's data sheets: READ starts over from page 0 past the end or at the password's page, lock
bytes and the capability container only ever gain bits, a refusal ends the conversation, and so on.
"""

from __future__ import annotations

import errno
import time

from . import ndef, tags
from .pn532 import ACK, NACK, unpack


# ---------- Tags ----------

class Silent(Exception):
    """No answer, or a refusal, which reaches the host as the same thing. code is what the chip then says."""

    def __init__(self, code: int = 1) -> None:
        self.code = code


class PretendNtag:
    """An NTAG213, 215 or 216."""

    sak, atqa, ats = 0x00, b"\x00\x44", b""

    def __init__(self, uid: str, storage: int = 0x0F, message: bytes | None = None, blank: bool = False) -> None:
        self.uid, self.storage = bytes.fromhex(uid.replace(":", "")), storage
        self.name, self.pages, self.last, cc, self.lock, self.cfg, _ = tags.NTAG[storage]
        self.mem = bytearray(4 * self.pages)
        u = self.uid
        self.mem[0:4] = u[:3] + bytes([0x88 ^ u[0] ^ u[1] ^ u[2]])
        self.mem[4:8] = u[3:7]
        self.mem[8] = u[3] ^ u[4] ^ u[5] ^ u[6]
        if not blank:
            self.mem[12:16] = bytes([0xE1, 0x10, cc, 0])
        self.mem[16:24] = bytes.fromhex("0103a00c340300fe" if storage == 0x0F else "0300fe0000000000")
        self.mem[4 * self.lock + 3] = 0xBD
        self.mem[4 * self.cfg:4 * self.cfg + 4] = b"\x04\x00\x00\xff"
        self.mem[4 * self.cfg + 8:4 * self.cfg + 12] = b"\xff" * 4
        self.worn = -1          # a page that no longer keeps what is written to it
        self.wrong, self.taps = 0, 0
        self.power()
        if message is not None:
            at = 5 if storage == 0x0F else 0
            data = ndef.wrap(message)
            self.mem[16 + at:16 + at + len(data)] = data

    def power(self) -> None:
        """The field was off: what holds only until then is forgotten."""
        self.authed = False
        self.auth0 = self.mem[4 * self.cfg + 3]
        self.fixed = bool(self.mem[4 * self.cfg + 4] & 0x40)

    def select(self) -> None:
        self.authed = False

    @property
    def access(self) -> int:
        return self.mem[4 * self.cfg + 4]

    def password(self, pwd: bytes, reading: bool = False, tries: int = 0) -> "PretendNtag":
        c = 4 * self.cfg
        self.mem[c + 8:c + 12] = pwd
        self.mem[c + 12:c + 14] = b"\x44\x44"
        self.mem[c + 3], self.mem[c + 4] = 4, (0x80 if reading else 0) | tries
        self.power()
        return self

    def frozen(self) -> "PretendNtag":
        self.mem[10:12] = b"\xff\xff"
        self.mem[15] = 0x0F
        self.mem[4 * self.lock:4 * self.lock + 3] = tags.NTAG[self.storage][6]
        return self

    def do(self, data: bytes) -> bytes:
        code = data[0]
        reads = self.pages if self.authed or not self.access & 0x80 else min(self.pages, self.auth0)
        if code == 0x60:
            return bytes([0, 4, 4, 2, 1, 0, self.storage, 3])
        if code == 0x30 and len(data) == 2:
            if data[1] >= reads:
                raise Silent()
            out = bytearray()
            for i in range(4):
                page = (data[1] + i) % reads
                hidden = page in (self.cfg + 2, self.cfg + 3)
                out += bytes(4) if hidden else self.mem[4 * page:4 * page + 4]
            return bytes(out)
        if code == 0xA2 and len(data) == 6:
            self.put(data[1], data[2:])
            return b""
        if code == 0x1B and len(data) == 5:
            limit = self.access & 7
            if limit and self.wrong >= limit:
                raise Silent()
            if data[1:] != bytes(self.mem[4 * self.cfg + 8:4 * self.cfg + 12]):
                self.wrong += 1
                raise Silent()
            self.wrong, self.authed = 0, True
            return bytes(self.mem[4 * self.cfg + 12:4 * self.cfg + 14])
        if code == 0x39 and self.access & 0x10:
            return self.taps.to_bytes(3, "little")
        raise Silent()

    def put(self, page: int, data: bytes) -> None:
        if not 2 <= page < self.pages or (page >= self.auth0 and not self.authed):
            raise Silent()
        dynamic = bytes(self.mem[4 * self.lock:4 * self.lock + 3])
        if page <= self.last and page != 2 and tags.locked_page(self.name, bytes(self.mem[10:12]), dynamic, page):
            raise Silent()
        if page in (self.cfg, self.cfg + 1) and self.fixed:
            raise Silent()
        at = 4 * page
        if page == 2:
            self.mem[10] |= data[2]
            self.mem[11] |= data[3]
        elif page in (3, self.lock):
            for i in range(4 if page == 3 else 3):
                self.mem[at + i] |= data[i]
        else:
            self.mem[at:at + 4] = data if page != self.worn else bytes([data[0], data[1] ^ 0x10, data[2], data[3]])


class PretendClassic:
    """A MIFARE Classic 1K. keys: a key of its own for some sectors."""

    sak, atqa, ats = 0x08, b"\x00\x04", b""

    def __init__(self, uid: str, own: dict[int, bytes] | None = None, message: bytes | None = None) -> None:
        self.uid = bytes.fromhex(uid.replace(":", ""))
        self.blocks = [bytearray(16) for _ in range(64)]
        self.blocks[0][:] = self.uid + bytes([self.uid[0] ^ self.uid[1] ^ self.uid[2] ^ self.uid[3], 0x08, 0x04, 0x00]) + b"\x62" * 8
        for n in range(16):
            key = (own or {}).get(n, tags.DEFAULT)
            self.blocks[4 * n + 3][:] = key + tags.FACTORY + b"\x69" + key
        self.open: tuple[int, bool] | None = None
        if message is not None:
            mad = tags.directory()
            self.blocks[1][:], self.blocks[2][:] = mad[:16], mad[16:]
            self.blocks[3][:] = tags.PUBLIC_MAD + tags.MAD_TRAILER + tags.DEFAULT
            for n in range(1, 16):
                self.blocks[4 * n + 3][:] = tags.PUBLIC_NDEF + tags.NDEF_TRAILER + tags.DEFAULT
            data = ndef.wrap(message)
            data += bytes(-len(data) % 16)
            for i in range(len(data) // 16):
                self.blocks[4 * (1 + i // 3) + i % 3][:] = data[16 * i:16 * i + 16]

    def power(self) -> None:
        self.open = None

    def select(self) -> None:
        self.open = None

    def bits(self, sector: int, which: int) -> tuple[int, int, int]:
        a = self.blocks[4 * sector + 3][6:9]
        c1, c2, c3 = a[1] >> 4, a[2] & 15, a[2] >> 4
        if (~a[0] & 0xFF) != (c2 << 4 | c1) or (~a[1] & 15) != c3:
            raise Silent()               # a sector whose access bits do not fit together is lost for good
        return c1 >> which & 1, c2 >> which & 1, c3 >> which & 1

    def do(self, data: bytes) -> bytes:
        code, block = data[0], data[1] if len(data) > 1 else 0
        if code in (0x60, 0x61) and len(data) == 12:
            sector, b = block // 4, code == 0x61
            trailer = self.blocks[4 * sector + 3] if block < 64 else None
            self.open = None
            if trailer is None or data[8:] != self.uid[-4:] or data[2:8] != bytes(trailer[10:] if b else trailer[:6]):
                raise Silent(0x14)
            if b and self.bits(sector, 3) in ((0, 0, 0), (0, 1, 0), (0, 0, 1)):
                raise Silent(0x14)       # key B can be read with these settings, so it opens nothing (table 7, note)
            self.open = (sector, b)
            return b""
        if self.open is None or self.open[0] != block // 4 or block > 63:
            raise Silent()
        sector, b = self.open
        which = 3 if block % 4 == 3 else block % 4
        c = self.bits(sector, which)
        if code == 0x30:
            if which < 3:
                if c in ((1, 1, 1),) or (c in ((0, 1, 1), (1, 0, 1)) and not b):
                    raise Silent()
                return bytes(self.blocks[block])
            t = self.blocks[block]
            readable = c in ((0, 0, 0), (0, 1, 0), (0, 0, 1))
            return bytes(6) + bytes(t[6:10]) + (bytes(t[10:]) if readable else bytes(6))
        if code == 0xA0 and len(data) == 18:
            if block == 0:
                raise Silent()
            if which < 3:
                may = c == (0, 0, 0) or (b and c in ((1, 0, 0), (1, 1, 0), (0, 1, 1)))
            else:
                may = c == (0, 0, 1) and not b or b and c == (0, 1, 1)
            if not may:
                raise Silent()
            self.blocks[block][:] = data[2:]
            return b""
        raise Silent()


class PretendCard:
    """A phone or a bank card."""

    def __init__(self, uid: str = "08:3A:5B:19") -> None:
        self.uid = bytes.fromhex(uid.replace(":", ""))
        self.sak, self.atqa, self.ats = 0x20, b"\x00\x04", bytes.fromhex("0578807002")

    def power(self) -> None:
        pass

    select = power

    def do(self, data: bytes) -> bytes:
        raise Silent()


class PretendOther(PretendCard):
    """What the reader hears in another way. kind: felica or b."""

    def __init__(self, kind: str) -> None:
        super().__init__("00:00:00:00")
        self.kind = kind


# ---------- The chip ----------

class PretendChip:
    """What is behind both links. field holds the tags on the reader; leave_after makes the tag go away in the middle."""

    def __init__(self, clock=time.monotonic) -> None:
        self.field: list = []
        self.clock = clock
        self.asleep, self.on, self.last_answer = True, False, b""
        self.selected = None
        self.listed: list = []
        self.leave_after: int | None = None
        self.exchanges = 0
        self.said: list[bytes] = []       # every command it was sent
        self.ic = 0x32

    def heard(self) -> list:
        return [t for t in self.field if not isinstance(t, PretendOther)]

    def answer(self, frame: bytes) -> bytes | None:
        """The frame it sends after its ACK, or None when it sends nothing."""
        what, data, _ = unpack(frame)
        if what != "data" or data[:1] != b"\xd4":
            return bytes.fromhex("0000ff01ff7f8100")
        code, rest = data[1], data[2:]
        self.said.append(data[1:])
        body = getattr(self, f"_c{code:02x}", lambda r: None)(rest)
        if body is None:
            return bytes.fromhex("0000ff01ff7f8100")
        out = bytes([0xD5, code + 1]) + body
        n = len(out)
        return b"\x00\x00\xff" + bytes([n, -n & 0xFF]) + out + bytes([-sum(out) & 0xFF, 0])

    def _c14(self, rest: bytes) -> bytes:
        return b""

    def _c02(self, rest: bytes) -> bytes:
        return bytes([self.ic, 1, 6, 7])

    def _c32(self, rest: bytes) -> bytes:
        if rest[0] == 1:
            on = bool(rest[1] & 1)
            if on != self.on:
                for t in self.field:
                    t.power()
            self.on = on
        return b""

    def _c4a(self, rest: bytes) -> bytes:
        most, kind, known = rest[0], rest[1], rest[2:]
        self.on = True
        self.selected, self.listed = None, []
        if kind == 1:
            return b"\x01\x01\x12\x01" + bytes(16) if any(getattr(t, "kind", "") == "felica" for t in self.field) else b"\x00"
        if kind == 3:
            return b"\x01\x01\x50" + bytes(11) + b"\x01\x00" if any(getattr(t, "kind", "") == "b" for t in self.field) else b"\x00"
        here = self.heard()
        if known:
            want = bytes(b for b in known if b != 0x88) if len(known) > 4 else known
            here = [t for t in here if t.uid == want] or [t for t in here if known == t.uid or known[1:] == t.uid]
        out = b""
        for i, t in enumerate(here[:most]):
            t.select()
            self.listed.append(t)
            self.selected = t
            out += bytes([i + 1]) + t.atqa + bytes([t.sak, len(t.uid)]) + t.uid + t.ats
        return bytes([len(self.listed)]) + out

    def _talk(self, tag, data: bytes) -> bytes:
        self.exchanges += 1
        if self.leave_after is not None:
            self.leave_after -= 1
            if self.leave_after < 0:
                self.leave_after = None
                self.field.remove(tag)
        if tag is None or tag not in self.field:
            return b"\x01"
        try:
            return b"\x00" + tag.do(data)
        except Silent as err:
            self.selected, self.listed = None, []     # it stops listening until it is selected again
            return bytes([err.code])

    def _c40(self, rest: bytes) -> bytes | None:
        if rest[1] not in (0x60, 0x61, 0x30, 0xA0, 0xA2) or rest[1] in (0x60, 0x61) and len(rest) != 13:
            return None                               # to this command 60 is a MIFARE sign-in, and nothing else
        if not 1 <= rest[0] <= len(self.listed):
            return b"\x27"
        return self._talk(self.listed[rest[0] - 1], rest[1:])

    def _c42(self, rest: bytes) -> bytes:
        return self._talk(self.selected, rest)


class PretendBus:
    """i2c.Bus's shape, with the chip at 0x24. expander puts another part at that address instead."""

    WAIT = 0.0005

    def __init__(self, chip: PretendChip, expander: bool = False) -> None:
        self.chip, self.expander = chip, expander
        self.there, self.damage, self.busy_until, self.out, self.ready_at = True, 0, 0.0, [], 0.0
        self.written: list[bytes] = []

    def close(self) -> None:
        pass

    def answers(self, address: int) -> bool:
        return self.there and address == 0x24

    def _here(self) -> None:
        if not self.there:
            raise OSError(errno.EREMOTEIO, "Remote I/O error")

    def write(self, address: int, data: bytes) -> None:
        self._here()
        self.written.append(data)
        if self.expander:
            return
        if self.chip.asleep:
            self.chip.asleep = False
            raise OSError(errno.EREMOTEIO, "Remote I/O error")     # the clock was held, and the Pi read it wrong
        now = time.monotonic()
        if now < self.busy_until:
            raise OSError(errno.EREMOTEIO, "Remote I/O error")
        if data == NACK:
            self.out = [self.chip.last_answer]
        elif data == ACK:
            self.out = []
        else:
            answer = self.chip.answer(data)
            self.chip.last_answer = answer
            self.out = [ACK, answer]
        self.ready_at = now + self.WAIT

    def read(self, address: int, count: int) -> bytes:
        self._here()
        if self.expander:
            return b"\xff" * count
        now = time.monotonic()
        if not self.out or now < self.ready_at:
            return bytes(count)
        if count == 1:
            return b"\x01"
        frame = self.out.pop(0)              # read whole or not, it is gone
        if self.damage and frame != ACK:
            self.damage -= 1
            frame = frame[:7] + bytes([frame[7] ^ 0x40]) + frame[8:]
        self.ready_at, self.busy_until = now + self.WAIT, now + self.WAIT
        return (b"\x01" + frame + b"\x00" * count)[:count]


class PretendSerial:
    """pyserial's shape. What: "pn532", "silent", or "chatty" for a board that is not a reader and talks."""

    def __init__(self, chip: PretendChip, what: str = "pn532") -> None:
        self.chip, self.what, self.there = chip, what, True
        self.waiting = bytearray(b"ets Jul 29 2019 boot" * 4 if what == "chatty" else b"")
        self.awake = False

    @property
    def in_waiting(self) -> int:
        if not self.there:
            raise OSError(errno.EIO, "Input/output error")
        return len(self.waiting)

    def read(self, count: int = 1) -> bytes:
        if not self.there:
            raise OSError(errno.EIO, "Input/output error")
        out = bytes(self.waiting[:count])
        del self.waiting[:count]
        if not out and count:
            time.sleep(0.002)
        return out

    def write(self, data: bytes) -> None:
        if not self.there:
            raise OSError(errno.EIO, "Input/output error")
        if self.what != "pn532":
            return
        if b"\x55\x55" in data[:4]:
            self.awake = True
            return
        if not self.awake:
            return
        if data == ACK:
            return
        if data == NACK:
            self.waiting += self.chip.last_answer
            return
        self.chip.last_answer = self.chip.answer(data)
        self.waiting += ACK + self.chip.last_answer

    def reset_input_buffer(self) -> None:
        if self.there:
            self.waiting.clear()

    def close(self) -> None:
        pass
