# Workbench

Controls for a bench on one fast page: the soldering iron, hot air and other
tools with their shut-off timers, smart plugs, lights and scenes, a bench
supply, and a Bench Kill button that turns everything off. Everything goes
through Home Assistant, so the same switches keep working from Home
Assistant's own apps and automations.

The page is at `http://<device>:8760/`, and the bench screen, made for a
7 inch touch screen, at `/panel`. It opens on a desk browser, a phone,
a wall tablet, or full screen on the device's own screen. It has no sign-in
of its own: it is for the bench LAN, or opened through the DDT console.

## The bench screen

`/panel` is one fixed screen for a 7 inch touch screen, 1024x600 up to
1280x720. Nothing on it scrolls, and every switch, slider and button is at
least 44 px. It reads the same layout as the grid page, by column:

| Column | What it shows |
|---|---|
| 1 | The rework tools, one card each: runtime, the section's meter while the tool is the only one on (`power` on the section, or the item's own), and its timer |
| 2 | The bench supply (live volts, amps and watts, the setpoint and limit on a keypad, presets, mode, input voltage and temperature), then plugs side by side |
| 3 | Lights (a switch for each; a dimming lamp gets a thick slider and a colour lamp a strip of whites and colours), then the scenes in one row |

Sections with `page = 2` go on a second page, opened with the grid button in
the header. The header also has Back, Menu (other tools on the device, the
grid view, Configuration and demo mode), the link to Home Assistant, and a
screen lock: tap it while cleaning the screen or working, and hold it to
unlock. Bench Kill takes a press and hold of 1.5 seconds.

Each card lights in its own colour while on: amber and orange for heaters,
cyan for the supply, emerald for plugs, warm white for lights. Tap a timer
for its picker. With the tool on, 15m, 30m and 1h restart the timer for that
long, +15m adds time and No Timer cancels it. With a tool off, the lengths set
what its timer starts with next time; that changes the timer helper in Home
Assistant and needs an administrator, so it works from the Home Assistant
card and is refused from a service whose token is not an administrator's. A
plug runs with no timer until one is picked while it is on.

A supply section's `bridge` names what carries Modbus to it (shown as
"ESP8266 Modbus") and `link` is that bridge's online sensor; without `link`
the supply counts as online while its output switch is available.

`/panel?demo=1` runs the screen on a made-up bench with no Home Assistant, to
try everything, Bench Kill included, before the real entities exist.

## Why it is fast

- One WebSocket to Home Assistant, subscribed only to the entities on the
  layout. Home Assistant sends their states once, then only what changes.
- One event stream to each browser. A change reaches the page as a few
  bytes, and only the tiles showing that entity are redrawn.
- A press is one POST and one service call on the open socket. The tile
  shows it is waiting until Home Assistant reports the new state.
- No framework in the page: one script, one stylesheet, and UIBroker's.
  The service needs about 30 MB of memory.

## The layout

The layout says which entities the page shows, and in which section.
It is a TOML file kept in the state directory (`workbench.toml`), written on
the Configuration page. Check looks every entity up in Home Assistant; Save
needs writes on. Insert example on that page gives a starting point.

```toml
title = "Workbench"

[home_assistant]
url = "http://192.0.2.10:8123"

[header]
readings = [{ entity = "sensor.bench_power", label = "Power" }]
kill = ["switch.soldering_iron", "switch.hot_air"]

[[section]]
title = "Rework bench"

[[section.item]]
entity = "switch.soldering_iron"
name = "Soldering iron"
icon = "iron"
timer = "timer.soldering_iron"
power = "sensor.soldering_iron_power"
```

| Item key | What it does |
|---|---|
| `entity` | The switch, light, fan, scene, automation or sensor |
| `name`, `icon` | What the tile says, and its symbol: `plug`, `iron`, `hot-air`, `desolder`, `heater`, `light`, `lamp`, `overhead`, `strip`, `usb`, `fan`, `cleaner`, `supply`, `scene`, `automation`, `timer`, `power` |
| `timer` | A Home Assistant timer helper that shuts the tool off. The tile shows Off in and a bar, and +15 min adds time with `timer.change` |
| `extend_minutes` | What the + button adds, 15 by default |
| `power` | A sensor whose watts the tile shows. Tap the watts for its history |
| `note` | One line under the tile |

The page is one grid of equal tile slots, as many across as the screen
holds. Sections fill it in layout order, left to right, each as wide as its
tiles (up to four slots), so tiles line up from one section to the next. A
colour lamp takes two slots. `column` from older layouts is still accepted
and no longer used.

A section's `layout` is `tiles`, `buttons` (the default for a section of
scenes) or `list` (rows, the default for a section of automations). In
tiles, an automation is a tile with a switch and a scene is a button. With
`collapse = true` the section moves to the strip above the grid, as one
button with its name and a count, while nothing in it is on. It opens by
itself when something turns on and goes back to the strip when the last
thing goes off; tap it to open or fold it in between. Lights that dim get a
brightness slider; colour lights get swatches; colour temperature lights get
warm, neutral and cool white swatches.

### The timers live in Home Assistant

The page shows timers and extends them; it does not keep time itself. Make
one timer helper per tool with Restore on, so a running timer carries on
through a Home Assistant restart, and one automation that starts it with the
tool (`switch.turned_on`), cancels it with the tool (`switch.turned_off`) and
turns the tool off on `timer.finished`. A state trigger with `for:` does not
survive a restart and cannot be extended.

### A bench supply

