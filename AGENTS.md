# DDT: notes for agents

DDT (Dan's Dev Tools) is meant to be shared. Nothing about one site goes
into this repository: no LAN addresses, host names, user names, credential
names, people's names, or a site's tools. Those live in a catalog repository
and in the deploy host's own files. Examples use `192.0.2.0/24`,
`example.com` and generic names.

## Layout

| Path | What it is |
|---|---|
| `ddtlib/manifest.py` | Reads and checks `tool.toml` |
| `ddtlib/bundle.py` | Packs a tool or firmware image from a catalog |
| `ddtlib/flight.py` | Every SSH step: install, start, stop, remove, inspect |
| `ddt` | The command line. Standard library only, like `ddtlib/` |
| `console/ddt_console/` | The console app: `app.py` routes, `store.py` validation and reads, `jobs.py` the runner, `probe.py` background checks, `proxy.py` the tool viewer, `live.py` what a device's launcher says of it, `ota.py` ESPHome uploads |
| `ddtlib/catalog.py` | The built-in catalog and a site's, read as one |
| `ddtlib/hardware.toml`, `hardware.py` | Testers, protocols, adapters and the matrix |
| `tools/` | DDT's built-in tools (bus-monitor, power-monitor, workbench), each a uv project |
| `ddtlib/kiosk.py` | The cage and Chromium unit for a catalog tool with `kiosk` in its manifest |
| `benchkit/` | Shared by the built-in tools, linked into each as `tools/<name>/benchkit`. Standard library only |
| `sitepanel/` | Shows another server's page inside the launcher. Shared by `printcorral`, `home-assistant` and `bambuddy`, linked into each like `benchkit`. Loopback only: keep it that way, since it lifts the server's own framing rule |
| `benchkit/touch/` | The touch kit every tool's device screen is built from. `README.md` there is the reference and the rules for a screen: read it before writing one |
| `ddtlib/kiosk_ext/` | The browser add-on for a device's screen: the on-screen keyboard and the edge gestures, on every page it shows |
| `benchkit/maps/` | Modbus register maps, one TOML file per device model |
| `ddtlib/module.py` | `ddt new`, `check-module` and `pack`, and reading a packed module |
| `ddtlib/login.py` | The login `ddt-deploy` the console uses on a device |
| `console/ddt_console/` `auth.py`, `account.py`, `wizard.py`, `modules.py` | Signing in, Settings and About, Add Device and Add Module, the built-in modules |
| `install.sh`, `compose.yaml` | Installing the console on a machine, or in Docker |
| `deploy/` | Dockerfile, `deploy.sh` for another host, the `ddt sync` timer |
| `examples/catalog/` | The catalog the tests use |

## Rules

- `ddtlib/` and `ddt` use the standard library only: they run on any machine
  with Python 3.11.
- Every value from a form, a manifest or the API is checked before it reaches
  a shell or a path: names, addresses, ports, unit names, credential file
  names, relative paths. Add the check in `manifest.py` or `store.py` with the
  field.
- A remote step is one `bash -euo pipefail -c '<script>'` argument (see
  `flight.Host.run`). Never pass a multi-line script to ssh any other way.
- Production devices are never changed. `jobs.check_request` and
  `jobs.execute` both refuse; keep both.
- Built-in tools only read until writes are on. Anything that sends, writes a
  register or sets an output goes through `benchkit.gate.require_writes`
  and a one-time confirmation. Home Assistant is only ever read, except by
  the workbench, whose job is to switch things: it needs writes on, acts
  only on entities in its layout and only in the domains `Bench.plan`
  allows, and confirms each supply output-on and setpoint. Turning things
  off is never confirmed.
- The console never clones a repository and holds no git credentials:
  `ddt sync` on the dev machine reads heads and publishes.
- Built-in tools and bundles are shared: `ddt share-check --all` must print
  clean for them. Register maps say `verified_on_hardware = false` and where
  they came from until a bench has confirmed them.
- Built-in tools run on Python 3.11 (Raspberry Pi OS bookworm). The console
  runs on 3.14 in its container.
- Signing in is `auth.py`: one password, or a proxy in front
  (`DDT_AUTH=proxy`). The guard in `app.py` refuses every path that is not in
  `auth.OPEN`, and each WebSocket checks `_ws_ok` itself, since the guard does
  not see them. Anything for machines goes under `/ddt/api/v1/` and checks the
  publish key.
- The console may run on the device itself, so its requests can come from
  127.0.0.1. A tool that lets the device's own screen do more must also refuse
  a request with `X-Forwarded-For`, and `proxy.py` and `live.py` always send it.
- Tools run on a Pi or a server with a login: ask `store.runs_tools(d)`, never
  `d["kind"] == "pi"`. Only `needs = ["gpio"]` and the interfaces are a Pi's own.
- Every module names its version, author, license and homepage in `tool.toml`,
  the version the same as in `pyproject.toml`. `ddt check-module --all` must
  print ready for the built-in ones.
- What DDT includes, installs, asks or learned from is in `ddtlib/credits.toml`,
  with its licence text in `licenses/` when it is included. After a change there
  or to a lock file run `scripts/packages.py`, then `scripts/credits.py`. No GPL
  code goes into this repository: a module that needs it lives on its own.
- An installed console has no git and no checkout. The modules in `tools/` are
  packed by the console when it starts (`modules.py`); a build sent with
  `ddt publish` is never replaced by them.
- Interface: UIBroker, vendored in `console/ddt_console/static/uibroker/`
  with `uibroker_theme.py` beside the app. Follow its `docs/RULES.md`. Never
  edit the vendored files; upgrade with
  `python3 <UIBroker>/scripts/install.py console/ddt_console/static --py console/ddt_console`.
  `static/app.css` holds only DDT's own layout, on tokens only, and
  `check_app.py console` must print clean. Badges come from
  `templates/_ui.html`.
- The console follows the launcher's look and its section order
  (`store.SECTIONS`). A change to what `/api/tools`, `/api/device`,
  `/api/screen`, `/api/notices`, `/api/gear` or `/api/files` answers in
  `tools/launcher` needs the same change in `live.py`.
- Every tool has the same absolute paths, so nothing served without its
  `/open/<device>/<tool>/` may be cached: redirect it (`proxy.redirect`). A new
  way for a page to make a request goes in `static/open.js`.
- The console's policy blocks inline script, silently: a `confirm()` in an
  `onsubmit` never asks. Use `details.confirm`.
- OTA uses `esphome.espota2` pinned in `console/pyproject.toml`. Bump it with
  the ESPHome version the firmware is built with.

## Working here

- Tests: `cd console && uv run pytest -q`, and `uv run pytest -q` in each
  `tools/<name>/`.
- The touch kit and the kiosk's add-on: `uv run --with playwright==1.66.0 python3
  scripts/touch_check.py` drives them with real touches. Run it after any change
  to either.
- Every tool has a web page for a computer at `/` and the device's screen at
  `/panel`. The kit makes the first from the second (`web.page(desk=True)`,
  `benchkit/touch/desk.css`): look at both after a change to a screen, at 1440
  and 390 wide, and run `scripts/desk_check.py` after a change to the kit.
- A tool's screen: `scripts/press_all.py URL` presses every button on every page
  and reports script errors and leaked values such as null. Run it on the tool
  with fakes or a demo before a commit, never on a device: it presses Delete
  and Run too.
- Version: `console/ddt_console/__init__.py`, `console/pyproject.toml` and
  `ddtlib/__init__.py` move together. Add a CHANGELOG entry.
- Deploy: `deploy/deploy.sh <tag or HEAD>`. Image builds are heavy: run them
  where a runaway build cannot hurt other work.
- Commits: imperative, plain, with the configured identity and GitHub's
  noreply address, never a personal one.
- No AI attribution anywhere: not in commit messages, pull request, issue or
  release text, code comments or workflow comments. No co-author trailers
  naming a tool, no footers, no session links.
- `tools/network` test ports: `root/helper.py` alone decides what may be taken
  (USB adapters only, never the way into the device). Run
  `tools/network/tests/kernel/run.sh` after a change to it or to `worker.py`.
- `tools/network` opens its raw sockets with a kernel filter. On a trunk port,
  drop frames that carry a VLAN tag (PACKET_AUXDATA) before believing their
  ARP: they belong to another network.
- Cloudflare's speed test gives any size up to 10 MB and only a few round
  sizes above that. Others get a 403 that looks like a block.
- `tools/header` offers an I2C bus by which controller it is, never by number:
  a touch screen is on one of the others. Keep `i2c.buses` an allow-list.
- A Raspberry Pi leaves a pin driven when the program holding it dies. Set it
  back to an input before letting go, and again at start.
- Something one page calls in another must exist before that page is first
  opened: the touch kit builds pages when they are shown.
- The device's place is kept by the Map. A tool that needs it asks
  `http://127.0.0.1:8840/api/place`; do not keep another copy.
- The top `.gitignore` ignores every folder named `data/` or `secrets/`, and
  the wheel leaves them out too: name a tool's bundled files something else.
- A pinout in `tools/reference` needs two sources and the face each one shows.
  Looking into a socket is the same as its plug from the wire side; the plug's
  end is the mirror.
- A tool that opens a serial port opens it with `exclusive=True`, asks
  `benchkit.ports.holder(path)` first, and shows the port as in use by that
  tool. Never open a port to see whether it is free: that restarts many boards.
- `tools/power-monitor`: `power-minutes.db` is only a summary of `power.db` and
  can be deleted. Screen settings go in `panel.json`, never in
  `channels.json`, which the web page rewrites whole. An engine error reaches
  the screen only through `words.plain()`: add a row there when a driver gains
  a new error. A stored password goes only to the address it was given for
  (`vault.py`), redirects included.
- `tools/power-monitor`: only `discharge.py` switches a load on. Whatever ends a
  test goes through `_halt`, which sends Off until the load says it is off. Do
  not trust a DL24's own cut-off.
- Never ask a KM003C for more than its ADC block over HID: an answer longer than
  64 bytes is reported to restart it. A FNIRSI tester freezes when its start
  commands come without a pause (10 ms each).
- An OWON XDM meter and an Owon supply both answer `*IDN?` with OWON: go by the
  model. After a change of function an XDM sends the old value in the new unit
  for about a second.
- `tools/scope`: every request to a 6022 stops its sampling and ends a packet
  early. Queue reads before a burst, and never read in turns while streaming:
  the scope holds 2 KB. After a change to `usbfs.py`, `hantek.py` or
  `stream.py`, run `tests/kernel/run.sh`.
- An `OSError` made with a number and a text prints "[Errno 16]" in front of it.
  Override `__str__` before showing one.
- Anything that writes firmware asks `benchkit.builtin` right before it writes
  (`refusal(find(on_port(port)), "<this tool>")`, or `flight.flash_usb`, which
  does): a tester has boards of its own on USB, and one that is marked as built
  in is written only by the tool it is for. The file is `ddtlib/built_in.py`,
  linked into benchkit.
- avrdude 7.1 takes no lock, so `benchkit.ports.holder` cannot see it. A tool
  that runs it holds a lock on the port itself. While a flasher runs, its lock
  is listed under the flasher's process, not the tool's: do not judge a port
  your own job is working on.
- Do not use `DeviceAllow=char-ttyACM` in a unit: systemd looks the name up
  when the service starts, and it is missing until the first such board is
  plugged in.
- `I2C_TIMEOUT` belongs to the bus, not the program: `tools/header` sets it to
  0.1 s for everyone. At 100 kHz a read over about 1,100 bytes fails, so read
  in pieces.
- `tools/thermal`: load numpy only in modules used once a sensor is there; a
  test checks it. The board check needs raw pictures, not the smoothed ones.
- `tools/thermal/flir.py`: the camera's calibration is in the last 12 rows of
  every frame, as an FFF file. Before the kernel gets the camera back, commit to
  its webcam format: left on F7M0 the webcam returns and sends nothing. Check
  that nobody is streaming before taking the driver off, since that ends a
  stream without an error the other program understands.
- `tools/stream-deck`: a key looks the same on the page and on the deck because
  `render.face` draws both. Do not draw a key in the page. A tool names an icon
  for each of its deck keys (`icon`, Lucide's names).
- A picture that a tool takes from the Inspection Camera (`/api/still.jpg`) is
  shown only to those who may look there (`tools/thermal`, `visible.may_look`),
  also when it was kept with something else.
- Jobs live in the launcher (`jobs.py`) and point at Files. A tool does nothing
  for them but `T.save`. Keep the report out of the job it is about.
- `ctypes`: `buffer.raw[:call(buffer)]` copies the buffer before the call fills
  it. Take the length first.
- `tools/devices`: some devices change state on a GET. A new request is a change
  until `asks.reads()` lists it, and only `door.Door.change` sends one. Never
  run it with writes on against a real network to test it: use `?demo=1` or
  `pretend.py`. Tasmota drops an uploaded file, and still says Successful,
  unless `/up` (firmware) or `/rs` (settings) was opened just before.
- `tools/usb`: only `usb_drives/root/` opens a drive, and only through
  `guard.Drives.take()`. Keep the unit's `DeviceAllow=block-sd`.
- Services with `PrivateTmp` mount in their own namespace. `/proc/1/mountinfo`
  does not show the launcher's sticks: look through every process's
  `mountinfo`, or open with `O_EXCL`. A disk's `diskseq` changes with every
  plug-in or card change; `/dev/sdX` does not.
- On a Raspberry Pi an SPI message under 96 bytes leaves a gap between bytes;
  from 96 on it uses DMA and does not. Pad a signal drawn on MOSI. The driver
  divides the core clock as it was at start, and an idle Pi 4 can slow it.
- 0x24 on I2C is a PN532 and also a PCF8574, MCP23017 or TCA9555. Never send
  reader frames there until a person has said what it is.
- `0483:5740` is the USB id of every STM32 serial port. `tools/antenna` connects
  by itself only when the device names itself; anything else is asked on a tap.
- A NanoVNA sends values corrected by its own calibration. Turn that off before
  applying another, and back on when letting go.
- `tools/vehicle`: silence is not health. A car that stops answering, or a
  module that cannot be read, must never read as "no codes". It sends read
  services only, and clearing codes behind the writes switch: keep it so.
- candleLight firmware echoes a frame when it is queued, not when it is
  acknowledged. Tell "nobody there" from error frames, never from the echo.
- Ask a module for its codes with status mask 8D. With FF many list every code
  they have never tested.
- `tools/camera`: only the device's own screen sees the camera until a person
  there allows others (`app.Door`); a new route under `/api` is behind it by
  itself. Live frames go over a WebSocket that must check `Origin` itself,
  since the HTTP origin guard does not see it. Do not read live frames back
  through a canvas on a Pi: `VideoFrame.copyTo` does not block the page.
- Allow cameras in a unit with `DeviceAllow=char-81`, not `char-video4linux`.
- Measure a page's speed on a device without Playwright: it copies every
  WebSocket frame over the debugging port (10 pictures a second shown, 22 real).
- A test that loops over a list also says how long the list has to be. One here
  went over an empty one and passed.
- A streamed download is read by several worker threads: open its SQLite
  connection with `check_same_thread=False`. The failure comes after the 200
  has gone out, so read the server's log too.
- Built-in tools run on Python 3.11: do not reuse the same quotes inside an
  f-string.
- Turn the hooks on once per clone: `git config core.hooksPath .githooks`.
  They run `scripts/attribution-check.sh` on each commit message and push.
  The `Attribution` workflow in `.github/workflows/attribution.yml` checks
  every push and pull request as well.
