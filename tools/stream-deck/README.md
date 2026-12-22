# Stream Deck

An Elgato Stream Deck as the key panel of a DDT device: a key for each tool
on the device, and each tool's own keys once it is open. With the launcher
installed the deck and the screen follow each other: press a tool's key and
the screen opens it, touch a tool on the screen and the deck shows its keys.

Every key can be changed on its page, at `http://<device>:8770/` and on the
launcher, with or without a deck plugged in. The page shows the keys exactly as
the deck does, because the same code draws both.

## Decks

| Deck | Keys | USB id |
|---|---|---|
| Stream Deck Module 6, Mini, Mini MK.2 | 6 (3 by 2) | `0fd9:00b8`, `0063`, `0090`, `00b3` |
| Stream Deck Module 15, MK.2, Original V2 | 15 (5 by 3) | `0fd9:00b9`, `0060`, `006d`, `0080`, `00a5` |
| Stream Deck Module 32, XL, XL V2 | 32 (8 by 4) | `0fd9:00ba`, `006c`, `008f` |

Other decks with screens on their keys (the Neo and the Plus, with 8) work the same way. The first one found is used, and
one plugged in later is picked up within a few seconds.

## The keys

| Page | Keys |
|---|---|
| Home | A key for each tool, with its logo. Press one to open it on the screen. An amber dot means that it does not answer, a blue line that it is on the screen now |
| A tool | Home first, then the keys the tool offers. It shows while the tool is open. A tool with no keys leaves Home on the deck |
| Your own | Whatever you put there. A key on another page leads to it |

A key that is on is lit in its colour; one that is off is dark with a coloured
icon. When a page has more keys than the deck, the last key is More. Bench Kill
fills from the left while it is held and fires after 1.5 seconds. A press that
is refused says why on the key for two seconds: Writes off, Offline. While a
tool takes its time an arc turns on the key, and the other keys go on working;
a second press on something else says Wait and is not done later.

A press that needs a confirmation, such as turning the bench supply's output
on, is not offered from the deck: confirm it on the screen.

## Changing the keys

| To do this | Do this |
|---|---|
| Change a key | Tap it: its name, icon, colour, and whether it shows both or one of them |
| Move a key | Drag it to another place, or Move and then tap the place. The two change places |
| Put something on a key | Tap an empty key and choose from the list, or drag from the list onto any key |
| Choose an icon | Search over 2,000 icons by what they show, or send a picture of your own |
| Make a page | Tap the page's name, then New Page. A key that leads to it is in the list under Pages |
| Take a change back | Undo, up to 40 steps |

The list has every tool, every key the tools offer, the pages, and what the
device itself does: a picture of the screen (into Files, and into the job that
collects), the screen off and on, the deck brighter, dimmer or off, and a clock.

A page is automatic until it is changed, and an automatic Home gets a key for
each new tool by itself. A changed page stays as it was left, and can be made
automatic again. Each deck size (6, 8, 15 and 32 keys) has a layout of its own.
A key that has to be held at the tool has to be held wherever it is put.

## Configuration

| Setting | Default | What it does |
|---|---|---|
| Brightness | 60% | The keys' brightness |
| Dim after | 10 minutes | Dim when no key has been pressed for this long; 0 never dims. The first press only wakes the deck |
| Dimmed brightness | 10% | The brightness while dimmed |
| Turned 180 degrees | off | For a deck mounted with the cable at the top |

## Installing it

```sh
ddt fly stream-deck pi@192.0.2.20
```

It needs `libhidapi-libusb0` (installed for it) and a udev rule that lets the
`plugdev` group open Elgato devices, which the install puts in
`/etc/udev/rules.d/70-ddt-stream-deck.rules`. Unplug and plug the deck back
in once after the first install if it was already connected.

## Offering keys from a tool

A tool offers keys with `deck = "/api/deck"` (any path) in its manifest:

- `GET` answers `{title, keys: [{id, label, detail, icon, tone, state, hold}]}`.
  `icon` is a name from [Lucide](https://lucide.dev/icons), or `soldering-iron`;
  without one the key gets an icon that suits its tone. `tone` is `heat`,
  `light`, `plug`, `danger`, `tool`, `nav`, `teal`, `violet`, `pink` or
  `neutral`; `state` is
  `on`, `off`, `action` or `unknown`; `hold: true` makes a key fire only after
  being held.
- `POST {id}` presses one. An error's `detail`, or a `note` in the answer, is
  shown on the key.

The deck reads the keys again every second while one of them is on it. Both
calls come from the same device, on 127.0.0.1.

## Reliability

The deck runs in a thread of its own. Images are written only while holding
the deck's lock, presses are queued from the library's reader thread and
HTTP runs in a worker, so a slow tool never stops the keys. A deck that
opens but will not reset is closed again, three failed opens in a row reset
it at the USB level, and a watchdog exits the service (code 70) for systemd
to restart if a write hangs for 30 seconds.

## Development

```sh
cd tools/stream-deck
uv run pytest -q
```

The icons are Lucide's (ISC), the letters are Inter (OFL); their licences are
beside them in `stream_deck/assets`. `scripts/make_icons.py` makes the icon
file from a newer Lucide.

The tests drive the controller with a pretend deck of 6, 15 and 32 keys, so
no deck is needed.
