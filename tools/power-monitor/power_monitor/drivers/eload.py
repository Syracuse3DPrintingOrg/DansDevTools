"""Atorch DL24 and DL24P electronic loads, for battery tests. There are two, and they look alike.

With a serial port (a CH340 inside): 9600 baud, the PX-100 protocol. From
misdoro/Electronic_load_px100, tshaddack/dl24 and
syssi/esphome-atorch-dl24 (Apache-2.0).

| Sent | Answer |
|---|---|
| B1 B2, code, two bytes, B6 | 6F for a command; CA CB, three bytes, CE CF for a question |
| 01 with 0100 or 0000 | load on, load off |
| 02, 03 | current, cut-off voltage: whole part, then hundredths |
| 04, 05 | time limit in seconds; counters to zero |
| 10 to 18 | on, mV, mA, time, mAh, mWh, degrees, current set (hundredths), cut-off set (hundredths) |

It also sends a 36-byte report by itself every second (FF 55 01 ... with a sum
XOR 44), in the middle of other answers. Its mode cannot be read or set: only
constant current works from here.

As a USB HID device (0483:5750, sold since about 2025, no serial port): from
sophusand/atorch-dl24p-python (MIT: captured from the maker's program, on
firmware 1.1.0) and nevetssf/aTorch-DL24P.

| Sent, padded to 64 bytes | |
|---|---|
| 55 05 01, code, four bytes, EE FF | no answer to a setting: read them back |
| 03 | the settings: floats, big end first |
| 05 | the readings: 14 numbers of 32 bits, small end first, thousandths |
| 21, 29, 31 | value of the mode, cut-off voltage, time limit (hours, then minutes) |
| 25 | load on or off |
| 47 | constant current. Any change of mode switches the load off, a quarter second later |

Its cut-off voltage is shown and not obeyed (firmware 1.1.0), so the test is
ended from here: discharge.py. It does obey its time limit, which is set as
well, for when this device is gone.

What it can take, from the maker's manual as sophusand's project gives it: 20 A
and 2 to 200 V; 150 W under 36 V, 60 W to 80 V, 45 W above. Its transistor has
a name for failing near those (done.land, tshaddack), so a source starts with
10 A and 100 W.
"""

from __future__ import annotations

import math
import struct
import time

from ..units import Reading
from .serialdev import Line, LineError
from .stream import Stream

MODELS = {"dl24-serial": {"title": "Atorch DL24 on a serial port", "baudrate": 9600}, "dl24-usb": {"title": "Atorch DL24 on USB", "baudrate": 0}}
MAX_AMPS = 20.0


def most_watts(volts: float) -> float:
    return 150.0 if volts < 36 else 60.0 if volts <= 80 else 45.0


class LoadError(RuntimeError):
    """It did not take a setting. The text is for the person at the screen."""


