# Infrared Remotes

Point any remote at the device and see what it sends. Learn it key by key onto
the screen, use it from there, find out which of its keys are dead, and move it
into the house: ESPHome, Home Assistant, Tasmota or a Flipper Zero.

The screen is at `http://<device>:8910/panel`. `/panel?demo=1` runs all of it
with made-up remotes.

## The pages

| Page | What it does |
|---|---|
| Listen | The protocol, address and command of every press, how clean the signal is, and which key it is when it is one you have. Any press can be sent back or kept as a key |
| Remotes | Your remotes, laid out for a finger. A key sends for as long as it is held. New Remote asks for one key after another. The Library, Import and Export are here |
| Sequences | A few keys after each other with pauses, on one tap |
| Test | Check Every Key lights up the keys that work, so the dead ones stay dark. Try the LED sends a signal no device knows and listens for it with the device's own receiver |

It knows NEC (also extended and 42 bits), Samsung, Sony SIRC with 12, 15 and 20
bits, RC5, RC6, Panasonic and the other Kaseikyo makers, JVC, Denon, Sharp and
RCA. Anything else is learned and sent as it is, from two presses that agree.

## The parts

| Part | About | Notes |
|---|---|---|
| Receiver, TSOP38238 or VS1838B | $1 to $3 | 38 kHz. Loose, or on a small board |
| Infrared LED (940 nm), an NPN transistor, 1 kΩ and 47 Ω | $1 to $3 | Or a transmitter board with a transistor on it, $2 to $6. Not a KY-005 |

Prices are for the United States in December 2026.

| Header pin | Goes to |
|---|---|
| 17 (3.3 V) | The receiver's supply, and the transmitter board's |
| 18 (GPIO 24) | The receiver's output. Another pin can be picked under More |
| 19 (GPIO 10, SPI data) | The transmitter board's signal, or 1 kΩ to the transistor's base |
| 20 (ground) | Both |

The receiver takes 3.3 V and never 5 V: its output follows its supply. The LED
can take 5 V from pin 2 through its resistor. The screen has drawings of both.

## In and out

| Format | In | Out |
|---|---|---|
| Flipper Zero `.ir` | yes | yes. JVC, Denon and Sharp go out as raw times, which it has no names for |
| Pronto hex | learned codes (`0000`) | yes |
| Broadlink base64 | yes | yes, as Home Assistant scripts with `remote.send_command` |
| ESPHome | no | `remote_transmitter` with a button for each key |
| Tasmota | no | `IRsend` commands. The `tasmota-ir` build knows all of them, the common one fewer |

## The library

Some two hundred remotes come with the tool, to try on a device and to add. They
are from [Flipper-IRDB](https://github.com/Lucaslhm/Flipper-IRDB), which is under
CC0-1.0, but only for what was added since August 2025. `make_library.py` takes
exactly those files, and says how. The rest of that collection, and the other
large ones, do not clearly allow passing them on: bring the file you need on a
USB stick and import it.

## How it sends

The 38 kHz carrier is drawn as bits on SPI's data line, whose clock the hardware
keeps. That needs no infrared overlay and no restart, only `dtparam=spi=on`. On
a Raspberry Pi 4 with kernel 6.18 this was measured without an LED: the bits come
at the right rate to a tenth of a percent, the line rests low, and an idle
device's slower clock is noticed and put right before a signal goes out. Where
the kernel has a `/dev/lirc` device, that is used instead.

The LED cannot stay on: the line goes low by itself after every signal, and a key
is let go after 15 seconds, or 1.2 seconds after the page that holds it is gone.

## Setting it up

```
ddt fly remote <device>
ddt allow-writes remote <device>
```

Listening, learning, testing and converting work without writes. What is learned
is in `/var/lib/remote/remotes.json`. The receiver's pin is held only while the
page is open, so Pins and Buses can use it at other times.

## The first hour with the parts

What a remote sends was checked against published codes and recordings, and the
pins were tried on a device with nothing connected. No light has been sent or
received yet. On the day the parts arrive, in this order:

1. With nothing connected, open Listen. It says there is no receiver on pin 18.
2. Connect the receiver with the device switched off. Listen now asks for a key.
   If it still says there is none while remotes are read, the pull-up inside
   that receiver is weak: the reading counts, not the message.
3. Press keys on three remotes of different makers. Each is named, with the same
   address for every key of one remote. Look at one press: the marks come up to
   130 µs longer or shorter, and the typical miss is under 70 µs.
4. Shade the receiver, then hold it to a lamp. Flickers are called flickers.
5. Connect the LED. Before switching on, measure between pin 19 and ground: low.
   Switch on, and look at the LED through a phone's camera: it is dark.
6. Test, Try the LED: violet sparks in the camera, and It Sends on the screen.
7. Learn four keys of a television and use them from the screen, near and from
   across the room. Hold Volume Up: it goes on until you let go.
8. Try a Sony and an RC5 or RC6 device if there is one: other carriers.
9. Leave the device alone for ten minutes, then send one key. An idle device
   slows its clock, and this is where that would show.
10. Learn a fan or an air conditioner that is no known protocol. Send it back.
11. Export one remote for ESPHome and one for Home Assistant, and try a key of
    each there.

## For developers

`codes.py` has the protocols, `formats.py` the files, `wire.py` the two pins and
`bench.py` what goes on. `pretend.py` imitates a receiver, a remote and an SPI
port whose clock slows down. The tests need no hardware:

```bash
uv run pytest -q
```
