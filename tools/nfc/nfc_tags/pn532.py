"""The PN532, over I2C or a USB serial adapter (its HSU mode).

Every number here is from NXP's PN532 User Manual, UM0701-02: frames 6.2.1, I2C 6.2.4, waking 6.3 and 7.2.11,
commands 7.2 and 7.3, error codes table 13. I2C timing is from the PN532/C1 data sheet, table 320.

What makes this chip hard over I2C, and what is done about it:

- It starts asleep, and holds the clock line low for up to 1 ms (2 ms with a slow crystal, 6.3.3) while it wakes on
  its own address. The I2C controller of a Raspberry Pi is known for reading a wrong bit when a part does that (the
  kernel's i2c-bcm2835 driver says so), so the first exchange is expected to fail and is made again.
- It may not acknowledge its address for a moment after an exchange (6.2.4). That is not a missing reader.
- Every read starts with a status byte. While bit 0 of it is clear, the rest of that read means nothing, and the read
  has to be ended and begun again. A frame must be read whole: what is left when the read ends is lost.
- The data sheet asks for 1.3 between a stop and the next start, and gives the unit as ms. libnfc waits 5 ms.
"""

from __future__ import annotations

import errno
import time

ADDRESS = 0x24          # the manual's 0x48 for writing and 0x49 for reading, without the read bit
TO_CHIP, FROM_CHIP = 0xD4, 0xD5
ACK, NACK = b"\x00\x00\xff\x00\xff\x00", b"\x00\x00\xff\xff\x00\x00"
VERSION, SAM, RF_CONFIG, LIST, EXCHANGE, THRU, RELEASE = 0x02, 0x14, 0x32, 0x4A, 0x40, 0x42, 0x52
TYPE_A, FELICA, TYPE_B, JEWEL = 0x00, 0x01, 0x03, 0x04

TIMEOUT, CRC, PARITY, BIT_COUNT, FRAMING, AUTH = 0x01, 0x02, 0x03, 0x04, 0x05, 0x14


class ReaderError(RuntimeError):
    """The reader, not the tag: a sentence for the screen. gone is true when it is not there any more."""

    def __init__(self, says: str, gone: bool = False) -> None:
        super().__init__(says)
        self.gone = gone


class TagError(RuntimeError):
    """The tag did not do it. code is from table 13: 1 is no answer, which is also how a refusal arrives."""

    def __init__(self, code: int) -> None:
        super().__init__(f"tag error {code:#04x}")
        self.code = code


def pack(data: bytes) -> bytes:
    """An information frame. data is what follows the frame identifier."""
    body = bytes([TO_CHIP]) + data
    n = len(body)
    head = bytes([n, -n & 0xFF]) if n <= 255 else b"\xff\xff" + bytes([n >> 8, n & 0xFF, -((n >> 8) + n) & 0xFF])
    return b"\x00\x00\xff" + head + body + bytes([-sum(body) & 0xFF, 0])


def unpack(raw: bytes) -> tuple[str, bytes, int]:
    """(what it is, its data, how many bytes were used). What: "ack", "nack", "error", "data", "bad" for a checksum
    that does not fit, and "more" while the frame is not complete. For "more" the number is how many bytes it needs."""
    at = raw.find(b"\x00\xff")
    if at < 0:
        return "more", b"", len(raw) + 6
    at += 2
    if len(raw) < at + 2:
        return "more", b"", at + 3
    n, check = raw[at], raw[at + 1]
    if (n, check) == (0, 0xFF):
        return "ack", b"", at + 2
    if (n, check) == (0xFF, 0):
        return "nack", b"", at + 2
    start = at + 2
    if (n, check) == (0xFF, 0xFF):
        if len(raw) < at + 5:
            return "more", b"", at + 6
        n, start = raw[at + 2] << 8 | raw[at + 3], at + 5
        if (raw[at + 2] + raw[at + 3] + raw[at + 4]) & 0xFF or n > 265:
            return "bad", b"", at + 5
    elif (n + check) & 0xFF:
        return "bad", b"", at + 2
    end = start + n + 1
    if len(raw) < end:
        return "more", b"", end
    if sum(raw[start:end]) & 0xFF:
        return "bad", b"", end
    if n == 1 and raw[start] == 0x7F:
        return "error", b"", end
    return "data", raw[start:start + n], end


# ---------- The two ways in ----------

