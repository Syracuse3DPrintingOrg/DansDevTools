"""Stand-ins for the flashing station's programs, for the demo and the tests.

They take the arguments the real ones take and print what the real ones print (esptool 5.7.0, avrdude
7.1, picotool 2.1.1, OpenOCD 0.12, dfu-util 0.11), but the board is a folder: board.json says what it is and
flash.bin is its flash. "fault" in board.json makes it fail the way real boards do.

    python3 -I pretend.py esptool --port /dev/ttyUSB0 flash-id
"""

import fcntl
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

HOME = Path(os.environ.get("PROGRAMMER_PRETEND", "."))
PACE = float(os.environ.get("PROGRAMMER_PRETEND_PACE", "1"))   # 0 is at once
NAMES = {"ESP32": "ESP32-D0WD-V3 (revision v3.1)", "ESP32-S3": "ESP32-S3 (QFN56) (revision v0.2)", "ESP32-C3": "ESP8685 (QFN28) (revision v0.4)", "ESP32-C6": "ESP32-C6 (QFN40) (revision v0.1)", "ESP8266": "ESP8266EX"}


def say(text="", end="\n"):
    sys.stdout.write(text + end)
    sys.stdout.flush()


def wait(seconds):
    time.sleep(seconds * PACE)


def boards():
    for p in sorted((HOME / "boards").glob("*/board.json")):
        yield p.parent, json.loads(p.read_text())


def die(text, code=2):
    say("")
    say(f"ERROR: A fatal error occurred: {text}")
    sys.exit(code)


def bar(label, at, total, start, count):
    """esptool's bar, drawn the way it is when nobody is looking at a terminal."""
    n = 24
    for i in range(1, n + 1):
        wait(count / 260_000 / n + 0.03)
        say(f"{label} {start + int(at * i / n):#010x} {'━' * i}{' ' * (n - i)} {100 * i / n:5.1f}% {total * i / n / 1000:.2f}kB/{total / 1000:.2f}kB [0s] ")


# esptool and espefuse ----------------------------------------------------------------------