class Atorch(Stream):
    """What both have in common. now: {"t", "v", "a", "temp", "on", "ah", "wh"}, ah and wh by its own counters."""

    gear = "eload"
    grain = {"V": 0.002, "A": 0.002, "W": 0.005, "C": 0.5}
    is_load = True
    columns = ("volts", "amps")
    size = 4000
    period = 0.4

    def __init__(self, cfg: dict, ctx) -> None:
        super().__init__(cfg, ctx)
        self.now: dict | None = None
        self.missed = 0

    def measure(self, port) -> dict | None:
        raise NotImplementedError

    def step(self, port) -> None:
        with self.io:
            got = self.measure(port)
        if got is None:
            self.missed += 1
            if self.missed >= 4:
                raise self.silence()
            return
        self.missed = 0
        self.now = {**got, "t": self.clock()}
        self.ring.add(self.now["t"], (got["v"], got["a"]))
        self.fresh.set()
        self.halt.wait(self.period)

    def silence(self) -> Exception:
        return LineError("no answer from the electronic load")

    def take(self) -> Reading:
        now = self.now
        if now is None:
            raise self.silence()
        rd = Reading()
        rd.add("voltage", round(now["v"], 3), "V")
        rd.add("current", round(now["a"], 3), "A")
        rd.add("power", round(now["v"] * now["a"], 3), "W")
        if now.get("temp") is not None:
            rd.add("temperature", now["temp"], "C")
        rd.add("output", int(now["on"]), "", "state", "On" if now["on"] else "Off")
        rd.info["model"] = MODELS[self.cfg["model"]]["title"]
        return rd

    def limits(self) -> dict:
        return {"amps": min(self.cfg["max_current"], MAX_AMPS), "watts": self.cfg["max_power"]}

    # Commands. The caller has passed the writes switch, or is ending a test of its own. ----------------------

    def _with(self, do):
        self.start()
        port = self.port
        if port is None:
            raise self.silence()
        with self.io:
            return do(port)

    def set_up(self, amps: float, cutoff: float, minutes: int) -> None:
        """Constant current, the cut-off and the time limit, each read back. The load is off when this returns."""
        self._with(lambda port: self._set_up(port, amps, cutoff, minutes))

    def on(self) -> None:
        self._with(lambda port: self._switch(port, True))

    def off(self) -> bool:
        """Switch the load off. True once it says that it is."""
        def go(port) -> bool:
            for _ in range(3):
                self._switch(port, False)
                got = self.measure(port)
                if got is None:                   # it is asked again soon: whoever waits here has other loads to watch
                    return False
                self.now = {**got, "t": self.clock()}
                if not got["on"]:
                    return True
            return False

        return self._with(go)

    def _set_up(self, port, amps: float, cutoff: float, minutes: int) -> None:
        raise NotImplementedError

    def _switch(self, port, on: bool) -> None:
        raise NotImplementedError


# With a serial port ---------------------------------------------------------------------------------------

class SerialLoad(Atorch):
    def __init__(self, cfg: dict, ctx) -> None:
        super().__init__(cfg, ctx)
        self.buf = b""
        self.late = False                        # an answer is still owed
        self.turn = 0
        self.slow: dict = {"temp": None, "mah": 0, "mwh": 0}

    def connect(self):
        line = Line({**self.cfg, "transport": "serial"}, self.ctx)
        line.open()
        return line

    def _token(self) -> tuple[str, bytes] | None:
        """The next whole thing in what has come: ("ack", b""), ("answer", three bytes) or ("report", 36 bytes)."""
        while self.buf:
            b = self.buf
            if b[0] == 0xFF:
                if len(b) < 3:
                    return None
                size = {0x01: 36, 0x02: 8, 0x11: 10}.get(b[2]) if b[1] == 0x55 else None
                if size:
                    if len(b) < size:
                        return None
                    if (sum(b[2:size - 1]) & 0xFF) ^ 0x44 == b[size - 1]:
                        self.buf = b[size:]
                        return "report", b[:size]
            elif b[0] == 0xCA:
                if len(b) < 7:
                    return None
                if b[1] == 0xCB and b[5:7] == b"\xce\xcf":
                    self.buf = b[7:]
                    return "answer", b[2:5]
            elif b[0] == 0x6F:
                self.buf = b[1:]
                return "ack", b""
            self.buf = b[1:]
        return None

    def _say(self, port, code: int, one: int = 0, two: int = 0, want: str = "answer", wait: float = 0.6) -> bytes | None:
        """Send a frame and wait for its kind of reply. None when it does not come."""
        if self.late:                             # a late reply to an earlier question is not one to this
            port.drain()
            self.buf, self.late = b"", False
        port.write(bytes((0xB1, 0xB2, code, one, two, 0xB6)))
        end = time.monotonic() + wait
        while time.monotonic() < end:
            self.buf = (self.buf + port.read_some(256))[-512:]
            while (got := self._token()) is not None:
                if got[0] == want:
                    return got[1]
        self.late = True
        return None

    def _number(self, port, code: int) -> int | None:
        got = self._say(port, code)
        return None if got is None else int.from_bytes(got, "big")

    def measure(self, port) -> dict | None:
        first = []
        for code in (0x11, 0x12, 0x10):
            first.append(self._number(port, code))
            if first[-1] is None:
                return None
        mv, ma, on = first
        if mv > 260_000 or ma > 60_000:
            return None
        self.turn += 1
        code, key = ((0x16, "temp"), (0x14, "mah"), (0x15, "mwh"))[self.turn % 3]
        extra = self._number(port, code)
        if extra is not None:
            self.slow[key] = extra
        return {"v": mv / 1000, "a": ma / 1000, "on": on == 1, "temp": self.slow["temp"], "ah": self.slow["mah"] / 1000, "wh": self.slow["mwh"] / 1000}

    def _set(self, port, code: int, one: int, two: int, what: str, check: int | None = None, want: int = 0) -> None:
        for _ in range(3):
            if self._say(port, code, one, two, "ack") is not None and (check is None or self._number(port, check) == want):
                return
        raise LoadError(f"The load did not take the {what}. Nothing was started.")

    def _set_up(self, port, amps: float, cutoff: float, minutes: int) -> None:
        self._set(port, 0x01, 0, 0, "command to switch off", 0x10, 0)
        c, v, s = round(amps * 100), round(cutoff * 100), min(minutes * 60, 65535)
        self._set(port, 0x02, *divmod(c, 100), "current", 0x17, c)
        self._set(port, 0x03, *divmod(v, 100), "cut-off voltage", 0x18, v)
        self._set(port, 0x04, *divmod(s, 256), "time limit")
        self._set(port, 0x05, 0, 0, "command to clear its counters")

    def _switch(self, port, on: bool) -> None:
        self._say(port, 0x01, int(on), 0, "ack")


