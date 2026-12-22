# Bus Monitor

Shows what devices say to each other over wires, in words: "Unit 5: voltage
230.1 V" instead of `05 04 14 08 FD`. It reads serial, RS-485, Modbus RTU and
TCP, CAN, J1939, OBD-II, CANopen, GPS, SDI-12, DMX, VE.Direct, MQTT, I2C, SPI,
1-Wire and a device's own frames, explains every fault it finds, and works out
what is on a wire nobody knows anything about. It changes nothing until writes
are turned on for it from the DDT console.

Install it like any DDT tool: `ddt fly bus-monitor <user@device>`. It runs as
`ddt-bus-monitor.service` under the system user `ddt-bus-monitor`, which is in
the `dialout`, `i2c`, `spi` and `gpio` groups and nothing else.

## On the device's screen

`http://<device>:8730/panel`, laid out for a 7 inch touch screen. Everything can
be set up there. With nothing plugged in, Try It With a Demo Meter adds two
simulated Modbus meters, one of which goes wrong now and then.

| Page | What it answers |
|---|---|
| Live | What is on the wire right now? Frames in words, newest first. Scroll back and the list holds its place; Newest catches up. Tap a frame to take it apart: every field explained, its bytes coloured. Values shows each reading once, with a chart on tap. Search, filter, pause, and save as CSV or JSON |
| Sources | What is it listening to? Each source says in words how it is doing. Add Source starts from what is plugged in or from the kind of thing it is, and shows what it hears before it is saved. Pause, change, rename, remove with undo |
| Identify | What is this? Listens to a wire at the usual speeds and says what it carries. Searching for Modbus devices is beside it and says that it sends |
| Faults | What is wrong? Each fault with what it usually means, what to check, how often it comes and the frames around it |
| Send | Writes. Shows the exact bytes, and sends them when the button is held. With writes off it still shows what would go out |
| Library | Register maps and their registers, searchable, frame definitions, and the raw recordings |

A Modbus register nobody has a map for shows by its number. Open its value and
tap Name It: it is read every way devices keep a number, you pick the one that
looks right and give it a name and a unit. The names go into a register map of
the source's own, in the state folder.

### Identify

Identify never sends. On a serial port it waits up to 25 seconds for something
to be said, listens to the same traffic at one line setting after another, and
runs every decoder on what each gave. A setting is right when frames pass their
checksums. It stops as soon as it is sure, says which units are talking and
which register map their values fit, and adds the source with one button. A
port another source is using is borrowed: the source pauses and goes on by
itself. On a CAN interface it tries the bitrates instead, listen-only.

A map marked Likely is a guess from the values (a mains frequency is 45 to 65
Hz, power is voltage times current). Sure means the device's own model register
said so.

### Search for Modbus devices

Asks each unit number for one register, at one line setting or at the usual 16,
and stops at the first setting where anything answered. Only reads are sent
(functions 3, 4 and 43). Do not search a line another master is polling. A
refusal counts as a device being there, except a gateway's own "path
unavailable" and "target failed to respond" (exceptions 10 and 11).

## The web page

`http://<device>:8730/` is the same tool laid out for a computer, and
`http://<device>:8730/configuration` has the same data as tables, uploads and the
register maps and frame definitions as files.

| Page | What it holds |
|---|---|
| Sources | The ports, buses and connections being read, their state and errors, and the serial ports, I2C, SPI, CAN and 1-Wire buses this device has |
| Live | Every decoded frame as it arrives (polled once a second). Pause, filter by source, kind, text or faults only. Export a time range as CSV or JSONL, replay a capture file, download raw captures |
| Faults | Each fault counted per source, with when it was first and last seen |
| Register maps | Modbus register maps, built in or uploaded |
| Frame definitions | Descriptions of a device's own framing and fields, each a decoder |
| Adapters | Which adapter to use for each kind of source on this device (Pi 5, Pi 4, CM5, Zero 2 W or another Linux machine) |
| Writes | Whether writes are on, and the form that sends, with a confirmation |

## Sources

| Type | Reads | Needs |
|---|---|---|
| Serial | RS-232, RS-485, RS-422, TTL UART, at 300 to 4000000 baud | A USB adapter or the Pi's UART. Pick the adapter by its `/dev/serial/by-id` name so a restart does not swap ports |
| Modbus RTU sniff | Another master's RS-485 traffic, without joining the bus | As Serial. Give each unit id a register map and replies are decoded by register name |
| Modbus RTU poll | Registers of one unit, by register map or as a raw range | As Serial. Several polls on one port share one connection, at the same line settings |
| Modbus TCP poll | The same over TCP (a meter, a PLC, an RS-485 gateway) | Its address and port |
| TCP client, TCP server, UDP | Any byte stream. The Modbus TCP decoder reads MBAP frames | An address and port. Listening on a port below 1024 needs root, so use one above |
| CAN and CAN FD | SocketCAN: raw frames, J1939, OBD-II or CANopen | A CAN adapter. The source switches it on at its bitrate (below) |
| I2C | A scan of the bus, or a block of registers from one device every few seconds | `raspi-config`, Interface options, I2C |
| SPI | A block of registers from one device | `raspi-config`, Interface options, SPI |
| 1-Wire | DS18B20 and other sensors through the kernel's w1 driver | `dtoverlay=w1-gpio` in `/boot/firmware/config.txt` and a 4.7 kOhm pull-up |
| MQTT | A topic filter on a broker, as text, JSON or bytes | The broker's address, and a password if it asks for one (below) |
| Demo meters | Two simulated Modbus meters, marked as simulated. Their faults raise no alert | Nothing |

