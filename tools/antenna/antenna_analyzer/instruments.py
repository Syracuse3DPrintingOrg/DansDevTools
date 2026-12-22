"""Talking to the analyzers.

The NanoVNA and the tinySA have a text shell: a line, its echo, the answer, and "ch> " when it is done. The commands
used here, from the firmware (ttrftech/NanoVNA main.c, DiSlord/NanoVNA-D main.c 1.2.52, erikkaashoek/tinySA main.c and
sa_cmd.c, tinySA wiki "USB Interface"):

| Command                          | Does |
|----------------------------------|------|
| info, version, help, vbat        | Who it is, what it knows, its battery in mV |
| scan START STOP POINTS MASK      | One sweep. MASK 1 frequency, 2 S11, 4 S21, each as text. Leaves the screen paused |
| cal, cal off, cal on             | Whether its own calibration is applied to what it sends |
| cal open/short/load/thru/isoln, cal done, save N | Its own calibration, step by step, and keeping it |
| bandwidth                        | How long it listens at each point. The two firmwares number it differently |
| threshold, edelay, resume        | Where it goes over to harmonics; the delay it takes off; its screen again |
| mode, rbw, attenuate, ultra, sweep cw, level, modulation, output | tinySA only |

The V2 family has registers instead (NanoVNA V2 user manual, appendix II; NanoVNA2-firmware main2.cpp). Its answers
are raw, whatever its own screen is calibrated for.
"""

from __future__ import annotations

import math
import re
import struct
import threading
import time

from . import rf
from .serialport import Port, PortError

PROMPT = b"ch> "
MOST_ANSWER = 4_000_000


class Unknown(RuntimeError):
    """What answers is not something this tool can work with. Said as it is."""


class Stopped(RuntimeError):
    """Somebody no longer wants the answer."""


# What each model reaches: lowest and highest frequency of use in Hz, and points in one scan. The firmware sets higher
# ones, but what it measures there is mostly noise. From the makers' specifications: nanovna.com (H, H4), the NanoVNA V2
# user manual, and NanoVNA-Saver's own table for the rest.
MODELS = [
    ("NanoVNA-H 4", "NanoVNA-H4", 10_000, 1_500_000_000, 401),
    ("NanoVNA-H4", "NanoVNA-H4", 10_000, 1_500_000_000, 401),
    ("NanoVNA-H", "NanoVNA-H", 10_000, 1_500_000_000, 101),
    ("NanoVNA-F_V2", "NanoVNA-F V2", 50_000, 3_000_000_000, 201),
    ("NanoVNA-F_V3", "NanoVNA-F V3", 50_000, 6_000_000_000, 201),
    ("NanoVNA-F", "NanoVNA-F", 50_000, 1_000_000_000, 101),
    ("SV4401A", "SV4401A", 50_000, 4_400_000_000, 101),
    ("SV6301A", "SV6301A", 50_000, 6_300_000_000, 101),
    ("JNCRadio_VNA_3G", "JNCRadio VNA 3G", 50_000, 3_000_000_000, 201),
    ("NanoVNA", "NanoVNA", 50_000, 900_000_000, 101),
]
SPEEDS = ("fast", "normal", "precise")


def number(text: str) -> float:
    """A number as these print it. The tinySA's %e writes 10 as ':', so -100 can come as -:.000000e+01."""
    v = float(text.replace(":", "10"))
    if not math.isfinite(v):
        raise ValueError(text)
    return v


