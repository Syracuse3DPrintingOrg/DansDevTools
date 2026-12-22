# Launcher

The home screen of a DDT device: every tool installed on it, one touch to
open each, and the device's own settings. Install it on any device with a
screen, and the screen belongs to the launcher from then on: other tools'
pages open inside it instead of each taking the screen with a kiosk of its
own.

The page is at `http://<device>:8700/`. The device's own screen shows it full
screen (cage and Chromium, turned by `ddt screen --rotate`).

## Using it

| To do this | Do this |
|---|---|
| Open a tool | Tap its tile. The line under the name is what the tool says of itself right now |
| Go back home | Home, at the bottom of every tool |
| Go back a step | Back, or swipe in from the left edge |
| Change the brightness, take a picture of the screen, see notifications, go to the last tool | Pull down from the top edge, in any tool, or tap the clock |
| Pin, stop, restart or read about a tool | Hold its tile |
| Start a stopped tool | Tap it. If another tool holds the same hardware, it says which one stops |
| Type | Tap a text box: the keyboard comes up |
| Find something | Search, at the top |

The panel that pulls down has light or dark, Keep Awake, Screen Off, Picture,
Clean Screen (touches do nothing for 30 seconds), brightness, the tools used
last, and notifications.

**Jobs** gathers what the tools save about one board or one repair. Start a job,
and until you stop it every file that any tool saves goes into it, with the
tool's name and the time. Write notes, give each file a caption, put them in
order, and Make a Report prints it all: the pictures, and for each table how
many rows it has and from where to where each column goes. The files stay in
Files and a job points at them, so a file deleted there goes from the job, and
deleting a job deletes no file. Copy to USB Stick takes the files and a fresh
report. From a computer, a job can be read and downloaded as one zip.

**Files** holds pictures of the screen and what tools save. Copy them to a USB
stick on the device, or open the launcher's address on a computer. **Settings**
has the display (brightness, theme, when the screen rests), the network and
Wi-Fi, the tools with their memory and logs, storage, the time zone, the
device's health, and restarting or shutting it down.

The screen dims after 10 minutes and turns off after 30, unless set otherwise.
The touch that wakes it presses nothing. A serious alert wakes it too.

## What only the device's own screen may do

The page has no sign-in and can be opened by anyone on the bench network, so
everything that changes the device is taken only from the device itself: a
request from loopback, to loopback, that no proxy passed on. From another
computer the same pages show, and can only open tools on the screen and
download files. Drive in the DDT console works, because it uses the device's
own screen.

Those changes go through a small root service, `ddt-launcher-helper`, on a
Unix socket only the launcher can open. It has a fixed list of things it does
(`launcher/helper.py`), takes no paths or commands, and reads which units a
tool owns from DDT's install record.

## Installing it

```sh
ddt fly launcher pi@192.0.2.20
```

On install it takes the screen: the kiosk units of tools already on the
device are removed, and their pages open inside the launcher. Tools flown
afterwards skip their own kiosk while the launcher is installed, and the
`screen` claim no longer stops one tool when another starts. Remove the
launcher and fly a tool with a kiosk again to give that tool the screen.

It also installs the kiosk browser's add-on (`ddtlib/kiosk_ext`), which gives
every page on the screen the keyboard and the edge gestures.

## For tools

A tool on the touch kit (`benchkit/touch`) gets all of this by itself. A page
shown inside the launcher has `in=launcher` in its address and may talk to it
with `postMessage`:

| Message | What it does |
|---|---|
| `{ddt: "hello"}` | The tool has a Home of its own: the launcher hides its bar |
| `{ddt: "home"}` | Back to the home screen |
| `{ddt: "open", name: "<tool>", path: "/panel?page=x"}` | Open another installed tool, on one of its pages |
| `{ddt: "panel"}` | Open the panel |
| `{ddt: "notify", title, text, tone}` | Leave a notification |
| `{ddt: "save", name, blob}` | Keep a file in Files, and in the job that collects |

Messages are taken only from the tool shown, at its own address. In
`tool.toml`, `summary` gives the line on the tile and the alerts, `category`
the section, and `panel` the page to open for a tool from another repository.

## API

| Call | What it does |
|---|---|
| `GET /api/tools` | `{device, address, tools: [{name, title, description, port, path, deck, category, up, line}]}` |
| `GET /api/screen` | What the screen shows: `{open: "<tool>" or "", path, seq}` |
| `POST /api/screen` | `{open: "<tool>"}` shows a tool, `{open: ""}` the home screen |
| `GET /api/events` | Server-sent `screen` and `notice` events |
| `GET /api/device` | Model, address, temperature, memory, storage |
| `GET /api/files`, `/api/files/<name>` | What is in Files, with the jobs each file is in |
| `GET /api/jobs`, `/api/jobs/<id>` | The jobs, and one with its files. `/report.pdf`, `/report.html` and `/files.zip` under it to take it away |
| `GET /healthz` | `{ok: true}` |

The Stream Deck tool uses these, so the deck and the screen follow each
other. Posts from another site's page are refused.

## Development

```sh
cd tools/launcher
uv run pytest -q
LAUNCHER_TOOLS_DIR=../../ uv run python -m launcher --port 8700
```
