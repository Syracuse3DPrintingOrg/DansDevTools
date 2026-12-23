# Changelog

## Unreleased

- `install.sh` works for a login whose new files are private to it, and picks up
  where it stopped when it is run again. It does not ask for a password where sudo
  needs none.
- The installation guide installs git first, which Raspberry Pi OS Lite does not
  have. Tried on a Raspberry Pi 3 B+ from a freshly written card.
- DDT is now Dan's Dev Tools, under the MIT License, and can be installed by
  anybody. `./install.sh` puts the console and its tools on a Raspberry Pi, a
  server or both, and `docker compose up` runs the console in Docker. See
  docs/INSTALL.md.
- The console has a password. A console behind a sign-in proxy needs
  `DDT_AUTH=proxy` in its settings before it is updated, or it asks for one.
- Add Device sets up a new Raspberry Pi, a server or an ESP32 board step by step.
  It checks the connection, says what is missing, and installs the tools you tick.
- Servers and PCs run tools too, not only a Raspberry Pi.
- The tools that come with DDT are in the console from the start, with nothing to
  publish.
- Every module shows its version, author, licence and where it came from: built
  in, from your own catalog, or from somebody else.
- Add Module adds a tool that somebody made, from one file. `ddt new` starts a
  module of your own, `ddt check-module` says what it lacks, and `ddt pack` makes
  the file. See docs/MODULES.md.
- Flash over USB writes a factory image to a blank ESP32 board.
- About lists every project DDT is built on, with its licence. The notice on
  hobby use, the law and responsibility is shown before the first use.
- Network Tester takes the names of network makers from the IEEE itself.
- An update is offered when a tool has changed, not whenever DDT has.
- A job that was waiting when the console restarted runs, and one that was
  running says it was cut off.
- A board inside a tester's case can be marked as built in, so firmware meant
  for a board on the bench never lands on it. Mark it in Board Programmer (More,
  Mark as Built In), on the device's I/O page in the console, or with
  `ddt built-in`. Board Programmer, a stack, Flash over USB and `ddt flash-usb`
  then refuse to write to it. It can still be identified, backed up and listened
  to, and the tool it is for can still update it. Any other board you plug in is
  written as before.
- Media, Power Monitor and Bus Monitor open on a full page for a computer too.
  Media shows what is playing beside your playlists and albums, with a search.
  Power Monitor has USB, Meter and Battery Test there, and Bus Monitor has
  Identify. Their earlier pages, with every setting as a table, are at
  `/configuration`, one click away.
- A battery test counts a page on a computer as somebody there only while it is
  the tab being looked at. The load goes off a minute and a half after that.
- Network Tester does much more, on the device's screen and on its web page:
  - AutoTest runs the same checks with your own limits at every socket, keeps
    each result with the name of the jack, and exports the list.
  - USB network adapters can be test ports. They join networks, VLANs and
    802.1X on their own while the device keeps its connection.
  - Performance measures rate, loss, delay and jitter between two test ports or
    two DDT devices, finds the most a line carries, and proves a cable.
  - Switches reads managed switches and routers with SNMP: every port, its load
    and errors, the device on it, what is wrong, a map, and the way between two
    devices.
  - Capture keeps packets for Wireshark and shows who talks to whom. Two adapters
    as one wire show what a device in between says, and can slow it down.
  - Cable Test has an Omada switch measure the cable on a port: which pair is
    broken or shorted, and how far away.
  - Port Scan is a new lookup.
- The console opens a tool on its web page. Touch Panel shows what is on the
  device's screen.
- Antenna Analyzer, Bench Reference, Board Programmer, Infrared Remotes,
  Inspection Camera, Map, Network Tester, NFC Tags, Oscilloscope, Pins and
  Buses, Smart Devices, USB and Drives, and Vehicle have a web page for a
  computer, with everything the device's screen can do. The pages are down the
  side and have addresses, detail opens beside the list, numbers are typed, and
  it fits a wide window or a phone. The screen on the device is as it was.
- The console uses the whole width of the window, with more tiles in a row on a
  wide one.
