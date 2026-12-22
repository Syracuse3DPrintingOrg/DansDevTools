# Board Programmer

Plug a board into the device and do everything with it from the touch
screen: find out what it is, back it up, put firmware on it and talk to it.
It works with ESP32 and ESP8266, Arduino Uno, Nano, Mega, Leonardo and
Micro, the Raspberry Pi Pico and Pico 2, STM32 (USB bootloader, serial
bootloader or debug probe), nRF52 on a probe, boards with a UF2 bootloader,
and flash chips in a CH341A programmer.

The screen is at `http://<device>:8860/panel`. `/panel?demo=1` runs all of it
on made-up boards.

## The pages

| Page | What it answers |
|---|---|
| Boards | What is plugged in, which of it another tool is using, and what is on each. Identify asks the chip: model, revision, MAC address, flash, PSRAM, security, partitions and the firmware that runs |
| Install | What the board can become: files kept on the device, and releases of ESPHome, Tasmota, WLED, MicroPython, CircuitPython, Meshtastic, ESP-SDR, Debug Probe and Grbl. Only what fits the chip and its flash is offered |
| Terminal | What the board says, with the speed found by itself, times, bytes, filter, highlight, saved commands and the reset lines. A crash is decoded when the build's ELF file is in the library |
| Backups | Copies of whole boards, to restore, compare, annotate or take away |
| History | What was written to which board and when, also as CSV |

An install backs the board up, writes, compares the board with the file,
restarts it and listens to it start. It passes only when the flash was
compared and the firmware did not crash, loop or fall back to its
bootloader. Firmware that takes its Wi-Fi over USB (Improv) is offered a
network list straight after.

**Do a Stack** writes the same firmware to one board after another, up to
four at once, says PASS or FAIL in large letters, and keeps a log with the
MAC addresses.

## Whose board it is

Before every single opening of a port, the tool asks twice: the kernel's
list of locks, which DDT's tools put on a port they open, and its root
helper, which sees every program that has the board open, locked or not. If
either names somebody, or the helper cannot say, the board is not touched.
While this tool works on a board it holds the lock itself, so other tools
see the port as taken from the first step to the last. A board that another tool let go of less
than a minute ago still counts as that tool's, since tools restart their
boards. A stack takes only boards that are plugged in after it began, and
never one that another tool has been seen using.

### Built-in boards

A tester can have boards of its own on USB, such as an ESP32 that serves as a
radio receiver. **More, Mark as Built In** on a board's page keeps it from being
written: no install, erase, restore, Wi-Fi change or stack. Identify, Back Up and
the Terminal still work. Name the tool that uses the board, and that tool may still
update its firmware. **Take Built In Mark Off** is in the same menu and needs
Allow Writes.

A board is known by its serial number or MAC address wherever it is plugged in.
One without a number of its own is known by its USB socket, so whatever is in that
socket counts as built in. The list is `/etc/ddt/built-in.json` on the device,
shared with the console and `ddt built-in`. If it cannot be read, nothing is written.

## What it accepts

| File | How it is written |
|---|---|
| ESP32 full image (`factory`, `merged`) | At the start, or where the bootloader belongs when the file leaves out the empty space before it, as MicroPython's does |
| ESP32 app alone (`ota`, `firmware.bin`) | In place of the app the board starts now. Refused on a board without a partition table |
| Zip of parts | By `flasher_args.json` (ESP-IDF), `manifest.json` (ESP Web Tools), or the names Arduino and PlatformIO use |
| ESP8266 image | At the start |
| UF2 | Through picotool on a Pico, by copying to the drive on other boards |
| HEX | By the addresses in it. An AVR file does not name its chip, so that is asked |
| BIN for STM32 | At the address its vectors allow. When there is more than one, it is asked |
| ELF | Not written: it names the functions in a crash |

Files are checked by their own checksums before they are kept, and again by
SHA-256 before they are written. Downloads are compared with the checksum
their project publishes. MicroPython, CircuitPython and Grbl publish none, and
the page says so.

**Keep** its settings works when the new image has the same partition layout
as the board: the places where settings live are left out of the write. When
the layouts differ the page says they are lost before anything starts.

## Setting it up

```
ddt fly programmer <device>
ddt allow-writes programmer <device>    # a Dev device only
```

It runs the programs that Set Up puts on every device (the flashing station)
and carries none of its own. More, Programs on the Boards page shows which
are there. Without writes it lists the boards and listens to them, and sends
nothing. A board's port restarts an Arduino when it is opened, listening
included: that is how those boards are wired.

Firmware, backups and the history are in `/var/lib/programmer`. It stops
taking new ones when less than 512 MB is left on the device.

## Not from here

- Teensy, Nordic's USB bootloader, Particle, CH32 and SAM-BA boards are named,
  and the page says which program works with them.
- An ESP32 with flash encryption or secure boot is identified and left alone.
- Fuses, eFuses and option bytes are never written.

## For developers

`pretend.py` stands in for the flashing station's programs and `demo.py` for
the boards. The tests use both and need no hardware:

```bash
uv run pytest -q
```
