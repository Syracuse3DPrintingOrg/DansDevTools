# Power Monitor

Shows and logs power from many sources together: current sensors on the
tester's I2C pins, meters and supplies on Modbus, inverters, smart plugs,
Home Assistant, MQTT and a UPS. Each reading is charted, checked against
alarm limits and kept for 30 days, with CSV export. Bench supplies can also
be set, once writes are turned on.

With a USB power tester it says what a charger gives, whether a cable is any
good, and how much a phone took. With a multimeter on a cable it shows the
reading across the bench, and sorts parts. With an electronic load it tests
what a battery still holds.

| Address | What it is |
|---|---|
| `/panel` | The device's own screen, for a finger. Everything is set up and used there, and it works in a browser too |
| `/` | The same pages laid out for a computer |
| `/configuration` | Every source, setting and register map as tables, for a computer |

Both read the same settings and the same history. Neither has a sign-in of its
own: they are for the bench LAN, or opened through the DDT console.

## The screen

| Page | What it answers |
|---|---|
| Now | What is it drawing? The total, then a card for each source with its last quarter hour and what stands out: a load that came on, more than usual, over a limit, no answer and why. A tap opens the source: every reading, its chart, energy and cost, highest and lowest, alarms |
| Chart | Any readings together, from 15 minutes to 30 days. Pinch and drag to look closer, tap to read a moment, Compare for two markers with the difference and the energy between them. Exports a table or a picture |
| USB | What is this charger giving? Volts, amps and watts a hundred times a second, and the kind of charging in words. Is This Cable Any Good, How Much Did It Take, and Compare Chargers |
| Meter | A multimeter's reading as large as the screen, with hold, lowest and highest, the change from a zero, green or red by limits with a tone, and Sort Parts |
| Supply | A bench supply's front panel: volts and amps, settings and presets, output on and off, a timer, and a log of runs |
| Battery Test | Is this battery still good? An electronic load empties it to its cut-off voltage: ampere hours, watt hours, resistance, and the curve beside the last test |
| Sources | What is read. Add Source looks round first, then asks only what is missing, and shows the live reading before anything is kept. Rename, change, pause, and remove with undo |
| Alarms | "Tell me when it goes over 15 W": the limits, what is in alarm now, and what happened, in words. Alarms are notifications on the device whichever tool is open |

With nothing connected, Try It With Demo Readings adds six simulated sources: a
plug and a battery with a day of history, a supply, a USB tester, a multimeter
and a battery tester. `/panel?demo=1` offers the same. The last three run the
real drivers on pretend devices, so everything on their pages can be tried, and
their hours pass in a minute. They are marked as simulated everywhere, are left out of
the total once something real is read, and take their history with them when
they are removed.

### What it can find

| Where | How |
|---|---|
| Testers and meters on USB | Known by their USB id, and shown within a few seconds of being plugged in. The first page offers them too. Nothing is opened to find out |
| I2C pins | Reads the identity registers at 0x40 to 0x4F on bus 1 and on USB I2C adapters, and names the chip |
| USB serial adapters | Lists what is plugged in. Only when you ask it to, it opens one and asks the meters, supplies and loads it knows for a reading, at each one's speed. It never writes to a register |
| Network | Shelly, Tasmota, ESPHome and IoTaWatt devices that announce themselves over mDNS. For the rest, one address is asked everything at once |
| Home Assistant | Its power, voltage, current and energy sensors, put together by device, with the `ha-token` secret |
| UPS | NUT on the device itself, or at an address |

### Totals, cost and batteries

The total adds up what draws power: plugs, meters and current sensors.
Inverters, chargers, supplies, a UPS and batteries are left out. Settings
changes what counts, for a plug behind a meter that already counts it, and
holds the price per kWh.

Say that a source is a battery and it shows how long it has left. With the
capacity, and a tap on It Is Full Now, that comes from the charge taken out.
Without, it comes from how fast the voltage falls, which is the most it can be:
every battery falls faster near the end.

### Inrush

Capture Inrush, on a source with an INA219, INA226, INA228, INA237 or INA238,
reads the shunt about a thousand times a second for one second after the
current jumps, and shows the peak, when it came and how long it took to
settle. The chip's averaging is off meanwhile, and its ordinary readings pause.
A source read at least three times a second also logs the highest reading in
the first second of each load by itself.

## USB testers, multimeters and loads

### What to get

The empty pages list the same, with prices from December 2026.