Every field is checked when a source is saved: ports only under
`/dev/serial/by-id`, `/dev/ttyUSBn`, `ttyACMn`, `ttyAMAn` and `ttySn`; buses only
`/dev/i2c-N` and `/dev/spidevN.M`; hosts as an address or a host name; ports 1
to 65535. Each source runs on its own: if one fails, its error shows in its
row and it tries again, with a pause that grows to 30 seconds. The same error
is logged once, not on every try.

**Scan for devices** (on a Modbus poll source, at `/configuration`) reads one register from each
unit id in turn, 1 to 16 by default, and lists the ones that answer. It never
writes. A reply that is an exception still counts as a device being there,
except a gateway's own "path unavailable" and "target failed to respond"
(exceptions 10 and 11), which mean nothing answered behind it. Do not scan a
bus another master is polling.

### CAN

A CAN interface is off until somebody gives it a bitrate. Set one on the source
and the tool switches the interface on itself, listen-only: the controller then
never acknowledges a frame or sends an error frame, so it cannot disturb the
bus. J1939 is usually 250000 or 500000, OBD-II 500000, CANopen whatever the
network uses. Identify finds the bitrate.

Turn Listen Only off to send. The adapter then acknowledges frames, which is
already talking on the bus, so it needs writes on.

Switching an interface on takes `CAP_NET_ADMIN`. The service starts with it,
hands it to a small helper process that can only switch CAN interfaces on and
off (`bus_monitor/canlink.py`), and gives it up in the process that answers web
requests. To manage the interface yourself, leave the bitrate at 0, take the
capability out of the unit and bring it up first:

```bash
sudo ip link set can0 up type can bitrate 500000 listen-only on
```

### MQTT password

Type it with the source on the device's screen. It is kept in
`/var/lib/bus-monitor/passwords.json`, readable by the tool's user only, and no
page can read it back. Or give every MQTT source the same one as a secret:

```bash
ddt secret bus-monitor <user@device> mqtt-password
```

That one lands in `/etc/ddt/bus-monitor.mqtt-password`. Either is read each time
the source connects.

### FTDI latency

An FTDI adapter holds received bytes for up to 16 ms before passing them on.
That is fine for reading, but it blurs the gaps between frames and makes
timing-sensitive replies late. To set it to 1 ms whenever an FTDI adapter is
plugged in, install this rule as `/etc/udev/rules.d/99-ftdi-latency.rules`:

```
ACTION=="add", SUBSYSTEM=="usb-serial", DRIVER=="ftdi_sio", ATTR{latency_timer}="1"
```

Then `sudo udevadm control --reload` and plug the adapter in again.

## Decoders

| Decoder | Reads | Faults |
|---|---|---|
| Raw bytes | Each burst as hex, cut where the line goes quiet | |
| Text lines | One item per line | Bytes that are not text |
| Modbus RTU (sniff) | Requests and replies found by their CRC; registers named by the unit's map | Bytes that fit no frame (noise, wrong baud, collisions), exception replies, the map's fault values and bits, alarms |
| Modbus TCP (MBAP) | Requests and replies paired by transaction id | Headers that are not Modbus TCP, exception replies, map faults |
| NMEA 0183 | GGA, RMC, VTG, GSV and GLL fields; any other sentence as its values | Wrong checksum, no position fix |
| SAE J1939 | Priority, PGN, source and destination; EEC1, ET1, CCVS, fluid levels, power and more by name; long messages put back together | DM1 and DM2 lamps and codes (SPN, FMI with its text, occurrence count), sensor error indicators |
| OBD-II | Mode 01 PIDs (speed, engine speed, coolant, throttle, fuel level, module voltage and others), VIN | Stored, pending and permanent trouble codes (P, C, B, U), check engine lamp, refused requests |
| CANopen | NMT, SYNC, EMCY, PDOs, SDO reads and writes, heartbeat states | EMCY error codes with the error register, SDO aborts |
| SDI-12 | Commands and replies, identification, measurement values | CRC errors after the C commands |
| DMX512 | Start code and channel values; RDM headers | More than 512 slots, RDM checksum |
| Victron VE.Direct | Text blocks: voltages, currents, charger state | Checksum, charger error codes, alarms |
| Frame definitions | Whatever the definition describes | Checksum, end bytes, length, the definition's fault values and bits |

