"""How each kind of board is asked, read and written, with the flashing station's programs.

A flow has the same six parts for every kind, so a job is written once (bench.py):

    check()      ask the board what it is. The answer is compared with what the person chose
    know()       the same and more: security, partitions, what runs on it now
    read(to)     the whole flash into a file
    wipe()       erase all of it
    write(...)   put firmware or a backup on it. Returns only when what is there was compared with what was sent
    start()      restart it and listen to what it says

A write counts as done only on evidence: esptool's hash of the flash, avrdude's and OpenOCD's read
back, or this tool's own. A program that ends without an error and without that evidence has failed.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from . import boot, images, improv, known, programs
from .ports import Keeper
from .programs import BOOT, Failed, Stopped, failed, need
from .serialport import Port, PortError

PCT = re.compile(r"(\d{1,3}(?:\.\d+)?)\s?%")


def facts(chip: str = "", **more) -> dict:
    return {"chip": chip, "text": "", "mac": "", "serial": "", "flash": 0, "psram": "", "features": [], "crystal": "", "secure_boot": None, "encrypted": None,
            "firmware": "", "version": "", "project": "", "built": "", "partitions": [], "running": "", "blank": False, "says": "", "at": time.time(), **more}


def size(text: str) -> int:
    m = re.match(r"^(\d+)\s*([KMG]?)i?B?$", text.strip(), re.I)
    return int(m.group(1)) * {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}[m.group(2).upper()] if m else 0


class Flow:
    program = ""
    reads = writes = True
    speeds: tuple[int, ...] = ()

    def __init__(self, bench, job, board: dict, options: dict | None = None) -> None:
        self.bench, self.job, self.board, self.options = bench, job, board, options or {}
        self.speed = int(self.options.get("speed") or 0)
        self.step: dict = {}
        self.keep = Keeper()

    def here(self, wait: float = 12.0, kinds: tuple = ()) -> dict:
        """The board as it is on USB now. It may have come back on another port since it restarted."""
        return self.bench.present(self.board, self.job.cancel, wait, kinds)

    def port(self) -> str:
        now = self.here()
        if not now["ports"]:
            raise Failed("The board has no serial port now.", "Unplug it, plug it in again and try once more.")
        path = now["ports"][min(self.board.get("port", 0), len(now["ports"]) - 1)]
        try:
            self.keep.hold(path)
        except OSError as err:
            who = str(err).partition("port in use by ")[2]
            if who:
                raise Failed(f"{who[:1].upper() + who[1:]} opened this board, so the work on it was stopped.", "Stop it there, then try again.") from None
            raise Failed("The board's port could not be opened.", "Unplug the board, plug it in again and try once more.") from None
        return path

    def go(self, args: list[str], timeout: float, on=None, program: str = "", ok=(0,)) -> str:
        program = program or self.program
        argv = [need(program, self.bench.programs), *args]
        self.job.note("$ " + " ".join([program, *args]))

        locks_itself = program in ("esptool", "espefuse")
        if program == "espefuse":
            self.keep.pause()

        def line(text: str) -> None:
            if locks_itself and text.startswith("esptool v"):   # it opens the port next, and tries again when it is a moment early
                self.keep.pause()
            if not PCT.search(text):
                self.job.note(text)
            (on or self.progress)(text)
        more = {"ESPTOOL_OPEN_PORT_ATTEMPTS": "3", **(self.bench.env or {})}
        try:
            code, said = programs.run(argv, line, self.job.cancel, timeout, self.bench.shelf.folder / "work", more)
        finally:
            if locks_itself:
                self.keep.again()
        if code not in ok:
            raise failed(program, said)
        return said

    def progress(self, text: str) -> None:
        m = PCT.search(text)
        if m:
            self.step["pct"] = min(100.0, float(m.group(1)))

    def check(self) -> dict:
        raise NotImplementedError

    def know(self) -> dict:
        return self.check()

    def read(self, to: Path) -> dict:
        raise Failed("This kind of board cannot be read.")

    def wipe(self) -> None:
        raise Failed("This kind of board cannot be erased from here.")

    def start(self) -> dict | None:
        return None

    def leave(self) -> None:
        """Whatever happened, the board is left running and not in its bootloader."""


# Espressif, through esptool ------------------------------------------------------------------

class Esp(Flow):
    program = "esptool"
    speeds = (460800, 921600, 230400, 115200)

    def __init__(self, *args) -> None:
        super().__init__(*args)
        self.facts = dict(self.board.get("facts") or facts())
        self.speed = self.speed if self.speed in self.speeds else 460800
        self.own_usb = self.board["kind"] == "esp"
        self.asked = self.started = False

    def esptool(self, command: list[str], timeout: float, on=None, stay: bool = True) -> str:
        chip, self.asked = known.esp_arg(self.facts["chip"]) if self.facts["chip"] else "auto", True
        # A board put in its bootloader by hand stays there after a plain reset over its own USB port;
        # the watchdog gets it out. esptool falls back by itself on the chips that have no such way.
        after = "no-reset" if stay and not self.own_usb else "watchdog-reset" if self.own_usb else "hard-reset"
        return self.go(["--chip", chip, "--port", self.port(), "--baud", str(self.speed), "--before", "default-reset", "--after", after, *command], timeout, on)

    def check(self) -> dict:
        said = self.esptool(["flash-id"], 60)
        f = facts(re.search(r"^Connected to (ESP[\w-]+) on ", said, re.M)[1] if re.search(r"^Connected to (ESP[\w-]+) on ", said, re.M) else "")
        if not f["chip"]:
            raise failed("esptool", said)

        def pick(name: str) -> str:
            m = re.search(rf"^{name}:\s+(.+)$", said, re.M)
            return m.group(1).strip() if m else ""
        f.update(text=pick("Chip type"), crystal=pick("Crystal frequency"), mac=(pick("BASE MAC") or pick("MAC")).upper(),
                 flash=size(pick("Detected flash size")), features=[x.strip() for x in pick("Features").split(",") if x.strip()][:12])
        ram = next((x for x in f["features"] if "PSRAM" in x and not x.startswith("No ")), "")
        f["psram"] = (re.search(r"\d+MB", ram) or ["yes"])[0] if ram else ""
        if "in Secure Download Mode" in f["text"]:
            f["encrypted"] = f["secure_boot"] = True
        old = self.facts
        if old.get("mac") and f["mac"] and old["mac"] != f["mac"]:
            raise Failed(f"This is another board than before: it answers as {f['mac']}, not {old['mac']}. It was not changed.", "Identify it, then choose again.")
        self.facts = {**old, **{k: v for k, v in f.items() if v not in ("", None, [], 0)}, "at": time.time()} if old.get("chip") == f["chip"] else f
        return self.facts

    def security(self) -> None:
        """Whether the chip only takes signed or encrypted firmware. The first ESP32 is asked through its fuses."""
        f = self.facts
        if f["chip"] == "ESP8266":
            f["secure_boot"] = f["encrypted"] = False
            return
        if f["chip"] == "ESP32":
            said = self.go(["--chip", "esp32", "--port", self.port(), "--before", "default-reset", "summary", "--format", "json"], 60, program="espefuse")
            try:
                fuses = json.loads(said[said.index("\n{") + 1:said.rindex("}") + 1])
                f["secure_boot"] = bool(fuses["ABS_DONE_0"]["value"] or fuses["ABS_DONE_1"]["value"])
                f["encrypted"] = bin(int(fuses["FLASH_CRYPT_CNT"]["value"])).count("1") % 2 == 1
            except (ValueError, KeyError, TypeError):
                pass   # left unknown, and shown as unknown
            return
        said = self.esptool(["get-security-info"], 60)
        for key, name in (("secure_boot", "Secure Boot"), ("encrypted", "Flash Encryption")):
            m = re.search(rf"^{name}: (Enabled|Disabled)", said, re.M)
            f[key] = m.group(1) == "Enabled" if m else None

    def peek(self, at: int, count: int) -> bytes:
        to = self.bench.shelf.work()
        try:
            self.esptool(["read-flash", hex(at), hex(count), str(to)], 60 + count / self.speed * 15)
            return to.read_bytes()
        except OSError:
            raise Failed("The board was read, but nothing came of it.", "Try again.") from None
        finally:
            to.unlink(missing_ok=True)

    def know(self) -> dict:
        with self.job.step("chip") as self.step:
            self.check()
        with self.job.step("security") as self.step:
            self.security()
        f = self.facts
        with self.job.step("flash") as self.step:
            if f["encrypted"] or f["chip"] == "ESP8266":
                self.step["state"] = "skipped"
            else:
                self.contents()
        return f

    def contents(self) -> None:
        """The partition table and the app the board starts, from its flash."""
        self.facts.update(images.inside(self.peek))

    def read(self, to: Path) -> dict:
        count = self.facts["flash"] or self.check()["flash"]
        if not count:
            raise Failed("The board does not say how big its flash is, so it cannot be backed up.", BOOT)
        said = self.esptool(["read-flash", "0", hex(count), str(to)], 90 + count / min(self.speed, 460800) * 16, on=self.bytes_too)
        # esptool compares the chip's own MD5 of what it sent, and ends with an error when they differ.
        if f"Read {count} bytes from" not in said or to.stat().st_size != count:
            raise Failed("The whole flash did not come across.", programs.SLOWER, slower=True)
        return {"offset": 0, "size": count}

    def bytes_too(self, text: str) -> None:
        self.progress(text)
        if self.step["pct"] is not None:
            count = self.facts["flash"] / 1024 ** 2
            self.step["says"] = f"{count * self.step['pct'] / 100:.1f} of {count:.0f} MB"

    def wipe(self) -> None:
        said = self.esptool(["erase-flash"], 240)
        if "erased successfully" not in said:
            raise failed("esptool", said)

    def write(self, parts: list[tuple[int, Path]], backup: bool = False, args: list[str] | None = None) -> None:
        total = sum(p.stat().st_size for _, p in parts)
        pairs = [x for at, path in parts for x in (hex(at), str(path))]
        done = {"n": 0}

        def on(text: str) -> None:
            if text.startswith("Writing '") or text.startswith("Compressed "):
                done["n"] += text.startswith("Compressed ")
            m = PCT.search(text)
            if m and "Writing at" in text:
                sizes = [p.stat().st_size for _, p in parts]
                before = sum(sizes[:max(0, done["n"] - 1)])
                now = sizes[min(max(0, done["n"] - 1), len(sizes) - 1)]
                self.step["pct"] = round((before + now * float(m.group(1)) / 100) / total * 100, 1)
        said = self.esptool(["write-flash", *(args or []), *pairs], 120 + total / self.speed * 20, on)
        sure = len(re.findall(r"^Hash of data verified\.", said, re.M))
        if sure != len(parts):
            raise Failed(f"The board did not confirm all of it: {sure} of {len(parts)} parts were checked.", programs.SLOWER, slower=True)

    def leave(self) -> None:
        if self.own_usb or not self.asked or self.started:
            return
        try:
            path = self.port()
            self.keep.pause()
            with Port(path, 115200) as port:
                port.restart()
        except (PortError, Failed, Stopped):
            pass

    def start(self) -> dict:
        speed, self.started = 115200, True
        if self.own_usb:
            port = self.open(speed, 12)
        else:
            port = self.open(speed, 4)
            if port and not port.restart():
                self.step["says"] = "Tap RESET on the board"
        return self.listen(port, speed)

    def open(self, speed: int, wait: float) -> Port | None:
        """The board's port, once it is back. Its own USB port goes away while it restarts."""
        end = time.monotonic() + wait
        while True:
            try:
                path = self.port()
                self.keep.pause()
                return Port(path, speed)
            except (PortError, Failed):
                if time.monotonic() > end:
                    return None
                if self.job.cancel.wait(0.3):
                    raise Stopped from None

    def listen(self, port: Port | None, speed: int, most: float = 14.0) -> dict:
        """What the board says as it starts, and whether its firmware takes Wi-Fi over USB (Improv)."""
        raw, begun, heard, asked, reader, wifi = bytearray(), time.monotonic(), 0.0, 0, improv.Reader(), {}
        nudged, slow = False, self.bench.patience
        try:
            while time.monotonic() - begun < most * slow:
                if self.job.cancel.is_set():
                    raise Stopped
                if port is None:
                    port = self.open(speed, 6)
                    if port is None:
                        break
                try:
                    got = port.read(0.2 * slow)
                except PortError:
                    port.close()
                    port = None
                    continue
                now = time.monotonic()
                if got:
                    raw += got
                    del raw[:-60_000]
                    heard = heard or now
                    for kind, data in reader.feed(got):
                        if kind == improv.STATE and data:
                            wifi["state"] = improv.STATES.get(data[0], "ready")
                        elif kind == improv.RESULT and data[:1] == bytes([improv.INFO]):
                            wifi["info"] = improv.strings(data)[1][:4]
                reading = boot.read(bytes(raw))
                if not heard and now - begun > 3 * slow and not nudged:
                    nudged = True
                    self.step["says"] = "Nothing yet. Tap RESET on the board if it has one."
                    if self.own_usb:
                        port.restart()
                if heard and not self.step["says"].startswith("Hearing"):
                    self.step["says"] = "Hearing it start"
                if reading["state"] in ("loop", "blank", "power"):
                    break
                # Firmware that takes Wi-Fi this way answers once its app is up, some seconds in.
                if heard and now - heard > 2.5 * slow and asked < 4 and now - begun > (3 + asked * 2) * slow and not wifi.get("info"):
                    asked += 1
                    port.write(improv.call(improv.CURRENT) + improv.call(improv.INFO), 1.0)
                if heard and now - heard > 5 * slow and (wifi.get("info") or reading["firmware"] and reading["version"] and asked >= 2 or now - heard > 8 * slow):
                    break
        except PortError:
            pass
        finally:
            if port:
                port.close()
        reading = boot.read(bytes(raw))
        reading["improv"] = wifi if wifi.get("state") or wifi.get("info") else None
        reading["text"] = boot.clean(bytes(raw))[-6000:]
        if wifi.get("info"):
            name, version = (wifi["info"] + ["", ""])[:2]
            if reading["state"] in ("boots", "silent", "crash") and not reading["version"]:
                reading.update(firmware=reading["firmware"] or name[:40], version=version[:40])
            if reading["state"] == "silent" or reading["state"] == "boots" and not (reading["firmware"] and reading["version"]):
                reading.update(state="boots", says=f"{name} {version} is running.".replace("  ", " ")[:120])
        return reading