- Thermal Camera has a web page for a computer, beside the one for the device's
  screen: a large live picture with marks drawn by mouse, readings and alarms in
  a table, the board check, the watch, pictures and recordings to compare and
  download, FLIR imports, and its configuration. The console opens it with Web
  Page.
- New built-in tool, Bambuddy: the print panel of a Bambuddy server elsewhere on
  the network, on a device's own screen, with each 3D printer, its filament and
  the next job. It can keep the screen signed in and open on the page you choose.
- A long line of jobs for one device no longer holds up jobs for the others, and
  a device's jobs run in the order they were asked for.
- An install that fails while fetching Python packages says why in its log.

## 0.17.0 (2026-12-22)

- The Stream Deck has proper icons: each tool's own logo, and a line icon for
  every switch, light, scene and media key. What is on is lit, what is off is
  dark, and a tool that does not answer or a press that is refused says so.
- Every key of the Stream Deck can be changed, on the device's screen or from a
  computer, with or without a deck plugged in: what it does, its name, icon and
  colour. Drag keys to move them, search 2,000 icons or use a picture, make
  pages, and take any change back. The page shows the keys as the deck does.
- Any tool's keys can be put on any page, beside keys for a picture of the
  screen, the screen off, the deck's brightness and a clock.
- A tool that takes its time no longer holds up the deck: its key shows that it
  is waiting, and the other keys go on.
- The console looks and works like a device's own screen: the same bar, tiles,
  logos, sections, themes and finishes. A device opens on its tools, each with
  what it says of itself right now, beside what the screen shows,
  notifications and what is plugged in.
- From the console you can put a tool on a device's screen, restart it, read
  its log, download what is in the device's Files, and update every tool that
  has a newer build at once. Search (or the / key) finds a tool, a device or a
  page. Tools and Activity have pages of their own.
- A tool opened from the console always shows itself. After one tool had been
  open, the browser could show another with the first one's scripts, and two
  tools open at once could answer for each other.
- A tool opens on the page the device's screen shows, with Web Page beside it
  where the tool has one made for a desk.
- Home Assistant and PrintCorral no longer show as failing in the console: they
  answer on the device alone, so they are checked there.
- Restart Device asks first again. The browser had been blocking the question.

## 0.16.0 (2026-12-22)

- Jobs: start a job for a board or a repair on the launcher, and whatever is
  saved in any tool is gathered in it, with the tool and the time. It takes
  notes and a caption for each file, puts them in order, and makes one report of
  everything as a PDF or a web page: the pictures, and what is in each table. A
  job goes to a USB stick, or as one file to a computer.
- Thermal Camera imports the pictures a FLIR camera saved, with their
  temperatures: straight from a FLIR C5 on its USB cable, from Files, or from a
  browser. The outlines of the camera's own photo are laid over by themselves.
- Points, areas and lines can be put on a kept thermal picture, moved and
  removed, and a kept FLIR picture is worked out exactly for another surface.
- Thermal Camera takes the photo for its outlines from the Inspection Camera,
  and follows it while the Live page is open, when a second camera is fixed
  beside the thermal one. Who may see that camera is still decided there.
- Inspection Camera no longer opens a FLIR camera's own webcam by itself when
  another camera is plugged in.
- Thermal Camera works with a FLIR C5 on USB: a live picture of 160 x 120 points
  in real temperatures, worked out with the calibration the camera sends along.
  It follows the range set on the camera, and gives the camera back to other
  tools as a webcam when nobody looks.
- A screen that has turned itself off always comes back at a touch, also when
  its page was loaded anew or has stopped in the meantime.

## 0.15.0 (2026-12-22)

- New built-in tool, Thermal Camera: a live picture with temperatures from an
  MLX90640 board on the header or a USB camera such as the Topdon TC001. What
  Is Hot takes a cold picture of a circuit board and then shows only what warms
  up after the power comes on, in order and with how fast, which finds a
  shorted part. It watches temperatures with alarms, records and finds the
  hottest moment, compares pictures, and says how large a part has to be to be
  measured from where the camera is. Without a camera it shows what to buy and
  how to connect it, and a demo.