class Shell:
    """The text shell both families share."""

    def __init__(self, port: Port, quit: threading.Event | None = None) -> None:
        self.port, self.quit = port, quit or threading.Event()
        self.knows: set[str] = set()

    def sync(self) -> bool:
        """Whether a shell answers: an empty line brings the prompt."""
        for wait in (0.4, 0.8, 1.5):
            self.port.drain(0.03, 1.5)
            self.port.write(b"\r")
            got, until = b"", time.monotonic() + wait
            while time.monotonic() < until:
                got += self.port.read(0.05)
                if got.endswith(PROMPT):
                    return True
                if got[:1] == b"2" and len(got) == 1:
                    return False                     # a V2 answers 0x0D with a 2
        return False

    def ask(self, line: str, idle: float = 3.0) -> list[str]:
        """Send a line and return the lines of the answer. idle is how long it may stay silent."""
        if not re.fullmatch(r"[ -~]{1,63}", line):
            raise ValueError("not a command")
        self.port.write(line.encode("ascii") + b"\r")
        got, last = bytearray(), time.monotonic()
        while not got.endswith(PROMPT):
            part = self.port.read(0.1)
            now = time.monotonic()
            if part:
                got += part
                last = now
                if len(got) > MOST_ANSWER:
                    raise PortError("The analyzer sends without end. Unplug it and plug it in again.")
            elif now - last > idle:
                raise PortError("The analyzer stopped answering. Unplug it, plug it in again and wait for its screen.")
            if self.quit.is_set():
                raise Stopped()
        lines = [x.strip("\r") for x in got[:-len(PROMPT)].decode("ascii", "replace").split("\n")]
        if lines and lines[0].strip() == line:
            lines = lines[1:]
        lines = [x.strip() for x in lines if x.strip() and x.strip() != "ui on"]
        for x in lines[:2]:
            if x == "keypad active":
                raise PortError("A keypad is open on the analyzer's own screen. Close it there.")
            if x in ("usb disk mode active", "firmware update active"):
                raise PortError("The analyzer is being a USB disk. Leave that mode on its own screen.")
            if x == "Command timeout":
                raise PortError("That sweep takes longer than the analyzer allows. Use a narrower range or a wider RBW.")
        return lines

    def try_ask(self, line: str) -> list[str]:
        """An answer, or nothing when it does not know the command."""
        if self.knows and line.split()[0] not in self.knows:
            return []
        got = self.ask(line)
        return [] if got and got[0] == line.split()[0] + "?" else got

    def learn(self) -> str:
        """Fill in what it knows. Returns what info and version say, as one text."""
        said = "\n".join(self.ask("help"))
        self.knows = set(re.findall(r"[a-z][a-z0-9_]*", said))
        return "\n".join(self.try_ask("info")) + "\n" + "\n".join(self.try_ask("version"))

    def battery(self) -> float | None:
        got = " ".join(self.try_ask("vbat"))
        m = re.search(r"(\d{3,5})\s*m", got)
        return int(m[1]) / 1000 if m else None


def who(port: Port, quit: threading.Event | None = None, serial: str = ""):
    """Ask what is on a port and return its driver."""
    port.drain(0.03, 0.5)
    shell = Shell(port, quit)
    if shell.sync():
        said = shell.learn()
        low = said.lower()
        if "tinysa" in low:
            return TinySa(shell, said, serial)
        if "nanovna" in low or {"scan", "cal", "edelay"} <= shell.knows or any(m[0].lower() in low for m in MODELS):
            return NanoVna(shell, said, serial)
        raise Unknown("Something answers there, but it is not an analyzer this tool knows.")
    v2 = V2(port, quit, serial)
    if v2.present():
        v2.meet()
        return v2
    raise Unknown("Nothing on that port answers like a NanoVNA or a tinySA.")