# AVR, through avrdude --------------------------------------------------------------------------

class Avr(Flow):
    program = "avrdude"
    # What an AVR behind a plain USB serial adapter can be: the usual boards, the usual bootloaders.
    GUESSES = {"nano": ("m328p", "arduino", 115200, "Uno or Nano"), "nano-old": ("m328p", "arduino", 57600, "Nano, old bootloader"),
               "mega": ("m2560", "wiring", 115200, "Mega 2560"), "pro8": ("m328p", "arduino", 57600, "Pro Mini, 8 MHz")}

    def __init__(self, *args) -> None:
        super().__init__(*args)
        self.facts = dict(self.board.get("facts") or facts())
        extra = self.board.get("extra", {})
        a = extra.get("avr")
        self.touch = bool(a and a.get("touch"))
        if a:
            self.part, self.programmer, self.baud = a["part"], a["programmer"], a["baud"]
        elif extra.get("programmer"):
            self.part, self.programmer, self.baud = "m328p", extra["programmer"], 0
        else:
            self.part, self.programmer, self.baud, _ = self.GUESSES.get(self.facts.get("avr", "nano"), self.GUESSES["nano"])
        chip = self.facts.get("chip")
        if chip in known.AVR_PART:
            self.part = known.AVR_PART[chip][0]

    def avrdude(self, args: list[str], timeout: float) -> str:
        where = []
        if self.board["kind"] != "isp":
            if self.touch:
                self.open_bootloader()
            where = ["-P", self.port(), "-b", str(self.baud)]
        return self.go(["-p", self.part, "-c", self.programmer, *where, *args], timeout, self.bar)

    def open_bootloader(self) -> None:
        """A Leonardo or Micro opens its bootloader when its port is opened at 1200 baud and closed."""
        now = self.here()
        self.keep.release()
        if now["ports"] and known.usb(*(int(x, 16) for x in now["usb"].split(":")))[2].get("avr", {}).get("touch"):
            try:
                Port(now["ports"][0], 1200).set_lines(False, False)
            except PortError:
                pass
            self.job.cancel.wait(2.0)

    def bar(self, text: str) -> None:
        if "|" in text and ("Writing" in text or "Reading" in text):
            self.step["pct"] = min(100, text.count("#") * 2)

    def check(self) -> dict:
        tries = [None] if self.board["kind"] in ("avr", "isp") or self.facts.get("avr") else list(self.GUESSES)[:3]
        last = None
        for guess in tries:
            if guess:
                self.part, self.programmer, self.baud, _ = self.GUESSES[guess]
            try:
                said = self.avrdude(["-F", "-n"], 40)
            except Failed as err:
                last = err
                continue
            m = re.search(r"device signature = 0x([0-9a-f]{6})", said, re.I)
            if m and m.group(1).lower() not in ("000000", "ffffff"):
                name, part, flash = known.AVR.get(m.group(1).lower(), (f"AVR (signature {m.group(1).upper()})", "", 0))
                old = self.facts.get("chip")
                if old and old != name:
                    raise Failed(f"This is another chip than before: {name}, not {old}. It was not changed.", "Identify it, then choose again.")
                self.part = part or self.part
                self.facts = facts(name, flash=flash, serial=self.board.get("serial", ""), avr=guess or self.facts.get("avr", ""))
                return self.facts
            last = Failed("The chip did not say what it is.", "Tap RESET on the board and try again.")
        raise last

    def know(self) -> dict:
        with self.job.step("chip") as self.step:
            return self.check()

    def read(self, to: Path) -> dict:
        said = self.avrdude(["-U", f"flash:r:{to}:r"], 300)
        if not to.exists() or not to.stat().st_size:
            raise failed("avrdude", said)
        return {"offset": 0, "size": to.stat().st_size}

    def wipe(self) -> None:
        if self.board["kind"] != "isp":
            raise Failed("An Arduino's bootloader cannot erase the whole chip. Writing replaces the program anyway.")
        self.avrdude(["-e"], 60)

    def write(self, parts: list[tuple[int, Path]], backup: bool = False, args: list[str] | None = None) -> None:
        kind = "r" if parts[0][1].suffix != ".hex" else "i"
        said = self.avrdude([*([] if self.board["kind"] == "isp" else ["-D"]), "-U", f"flash:w:{parts[0][1]}:{kind}"], 300)
        if not re.search(r"bytes of flash verified", said):
            raise Failed("The chip was written, but not read back to be sure.", "Try again.")


