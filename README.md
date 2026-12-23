# Dan's Dev Tools (DDT)

A web console for bench tools: small services and firmware that go onto a
Raspberry Pi, a server or an ESP32 when a job needs them, and come off again
when it is done. 23 tools come with it, and you can add your own.

> **For hobby use only.** DDT is provided as is, with no warranty. Use it only
> in ways the law allows, on equipment you own or may work on. The maintainer
> is not responsible for damage from it or from modules made by others. Read
> the [notice](DISCLAIMER.md) first.

## Quick start

On a Raspberry Pi, or a server with 64-bit Debian or Ubuntu:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/Syracuse3DPrintingOrg/DansDevTools.git
cd DansDevTools
./install.sh
```

It asks for a password, installs the console and every tool that suits the
machine, and prints the address to open. Add more Pis, servers and ESP32
boards from there with Add Device.

| Guide | For |
|---|---|
| [Installation](docs/INSTALL.md) | A Pi, a server, both together, or Docker; signing in; settings |
| [Modules](docs/MODULES.md) | Making a tool of your own and sharing it |
| [Hardware](docs/hardware.md) | Which adapter for which protocol |
| [Contributing](CONTRIBUTING.md) | Changing DDT itself |

## What it does

- Every device in one row at the top: role (Dev or Production), online or
  offline, what it is running.
- A device page with its model, OS, uptime, memory, storage, temperature,
  power (under-voltage and throttling on a Pi), network interfaces, USB
  devices, displays, configuration, attached add-ons and its tools.
- Tools are installed, started, stopped, updated and removed from the page,
  over SSH. ESP32 firmware is flashed over the air with ESPHome's uploader.
- A tool can be installed and left stopped. Tools that need the same thing
  (the screen, a serial adapter, a capture card) never run together:
  starting one stops the other.
- A running tool opens directly on the device, or full screen inside the
  console, behind the console's password.
- An add-on library: capture cards, serial adapters, screens and sensors,
  with where each is kept and which device it is attached to. A tool lists
  the add-ons it needs, and the device page says whether they are plugged in.
- Production devices are watched, never changed.
- Built-in tools any site can use: a bus monitor (serial, RS-485, Modbus,
  CAN, I2C, SPI, 1-Wire, TCP, MQTT, with decoders and faults highlighted)
  a power monitor (INA2xx boards, current clamps, smart plugs, Home
  Assistant, IoTaWatt, UPSes, Modbus meters, supplies and inverters), and a
  workbench page that switches a bench's tools, plugs, lights and supply
  through Home Assistant, with their shut-off timers.
- A catalog tool can put its page full screen on a device's own screen
  (`kiosk` in its manifest): cage and Chromium on Raspberry Pi OS Lite.
- A Hardware page: which adapter to use for each protocol on each kind of
  tester, and whether one is in the add-on library.
- Tools that live in other repositories are built from their git address
  and branch, and the console shows when a repository has moved on.

## How it fits together

| Part | What it is |
|---|---|
| `ddtlib/` | Tool manifests, bundles and the SSH steps. Standard library only |
| `ddt` | The command line: install a tool on a device by hand, or publish tools to the console |
| `console/` | The console: FastAPI, server-rendered pages, SQLite |
| `install.sh`, `compose.yaml` | Installing the console on a machine, or in Docker |
| `deploy/` | The Dockerfile, sending an image to another host, and a timer for `ddt sync` |
| `tools/` | DDT's built-in catalog: the launcher, the bus monitor, the power monitor, the workbench, the media controller and the Stream Deck |
| `sitepanel/` | The relay behind the PrintCorral and Home Assistant screens |
| `benchkit/` | What the built-in tools share: register maps, codecs, the Home Assistant connection, the writes switch |
| `ddtlib/hardware.toml` | Testers, protocols and adapters, for the Hardware page and the tools |
| `examples/catalog/` | An example catalog: one complete tool and three manifests to copy from |

A **catalog** is a folder with `tools/<name>/tool.toml` in it, usually a
repository of its own. DDT has one of its own, `tools/` here, with the
built-in tools; a site's catalog is read after it, so a site tool with the
same name replaces a built-in one. Tools are published to the console with
`ddt publish`; the console keeps the last ten builds of each.

Put the tool's logo beside its `tool.toml` as `icon.svg` (square, 64 KB at
most). The launcher shows it on the tool's tile, also for a tool whose code
is in another repository. Use the same drawing for the page's favicon.

## Built-in tools

| Tool | Port | What it does |
|---|---|---|
| [launcher](tools/launcher/README.md) | 8700 | The device's home screen: a tile for every installed tool, each opened full screen with a touch and a Home button back, and job folders that gather what the tools save into one report. While it is installed, other tools' pages open inside it |
| [bus-monitor](tools/bus-monitor/README.md) | 8730 | What is on the wire, in words: serial, RS-485, Modbus RTU and TCP, CAN, GPS, I2C, SPI, 1-Wire, TCP, UDP and MQTT, with faults explained and unknown lines identified |
| [power-monitor](tools/power-monitor/README.md) | 8740 | Live power from INA2xx boards, current clamps, smart plugs, Home Assistant, IoTaWatt, NUT, Modbus meters, bench supplies, SunSpec inverters and VE.Direct, set up by touch, with charts, costs, alarms, battery time left and a supply panel. Tests USB chargers and cables (FNIRSI, POWER-Z) and batteries (Atorch DL24), and shows a multimeter (OWON, UNI-T) across the bench |
| [workbench](tools/workbench/README.md) | 8760 | Bench controls through Home Assistant on one fast page: tools with their shut-off timers, plugs, lights, scenes, a bench supply and Bench Kill, full screen on the device's own screen when one is connected |
| [printcorral](tools/printcorral/README.md) | 8791 | The kiosk screen of a PrintCorral server elsewhere on the network, on the device's own screen |
| [bambuddy](tools/bambuddy/README.md) | 8793 | The print panel of a Bambuddy server elsewhere on the network, on the device's own screen: each 3D printer, its filament and the next job |
| [media](tools/media/README.md) | 8810 | A media controller through Home Assistant: what is playing, a volume dial to turn on the screen, and playlists and albums to pick from |
| [network](tools/network/README.md) | 8820 | A handheld network tester: a check from the cable to the internet, the devices on the network, AutoTests with your own limits, the switch port and its VLANs, switches over SNMP, performance tests, packet capture, pings, paths and speed tests, and lookups. USB network adapters become test ports |
| [header](tools/header/README.md) | 8830 | Pins and Buses: the 40-pin header of a Raspberry Pi, with what each pin does, what goes where, I2C parts and their readings, temperature probes, flash chips, signals measured and made, and a logic analyzer |
| [map](tools/map/README.md) | 8840 | A map that works offline, with transmitters, towers and aircraft, antenna bearings, satellite passes and the weather |
| [reference](tools/reference/README.md) | 8850 | Calculators, converters, pinouts and tables for the bench, with a search that answers, timers and notes. Needs no network |
| [programmer](tools/programmer/README.md) | 8860 | Board Programmer: identifies, backs up, installs and listens to ESP32, Arduino, Pico and STM32 boards, one at a time or a whole stack |
| [thermal](tools/thermal/README.md) | 8940 | Thermal Camera: a live picture with temperatures, the part of a board that gets hot first, a watch with alarms, recordings and reports, from an MLX90640, MLX90641, AMG8833, MLX90614, a USB camera or a FLIR C5 |
| [devices](tools/devices/README.md) | 8870 | Smart Devices: finds, sets up, updates, backs up and labels Wi-Fi smart home devices, and browses MQTT |
| [usb](tools/usb/README.md) | 8880 | USB and Drives: what is plugged in and whether it is any good, a tester for cards and sticks, and images onto and off them |
| [nfc](tools/nfc/README.md) | 8900 | NFC Tags: reads, writes, copies, protects and locks NFC tags with a PN532 reader, one at a time or a whole stack from a list |
| [remote](tools/remote/README.md) | 8910 | Infrared Remotes: reads, learns, sends and tests remote controls, and moves them to ESPHome, Home Assistant, Tasmota and Flipper Zero |
| [antenna](tools/antenna/README.md) | 8920 | Antenna Analyzer: antennas, cables, filters and parts with a NanoVNA or LiteVNA, and a spectrum with a tinySA, in plain words |
| [vehicle](tools/vehicle/README.md) | 8950 | A scan tool for cars: is it healthy, codes in plain words, inspection readiness, live values and charts, the modules' own codes, the CAN bus with find the signal, and a history and report for each car |
| [camera](tools/camera/README.md) | 8890 | Inspection Camera: a USB microscope or webcam to look closely, measure, compare with a good board, read labels and markings, and keep pictures and inspection records |
| [scope](tools/scope/README.md) | 8930 | Oscilloscope: one button that finds the signal and says what it is, triggers, cursors, measurements, a spectrum, guided tests, decoding and masks, from a Hantek 6022BE or its relatives, and Rigol and Siglent scopes on the network |
| [home-assistant](tools/home-assistant/README.md) | 8792 | Home Assistant's dashboards on the device's own screen, from a server elsewhere on the network |
| [stream-deck](tools/stream-deck/README.md) | 8770 | An Elgato Stream Deck or Stream Deck Module with 6, 15 or 32 keys as the device's key panel: a key for each tool, each tool's own keys (the workbench's switches, lights, scenes and a held Bench Kill), an editor for all of them, following the launcher's screen |

The bus monitor, the power monitor, the workbench and the media controller only read until writes are turned on for them on a Dev device (Allow
Writes on the device page, or `ddt allow-writes`), and even then a
write to a device on the bench is confirmed in the tool's page. Production devices never get the
switch. Register maps live in `benchkit/maps/`, one TOML file per device
model; a map or a frame definition can also be uploaded in a tool's page.

## Device screens

A device with a touch screen and the launcher works like a phone. Its tools
share one look and one set of habits:

| The finger does | What happens |
|---|---|
| Taps a tile | The tool opens. Home at the bottom brings the tiles back |
| Pulls down from the top edge | A panel with brightness, light or dark, a picture of the screen, the last tools, notifications, Files, Settings and Power |
| Swipes in from the left edge | Back |
| Swipes sideways on a tool | Its next page |
| Pinches or drags a chart | Zooms and moves it. A double tap shows everything |
| Holds a tile or a row | A menu for it |
| Taps a text box | The keyboard comes up, on every page the screen shows |

Themes and finishes are picked once, in Settings, for every tool. The parts
the tools are built from, and the rules for a screen, are in
[benchkit/touch](benchkit/touch/README.md).

## Tool manifests

[Modules](docs/MODULES.md) is the guide to making one. This is the reference.

```toml
name = "serial-monitor"            # lower case, digits, dashes
version = "1.2.0"                  # the module's own version
author = "Your Name"
license = "MIT"                    # an SPDX name
homepage = "https://github.com/example/serial-monitor"  # where it lives
title = "Serial bus monitor"
description = "Listens on a USB RS485 adapter and shows what arrives"
kind = "pi"                        # pi (default) or esp32
port = 8095
health = "/healthz"                # must answer 200
health_says = "ok"                 # optional: text the answer must contain
claims = ["screen", "usb-serial"]  # held exclusively while running
needs = ["screen"]                 # what the device must have: screen, gpio (a Raspberry Pi), or a feature named on the device