class NanoVna:
    """A NanoVNA with the shell: the original, -H, -H4, -F and others built on the same firmware."""

    kind = "vna"

    def __init__(self, shell: Shell, said: str, serial: str = "") -> None:
        self.shell, self.serial = shell, serial
        self.modern = "dislord" in said.lower()
        found = next((m for m in MODELS if m[0].lower() in said.lower()), MODELS[-1])
        self.model, self.low, self.high, self.most = found[1:]
        m = re.search(r"\bp:(\d{2,5})\b", said)
        if m:
            self.most = max(21, min(4096, int(m[1])))
            if self.model == "NanoVNA":              # the H's firmware calls its board plain NanoVNA, and knows its points
                self.model, self.low, self.high = ("NanoVNA-H4" if self.most > 301 else "NanoVNA-H"), 10_000, 1_500_000_000
        m = re.search(r"(?:Version:\s*|^)v?(\d+\.\d+[\w.-]*)", said, re.M | re.I)
        self.version = m[1][:24] if m else ""
        m = re.search(r"current:\s*(\d{6,10})", " ".join(shell.try_ask("threshold")))
        step = int(m[1]) if m else 300_000_100
        self.breaks = [step * k for k in (1, 3, 5, 7) if step * k < self.high]
        self.own = "cal'ed" in " ".join(shell.try_ask("cal"))      # its own calibration is on
        self.raw = False
        self.delay = 0.0
        self._bandwidth_was = " ".join(shell.try_ask("bandwidth"))
        self._sweep_was = " ".join(shell.try_ask("sweep"))       # the newer firmware keeps a scan's points for its own screen
        self.per_point, self.source, self.limit = 0.004, -9.0, 10.0
        self.masks = True

    def speed(self, name: str) -> None:
        """Its IF bandwidth: 1 kHz, 333 (300) Hz or 100 Hz. Narrower is slower and quieter."""
        if "bandwidth" not in self.shell.knows:
            return
        if "Hz)" in self._bandwidth_was:
            self.shell.ask(f"bandwidth {({'fast': 3, 'normal': 11, 'precise': 39})[name]}")
        else:
            self.shell.ask(f"bandwidth {({'fast': 1000, 'normal': 300, 'precise': 100})[name]}")
        self.per_point = {"fast": 0.004, "normal": 0.009, "precise": 0.025}[name]

    def uncorrected(self, on: bool) -> None:
        """Have it send what it measures without its own calibration, or with it again."""
        if on == self.raw:
            return
        if on:
            if self.own:
                self.shell.ask("cal off")
            got = self.shell.try_ask("edelay")
            try:
                self.delay = float(got[0]) if got else 0.0
            except ValueError:
                self.delay = 0.0
            if self.delay:
                self.shell.ask("edelay 0")
        else:
            if self.own:
                self.shell.ask("cal on")
            if self.delay:
                self.shell.ask(f"edelay {self.delay:.3f}")
                self.delay = 0.0
        self.raw = on

    def scan(self, start: int, stop: int, points: int) -> tuple[list[float], list[complex], list[complex]]:
        idle = max(4.0, points * self.per_point * 6)
        if self.masks:
            # The upper bits ask the newer firmware for uncorrected values too; the older one passes them by.
            got = self.shell.ask(f"scan {start} {stop} {points} {63 if self.raw else 7}", idle)
            self._refused(got)
            if got:
                return self._rows(got, points)
            self.masks = False                        # firmware before the mask: sweep first, then read the arrays
        self._refused(self.shell.ask(f"scan {start} {stop} {points}", idle))
        try:
            freqs = [float(x.split()[0]) for x in self.shell.ask("frequencies")]
            s = [[complex(*map(number, x.split()[:2])) for x in self.shell.ask(f"data {k}")] for k in (0, 1)]
        except (ValueError, TypeError, IndexError):
            raise PortError("The analyzer's answer was garbled.") from None
        if not len(freqs) == len(s[0]) == len(s[1]) == points:
            raise PortError("The analyzer sent fewer points than asked for.")
        return freqs, s[0], s[1]

    def _refused(self, got: list[str]) -> None:
        if not got or not re.match(r"[a-zA-Z]", got[0]):
            return
        m = re.search(r"exceeds range\s*(\d+)", got[0])
        if m:
            self.most = max(11, int(m[1]))
            raise Fewer(self.most)
        if "invalid" in got[0]:
            raise PortError("The analyzer does not go to that frequency.")
        if got[0].startswith("usage") or got[0].endswith("?"):
            raise Unknown("This analyzer's firmware is too old to sweep on command. Update it first.")
        raise PortError("The analyzer's answer was garbled.")

    @staticmethod
    def _rows(got: list[str], points: int) -> tuple[list[float], list[complex], list[complex]]:
        freqs, s11, s21 = [], [], []
        try:
            for x in got:
                f, a, b, c, d = map(number, x.split())
                freqs.append(f)
                s11.append(complex(a, b))
                s21.append(complex(c, d))
        except ValueError:
            raise PortError("The analyzer's answer was garbled.") from None
        if len(freqs) != points:
            raise PortError("The analyzer sent fewer points than asked for.")
        return freqs, s11, s21

    # Its own calibration ------------------------------------------------------------------------

    def own_begin(self, start: int, stop: int) -> None:
        self.shell.ask(f"sweep {start} {stop} {self.most}")
        self.shell.ask("cal reset")

    def own_step(self, step: str) -> None:
        name = {"thru": "thru", "isolation": "isoln"}.get(step, step)
        self.shell.ask(f"cal {name}", max(8.0, self.most * 0.12))

    def own_done(self, slot: int) -> None:
        self.shell.ask("cal done")
        self.shell.ask(f"save {slot}")
        self.own, self.raw = True, False
        self._sweep_was = " ".join(self.shell.try_ask("sweep"))   # its screen goes on with the range it is now calibrated for

    def finish(self) -> None:
        """Leave it as it was, with its own screen running."""
        self.shell.quit = threading.Event()
        self.uncorrected(False)
        m = re.match(r"bandwidth (\d+) ", self._bandwidth_was)
        if m:
            self.shell.ask(f"bandwidth {int(m[1])}")
        m = re.match(r"(\d{1,10}) (\d{1,10}) (\d{1,5})$", self._sweep_was)
        if m:
            self.shell.ask("sweep " + m[0])
        self.shell.ask("resume")

    def battery(self) -> float | None:
        return self.shell.battery()


