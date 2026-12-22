# Thermal Camera

A thermal camera on the device's own touch screen: a live picture with
temperatures, the part of a circuit board that gets hot first, a watch with
alarms, and pictures and recordings to keep. The screen is at
`http://<device>:8940/panel`. For a computer there is a web page at
`http://<device>:8940/`, with the same functions laid out for a mouse and a large
window: marks drawn on the picture, their readings and alarms in a table, and
pictures and recordings to open, compare and download.

| Page | What it answers |
|---|---|
| Live | How hot is it, and where? The picture enlarged smoothly, with the hottest and the coldest point marked and a line in words. Tap for the temperature at a place. Points, areas and lines that stay, five colour maps (Clear is safe for colour-blind eyes), a scale that follows the picture or stays where two fingers put it, and the outlines of an ordinary photo laid over it |
| What Is Hot | Which part of this board fails? A cold picture, then the power, and only what warmed up is shown, numbered in the order it did, with how fast. A shorted part is number 1 |
| Watch | What did it do while I was away? The marks on a chart, and an alarm that arrives as a notification when one passes its limit, with a picture of the moment. It goes on with the screen on something else and after a restart |
| Kept | Pictures with every temperature in them, notes, a comparison of two, and a PNG, a CSV or a one-page report to Files. Points, areas and lines can be added later. Import brings in the pictures a FLIR camera saved. Recordings to play back and to search for the hottest moment, all over or in one area |
| Surface | Can I believe the number? What is being measured (shiny metal reads far too low: put tape on it), and how large a part has to be from this distance |
| Building | Is insulation missing, is a breaker warm, is there a leak? How to check each properly, a verdict from two marks, and what this camera cannot tell |

`/panel?demo=1` runs the whole tool on a pretend sensor, from the bytes on its
bus up: a circuit board with a part that fails, a hand, and a wall with a cold
corner. The page offers it while no camera is connected.

## What it works with

| Sensor | Points | Range | How it is found |
|---|---|---|---|
| MLX90640, 55 or 110 degree lens | 32 x 24 | -40 to 300 °C | I2C address 0x33, by its calibration memory |
| MLX90641 | 16 x 12 | -40 to 300 °C | the same address, by its option word |
| AMG8833 (Grid-EYE) | 8 x 8 | 0 to 80 °C | 0x68 or 0x69, by whether everything it says can be true. It is only read |
| MLX90614 (GY-906) | 1 | -70 to 380 °C | 0x5A, by the check byte of its answers |
| FLIR C5 (USB 09cb:100b) | 160 x 120 | the range set on the camera, such as -20 to 150 °C | USB, by its number |
| InfiRay P2 Pro, Topdon TC001 and others with USB 0bda:5830 | 256 x 192 | -20 to 550 °C | USB, by the double-height picture they offer |

Nothing has to be set up. With several connected, Camera Settings has the
choice. Of the boards with an MLX90640, any with only the sensor and four pins
works. The GY-MCU90640 has a processor of its own that talks serial, and works
only with its PS pad joined to ground.

The I2C sensors go on the header: 3.3 V (pin 1), SDA (pin 3), SCL (pin 5) and
ground (pin 6), with short wires.

### A FLIR C5

Plug it in and switch it on. Linux shows it as a webcam, with the grey picture
that is on its own screen. This tool uses the other picture it sends, the
measurement itself with the camera's calibration in every frame, 8.7 times a
second.

- One program at a time can use the camera. While a page here shows pictures,
  the webcam is gone from other tools. It comes back about 12 seconds after the
  last page is closed. When another tool is using the webcam, this one says so
  and leaves it alone.
- The range is the one set on the camera. Change it there, and the page follows.
- The emissivity is set here, on the Surface page, and the one set on the camera
  is not used. The temperature of the surroundings is taken from the camera
  until it is set here.
- FLIR gives 3 °C up to 100 °C and 3 % above that. Against the numbers on the
  camera's own screen, in a scene of 18 to 22 °C, the hottest, the coldest and
  the middle point agreed to within 0.3 °C. In 28 saved
  pictures with parts of up to 48 °C, most agreed to within 0.5 °C.
- Import on the Kept page lists the pictures saved in the camera and brings them
  in over the same cable. Nothing on the camera is changed.
- Other FLIR cameras have other USB numbers and have not been tried.

### Pictures from any FLIR camera

A FLIR camera keeps the temperatures inside its JPEG files. Import on the Kept
page reads them from the camera, from the device's Files or from a browser. Only
the original file works: one that was edited, or sent by a messenger, has lost
them. Checked with files of a C5; others have the same format.

### A second camera for the outlines

Fix a USB webcam beside the thermal camera, and choose From the Inspection
Camera under Outlines. Line the two pictures up once. While the Live page is
open the outlines are taken anew every few seconds, until Follow the Camera is
switched off. The Inspection Camera decides who may see its picture: from
another computer this works only when somebody has allowed that on the device.