# RP2040 and RP2350, through picotool --------------------------------------------------------------

class Pico(Flow):
    program = "picotool"

    def __init__(self, *args) -> None:
        super().__init__(*args)
        self.facts = dict(self.board.get("facts") or facts())

    def picotool(self, args: list[str], timeout: float, where: bool = True) -> str:
        now = self.here(kinds=("pico",)) if where else self.board
        return self.go([*args, *(["--bus", str(now["bus"]), "--address", str(now["dev"])] if where else [])], timeout)

    def bootsel(self) -> None:
        """A Pico running firmware built with the usual USB port can be sent to BOOTSEL. One that is not needs its button."""
        now = self.here()
        if now["kind"] == "pico":
            return
        try:
            self.go(["reboot", "-u", "-f", "--bus", str(now["bus"]), "--address", str(now["dev"])], 30)
        except Failed:
            raise Failed("This Pico has to be put in BOOTSEL mode by hand.", "Unplug it, hold BOOTSEL, plug it in, then let go of the button.") from None
        self.here(12, ("pico",))

    def check(self) -> dict:
        self.bootsel()
        said = self.picotool(["info", "-a"], 40)
        parts = re.split(r"^(\w[\w ]+ Information)$", said, flags=re.M)
        areas = dict(zip(parts[1::2], parts[2::2]))

        def pick(area: str, name: str) -> str:
            m = re.search(rf"^ {name}:\s+(.+)$", areas.get(area, ""), re.M)
            return m.group(1).strip()[:80] if m else ""
        device, program = "Device Information", "Program Information"
        chip = pick(device, "type")
        if chip not in ("RP2040", "RP2350"):
            raise Failed("The board did not say what it is.", "Unplug it, hold BOOTSEL, plug it in, then let go of the button.")
        name = pick(program, "name")
        serial = pick(device, "chipid") or pick(device, "flash id")
        if self.facts.get("serial") and serial and serial != self.facts["serial"]:
            raise Failed("This is another board than before. It was not changed.", "Identify it, then choose again.")
        firmware = next((n for _, n in images.MARKS if n.lower() in name.lower()), "")
        self.facts = facts(chip, text=" ".join(x for x in (chip, pick(device, "revision")) if x), serial=serial, flash=size(pick(device, "flash size")),
                           project="" if firmware else name, firmware=firmware, version=pick(program, "version").lstrip("v"), blank="none" in areas.get(program, "") and not name)
        return self.facts

    def know(self) -> dict:
        with self.job.step("chip") as self.step:
            return self.check()

    def read(self, to: Path) -> dict:
        self.picotool(["save", "-a", str(to)], 300)
        if not to.exists() or not to.stat().st_size:
            raise Failed("The board was read, but nothing came of it.", "Try again.")
        return {"offset": 0x10000000, "size": to.stat().st_size}

    def wipe(self) -> None:
        self.picotool(["erase", "-a"], 180)

    def write(self, parts: list[tuple[int, Path]], backup: bool = False, args: list[str] | None = None) -> None:
        self.bootsel()
        at, path = parts[0]
        now = self.here(kinds=("pico",))
        where = ["--bus", str(now["bus"]), "--address", str(now["dev"])]
        said = self.go(["load", "-v", str(path), *(["-o", hex(at)] if path.suffix == ".bin" else []), *where], 300)
        if not re.search(r"^\s*OK\s*$", said, re.M) or "FAILED" in said:
            raise Failed("The board was written, but not read back to be sure.", "Try again.")
        self.go(["reboot", *where], 30)

    def start(self) -> dict:
        self.job.cancel.wait(2.5 * self.bench.patience)
        try:
            now = self.here(6)
        except Failed:
            return {**boot.read(b""), "says": "It restarted, and does not show up on USB. Firmware that does not use USB does that."}
        if now["kind"] == "pico":
            return {**boot.read(b""), "state": "blank", "says": "It went back to BOOTSEL mode, so the firmware did not start."}
        return {**boot.read(b""), "state": "boots", "says": f"It started, and shows up as {now['product'] or now['name']}."}