# As a HID device --------------------------------------------------------------------------------------------

class HidLoad(Atorch):
    def connect(self):
        return self.ctx.open_hid("eload", self.cfg["model"], self.cfg.get("which", ""), "Atorch DL24")

    @staticmethod
    def _send(port, code: int, data: bytes = bytes(4)) -> None:
        out = b"\x55\x05\x01" + bytes([code]) + data + b"\xee\xff"
        port.write(out + bytes(64 - len(out)))

    def _ask(self, port, code: int, wait: float = 0.5) -> bytes | None:
        while port.read(0):                       # what another program asked for, or an answer that came late
            pass
        self._send(port, code)
        end = time.monotonic() + wait
        while (left := end - time.monotonic()) > 0:
            got = port.read(left)
            if len(got) >= 62 and got[0] == 0xAA and got[3] == code:
                return got
        return None

    def measure(self, port) -> dict | None:
        got = self._ask(port, 0x05)
        if got is None:
            return None
        w = struct.unpack_from("<14I", got, 4)
        return {"v": w[1] / 1000, "a": w[2] / 1000, "on": w[12] == 1, "temp": round(w[9] / 1000, 1), "ah": w[6] / 1e6, "wh": w[5] / 1000}

    def _settings(self, port) -> dict | None:
        got = self._ask(port, 0x03)
        if got is None:
            return None
        value, = struct.unpack_from(">f", got, 4)
        cutoff, = struct.unpack_from(">f", got, 20)
        return {"value": value, "cutoff": cutoff, "mode": got[48], "minutes": got[53] * 60 + got[54]}

    def _set_up(self, port, amps: float, cutoff: float, minutes: int) -> None:
        self._switch(port, False)
        now = self._settings(port)
        if now is None:
            raise self.silence()
        if now["mode"] != 0:
            self._send(port, 0x47)
            self.sleep(0.4)
        minutes = min(max(1, minutes), 99 * 60 + 59)
        self._send(port, 0x21, struct.pack(">f", amps))
        self._send(port, 0x29, struct.pack(">f", cutoff))
        self._send(port, 0x31, bytes((minutes // 60, 0, 0, 1)))
        self._send(port, 0x31, bytes((minutes % 60, 0, 0, 2)))
        for _ in range(4):
            self.sleep(0.1)
            now = self._settings(port)
            if now and now["mode"] == 0 and math.isclose(now["value"], amps, abs_tol=0.002) and now["minutes"] == minutes:
                return
        raise LoadError("The load did not take the settings. Nothing was started.")

    def _switch(self, port, on: bool) -> None:
        self._send(port, 0x25, bytes((int(on), 0, 0, 0)))
        self.sleep(0.05)
