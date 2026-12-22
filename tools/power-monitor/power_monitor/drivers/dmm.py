"""Multimeters that talk: OWON XDM1041 and XDM1241 on their USB serial port, any SCPI meter, and the UNI-T UT61E+ family.

What a reading is called depends on what the meter is set to: voltage in DC
volts, resistance in ohms. So one source has a line on the chart for each
function it was used in. Only one is measured at a time.

OWON XDM1041 (and XDM1241, XDM2041). 115200 baud unless its menu says
otherwise, newline endings. From TheHWcave/OWON-XDM1041 (MIT: a tested command
list) and markusdd/rusty_meter (MIT).

| Command | Answer |
|---|---|
| *IDN? | OWON,XDM1041,serial,V4.3.0,3 |
| FUNC? | "VOLT", "VOLT AC", "CURR", "CURR AC", "RES", "FRES", "CAP", "FREQ", "PER", "DIOD", "CONT", "TEMP", in quotes on newer firmware |
| MEAS1? | the value as a plain number; 1E+9 for an open line |
| MEAS1:SHOW? | the same as it is on the display, with its unit. Its ohm is the bytes A6 B8, its micro is AA CC |
| AUTO? | 1 while the range is automatic |
| CONF:VOLT:DC AUTO and so on | sets the function |

What it does wrong, from the same places, and what is done here:

- After its function or range changes it answers late and with the old value:
  12.03 V comes back as 12.03 ohms. So a value counts only when the function
  was the same before and after it was asked for, and has been for SETTLE.
- In temperature it stops for three seconds every ten minutes, and then sends
  all the answers at once. After a missed answer the line is emptied first.
- Before firmware 4.3 FUNC? is said to mix up DIOD and CONT (rusty_meter); the
  command list of firmware 1.2 does not know of that. So its display is asked:
  a diode is in volts and continuity in ohms.
- Firmware of May 2021 answers OK, nOK, nOK to every command that asks nothing.
- SYST:REM locks its front buttons. It is not needed, and never sent.

Any other SCPI meter: *IDN?, FUNC? and READ?, with 9.9E37 for an overload.

UNI-T UT61E+, UT61B+, UT61D+, UT161B, UT161D, UT161E, on UNI-T's USB cable.
From antoinecellerier/dmm-tools (its notes; GPL, so nothing was copied),
1v14RK05/UT61E-Plus-USB-HID-Protocol (MIT) and ljakob/unit_ut61eplus.
Frames are AB CD, a length, the content, and a 16-bit sum. 5E asks for a
reading, 5F for its name.

- The cable has a CP2110 (9600 baud, its serial port has to be set up) or a
  CH9329. dmm-tools has the second as 1a86:e429, which needs no setting up;
  the MIT project as 1a86:e729, which is told 19200 baud first. Both are done.
- The meter sends only after its USB button was held until an S shows.
- In AC+DC volts it sends the DC part and the AC part by turns.
- While HOLD, MIN or MAX is on it sends the kept value, not the live one.
"""

from __future__ import annotations

import math
import re
import time

from ..units import Reading
from .serialdev import Line, LineError
from .stream import Stream