- New built-in tool, Smart Devices, finds the Wi-Fi smart home devices on a
  network (Shelly, ESPHome, Tasmota, WLED, TP-Link Kasa and Govee) and says how
  each one does. It switches them, reads their logs, sets up new ones from a
  recipe and reads every setting back, updates firmware one device at a time,
  keeps and restores backups, browses an MQTT broker, checks Home Assistant's
  discovery messages, and prints labels. It only reads until writes are on, and
  asks before it switches a heater, a pump or a door.
- New built-in tool, USB and Drives, shows what is plugged into each USB socket,
  how fast it runs against how fast it could, and what is wrong when a cable or
  device misbehaves. It tests memory cards, sticks and disks: a quick test finds
  a fake within minutes and says how much it really holds, a full test shows the
  bad places. It writes Raspberry Pi OS, Home Assistant, Debian and Ubuntu
  images and reads every byte back, sets up a Pi's first start, and backs up,
  restores, clones and erases drives. The disk the device runs from can never be
  chosen.
- New built-in tool, NFC Tags: hold a tag to a PN532 reader and see what it is
  and what is on it, in words. It writes web addresses, Wi-Fi networks,
  contacts, phone numbers, text and Home Assistant tags, reads each one back,
  copies, erases and locks tags, and sets a password. Stack writes one tag after
  another with a number that counts up or the rows of a list, and says PASS or
  FAIL. Access cards are left alone. A demo shows it without a reader.
- New built-in tool, Infrared Remotes: point any remote at a $2 receiver to see
  what it sends, learn it key by key onto the screen, find its dead keys and run
  sequences. Remotes move to ESPHome, Home Assistant, Tasmota and Flipper Zero,
  and come in from Flipper files, Pronto hex and Broadlink codes. Some two
  hundred remotes come with it. No overlay and no restart is needed. A demo
  shows it without any parts.
- New built-in tool, Antenna Analyzer: plug in a NanoVNA or LiteVNA and it says
  in plain words whether an antenna is any good for what you want it for, where
  it is really tuned and how much to cut off. It also finds where a cable is
  broken, measures filters, amplifiers, coils, capacitors and crystals, and
  guides you through a calibration, refusing a standard that is not the one it
  asked for. With a tinySA it shows the spectrum with a waterfall and names what
  usually lives at each peak. Sweeps go to Files as Touchstone, CSV or a
  picture. A demo shows it without the gear.
- New built-in tool, Vehicle: a scan tool for cars. Plug a CAN adapter or an
  OBD-II plug into the socket under the dashboard and it says in one answer
  whether the car is healthy, what each code means, what to check first, how
  soon, and whether it would pass an inspection. It shows every value the car
  gives as tiles and charts, says what is normal for fuel trims, misfires,
  charging and temperatures, and reads the codes the brakes, airbags and other
  modules keep. It shows the traffic on the bus and finds which bits follow a
  pedal. Each car keeps its history, with what changed since last time and a one
  page report. It listens before it asks and clears codes only with writes on.
  A car's serial number never leaves the device. A demo shows it without an
  adapter.
- New built-in tool, Inspection Camera: a USB microscope or webcam as an
  inspection station. Zoom, freeze and focus on the touch screen, measure parts
  after calibrating on a pin header or a ruler, and see how exact each reading
  is. Compare a board with a good one and have missing and turned parts marked.
  Read Digi-Key, Mouser and LCSC labels, bar codes and chip markings. Keep
  pictures, clips and time lapses, walk through a checklist with a picture and
  pass or fail for each place, and make a PDF or web page report. The camera is
  on only while somebody looks, and is seen on the device's own screen only
  until somebody there allows other computers.
- Power Monitor reads USB power testers (FNIRSI FNB58, FNB48, FNB48S, FNB48P, C1
  and POWER-Z KM003C), multimeters (OWON XDM1041 and XDM1241, UNI-T UT61E+ and
  its family, SCPI meters) and Atorch DL24 electronic loads. USB says what a
  charger gives, whether a cable is good for 3 A or 5 A, and how much a phone or
  a power bank took. Meter shows a multimeter's reading across the bench, turns
  green or red by limits, and sorts parts. Battery Test empties a battery to its
  cut-off and compares it with the last test; the load goes off when the screen
  is left or the tool restarts. Plugged in, each shows by itself, and a demo
  shows all of it without any of them.
