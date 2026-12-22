"""The pins of a Raspberry Pi, as the user the tool runs as can reach them (groups gpio, i2c and spi, no root).

Three ways in, each for what it does well:

- `pinctrl`, Raspberry Pi OS's own program, says what every pin is doing now: input, output or a special
  function, its pull and its level. The same facts in /sys/kernel/debug need root.
- The kernel's GPIO character device (libgpiod) says who holds a pin, and is the only way this tool changes one.
  A pin the kernel or another program holds is refused there.
- The level register, mapped read-only from /dev/gpiomem, gives every level at once in under a microsecond,
  whatever the pin is doing and without holding it.
"""

from __future__ import annotations

import glob
import json
import mmap
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CONSUMER = "ddt-header"
EVENT = struct.Struct("<QIIII24x")   # struct gpio_v2_line_event: time, 1 rising 2 falling, line, counts
BUFFER = 1024                        # the most edges the kernel keeps for a request
# By pin controller: the file to map, how much of it, and where the levels of GPIO 0 to 31 are.
REGISTERS = {"pinctrl-bcm2835": ("/dev/gpiomem", 4096, 0x34), "pinctrl-bcm2711": ("/dev/gpiomem", 4096, 0x34),
             "pinctrl-rp1": ("/dev/gpiomem0", 0x30000, 0x10008)}
LINE = re.compile(r"^\s*(\d+):\s+(\S+)\s+(.*?)\|\s*(\S+)\s*//\s*(.*)$")
PULLS = {"pu": "up", "pd": "down", "pn": "none"}


class BoardError(RuntimeError):
    """What went wrong, as a sentence for the screen."""


def sentence(err: OSError, what: str) -> BoardError:
    if err.errno == 16:
        return BoardError(f"{what} is in use by another program on this device.")
    if err.errno in (1, 13):
        return BoardError(f"This tool is not allowed to use {what}. Its user needs the gpio group.")
    return BoardError(f"{what} could not be set up. Try again, and restart the tool if it goes on.")


class Edges:
    """Pins held as inputs, with the kernel's time for every change."""

    def __init__(self, request, gpios: list[int], settings) -> None:
        self.request, self.gpios, self.settings = request, gpios, settings

    def raw(self, timeout: float) -> bytes:
        """What the kernel has kept, unparsed: reading it quickly is what keeps edges from being lost."""
        if not self.request.wait_edge_events(timeout):
            return b""
        return os.read(self.request.fd, EVENT.size * BUFFER)

    def level(self, gpio: int) -> int:
        return int(self.request.get_value(gpio).value)

    def pull(self, gpio: int, pull: str) -> None:
        self.request.reconfigure_lines({g: self.settings(pull if g == gpio else "", True) for g in self.gpios})

    def close(self) -> None:
        try:
            self.request.release()
        except Exception:   # noqa: BLE001 - released already
            pass


class Output:
    """A pin held as an output."""

    def __init__(self, request, gpio: int, settings, value) -> None:
        self.request, self.gpio, self.settings, self.value = request, gpio, settings, value

    def set(self, level: int) -> None:
        self.request.set_value(self.gpio, self.value(level))

    def close(self) -> None:
        """Back to an input first: this kernel leaves a pin driven when its holder just lets go."""
        try:
            self.request.reconfigure_lines({self.gpio: self.settings("", False)})
        finally:
            self.request.release()


def parse_pinctrl(text: str) -> dict[int, dict]:
    pins = {}
    for line in text.splitlines():
        m = LINE.match(line)
        if not m:
            continue
        mode, flags, what = m[2], m[3].split(), m[5].split("=")[-1].strip()
        function = {"ip": "input", "op": "output", "no": "none"}.get(mode, what)
        pins[int(m[1])] = {"function": function, "alt": mode if re.match(r"a\d$", mode) else "",
                           "pull": next((PULLS[f] for f in flags if f in PULLS), ""),
                           "level": {"hi": 1, "lo": 0}.get(m[4])}
    return pins