class I2cLink:
    """The chip on a bus of i2c.Bus's shape."""

    GAP = 0.002       # between a stop and the next start
    name = "the I2C pins"

    def __init__(self, bus, address: int = ADDRESS, clock=time.monotonic, sleep=time.sleep) -> None:
        self.bus, self.address, self.clock, self.sleep = bus, address, clock, sleep
        self.last = 0.0

    def _do(self, call, *args):
        wait = self.last + self.GAP - self.clock()
        if wait > 0:
            self.sleep(wait)
        try:
            return call(self.address, *args)
        finally:
            self.last = self.clock()

    def write(self, data: bytes) -> None:
        for attempt in range(6):
            try:
                self._do(self.bus.write, data)
                return
            except OSError as err:
                if attempt == 5:
                    raise trouble(err) from None
                self.sleep(0.005)   # asleep, or still busy with the last exchange

    def frame(self, timeout: float, most: int) -> tuple[str, bytes]:
        """The next frame from the chip. most is how much data it can hold, 0 for an ACK, which is read to the byte."""
        end, last, want = self.clock() + timeout, None, most + 12 if most else 1 + len(ACK)
        while self.clock() < end:
            try:
                ready = self._do(self.bus.read, 1)[0] & 1
            except OSError as err:
                last, ready = err, 0
            if not ready:
                self.sleep(0.001)
                continue
            try:
                raw = self._do(self.bus.read, want)
            except OSError as err:
                last = err
                continue
            if not raw[0] & 1:
                continue
            what, data, used = unpack(raw[1:])
            if what == "more" and used + 1 > want and want < 280:
                want = min(280, used + 2)   # longer than expected: what was not read is lost, so ask for it again
                self.write(NACK)
                continue
            return ("bad" if what == "more" else what), data
        if last is not None and last.errno in (errno.EREMOTEIO, errno.ENXIO, errno.ENODEV):
            raise trouble(last)
        return "late", b""

    def quiet(self) -> None:
        pass

    def wake(self) -> None:
        pass   # its own address wakes it, and the frame that did is sent again

    def close(self) -> None:
        self.bus.close()


class SerialLink:
    """The chip on a serial port of pyserial's shape, 115200 baud as it starts."""

    name = "a USB serial adapter"

    def __init__(self, port, clock=time.monotonic) -> None:
        self.port, self.clock, self.held = port, clock, b""

    def _io(self, call, *args):
        try:
            return call(*args)
        except (OSError, TypeError, ValueError):   # pyserial raises the last two on a port that went away
            raise ReaderError("The USB serial adapter was unplugged.", gone=True) from None

    def write(self, data: bytes) -> None:
        self._io(self.port.write, data)

    def wake(self) -> None:
        """In its power-down the chip needs some rising edges and a moment first (7.2.11, figure 65)."""
        self.quiet()
        self.write(b"\x55\x55" + bytes(14))

    def frame(self, timeout: float, most: int) -> tuple[str, bytes]:
        end = self.clock() + timeout
        while True:
            what, data, used = unpack(self.held)
            if what != "more":
                self.held = self.held[used:]
                return what, data
            if self.clock() > end:
                return "late", b""
            self.held = (self.held + self._io(self.port.read, 1) + self._io(self.port.read, self._io(lambda: self.port.in_waiting)))[-600:]

    def quiet(self) -> None:
        """Forget what came in: it does not answer the next question."""
        self.held = b""
        self._io(self.port.reset_input_buffer)

    def close(self) -> None:
        try:
            self.port.close()
        except (OSError, TypeError, ValueError):
            pass


def trouble(err: OSError) -> ReaderError:
    if err.errno in (errno.EREMOTEIO, errno.ENXIO, errno.EIO, errno.EINVAL, errno.ENODEV):
        return ReaderError("The reader stopped answering. Check its four wires.", gone=True)
    if err.errno in (errno.ETIMEDOUT, errno.EAGAIN, errno.EBUSY):
        return ReaderError("The I2C bus is held up. Unplug the reader's power for a moment, or look for a loose wire.", gone=True)
    if err.errno in (errno.EACCES, errno.EPERM):
        return ReaderError("This tool is not allowed to use the I2C pins. Its user needs the i2c group.")
    return ReaderError("The I2C bus could not be used.", gone=True)


# ---------- The chip ----------