```toml
[[section]]
title = "Bench supply"

[section.supply]
name = "RD6006"
output = "switch.rd6006_output"
voltage = "sensor.rd6006_output_voltage"
current = "sensor.rd6006_output_current"
power = "sensor.rd6006_output_power"
set_voltage = "number.rd6006_voltage_setpoint"
set_current = "number.rd6006_current_limit"
input_voltage = "sensor.rd6006_input_voltage"
temperature = "sensor.rd6006_temperature"
mode = "sensor.rd6006_mode"              # "CV" or "CC", or a binary_sensor that is on in CC
protection = "binary_sensor.rd6006_protection"
presets = [3.3, 5, 12, 24]
max_voltage = 60
max_current = 6
```

Any supply that Home Assistant has entities for works: a Riden through an
ESP board running ESPHome's Modbus controller, a Home Assistant integration,
or the power monitor's readings. The steppers and presets change the
setpoints on the page first; Apply sends them, each after a confirmation.
Turning the output on is confirmed too. Turning it off, and Bench Kill, are
not. Setpoints above `max_voltage` and `max_current` are refused.

## Writes

The page only shows until writes are on for it on this device (Allow writes
on the device page in the DDT console, or `ddt allow-writes workbench pi@<device>`). With writes
on it can call only these, and only on entities in the layout:

| Domain | Calls |
|---|---|
| `switch`, `input_boolean`, `fan` | turn on, turn off, toggle |
| `light` | turn on, turn off, toggle, brightness, colour, colour temperature |
| `scene` | activate |
| `automation` | turn on, turn off |
| `timer` | add time |
| `number`, `input_number` | set, for the supply's setpoints, after a confirmation |

Locks, covers, alarms and scripts cannot be put on a layout.

## Setting it up

1. In Home Assistant, make a user that is not an administrator, sign in as
   it, and make a long-lived access token on its profile page.
2. Install the tool: `ddt fly workbench pi@<device>`.
3. Save the token: `ddt secret workbench pi@<device> ha-token < token.txt`
   (it reads the token from stdin), then restart the tool.
4. Open the page, go to Configuration, write the layout, Check, Save.
5. Turn writes on for it from the DDT console.

### History

Tap a tile's watts, or a reading in the header, for a graph of that sensor
over the last hour, 6 hours, day or week. Up to 6 hours it draws every
change Home Assistant recorded; the day is 5-minute averages and the week
hourly averages, from Home Assistant's statistics, so the sensor needs a
`state_class` (power sensors from ESPHome, Shelly and most plugs have one).
Only the layout's readings, plug power and supply readings can be asked for.

### On the device's own screen

With a screen connected when the tool is installed, DDT sets up a kiosk:
cage and Chromium on tty7, showing the bench screen (`/panel`) full screen, as the
system user `ddt-kiosk` under `ddt-workbench-kiosk.service`. It starts and
stops with the tool. Raspberry Pi OS Lite (64-bit) is enough: DDT installs
cage, seatd and Chromium. Chromium needs about 500 MB, so use a board with
2 GB or more. Plug the screen in before installing; with none connected the
kiosk is left out and the page is only on the network.

When other DDT tools are installed on the same device, the bench screen's
Menu and the grid page's Screens button list them. It lists them, with whether each is answering, and opens one
full screen over the workbench with a Workbench button at the top to come
back, so a Pi's screen can move between tools without a keyboard.

The grid page's Kiosk layout drops the theme controls and enlarges every target for a
finger. Any browser can ask for it with `?layout=kiosk`, which a wall tablet
keeps.

### In a Home Assistant dashboard

The workbench also comes as a Home Assistant card, `custom:workbench-card`.
It draws the bench screen (`view: panel`, filling the window below the card's
top) or, written with `--grid`, the grid page, from the same layout, but inside the dashboard: it
reads states from the dashboard's own connection and calls services as
whoever is signed in to Home Assistant. There is no second sign-in, no frame,
and the workbench service does not need to be running for it.

1. Write the card and its configuration from a layout:

   ```
   uv run python -m workbench ha-card OUT --layout workbench.toml
   ```

   `OUT/workbench-card.js` is the card (about 160 KB, the styles included).
   `OUT/workbench-card.yaml` is the card's configuration with the layout
   written out. Add `--web` for the web look instead of the touch-panel look.
2. Copy `workbench-card.js` into Home Assistant's `/config/www`.
3. Under Settings, Dashboards, Resources, add `/local/workbench-card.js?v=1`
   as a JavaScript module. Raise `v` each time the file changes, so browsers
   load the new one.
4. Paste `workbench-card.yaml` into a dashboard as a manual card. It suits
   a Panel view, or a full-width section.

The card holds no token and no address, so it is safe in `/config/www`,
which Home Assistant serves without a login. It follows the dashboard's
light or dark mode. The card does not read the writes switch: it can do
whatever the signed-in user can, and it still asks before turning a supply's
output on or changing its setpoints. After changing the layout, write the
card's configuration again and paste it over the old one.

A Webpage card pointing at the workbench's own address also works, but an
SSO proxy's sign-in page cannot show inside a frame, so each browser has to
sign in in a tab first. The card avoids that.

## Files

| Path | What |
|---|---|
| `/var/lib/workbench/workbench.toml` | The layout |
| `/etc/ddt/workbench.ha-token` | The Home Assistant token |
| `/etc/ddt/workbench.allow-writes` | Present while writes are on |

Run it anywhere else with `WORKBENCH_STATE_DIR`, `DDT_ETC` (for the writes
switch and the token) and, optionally, `WORKBENCH_HA_URL`:

```bash
uv run python -m workbench --host 0.0.0.0 --port 8760
```