# STM32 in its USB bootloader, through dfu-util ----------------------------------------------------------

class Dfu(Flow):
    program = "dfu-util"

    def __init__(self, *args) -> None:
        super().__init__(*args)
        self.facts = dict(self.board.get("facts") or facts())

    @staticmethod
    def layout(said: str, path: str) -> tuple[int, int]:
        """(where the main flash is, how big) from the memory map a DFU bootloader gives as its name."""
        for line in said.splitlines():
            m = re.search(r'path="([^"]+)", alt=\d+, name="@Internal Flash\s*/0x([0-9a-fA-F]{8})/([^"]+)"', line)
            if not m or m.group(1) != path:
                continue
            total = 0
            for n, count, unit in re.findall(r"(\d+)\*(\d+)([ KM])[a-g]", m.group(3)):
                total += int(n) * int(count) * {" ": 1, "K": 1024, "M": 1024 ** 2}[unit]
            return int(m.group(2), 16), total
        return 0, 0

    def check(self) -> dict:
        at, count = self.layout(self.go(["-l"], 30), self.here(kinds=("dfu",))["path"])
        if not count:
            raise Failed("The bootloader did not say how much flash the chip has.", "Hold BOOT0, tap RESET, and try again.")
        self.start_at = at
        self.facts = facts("STM32", text="STM32 in its USB bootloader", flash=count, serial=self.board.get("serial", ""))
        return self.facts

    def know(self) -> dict:
        with self.job.step("chip") as self.step:
            return self.check()

    def dfu(self, args: list[str], timeout: float) -> str:
        now = self.here(kinds=("dfu",))
        return self.go(["-d", "0483:df11", "-p", now["path"], "-a", "0", *args], timeout)

    def read(self, to: Path) -> dict:
        at, count = known.STM32_FLASH, self.facts["flash"] or self.check()["flash"]
        self.dfu(["-s", f"{at:#010x}:{count}", "-U", str(to)], 120 + count / 8000)
        if not to.exists() or to.stat().st_size != count:
            raise Failed("The whole flash did not come across. The chip may be read protected.", "Try again.")
        return {"offset": at, "size": count}

    def wipe(self) -> None:
        self.dfu(["-s", f"{known.STM32_FLASH:#010x}:mass-erase:force", "-D", "/dev/null"], 120)

    def write(self, parts: list[tuple[int, Path]], backup: bool = False, args: list[str] | None = None) -> None:
        at, path = parts[0]
        data = path.read_bytes()
        said = self.dfu(["-s", f"{at:#010x}", "-D", str(path)], 180 + len(data) / 4000)
        if "File downloaded successfully" not in said:
            raise failed("dfu-util", said)
        back = self.bench.shelf.work()
        try:   # the bootloader takes anything without a word, so read it back
            self.step["says"] = "Reading it back"
            self.dfu(["-s", f"{at:#010x}:{len(data)}:leave", "-U", str(back)], 120 + len(data) / 8000)
            if not back.exists() or back.read_bytes()[:len(data)] != data:
                raise Failed("What is on the chip is not what was sent.", "Try again. Check the board's power.")
        finally:
            back.unlink(missing_ok=True)


