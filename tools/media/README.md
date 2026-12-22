# Media

A media controller for a device's own screen, through Home Assistant. Now
Playing shows the cover, the title and the room, with previous, next, play
and 30 second jumps, and a dial you turn with a finger like a volume knob.
Browse lists your playlists, albums or anything else Home Assistant can
list; a tap plays one, and Shuffle plays it in a random order.

The screen is at `http://<device>:8810/panel`, the same player for a computer
at `http://<device>:8810/`, and its configuration at
`http://<device>:8810/configuration`. `/panel?demo=1` runs it on made-up music.

## The dial

One slow click moves the volume by half a point (`click`). A quicker turn
moves a whole point per click, at most 6 points at a time on the way up. It
never turns past `volume_max`; a volume that is already higher holds there.
Turning down has no limit. A USB volume knob plugged into the device turns
it too, while this screen is open and has been touched.

## Setting it up

```
ddt secret media <device> url         # http://192.0.2.10:8123
ddt secret media <device> ha-token    # a long-lived token of a user that is not an administrator
ddt allow-writes media <device>       # a Dev device only; without it the screen just shows what is playing
```

Then choose the player on the Configuration page. For one player:

```toml
player = "media_player.living_room"
volume_max = 75
```

For a house with several, name a summary sensor and three scripts, so this
screen, a wall tablet and a real knob all follow the same rules:

| Setting | What it is given |
|---|---|
| `summary` | A sensor whose state is `playing`, `paused`, `on` or `off`, with the attributes `title`, `subtitle`, `where`, `kind` (`music` or `tv`), `volume`, `volume_max`, `volume_entity`, `muted` and `art` |
| `scripts.play_pause` | Run with nothing |
| `scripts.volume` | Run with `level`, 0 to 100 |
| `scripts.skip` | Run with `what` (`next`, `previous`, `forward` or `back`) and `seconds` |

Each `[[shelf]]` is a list on Browse: `entity` and `attribute` hold the
items, as a list of `title`, `subtitle` and `id` or as text with `|` between
those three and `;;` between items. `script` is run with `media_id` and
`shuffle`. While the TV is in use a pick asks first.

Only what is in the configuration can be played or changed, and only what is
on a shelf now can be started. Covers are fetched from Home Assistant alone.
