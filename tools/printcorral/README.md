# PrintCorral

The kiosk screen of a PrintCorral
server that runs elsewhere on the network, on this device's own screen: every
label printer, its state and the stock loaded in it. Tap a printer for Change
labels, Test print, and Pause or Resume. No print server is installed here.

```sh
ddt fly printcorral pi@192.0.2.20
echo http://192.0.2.10:8631 | ddt secret printcorral pi@192.0.2.20 url
```

It opens from the launcher. A device without the launcher shows it full
screen by itself.

## How it works

PrintCorral does not let other pages frame it, and the launcher opens every
tool in a frame. A small relay (`sitepanel/`) on `127.0.0.1:8791` passes the
server through and lets this device's launcher, and nothing else, frame the
page. The server needs no change, and its own sign-in and roles still apply.
It sees every request as coming from this device.

The relay does not listen on the network. From another computer, open
PrintCorral itself, or watch this screen on the device's Screen tab in the
console.

## Development

```sh
cd tools/printcorral && uv run pytest -q
```

These tests cover the relay for both tools that use it.