# What a meter can be set to: the reading's name, its unit, what it is called, and how an OWON is told.
FUNCTIONS = {
    "dcv": ("voltage", "V", "DC Voltage", "CONF:VOLT:DC AUTO"),
    "acv": ("ac-voltage", "V", "AC Voltage", "CONF:VOLT:AC AUTO"),
    "acdcv": ("voltage", "V", "AC and DC Voltage", ""),
    "dca": ("current", "A", "DC Current", "CONF:CURR:DC AUTO"),
    "aca": ("ac-current", "A", "AC Current", "CONF:CURR:AC AUTO"),
    "ohm": ("resistance", "\u03a9", "Resistance", "CONF:RES AUTO"),
    "ohm4": ("resistance", "\u03a9", "Resistance, Four Wires", "CONF:FRES AUTO"),
    "cont": ("continuity", "\u03a9", "Continuity", "CONF:CONT"),
    "diode": ("diode-voltage", "V", "Diode Test", "CONF:DIOD"),
    "cap": ("capacitance", "F", "Capacitance", "CONF:CAP AUTO"),
    "freq": ("frequency", "Hz", "Frequency", "CONF:FREQ"),
    "period": ("period", "ms", "Period", "CONF:PER"),
    "temp": ("temperature", "C", "Temperature", "CONF:TEMP:RTD KITS90"),
    "duty": ("duty-cycle", "%", "Duty Cycle", ""),
    "hfe": ("gain", "", "Transistor Gain", ""),
    "ncv": ("field", "", "Mains Nearby", ""),
}
SETTABLE = ("dcv", "acv", "ohm", "cont", "diode", "cap", "freq", "dca", "aca", "temp")
MODELS = {
    "owon-xdm": {"title": "OWON XDM1041 or XDM1241", "baudrate": 115200, "counts": 55000},
    "scpi": {"title": "SCPI multimeter", "baudrate": 9600, "counts": 0},
    "ut61eplus": {"title": "UNI-T UT61E+ family", "baudrate": 0, "counts": 22000},
}
# FUNC? in the words of an OWON and of the bench meters it is modelled on.
WORDS = {"VOLT": "dcv", "VOLT:DC": "dcv", "VOLT DC": "dcv", "VOLT:AC": "acv", "VOLT AC": "acv", "CURR": "dca", "CURR:DC": "dca", "CURR DC": "dca",
         "CURR:AC": "aca", "CURR AC": "aca", "RES": "ohm", "FRES": "ohm4", "CONT": "cont", "DIOD": "diode", "CAP": "cap", "FREQ": "freq", "PER": "period",
         "TEMP": "temp", "TEMP:RTD": "temp", "TEMP:FRTD": "temp", "TEMP:TC": "temp"}
SETTLE = 1.2               # seconds after a change of function in which nothing is believed
FAR = 1e20                 # a SCPI meter's way to say overload is a number this big
OPEN = 1e9                 # an OWON's, for an open line


class Sample:
    """One reading: which function, the number in base units (None over range), and the meter's own way of writing it."""

    __slots__ = ("func", "value", "over", "auto", "flags", "shown", "unit", "extra")

    def __init__(self, func: str, value: float | None, over: bool = False, auto: bool | None = None, flags=(), shown: str = "", unit: str = "", extra=None) -> None:
        self.func, self.value, self.over, self.auto, self.flags = func, value, over, auto, tuple(flags)
        self.shown, self.unit, self.extra = shown, unit, extra


# What a unit is shown in, largest first.
PREFIX = ((1e6, "M"), (1e3, "k"), (1.0, ""), (1e-3, "m"), (1e-6, "\u00b5"), (1e-9, "n"), (1e-12, "p"))
STEPS = {"\u03a9": (1e6, 1e3, 1.0), "F": (1e-3, 1e-6, 1e-9), "Hz": (1e6, 1e3, 1.0), "V": (1.0, 1e-3), "A": (1.0, 1e-3, 1e-6)}


def face(value: float | None, unit: str, counts: int = 55000) -> tuple[str, str]:
    """(digits, unit) as a meter's display has them: 12.345 V, 4.7012 k\u03a9.

    counts: where its display ends. One of 55000 has ranges that end at 0.55, 5.5, 55 and 550.
    """
    shown = {"C": "\u00b0C"}.get(unit, unit)
    if value is None:
        return "OL", shown
    counts = counts or 120000
    places = len(str(counts)) - 1
    lead, a = counts / 10 ** places, abs(value)
    scale = next((s for s in STEPS.get(unit, (1.0,)) if a >= s * lead / 10), STEPS.get(unit, (1.0,))[-1]) if a else 1.0
    x, decimals = value / scale, places
    while decimals > 0 and abs(x) >= lead * 10 ** (places - decimals):
        decimals -= 1
    if unit in ("%", "C"):
        decimals = min(decimals, 1)
    return f"{x:.{decimals}f}", next((p for s, p in PREFIX if s == scale), "") + shown


