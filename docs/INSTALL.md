# Installation

DDT has two parts: the **console**, a web page where devices and tools are managed, and the **tools**, which run on the device the hardware is plugged into. One machine can be both.

| You have | Install | Then |
|---|---|---|
| One Raspberry Pi | `./install.sh` on the Pi | Open the console from any computer |
| One server or PC | `./install.sh` on it | The same. Tools for the 40-pin header are left out |
| A server and one or more Pis | `./install.sh --console-only` on the server, or Docker | Add Device, Raspberry Pi, for each Pi |

Tested on a Raspberry Pi 3 B+ with 1 GB of memory and a fresh Raspberry Pi OS Lite (64-bit), and on a PC with a fresh Debian 13. On that Pi the console took about three minutes and the six tools ticked for a small device about six more.

## Requirements

- Raspberry Pi OS (64-bit), Debian 12 or newer, or Ubuntu 24.04 or newer, on a 64-bit ARM or x86 processor, with systemd.
- 3 GB of free storage.
- 2 GB of memory for every tool at once. With less, Add Device ticks a few to begin with.
- An internet connection during installation: packages come from Debian, PyPI and GitHub.

## On a Raspberry Pi or a server

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/Syracuse3DPrintingOrg/DansDevTools.git
cd DansDevTools
./install.sh
```

It asks for a password for the console, adds the machine as the first device, and installs every tool that suits it. The address to open is printed at the end.

| Option | Effect |
|---|---|
| `--console-only` | No tools on this machine |
| `--local` | The console answers on this machine only |
| `--port 8795` | Another port |
| `--password-stdin` | Read the password from standard input, for scripts |
| `--remove` | Take the console off. Its data and the installed tools stay |

To update, run `git pull` and `./install.sh` again. The password, devices and settings stay. Then press Update All on a device's Tools page.

| Where | What |
|---|---|
| `/opt/ddt-console` | The program |
| `/var/lib/ddt-console` | Its data: devices, builds, history and keys. Back this folder up |
| `/etc/ddt-console.env` | Settings: address, port, time zone |
| `/opt/ddt/<tool>`, `/var/lib/<tool>` | Each tool and its data |
| `/etc/sudoers.d/ddt-deploy` | Lets the login `ddt-deploy` install tools |

## In Docker

```bash
git clone https://github.com/Syracuse3DPrintingOrg/DansDevTools.git
cd DansDevTools
docker compose up -d --build
docker compose exec ddt python -m ddt_console password
```

The console is at `http://localhost:8795/`. To open it from other computers, start it with `DDT_BIND=0.0.0.0 docker compose up -d`.

The container holds the console only. Tools run on devices, since they need the hardware. To use the Docker host as one, choose Add Device, Server or PC, and give `host.docker.internal` as its address.

Names ending in `.local` are usually not found from inside a container. Use a device's IP address.

## Adding devices

Add Device has three guides:

- **Raspberry Pi**: how to write the card, one command to paste on the Pi, a check of everything an install needs, and the choice of tools.
- **Server or PC**: the same, without the card.
- **ESP32 board**: makes an ESPHome configuration with the board's own key. The first firmware goes in over USB, from your computer or from a device's USB port. After that the console updates the board over Wi-Fi.

The command creates a login called `ddt-deploy`, which opens with the console's key only and may use sudo without a password. Installing packages and services needs that. To take it away: `sudo rm -f /etc/sudoers.d/ddt-deploy && sudo userdel -r ddt-deploy`.

## Signing in

The console has one password, set on the machine it runs on: `sudo ddt-console password`. Nobody can use the console before there is one.

The console speaks plain HTTP. On a home network that is usually acceptable. Do not forward its port to the internet: whoever is in the console has administrator rights on every device. For access from outside, use a VPN, or a reverse proxy with HTTPS.

If a proxy already signs people in (Authelia, Authentik, Pangolin and similar), set `DDT_AUTH=proxy`. The console then has no password and believes the proxy's `Remote-User` and `Remote-Email` headers, so its port must be reachable from the proxy only. Let `/ddt/api/v1/*` through the proxy without signing in: those paths check the publish key themselves.

The tools' own pages have no password and can be opened by anyone on the same network. They only read until writes are allowed for them. Keep devices on a network you trust.

## Settings

In `/etc/ddt-console.env`, or as environment variables of the container:

| Name | Default | Meaning |
|---|---|---|
| `DDT_AUTH` | `password` | `password` or `proxy` |
| `DDT_LISTEN`, `DDT_PORT` | `0.0.0.0`, `8795` | Where the console answers |
| `DDT_HOSTS` | `localhost` | Other names it is opened by, separated by commas. With a password, its IP address and its `.local` name always work |
| `DDT_TZ` | `UTC` | Time zone of the times shown |
| `DDT_PROBE_EVERY`, `DDT_INSPECT_EVERY` | `60`, `300` | Seconds between online checks, and between full readings of a device |
| `DDT_BUILT_IN` | `1` | `0` leaves out the modules that come with DDT |

A file in the secrets folder (`/etc/ddt-console-secrets`, or `/secrets` in the container) is used in place of a key the console makes itself: `ssh_key`, `publish-key.sha256`, and any OTA password or key named in a device's configuration.

## Sending an image to another Docker host

`deploy/deploy.sh` builds the image here and sends it over SSH, for a host that does not build.

1. Copy `deploy/target.local.env.example` to `deploy/target.local.env` and set the host and folder.
2. On the host, create `<folder>/ddt.env` from `deploy/ddt.env.example`, and `<folder>/secrets/` (owned by uid 99, mode 600 files) if you bring keys of your own.
3. Run `deploy/deploy.sh v0.19.1`, or `HEAD`. It keeps a copy of the database and waits for the new version to answer.
