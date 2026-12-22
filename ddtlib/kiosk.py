"""A full-screen browser on a Pi's own screen, for a catalog tool with `kiosk = "/path"`.

The kiosk is cage (a one-window Wayland compositor) running Chromium on
tty7, as the shared system user ddt-kiosk, under ddt-<tool>-kiosk.service.
It is installed only when the device has a screen connected. Tools that
show on the screen claim "screen", so starting one stops the other.

The unit follows the traps written up for cage kiosks:

- cage runs under `sh -c '...; exit $?'`, so a cage that cannot start (no
  input device, no seat) fails the unit and restarts instead of hanging;
- the shell's leftover cage is ended in ExecStopPost, or the next start
  finds the seat taken;
- nothing runs beside the main process (no ExecStartPost): systemd hangs up
  the TTY for every command it starts in a unit with TTYVHangup;
- the health wait is bounded by time, not by tries, and exits 0;
- WLR_LIBINPUT_NO_DEVICES=1 lets a screen without touch start; a
  touchscreen plugged in later is still picked up;
- Chromium's profile lives in the runtime directory, so nothing is written
  to the SD card and every start is clean;
- a screen mounted on its side or upside down is turned by the launcher,
  inside cage and before Chromium starts (wlr-randr), from the device's
  /etc/ddt/screen, and its touch is turned to match by a udev rule;
- a browser add-on (kiosk_ext/) gives every page on the screen a keyboard and
  the edge gestures, since cage has no place for an on-screen keyboard;
- the launcher also starts wayvnc on 127.0.0.1:5900 inside cage, so the
  console can show and drive the screen through its SSH connection
  (nothing listens on the network). It ends with cage.

Standard library only.
"""

from __future__ import annotations

import io
import re
import tarfile
from pathlib import Path

USER = "ddt-kiosk"
LAUNCHER = "/usr/local/lib/ddt/kiosk-browser"
ADDON = "/usr/local/lib/ddt/kiosk-ext"
SCREEN_FILE = "/etc/ddt/screen"
VNC_PORT = 5900
TOUCH_RULE = "/etc/udev/rules.d/91-ddt-screen.rules"
# wlr-randr's clockwise turn, and libinput's matrix that turns touch the same way.
ROTATIONS = {0: "1 0 0 0 1 0", 90: "0 -1 1 1 0 0", 180: "-1 0 1 0 -1 1", 270: "0 1 0 -1 0 1"}
PATH = re.compile(r"^/[A-Za-z0-9._~/?&=-]{0,200}$")

LAUNCHER_SCRIPT = r"""#!/bin/sh
# DDT kiosk browser: Chromium full screen on cage.
set -eu
url="$1"
browser=$(command -v chromium || command -v chromium-browser || true)
if [ -z "$browser" ]; then
  echo "no chromium on this device" >&2
  exit 1
fi
dir="${RUNTIME_DIRECTORY:-/tmp/ddt-kiosk}"
# The profile holds the theme and finish picked on the screen, so it outlives a restart.
# The cache stays in memory. A power cut leaves the profile's lock behind: this browser is its only user.
profile="${HOME:-$dir}/$(basename "$dir")"
mkdir -p "$profile"
rm -f "$profile"/Singleton*
# The screen's turn from /etc/ddt/screen (rotate=0, 90, 180 or 270), on every output.
turn=$(sed -n 's/^rotate=\([0-9]*\)$/\1/p' /etc/ddt/screen 2>/dev/null | tail -n 1)
case "$turn" in
  90|180|270)
    if command -v wlr-randr >/dev/null 2>&1; then
      for out in $(wlr-randr 2>/dev/null | sed -n 's/^\([^ ]*\) .*/\1/p'); do
        wlr-randr --output "$out" --transform "$turn" || true
      done
    fi ;;
esac
# The screen for the console: VNC on loopback only, reached over SSH.
if command -v wayvnc >/dev/null 2>&1; then
  wayvnc --log-level=warning 127.0.0.1 5900 >"$dir/wayvnc.log" 2>&1 &
fi
# Pages see the device's own language, which decides miles or kilometres in many of them. The profile would
# otherwise keep the one it was first started with.
lang=$(sed -n 's/^LANG="\{0,1\}\([a-z][a-z]*\)_\([A-Z][A-Z]\).*/\1-\2/p' /etc/default/locale 2>/dev/null | tail -n 1)
# Pages on the screen see a dark system (preferredColorScheme 0 is dark), so a
# theme left on "Match device" draws dark, as a bench instrument does. Picking
# Light in Display settings still wins.
exec "$browser" --kiosk --ozone-platform=wayland --blink-settings=preferredColorScheme=0 --no-first-run --noerrdialogs --disable-infobars \
  --disable-translate --disable-features=Translate,MediaRouter,DisableLoadExtensionCommandLineSwitch --disable-session-crashed-bubble \
  --check-for-update-interval=31536000 --password-store=basic --overscroll-history-navigation=0 \
  --disable-pinch --default-background-color=212529 \
  --disable-extensions-except=/usr/local/lib/ddt/kiosk-ext --load-extension=/usr/local/lib/ddt/kiosk-ext \
  ${lang:+--lang="$lang" --accept-lang="$lang,${lang%%-*}"} \
  --user-data-dir="$profile" --disk-cache-dir="$dir/cache" "$url"
"""


