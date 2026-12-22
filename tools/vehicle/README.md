# Vehicle

A scan tool for cars, on the device's own screen. It reads a car through the
socket under its dashboard and says what it means: whether the car is healthy,
what each code is and what to look at first, whether it would pass an
inspection, and what changed since last time.

The screen is at `http://<device>:8950/panel`. `/panel?demo=1` shows it on a
car that is not there, with no adapter plugged in.

| Page | What it does |
|---|---|
| Car | Finds the adapter, listens, asks for your go-ahead once, then finds the speed and which car it is |
| Health | One answer, the codes (stored, pending, permanent) in plain words with how soon to act, what the car was doing when a code was stored, the inspection, and Clear Codes |
| Live | Every value the car gives as tiles, any six on a chart, recording to a file, and ready views for fuel trims, misfires, charging and temperatures that say what is normal |
| Modules | Which computers answer (engine, transmission, brakes, airbags, doors), their part and software numbers and the codes each keeps. Reading only |
| Bus | Every message on the wires with the bytes that change, names from a DBC file (from opendbc, the device's Files or a computer), and Find a Signal: press the brake five times and it lists the bits that did the same |
| History | Every car you connected, a snapshot whenever something changed, what is different between two of them, and a one page report |

## What to buy

| Gear | About | Good for |
|---|---|---|
| CANable 2.0, or another adapter that says candleLight or gs_usb, and an OBD-II cable to bare wires | $16 to $40, and $10 | Everything here, on cars from 2008 on and many from 2003 |
| OBDLink SX or EX, or vLinker FS, with a USB plug | $30 to $60 | Every car since 1996. Not the Bus page |
| A copy of an ELM327 with a USB plug | $10 to $25 | Reading codes now and then |

Prices were looked up in December 2026. The company that made the real ELM327
closed in 2022, and it never made a version 1.5, which many copies claim to
be. The tool asks an adapter for things every real one of its version knows,
and says when it is a copy and what that costs you.

A CANable works with the firmware it ships with (a serial port) and with
candleLight, which its maker's updater page in a browser installs. PCAN,
Kvaser and the USB-CAN Analyzers with a CH340 do not work.

## Connecting

Looking at the car's socket from the front, with its wide side up, pin 1 is at
the top left and 16 at the bottom right.

| Pin of the car's socket | Adapter |
|---|---|
| 6 | CAN H |
| 14 | CAN L |
| 5 | GND |
| 16 | Nothing. It carries 12 V all the time |

Set the adapter's 120 ohm switch to off: the car has its own resistors. A
cable with a 9 pin plug made for CAN has CAN H on 7, CAN L on 2 and ground on
3. One made for serial has them elsewhere, so check it with a meter.

## What it sends, and when

- It listens first, at 500 and then 250 kbit/s. When it hears traffic that
  makes no sense at a speed, it never asks at that speed.
- To ask a question the adapter has to acknowledge what the car's modules say,
  so it takes part on the bus. The screen explains that once and waits for a
  yes.
- It asks one question at a time, at most forty a second, and stops at once
  when the page is left. Two minutes later the adapter is switched off.
- Everything it asks is a question: OBD-II services 01, 02, 03, 06, 07, 09 and
  0A, and to modules 3E 00 (are you there), 22 F1xx (identification) and 19 02
  (codes). It opens no sessions, unlocks nothing and writes nothing.
- Clear Codes (service 04) needs writes turned on for the tool. It keeps a
  snapshot, refuses while the car moves, and takes a long press. It clears the
  engine's and transmission's codes, not the brakes' or airbags'.

The VIN stays on the device, hidden until it is tapped, and is not written to
the log. Look Up the Model sends NHTSA the first eight characters, the year and
the plant, which thousands of cars share, and only when asked to. A report
leaves the VIN out unless it is put in.

## With Bus Monitor

Both can use one CAN adapter at once, but only one may choose its speed.

| Bus Monitor's source | Then |
|---|---|
| Not running, or on another adapter | Vehicle switches the adapter on and off itself |
| Running, and not listen only | Vehicle shares it, at the speed that is set |
| Running, listen only | Nobody can ask a question. Vehicle says so, and leaves it as it is |

Starting a Bus Monitor source with a bitrate while Vehicle is connected sets
the adapter to listen only, and the car stops answering.

## The first hour with the hardware

What the made-up car could not prove, in the order to check it:

1. Plug the adapter into the device alone. Within seconds the Car page names
   it. For a CAN adapter `ip -details link show can0` lists it, and
   `systemctl status ddt-vehicle` shows no complaint about CAP_NET_ADMIN.
2. In the car, ignition on, engine off: Connect. It must say it heard the car,
   or that it is quiet, before it asks for the go-ahead. While it waits,
   `ip -details link show can0` says `LISTEN-ONLY`, 500000 and a sample point
   near 0.8.
3. Give the go-ahead. The engine must answer within two seconds, and the
   dashboard must show no new warning light, now or after ten minutes.
4. Compare the VIN (tap it), the codes and the readiness with another scan
   tool. A parts shop reads codes for free.
5. Turn the ignition off while connected, and press Check Again. It must say
   the car stopped answering, never that the car is healthy.
6. Live, All Values, engine running: engine speed must follow the gas pedal
   without a visible lag, and coolant and voltage must be believable. Pull the
   USB plug out while it runs: it must say so in words.
7. Modules, Look Further: about half a minute. Compare the modules it finds
   with a list for the car, and see that no warning light came on.
8. Bus: press the brake five times with Find a Signal. On many cars since 2015
   the page stays silent, because a gateway keeps the traffic in.
9. Clear Codes last, on a car with a code that has been fixed, engine off and
   ignition on.
10. With an ELM327 or STN plug: read what the Car page says about it, then 3, 4
    and 6 again. On a car from before 2008 the first question can take half a
    minute.
11. Try a second car, best one of another make, and one from 2023 or later: some
    of those answer only the newer form (SAE J1979-2), which no car has proved
    here yet.

## Where the facts come from

| Fact | Source |
|---|---|
| Services, values and their scaling, freeze frames, self-test results | SAE J1979 (APR2002), public as part of 40 CFR 86.1806-05 (law.resource.org), and [OBD-II PIDs](https://en.wikipedia.org/wiki/OBD-II_PIDs) for later ones |
| Identifiers, bit timing and times on CAN | ISO 15765-4:2005, public as part of 40 CFR 86.1 |
| ELM327 commands, errors and versions | The ELM327 data sheet (2.3) and "ELM327 AT Commands", Elm Electronics; the OBDLink reference manual |
| CANable's serial commands | [canable2-fw](https://github.com/normaldotcom/canable2-fw) |
| Names of the generic codes, and causes of the less common ones | [obdex](https://github.com/foerbsnavi/OBDex), CC0 1.0. `scripts/make_codes.py` packs them |
| Plain words, causes and first checks for the 400 or so common codes | Written for this tool (`vehicle/advice.py`) |
| Makers and plants in a VIN | [NHTSA vPIC](https://vpic.nhtsa.dot.gov/api/), public domain. `scripts/make_wmi.py` builds the table |
| What an inspection accepts | 40 CFR 85.2222, and California's Bureau of Automotive Repair |
| Names for a bus, when one is asked for | The DBC files of [opendbc](https://github.com/commaai/opendbc), MIT, fetched from GitHub |
| Where makes put their modules | comma.ai's [opendbc](https://github.com/commaai/opendbc), MIT |

## What it does not do

- Coding, calibrating, unlocking or updating modules, and tests that move
  parts. Those need the maker's tool.
- A maker's own codes (P1xxx and most B and C codes) are named as such and not
  guessed at.
- Modules at GM's older addresses (24x), at BMW's extended addresses, or that
  speak KWP2000 are not found or not read.
- Heavy trucks (J1939): use Bus Monitor.

## Development

```bash
uv sync
uv run pytest -q                    # no car, no adapter, no internet
uv run python -m vehicle --port 8950   # then /panel?demo=1
```

`vehicle/fake.py` is the car behind the demo and the tests: it answers frame by
frame, wants flow control, sleeps, and has a small air leak. `fakeelm.py` is an
ELM327 with a copy's faults.