class Pn532:
    def __init__(self, link) -> None:
        self.link, self.version = link, ""
        self.first = 1.6 if isinstance(link, SerialLink) else 0.3   # a USB adapter on a Pi can hold the first answer back for a second

    def command(self, code: int, data: bytes = b"", timeout: float = 0.5, most: int = 32, ack: float | None = None) -> bytes:
        """What the chip answers after the command's own code."""
        self.link.quiet()
        self.link.write(pack(bytes([code]) + data))
        what, _ = self.link.frame(ack or 0.1, 0)
        if what == "late":
            raise ReaderError("The reader does not answer.")
        if what != "ack":
            raise ReaderError("The reader answered with something else. The wires may be loose or too long.")
        for attempt in range(4):
            what, got = self.link.frame(timeout, most)
            if what == "bad":
                self.link.write(NACK)    # the chip says its last answer again, and nothing is done twice
                continue
            if what == "error":
                raise ReaderError("The reader did not take a command. It may not be a PN532.")
            if what == "late":
                self.link.write(ACK)     # which also tells it to give the command up (6.2.1.3)
                raise ReaderError("The reader does not answer.")
            if what == "data" and len(got) >= 2 and got[0] == FROM_CHIP and got[1] == code + 1:
                return got[2:]
        raise ReaderError("The reader's answers arrive damaged. Shorten its wires.")

    def begin(self) -> str:
        """Wake it, ask what it is, and set it up. Returns its firmware's version."""
        last: ReaderError | None = None
        for attempt in range(4):
            try:
                self.link.wake()
                self.command(SAM, b"\x01\x14\x00", ack=self.first)   # normal mode: no security chip, no interrupt line
                break
            except ReaderError as err:
                last = err
                time.sleep(0.01)
        else:
            raise last or ReaderError("The reader does not answer.")
        got = self.command(VERSION)
        if len(got) < 3 or got[0] != 0x32:
            raise ReaderError("Something answered, and it is not a PN532.")
        self.version = f"{got[1]}.{got[2]}"
        self.command(RF_CONFIG, b"\x05\xff\x01\x02")   # look three times for a tag, not for ever
        self.command(RF_CONFIG, b"\x02\x00\x0b\x0a")   # a tag has 51 ms to answer
        return self.version

    def field(self, on: bool) -> None:
        self.command(RF_CONFIG, bytes([0x01, 0x01 if on else 0x00]))

    def look(self, most: int = 1, uid: bytes = b"") -> list[dict]:
        """The type A tags in the field: [{"tg", "atqa", "sak", "uid", "ats"}]. uid asks for that one."""
        known = (b"\x88" + uid if len(uid) == 7 else b"\x88" + uid[:3] + b"\x88" + uid[3:] if len(uid) == 10 else uid)
        got = self.command(LIST, bytes([most, TYPE_A]) + known, timeout=1.0, most=48 * most)
        return targets(got)

    def other(self) -> str:
        """The kinds this tool can only name: "felica", "b", or nothing."""
        got = self.command(LIST, bytes([1, FELICA]) + b"\x00\xff\xff\x00\x00", timeout=1.0, most=32)
        if got[:1] == b"\x01":
            return "felica"
        got = self.command(LIST, bytes([1, TYPE_B, 0]), timeout=1.0, most=48)
        return "b" if got[:1] == b"\x01" else ""

    def exchange(self, tg: int, data: bytes, most: int = 32) -> bytes:
        """A command the chip knows: MIFARE reads, writes and authentication, and ISO 14443-4 messages (7.3.8)."""
        return self._status(self.command(EXCHANGE, bytes([tg]) + data, timeout=1.5, most=most))

    def raw(self, data: bytes, most: int = 40) -> bytes:
        """Anything else, sent as it is (7.3.9). The codes of an NTAG's newer commands, such as 60 and 1B, mean
        something else to exchange()."""
        return self._status(self.command(THRU, data, timeout=1.0, most=most))

    @staticmethod
    def _status(got: bytes) -> bytes:
        if not got:
            raise ReaderError("The reader's answer was empty.")
        if got[0] & 0x3F:
            raise TagError(got[0] & 0x3F)
        return got[1:]


def targets(got: bytes) -> list[dict]:
    """The answer to a look, taken apart. Every length in it is the tag's word, so each is checked."""
    out, at = [], 1
    for _ in range(min(got[0] if got else 0, 2)):
        if len(got) < at + 5:
            break
        tg, atqa, sak, n = got[at], got[at + 1:at + 3], got[at + 3], got[at + 4]
        uid = got[at + 5:at + 5 + n]
        if n not in (4, 7, 10) or len(uid) != n:
            break
        at += 5 + n
        ats = b""
        if sak & 0x20 and at < len(got) and got[at]:
            ats = got[at:at + got[at]]
            at += got[at]
        out.append({"tg": tg, "atqa": atqa, "sak": sak, "uid": uid, "ats": ats})
    return out