| For | Device | About | Connects as |
|---|---|---|---|
| USB | FNIRSI FNB58 | $40 to $60 | HID, 2e3c:5558 |
| USB | FNIRSI FNB48P, FNB48S | $30 to $50 | HID, 2e3c:0049 |
| USB | FNIRSI FNB48; C1, FNAC-28 | $15 to $35 | HID, 0483:003a; 0483:003b |
| USB | ChargerLAB POWER-Z KM003C | $80 to $110 | HID, 5fc9:0063 |
| Meter | OWON XDM1041, XDM1241 | $100 to $190 | a CH340 serial port, 115200 baud |
| Meter | UNI-T UT61E+, UT61B+, UT61D+, UT161 | $70 to $105 | HID, by its cable: 10c4:ea80, 1a86:e429 or 1a86:e729 |
| Meter | any SCPI meter with `FUNC?` and `READ?` | | network or serial |
| Battery Test | Atorch DL24, DL24P | $40 to $90 | the older kind a CH340 serial port, 9600 baud; the newer HID, 0483:5750 |

Not read: the KM002C and KT002, AVHzY CT-3 and Shizuku testers (their link to a
computer is not documented; what there is needs a script on the tester), the
FNB38 (no port for it), and the UT61E without the plus.

### The USB page

A FNIRSI tester does not say which kind of fast charging was agreed. The page
works it out from the voltage and from D+ and D-, and says when it is only the
most likely. A KM003C also reads the CC pins, which tell what a USB-C charger
offers at 5 V.

**Is This Cable Any Good?** takes the voltage at the charger with something
drawing, then through the cable. The difference over the current is the
cable's resistance, both ways and with its plugs. The charger's own sag is
taken off when it was seen with nothing drawn. The verdict is by the USB-C
specification: at the most a cable is made for it may lose 0.5 V in the supply
wire and 0.25 V in the return.

| Up to | Verdict |
|---|---|
| 150 mΩ | Fine for 5 A |
| 250 mΩ | Fine for 3 A, not for 5 A |
| 375 mΩ | Fine for 2 A, not for 3 A |
| 750 mΩ | Good for 1 A at most |

**How Much Did It Take?** counts in the service at the tester's full rate. A
charge is over when it takes under a twenty-fifth of its most for a minute, or
is unplugged; a power bank is, when it switches off. Two counts under one name,
a power bank charged and then used up, give what comes back out.

### What is stored

A tester sends 100 samples a second, which would be 26 million rows a day.

| Where | What | How long |
|---|---|---|
| In memory | every sample: volts, amps, D+, D- | 10 minutes; Pause and pinch to look, or export them |
| The log | one average a second for each reading, and only when it moved by 0.2 percent, or every ten seconds | 30 days |
| The log | the lowest voltage and the highest current of a second, when they stand out from its average | 30 days |
| `gear.json` | cables, chargers and counts that were kept, 60 of each, and the meters' limits | until removed |
| `battery-tests/` | a file for each battery test with its curve, the newest 100 | until removed |

### The Meter page

What a multimeter is set to decides what its reading is called, so one source
has a line on the chart for each function it was used in. An OWON can be set
from the page, with writes on. Its front buttons are never locked, and the page
follows them. Hold, Relative, Limits and Sort Parts are done here and change
nothing on the meter.

Sort Parts judges each part once, when three readings in half a second agree
within half a percent, and waits for a gap before the next: an open line on
ohms, or next to nothing on farads and volts.

### Battery tests

With writes on, New Test sets an Atorch load to a constant current, after a
confirmation and a held button. It ends at the cut-off voltage, watched here
about twice a second: the newer DL24 shows a cut-off and does not obey it.

The load is switched off, and the test paused with its count, when

- no page of this tool has been on a screen for a minute and a half (another
  tool was opened, the browser was closed, the network is gone),
- the tool is stopped or restarted. After a crash the next start switches it
  off first,
- writes are switched off,
- the load gets to 85 °C, draws something else than was set, switches itself
  off, or stops answering. A load that cannot be reached is told again every
  second, with an alarm to take the battery off.

Go On picks a paused test up, after another confirmation. The load's own time
limit is set as well, to half again what the label promises, for when this
device is gone. A load that a test switched on is always switched off again,
also when writes have just been turned off: it finishes what they allowed.

A source starts with 10 A and 100 W at most. The load's maker allows 20 A, and
150 W under 36 V, 60 W to 80 V, and 45 W above.

### The first hour with each

Everything here was built from other people's notes and tried on fakes of the
devices. On the day one arrives, check in this order.

