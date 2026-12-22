# Oscilloscope

An oscilloscope on the device's own touch screen. Connect the probe, press
Auto, and it shows the signal and says what it is: "A square wave, 3.30 V high,
1.00 kHz, 50 % duty. It rings by 352 mV at the edges." The screen is at
`http://<device>:8930/panel`, and the same page opens in a browser.

| Page | What it answers |
|---|---|
| Scope | What is this signal? Auto finds it, sets everything, and a sentence says what it most likely is and what to look at next. Then the usual front panel, with fingers: pinch sideways for time and up and down for volts, drag a trace, drag the trigger level by its T. Two channels, edge and pulse width triggers, single shot, cursors, persistence, peak detect, averaging, and a closer look into a stopped capture |
| Measure | How much, exactly, and can I believe it? Sixteen numbers with their statistics, the phase between the channels, and a question mark with its reason on every number that should not be relied on |
| Spectrum | What is it made of? The peaks named (mains hum, harmonics), and channel 2 against channel 1 |
| Tests | Supply ripple against a limit, whether a clock runs, the baud rate of a serial line, PWM for a fan or a servo, audio hum, and trimming the probe. Each says what to connect, sets the scope by itself and gives a verdict. Also here: a pass or fail mask made from a good signal, and the calibration |
| Decode | What do these pulses say? Serial, I2C and SPI, found by themselves and written over the signal |
| Kept | Captures with every sample, to open again, and reference traces that stay on the picture to compare with |
| Bench Scope | The screen, waveforms and measurements of a Rigol or Siglent oscilloscope on the network. Its waveforms can be measured, decoded and kept like the tool's own |

`/panel?demo=1` runs all of it on a pretend scope, from the USB packets up. Its
Signal menu puts the probe on thirteen different things.

## Safety

- The probe's clip is joined to the device's ground through the USB plug. It
  goes on the circuit's ground and nowhere else, and never on the mains.
- The scope reads 5 V either way at x1. From 5 V up, use the probe at x10, on
  the probe and on the screen.
- More than 35 V at the scope's own socket destroys it.

## What it works with

| Scope | USB | Notes |
|---|---|---|
| Hantek 6022BE | 04b4:6022, 04b5:6022 | 2 channels, 20 MHz, 48 MS/s, 8 bits. The one to get |
| Hantek 6022BL | 04b4:602a, 04b5:602a | The same, with a button for a logic analyzer. The button, marked H/P, has to be pressed in before it is plugged in |
| Voltcraft DSO-2020 | 04b4:2020 | A 6022BE under another name |
| SainSmart or Buudai DDS120 | 8102:8102, 04b5:0120 | The only one with AC coupling |
| YiXingDianZi MDSO | d4a2:5660 | Known to sigrok, and to this tool from there |

All of them become 1d50:608e once their firmware runs. The Hantek 6052, 6074 and
6254 and the DDS140 are other scopes and do not work.

On the network: Rigol DS1000Z (DS1054Z and its family) and DHO800 and DHO900,
Siglent SDS1000X-E and SDS2000X-E.

## Setting it up

```
ddt fly scope <user@device>
```

That installs the package `sigrok-firmware-fx2lafw` and a udev rule. The scope
has no program of its own: it is given one each time it is plugged in, and
forgets it with the plug. That program is sigrok's, under the GPL, and is read
from the Debian package. Nothing in the scope is ever changed for good, so the
USB scope needs no writes switch. The Run, Stop, Single and Auto keys of a scope
on the network do.

## How it samples, and what is lost

The scope streams and does nothing else. It has no trigger, and its memory is
2 KB. So the tool keeps a fifth of a second of reads queued at the kernel, puts
the stream into a ring of 16 MB, and finds the trigger in it.

| Time/div | Channel 1 alone | Both channels | How |
|---|---|---|---|
| 100 ns to 2 µs | 48 MS/s | 24 MS/s | bursts of 85 µs, up to 25 a second |
| 5 µs to 1 ms | 24 MS/s | 12 MS/s | without gaps |
| slower | down to 100 kS/s | the same | without gaps |

- **Without gaps** means that every sample is looked at, between pictures too.
  Single and Wait for It always sample this way, unless Bursts is chosen.
- **In bursts** the scope looks away 98 % of the time. For a signal that repeats
  this makes no difference. 48 MB/s is more than USB carries, so only what the
  2 KB can stretch comes through whole after each start.
- **When the computer is late** by more than the queue, samples are missing, and
  the scope does not say so. The tool compares what came with the scope's clock,
  marks the pictures that a gap falls into, and samples slower when the link
  keeps losing. A gap shorter than a millisecond cannot be noticed.
- **There is no AC coupling.** Channel settings says so where the button would
  be, and what to do instead: a capacitor in front of the probe.

### Why not sigrok

