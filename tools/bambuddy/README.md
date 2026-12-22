# Bambuddy

The print panel of a [Bambuddy](https://github.com/maziggy/bambuddy) server
that runs elsewhere on the network, on this device's own screen: each 3D
printer, its filament, and the next job. Bambuddy stays the one program that
talks to the printers. Nothing here does.

```sh
ddt fly bambuddy pi@192.0.2.20
echo http://192.0.2.10:8000 | ddt secret bambuddy pi@192.0.2.20 url
```

It opens from the launcher. A device without the launcher shows it full
screen by itself.

## Settings

| Setting | What it does |
|---|---|
| `url` | The server's address |
| `bambuddy-key` | A Bambuddy API key that keeps the screen signed in. Without one it shows Bambuddy's sign-in page, when Bambuddy asks for one |
| `page` | The page it opens on, such as `/spoolbuddy`. Without it, Bambuddy's own first page |

```sh
your-secret-store-command | ddt secret bambuddy pi@192.0.2.20 bambuddy-key
echo /spoolbuddy | ddt secret bambuddy pi@192.0.2.20 page
```

Anyone standing at the screen can do whatever the key can, starting a print
included. Make a key for this screen with no more than it needs. It is given
only to the device's own screen: the relay listens on `127.0.0.1:8793` and
nowhere else.

Reload, in the launcher's bar, goes back to the page it opens on.

## How it works

The same relay as the PrintCorral screen (`sitepanel/`), its live connection
included. Bambuddy needs no change.