## Setting it up

```
ddt fly thermal <user@device>
```

There is no writes switch, because it changes nothing: the only things it
writes to a sensor are the refresh rate and the "picture read" bit, in
registers that are gone with the power. A sensor's own memory is never written.

I2C has to be on, as for Pins and Buses: `dtparam=i2c_arm=on` in
`/boot/firmware/config.txt` and `i2c-dev` in `/etc/modules-load.d/i2c.conf`.

### A faster picture

An MLX90640 sends 1,664 bytes for each update of half its points. The clock of
the I2C bus decides how often that fits:

| Bus clock | Updates a second | Whole pictures a second |
|---|---|---|
| 100 kHz, as Raspberry Pi OS sets it | 4 | 2 |
| 400 kHz | 16 | 8 |

The tool finds out which it is, measures how long a read takes, and picks a
rate that fits. To go faster, put this into `/boot/firmware/config.txt` and
restart. Camera Settings says so on the device too. The tool does not change it,
because it is a setting for everything on the bus, and an MLX90614 and some
older parts stand 100 kHz only.

```
dtparam=i2c_arm_baudrate=400000
```

More than 400 kHz is not worth it: the sensor's calibration memory is made for
400 kHz at most. The tool reads it twice then, and says so if it differs.

## How true the numbers are

- The sensors are good to 1 to 3 °C at best, and only for something that fills
  at least three points across. Surface works out how large that is.
- An MLX90640 needs about four minutes after it gets power. The page counts
  them.
- The emissivities on the Surface page are from Optris' and FLIR's tables. They
  are a starting point, not a measurement.
- Two pictures a second of a part that warms by 10 °C a second are enough to
  put it first. What two parts do within half a second of each other cannot be
  told apart.
- It is not a medical thermometer, a survey camera or a safety device. An alarm
  here is a help, not a guard against fire.

## The arithmetic

`mlx90640.py` and `mlx90641.py` are written from Melexis' datasheets, with the
section named at each step. The tests hold them against the worked examples
printed there and against Melexis' own C library, run on the same words: they
agree to 0.02 °C from -35 to 420 °C, in both reading patterns. Where the
datasheet and the library part, the top of each file says how, and which one is
followed.

## The first hour with a real sensor

The tool was written against pretend sensors. Check these in this order when
one arrives, and correct what is wrong.

1. Connect it with the device off. Within ten seconds of starting, the Live page
   names it. If not, look at I2C in Pins and Buses: 0x33 for an MLX90640.
2. Hold a hand in front and move it to the right. It has to move to the right
   on the screen, and up has to be up. Mirror and Turn the Picture are in Camera
   Settings. Note which way your board had to be set.
3. Set the lens: 55 or 110 degrees. The third letter on the sensor's can tells.
4. Wait four minutes. Point it at a wall: the picture should be even to within
   2 °C, a little noisier in the corners, and as warm as a room thermometer
   says, give or take 2 °C.
5. Measure two things you know: iced water stirred for a minute (0 °C) and a cup
   of water just off the boil (90 to 95 °C, surface Skin or Water, close enough
   to fill the picture). More than 3 °C off in both means that something is
   wrong with the arithmetic or the supply. The supply has to be 3.3 V.
6. Look for points that stand still while everything around them moves. Up to
   four are allowed, and the tool fills them in. A checkered pattern means that
   the two half pictures do not fit together: note the bus clock.
7. Leave it on Live for ten minutes. The status bar should go on saying the
   same number of updates a second.
8. Pull a wire. The page has to say so within a few seconds, and go on by itself
   when the wire is back.
9. Power a board that works from cold on What Is Hot, then one with a known
   fault, or a 10 ohm resistor on 5 V. It has to be number 1.
10. Start a watch with a limit just above a hand's temperature, leave the page,
    and hold your hand in front for five seconds. The notification has to come.
11. For a USB camera: whether its own correction for emissivity is on is not
    known. Compare matte tape on a warm mug with a thermometer at 0.96. If it
    reads high by a few degrees, the camera corrects by itself: set 1.00.

12. For a FLIR: compare the hottest and coldest number with those on the camera's
    own screen, with the same emissivity on both and a cup of hot water in view. They have to agree to within 1 °C.

## Working on it

```
uv run pytest -q
uv run python -m thermal_camera --demo     # http://127.0.0.1:8940/panel?demo=1
```

One thread owns the sensor (`tool.py`). It reads while a page shows pictures, a
watch or a recording runs, or a board is being checked, and lets the sensor be
otherwise. With no sensor it looks for one every five seconds, which is four
empty writes on the bus. numpy is loaded when one is found. A picture goes to
the page as temperatures, and the page does the enlarging and the colours.
