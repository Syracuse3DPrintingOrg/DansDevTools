# Inspection Camera

A USB microscope or webcam as an inspection station: look at a solder joint,
measure a part, compare a board with a good one, read what is printed on a
chip or a bag, and keep pictures with notes.

The screen is at `http://<device>:8890/panel`, and `/` shows the same page.
`/panel?demo=1` runs all of it on a made-up board.

## The pages

| Page | What it is for |
|---|---|
| Live | The picture, to pinch and drag. Freeze, rotate, mirror, grid, crosshair, focus peaking, and a focus bar that remembers the sharpest point. Take Picture, clips of up to a minute, time lapses |
| Measure | Distance, diameter from three points, angle, area, and pitch over a row of pins, in mm, mil or inches |
| Compare | A reference picture beside the live one, over it, blinking with it, or Differences, which marks what is missing, turned, extra or different |
| Read | QR codes, Data Matrix, bar codes, and the text on a chip or a label |
| Pictures | What was kept: notes, tags, measuring afterwards, and a report of several as one PDF or web page |
| Inspections | A checklist of places on a board, each with a picture and pass or fail, kept as a record |

Copy to Files puts pictures, clips and reports with the device's files, from
where they go on a USB stick.

## Measuring

Calibrate first: point at the two ends of something of known size, such as a
row of header pins, a ruler or a coin. A calibration is kept by name and holds
for one camera, one resolution and one magnification. When the camera, the
resolution or the camera's own zoom is another one, readings go back to pixels
and the page says why. The zoom ring of a microscope is not known to anybody
but you: name the calibration after its mark.

The ± is how far off a reading may be, 19 times in 20. It counts how the
points were placed (half a pixel at best, more on a small view), the
calibration, and how true the thing was that it was made from. It does not
count what the lens bends near the edges, or a part that stands higher than
the thing the calibration was made from: keep both flat, at the same height,
near the middle.

## Comparing

The two pictures are aligned automatically when the board lies within a
quarter of the picture's width and 8 degrees of where it lay. Further off,
Align takes the same two spots on both. Differences works on a copy 480 pixels wide, so a part has to be about
ten of those pixels large to be seen. It sees neither a wrong value that looks
the same nor a cold joint.

## Reading

| Label | Shown as |
|---|---|
| Digi-Key and Mouser bags (ISO/IEC 15434) | Part number, quantity, maker, date code in words, lot, orders, country |
| LCSC bags | Part number, quantity, order, LCSC number |
| Reels with one field to a bar code (`1P`, `Q`, `1T`, `9D`) | One label |
| GS1 codes | Item number, lot, dates, serial number |

Look Up shows a web address as a code for your phone. The device asks no web
site itself. Text is read by Tesseract, whichever way round the chip lies, and
each line says how sure it is. On the device's own screen a marking such as
`103` can be looked up in the Bench Reference.

## The camera

Any camera that works on Linux by itself (UVC) will do. It is opened when
somebody looks and closed two seconds after the last one has gone; the bar at
the bottom says when it is on. One program at a time can use a camera. Several
pages can look at it through this tool.

JPEG frames go from the camera to the page as they are. A camera that sends
only raw pictures (YUYV, UYVY, NV12, grey) gets them made into JPEG here, which
costs processor time and is slower at high resolutions.

What you set by hand (resolution, exposure, focus, light, colour) is
remembered for that model of camera and set again when it is plugged in.
Nothing else is changed on it, so this tool has no writes switch.

Network cameras are not for this tool.

## Setting it up

```
ddt fly camera <device>
```

The camera is seen on the device's own screen only. To look from a computer,
tap the lock at the top of its screen and allow other computers. There is no
sign-in, so from then on everyone on the network can turn the camera on, look
through it and see its pictures, until the lock is closed again.

Pictures, clips and records are in `/var/lib/camera`. Clips and time lapses
are AVI files (Motion JPEG) of at most 60 MB, which VLC and Windows play. New
ones are refused when less than 512 MB is left on the device.

## How it is put together

| Path | What it is |
|---|---|
| `inspection_camera/v4l2.py` | The kernel's camera interface, with the standard library |
| `inspection_camera/cameras.py` | Which `/dev/video` nodes are cameras |
| `inspection_camera/stream.py` | One capture for everybody who looks |
| `inspection_camera/labels.py`, `read.py` | What codes and labels say, and the text reader |
| `inspection_camera/static/geom.js`, `focus.js`, `diff.js` | The sums: sizes, sharpness, differences. The page and the tests use the same files |
| `inspection_camera/static/view.js` | The picture on the screen, its zoom, and the loupe |
| `inspection_camera/demo.py` | The made-up board and cameras |

```bash
uv run pytest -q
```

The tests need no camera. `tests/abi.c` asks the C compiler for the kernel's
structures and compares them with `tests/abi.txt`, which x86-64 and arm64
answered alike. The sums run with `node` and are skipped where there is none.