class Dmm(Stream):
    """What the three kinds have in common: the newest sample, and how it is logged."""

    gear = "dmm"
    columns = ("value",)
    size = 6000
    period = 0.1               # between questions while somebody looks

    def __init__(self, cfg: dict, ctx) -> None:
        super().__init__(cfg, ctx)
        self.now: Sample | None = None
        self.func = ""
        self.identity = ""
        self.counts = MODELS[cfg["model"]]["counts"]
        self.missed = 0
        self.changed = 0           # goes up with each change of function

    @property
    def can_set(self) -> bool:
        return self.cfg["model"] == "owon-xdm"

    def put(self, sample: Sample) -> None:
        if sample.func != self.func:
            self.func = sample.func
            self.changed += 1
            self.ring.clear()
        self.now = sample
        self.ring.add(self.clock(), (sample.value,))
        self.fresh.set()

    def rest(self) -> None:
        """Between two readings: short while a page looks on, else once an interval."""
        looking = time.monotonic() - self.watched < 6
        self.halt.wait(self.period if looking else max(self.period, min(self.cfg["interval"], 5.0) * 0.8))

    def silence(self) -> Exception:
        return LineError("no answer from the multimeter")

    def take(self) -> Reading:
        s = self.now
        rd = Reading()
        if s is None:
            raise self.silence()
        key, unit, title, _ = FUNCTIONS[s.func]
        digits, shown = face(s.value, unit, self.counts) if not s.shown else (s.shown, s.unit)
        over = "Open" if s.func in ("ohm", "ohm4", "cont", "diode") else "Over range"
        rd.add(key, s.value, unit, text=over if s.over else f"{digits} {shown}".strip())
        for name, (value, its) in (s.extra or {}).items():
            rd.add(name, value, its)
        rd.add("function", list(FUNCTIONS).index(s.func), "", "state", title)
        if self.identity:
            rd.info["identity"] = self.identity
        if "Hold" in s.flags:
            rd.info["hold"] = "yes"
        if "Low battery" in s.flags:
            rd.fault("The multimeter's own battery is low")
        return rd


class ScpiDmm(Dmm):
    def __init__(self, cfg: dict, ctx) -> None:
        super().__init__(cfg, ctx)
        self.owon = cfg["model"] == "owon-xdm"
        self.waiting: Sample | None = None        # read, and not yet known to belong to its function
        self.told, self.since = "", 0.0           # the function it named last, and since when
        self.auto: bool | None = None
        self.turn = 0
        self.mixed = False                        # its firmware may have DIOD and CONT the wrong way round

    def connect(self):
        line = Line(self.cfg, self.ctx)
        line.open()
        return line

    def begin(self, port) -> None:
        port.drain()
        said = self.ask(port, "*IDN?") or self.ask(port, "*IDN?")
        if not said:
            raise self.silence()
        self.identity = re.sub(r"[^\x20-\x7e]", "", said)[:80]
        m = re.search(r"V(\d+)\.(\d+)", self.identity)
        self.mixed = self.owon and bool(m) and (int(m[1]), int(m[2])) < (4, 3)

    def ask(self, port, command: str, wait: float = 1.0) -> str:
        """One question and its line. "" when nothing came in time."""
        port.write(command.encode() + b"\n")
        buf, end = b"", time.monotonic() + wait
        while time.monotonic() < end and len(buf) < 400:
            buf += port.read_some(128)
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                if line.strip() and line.strip() not in (b"OK", b"nOK"):      # leftovers of a command that asked nothing
                    self.raw = line.strip()
                    return line.decode("latin-1").strip()
        return ""

    def step(self, port) -> None:
        with self.io:
            func = self._function(port)
            if func:
                if func != self.told:
                    self.told, self.since, self.waiting = func, time.monotonic() if self.told else 0.0, None
                if self.waiting is not None and self.waiting.func == func and time.monotonic() - self.since > SETTLE:
                    self.put(self.waiting)
                self.waiting = self._value(port, func)
                self.missed = 0 if self.waiting is not None else self.missed + 1
            else:
                self.waiting = None
                self.missed += 1
            if self.missed and self.missed < 4:
                port.drain()                      # what comes late belongs to an earlier question
            elif self.missed:
                raise self.silence()
        self.rest()

    def _function(self, port) -> str:
        said = self.ask(port, "FUNC?", 3.5 if self.missed else 1.0).strip('"').upper().replace("  ", " ")
        func = WORDS.get(said, "")
        if func in ("cont", "diode") and self.mixed:
            shown = self.ask(port, "MEAS1:SHOW?")
            if shown and re.search(r"\xa6\xb8|\u03a9|ohm", shown, re.I):
                return "cont"
            if shown and re.search(r"[0-9]\s*m?V", shown):
                return "diode"
            return "diode" if func == "cont" else "cont"
        return func

    def _value(self, port, func: str) -> Sample | None:
        said = self.ask(port, "MEAS1?" if self.owon else "READ?", 1.5 if self.owon else 4.0)
        try:
            value = float(said)
        except ValueError:
            return None
        if self.owon:
            self.turn += 1
            if self.auto is None or self.turn % 8 == 0:
                self.auto = {"1": True, "0": False}.get(self.ask(port, "AUTO?"), self.auto)
        over = not math.isfinite(value) or abs(value) >= FAR or self.owon and abs(value) >= OPEN and func in ("ohm", "ohm4", "cont", "diode", "cap")
        if func == "period":
            value *= 1000
        return Sample(func, None if over else value, over, self.auto)

    def set_function(self, func: str) -> None:
        """Turn an OWON's dial from here. The caller has passed the writes switch."""
        self.start()
        port = self.port
        if port is None:
            raise self.silence()
        with self.io:
            port.write(FUNCTIONS[func][3].encode() + b"\n")
            self.sleep(0.2)
            port.drain()
            self.waiting = None