- New built-in tool, Oscilloscope: plug in a Hantek 6022BE (about $70), press
  Auto, and it shows the signal and says what it is and what to look at next.
  Two channels are worked with fingers: pinch for time and volts, drag a trace
  or the trigger. It measures and says which numbers not to trust, names the
  peaks of a spectrum, reads serial, I2C and SPI, and checks a supply's ripple,
  a clock, a baud rate, PWM, audio hum and the probe itself, each with a
  verdict. Captures and reference traces can be kept, and a mask finds the one
  signal that is different. It also reads Rigol and Siglent oscilloscopes over
  the network. Without a scope it shows what to buy, and a demo.
- A drag that begins on a short panel scrolls the page around it, and a tool
  that reloads its own page still has a working Home.
- Plug something into a device and its home screen says what it is and offers
  the tool for it. Settings, Gear lists what is plugged in and everything the
  installed tools work with. A manifest can name gear by USB class as well as
  by id.

## 0.14.0 (2026-12-22)

- New built-in tool, Network Tester: plug a cable in and it says whether the
  network works, from the cable to the internet, and names the first thing
  that is wrong. It lists the devices on the network with what each one
  probably is and why, says which switch port the cable is in and blinks its
  light, watches pings and paths, measures LAN and internet speed, and looks
  up DNS, ports, certificates, owners, MAC addresses and subnets. It makes a
  Wi-Fi code for a phone to scan.
- New built-in tool, Pins and Buses: the 40-pin header of a Raspberry Pi as it
  looks on the board, with what every pin is doing and who has it. It shows
  what goes where for a sensor, a servo or a display, names what is on the I2C
  bus and reads it live, reads temperature probes, copies flash chips, measures
  a signal or makes one, and captures up to eight wires and works out what they
  say. Outputs are inputs again when they are released and when it restarts.
- New built-in tool, Map: a map that works with no internet. Set the place
  once, download the streets around it, and see TV and AM stations, weather
  radio, registered towers, and which way to point an antenna at each. It lists
  what can be received here, when satellites pass, the forecast, warnings and
  radio conditions. With the internet it adds aircraft, radar and earthquakes.
  Other tools can put points on it, ask it where the device is, and show the
  same map in their own pages.
- New built-in tool, Bench Reference: 54 calculators, 35 pinouts and 41 tables
  for the bench, with a search that answers as you type (`0x1F`, `2.2k 5%`,
  `14 awg`, `12v 2a`). It needs no network. It also has timers that go on when
  you leave and tell you when they are done, a stopwatch, a tone generator, QR
  codes, test data and notes.
- New built-in tool, Board Programmer: plug a board into a device and find out
  what it is, back it up, put firmware on it and talk to it from the touch
  screen. It works with ESP32 and ESP8266, Arduino, the Raspberry Pi Pico,
  STM32, nRF52 and UF2 boards, offers only firmware that fits, and gets releases
  of ESPHome, Tasmota, WLED, MicroPython, CircuitPython, Meshtastic, ESP-SDR,
  Debug Probe and Grbl. An install counts as done only when the board was
  compared with the file and did not fail as it started. Do a Stack writes one
  board after another and keeps count. A board another tool has open is never
  touched.
- Bus Monitor 0.3.0: a new device screen that sets itself up. Traffic reads in
  words, a tap takes a frame apart, and every reading has a chart. Identify
  listens to an unknown wire and says what it is without sending anything.
  Faults say what they usually mean and what to check. Sources are added, tried
  out, changed and removed on the screen, registers can be named there, and CAN
  interfaces are switched on at the bitrate you choose. Two simulated meters
  let you try it with nothing plugged in. CSV and JSON exports no longer break
  off partway.
- Power Monitor's device screen is new. It says what everything draws and what
  stands out, charts any readings together with two markers to compare, and
  works as a bench supply's front panel with presets, a timer and a run log.
  Sources are found on the I2C pins, USB, the network and in Home Assistant,
  and show their reading before they are added. Alarms are set by tapping a
  reading and arrive as notifications. It also works out how long a battery has
  left, catches inrush on INA sensors, and has demo readings to try it with.
  Existing channels, history and the web page work as before.