class Fewer(RuntimeError):
    """It takes fewer points in one scan than was thought: ask again with this many."""

    def __init__(self, most: int) -> None:
        super().__init__(f"{most} points at most")
        self.most = most


class V2:
    """NanoVNA V2 (S-A-A-2), V2 Plus4 and LiteVNA: registers, and a FIFO of 32 byte records."""

    kind = "vna"
    low, own, raw = 50_000, False, True

    def __init__(self, port: Port, quit: threading.Event | None = None, serial: str = "") -> None:
        self.port, self.quit, self.serial = port, quit or threading.Event(), serial
        self.model, self.version, self.high, self.most = "NanoVNA V2", "", 3_000_000_000, 1024
        self.breaks: list[float] = [140_000_000.0]      # one generator below, another above (NanoVNA2-firmware, FREQUENCY_CHANGE_OVER)
        self.per_point, self.source, self.limit = 0.012, -10.0, 10.0
        self.each, self.lite, self.skip = 1, False, 0

    def _get(self, count: int, wait: float = 1.0) -> bytes:
        got, last = b"", time.monotonic()
        while len(got) < count:
            part = self.port.read(0.1, count - len(got))
            now = time.monotonic()
            if part:
                got += part
                last = now
            elif now - last > wait:
                raise PortError("The analyzer stopped answering. Unplug it, plug it in again and wait for its screen.")
            if self.quit.is_set():
                raise Stopped()
        return got

    def present(self) -> bool:
        """Eight NOPs end any command cut short, then INDICATE is always answered with '2'."""
        for _ in range(3):
            self.port.drain(0.05, 1.0)
            self.port.write(bytes(8) + b"\x0d")
            try:
                if self._get(1, 0.6) == b"2":
                    return True
            except PortError as err:
                if err.gone:
                    raise
        return False

    def _byte(self, address: int) -> int:
        self.port.write(bytes([0x10, address]))
        return self._get(1)[0]

    def meet(self) -> None:
        variant, board, major, minor = (self._byte(a) for a in (0xF0, 0xF2, 0xF3, 0xF4))
        if major == 0xFF:
            raise Unknown("The analyzer is in its bootloader, waiting for firmware. Turn it off and on again.")
        if variant != 2:
            raise Unknown("Something answers there, but it is not an analyzer this tool knows.")
        self.version = f"{major}.{minor}"
        self.lite = (board, major) == (2, 2)            # NanoVNA-Saver, LiteVNA64.py: hardware 2.2 with firmware 2.2
        if self.lite:
            self.model, self.high = "LiteVNA", 6_300_000_000
        elif board >= 4:
            self.model, self.high = "NanoVNA V2 Plus4", 4_400_000_000
        self.skip = 1 if (major, minor) <= (1, 1) and not self.lite else 0    # the first S21 of a sweep is wrong there (NanoVNA-Saver)

    def speed(self, name: str) -> None:
        self.each = {"fast": 1, "normal": 2, "precise": 5}[name]

    def uncorrected(self, on: bool) -> None:
        """It never sends anything else."""

    def scan(self, start: int, stop: int, points: int) -> tuple[list[float], list[complex], list[complex]]:
        step = max(1, round((stop - start) / (points - 1)))
        lead = self.skip if start - step >= self.low else 0
        total = points + lead
        self.port.write(bytes(8))
        self.port.write(struct.pack("<BBQ", 0x23, 0x00, start - step * lead) + struct.pack("<BBQ", 0x23, 0x10, step)
                        + struct.pack("<BBH", 0x21, 0x20, total) + struct.pack("<BBH", 0x21, 0x22, self.each) + struct.pack("<BBB", 0x20, 0x30, 0))
        # The FIFO holds 128 values and drops what does not fit, and the sweep never stops. So values are taken until
        # every frequency has been seen, wherever the sweep happened to be.
        a, b, seen = [0j] * total, [0j] * total, [0] * total
        left, budget, checked = total, total * self.each * 4 + 512, None
        while left:
            count = min(255, max(8, left * self.each))
            self.port.write(bytes([0x18, 0x30, count]))
            data = self._get(count * 32, max(2.0, self.per_point * self.each * 40))
            for at in range(0, len(data), 32):
                rec = data[at:at + 32]
                fr, fi, rr, ri, tr, ti, index = struct.unpack_from("<iiiiiiH", rec)
                if checked is None:
                    checked = rec[31] == checksum(rec)   # newer firmware puts a checksum in the last reserved byte
                if checked and rec[31] != checksum(rec):
                    continue
                fwd = complex(fr, fi)
                if index >= total or not fwd or seen[index] >= self.each:
                    continue
                a[index] += complex(rr, ri) / fwd
                b[index] += complex(tr, ti) / fwd
                seen[index] += 1
                if seen[index] == self.each:
                    left -= 1
            budget -= count
            if budget < 0:
                raise PortError("The analyzer keeps leaving out points. Unplug it and plug it in again.")
        n = [max(1, k) for k in seen]
        return ([float(start + i * step) for i in range(points)], [a[i] / n[i] for i in range(lead, total)], [b[i] / n[i] for i in range(lead, total)])

    def finish(self) -> None:
        self.port.write(bytes(8) + bytes([0x20, 0x26, 2]))      # 2 gives it its own screen back (main2.cpp, exitUSBDataMode)

    def battery(self) -> float | None:
        if not self.lite:
            return None
        self.port.drain(0.02, 0.2)
        self.port.write(bytes([0x11, 0x5C]))                    # LiteVNA only (NanoVNA-Saver, LiteVNA64.py)
        v = struct.unpack("<H", self._get(2))[0] / 1000
        return v if 2 < v < 6 else None