# UNI-T -----------------------------------------------------------------------------------------------

UNIT_MODES = {0x00: "acv", 0x01: "acv", 0x02: "dcv", 0x03: "dcv", 0x04: "freq", 0x05: "duty", 0x06: "ohm", 0x07: "cont", 0x08: "diode", 0x09: "cap",
              0x0A: "temp", 0x0B: "temp", 0x0C: "dca", 0x0D: "aca", 0x0E: "dca", 0x0F: "aca", 0x10: "dca", 0x11: "aca", 0x12: "hfe", 0x14: "ncv",
              0x15: "acv", 0x18: "acv", 0x19: "acdcv"}
# The unit on its display by range, where a mode has more than one. The 6000 and the 22000 count models have the same.
UNIT_RANGES = {0x04: ("Hz", "Hz", "kHz", "kHz", "kHz", "MHz", "MHz", "MHz"), 0x06: ("\u03a9", "k\u03a9", "k\u03a9", "k\u03a9", "M\u03a9", "M\u03a9", "M\u03a9"),
               0x09: ("nF", "nF", "\u00b5F", "\u00b5F", "\u00b5F", "mF", "mF", "mF")}
UNIT_ONE = {0x01: "mV", 0x03: "mV", 0x05: "%", 0x07: "\u03a9", 0x0A: "\u00b0C", 0x0B: "\u00b0F", 0x0C: "\u00b5A", 0x0D: "\u00b5A", 0x0E: "mA", 0x0F: "mA", 0x10: "A", 0x11: "A",
            0x12: "", 0x14: ""}
SCALE = {p: s for s, p in PREFIX if p}


def frame(payload: bytes) -> bytes:
    out = b"\xab\xcd" + bytes([len(payload) + 2]) + payload
    return out + (sum(out) & 0xFFFF).to_bytes(2, "big")


def unframe(buf: bytearray) -> bytes | None:
    """The content of the next whole frame, taken out of the buffer. None while there is none."""
    while len(buf) >= 3:
        if buf[0] != 0xAB or buf[1] != 0xCD or not 3 <= buf[2] <= 60:
            del buf[0]
            continue
        end = buf[2] + 3
        if len(buf) < end:
            return None
        body = bytes(buf[:end])
        if sum(body[:-2]) & 0xFFFF == int.from_bytes(body[-2:], "big"):
            del buf[:end]
            return body[3:-2]
        del buf[0]
    return None


