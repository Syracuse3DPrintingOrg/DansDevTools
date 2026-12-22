# Antenna Analyzer

Plug a NanoVNA into the device and get answers in plain words: whether an
antenna is any good for what you want it for, how much to cut off a wire,
where a cable is broken, what a filter lets through and what a coil really
is. With a tinySA it also shows what is on the air.

The screen is at `http://<device>:8920/panel`. `/panel?demo=1` runs all of it
on made-up analyzers, with things to put on their ports.

## The pages

| Page | What it answers |
|---|---|
| Antenna | Is this antenna any good for LoRa, ADS-B, GMRS, 2 m...? SWR where it matters, how much of the power goes in, where it is really tuned, and what to do about it |
| Sweep | SWR, return loss, Smith chart, R and X, phase and S21 gain, with five markers, averages, held lowest and highest, and up to four saved traces over the live one. Pinch to look closer: it sweeps again over what is shown |
| Trim | How much to cut off an antenna, again and again until it is on frequency. It learns from each cut how far a millimeter really moves this antenna |
| Cable | How long it is or where it is broken, bad spots on the way, its loss beside what the maker says, and its impedance |
| Filters | Insertion loss, 3 dB points, what is held back, and the gain of an amplifier, after checking that it cannot break port 2 |
| Parts | The value, Q and self-resonance of a coil or capacitor in three kinds of fixture, and the resonances and motional parts of a crystal |
| Spectrum | A tinySA's spectrum and waterfall, with who usually lives at each peak, and its signal generator |
| Calibration | A guide through open, short, load and through that refuses a standard which is not the one asked for |

Sweeps are saved to Files as Touchstone (.s1p, .s2p), CSV or a picture, and
Touchstone files from there open to look at and compare.

## What it works with

| Instrument | USB id | Notes |
|---|---|---|
| NanoVNA-H, -H4 | 0483:5740 | Found by its name with DiSlord's firmware. With the original firmware it calls itself "ChibiOS/RT Virtual COM Port", and is asked who it is when you tap Ask It |
| NanoVNA V2, V2 Plus4, LiteVNA64 | 04b4:0008 | The register protocol. For 2.4 GHz and up |
| Others with the NanoVNA shell (-F, SV4401A...) | 0483:5740 | By their own `info` |
| tinySA, tinySA Ultra | 0483:5740, 1781:0a44 | The Spectrum page |

What to buy, about what it costs and which copies to avoid is on the screen
(What to Buy), and in `antenna_analyzer/gear.py` with the month it was looked
up.

## Calibration

Kept on this device, for the analyzer it was made with, by its range and
date. The one that fits a sweep best is used by itself; points outside of it
are shown as measured and the screen says so. The analyzer's own calibration
is turned off while this tool measures and on again when it lets go. It is
used only when there is no other, since it does not say what range it is for.

Reflection uses the three-term model with any known standards, not only ideal
ones, and transmission the enhanced response model. S12, S22 and the match of
port 2 cannot be measured by an instrument that sends from one port only, and
the .s2p files say so.

The analyzers do not tell their temperature. The age of a calibration is shown,
and Check It with the Load measures how far it has drifted.

## Whose analyzer it is

A port is opened when a page needs it, after asking `benchkit.ports` who has
it, and locked while it is open. It is given back 45 seconds after the last
page stops asking, with its own screen running and its settings as they were.
Let Go, under Analyzer, does so at once. Nothing runs while no analyzer is
plugged in.

## Setting it up

```
ddt fly antenna <device>
ddt allow-writes antenna <device>    # a Dev device only
```

Measuring needs no writes: it sends about a tenth of a milliwatt into what is
on the plug. Writes allow the tinySA's signal generator, and saving a
calibration into a NanoVNA's own memory.

## The first hour with a real analyzer

The tests and the demo run on fakes written from the firmware's source. These
are the things a fake cannot prove. Do them in this order.

1. **It is found.** Plug it in and turn it on. The Antenna page should connect
   within three seconds, and the status bar should name the right model and a
   battery voltage. If it asks instead, tap Ask It, and note the name it gave.
2. **Analyzer** (the USB sign, top right): the points at a time should be 401
   for an H4, 101 for an H, 1024 for a V2 or LiteVNA. The firmware version
   should match its own screen.
3. **Nothing on port 1**, Sweep, not calibrated: SWR over 10 everywhere, no
   errors for five minutes. Then try 2001 points and Precise, and note how long
   a sweep takes. When it takes longer than the page waits, the timeouts to
   raise are `per_point` in `instruments.py`.
4. **Wrong standards on purpose.** Start a calibration of everything it
   reaches. Measure the load when it asks for the open, then leave the open on
   when it asks for the short. Both must be refused. The limits are in
   `cal.judge`; note the raw size of an open, a short and a load from the
   analyzer, since no fake knows them for your unit.
5. **A full calibration**, then Check It with the Load: 35 dB or better.
   Then the open again in Sweep: the Smith chart must be a dot at the right
   edge, and the short a dot at the left. If they are swapped, stop: the sign
   of the raw reading is not what `cal._at_zero` believes.
6. **Across 300 and 900 MHz** (a NanoVNA-H or H4 changes harmonics there), and
   140 MHz on a V2: the load must show no step.
7. **A cable you have measured with a tape**, far end open: the length within
   2 % with the right cable chosen. Then short the far end: the page must say
   so. Then type its real length and compare the velocity factor with the
   jacket.
8. **An antenna you know**, against the analyzer's own screen at the same
   marker frequency: SWR within 0.1 below 2.
9. **Unplug it** during a sweep and during a calibration. The page says so, and
   goes on by itself when it is plugged in again.
10. **Let Go**: its own screen sweeps again, and its own calibration is back on.
11. With writes on, a calibration **also into the analyzer**, place 4 first.
    Recall it on its own screen and compare a load.
12. **tinySA**: FM radio with its own antenna. The strongest station should be
    one you know, at the right frequency. Then a range above 800 MHz on an
    Ultra: if nothing shows, its Ultra mode did not turn on from here.
13. **tinySA generator** into its own calibration cable or 20 dB of attenuation
    and a receiver: right frequency, about the right level, and off within
    15 seconds of pulling the plug on the page.

## How it is put together

| Path | What it is |
|---|---|
| `antenna_analyzer/usb.py`, `serialport.py` | Finding an analyzer from sysfs, and its port |
| `antenna_analyzer/instruments.py` | The shell of the NanoVNA and tinySA, the registers of the V2, with where each command was read |
| `antenna_analyzer/rf.py`, `cal.py`, `tdr.py`, `measure.py`, `touchstone.py` | The arithmetic, on plain Python numbers |
| `antenna_analyzer/bench.py` | The one thread that talks to an analyzer, sweeps, calibrations and traces |
| `antenna_analyzer/demo.py` | The made-up analyzers, and the networks on their ports |
| `antenna_analyzer/bands.py`, `cables.py`, `gear.py` | What antennas are for, cables, and what to buy |
| `antenna_analyzer/static/` | The screen, one file for each page |

`uv run pytest -q` runs the tests. scikit-rf checks the calibration, the
Touchstone files and the fixtures there; the tool itself does not need it.
