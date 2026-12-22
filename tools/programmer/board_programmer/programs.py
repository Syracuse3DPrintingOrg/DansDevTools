"""The flashing station's programs: finding them, running them, and saying their failures in words.

DDT puts them on every device (ddtlib/station.py). This tool runs those and carries none of its own.
"""

from __future__ import annotations

import os
import re
import select
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

PATHS = ("/usr/local/bin", "/usr/bin", "/usr/sbin", "/bin", "/sbin")
PROGRAMS = {
    "esptool": "ESP32 and ESP8266 boards",
    "espefuse": "an ESP32's security settings (it comes with esptool)",
    "avrdude": "Arduino Uno, Nano and Mega, and other AVR chips",
    "picotool": "Raspberry Pi Pico boards (RP2040 and RP2350)",
    "dfu-util": "STM32 boards in their USB bootloader",
    "openocd": "chips on a debug probe: ST-Link, J-Link, CMSIS-DAP",
    "stm32flash": "STM32 boards on a USB serial adapter",
    "flashrom": "flash chips in a CH341A programmer",
}
SLOWER = "Try again at a slower speed, with a shorter cable, straight into the device instead of through a hub."
BOOT = "Hold BOOT on the board, tap RESET (or EN), let go of BOOT, then try again."


class Failed(Exception):
    """A step that did not work: what happened, and what to do about it."""

    def __init__(self, says: str, *fixes: str, slower: bool = False) -> None:
        super().__init__(says)
        self.says, self.fixes, self.slower = says, [f for f in fixes if f], slower


class Stopped(Exception):
    """A person stopped it."""


def find(name: str, folder: str = "") -> str:
    """Where a program is. A folder, for tests and the demo, is looked in instead of the system's."""
    return shutil.which(name, path=folder or os.pathsep.join(PATHS)) or "" if name in PROGRAMS else ""


def present(folder: str = "") -> list[dict]:
    return [{"name": n, "for": what, "here": bool(find(n, folder))} for n, what in PROGRAMS.items()]


def need(name: str, folder: str = "") -> str:
    path = find(name, folder)
    if not path:
        raise Failed(f"{name} is not on this device. It is what works with {PROGRAMS[name]}.",
                     "Run Set Up for this device in the DDT console. It installs the flashing station, which has it.")
    return path


def run(argv: list[str], line, cancel: threading.Event, timeout: float, cwd: Path | None = None, more: dict | None = None) -> tuple[int, str]:
    """Run a program, giving each line it prints to line() as it comes. Returns (its exit code, everything it said).

    A stop or a timeout asks it to end first, so it can let go of the port.
    """
    env = {"PATH": os.pathsep.join(PATHS), "LC_ALL": "C.UTF-8", "HOME": str(cwd or "/tmp"), "COLUMNS": "160", "TERM": "dumb", "PYTHONUNBUFFERED": "1", **(more or {})}
    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=cwd, start_new_session=True)
    said, part, end = [], b"", time.monotonic() + timeout
    late = False
    fd = p.stdout.fileno()
    os.set_blocking(fd, False)
    try:
        while True:
            if cancel.is_set() or time.monotonic() > end:
                late = not cancel.is_set()
                break
            ready, _, _ = select.select([fd], [], [], 0.2)
            if not ready:
                if p.poll() is not None:
                    break
                continue
            raw = os.read(fd, 8192)
            if not raw:
                break
            # Progress is redrawn with carriage returns; each redraw is a line of its own here.
            *whole, part = re.split(rb"[\r\n]", part + raw)
            for w in whole:
                text = _plain(w)
                if text:
                    said.append(text)
                    del said[:-3000]
                    line(text)
            if len(part) > 4000 or part and b"#" in part[-2:]:   # avrdude draws its bar a mark at a time, on one line
                line(_plain(part))
        if cancel.is_set() or late:
            _end(p)
        p.wait(10)
    finally:
        if p.poll() is None:
            _end(p)
        p.stdout.close()
    if part:
        said.append(_plain(part))
    if cancel.is_set():
        raise Stopped
    if late:
        raise Failed("It took far too long, so it was stopped.", "Unplug the board, plug it in again and try once more.", SLOWER, slower=True)
    return p.returncode, "\n".join(said)


def _end(p: subprocess.Popen) -> None:
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(p.pid, sig)
            p.wait(3)
            return
        except subprocess.TimeoutExpired:
            continue
        except ProcessLookupError:
            return


def _plain(raw: bytes) -> str:
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", raw.decode("utf-8", "replace")).rstrip()[:600]


