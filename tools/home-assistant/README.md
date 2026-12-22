# Home Assistant

Your Home Assistant dashboards on this device's own screen, from a server
that runs elsewhere on the network.

```sh
ddt fly home-assistant pi@192.0.2.20
echo http://192.0.2.10:8123 | ddt secret home-assistant pi@192.0.2.20 url
```

## Signing in

| Choice | What happens |
|---|---|
| No token | The screen shows Home Assistant's sign-in page. Type with a keyboard plugged into the device, or with Drive on the device's Screen tab in the console. The screen's browser keeps the sign-in over a restart, for as long as Home Assistant accepts it |
| `ha-token` | The screen is always signed in as the token's user |

```sh
your-secret-store-command | ddt secret home-assistant pi@192.0.2.20 ha-token
```

Make the token for a user that is not an administrator. Anyone standing at
the screen can do whatever that user can, locks and garage doors included.

The token is given only to the device's own screen: the relay listens on
`127.0.0.1:8792` and nowhere else.

## How it works

The same relay as the PrintCorral screen (`sitepanel/`). It passes Home
Assistant through, its live connection included, and lets this device's
launcher frame the page. Home Assistant needs no change.