**Any HID device** (FNIRSI, POWER-Z, UNI-T cable, newer DL24)

1. Install the tool, so its udev rule is there, then plug the device in.
   `ls -l /dev/hidraw*` shows the group `ddt-power-monitor` on one of them.
2. The first page offers it by name within ten seconds. If not, compare its id
   in `lsusb` with `power_monitor/hid.py`.
3. Pull it out and plug it into another port. Its card says that it was
   unplugged, and reads again within ten seconds.

**A FNIRSI tester**

1. Volts, amps and temperature against its own screen.
2. The live chart for five minutes without a gap. With an FNB58 note the
   firmware version: 0.68 is the one that has to be asked after every packet.
3. Pause the source and resume it, ten times. Its own screen must not freeze.
4. A charger that does Quick Charge and one that does Power Delivery: is the
   line on top right, or at least careful?
5. One cable twice. The two results should be within 10 mΩ.

**A KM003C**

1. Volts and amps against its screen, and the CC voltage with a USB-C charger.
2. That it does not restart while it is read. It has been seen to when asked
   for more than its readings over HID, which this tool never does.

**An OWON XDM**

1. Sources, Add Source, tap its adapter, Try the Ones This Tool Knows.
2. Each function by its own buttons: name, unit and digits against its
   display. Diode and continuity above all, which old firmware mixes up.
3. Change from volts to ohms while the page is open. No reading of the old
   function may show in the new unit.
4. With writes on, set each function from the page.

**A UT61E+**

1. Hold its USB button until an S shows, then add the cable.
2. Its name on the source's page, then each position of its dial.
3. With a CH9329 cable (1a86), whether it answers at once.

**An Atorch DL24**

1. Without a battery: does it show, and which kind is it?
2. Volts of a cell against a multimeter. Use both pairs of its wires.
3. A test at 0.5 A with a cut-off a little under the resting voltage, so it
   ends within minutes. Does the load go off at once, by its own screen?
4. Start one, then open another tool. The load must be off within two minutes.
5. Start one, then `sudo systemctl restart ddt-power-monitor`. Off, and paused.
6. Start one, then pull the USB cable. The alarm comes, and the load is still
   on: that is what it warns of. Plug it back in, and it goes off.
7. Ampere hours against the load's own counter.

## What it reads

| Source | How | Readings |
|---|---|---|
| INA219, INA226, INA228, INA237, INA238 | I2C (`/dev/i2c-1` on a Pi) | voltage, current, power, shunt voltage; die temperature on the 228, 237 and 238; energy on the 228. The chip's alert and diagnostic flags show as faults |
| Current clamp (SCT-013, voltage output) on an ADS1115 | I2C, 860 samples a second | RMS current; power as an estimate from a fixed mains voltage and power factor, if you give them |
| Modbus RTU or TCP devices | a register map (below) | whatever the map names |
| SunSpec inverters | Modbus TCP, base 40000, 0 or 50000 | AC current, voltage, power, frequency, power factor, energy; DC current, voltage, power; cabinet temperature; operating state; event bits as faults; each MPPT tracker (model 160) |
| Victron VE.Direct (MPPT chargers, BMV, SmartShunt) | serial, 19200 baud | battery voltage and current, panel voltage and power, charge state, MPPT state, error codes and alarms as faults, yield today and in total |
| Bench supplies on SCPI: Korad KA3005P, Owon SPE | USB serial or TCP 5025 | voltage, current, power, setpoints, output state |
| USB testers: FNIRSI FNB58, FNB48, FNB48S, FNB48P, C1, FNAC-28; POWER-Z KM003C | HID | voltage, current, power, D+ and D-, temperature; the lowest voltage and highest current of each second when they stand out |
| Multimeters: OWON XDM1041 and XDM1241, SCPI, UNI-T UT61E+ family | USB serial, TCP 5025, HID | what the meter is set to: volts, amps, ohms, farads, hertz, degrees |
| Electronic loads: Atorch DL24, DL24P | USB serial, HID | voltage, current, power, temperature, on or off |
| Shelly Gen1 and Gen2 or later | HTTP | power, voltage, current, energy, temperature; overpower and overtemperature as faults |
| Tasmota | HTTP (`Status 8`) | power, voltage, current, power factor, energy |
| ESPHome plugs with `web_server` | HTTP, Basic auth | the sensors you name |
| TP-Link Kasa (older firmware) | TCP 9999 | power, voltage, current, energy, relay state |
| IoTaWatt | HTTP | voltage, frequency, each input's and output's watts |
| Home Assistant | REST, `/api/states/<entity>` | any numeric sensor, units converted |
| MQTT | subscribe only | a number, or a value at a JSON path |
| UPS | NUT on port 3493 | battery voltage, charge, load, input and output voltage, runtime; on battery, low battery and overload as faults |