**DMX512 and USB adapters.** A DMX frame begins with a break, which a USB
serial adapter does not report. On a live port, frames are cut where the line
goes quiet, which works only when the controller leaves a gap between frames
longer than the adapter's latency (set the FTDI latency to 1 ms, above).
Captures with one frame per line of hex decode exactly.

## Frame definitions

A TOML file describes a device's frames: start and end bytes, a length field
or a fixed length, the checksum (sum8, xor8, LRC, CRC-8 with its polynomial,
initial value and final XOR, CRC-16/MODBUS, CRC-16/CCITT) with the bytes it
covers and where it sits, and the fields with their offset, type, scale, unit,
names for values and the values or bits that mean a fault. Two examples are
built in: a Balboa-style spa bus (7E framed, a length byte, CRC-8 polynomial
0x07 with 0x02 in and out) and a sync, length and CRC-16 pattern to copy.
Download one from the Frame definitions page, change it, and upload it. The
full format is at the top of `bus_monitor/decoders/custom.py`.

## Register maps

The maps in DDT's benchkit are built in; more can be uploaded on the Register
maps page (format `ddt-register-map/1`, at most 256 KB). They are checked when
uploaded and kept in the state folder.

## Writes

The tool only reads until writes are turned on for it on this device, from the
DDT console (Allow writes, on a Dev device only) or with `ddt allow-writes`.
The header shows Read only or Writes on, with when and by whom. Even with
writes on, every send first shows exactly what will go out (the bytes, the
frame, or the registers and their raw values) and needs a second press within
a minute. Turning writes off takes effect at once.

What needs writes: bytes on a serial port or socket, CAN frames, OBD-II
requests, Modbus register and coil writes, I2C writes and SPI transfers.
Modbus writes to a mapped register are refused outside the map's minimum and
maximum, and to registers the map marks read only. A CAN frame on an identifier
another device is sending at that moment takes a second yes: with two senders on
one identifier the receiver sees both values in turn. Reading, polling and
scanning never need writes.

Requests from a page on another site are refused (403).

## Log and export

The launcher's tile shows how many sources are running and what is wrong
(`/api/summary`). A fault, or a source that stops working, is an alert until it
has been quiet for ten minutes.

Every item is kept in SQLite in `/var/lib/bus-monitor/bus.db` for 14 days. The
latest values and their charts are kept in memory, and start afresh with the
tool.
Frames are logged at most 200 a second per source; faults are always logged.
Both are settings in `/etc/ddt/bus-monitor.env`:

```
BUS_KEEP_DAYS=14
BUS_MAX_PER_SECOND=200
```

Export a time range from the Live page as CSV or JSONL. Sources with Keep a
raw capture on also write every byte to `/var/lib/bus-monitor/captures/`, up
to the size limit set on the source; the older half is kept as `.1`.

## For machines

`GET /api/v1/status` and `GET /api/v1/events?since=<id>` take a bearer key.
`ddt fly` sets it from `DDT_TOOL_KEY`, and the device keeps only its SHA-256,
in `/etc/ddt/bus-monitor.keyhash` (or as `DDT_KEY_SHA256` in
`/etc/ddt/bus-monitor.env`). With no key set
they answer 503; with a wrong one, 401.

```bash
curl -H "Authorization: Bearer $BUS_KEY" http://192.0.2.20:8730/api/v1/status
```

`/healthz` answers `{"ok": true, "version": "..."}` without a key.

## Development

```bash
cd tools/bus-monitor
uv run pytest -q
uv run python -m bus_monitor --port 8730      # state in ./state
```

The tests need no hardware: serial ports are fakes and a pseudo terminal, the
line Identify listens to is bits in time read at the wrong and the right speed
(`uart` in `tests/conftest.py`), Modbus TCP is a pymodbus test server, CAN is
python-can's virtual bus, and I2C, SPI and 1-Wire are fakes over a folder laid
out like `/dev` and `/sys`.

| Module | What it does |
|---|---|
| `words.py`, `explain.py`, `faulthelp.py`, `plain.py` | Frames in words, frames taken apart, what faults mean, how a source is doing. The screen shows their text as it is |
| `readout.py` | Rates, shares and the latest values, in memory |
| `identify.py`, `scan.py`, `match.py` | Listening, searching, and fitting register maps |
| `preview.py`, `naming.py` | Trying a source out before it is saved, and naming a register |
| `static/panel*.js` | The device's screen, one file for each page, on DDT's touch kit |

`benchkit` is a link to DDT's shared library; DDT's bundle copies it in as
files. The interface kit is UIBroker, vendored in `bus_monitor/static/uibroker`;
upgrade it with
`python3 ~/code/UIBroker/scripts/install.py tools/bus-monitor/bus_monitor/static --py tools/bus-monitor/bus_monitor`.