def esptool(argv):
    opts, rest = {}, list(argv)
    while rest and rest[0].startswith("--"):
        opts[rest[0]] = rest[1]
        rest = rest[2:]
    command, args = rest[0], rest[1:]
    port = opts["--port"]
    say("esptool v5.7.0")
    folder, b = next(((f, b) for f, b in boards() if b.get("tty") == os.path.basename(port)), (None, None))
    if b is None or b.get("away"):
        die(f"Could not open {port}, the port is busy or doesn't exist.\n([Errno 2] could not open port {port}: [Errno 2] No such file or directory: '{port}')\n")
    say(f"Serial port {port}:")
    for last in (False,) * (int(os.environ.get("ESPTOOL_OPEN_PORT_ATTEMPTS", "1")) - 1) + (True,):
        try:   # pyserial's exclusive=True, which the real one opens its port with
            fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError as err:
            if last:
                die(f"Could not open {port}, the port is busy or doesn't exist.\n([Errno 11] Could not exclusively lock port {port}: {err})")
            time.sleep(0.1)
    wait(0.8)
    if b.get("fault") == "noboot":
        say("Connecting......................................")
        die("Failed to connect to Espressif device: No serial data received.\nFor troubleshooting steps visit: https://docs.espressif.com/projects/esptool/en/latest/troubleshooting.html")
    if b["chip"][:3] != "ESP":
        say("Connecting......................................")
        die("Failed to connect to Espressif device: Invalid head of packet (0x4F): Possible serial noise or corruption.\nFor troubleshooting steps visit: https://docs.espressif.com/projects/esptool/en/latest/troubleshooting.html" if b.get("fault") == "talks"
            else "Failed to connect to Espressif device: No serial data received.\nFor troubleshooting steps visit: https://docs.espressif.com/projects/esptool/en/latest/troubleshooting.html")
    say("Connecting...")
    if opts.get("--chip", "auto") not in ("auto", b["chip"].lower().replace("-", "")):
        want = opts["--chip"].upper()
        want = want if want in ("ESP32", "ESP8266") else f"{want[:5]}-{want[5:]}"
        die(f"This chip is {b['chip']}, not {want}. Wrong chip argument?")
    flash, size = folder / "flash.bin", b["flash"]
    say(f"Connected to {b['chip']} on {port}:")
    say(f"Chip type:          {NAMES.get(b['chip'], b['chip'] + ' (revision v0.1)')}")
    say(f"Features:           {b.get('features', 'Wi-Fi')}")
    say("Crystal frequency:  40MHz")
    say(f"MAC:                {b['mac'].lower()}")
    say()
    say("Uploading stub flasher...\nRunning stub flasher...\nStub flasher running.")
    if int(opts.get("--baud", 115200)) > 115200:
        say(f"Changing baud rate to {opts['--baud']}...\nChanged.")
    say()
    if command == "flash-id":
        say(f"Flash Memory Information:\n=========================\nManufacturer: c8\nDevice: 4017\nDetected flash size: {size // 1048576}MB\nFlash type set in eFuse: quad (4 data lines)")
    elif command == "get-security-info":
        if b["chip"] in ("ESP32", "ESP8266"):
            die("Failed to get security info (result was FF00: Command not implemented)")
        say(f"Security Information:\n=====================\nFlags: 0x00000000 (0b0)\nKey Purposes: (0, 0, 0, 0, 0, 0, 12)\nChip ID: 9\nAPI Version: 0\nSecure Boot: {'Enabled' if b.get('secure') else 'Disabled'}\n"
            f"Flash Encryption: {'Enabled' if b.get('encrypted') else 'Disabled'}\nSPI Boot Crypt Count (SPI_BOOT_CRYPT_CNT): 0x0")
    elif command == "read-flash":
        at, count, to = int(args[0], 0), int(args[1], 0), args[2]
        say("Configuring flash size...")
        bar("Reading from", count, count, at, count)
        data = flash.read_bytes()[at:at + count]
        if b.get("fault") == "short":
            data = data[:-4096]
        say(f"Read {len(data)} bytes from {at:#010x} in 0.2 seconds (354.2 kbit/s) to '{to}'.")
        Path(to).write_bytes(data)
    elif command == "erase-flash":
        say("Erasing flash memory (this may take a while)...")
        wait(3)
        flash.write_bytes(b"\xff" * size)
        say("Flash memory erased successfully in 3.0 seconds.")
    elif command == "write-flash":
        while args and args[0].startswith("--"):
            args = args[2:]
        data = bytearray(flash.read_bytes())
        pairs = [(int(a, 0), Path(p)) for a, p in zip(args[::2], args[1::2])]
        for at, path in pairs:
            raw = path.read_bytes()
            if at + len(raw) > size:
                die(f"File '{path}' (length {len(raw)}) at offset {at:#010x} will not fit in {size} bytes of flash. Change the flash_size argument or flashing address.")
        say("Configuring flash size...")
        for at, path in pairs:
            raw = path.read_bytes()
            if len(pairs) > 1:
                say(f"\nWriting '{path}' at {at:#010x}...")
            say(f"Flash will be erased from {at:#010x} to {(at + len(raw) + 4095) // 4096 * 4096 - 1:#010x}...")
            packed = int(len(raw) * 0.64)
            say(f"Compressed {len(raw)} bytes to {packed}...")
            if b.get("fault") == "gone":
                bar("Writing at", len(raw) // 2, packed, at, len(raw) // 2)
                die("The chip stopped responding.")
            bar("Writing at", len(raw), packed, at, len(raw))
            data[at:at + len(raw)] = raw
            data[(at + len(raw)):(at + len(raw) + 4095) // 4096 * 4096] = b"\xff" * ((at + len(raw) + 4095) // 4096 * 4096 - at - len(raw))
            say(f"Wrote {len(raw)} bytes ({packed} compressed) at {at:#010x} in 11.7 seconds (832.5 kbit/s).\nVerifying written data...")
            flash.write_bytes(data)
            if b.get("fault") == "corrupt":
                data[at + len(raw) // 2] ^= 0xFF
                flash.write_bytes(data)
                say(f"Input MD5: {hashlib.md5(raw).hexdigest()}\nFlash MD5: {hashlib.md5(data[at:at + len(raw)]).hexdigest()}")
                die("MD5 of file does not match data in flash!")
            if b.get("fault") != "unsure":
                say("Hash of data verified.")
    else:
        die(f"No such command '{command}'.")
    say()
    after = opts.get("--after", "hard-reset")
    if after == "no-reset":
        say("Staying in bootloader.")
        (folder / "do").write_text("bootloader")
    else:
        say("Hard resetting with a watchdog..." if after == "watchdog-reset" else "Hard resetting via RTS pin...")
        (folder / "do").write_text("boot")


def espefuse(argv):
    port = argv[argv.index("--port") + 1]
    b = next(b for _, b in boards() if b.get("tty") == os.path.basename(port))
    wait(0.6)
    say("espefuse v5.7.0\nConnecting...\n\n\n=== Run \"summary\" command ===")
    say(json.dumps({"ABS_DONE_0": {"value": False}, "ABS_DONE_1": {"value": bool(b.get("secure"))}, "FLASH_CRYPT_CNT": {"value": 1 if b.get("encrypted") else 0}}, indent=4))


# avrdude --------------------------------------------------------------------------------------

def avrdude(argv):
    def opt(name):
        return argv[argv.index(name) + 1] if name in argv else ""
    port, part = opt("-P"), opt("-p")
    folder, b = next(((f, b) for f, b in boards() if (b.get("tty") == os.path.basename(port) if port else b.get("programmer") == opt("-c"))), (None, None))
    wait(0.6)
    if b is None or not b.get("signature") or b.get("baud", 115200) != int(opt("-b") or b.get("baud", 115200)):
        for n in range(1, 11):
            say(f"avrdude: stk500_getsync() attempt {n} of 10: not in sync: resp=0x00")
        say("\navrdude done.  Thank you.\n")
        sys.exit(1)
    say("avrdude: AVR device initialized and ready to accept instructions")
    say(f"avrdude: device signature = 0x{b['signature']} (probably {b['part']})")
    if part != b["part"] and "-F" not in argv:
        say("avrdude error: expected signature for ATmega is 1E 98 01\n        double check chip, or use -F to override this check\n\navrdude done.  Thank you.\n")
        sys.exit(1)
    flash = folder / "flash.bin"

    def bars(word):
        say()
        say(f"{word} | ", end="")
        for _ in range(50):
            wait(0.06)
            say("#", end="")
        say(" | 100% 0.80 s \n")
    if "-U" in argv:
        _, how, rest = opt("-U").split(":", 2)
        path, form = rest.rsplit(":", 1)
        if how == "r":
            bars("Reading")
            Path(path).write_bytes(flash.read_bytes())
        else:
            raw = Path(path).read_bytes()
            if form == "i":
                rows = [bytes.fromhex(line.strip()[1:].decode()) for line in raw.splitlines() if line.strip()]
                raw = b"".join(r[4:-1] for r in rows if r[3] == 0)
            say(f"avrdude: reading input file {path} for flash\n         with {len(raw)} bytes in 1 section within [0, {len(raw) - 1:#x}]\navrdude: writing {len(raw)} bytes flash ...")
            bars("Writing")
            flash.write_bytes(raw + flash.read_bytes()[len(raw):])
            say(f"avrdude: {len(raw)} bytes of flash written\navrdude: verifying flash memory against {path}")
            bars("Reading")
            if b.get("fault") == "corrupt":
                say("avrdude warning: verification mismatch, first encountered at addr 0x0010\n                 device 0xff != input 0x0c\navrdude error: verification mismatch\n")
                sys.exit(1)
            say(f"avrdude: {len(raw)} bytes of flash verified")
    say("\navrdude done.  Thank you.\n")
    (folder / "do").write_text("boot")


# picotool ----------------------------------------------------------------------------------------

def picotool(argv):
    address = argv[argv.index("--address") + 1] if "--address" in argv else ""
    folder, b = next(((f, b) for f, b in boards() if str(b.get("dev")) == address and b["chip"].startswith("RP")), (None, None))
    wait(0.3)
    if b is None or not b.get("bootsel"):
        if b and argv[0] == "reboot" and "-u" in argv and b.get("resets"):
            say("The device was rebooted into BOOTSEL mode.")
            (folder / "do").write_text("bootloader")
            return
        say("No accessible RP-series devices in BOOTSEL mode were found with bus 1, address " + address + ".")
        sys.exit(249)
    flash = folder / "flash.bin"
    if argv[0] == "info":
        p = b.get("program") or {}
        say("Program Information" + ("" if p else "\n none"))
        for k, v in p.items():
            say(f" {k + ':':<15}{v}")
        say(f"\nFixed Pin Information\n none\n\nBuild Information\n sdk version:   2.1.1\n\nDevice Information\n type:                   {b['chip']}\n revision:               {'B2' if b['chip'] == 'RP2040' else 'A2'}\n"
            f" flash size:             {b['flash'] // 1024}K\n flash id:               0x{b['serial']}")
    elif argv[0] == "save":
        to = next(a for a in argv[1:] if a.endswith((".bin", ".uf2")))
        for i in range(0, 101, 5):
            wait(0.12)
            say(f"Saving file: [{'=' * (i // 4):<25}]  {i}%", end="\r")
        say()
        Path(to).write_bytes(flash.read_bytes())
        say(f"Wrote {b['flash']} bytes to {to}")
    elif argv[0] == "erase":
        wait(2)
        flash.write_bytes(b"\xff" * b["flash"])
        say("Erasing: [==============================]  100%")
    elif argv[0] == "load":
        path = Path(next(a for a in argv[1:] if a.endswith((".bin", ".uf2"))))
        raw = path.read_bytes()
        data = bytearray(flash.read_bytes())
        if raw[:4] == b"UF2\n":
            for at in range(0, len(raw), 512):
                block = raw[at:at + 512]
                where, count = int.from_bytes(block[12:16], "little") - 0x10000000, int.from_bytes(block[16:20], "little")
                family = int.from_bytes(block[28:32], "little")
                if family == (0xE48BFF56 if b["chip"] == "RP2350" else 0xE48BFF59):
                    say("ERROR: Family ID 'rp2040' cannot be loaded on this device")
                    sys.exit(250)
                if 0 <= where < len(data):
                    data[where:where + count] = block[32:32 + count]
        else:
            data[:len(raw)] = raw
        flash.write_bytes(data)
        for word in ("Loading into Flash: ", "Verifying Flash:    "):
            for i in range(0, 101, 5):
                wait(0.05)
                say(f"{word}[{'=' * (i // 4):<25}]  {i}%", end="\r")
            say()
        if b.get("fault") == "corrupt":
            say("  FAILED\nERROR: The device contents did not match the file")
            sys.exit(247)
        say("  OK")
    elif argv[0] == "reboot":
        say("The device was rebooted into application mode.")
        (folder / "do").write_text("boot")


# OpenOCD, dfu-util, stm32flash, flashrom -------------------------------------------------------------

def openocd(argv):
    folder, b = next(((f, b) for f, b in boards() if b.get("probe")), (None, None))
    say("Open On-Chip Debugger 0.12.0+dev-snapshot (2026-02-16-16:07)\nLicensed under GNU GPL v2")
    wait(0.5)
    if b is None or not b.get("code"):
        say("Info : STLINK V2J37S7 (API v2) VID:PID 0483:3748\nInfo : Target voltage: 3.241\nError: init mode failed (unable to connect to the target)")
        sys.exit(1)
    script, flash = [argv[i + 1] for i, a in enumerate(argv) if a == "-c"], folder / "flash.bin"
    say("Info : [chip.cpu] Cortex-M3 r1p1 processor detected\nInfo : [chip.cpu] target has 6 breakpoints, 4 watchpoints")
    for c in script:
        if "mdw 0xe0042000" in c:
            say(f"0xe0042000: 2003{b['code']} ")
        elif c.startswith("mdh "):
            say(f"{c.split()[1]}: {b['flash'] // 1024:04x} ")
        elif c.startswith("dump_image"):
            Path(c.split()[1]).write_bytes(flash.read_bytes())
            wait(2)
        elif c.startswith("program "):
            raw = Path(c.split()[1]).read_bytes()
            say("** Programming Started **")
            wait(3)
            flash.write_bytes(raw + flash.read_bytes()[len(raw):])
            say("** Programming Finished **\n** Verify Started **\n" + ("** Verify Failed **" if b.get("fault") == "corrupt" else "** Verified OK **\n** Resetting Target **\nshutdown command invoked"))
            if b.get("fault") == "corrupt":
                sys.exit(1)


def dfu_util(argv):
    folder, b = next(((f, b) for f, b in boards() if b.get("dfu")), (None, None))
    say("dfu-util 0.11\n\nCopyright 2005-2009 Weston Schmidt, Harald Welte and OpenMoko Inc.\n")
    if b is None:
        say("No DFU capable USB device available")
        sys.exit(74)
    flash = folder / "flash.bin"
    if "-l" in argv:
        say(f'Found DFU: [0483:df11] ver=2200, devnum={b["dev"]}, cfg=1, intf=0, path="{b["path"]}", alt=1, name="@Option Bytes  /0x1FFFC000/01*016 e", serial="357236543131"')
        say(f'Found DFU: [0483:df11] ver=2200, devnum={b["dev"]}, cfg=1, intf=0, path="{b["path"]}", alt=0, name="@Internal Flash  /0x08000000/{b["map"]}", serial="357236543131"')
        return
    where = argv[argv.index("-s") + 1]
    at = int(where.split(":")[0], 16) - 0x08000000
    if "-U" in argv:
        count = int(where.split(":")[1])
        for i in range(0, 101, 10):
            wait(0.1)
            say(f"Upload\t\t[{'=' * (i // 4):<25}] {i:3d}% {count * i // 100:12d} bytes", end="\r")
        say("\nUpload done.")
        Path(argv[argv.index("-U") + 1]).write_bytes(flash.read_bytes()[at:at + count])
    else:
        raw, data = Path(argv[argv.index("-D") + 1]).read_bytes(), bytearray(flash.read_bytes())
        data[at:at + len(raw)] = raw
        if b.get("fault") == "corrupt":
            data[at + 9] ^= 1
        flash.write_bytes(data)
        for i in range(0, 101, 10):
            wait(0.2)
            say(f"Download\t[{'=' * (i // 4):<25}] {i:3d}% {len(raw) * i // 100:12d} bytes", end="\r")
        say("\nDownload done.\nFile downloaded successfully")


def stm32flash(argv):
    say("stm32flash 0.7\n\nhttp://stm32flash.sourceforge.net/\n")
    b = next((b for _, b in boards() if b.get("tty") == os.path.basename(argv[-1])), {})
    if not b.get("rom"):
        say("Interface serial_posix: 57600 8E1\nFailed to init device, timeout.")
        sys.exit(1)
    say(f"Interface serial_posix: 57600 8E1\nVersion      : 0x22\nOption 1     : 0x00\nOption 2     : 0x00\nDevice ID    : 0x0{b['rom']} (STM32F10xxx Medium-density)\n"
        f"- RAM        : Up to 20KiB  (512b reserved by bootloader)\n- Flash      : Up to {b['flash'] // 1024}KiB (size first sector: 4x1024)")


def flashrom(argv):
    folder, b = next(((f, b) for f, b in boards() if b.get("spi")), (None, None))
    if b is None:
        say("No EEPROM/flash device found.\nNote: flashrom can never write if the flash chip isn't found automatically.")
        sys.exit(1)
    say(f"flashrom v1.4.0 on Linux\nFound Winbond flash chip \"W25Q64JV-.Q\" ({b['flash'] // 1024} kB, SPI) on ch341a_spi.")
    flash = folder / "flash.bin"
    if "-r" in argv:
        data = bytearray(flash.read_bytes())
        if b.get("fault") == "slips":
            data[100] = int(time.time() * 1000) & 0xFF
            time.sleep(0.01)
        Path(argv[argv.index("-r") + 1]).write_bytes(data)
        say("Reading flash... done.")
    elif "-w" in argv:
        flash.write_bytes(Path(argv[argv.index("-w") + 1]).read_bytes())
        say("Erase/write done from 0 to 7fffff\nVerifying flash... VERIFIED.")


PROGRAMS = {"esptool": esptool, "espefuse": espefuse, "avrdude": avrdude, "picotool": picotool, "openocd": openocd, "dfu-util": dfu_util, "stm32flash": stm32flash, "flashrom": flashrom}

if __name__ == "__main__":
    PROGRAMS[re.sub(r"[^a-z0-9-]", "", sys.argv[1])](sys.argv[2:])