# Chips on a debug probe, through OpenOCD ---------------------------------------------------------------------

class Probe(Flow):
    program = "openocd"

    def __init__(self, *args) -> None:
        super().__init__(*args)
        self.facts = dict(self.board.get("facts") or facts())
        self.interface = self.board["extra"].get("interface", "cmsis-dap")

    def setup(self) -> list[str]:
        args = ["-f", f"interface/{self.interface}.cfg"]
        serial = self.board.get("serial", "")
        # It goes into OpenOCD's command language, so only what cannot mean anything there.
        if re.match(r"^[A-Za-z0-9]{4,64}$", serial):
            args += ["-c", f"adapter serial {serial}"]
        elif len([b for b in self.bench.boards() if b["kind"] == "probe"]) > 1:
            raise Failed("Two probes are plugged in and this one has no serial number to tell it by.", "Unplug the other one.")
        return args + ["-c", "transport select hla_swd" if self.interface == "stlink" else "transport select swd"]

    def check(self) -> dict:
        reads = [f"catch {{mdw {at:#010x}}}" for at in known.STM32_ID_AT] + ["catch {mdw 0x10000100}", "catch {mdw 0x10000110}", "catch {mdw 0x10000060 2}"]
        said = self.go([*self.setup(), "-c", "source [find target/swj-dp.tcl]", "-c", "swj_newdap chip cpu -expected-id 0",
                        "-c", "dap create chip.dap -chain-position chip.cpu", "-c", "target create chip.cpu cortex_m -dap chip.dap",
                        "-c", "adapter speed 1000", "-c", "init", *[x for r in reads for x in ("-c", r)], "-c", "shutdown"], 40)
        words = {int(a, 16): [int(x, 16) for x in v.split()] for a, v in re.findall(r"^0x([0-9a-f]{8}): ((?:[0-9a-f]{8} ?)+)", said, re.M)}
        if "Cortex-M" not in said and not words:
            raise failed("openocd", said)
        for at in known.STM32_ID_AT:
            code = (words.get(at) or [0])[0] & 0xFFF
            if code in known.STM32:
                family, self.target, where = known.STM32[code]
                more = self.go([*self.setup(), "-f", f"target/{self.target}.cfg", "-c", "init", "-c", f"mdh {where:#010x}", "-c", "shutdown"], 40)
                m = re.search(rf"^0x{where:08x}: ([0-9a-f]{{4}})", more, re.M)
                self.facts = facts(family, text=f"{family} (device {code:03X})", flash=int(m.group(1), 16) * 1024 if m else 0, serial=self.board.get("serial", ""), code=code)
                return self.facts
        part = (words.get(0x10000100) or [0])[0]
        if part in (0x52832, 0x52833, 0x52840):
            self.target, ident = "nrf52", words.get(0x10000060) or []
            self.facts = facts(f"nRF{part:05X}", flash=((words.get(0x10000110) or [0])[0] & 0xFFFF) * 1024, serial="".join(f"{x:08X}" for x in reversed(ident)), nrf=True)
            return self.facts
        raise Failed("A chip answered, but this tool does not know it.", "It knows the STM32 F, G, H7 and L4 families and the nRF52.")

    def know(self) -> dict:
        with self.job.step("chip") as self.step:
            return self.check()

    def base(self) -> int:
        return 0 if self.facts.get("nrf") else known.STM32_FLASH

    def read(self, to: Path) -> dict:
        self.check()
        count = self.facts["flash"]
        if not count:
            raise Failed("The chip does not say how much flash it has.", "Hold RESET on the board, tap Try Again, and let go.")
        said = self.go([*self.setup(), "-f", f"target/{self.target}.cfg", "-c", "init", "-c", "reset halt",
                        "-c", f"dump_image {to} {self.base():#010x} {count}", "-c", "reset run", "-c", "shutdown"], 300)
        if not to.exists() or to.stat().st_size != count:
            raise failed("openocd", said)
        return {"offset": self.base(), "size": count}

    def write(self, parts: list[tuple[int, Path]], backup: bool = False, args: list[str] | None = None) -> None:
        self.check()
        at, path = parts[0]
        where = "" if path.suffix == ".hex" else f" {at:#010x}"
        said = self.go([*self.setup(), "-f", f"target/{self.target}.cfg", "-c", f"program {path} verify reset exit{where}"], 300)
        if "** Verified OK **" not in said:
            raise failed("openocd", said)