- Power Monitor sends passwords and tokens only to the address they were given
  for. When a source is moved to another address, the screen asks for them
  again.
- The first tap after a quick swipe counts, on every screen.
- A serial port that another tool has open is shown as in use by that tool, and
  is left alone.
- The screen's browser speaks the device's own language, so pages that go by it
  show miles and Fahrenheit on a device set up for the United States.
- The workbench, Media and the Stream Deck say what they are doing on their
  tiles, and the workbench warns when a heater has been on for 45 minutes with
  no timer to turn it off.

## 0.13.0 (2026-12-22)

- Device screens work the way a phone does. Lists scroll under a finger
  instead of turning pages, charts pinch and pan, a swipe goes to the next
  page, a swipe from the left edge goes back, and a held row opens its menu.
- Pull down from the top edge, in any tool, for brightness, light or dark, a
  picture of the screen, the tools used last, and notifications.
- A keyboard comes up for any text box, on every page the screen shows, Home
  Assistant's sign-in included.
- The home screen is one page in sections, with a live line from each tool
  under its name, search, and pins. Hold a tile to restart or stop a tool or
  read its log; a stopped tool starts with a tap.
- New on the device: Settings (display, network and Wi-Fi, tools, storage,
  time zone, health, restart and shut down) and Files, which copies to a USB
  stick. These work only on the device's own screen.
- The screen dims after 10 minutes and turns off after 30. The touch that
  wakes it presses nothing.
- Tools can give a status line and alerts (`summary`), a place on the home
  screen (`category`), points for a map (`map`), and a touch page of their own
  (`panel`).

## 0.12.1 (2026-12-22)

- The theme and finish picked on a device's own screen are kept through a
  restart. Before, the screen went back to the defaults each time. A device
  picks this up the next time a tool with a screen is flown to it.

## 0.12.0 (2026-12-22)

- New built-in tool, Media: what is playing in the house on a device's own
  screen, with transport keys, a volume dial you turn with a finger, and a
  Browse tab of playlists and albums to pick from. It goes through Home
  Assistant, for one player or for a whole house, and has keys for a Stream
  Deck.
- Every built-in tool has its own logo, on the launcher's home screen and in
  the browser tab, in place of two letters on a black square. So does the
  console.
- A tool's logo is `icon.svg` beside its `tool.toml`. A tool whose code is in
  another repository gets its logo from the catalog the same way. A tool
  without one keeps the launcher's plain icon.

## 0.11.0 (2026-12-22)

- New built-in tool, PrintCorral: the kiosk screen of a PrintCorral server
  elsewhere on the network, on a device's own screen. It installs no print
  server on the device.
- New built-in tool, Home Assistant: your dashboards on a device's own
  screen. It opens on Home Assistant's sign-in page, or stays signed in when
  it is given a token (`ddt secret home-assistant <device> ha-token`).
- Both take the server's address with `ddt secret <tool> <device> url`, need
  no change on the server, and answer only to the device's own screen.

## 0.10.4 (2026-12-22)

- Display on a device's screen has the finishes: Liquid Glass and its Clear
  and Sharp variants, Soft, Bold, Material, Technical, Tactical HUD and Flat,
  beside the themes. The launcher and every tool's touch screen are drawn in
  the finish picked there.

## 0.10.3 (2026-12-20)

- The launcher's home screen is an app grid: every tool has its own icon on
  a solid block of colour and a short name, two rows to a page. Tools that
  are not running move to their own Not running tab instead of filling the
  home screen with warnings.
- Device screens are dark unless Light is picked in Display settings, and
  in dark mode the app bar and system bar are dark too, with the theme's
  colour as a rule under the app bar.

## 0.10.2 (2026-12-20)

- A tool from another repository can no longer take over the screen. Its
  installer may set up a kiosk of its own, which fought the launcher for
  the display and ignored the screen's rotation, so the page came up
  sideways. When the launcher is the device's home screen, those kiosk
  units are now turned off after the install, and the tool's page opens
  inside the launcher. Installing the launcher turns them off too.
