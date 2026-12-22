"""USB power testers on their own USB port: FNIRSI FNB58, FNB48, FNB48S, FNB48P, C1 and FNAC-28, and the POWER-Z KM003C.

FNIRSI. 64-byte reports both ways, AA, a code, 61 bytes, a CRC-8 (polynomial
39, start 42, over bytes 1 to 62). Learned from khromov/fnirsi-reader (MIT),
baryluk/fnirsi-usb-power-data-logger (MIT) and LHX369963/fnb48s-cli (MIT),
which agree on all of this; no code was taken.

| Host sends | |
|---|---|
| 81, 82, 82 | start, on the FNB58, FNB48S and FNB48P |
| 81, 82, 83 | start, on the FNB48 and C1 |
| 83 | go on: once a second on the first kind, after each packet on the second. It stops by itself about half a second after the last |

A packet of code 04 has four samples of 15 bytes from byte 2, 10 ms apart:
volts and amps (u32, 1/100000), D+ and D- (u16, 1/1000), one byte that is a
status, and the temperature (u16, 1/10 degree).

What it does wrong, from the same projects' issue lists, and what is done here:

- Commands sent without a pause freeze it, screen included (issue 7, and the
  fix in pull request 26): 10 ms after each.
- FNB58 firmware 0.68 stops unless asked after every packet (issue 19). When
  one that is asked now and then has fallen silent three times, it is asked
  every time.
- Some firmware gets its own CRC wrong (pull request 15). A tester that has
  sent one good CRC is held to it. One that never does is believed on its
  values alone.
- Closed while it still sends, an FNB48 freezes its display: what comes is
  read until it stops.

POWER-Z KM003C. The same protocol on its bulk and its HID interface, from
okhsunrog/km003c-protocol-research (MIT) and km003c-rs (Apache-2.0). Only its
44-byte block of readings is asked for here: an answer longer than one 64-byte
report has been seen to restart the meter over HID, and its USB PD messages are
longer. Never add another attribute to KM_ASK.
"""

from __future__ import annotations

import math
import struct
import time

from ..units import Reading
from .serialdev import LineError
from .stream import Stream

MODELS = {
    "fnb58": {"title": "FNIRSI FNB58", "new": True, "max_v": 28.0, "max_a": 7.0},
    "fnb48s": {"title": "FNIRSI FNB48S or FNB48P", "new": True, "max_v": 28.0, "max_a": 7.0},
    "fnb48": {"title": "FNIRSI FNB48", "new": False, "max_v": 28.0, "max_a": 7.0},
    "c1": {"title": "FNIRSI C1", "new": False, "max_v": 28.0, "max_a": 7.0},
    "km003c": {"title": "POWER-Z KM003C", "new": True, "max_v": 55.0, "max_a": 7.0},
}
RATE = 100                 # samples a second a FNIRSI sends
KEEP = 600                 # seconds of them kept in memory
SAMPLE = struct.Struct("<IIHHBH")
DOUBTS = 10                # packets in a row with a wrong CRC, and none right yet, before the CRC is what is doubted
KM_RATE = 50
KM_ASK = 0x0001            # the ADC block, and nothing else: see above


def _table() -> bytes:
    out = bytearray()
    for byte in range(256):
        for _ in range(8):
            byte = (byte << 1 ^ 0x39) & 0xFF if byte & 0x80 else byte << 1
        out.append(byte)
    return bytes(out)


CRC = _table()


def crc8(data: bytes) -> int:
    crc = 0x42
    for byte in data:
        crc = CRC[crc ^ byte]
    return crc


def command(code: int) -> bytes:
    body = bytes([code]) + bytes(61)
    return b"\xaa" + body + bytes([crc8(body)])


def samples(packet: bytes) -> list[tuple[float, float, float, float, float]]:
    """[(volts, amps, D+, D-, degrees)] of a data packet."""
    out = []
    for i in range(4):
        v, a, dp, dn, _status, temp = SAMPLE.unpack_from(packet, 2 + 15 * i)
        out.append((v / 1e5, a / 1e5, dp / 1e3, dn / 1e3, temp / 10))
    return out


class Steady:
    """Times for samples that come in handfuls: evenly spaced, and slowly pulled to when they really arrive."""

    def __init__(self, step: float) -> None:
        self.step, self.last = step, None

    def times(self, now: float, n: int) -> list[float]:
        due = now - (n - 1) * self.step
        first = due if self.last is None or abs(self.last + self.step - due) > 0.25 else self.last + self.step + 0.05 * (due - self.last - self.step)
        if self.last is not None:
            first = max(first, self.last + 1e-4)
        out = [first + i * self.step for i in range(n)]
        self.last = out[-1]
        return out


