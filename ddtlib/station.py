"""The flashing station every Pi gets: programmers, serial access and probe rules.

A Pi on the bench is where boards get flashed. The console sends it an image and the Pi
writes it to whatever is plugged into its USB ports, so each Pi carries the same set of
flashers whatever tools it runs. ddt setup (and the console's Set Up action) applies it,
and the first install on a device applies it too. Running it again only fills in what is
missing and moves the pinned Python flashers to the versions below.
"""
from __future__ import annotations

import re
import shlex

# Bump this when the script below changes, so devices set up earlier show as out of date.
VERSION = 1

# Python flashers, pinned. They live in their own environments under /opt/ddt/station.
PYTHON_TOOLS = {"esptool": "5.7.0", "mpremote": "1.29.0"}

# Debian packages, each installed only where the OS has it (picotool, for one, is newer than
# some releases). What each is for, so the list stays honest:
APT = {
    "avrdude": "AVR boards (Arduino Uno, Nano, ATtiny) over serial or a USBasp",
    "dfu-util": "boards in USB DFU mode (STM32, some ESP32-S2/S3 boot modes)",
    "openocd": "SWD and JTAG through ST-Link, CMSIS-DAP, the Raspberry Pi Debug Probe or an FTDI adapter",
    "stm32flash": "STM32 serial bootloader",
    "picotool": "RP2040 and RP2350 in BOOTSEL mode",
    "flashrom": "SPI flash chips through a CH341A or the Pi's own SPI",
    "picocom": "a serial console on a port",
    "i2c-tools": "i2cdetect and friends",
    "can-utils": "candump and cansend",
    "usbutils": "lsusb",
    "curl": "fetching",
    "git": "checkouts",
}

GROUPS = ("dialout", "plugdev", "i2c", "spi", "gpio")

# USB IDs of probes and boot modes that need raw USB access (serial ports are covered by
# dialout). Vendor, then product or "*" for every product of that vendor.
PROBES = [
    ("303a", "*", "Espressif native USB (ESP32-S2, S3, C3, C6, H2)"),
    ("0483", "3748", "ST-Link V2"), ("0483", "374b", "ST-Link V2-1"), ("0483", "374e", "ST-Link V3"),
    ("0483", "374f", "ST-Link V3"), ("0483", "3752", "ST-Link V2-1"), ("0483", "3753", "ST-Link V3"),
    ("0483", "3754", "ST-Link V3"), ("0483", "df11", "STM32 in DFU mode"),
    ("2e8a", "*", "Raspberry Pi RP2040, RP2350 and the Debug Probe"),
    ("1366", "*", "SEGGER J-Link"),
    ("0403", "*", "FTDI serial and JTAG adapters"),
    ("1a86", "*", "WCH CH340, CH341 and CH343"),
    ("10c4", "*", "Silicon Labs CP210x"),
    ("16c0", "05dc", "USBasp"),
    ("03eb", "*", "Atmel and Microchip programmers and DFU"),
    ("239a", "*", "Adafruit boards in their bootloader"),
    ("0d28", "0204", "Arm DAPLink"),
]

RULES_PATH = "/etc/udev/rules.d/60-ddt-station.rules"
MARK = "/etc/ddt/station"
BIN = "/usr/local/bin"
HOME = "/opt/ddt/station"


def rules() -> str:
    lines = ["# Written by ddt setup: raw USB access for the bench's probes and boot modes."]
    for vendor, product, what in PROBES:
        match = f'ATTRS{{idVendor}}=="{vendor}"' + ("" if product == "*" else f', ATTRS{{idProduct}}=="{product}"')
        lines.append(f"# {what}")
        lines.append(f'SUBSYSTEM=="usb", {match}, MODE="0660", GROUP="plugdev", TAG+="uaccess"')
        lines.append(f'SUBSYSTEM=="tty", {match}, ENV{{ID_MM_DEVICE_IGNORE}}="1"')
    return "\n".join(lines) + "\n"