- Launcher tiles no longer clip their icons and descriptions when many
  tools are installed: short tiles put the icon beside the name, and
  descriptions stop at two lines.

## 0.10.1 (2026-12-19)

- The launcher shows a tile for every installed tool, including tools from
  other repositories, which arrive without a tool.toml: an install now
  saves the tool's title, port and page in its record in /etc/ddt.

## 0.10.0 (2026-12-19)

- Every device screen now looks like a scan tool, on one shared touch kit:
  a solid app bar, big icon tiles, a function bar of chips and ranges, and
  a system bar with Back, Home, Display, status and the clock. Display
  sets the theme and light or dark for every tool on the device, and every
  screen draws in the chosen theme's colours, the workbench bench screen
  included.
- The launcher is laid out like a scan tool's home: a large tile for the
  workbench, an icon tile for every other tool, and a system bar with the
  tools running, the Stream Deck, the device's address and the clock.
- The Stream Deck's page shows the deck's keys as they are now, the deck
  plugged in, and its Configuration on a keypad.
- The power monitor has a device screen at /panel: a live chart of one
  channel with a lane per reading, big volts, amps and watts beside it that
  turn red on an alarm, and the energy used over 15 minutes to 7 days.
  Sheets list every channel with its status and last error, show and clear
  active alarms, and set a bench supply's voltage, current limit and
  output, one confirmed write at a time.
- The bus monitor has a device screen at /panel: each source with its
  state, message rate and faults, started or stopped with a tap; live
  decoded frames newest first, paged with Newer and Older, with the fields
  and raw bytes of any frame; and the fault list with Clear faults. It only
  reads.
- Every Pi is a flashing station. `ddt setup`, the console's Set Up button
  and the first install on a device add esptool, mpremote, avrdude,
  dfu-util, openocd, stm32flash, picotool and flashrom, give the login user
  serial and USB probe access, and keep ModemManager and brltty off the
  serial ports.
- Flash over USB: a Pi's I/O tab in the console lists the boards plugged
  into it and writes a published ESP32 build to one of them. `ddt
  flash-usb` does the same from the command line.
- The console opens on its devices, each a card with its state, what runs
  on it and a way to its screen and I/O. A device's page is a workspace
  with tabs: Overview, Screen (live, view only unless you choose Drive),
  Tools, I/O, History and Configuration.
- A Pi's I/O tab switches I2C, SPI, the serial port and 1-Wire, shows
  whether a CAN overlay is set, turns the screen and its touch input, and
  restarts the device. Production devices show all of it read only.

## 0.9.0 (2026-12-19)

- A Pi's own screen in the console: Screen on the device's page shows it
  live, scaled to the window, with Full Screen. View Only is the default
  and the console itself drops every touch, click and key while it is on;
  Drive sends them to the device. A production device can be watched but
  never driven, and each drive session is logged with who opened it.
- The screen travels over the console's SSH connection to a VNC server on
  the device's loopback (wayvnc, started with the kiosk), so nothing new
  listens on the network. Raspberry Pi OS's own wayvnc service, which
  listens on every address, is switched off when a kiosk is installed.
- The Short name field on the device form works in current browsers again.

## 0.8.0 (2026-12-19)

- New built-in tool, the launcher: the home screen of a device with a
  screen. Every installed tool gets a tile, a touch opens it full screen,
  and Home comes back. While it is installed it owns the screen: other
  tools' pages open inside it instead of each installing a kiosk, and the
  `screen` claim no longer stops one tool when another starts.
  Its header picks the theme and light or dark for every tool on the
  device.
- New built-in tool, stream-deck: an Elgato Stream Deck Module 6, 15 or 32
  (or a Mini, MK.2, Original or XL) as the device's key panel. Home has a
  key per tool; a tool's page has its own keys. It follows the launcher's
  screen both ways, pages with More when keys run out, dims when idle, and
  can be mounted upside down.
- The workbench offers Stream Deck keys at `/api/deck`: its switches,
  lights, scenes and automations, and Bench Kill on a 1.5 second hold.
  Inside the launcher its bench screen's Back and Menu go through the
  launcher, so the screen can leave the workbench.