# STM32 on a USB serial adapter, through stm32flash --------------------------------------------------------------

class StmSerial(Flow):
    program = "stm32flash"

    def __init__(self, *args) -> None:
        super().__init__(*args)
        self.facts = dict(self.board.get("facts") or facts())

    def check(self) -> dict:
        said = self.go([self.port()], 40)
        m = re.search(r"Device ID\s*: 0x0?([0-9a-f]{3,4}) \(([^)]*)\)", said, re.I)
        if not m:
            raise failed("stm32flash", said)
        flash = re.search(r"- Flash\s*: Up to (\d+)KiB", said)
        family = known.STM32.get(int(m.group(1), 16), ("STM32",))[0]
        self.facts = facts(family, text=m.group(2)[:60], flash=int(flash.group(1)) * 1024 if flash else 0, serial="", stm=True)
        return self.facts

    def know(self) -> dict:
        with self.job.step("chip") as self.step:
            return self.check()

    def read(self, to: Path) -> dict:
        self.go(["-r", str(to), self.port()], 900)
        if not to.exists() or not to.stat().st_size:
            raise Failed("The chip was read, but nothing came of it. It may be read protected.", "Try again.")
        return {"offset": known.STM32_FLASH, "size": to.stat().st_size}

    def wipe(self) -> None:
        self.go(["-o", self.port()], 120)

    def write(self, parts: list[tuple[int, Path]], backup: bool = False, args: list[str] | None = None) -> None:
        at, path = parts[0]
        said = self.go(["-w", str(path), "-v", "-S", f"{at:#010x}", "-g", f"{at:#010x}", self.port()], 900)
        if not re.search(r"Wrote and verified[^\n]*100\.00%\)? Done", said):
            raise failed("stm32flash", said)