def read_unit(body: bytes) -> Sample | None:
    """A reading of 14 bytes: mode, range, seven characters, two of the bar, three of flags."""
    if len(body) != 14:
        return None
    mode, rng = body[0], body[1] & 0x0F
    func = UNIT_MODES.get(mode)
    if func is None:
        return None
    text = body[2:9].decode("latin-1").replace(" ", "")
    one, two, three = (b & 0x0F for b in body[11:14])
    unit = UNIT_RANGES[mode][min(rng, len(UNIT_RANGES[mode]) - 1)] if mode in UNIT_RANGES else UNIT_ONE.get(mode, "V")
    flags = [name for bit, name in ((1, "Relative"), (2, "Hold"), (4, "Min"), (8, "Max")) if one & bit]
    flags += [name for bit, name in ((1, "Over 30 V"), (2, "Low battery")) if two & bit]
    flags += [name for bit, name in ((2, "Lowest peak"), (4, "Highest peak")) if three & bit]
    auto = not two & 4 if func not in ("cont", "diode", "ncv") else None
    if func == "ncv":                                    # it draws a dash for each step, and EF with nothing near
        return Sample(func, float(text.count("-")), False, auto, flags, {0: "None"}.get(text.count("-"), "-" * text.count("-")), "")
    if "O" in text and "L" in text:
        return Sample(func, None, True, auto, flags, "OL", unit)
    try:
        value = float(text)
    except ValueError:
        return None
    if unit == "\u00b0F":
        return Sample(func, (value - 32) / 1.8, False, auto, flags, text, unit)
    base = FUNCTIONS[func][1]
    scale = SCALE.get(unit[0], 1.0) if len(unit) > 1 and unit[1:] == base else 1.0
    s = Sample(func, value * scale, False, auto, flags, text, unit)
    s.extra = "ac" if func == "acdcv" and three & 8 else None
    return s


class UnitDmm(Dmm):
    """The UT61E+ family. The meter is asked for each reading, and sends about ten a second at most."""

    period = 0.12

    def __init__(self, cfg: dict, ctx) -> None:
        super().__init__(cfg, ctx)
        self.buf = bytearray()
        self.chip = ""
        self.ac: float | None = None

    def connect(self):
        return self.ctx.open_hid("dmm", self.cfg["model"], self.cfg.get("which", ""), "multimeter cable")

    def begin(self, port) -> None:
        found = getattr(port, "about", {})
        self.chip = "cp2110" if found.get("vendor") == 0x10C4 else "ch9329"
        if self.chip == "cp2110":                              # Silicon Labs AN434: port on, 9600 8N1, empty the buffer
            port.feature(b"\x41\x01")
            port.feature(b"\x50" + (9600).to_bytes(4, "big") + b"\x00\x00\x03\x00")
            port.feature(b"\x43\x02")
        elif found.get("product") == 0xE729:
            for words in (b"\x00\x40\x4d\x1f\x00\x00\x00\x01\x00", b"\x00\x40\x4d\x01\x02\x01\x00\x00\x00"):
                try:
                    port.feature(words)
                except OSError:                                # a cable of the first kind behind this id needs none of it
                    break
                self.sleep(0.04)
        self.send(port, 0x5F)
        end = time.monotonic() + 0.8
        while time.monotonic() < end and not self.identity:
            body = self.receive(port, 0.2)
            if body and re.fullmatch(rb"[ -~]{4,16}", body):
                self.identity = "UNI-T " + body.decode().strip()
        self.counts = 6000 if re.search(r"61B|61D", self.identity) else 22000

    def send(self, port, code: int) -> None:
        data = frame(bytes([code]))
        if self.chip == "cp2110":
            port.write(data, report=len(data))                 # the report's number is how many bytes it carries
        else:
            port.write(bytes([len(data)]) + data + bytes(63 - len(data)))

    def receive(self, port, wait: float) -> bytes | None:
        end = time.monotonic() + wait
        while True:
            body = unframe(self.buf)
            if body is not None:
                return body
            left = end - time.monotonic()
            if left <= 0:
                return None
            got = port.read(left)
            if got and 0 < got[0] <= 63:
                self.buf += got[1:1 + got[0]]
                del self.buf[:-256]

    def step(self, port) -> None:
        self.send(port, 0x5E)
        end, sample = time.monotonic() + 0.6, None
        while sample is None and time.monotonic() < end:
            body = self.receive(port, end - time.monotonic())
            sample = read_unit(body) if body else None
        if sample is None:
            self.missed += 1
            if self.missed >= 4:
                raise self.silence()
            return
        self.missed = 0
        if sample.extra == "ac":                               # the AC half of AC+DC goes beside the DC half
            self.ac = sample.value
        else:
            sample.extra = {"ac-voltage": (self.ac, "V")} if sample.func == "acdcv" else None
            self.put(sample)
        self.rest()

    def silence(self) -> Exception:
        return LineError("The multimeter's cable is there, and the meter sends nothing")