- Manifests take `home`, `deck` and `udev`. A catalog tool with `udev`
  installs `deploy/<name>.rules` into `/etc/udev/rules.d`.

## 0.7.0 (2026-12-19)

- The workbench has a bench screen at `/panel`, made for a 7 inch touch
  screen: three columns (rework tools, bench supply and plugs, lights and
  scenes) on one page that never scrolls, from 1024x600 to 1280x720. A
  device's own screen now shows it, and the Home Assistant card draws it
  unless written with `--grid`.
- Cards glow in their own colour while on, show runtime and a countdown bar,
  and open a timer picker: restart for 15, 30 or 60 minutes, add 15 minutes,
  or run with no timer. With a tool off the picker sets the length its timer
  starts with (an administrator's change in Home Assistant).
- The supply's setpoint and current limit are typed on a keypad, and its
  card shows the Modbus link, CV or CC, input voltage and temperature.
- Bench Kill takes a press and hold; the header has a screen lock (hold to
  unlock), the link to Home Assistant, and a second page for what does not
  fit, such as the plating strip and automations.
- `/panel?demo=1` runs the screen on a made-up bench with no Home Assistant.
- Layout additions: a section's `page` and shared `power` meter, and a
  supply's `bridge` and `link`.

## 0.6.1 (2026-12-19)

- The workbench lays sections out on one grid of equal tile slots, filled in
  layout order, so tiles line up across sections instead of sitting in three
  unrelated columns. A section's `column` is no longer used.
- Folded sections wait as small buttons in a strip above the grid instead of
  taking a row each.
- Automations show as tiles with a switch. Header readings carry their
  labels. A colour lamp's controls fit on one wide tile, with warm, neutral
  and cool white as swatches beside the colours.
- The Home Assistant card uses the Brass theme, so what is on is lit in gold
  rather than white.

## 0.6.0 (2026-12-19)

- The workbench moved to port 8760, because a catalog tool already uses 8750
  on the dev Pis. Open it at `:8760` after updating.
- A section can fold to one line while nothing in it is on
  (`collapse = true`). It opens when something in it turns on.
- Tap a plug's watts, or a header reading, for a graph of its power over the
  last hour, 6 hours, day or week.
- With other DDT tools on the same device, a Screens button in the header
  shows any of them full screen, with a button back to the workbench.

## 0.5.0 (2026-12-19)

- The workbench comes as a Home Assistant card too. `python -m workbench
  ha-card` writes one file to put in Home Assistant's `www` folder and the
  card's configuration from the layout. The card draws the same page and
  works through the dashboard's own connection, as whoever is signed in, so
  there is no second sign-in and nothing to frame.
- On a phone the workbench's header wraps onto two rows, so Bench Kill is
  never pushed off the side.

## 0.4.0 (2026-12-19)

- A built-in workbench tool: one fast page for a bench's soldering iron,
  hot air and other tools, smart plugs, lights, scenes, automations and a
  bench supply, all through Home Assistant. It keeps one WebSocket to Home
  Assistant for the entities on its layout and streams only what changes to
  each page, so a press shows within a moment. Each tool's shut-off timer
  shows as Off in, with +15 min. Bench Kill turns every heater and the
  supply's output off at once. The layout is written on its Configuration
  page, and Check looks every entity up first.
- The workbench only shows until writes are on for it. With writes on it
  switches only what is on its layout, and asks before turning a supply's
  output on or changing its setpoints.
- A catalog tool can ask for the device's own screen with `kiosk = "/path"`
  in its manifest. With a screen connected, installing the tool sets up
  cage and Chromium on tty7 showing that page full screen, started and
  stopped with the tool. Without one, the tool installs as before and still
  shows as Running.

## 0.3.0 (2026-12-17)

- DDT has a catalog of its own, with two built-in tools any site can use.
  The bus monitor shows serial, RS-485, Modbus RTU and TCP, CAN, I2C, SPI,
  1-Wire, TCP, UDP and MQTT traffic live, decoded against register maps
  and frame definitions, with faults highlighted and logged. The power
  monitor reads INA2xx boards, current clamps, smart plugs, Home
  Assistant, IoTaWatt, UPSes, Modbus meters and supplies, SunSpec inverters
  and VE.Direct charge controllers, with charts, alarms and CSV export.
  A site's catalog is read after the built-in one, and a site tool with the
  same name replaces a built-in one.
- Tools only read until writes are turned on for them. Allow Writes on a
  Dev device's page (or `ddt allow-writes`) turns them on, every write is
  still confirmed in the tool's page, and removing a tool turns them off.
  Production devices never get the switch.
- A tool from another repository can name its `git_url` and `ref`.
  `ddt publish` then builds it from that branch or tag through a cached
  clone, so only committed work is sent, while `ddt fly` still uses the
  local folder. The tool page shows the repository, its head and the
  published commit, and says Up to date or Newer commits. Publish Update
  leaves a request that `ddt sync` on the dev machine picks up; the
  console still never clones anything. `deploy/ddt-sync.timer` runs it.
- A Hardware page lists which adapter to use for each protocol on each kind
  of tester, marks it stocked from the add-on library, and lists what there
  is none of. Add-ons can name the kind of adapter they are.
  `ddt hardware --markdown` prints the same matrix.
- `ddt secret` saves one of a tool's secrets on a device from stdin, readable
  only by root and the tool's user.
- `ddt share-check` lists LAN addresses, home folders, private keys and
  email addresses in a tool's bundle, and `ddt publish` warns when there
  are any.
- Symbolic links inside a catalog are copied into a bundle as the files they
  point to; a link that leads out of the repository is refused.

## 0.2.4 (2026-12-14)

- A tool's state follows its own service, the first unit in `start`. Tools
  that share a unit, such as a kiosk on the screen, no longer show as
  partly running while another one has the screen.

## 0.2.3 (2026-12-14)

- The console runs on Python 3.14, with uvicorn 0.57 and the interface
  kit updated to UIBroker 0.7.1.
- Pillow and filelock, which ESPHome pins, are raised to releases with
  their security fixes. OTA uploads still use ESPHome 2026.10.2.

## 0.2.2 (2026-12-13)

- A device page opens with In Use: the tools running on it now, or the one
  loaded last, with its web page and its buttons. For something the console
  did not install, Configuration has In use for and Web page.
- ESP32 firmware can name the port of its own web page (`port` in the
  manifest), and the In Use card links to it.
- Power no longer shows "Command not registered" on boards that lack a
  reading, and Displays leaves out writeback connectors.
- Stylesheets and scripts carry the version in their address, so a browser
  never mixes a new page with old cached styles.

## 0.2.1 (2026-12-13)

- Fields in the device and add-on forms have even spacing, so each hint
  sits with its own field. Interface kit updated to UIBroker 0.2.1.

## 0.2.0 (2026-12-13)

- The console now uses the UIBroker interface kit: a sidebar and header on
  every page, nine colour themes with light and dark forms, and a theme
  picker in the header. The choice is kept in a cookie and follows you to
  other apps on the same domain.
- Status reads as badges throughout (Online, Offline, Running, Stopped,
  Done, Failed), and device and tool details are laid out as fact lists in
  cards.
- Pages fit a phone: the device row and wide tables scroll inside
  themselves instead of widening the page.
- The job log follows new lines only while you are scrolled to the end.
- Deleting a device or an add-on has its own section under the form.

## 0.1.0 (2026-12-13)

First release.

- Console with the device row, device pages (system, power, connections,
  USB, displays, configuration, add-ons, tools, history), tool pages and an
  add-on library with locations.
- Install, install stopped, start, stop, update and remove for Pi tools over
  SSH, one job at a time per device, with a live log. Tools that hold the
  same claim are stopped before another starts.
- ESP32 firmware flashed over the air with ESPHome's uploader, from a build
  published by `ddt build` or uploaded in the page.
- Tools open directly or full screen inside the console, WebSockets and
  streams included.
- Background checks: online every minute, a full inspection of each Pi every
  five minutes, and the health check of each running tool.
- Production devices are listed and checked, never changed.
- `ddt` command line: `list`, `fly`, `stage`, `start`, `stop`, `status`,
  `land`, `publish`, `build`.
- API for publishing tools and importing devices and add-ons, with a bearer
  key.
