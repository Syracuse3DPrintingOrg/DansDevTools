# Pins and Buses

Everything the 40-pin header of a Raspberry Pi can do, on the device's own
touch screen. The screen is at `http://<device>:8830/panel`, and the same page
opens in a browser.

| Page | What it answers |
|---|---|
| Pins | What is each pin, and what is it doing? The header as it looks on the board, with the level and the function of every pin. Tap one to see what it can be and to set it. What Goes Where lights the pins for a sensor, a servo, a relay, a display and more, with a wiring list |
| I2C | What is on the bus? A scan with the parts each address can be, from a table of over 200. Asks a part who it is where several share an address. Live readings with a chart for about 75 kinds of part, and the registers of any other |
| 1-Wire and SPI | Temperature probes with names and a chart. Which flash chip is this, and a copy of it in a file, read twice and compared |
| Signals | What is this signal doing? Frequency, duty, pulse length and jitter. Make me one: PWM, a servo, a number of pulses, a slow square wave, steps for a stepper driver |
| Logic | What are these wires saying? Up to eight wires as traces to pinch and pan, with triggers and cursors. Serial, I2C, SPI, 1-Wire, servo and PWM are recognised by themselves. Saves VCD and CSV |

To look at it without a Raspberry Pi: `uv run python -m header_io --demo`.

## Setting it up

```
ddt fly header <user@device>
ddt allow-writes header <device>     # a Dev device only; without it the tool only looks
```

The pins work at once. The buses are switched on in the device's start-up
settings, and need a restart:

| For | `/boot/firmware/config.txt` | And |
|---|---|---|
| I2C | `dtparam=i2c_arm=on` | `i2c-dev` on a line of its own in `/etc/modules-load.d/i2c.conf` |
| SPI | `dtparam=spi=on` | |
| 1-Wire | `dtoverlay=w1-gpio` | a 4.7 kΩ resistor from GPIO 4 to 3.3 V |

A page whose bus is off says so, with the lines it needs.

## What it will not touch

- A pin the system or another program holds is shown with who has it. It
  cannot be set, only watched.
- A pin with a special function, such as the serial console on GPIO 14 and
  15, is taken over only after a confirmation, and can be put back.
- The I2C bus of a display or camera connector and those of the HDMI ports are
  never listed or scanned: a touch screen is on one of them.
- Every output is an input again after Release, after the page that makes a
  signal is left, and after the tool stops, restarts or crashes.

Scanning, reading, measuring and capturing work with writes off. Reading a
sensor starts a measurement in it and wakes one that is asleep; it is put back
to sleep when its page closes.

Asking a part who it is writes a register's number to it. Some parts take any
byte as data (a PCF8574 sets its pins to it), so the page says so before it
asks at those addresses.

## How fast it can look

Measured on a Raspberry Pi 4, on the header's own SPI clock and on pins moved
by their own pull-ups.

| Source | Good for | Limits |
|---|---|---|
| Kernel Edges | Slow signals, captures up to 10 minutes | Times are good to about 2 µs, with one now and then 0.1 ms late. Every edge is kept up to about 5 kHz, and 1 in 500 is missed at 20 kHz |
| Fast Burst | Buses, and pins that are in use, for up to 0.1 s | A look every 0.25 µs. Whole transfers up to a 250 kHz clock, and half the edges at 1 MHz. Now and then an interrupt hides 10 to 20 µs |
| USB logic analyzer | Everything faster | Up to 24 MHz on the common 8-channel ones, through sigrok |

Signals it makes are timed by a program: edges are within about 10 µs of where
they belong, with one now and then 0.1 ms or more late. That suits motors,
lights, servos and test signals up to 2 kHz.

The header's pins give 3.3 V and stand 3.3 V. A 5 V signal damages them.

## Programs it uses

`pinctrl`, part of Raspberry Pi OS, tells what function each pin has. Without
it the tool cannot tell that a pin is used by a serial port, I2C or SPI, and
says so. `sigrok-cli` (GPL-3, run as a separate program) adds its protocol
decoders and USB logic analyzers. For logging a bus over days, use Bus Monitor.

The user the tool runs as needs the groups `gpio`, `i2c`, `spi`, `dialout` and
`plugdev`, and no capability. `LimitRTPRIO` in the unit lets its two timing
helpers go ahead of ordinary programs.