Newer Kasa firmware (KLAP) needs the vendor's cloud login, which this tool
does not do. Read those plugs, and anything else Home Assistant already
has, through Home Assistant.

Each channel polls on its own schedule: at least 0.2 s for I2C, 0.5 s for
serial devices and 1 s for anything on the network. A channel that stops
answering keeps retrying, more slowly each time, and shows its last error.
It never stops the others.

## Register maps

Modbus devices are read through the maps in `benchkit/maps/`. A map names
each register's address, type, scale, unit and what it measures, and the
values that mean a fault.

| Map | Device | Line |
|---|---|---|
| `pzem-004t-v3` | Peacefair PZEM-004T v3 AC meter | RTU 9600 8N1 |
| `pzem-017` | Peacefair PZEM-017 DC meter | RTU 9600 8N2 |
| `eastron-sdm120`, `eastron-sdm630` | Eastron DIN-rail meters | RTU |
| `riden-rd6006`, `riden-rd6012`, `riden-rd6018` | Riden bench supplies | RTU 115200 |
| `dps5005` | DPS5005 supply module | RTU 9600 |
| `epever-tracer` | EPEver Tracer and Triron charge controllers | RTU 115200 |
| `renogy-rover` | Renogy Rover and Wanderer charge controllers | RTU 9600 (RS-232) |
| `growatt-min` | Growatt MIN and MIC inverters (protocol v1.20) | RTU 9600 |
| `victron-gx-system` | Victron GX system values, unit 100 | TCP 502 |

None has been checked on a real unit yet. Each says where its registers
come from, and its notes say which words and scales are uncertain. Check a
map against the device's own display before trusting it. To add a model,
put a map of your own in `/var/lib/power-monitor/maps/`; it is read at
start and replaces a built-in one with the same id.

Devices on one RS-485 port share it: give each its own unit address, and
the same line settings.

## Secrets

Passwords and tokens are never in the channel settings, and no page or API
gives them back. Type them on the device's screen, where a source asks for
one, or set them with DDT:

| Secret | Used by |
|---|---|
| `ha-token` | Home Assistant (a long-lived access token; read only) |
| `mqtt-password` | the MQTT broker, with the user set on the channel |
| `plug-password` | ESPHome, Tasmota and Shelly plugs |
| `iotawatt-password` | IoTaWatt, when it has one |

`ddt secret` reads the value from standard input:

```bash
ddt secret power-monitor pi@192.0.2.20 ha-token < token.txt
```

From your secret store, without the value touching the screen or a file:

```bash
your-secret-store run --env V <entry> -- sh -c 'printf %s "$V" | ddt secret power-monitor pi@192.0.2.20 ha-token'
```

### One address each

A password or token is sent only to the address it was given for: the same
scheme, host and port. The pages have no sign-in, so anybody on the bench LAN
can change where a source is read from. When a source, a search or
`channels.json` names another address, nothing is sent, and the screen says so
and asks for the secret to be typed again. The same device by another name, or
over `http` in place of `https`, is another address. Redirects are not followed.

| The secret was | It belongs to |
|---|---|
| Typed on the screen | The address it was typed for. Two plugs with the same password are each given it once |
| Set with `ddt secret` | The first address it works with. DDT gives it no address of its own, so add the source right after setting it: until one has worked, it is offered to whichever address asks. A new value set later keeps the address |
| There before version 0.3.0 | The addresses the channels had at the first start of the new version |

To move a source to a new address, type its secret for that address on
`/panel`, which opens in any browser. A device that asks for no password is
never sent one, except an MQTT broker when the source has a user name: MQTT
sends both together. NUT is read without a password. What was typed, and the
addresses, are in `secrets.json` in the state directory, mode 600.

The channel table at `/configuration` says when a channel's secret is not set, or belongs to another address.

## Supplies and writes

The tool only reads until writes are turned on for it on this tester:

- in the DDT console, Allow writes on a Dev device (production devices
  refuse it), or
- `ddt allow-writes power-monitor pi@192.0.2.20`.

Both pages show whether writes are on, and the supply controls stay disabled
while they are off. Turning writes off takes effect at once, and ends a battery
test: its load is still told to go off. The demo supply
needs no switch: nothing real is behind it.