class UsbTester(Stream):
    gear = "usbtester"
    grain = {"V": 0.003, "A": 0.0005, "W": 0.003, "C": 0.15}
    columns = ("volts", "amps", "dplus", "dminus")
    size = RATE * KEEP

    def __init__(self, cfg: dict, ctx) -> None:
        super().__init__(cfg, ctx)
        self.model = MODELS[cfg["model"]]
        self.km = cfg["model"] == "km003c"
        self.seen = 0                       # how far take() has read the ring
        self.temp: float | None = None
        self.cc: tuple[float, float] | None = None
        self.good = self.bad = self.doubted = 0
        self.quiet = self.fell = 0          # reads in a row that brought nothing, and how often it fell silent
        self.pace = 0.4 if self.model["new"] else 0.0        # seconds between asking it to go on; 0 is after every packet
        self.asked = 0.0
        self.tid = 0
        self.clocked = Steady(1 / KM_RATE if self.km else 1 / RATE)

    @property
    def rate(self) -> int:
        return KM_RATE if self.km else RATE

    def connect(self):
        return self.ctx.open_hid("usbtester", self.cfg["model"], self.cfg.get("which", ""), self.model["title"])

    def begin(self, port) -> None:
        if self.km:
            return
        for code in (0x81, 0x82, 0x82 if self.model["new"] else 0x83):
            port.write(command(code))
            self.sleep(0.01)
        self.asked = time.monotonic()

    def step(self, port) -> None:
        if self.km:
            self._ask(port)
        else:
            self._listen(port)

    # FNIRSI ------------------------------------------------------------------------------

    def _go_on(self, port) -> None:
        port.write(command(0x83))
        self.asked = time.monotonic()

    def _listen(self, port) -> None:
        packet = port.read(0.3)
        if not packet:
            self.quiet += 1
            if self.quiet == 1 and self.ring.n:
                self.fell += 1
                if self.fell >= 3:
                    self.pace = 0.0
            if self.quiet >= 10:
                raise self.silence()
            self._go_on(port)
            return
        self.quiet = 0
        if time.monotonic() - self.asked >= self.pace:
            self._go_on(port)
        if len(packet) < 64 or packet[0] != 0xAA or packet[1] != 0x04 or not self._believed(packet):
            return
        got = samples(packet)
        for t, (v, a, dp, dn, temp) in zip(self.clocked.times(self.clock(), 4), got):
            self.ring.add(t, (v, a, dp, dn))
            self.temp = temp
        self.fresh.set()

    def _believed(self, packet: bytes) -> bool:
        if crc8(packet[1:63]) == packet[63]:
            self.good += 1
            return True
        self.bad += 1
        if self.good:
            return False                  # it can do a CRC, so this packet is damaged
        self.doubted += 1
        # Never one right: this firmware gets them wrong. What it says has to be possible, though.
        return self.doubted > DOUBTS and all(v <= self.model["max_v"] * 1.1 and a <= self.model["max_a"] * 1.5 and dp < 6 and dn < 6 and t < 120
                                             for v, a, dp, dn, t in samples(packet))

    def silence(self) -> Exception:
        return LineError(f"The USB tester sends no readings: {self.model['title']}")

    def end(self, port) -> None:
        if self.km:
            return
        until = time.monotonic() + 1.0
        while time.monotonic() < until and port.read(0.12):
            pass

    # POWER-Z -------------------------------------------------------------------------------

    def _ask(self, port) -> None:
        began = time.monotonic()
        self.tid = (self.tid + 1) & 0xFF
        port.write(struct.pack("<BBH", 0x0C, self.tid, KM_ASK << 1))
        got = None
        while got is None and time.monotonic() - began < 0.5:
            got = self._block(port.read(0.1))
        if got is None:
            self.quiet += 1
            if self.quiet >= 5:
                raise self.silence()
            return
        self.quiet = 0
        v, a, dp, dn = got
        self.ring.add(self.clocked.times(self.clock(), 1)[0], (v, a, dp, dn))
        self.fresh.set()
        self.halt.wait(max(0.0, 1 / KM_RATE - (time.monotonic() - began)))

    def _block(self, packet: bytes) -> tuple | None:
        """An answer to the last question, or None for anything else (it says goodbye by itself after ten idle seconds)."""
        if len(packet) < 52 or packet[0] & 0x7F != 0x41 or packet[1] != self.tid:
            return None
        head = struct.unpack_from("<I", packet, 4)[0]
        if head & 0x7FFF != KM_ASK or head >> 22 < 44:
            return None
        volts, amps = struct.unpack_from("<ii", packet, 8)
        temp, cc1, cc2, dp, dn = struct.unpack_from("<hHHHH", packet, 8 + 24)
        self.temp = temp / 128 if temp != -32768 else self.temp
        self.cc = (cc1 / 1e4, cc2 / 1e4)
        return volts / 1e6, abs(amps) / 1e6, dp / 1e4, dn / 1e4      # the sign is only which way through the meter

    # For the log --------------------------------------------------------------------------------

    def take(self) -> Reading:
        """The averages since the last time. A dip or a peak inside is kept as a reading of its own, when it stands out."""
        self.seen, rows = self.ring.after(self.seen)
        rd = Reading()
        if not rows:
            raise self.silence()
        n = len(rows)
        volts, amps = [r[1] for r in rows], [r[2] for r in rows]
        v, a = math.fsum(volts) / n, math.fsum(amps) / n
        rd.add("voltage", round(v, 5), "V")
        rd.add("current", round(a, 5), "A")
        rd.add("power", round(math.fsum(x * y for x, y in zip(volts, amps)) / n, 5), "W")
        low, top = min(volts), max(amps)
        rd.add("voltage-low", round(low, 5), "V", keep=v - low > max(0.05, 0.01 * v))
        rd.add("current-peak", round(top, 5), "A", keep=top - a > max(0.05, 0.1 * a))
        rd.add("dplus-voltage", round(rows[-1][3], 3), "V")
        rd.add("dminus-voltage", round(rows[-1][4], 3), "V")
        if self.temp is not None:
            rd.add("temperature", round(self.temp, 1), "C")
        rd.info["model"] = self.model["title"]
        return rd