def addon_bundle() -> bytes:
    """The browser add-on as a tar.gz, to unpack in ADDON."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for f in sorted((Path(__file__).parent / "kiosk_ext").iterdir()):
            tar.add(f, arcname=f.name)
    return buf.getvalue()


def unit_name(tool_name: str) -> str:
    return f"ddt-{tool_name}-kiosk.service"


def unit(tool: dict) -> str:
    """The systemd unit that shows the tool's page on the screen."""
    port, path, name = tool["port"], tool["kiosk"], tool["name"]
    health = f"http://127.0.0.1:{port}{tool['health']}"
    url = f"http://127.0.0.1:{port}{path}"
    # systemd reads $$ as one literal $, so the shell sees $? (cage's exit status).
    return f"""[Unit]
Description={tool['title']} on the screen (DDT)
After=ddt-{name}.service seatd.service systemd-user-sessions.service
Wants=seatd.service
PartOf=ddt-{name}.service
StartLimitIntervalSec=0

[Service]
User={USER}
PAMName=login
TTYPath=/dev/tty7
TTYReset=yes
TTYVHangup=yes
UtmpIdentifier=tty7
RuntimeDirectory={USER}-{name}
Environment=LIBSEAT_BACKEND=seatd
Environment=WLR_LIBINPUT_NO_DEVICES=1
Environment=XDG_SESSION_TYPE=wayland
ExecStartPre=-/usr/bin/timeout 240 /bin/sh -c 'until curl -fsS --max-time 5 {health} >/dev/null; do sleep 2; done'
ExecStartPre=-+/usr/bin/timeout 10 /usr/bin/chvt 7
# The light may be off from before: a screen that starts dark cannot be told from a broken one.
ExecStartPre=-+/bin/sh -c 'for b in /sys/class/backlight/*/bl_power; do echo 0 >"$$b"; done'
ExecStart=/bin/sh -c '/usr/bin/cage -s -- {LAUNCHER} "{url}"; exit $$?'
ExecStopPost=-+/bin/sh -c 'pkill -TERM -x -u {USER} cage; for i in $$(seq 1 20); do pgrep -x -u {USER} cage >/dev/null || exit 0; sleep 0.5; done; pkill -KILL -x -u {USER} cage; exit 0'
Restart=always
RestartSec=5
TimeoutStartSec=300

[Install]
WantedBy=multi-user.target
"""


# Run on the device: cage, seatd and Chromium (chromium on trixie, chromium-browser on bookworm).
PACKAGES = r"""
need=""
for p in cage seatd curl wlr-randr wayvnc; do dpkg -s $p >/dev/null 2>&1 || need="$need $p"; done
if ! command -v chromium >/dev/null 2>&1 && ! command -v chromium-browser >/dev/null 2>&1; then
  if apt-cache show chromium >/dev/null 2>&1; then need="$need chromium"; else need="$need chromium-browser"; fi
  # Debian proper (not Raspberry Pi OS) needs the sandbox helper; never --no-sandbox.
  if apt-cache show chromium-sandbox >/dev/null 2>&1 && [ ! -e /usr/lib/chromium/chrome-sandbox ]; then
    need="$need chromium-sandbox"
  fi
fi
if [ -n "$need" ]; then
  echo "installing$need"
  sudo apt-get update -qq
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq $need >/dev/null
fi
# Raspberry Pi OS's wayvnc package starts its own server on every address for a desktop
# session. The kiosk runs its own on loopback, so that one stays off.
for u in wayvnc.service wayvnc-control.service; do
  if systemctl list-unit-files --no-legend "$u" 2>/dev/null | grep -q .; then
    sudo systemctl disable --now -q "$u" 2>/dev/null || true
    sudo systemctl mask -q "$u" 2>/dev/null || true
  fi
done
"""

# The seat: trixie's seatd has no _seatd group (its socket is root:video), bookworm's has.
USER_SETUP = f"""
id {USER} >/dev/null 2>&1 || sudo useradd --system --create-home --home-dir /var/lib/{USER} --shell /usr/sbin/nologin {USER}
groups=""
for g in video render input _seatd; do getent group $g >/dev/null && groups="$groups,$g"; done
sudo usermod -aG "${{groups#,}}" {USER}
sudo systemctl enable -q --now seatd.service
sudo mkdir -p /usr/local/lib/ddt
"""

HAS_SCREEN = "for s in /sys/class/drm/card*-*/status; do [ -e \"$s\" ] && grep -qx connected \"$s\" && echo yes && break; done; true"


def screen_files(rotate: int) -> tuple[str, str]:
    """The device's /etc/ddt/screen and the udev rule that turns its touch screen to match."""
    if rotate not in ROTATIONS:
        raise ValueError("rotate is 0, 90, 180 or 270")
    conf = f"# The kiosk's screen, set by ddt screen.\nrotate={rotate}\n"
    rule = ("# Written by ddt screen: turn touch input to match the kiosk picture.\n"
            f'ENV{{ID_INPUT_TOUCHSCREEN}}=="1", ENV{{LIBINPUT_CALIBRATION_MATRIX}}="{ROTATIONS[rotate]}"\n')
    return conf, rule