# A bootloader that is a small drive ------------------------------------------------------------------------------

class Uf2(Flow):
    reads = False

    def __init__(self, *args) -> None:
        super().__init__(*args)
        self.facts = dict(self.board.get("facts") or facts())

    def check(self) -> dict:
        now = self.here(kinds=("uf2",))
        info = next((d for d in self.bench.helper({"do": "drives"}, 20).get("drives", []) if d["disk"] == now["disk"]), None)
        if not info:
            raise Failed("The board's drive could not be read.", "Tap RESET twice on the board, and try again.")
        words = f"{info['model']} {info['board']}".upper()
        chip = next((c for c in ("SAMD21", "SAMD51", "SAML21", "nRF52840", "nRF52833", "ESP32-S2", "ESP32-S3") if c.upper().replace("-", "") in words.replace("-", "")), "")
        self.facts = facts(chip, text=info["model"] or info["board"], serial=self.board.get("serial", ""), project=info["bootloader"])
        return self.facts

    def know(self) -> dict:
        with self.job.step("chip") as self.step:
            return self.check()

    def write(self, parts: list[tuple[int, Path]], backup: bool = False, args: list[str] | None = None) -> None:
        waiting = self.bench.shelf.folder / "waiting.uf2"
        now = self.here(kinds=("uf2",))
        try:
            waiting.write_bytes(parts[0][1].read_bytes())
            got = self.bench.helper({"do": "uf2", "disk": now["disk"]}, 200)
        finally:
            waiting.unlink(missing_ok=True)
        # The bootloader leaves only when it has every block, and says nothing when a file is for another chip.
        if not got.get("left"):
            raise Failed("The board did not take the file: its drive is still there.", "The firmware is for another board. Choose the file made for this one.")

    def start(self) -> dict:
        self.job.cancel.wait(2.0 * self.bench.patience)
        try:
            now = self.here(8)
        except Failed:
            return {**boot.read(b""), "says": "It restarted, and does not show up on USB."}
        if now["kind"] == "uf2":
            return {**boot.read(b""), "state": "blank", "says": "It is back in its bootloader, so the firmware did not start."}
        return {**boot.read(b""), "state": "boots", "says": f"It started, and shows up as {now['product'] or now['name']}."}