class Hardware:
    demo = False

    def __init__(self) -> None:
        self.chip, self.label, self.why = "", "", ""
        self._functions: dict[int, list[str]] | None = None
        self._map = None
        self._offset = 0
        try:
            import gpiod
            self.gpiod = gpiod
        except ImportError:
            self.gpiod = None
            self.why = "The library this tool reads pins with is not installed. Install the tool again."
            return
        for path in sorted(glob.glob("/dev/gpiochip*")):
            if os.path.islink(path):
                continue
            try:
                with gpiod.Chip(path) as chip:
                    info = chip.get_info()
                    if info.label.startswith("pinctrl-") and info.num_lines >= 28:
                        self.chip, self.label = path, info.label
                        break
            except OSError as err:
                if err.errno == 13:
                    self.why = "This tool is not allowed to open the pins. Its user needs the gpio group."
        if not self.chip:
            self.why = self.why or "This device has no 40-pin header that this tool knows. It is made for a Raspberry Pi."
            return
        path, size, self._offset = REGISTERS.get(self.label, ("", 0, 0))
        if path:
            try:
                fd = os.open(path, os.O_RDONLY | os.O_SYNC)
                try:
                    self._map = memoryview(mmap.mmap(fd, size, mmap.MAP_SHARED, mmap.PROT_READ)).cast("I")
                finally:
                    os.close(fd)
            except OSError:
                self._map = None   # levels then come from pinctrl, a few times a second

    # What is there --------------------------------------------------------------------

    def info(self) -> dict:
        try:
            model = Path("/proc/device-tree/model").read_text().strip("\0 \n")
        except OSError:
            model = ""
        try:
            console = bool(re.search(r"console=(ttyS0|ttyAMA0|serial0)", Path("/proc/cmdline").read_text()))
        except OSError:
            console = False
        return {"model": model, "ok": bool(self.chip), "why": self.why, "console": console,
                "sees_functions": shutil.which("pinctrl") is not None, "fast": self._map is not None}

    def _pinctrl(self, *args: str) -> str:
        program = shutil.which("pinctrl")
        if not program:
            return ""
        try:
            done = subprocess.run([program, *args], capture_output=True, text=True, timeout=5)
        except (subprocess.TimeoutExpired, OSError):
            return ""
        return done.stdout if done.returncode == 0 else ""

    def functions(self) -> dict[int, list[str]]:
        """The special functions each pin can have, by the kernel's names."""
        if self._functions is None:
            out = {}
            for line in self._pinctrl("funcs", "0-27").splitlines():
                parts = [p.strip() for p in line.split(",")]
                if len(parts) > 2 and parts[0].isdigit():
                    out[int(parts[0])] = [p for p in parts[2:] if p and p != "-"]
            self._functions = out
        return self._functions

    def read(self) -> dict[int, dict]:
        """GPIO 0 to 27: function, pull, level, and who holds each."""
        if not self.chip:
            return {}
        pins = parse_pinctrl(self._pinctrl("get", "0-27"))
        levels = self.levels()
        try:
            with self.gpiod.Chip(self.chip) as chip:
                for n in range(28):
                    info = chip.get_line_info(n)
                    pin = pins.get(n)
                    if pin is None:
                        # Without pinctrl only the direction is known, not whether a special function has the pin.
                        out = info.direction == self.gpiod.line.Direction.OUTPUT
                        pull = {"PULL_UP": "up", "PULL_DOWN": "down", "DISABLED": "none"}.get(info.bias.name, "")
                        pin = pins[n] = {"function": "output" if out else "input", "alt": "", "pull": pull, "level": None}
                    if levels is not None and pin["level"] is None:
                        pin["level"] = levels >> n & 1
                    # A pin a bus driver of the kernel has is in use without a name.
                    pin["consumer"] = (info.consumer or "kernel") if info.used else ""
        except OSError as err:
            raise sentence(err, "The header") from None
        return pins

    def levels(self) -> int | None:
        """Every level as one number, bit n for GPIO n. None when the register cannot be read."""
        return self._map[self._offset // 4] & 0x0FFFFFFF if self._map is not None else None

    # Holding a pin ----------------------------------------------------------------------

    def _settings(self, pull: str, edges: bool, output: int | None = None):
        line = self.gpiod.line
        bias = {"up": line.Bias.PULL_UP, "down": line.Bias.PULL_DOWN, "none": line.Bias.DISABLED}.get(pull, line.Bias.AS_IS)
        if output is not None:
            return self.gpiod.LineSettings(direction=line.Direction.OUTPUT, bias=bias, output_value=line.Value(output))
        return self.gpiod.LineSettings(direction=line.Direction.INPUT, bias=bias,
                                       edge_detection=line.Edge.BOTH if edges else line.Edge.NONE,
                                       event_clock=line.Clock.MONOTONIC)

    def _request(self, config: dict, what: str, **kw):
        if not self.chip:
            raise BoardError(self.why)
        try:
            return self.gpiod.request_lines(self.chip, consumer=CONSUMER, config=config, **kw)
        except OSError as err:
            raise sentence(err, what) from None

    def set_input(self, gpio: int, pull: str = "") -> None:
        """An input with this pull. The kernel keeps both after the pin is let go."""
        self._request({gpio: self._settings(pull, False)}, f"GPIO {gpio}").release()

    def drive(self, gpio: int, level: int) -> Output:
        return Output(self._request({gpio: self._settings("", False, level)}, f"GPIO {gpio}"), gpio,
                      lambda pull, edges: self._settings(pull, edges), self.gpiod.line.Value)

    def edges(self, gpios: list[int]) -> Edges:
        request = self._request({g: self._settings("", True) for g in gpios},
                                " or ".join(f"GPIO {g}" for g in gpios), event_buffer_size=BUFFER)
        return Edges(request, gpios, self._settings)

    def put_back(self, gpio: int, alt: str, pull: str) -> None:
        """Give a pin the special function it had when the tool first saw it."""
        flag = {"up": "pu", "down": "pd", "none": "pn"}.get(pull)
        if re.fullmatch(r"a\d", alt):
            self._pinctrl("set", str(gpio), alt, *([flag] if flag else []))

    # Programs that keep time in a process of their own (rt.py) -----------------------------

    def burst(self, spec: dict, stop=None, force=None) -> dict:
        """Every level, millions of times a second, for a moment. stop and force are events: give up, or go without the
        trigger."""
        if self._map is None:
            raise BoardError("Fast Burst is not possible on this board. Take the capture with kernel edges.")
        end = time.monotonic() + spec.get("wait", 0) + 10
        with tempfile.TemporaryFile("w+") as out:
            proc = subprocess.Popen(self.helper("sample", spec), stdout=out, stderr=subprocess.DEVNULL)
            told = False
            while proc.poll() is None and time.monotonic() < end:
                if stop is not None and stop.is_set():
                    break
                if force is not None and force.is_set() and not told:
                    proc.send_signal(signal.SIGUSR1)
                    told = True
                time.sleep(0.02)
            if proc.poll() is None:
                proc.kill()
                proc.wait()
                return {"triggered": False}
            out.seek(0)
            try:
                return json.loads(out.read())
            except ValueError:
                raise BoardError("The fast burst did not finish. The device may be very busy. Try again.") from None

    def pulser(self, spec: dict) -> subprocess.Popen:
        """A signal on a pin, until its input is closed."""
        return subprocess.Popen(self.helper("pulse", spec), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True)

    def helper(self, kind: str, spec: dict) -> list[str]:
        path, size, offset = REGISTERS.get(self.label, ("", 0, 0))
        spec = {**spec, "chip": self.chip, "map": [path, size, offset]}
        return [sys.executable, "-m", "header_io.rt", kind, json.dumps(spec)]
