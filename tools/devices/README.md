# Smart Devices

The bench for the Wi-Fi smart home devices of a house: find them, see how each
one does, use it, set it up, update it, back it up, label it, and hand it to
Home Assistant. It speaks to each device directly, on the local network.

The screen is at `http://<device>:8870/panel`, and the same page works at a
desk. `/panel?demo=1` shows it on a made-up house.

| Page | Answers | With |
|---|---|---|
| Devices | What is here, and what is wrong with it? | A search, then each device with its model, address, state and power, those that need a look first |
| Set Up | How do I get this new one working? | The steps for its maker on a phone, then name, settings, address and label. Recipes for the settings every device gets |
| Updates | Which have newer firmware? | One button, one device after another, stopping at the first that does not come back |
| Backups | What if a device forgets everything? | Configurations kept here, compared and put back |
| MQTT | What is said on the broker? | A tree of topics as they fill, a chart of each value, and Home Assistant's discovery messages checked |

## What it speaks to

| Kind | How | It can |
|---|---|---|
| Shelly, first generation | HTTP | Everything below |
| Shelly Plus, Pro, Gen3 and Gen4 | RPC over HTTP, or HTTPS when the device insists | Everything below |
| Tasmota | `/cm` commands, the console, the upgrade page | Everything but a cloud, which it does not have |
| WLED | JSON API | Use, name, power-on state, time zone, MQTT, address, update, backup |
| ESPHome with `web_server:` | The event stream and REST | Use, readings, live log, update, and a backup of its numbers and choices |
| ESPHome without it | mDNS, and ESPHome's update protocol | Name, version and firmware from a file. Its own encrypted connection is Home Assistant's |
| TP-Link Kasa, older firmware | Port 9999 | Use, name, power readings, restart |
| TP-Link, newer firmware | Its answer to a search | Name it. It wants the owner's TP-Link account for more |
| Govee | The LAN API, when LAN Control is on in its app | Switch, brightness, colour |

Settings: name, what happens after a power cut, time zone, MQTT server, the
maker's cloud, a password, a fixed address, and the newest firmware. Each is
read back from the device afterwards. The report says Changed, Already So,
Refused (the device said no), Did Not Take (it said yes and kept the old
setting), Not Confirmed (it cannot show it) or Not Offered.

## Finding devices

A search asks for introductions (mDNS, and one question to TP-Link and Govee
devices), then tries ports 80 and 6053 of every address on the attached network
once. What answers on port 80 is asked for its front page, and for `/shelly`
only when something points that way. Search Another Range takes a private range
of up to 1,024 addresses, for devices on a network of their own.

A device is known by its MAC address. When the router gives its address to
another device, nothing more is sent there until a search has found the first
one again.

## With writes on

```
ddt allow-writes devices <device>    # a Dev device only
```

Without it the tool reads. Several of these devices change state on a plain GET,
so `asks.py` lists the requests that are known to be harmless, and everything
else is a change. `door.Door.change` is the only way for one of those: it reads
the writes switch for every request and leaves a line in History.
`tests/test_door.py` holds the whole tool to it.

| Asked about first | |
|---|---|
| A device marked Ask Before Switching | On by itself when a name says heater, pump, fridge, garage, router and the like |
| Turning off more than 300 W | Whatever the device is called |
| Every button of an ESPHome device | It may restart or reset it |
| Restarts, firmware, restores, new addresses | Each device is named, always |
| Publishing to a broker | With the topic and the message |

## Passwords

A device's password is kept for the address it was given for, in
`/var/lib/devices/secrets.json` (mode 600), and is sent only once that device
has asked for one. At a new address the page asks whether it goes along. The
same goes for the broker, the label server and a recipe's MQTT server. No page
and no answer of the tool ever shows one.

A Tasmota backup holds the password of its Wi-Fi, since that is how Tasmota
writes its configuration. The page says so before such a backup is saved to
Files. No other backup holds a password, and none can be put back from one.

## Labels

Print goes through a PrintCorral
server: its address, an API key with the permissions `read` and `print`, a
printer and a label design, all set under Label Printer. A design with the
fields `name`, `ip`, `mac`, `model`, `flashed` and `features` fits. Without a
server the label is shown with its code and saved to Files as a picture.

## What it talks to outside

| Service | When | What it is sent |
|---|---|---|
| api.github.com | Twice a day, unless turned off in Settings | Three requests for the latest release of Tasmota, WLED and ESPHome |
| github.com and its download hosts | A WLED device is updated | The request for one file, which is checked against the release's own sum |

Shelly, Tasmota and some ESPHome devices fetch their firmware themselves.

## Limits

- ESPHome keeps its name, Wi-Fi and power-on state in its configuration file,
  so those are changed there. An update has to be an `ota` file. Firmware
  that takes only encrypted updates is updated from ESPHome.
- A Tasmota device with an ESP32 updates itself from its own address. A file
  is for those with an ESP8266.
- A Shelly takes no firmware file.
- Putting back a Shelly backup restores its settings, not its schedules, web
  actions and scripts, which are kept in the backup to read.

## Tests

```bash
uv run pytest -q
```

They use the made-up house of `pretend.py`, whose devices are written from
their makers' published documents, small servers on this machine's loopback, and
a tiny MQTT broker: no network, no devices.