kiosk = "/?layout=kiosk"           # optional: show this page full screen on the device's screen
home = false                       # optional: this tool is the device's home screen (the launcher); needs kiosk
deck = "/api/deck"                 # optional: where the Stream Deck reads this tool's keys
summary = "/api/summary"           # optional: a status line for its tile, and its alerts
map = "/api/map"                   # optional: points for the Map tool, as GeoJSON
panel = "/touch"                   # optional: the page the launcher opens, for a [source] tool with a touch page
category = "Buses"                 # Measure, Buses, Radio, Network, Machines, Home, Reference or System
udev = false                       # optional: install deploy/<name>.rules for the USB devices it opens

# For ESP32 firmware, port is optional: the firmware's own web page.

[[accessories]]
name = "USB RS485 adapter (FTDI)"
usb = "0403:6001"                  # optional: the console and the launcher see it plugged in, and offer this tool
usb_class = ""                     # optional, in place of usb: any device of a USB class, such as "08" for storage
note = "Ground and the two data wires only."
```

Three kinds of tool:

| Kind | Where the code is | How it is installed |
|---|---|---|
| Catalog tool | `tools/<name>/` beside the manifest: a uv project with `deploy/<name>.service` | Copied to `/opt/ddt/<name>`, `uv sync`, run as system user `ddt-<name>` under `ddt-<name>.service` |
| Tool from another repository | `[source]`: the repository (a folder beside the catalog, or under `DDT_CODE_DIR`), the files to take, the install command and the units | Files copied to `/opt/ddt/<name>`, owned by the SSH user, then the install command runs there |
| ESP32 firmware | `[firmware]`: the ESPHome configuration | `ddt build` compiles and publishes the image; the console flashes it |

`examples/catalog/tools/` has one of each. A `[source]` tool with
`git = true` is sent as a clean clone of the repository, for installers that
want a checkout.

### Where a tool from another repository comes from

```toml
[source]
repo = "bus-project"                                   # the folder beside the catalog
git_url = "https://github.com/example/bus-project.git" # where it is fetched from
ref = "main"                                           # a branch or a tag
```

| Command | Reads |
|---|---|
| `ddt fly`, `ddt stage` | The local folder when there is one, working tree included, so changes can be tried on the bench. `--from git` to use the repository instead |
| `ddt publish`, `ddt sync` | The commit `ref` names at `git_url`, from a cached clone under `~/.cache/ddt/git` (`DDT_CACHE_DIR`). Nothing uncommitted gets in. `--from local` to send the folder |

A source with only `repo` keeps working as before. A source with only
`git_url` needs no folder at all. The git address carries no credentials:
private repositories use the dev machine's own git sign-in.

### Writes and secrets

```toml
writes = "Sends bytes on a serial port, writes Modbus registers and sets supply outputs."
secrets = ["mqtt-password", "ha-token"]
```

`writes` says what turning writes on allows. The console shows Allow Writes
for the tool on a Dev device; it writes `/etc/ddt/<tool>.allow-writes`,
which the tool reads before every write. Removing the tool turns writes
off again. `secrets` names what the tool reads from `/etc/ddt/<tool>.<name>`
(mode 640, root and the tool's user). They are written with `ddt secret`,
which reads the value from stdin, so it never appears in a command line or
the console.

In `[source]`, `units` are every unit the tool owns (Stop turns them all
off) and `start` the ones Start turns on. The first unit in `start` is the
tool's own service: the tool counts as running only while that one is.
The others, such as a kiosk on the screen, may be shared by several tools
that claim the same thing.

## Requirements

- Console: a Raspberry Pi or a server with systemd, or Docker (see
  [Installation](docs/INSTALL.md)). It reaches devices over SSH and ESPHome
  OTA, so it must be able to open connections to them.
- Command line: Python 3.11 or newer, `ssh`.
- Devices: Debian 12 or 13 (Raspberry Pi OS included), a login with
  passwordless sudo, internet access for the first install of a catalog tool
  (it installs uv). ESP32 boards run ESPHome with the `esphome` OTA platform.

## Command line

```bash
export DDT_CATALOG=~/code/my-bench-tools
./ddt list
./ddt fly serial-monitor pi@bench-pi.local -i ~/.ssh/bench_key
./ddt stage serial-monitor pi@bench-pi.local     # installed, left stopped
./ddt status serial-monitor pi@bench-pi.local
./ddt land serial-monitor pi@bench-pi.local