def checksum(record: bytes) -> int:
    """The last byte of a V2 record (NanoVNA2-firmware, cmdReadFIFO)."""
    c = 0b01000110
    for b in record[:31]:
        c = ((c ^ ((c << 1) | 1)) ^ b) & 0xFF
    return c


class TinySa:
    """The tinySA and the tinySA Ultra: a spectrum analyzer with a signal generator."""

    kind = "sa"

    def __init__(self, shell: Shell, said: str, serial: str = "") -> None:
        self.shell, self.serial = shell, serial
        low = said.lower()
        self.ultra = "tinysa4" in low or "ultra" in low
        m = re.search(r"hw version:\s*v?(\d+)\.(\d+)\.(\d+)", low)
        hw = tuple(map(int, m.groups())) if m else (0, 0, 0)
        m = re.search(r"tinysa4?_?v?(\d+\.\d+[\w-]*)", low)
        self.version = m[1][:24] if m else ""
        self.low = 100_000
        if self.ultra:
            top = 7_300_000_000 if hw >= (0, 5, 3) else 6_000_000_000
            self.model = "tinySA Ultra+ ZS-407" if hw >= (0, 5, 3) else "tinySA Ultra+ ZS-406" if hw >= (0, 4, 6) else "tinySA Ultra"
            self.plain = 900_000_000 if hw >= (0, 4, 6) else 800_000_000       # above this it needs its Ultra mode
            self.high, self.most, self.limit = top, 450, 6.0
            self.gen = {"ranges": [{"name": "", "lo": 100_000, "hi": self.plain, "least": -115, "most": -19}]}
        else:
            self.model, self.high, self.most, self.plain, self.limit = "tinySA", 960_000_000, 290, 960_000_000, 10.0
            self.gen = {"ranges": [{"name": "LOW", "lo": 100_000, "hi": 350_000_000, "least": -76, "most": -6},
                                   {"name": "HIGH", "lo": 240_000_000, "hi": 960_000_000, "least": -38, "most": 9}]}
        self.input = ""
        self.chosen: tuple = ()
        self.wide = False
        self.sending = False
        self.rbws = [0.2, 1, 3, 10, 30, 100, 300, 600, 850] if self.ultra else [3, 10, 30, 100, 300, 600]

    def plug(self, start: float, stop: float) -> str:
        """Which plug a range belongs to. The small tinySA has two, for low and high frequencies."""
        if self.ultra:
            return "RF"
        if stop <= 350_000_000:
            return "LOW"
        if start >= 240_000_000:
            return "HIGH"
        raise PortError("This tinySA has two inputs: LOW up to 350 MHz and HIGH from 240 MHz. Choose a range that stays on one of them.")

    def ready(self, start: int, stop: int, rbw: float | None, attenuate: int | None) -> None:
        """Set up for a range. rbw in kHz, None for automatic."""
        want = self.plug(start, stop)
        if want != self.input or self.sending:
            self.quiet()
            self.shell.ask("mode low input" if want != "HIGH" else "mode high input")
            self.input, self.chosen = want, ()
        if self.ultra and stop > self.plain and not self.wide:
            if self.shell.try_ask("ultra on") or "ultra" not in self.shell.knows:
                raise PortError("Above 800 MHz this tinySA needs its Ultra mode. Turn it on there: Config, More, Enable Ultra, code 4321.")
            self.wide = True
        if self.chosen != (rbw, attenuate):
            self.shell.ask(f"rbw {'auto' if rbw is None else f'{rbw:g}'}")
            self.shell.ask(f"attenuate {'auto' if attenuate is None else int(attenuate)}")
            self.chosen = (rbw, attenuate)

    def scan(self, start: int, stop: int, points: int) -> tuple[list[float], list[float]]:
        got = self.shell.ask(f"scan {start} {stop} {points} 3", 21.0)     # it gives up by itself after 20 s
        if got and re.match(r"[a-zA-Z]", got[0]):
            m = re.search(r"exceeds range\s*(\d+)", got[0])
            if m:
                self.most = max(51, int(m[1]))
                raise Fewer(self.most)
            raise PortError("The tinySA does not go to that frequency." if "invalid" in got[0] else "The tinySA's answer was garbled.")
        freqs, level = [], []
        try:
            for x in got:
                p = x.split()
                freqs.append(number(p[0]))
                level.append(max(-200.0, min(60.0, number(p[1]))))
        except (ValueError, IndexError):
            raise PortError("The tinySA's answer was garbled.") from None
        if len(freqs) != points:
            raise PortError("The tinySA sent fewer points than asked for.")
        return freqs, level

    # Its signal generator ------------------------------------------------------------------------

    def room(self, f: float, level: float) -> dict:
        """The output a frequency belongs to, or a refusal in words."""
        for r in self.gen["ranges"]:
            if r["lo"] <= f <= r["hi"]:
                if not r["least"] <= level <= r["most"]:
                    raise PortError(f"At {rf.hertz(f)} it makes {r['least']} to {r['most']} dBm.")
                return r
        raise PortError(f"This tinySA makes signals from {rf.hertz(self.gen['ranges'][0]['lo'])} to {rf.hertz(self.gen['ranges'][-1]['hi'])}.")

    def send(self, f: int, level: float, modulation: str = "off") -> str:
        """Put a signal out. Returns the name of the plug it comes from."""
        r = self.room(f, level)
        self.input = ""
        self.sending = True                               # from here on it may be sending, whatever fails
        self.shell.ask("output off")
        self.shell.ask(f"mode {'high' if r['name'] == 'HIGH' else 'low'} output")
        self.shell.ask("output off")
        self.shell.ask(f"sweep cw {int(f)}")
        self.shell.ask(f"level {level:g}")
        self.shell.ask(f"modulation {({'off': 'off', 'am': 'am', 'fm': 'fm' if self.ultra else 'nfm'})[modulation]}")
        self.shell.ask("output on")
        return r["name"] or "RF"

    def quiet(self) -> None:
        if self.sending:
            self.shell.ask("output off")
            self.shell.ask("mode low input")
            self.sending, self.input = False, "RF" if self.ultra else "LOW"

    def finish(self) -> None:
        self.shell.quit = threading.Event()
        self.quiet()
        self.shell.ask("rbw auto")
        self.shell.ask("attenuate auto")
        self.shell.ask("resume")

    def battery(self) -> float | None:
        return self.shell.battery()
