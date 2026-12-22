# Bench Reference

What a technician looks up at the bench: calculators, converters, pinouts and
tables, with a search that answers. It works everything out itself, so it
needs no network and no hardware.

The screen is at `http://<device>:8850/panel`, and `/` shows the same page.

## Finding things

Type it the way you would write it. Many things are answered as you type:

| Typed | Answer |
|---|---|
| `0x1F` | 31, and the bits |
| `2.2k 5%` | Red, red, red, gold |
| `14 awg` | 1.63 mm, 2.08 mm², 8.29 Ω per km |
| `12v 2a` | 6 Ω, 24 W |
| `baud 115200` | 8.681 µs a bit |
| `103` | 10 kΩ on a chip resistor, 10 nF on a capacitor |
| `m6`, `1/4-20` | The drill to tap it, and the clearance hole |
| `10 nm ftlb` | 7.38 ft·lb |
| `11 03 00 6B 00 03 76 87` | What the Modbus frame asks |
| `tcp 502`, `0x76`, `404` | The line of the table |

Anything else finds the calculator, pinout or table by its name. What was used
last and most is on the first page.

## What is in it

- 54 calculators: Ohm's law, dividers, LEDs, colour bands and chip codes,
  filters, 555, op-amps, batteries, wire and fuse, US branch circuits, PCB
  traces and vias, heatsinks, thermistors, PT100, thermocouples, decibels,
  antennas, coax, number bases and bits, registers in all four byte orders,
  every common CRC and which one a frame uses, baud error, serial and CAN
  timing, I2C pull-ups, RS-485 biasing, Modbus frames, J1939 identifiers,
  units, tapping drills, bolts, steppers, belts, filament, coils and doses.
- 35 pinouts, each drawn from the side it names. Turn It Over shows the other
  side. Tap a pin for what it does; pinch to look closer.
- 41 tables.
- Timers and a stopwatch that go on when nobody is looking, through a restart
  too. A timer that is done is a notification on the device.
- A tone generator, QR codes, test data, screen patterns, and notes.

Everything a page needs to say about itself is behind Formula: the formula,
and what it assumes.

## How it is put together

| Path | What it is |
|---|---|
| `bench_reference/static/calc/` | The sums, as plain JavaScript with no page in it. The page and the tests use the same files |
| `bench_reference/static/calcs.js` | What each calculator asks and says |
| `bench_reference/facts/pinouts/`, `facts/tables/` | One TOML file each, checked by `library.py` when the tool starts |
| `bench_reference/static/pinout.js`, `draw.js` | The drawings, made from the data |
| `bench_reference/bench.py` | Timers, the stopwatch and notes |

### Adding a pinout

Copy a file in `facts/pinouts/`. `view` says in words what somebody is looking
at when they see the pins in the order given; `flip` says what the mirror image
is. Looking into a socket shows the same as looking at its plug from the wire
side, and the plug from its end is the mirror. Give at least two
`[[sources]]`, each with what face it shows: a mirrored drawing is the usual
mistake, and it looks right.

### Adding a calculator

Put the sum in the right file of `static/calc/`, its form in `calcs.js`, and a
test against a published figure, with its source, in `tests/`. The tests run
the JavaScript with `node` and are skipped where there is none.

Another tool can open one thing here: `/panel?open=calc:rs485`,
`/panel?open=pinout:usb-c`, or `/panel?q=14+awg`.