./ddt setup pi@bench-pi.local                    # the flashing station (the first install does this too)
./ddt flash-usb pi@bench-pi.local /dev/ttyUSB0 firmware.ota.bin
./ddt built-in pi@bench-pi.local /dev/serial/by-id/usb-... --name "Radio receiver" --tool sdr-monitor   # never flashed by accident
./ddt built-in pi@bench-pi.local                 # list them; --remove ID takes a mark off
./ddt screen pi@bench-pi.local --rotate 180

./ddt allow-writes serial-monitor pi@bench-pi.local   # Dev devices only
your-secret-store-command | ./ddt secret power-monitor pi@bench-pi.local ha-token

export DDT_CONSOLE=https://ddt.example.com DDT_PUBLISH_KEY=...
./ddt publish --all
./ddt build sensor-firmware                      # compiles with esphome, then publishes
./ddt check                                      # each tool: published commit and its repository's head
./ddt sync                                       # tell the console, publish what it asked for
./ddt new soil-probe --title "Soil Probe"        # start a module of your own
./ddt check-module soil-probe                    # what it lacks
./ddt pack soil-probe                            # one file to share, for the console's Add Module
./ddt share-check --all                          # LAN addresses, home folders, keys or emails in a bundle
./ddt hardware --addons seed/addons.json --markdown > docs/adapters.md
```

### Following repositories

The console never clones anything and holds no git credentials. The dev
machine does that work with `ddt sync`, on a timer:

1. It reads the head of every tool's branch or tag and reports it. The tool
   page then says Up to date or Newer commits, and the overview has a
   Source column.
2. Publish Update on a tool's page leaves a request. The next `ddt sync`
   builds that tool from git and publishes it, then marks the request done.
   Devices keep their build until Update is pressed on them.
3. `ddt sync --outdated` publishes every tool whose repository moved on,
   without waiting to be asked.

`deploy/ddt-sync.service` and `deploy/ddt-sync.timer` are user units for
the dev machine that run it every 15 minutes; `deploy/ddt-sync.env.example`
lists what they need.

A tool with an MCP endpoint (`mcp`) or a machine API (`api`, a path prefix)
takes its bearer key from `DDT_TOOL_KEY` during `fly`. Only the key's SHA-256 is written to the device, at
`/etc/ddt/<name>.keyhash`.

The console's own API, for scripts and inventory imports, takes the same
publish key:

| Call | Does |
|---|---|
| `PUT /ddt/api/v1/tools/<name>` | Save a manifest (TOML body) |
| `PUT /ddt/api/v1/tools/<name>/bundle?repo=&commit=&dirty=&built=&remote=&ref=&from=` | Save a build (tar.gz, or an ESP32 `.bin`) |
| `GET /ddt/api/v1/tools` | Every tool, its catalog, its newest build and what its repository's head was |
| `PUT /ddt/api/v1/tools/<name>/upstream` | Report a repository's head (JSON: remote, ref, head, error) |
| `GET /ddt/api/v1/requests` | Publish requests made on the console's pages |
| `POST /ddt/api/v1/requests/<id>` | Mark one done or failed (JSON: state, note) |
| `POST /ddt/api/v1/devices` | Add or update devices (JSON list, the device form's fields) |
| `POST /ddt/api/v1/addons` | Add or update add-ons by name (JSON list). `adapter` names the kind from `ddtlib/hardware.toml` |
| `GET /ddt/api/v1/status` | Every device, its tools and their state |

## Flashing station

Every Pi is a flashing station, so a board plugged into any of them can be
flashed from the console. `ddt setup`, the console's Set Up button on a
device's I/O tab, and the first install on a device all apply the same set:

| Part | What it is for |
|---|---|
| esptool, mpremote (pinned, in /opt/ddt/station) | ESP32 and ESP8266; MicroPython boards |
| avrdude | AVR boards over serial or a USBasp |
| dfu-util | boards in USB DFU mode |
| openocd | SWD and JTAG through ST-Link, CMSIS-DAP, the Raspberry Pi Debug Probe or an FTDI adapter |
| stm32flash, picotool, flashrom | the STM32 serial bootloader, RP2040 and RP2350, SPI flash chips |
| picocom, i2c-tools, can-utils, usbutils | a serial console, I2C, CAN and USB checks |
| Groups and udev rules | the login user in dialout, plugdev, i2c, spi and gpio; raw USB access for common probes and boot modes |
| ModemManager off, brltty removed | both grab new serial ports and break a flash |

A device's I/O tab in the console lists the serial ports it sees by their
stable `/dev/serial/by-id` names, and Flash over USB writes a published ESP32
build to the board on one of them. A factory image (`firmware.factory.bin`)
goes on a blank board; an app image goes after the bootloader of a board that
runs ESPHome already. The same tab switches the Pi's I2C, SPI,
serial port and 1-Wire with raspi-config, turns the screen, and restarts the
device. Production devices show all of it read only.

## A device in the console

A device's Home is laid out as its own screen is: the same sections, logos and
the line each tool says of itself, read again every few seconds. Beside the
tiles are what the screen shows now, the device's notifications and what is
plugged into it, with the tools for it. A tile's menu puts the tool on the
device's own screen, restarts or stops it, and shows its log. Files has what
tools saved there. Most of this comes from the launcher; without it the tiles
still carry the tools' status lines.

A tool opens at `/ddt/view/<device>/<tool>`, on its page for a computer. Touch
Panel switches to the page the device's own screen shows.
Tools that answer on the device alone (`home-assistant`, `printcorral`, `bambuddy`) are
checked over SSH and seen on the Screen tab.

The tool is served from `/open/<device>/<tool>/`. Tools write absolute paths
(`/api/state`, `/static/app.css`), the same ones in every tool, so the console
puts them under that address in the page it sends, and `static/open.js` does
the same for what the page's scripts ask for. A request that still arrives
without its tool is redirected, by the page that made it, or else to the tool
opened last in that browser. WebSockets and streamed responses (MJPEG) pass
through. The proxy reaches only devices and ports the console knows. A tool's
page shares the console's origin there, so only open tools you trust.

## Hardware

`ddtlib/hardware.toml` lists the kinds of tester (Pi models, a Linux PC,
ESP32 boards), the protocols, and the adapters that carry each protocol on
each tester, with notes from the parts' datasheets. Meters, supplies and
plugs are listed as devices: what is read, not how. The console's Hardware
page draws the matrix and marks each adapter stocked when an add-on names
it, and lists the ones there are none of. [docs/hardware.md](docs/hardware.md)
is the same matrix without stock. Add an adapter to the file when a site
starts using a new one.

## Tests

```bash
cd console && uv run pytest -q
cd tools/bus-monitor && uv run pytest -q
cd tools/power-monitor && uv run pytest -q
```

In a fresh clone, turn on the repository's git hooks first:

```bash
git config core.hooksPath .githooks
```

## Licence and credits

DDT is under the [MIT License](LICENSE). It is built on the work of many
projects, named with their licences in [THIRD_PARTY.md](THIRD_PARTY.md) and on
the console's About page. The [notice](DISCLAIMER.md) says how DDT is meant to
be used. Security problems: [SECURITY.md](SECURITY.md).