# What went wrong, in words. The first pattern that is there wins; {0} is what it caught.
ESP = [
    (r"This chip is ([\w-]+), not ([\w-]+)", "This board is an {0}, and the firmware is for the {1}.", ["Choose firmware for the {0}."], False),
    (r"(?:is|was) not an? (ESP[\w-]+) image|image is for (ESP[\w-]+)", "The firmware is for another chip.", ["Choose firmware for the chip on this board."], False),
    (r"written flash region is empty", "The board took the data but its flash is still empty.",
     ["The flash chip may be protected or worn out.", "Check that the board gets enough power: use a short cable, straight into the device."], True),
    (r"MD5 of file does not match", "What is on the board is not what was sent.", [SLOWER, "If it happens again at the slowest speed, the board's flash chip is failing."], True),
    (r"will not fit in (\d+) bytes of flash|larger than the available flash", "The firmware is bigger than this board's flash.", ["Choose a smaller build, or a board with more flash."], False),
    (r"flash encryption|FLASH_CRYPT|Secure Download Mode", "This board is locked by its maker: its flash is encrypted or it only takes signed firmware.",
     ["It cannot be reprogrammed over USB."], False),
    (r"Secure Boot detected|secure boot", "This board only starts firmware signed with its maker's key.", ["It cannot be given other firmware."], False),
    (r"Wrong boot mode detected|No serial data received|Failed to connect", "The board did not go into its bootloader.",
     [BOOT, "Check that it is an Espressif board: an Arduino or another chip does not answer to this.", "Unplug anything wired to the board, mainly on GPIO 0, 2, 12 and 15."], False),
    (r"serial TX path seems to be down", "The board hears nothing from this device, though it answers.", ["Check the wire to the board's RX pin.", "Unplug anything else that is wired to RX and TX."], False),
    (r"port is busy|exclusively lock|Resource temporarily unavailable", "Another program opened this board's port.", ["Stop it there, then try again."], False),
    (r"device disconnected|No such file or directory|Input/output error|device reports readiness to read|could not open port|write failed",
     "The board went away part way through.", ["Check the cable and plug: try another cable, and a port on the device itself.", "A board that resets when Wi-Fi starts needs more power than this port gives."], False),
    (r"Invalid head of packet|noise or corruption|content transfer stopped|chip stopped responding|Timed out|Corrupt data|Digest mismatch|Response doesn't match|result was",
     "The link to the board dropped data.", [SLOWER], True),
]
AVR = [
    (r"programmer is not responding|not in sync|unable to open programmer|protocol error|ser_recv|timeout", "The board's bootloader did not answer.",
     ["Tap RESET on the board and try again.", "Unplug anything on pins 0 and 1 (RX and TX).", "An older Nano has a slower bootloader: choose Nano, Old Bootloader."], False),
    (r"[Ee]xpected signature|Double check chip", "The chip on this board is not the one the firmware is for.", ["Choose firmware for the chip that is there."], False),
    (r"target doesn't answer|initialization failed|rc=-1", "The programmer is there, but the chip did not answer.",
     ["Check the six wires, and that the chip has power.", "A new chip runs slowly: some programmers need their slow jumper fitted."], False),
    (r"verification error|mismatch", "What is on the chip is not what was sent.", ["Try again. If it happens again, the chip's flash is worn out or its power is weak."], False),
    (r"permission denied|Operation not permitted", "This tool is not allowed to use the programmer.", ["Run Set Up for this device in the DDT console."], False),
]
STM = [
    (r"unable to connect to the target|init mode failed|Error connecting DP|cannot read IDR|target not examined", "The probe is there, but the chip did not answer.",
     ["Check SWDIO, SWCLK and ground, and that the board has its own power.", "Hold RESET on the board, tap Try Again, and let go."], False),
    (r"open failed|LIBUSB_ERROR|no device found|unable to open", "The probe could not be opened.", ["Unplug it, plug it in again and try once more."], False),
    (r"protected|RDP|readout|locked", "The chip is read protected, so it cannot be read. Its maker locked it.", ["It can only be used again by erasing it completely."], False),
    (r"verify failed|\*\* Verify Failed|contents differ", "What is on the chip is not what was sent.", ["Try again. Check the board's power."], False),
    (r"Failed to init device|no response|timeout", "The board's bootloader did not answer.", ["Set BOOT0 to high (or hold BOOT0), tap RESET, and try again.", "Check that TX and RX are the right way round."], False),
    (r"No DFU capable|Cannot open DFU|Lost device|LIBUSB", "The board went away.", ["Hold BOOT0, tap RESET, and it shows up again."], False),
]
PICO = [
    (r"No accessible|Unable to access|not in BOOTSEL|unable to connect", "The Pico is not in BOOTSEL mode.", ["Unplug it, hold BOOTSEL, plug it in, then let go of the button."], False),
    (r"too big to fit", "The firmware is bigger than this board's flash.", ["Choose a smaller build, or a board with more flash."], False),
    (r"family|incompatible|cannot be loaded", "The firmware is for the other Pico: RP2040 and RP2350 files are not the same.", ["Choose the file for the chip on this board."], False),
    (r"[Vv]erif\w+.*fail|does not match|contents? (?:differ|mismatch)", "What is on the board is not what was sent.", ["Try again with another cable."], False),
]
SPI = [
    (r"No EEPROM/flash device found", "No flash chip was found in the programmer.", ["Check which way round the chip is: pin 1 has a dot.", "On a board, the clip may not be touching every leg."], False),
    (r"Multiple flash chip definitions", "The chip answers to more than one name, so it was left alone.", ["This tool does not guess which it is."], False),
    (r"VERIFY FAILED|FAILED", "What is on the chip is not what was sent.", ["Clean the contacts and try again."], False),
    (r"Couldn't open|LIBUSB|No programmer", "The programmer could not be opened.", ["Unplug it, plug it in again and try once more."], False),
]
WORDS = {"esptool": ESP, "espefuse": ESP, "avrdude": AVR, "openocd": STM, "dfu-util": STM, "stm32flash": STM, "picotool": PICO, "flashrom": SPI}


def failed(program: str, said: str) -> Failed:
    """The reason a program gave, as a sentence and what to do. Its last words count for more than its first."""
    tail = "\n".join(said.splitlines()[-25:])
    # esptool ends with the reason; warnings before it can use the same words.
    m = re.search(r"A fatal error occurred: (.*)", tail, re.S)
    for text in ([m.group(1)] if m else []) + [tail]:
        for pattern, says, fixes, slower in WORDS[program]:
            hit = re.search(pattern, text, re.I)
            if hit:
                got = [g or "" for g in hit.groups()] + ["", ""]
                return Failed(says.format(*got), *(f.format(*got) for f in fixes), slower=slower)
    return Failed(f"{program} stopped before it was done.", "Try again. Show Details has everything it said.", slower=program == "esptool")