| Way | Pictures a second on a Raspberry Pi 4 | What stands against it |
|---|---|---|
| `sigrok-cli`, started for each capture | 6 (0.17 s for 20 ms of signal, on its demo driver) | the settings go to the scope anew each time, and everything between two captures is missed |
| `sigrok-cli --continuous` into a pipe | | 32-bit floats: one core gives out at 2 million samples a second on each of two channels, a sixth of what is needed. Volts, rate and channels cannot be changed while it runs |
| Straight from the kernel (`usbfs.py`) | 22 to 25 | what this tool does |

Measured on a Raspberry Pi 4 in ordinary use, with the pretend scope in the same
process at the real one's block sizes and rates:

| | |
|---|---|
| Pictures a second made, any time/div up to 100 ms | 22 to 25 |
| On the page, in Chromium drawing without the graphics chip | 17 to 22 |
| From the last sample of a picture until it is made | 4 to 8 ms, at worst 110 |
| From there until the page has it, and drawing it | 10 to 45 ms, and 2 ms |
| Processor, of one core | about 50 % with the page, a fifth of that the pretend scope |
| Memory | 120 MB with a scope, 51 MB without, and then 0.4 % of a core |
| Auto | 1.4 s |

## How true the numbers are

- 8 bits, and a zero and heights that are off by up to 10 % from the factory.
  Calibration takes both out and keeps them for each model.
- 20 MHz: above about 12 MHz a signal looks smaller than it is, and an edge
  faster than 17.5 ns looks like 17.5 ns.
- The scope's clock is good to about 0.01 %.
- Every doubt is said beside the number it concerns (`measure.py`).

## Working on it

| File | What it does |
|---|---|
| `usbfs.py` | USB through the kernel's own interface: control requests and queued bulk reads |
| `hantek.py` | The scopes: USB ids, requests, rates, ranges, bursts, with a source for every table |
| `stream.py` | The ring, the reading thread, and the meter of losses |
| `trigger.py`, `capture.py`, `picture.py` | Finding the trigger, samples from wherever they come, and what the screen draws |
| `measure.py`, `spectrum.py`, `decode.py`, `words.py` | Numbers and their doubts, peaks, buses, and the sentences |
| `tool.py`, `plan.py`, `rules.py`, `auto.py` | The thread that owns the scope, how to sample, the settings, and Auto |
| `guides.py`, `mask.py`, `shelf.py` | Guided tests and calibration, masks, and what is kept |
| `bench.py` | Scopes on the network |
| `fake.py`, `signals.py`, `fake_scpi.py`, `demo.py` | The pretend scopes |

```
uv run pytest -q                       about a minute, no hardware
uv run python -m oscilloscope --demo   the demo at http://localhost:8930/panel?demo=1
tests/kernel/run.sh                    usbfs.py against a real kernel, in an emulated machine
```

`tests/kernel/run.sh` puts the pretend scope on the USB of a virtual machine and
lets sigrok's own driver and then this tool use it: loading the firmware, coming
back, streaming, bursts, and being pulled out.

## The first hour with a real scope

What the pretend scope could not prove, in the order to try it. Nothing here can
harm the scope as long as the probe stays on its test output.

1. Plug it in with the Scope page open. It should be there within five seconds,
   and the lamp on the scope should turn green.
2. Run the link check with the page closed:
   `sudo -u ddt-scope /opt/ddt/scope/.venv/bin/python -m oscilloscope --check`.
   24 MS/s x 1 and 12 MS/s x 2 have to lose nothing. Write down what 30 MS/s x 1
   and 16 MS/s x 2 lose: if nothing, `STREAM_MOST` in `hantek.py` can go up.
3. Hook the probe on the test output, tip on the square wave and clip on the
   other loop, and press Auto. It should say a square wave of about 2 V at 1.00
   kHz. If the frequency is wrong by a whole factor, the rate table is.
4. Set the probe to x10 on both sides and run Tests, Probe and Test Output. Turn
   the trimmer both ways: the verdict has to follow.
5. Switch channel 2 on and move the probe there. Both channels have to show their
   own signal, not each other's. Then switch channel 2 off: channel 1 has to stay
   right, which proves the one-channel mode.
6. Step channel 1 through 10 mV to 5 V per division. The height in volts has to
   stay the same within 10 %. Then calibrate zero and height and look again.
7. Set 100 ns per division on a fast clock and look at the left end of a stopped
   capture (double tap): if it begins with a slope, `SETTLE` is too short.
8. In the same capture, look for a jump in the rhythm. If there is one, less than
   `BURST_SURE` comes through whole here.
9. Pull the plug while it runs, and put it back.
10. Leave it streaming for an hour with other tools open, and see whether
    "samples missing" ever shows.

For a bench scope: add it by its address. If a Rigol is not found, look up its
port under Utility, LAN (5555 is not in Rigol's guide). On a DHO800, compare a
waveform's height with the instrument's own screen: its commands were taken from
another program, not from Rigol's guide.