With writes on, a supply on a map with a supply block (Riden, DPS) or on
SCPI (Korad, Owon) can be given a voltage, a current limit, and its output
switched on or off:

- Every change except Output off is confirmed first. The confirmation says
  exactly what will be sent (the register and raw value, or the command),
  and is good once, for one minute.
- Values outside the supply's range, or the channel's own limit, are
  refused before anything is sent. So is a value that is not a number.
- Before Output on, the setpoints are read back. The confirmation names the
  voltage and current limit the output will come on at, and if either
  changed before you confirmed (a knob on the front panel), nothing is sent.
- Every write is read back, and a mismatch is reported.
- Output off is sent at once without a confirmation, since it is the safe
  direction. Writes must still be on.
- Each write is logged as an event, with who sent it.
- A timer on the Supply page switches the output off after a time, or once
  the current stays under a value for ten seconds. It runs in the service, so
  it holds with the screen off and after a restart. It needs writes on, like
  any Output off: when it cannot switch off, it tries again every second and
  raises an alarm.

Inverters, charge controllers, meters, plugs and Home Assistant are read
only. No inverter or charge controller setting can be written by this
tool, whatever the writes switch says, and nothing is ever sent to Home
Assistant but a read.

## Alarms, charts and export

Give any series a low and a high limit, and on the device's screen a time it
has to last. A crossing is logged as an event; so is the return. An alarm goes
once the reading is 2 percent inside its limit, or has been inside it for half
a minute, so a load that sits on its limit is one alarm.

Charts of more than two hours show each step's average, with a band from its
lowest to its highest reading, so a one second peak still shows over a month.
They are drawn from `power-minutes.db`, a summary of the log by the minute. It
can be deleted: it is made again from `power.db`.

An export has every reading of the range as CSV, times in UTC. Past two days,
the device's screen exports minute averages.

## For scripts

`GET /api/v1/status` and `GET /api/v1/samples?series=bench.power&minutes=60`
take a bearer key. The tester keeps only the key's SHA-256, written by
`ddt fly` from `DDT_TOOL_KEY`. They answer 503 when no key is set and 401
for a wrong one. `/healthz` answers without a key.

## Hardware notes

- INA238 breakout (Adafruit 6349): 0.015 ohm and 10 A are the defaults. The
  rail goes on VBUS and VIN+; the header's VIN is the board's 3.3 V logic
  supply, not the measured rail.
- SCT-013: buy the voltage-output model (it says 1V on it). Bias it to
  mid-rail and read it differentially against the bias, or single ended:
  the mean is taken off either way. Clamp one conductor, not the whole
  cable.
- The Adapters section at `/configuration` lists what fits this tester for each source type,
  from DDT's hardware list.

## Development

```bash
cd tools/power-monitor
uv sync
uv run pytest -q
uv run python -m power_monitor --port 8740
```

| Module | What it does |
|---|---|
| `poller.py`, `drivers/`, `channels.py` | Read the sources, check their settings, log the readings and test the limits |
| `history.py` | Charts, totals and records from the log |
| `live.py`, `words.py` | What the first page and the home screen say, from memory |
| `find.py`, `mdns.py` | What can be read, and what is at an address |
| `supply.py`, `desk.py` | Setting a supply behind its two gates; its timer and run log |
| `battery.py`, `inrush.py` | Time left, and the first second of a load |
| `hid.py`, `drivers/stream.py` | Gear on a USB port of its own: found in sysfs, read by a thread, its samples kept in memory |
| `drivers/usbtester.py`, `dmm.py`, `eload.py` | The testers, multimeters and loads: their protocols, where each is documented, and what they get wrong |
| `charger.py`, `usbbench.py`, `meterbench.py` | What the USB and Meter pages find out |
| `discharge.py` | Battery tests, and everything that switches the load off |
| `pretend.py` | Fakes that speak each device's protocol with its quirks, for the tests and the demo |
| `gear.py`, `gear_api.py`, `shelf.py` | What to buy, those pages' API, and what they keep |
| `panel_api.py`, `static/panel/` | The device's screen: its API and its pages |

The tests need no hardware: they run against a fake INA238 and ADS1115 at
register level, fake HTTP devices, Kasa, NUT and MQTT servers, fake Korad
and Owon supplies, VE.Direct blocks, a fake serial line with a meter on it,
mDNS packets made by hand, a pymodbus server standing in for a SunSpec
inverter, a Riden supply and a PZEM meter, and the pretend testers,
multimeters and loads of `pretend.py`.