def script(user: str) -> str:
    """The setup, as one shell script for the device's login user."""
    if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", user):
        raise ValueError("not a login name")
    apt = " ".join(APT)
    tools = " ".join(f"{name}=={version}" for name, version in PYTHON_TOOLS.items())
    return f"""
need=""
for p in {apt}; do
  dpkg -s "$p" >/dev/null 2>&1 && continue
  apt-cache show "$p" >/dev/null 2>&1 && need="$need $p"
done
if [ -n "$need" ]; then
  echo "Installing$need"
  sudo apt-get update -qq
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq $need >/dev/null
fi
command -v uv >/dev/null 2>&1 || {{ echo "Installing uv"; curl -LsSf https://astral.sh/uv/install.sh | sudo env UV_UNMANAGED_INSTALL={BIN} sh >/dev/null; }}
for spec in {tools}; do
  name=${{spec%%==*}}
  if ! sudo env UV_TOOL_DIR={HOME}/tools UV_TOOL_BIN_DIR={BIN} UV_PYTHON_INSTALL_DIR={HOME}/python \\
       uv tool list 2>/dev/null | grep -qx "$name v${{spec#*==}}"; then
    echo "Installing $spec"
    sudo env UV_TOOL_DIR={HOME}/tools UV_TOOL_BIN_DIR={BIN} UV_PYTHON_INSTALL_DIR={HOME}/python \\
      uv tool install --force --quiet "$spec" >/dev/null
  fi
done
groups=""
for g in {" ".join(GROUPS)}; do getent group "$g" >/dev/null && groups="$groups,$g"; done
[ -n "$groups" ] && sudo usermod -aG "${{groups#,}}" {shlex.quote(user)}
# ModemManager opens every new serial port to look for a modem, which breaks a flash in
# progress; brltty claims CH340 adapters as braille displays. Neither belongs on a bench.
for u in ModemManager.service; do
  if systemctl list-unit-files --no-legend "$u" 2>/dev/null | grep -q .; then
    sudo systemctl disable --now -q "$u" 2>/dev/null || true
    sudo systemctl mask -q "$u" 2>/dev/null || true
  fi
done
if dpkg -s brltty >/dev/null 2>&1; then sudo DEBIAN_FRONTEND=noninteractive apt-get purge -y -qq brltty >/dev/null; fi
sudo install -d -m 755 /etc/ddt
printf '%s' {shlex.quote(rules())} | sudo tee {RULES_PATH} >/dev/null
sudo udevadm control --reload-rules && sudo udevadm trigger --subsystem-match=usb --subsystem-match=tty || true
echo {VERSION} | sudo tee {MARK} >/dev/null
echo "Flashing station ready"
"""


# What inspect reads: the station's version and the serial ports by their stable names.
INSPECT = rf"""
echo "station=$(cat {MARK} 2>/dev/null || true)"
for p in /dev/serial/by-id/*; do [ -e "$p" ] && echo "port=$(basename "$p") $(readlink -f "$p")"; done
for p in /dev/ttyACM* /dev/ttyUSB*; do [ -e "$p" ] && echo "tty=$p"; done
true
"""

# The serial port path the console may hand to a flasher.
PORT = re.compile(r"^/dev/(serial/by-id/[A-Za-z0-9._:+-]{1,200}|tty(ACM|USB)[0-9]{1,3})$")

# ESP32 app images go after the bootloader and partition table of ESPHome's default layout.
APP_OFFSET = "0x10000"
FACTORY_OFFSET = "0x0"


def image_kind(data: bytes) -> str:
    """"app", "factory" (bootloader, partitions and app in one, for a blank board) or "" for neither.

    A factory image has the partition table at 0x8000, which starts with AA 50. On the first ESP32
    the bootloader is at 0x1000 with nothing before it; on the later chips it is at 0.
    """
    boots = data[:1] == b"\xe9" or (data[:0x1000] == b"\xff" * 0x1000 and data[0x1000:0x1001] == b"\xe9")
    if boots and data[0x8000:0x8002] == b"\xaa\x50":
        return "factory"
    return "app" if data[:1] == b"\xe9" and len(data) >= 1024 else ""


def flash_esp32_argv(port: str, image: str, baud: int = 460800, offset: str = APP_OFFSET) -> str:
    """The esptool command that writes an image to the board on port: an app image, or a factory one at 0."""
    if not PORT.match(port):
        raise ValueError("not a serial port")
    if baud not in (115200, 230400, 460800, 921600):
        raise ValueError("unsupported baud rate")
    if offset not in (APP_OFFSET, FACTORY_OFFSET):
        raise ValueError("unsupported place in the flash")
    return (f"{BIN}/esptool --port {shlex.quote(port)} --baud {baud} --before default-reset "
            f"--after hard-reset write-flash {offset} {shlex.quote(image)}")