# Flash chips in a programmer, through flashrom -----------------------------------------------------------------------

class Spi(Flow):
    program = "flashrom"

    def __init__(self, *args) -> None:
        super().__init__(*args)
        self.facts = dict(self.board.get("facts") or facts())
        self.how = ["-p", self.board["extra"].get("programmer", "ch341a_spi")]

    def check(self) -> dict:
        said = self.go(self.how, 60)
        m = re.search(r'Found (.{1,40}?) flash chip "([^"]{1,40})" \((\d+) kB', said)
        if not m:
            raise failed("flashrom", said)
        self.facts = facts("SPI flash", text=f"{m.group(1)} {m.group(2)}", flash=int(m.group(3)) * 1024)
        return self.facts

    def know(self) -> dict:
        with self.job.step("chip") as self.step:
            return self.check()

    def read(self, to: Path) -> dict:
        self.go([*self.how, "-r", str(to)], 900)
        again = self.bench.shelf.work()
        try:   # a clip that slips reads rubbish without a word: twice the same is a reading
            self.step["says"] = "Reading it again, to be sure"
            self.go([*self.how, "-r", str(again)], 900)
            if to.read_bytes() != again.read_bytes():
                raise Failed("Two readings were not the same, so neither can be trusted.", "Seat the chip or the clip again.")
        finally:
            again.unlink(missing_ok=True)
        return {"offset": 0, "size": to.stat().st_size}

    def wipe(self) -> None:
        self.go([*self.how, "-E"], 900)

    def write(self, parts: list[tuple[int, Path]], backup: bool = False, args: list[str] | None = None) -> None:
        said = self.go([*self.how, "-w", str(parts[0][1])], 1200)
        if "VERIFIED" not in said and "identical to the current flash" not in said:
            raise failed("flashrom", said)


def pick(board: dict, asked: str = "") -> type[Flow] | None:
    """The flow for a board: by its kind, and behind a plain adapter by what was found there or what to try."""
    kind = board["kind"]
    if kind == "uart":
        f = board.get("facts") or {}
        how = asked or ("avr" if known.FAMILY.get(f.get("chip", "")) == "AVR" else "stm32" if f.get("stm") else "esp")
        return {"esp": Esp, "avr": Avr, "stm32": StmSerial}.get(how)
    return {"esp": Esp, "avr": Avr, "isp": Avr, "pico": Pico, "picorun": Pico, "dfu": Dfu, "probe": Probe, "uf2": Uf2, "spi": Spi}.get(kind)
