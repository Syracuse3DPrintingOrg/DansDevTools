"""Install, start, stop and remove tools on a Pi over SSH, and read its state.

Every remote step is one `bash -euo pipefail -c '<script>'` argument, so a
multi-line script is never flattened by ssh. The login needs passwordless
sudo. Standard library only.
"""

from __future__ import annotations

import hashlib
import json
import re
import shlex
import subprocess
import time
from collections.abc import Callable, Iterable
from pathlib import Path

from . import kiosk as kiosk_unit
from . import built_in, station

REMOTE = "/opt/ddt"
ETC = "/etc/ddt"
UNIT = re.compile(r"^[A-Za-z0-9@._-]{1,80}\.service$")
UV_INSTALL = "curl -LsSf https://astral.sh/uv/install.sh | sudo env UV_UNMANAGED_INSTALL=/usr/local/bin sh"

Log = Callable[[str], None]


class FlightError(RuntimeError):
    pass


def _quiet(_: str) -> None:
    pass


class Host:
    """One SSH login, for example pi@192.0.2.10."""

    def __init__(self, target: str, identity: str | None = None, known_hosts: str | None = None,
                 port: int = 22, timeout: int = 10) -> None:
        self.target = target
        self.opts = ["-o", "BatchMode=yes", "-o", f"ConnectTimeout={timeout}", "-o", "ServerAliveInterval=15",
                     "-p", str(port)]
        if identity:
            self.opts += ["-i", identity, "-o", "IdentitiesOnly=yes"]
        if known_hosts:
            # The first connection records the host key; a changed key is refused.
            self.opts += ["-o", f"UserKnownHostsFile={known_hosts}", "-o", "StrictHostKeyChecking=accept-new"]

    @property
    def address(self) -> str:
        return self.target.split("@")[-1]

    def run(self, script: str, check: bool = True, stdin: bytes | str | None = None, timeout: int = 900) -> str:
        data = stdin.encode() if isinstance(stdin, str) else stdin
        try:
            result = subprocess.run(["ssh", *self.opts, self.target, "bash -euo pipefail -c " + shlex.quote(script)],
                                    input=data, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired as err:
            raise FlightError(f"{self.target} did not finish within {timeout} s") from err
        out = result.stdout.decode(errors="replace").strip()
        if check and result.returncode != 0:
            err = result.stderr.decode(errors="replace").strip()
            raise FlightError(f"failed on {self.target} (exit {result.returncode}):\n{out}\n{err}".strip())
        return out


# Before a device is added: can the console get in, and has the device what an install needs?
PRECHECK = r"""
. /etc/os-release 2>/dev/null || true
echo "os=${PRETTY_NAME:-unknown}"
echo "family=${ID:-} ${ID_LIKE:-}"
echo "arch=$(uname -m)"
echo "bits=$(getconf LONG_BIT 2>/dev/null || true)"
echo "hostname=$(hostname 2>/dev/null || cat /etc/hostname)"
echo "model=$(tr -d '\0' < /proc/device-tree/model 2>/dev/null || cat /sys/class/dmi/id/product_name 2>/dev/null || true)"
echo "python=$(/usr/bin/python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || true)"
echo "systemd=$([ -d /run/systemd/system ] && echo yes || echo no)"
echo "apt=$(command -v apt-get >/dev/null && echo yes || echo no)"
echo "sudo=$(sudo -n true 2>/dev/null && echo yes || echo no)"
echo "disk=$(df -Pk /opt 2>/dev/null | awk 'NR==2 {print $4}')"
echo "mem=$(awk '/^MemTotal/ {print $2}' /proc/meminfo)"
echo "net=$(python3 -c 'import urllib.request as u; u.urlopen("https://pypi.org/simple/uv/", timeout=8); print("yes")' 2>/dev/null || echo no)"
for s in /sys/class/drm/card*-*/status; do [ -e "$s" ] && grep -qx connected "$s" && echo "screen=yes" && break; done
true
"""


def precheck(host: Host) -> dict:
    """What the device says, with "checks": a list of {name, ok, says, fix}. Raises FlightError when there is no way in."""
    facts = {}
    for line in host.run(PRECHECK, timeout=40).splitlines():
        key, _, value = line.partition("=")
        facts[key] = value.strip()[:120]
    python = [int(x) for x in re.findall(r"[0-9]+", facts.get("python", ""))][:2]
    gigabytes = int(facts["disk"]) / 1048576 if facts.get("disk", "").isdigit() else 0
    debian = "debian" in facts.get("family", "").split() or "ubuntu" in facts.get("family", "").split()

    def row(name: str, ok: bool, says: str, fix: str) -> dict:
        return {"name": name, "ok": ok, "says": says, "fix": "" if ok else fix}
    facts["checks"] = [
        row("Administrator rights", facts.get("sudo") == "yes", "sudo works without a password" if facts.get("sudo") == "yes" else "sudo asks for a password",
            "Run the command from the first step on the device, and use the login ddt-deploy."),
        row("Operating system", debian and facts.get("apt") == "yes" and facts.get("systemd") == "yes", facts.get("os", "unknown"),
            "Use Raspberry Pi OS, Debian 12 or newer, or Ubuntu 24.04 or newer, with systemd."),
        row("Processor", facts.get("arch") in ("x86_64", "aarch64") and facts.get("bits") == "64", facts.get("arch", "unknown") + (", 32-bit system" if facts.get("bits") == "32" else ""),
            "Use a 64-bit system. For a Raspberry Pi, pick Raspberry Pi OS (64-bit) in the Imager."),
        row("Python", python >= [3, 11], facts.get("python") or "not installed", "Python 3.11 or newer is needed: Debian 12, Ubuntu 24.04 or later have it."),
        row("Storage", gigabytes >= 3, f"{gigabytes:.1f} GB free", "Free some space, or use a larger card. 3 GB leaves room for every tool and what it keeps."),
        row("Internet", facts.get("net") == "yes", "Reachable" if facts.get("net") == "yes" else "Not reachable",
            "The first install fetches packages from Debian and PyPI. Check the device's network and its clock."),
    ]
    return facts


def why_no_way_in(err: FlightError) -> str:
    """An SSH failure as a sentence with what to do."""
    said = str(err).lower()
    for part, text in (
            ("permission denied", "The device answers and does not accept the console's key. Run the command from the first step on it, and check the login."),
            ("host key verification failed", "The device at this address is not the one it was before. If you set it up again, use Forget Host Key."),
            ("identification has changed", "The device at this address is not the one it was before. If you set it up again, use Forget Host Key."),
            ("connection refused", "The device answers, but SSH is off. Turn it on (on a Raspberry Pi: sudo raspi-config, Interface Options, SSH)."),
            ("could not resolve", "That name was not found on the network. Try the device's IP address."),
            ("timed out", "Nothing answers at that address. Check that the device is on and on the same network."),
            ("no route to host", "Nothing answers at that address. Check that the device is on and on the same network."),
            ("did not finish", "The device took too long to answer. Try again.")):
        if part in said:
            return text
    return "The console could not sign in: " + str(err).splitlines()[-1][:200]


def _units(units: Iterable[str]) -> str:
    return " ".join(shlex.quote(u) for u in units)


def _unpack(host: Host, name: str, bundle: bytes, keep_venv: bool, owner_is_login: bool) -> None:
    dest = f"{REMOTE}/{name}"
    keep = f'[ -d {dest}/.venv ] && sudo mv {dest}/.venv {dest}.new/ || true; ' if keep_venv else ""
    owner = 'sudo chown -R "$(id -un):$(id -gn)" ' + dest if owner_is_login else f"sudo chown -R root:root {dest}"
    host.run(f"sudo mkdir -p {REMOTE} {ETC} && sudo rm -rf {dest}.new && sudo mkdir {dest}.new && "
             f"sudo tar -xzf - -C {dest}.new --no-same-owner && {keep}"
             f"sudo rm -rf {dest} && sudo mv {dest}.new {dest} && {owner}", stdin=bundle)


def _record(host: Host, tool: dict, meta: dict) -> None:
    record = {"tool": tool["name"], "kind": tool["kind"], **{k: meta.get(k) for k in ("repo", "commit", "dirty", "built", "tree")},
              "home": bool(tool.get("home")),
              "installed": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    # What a launcher needs to show the tool, since a tool from another repository
    # arrives without its tool.toml.
    # What it needs to start and stop it: the units, and what they hold exclusively.
    for k in ("title", "description", "notes", "port", "kiosk", "panel", "health", "deck", "summary", "map", "category",
              "writes", "claims", "units", "start", "accessories", "version", "author", "license", "homepage"):
        if tool.get(k):
            record[k] = tool[k]
    host.run(f"sudo tee {ETC}/{tool['name']}.json >/dev/null && sudo chmod 644 {ETC}/{tool['name']}.json",
             stdin=json.dumps(record) + "\n")


def login_user(host: Host) -> str:
    return host.target.split("@")[0] if "@" in host.target else host.run("id -un")


def setup(host: Host, log: Log = _quiet) -> None:
    """Make the device a flashing station (ddtlib.station). Safe to run again."""
    log("Setting up the flashing station")
    for line in host.run(station.script(login_user(host)), timeout=1800).splitlines():
        log(line)


def ensure_station(host: Host, log: Log = _quiet) -> None:
    """Set the station up if this device has never had it, or has an older one."""
    have = host.run(f"cat {station.MARK} 2>/dev/null || true")
    if not have.isdigit() or int(have) < station.VERSION:
        setup(host, log=log)


def _built_in(*args: str, root: bool = False) -> str:
    """The shell command that runs built_in.py on the device: the file itself goes along, so nothing has to be installed."""
    source = Path(built_in.__file__).read_text()
    return ("sudo " if root else "") + "python3 -I -c " + " ".join(shlex.quote(a) for a in (source, *args))


def mark_built_in(host: Host, port: str, name: str, tool: str = "", by: str = "", log: Log = _quiet) -> None:
    """Mark the board on a serial port as built into the tester. Nothing writes to it from then on, except the tool it is for."""
    if not station.PORT.match(port):
        raise FlightError("not a serial port")
    log(_said(host, _built_in("add", port, name, tool, by, root=True)))


def unmark_built_in(host: Host, ident: str, log: Log = _quiet) -> None:
    log(_said(host, _built_in("remove", ident, root=True)))


def _said(host: Host, command: str) -> str:
    """What the command says. Its own refusals (exit 3) are sentences, raised as they are."""
    out = host.run(command + ' || { c=$?; [ $c = 3 ] && echo "refused"; exit $(( c == 3 ? 0 : c )); }', timeout=60)
    if out.endswith("refused"):
        raise FlightError(out.removesuffix("refused").strip())
    return out


def flash_usb(host: Host, port: str, image: bytes, baud: int = 460800, log: Log = _quiet) -> None:
    """Write an ESP32 app image to the board on one of the device's serial ports. Not to one that is built into the tester."""
    _said(host, _built_in("check", port))
    offset = station.FACTORY_OFFSET if station.image_kind(image) == "factory" else station.APP_OFFSET
    command = station.flash_esp32_argv(port, "$f", baud, offset).replace("'$f'", '"$f"')
    ensure_station(host, log=log)
    log(f"Writing {len(image)} bytes to {port}")
    out = host.run('f=$(mktemp /tmp/ddt-flash-XXXXXX.bin); trap \'rm -f "$f"\' EXIT; cat >"$f"; ' + command + " 2>&1",
                   stdin=image, timeout=600)
    for line in out.splitlines():
        if line.strip() and not line.startswith("Writing at"):
            log(line)


def install(host: Host, tool: dict, bundle: bytes, meta: dict, start: bool = True, key: str = "",
            log: Log = _quiet) -> None:
    """Copy the bundle to the device and install it. With start=False it is left installed but stopped."""
    name = tool["name"]
    try:
        ensure_station(host, log=log)
    except FlightError as err:
        log(f"Flashing station not set up: {err}")
    if tool["source"] is None:
        user = f"ddt-{name}"
        packages = " ".join(shlex.quote(p) for p in tool["apt"] + ["curl", "python3"])
        missing = host.run(f"for p in {packages}; do dpkg -s $p >/dev/null 2>&1 || echo $p; done")
        if missing:
            log("Installing " + " ".join(missing.split()))
            host.run("sudo apt-get update -qq && sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "
                     + " ".join(shlex.quote(p) for p in missing.split()) + " >/dev/null")
        have = host.run("/usr/bin/python3 -c 'import sys; print(*sys.version_info[:2])' || true").split()
        if len(have) == 2 and (int(have[0]), int(have[1])) < (3, 11):
            raise FlightError(f"{tool['title']} needs Python 3.11 or newer, and this device has {'.'.join(have)}. Use Debian 12 or newer.")
        if not host.run("command -v uv || true"):
            log("Installing uv")
            host.run(UV_INSTALL + " >/dev/null 2>&1")
        host.run(f"id {user} >/dev/null 2>&1 || sudo useradd --system --home-dir /var/lib/{name} "
                 f"--shell /usr/sbin/nologin {user}")
        if tool["groups"]:
            # Raspberry Pi OS has gpio, i2c and spi. Elsewhere they are missing, and a unit that names one would not start.
            host.run(f"for g in {' '.join(tool['groups'])}; do getent group $g >/dev/null || sudo groupadd --system $g; done; "
                     f"sudo usermod -aG {','.join(tool['groups'])} {user}")
        log("Copying files")
        _unpack(host, name, bundle, keep_venv=True, owner_is_login=False)
        log("Installing Python packages")
        host.run(f"cd {REMOTE}/{name} && sudo env UV_CACHE_DIR=/var/cache/ddt-uv "
                 "uv sync --quiet --frozen --no-dev --compile-bytecode --python /usr/bin/python3")
        if tool["mcp"] or tool.get("api"):
            hash_path = f"{ETC}/{name}.keyhash"
            if key:
                digest = hashlib.sha256(key.encode()).hexdigest()
                host.run(f"sudo tee {hash_path} >/dev/null && sudo chmod 644 {hash_path}", stdin=digest + "\n")
                log("Machine key set")
            elif not host.run(f"test -s {hash_path} && echo yes || true"):
                log("No key given (DDT_TOOL_KEY). Its machine endpoints answer 503 until one is set.")
        unit = tool["units"][0]
        host.run(f"sudo install -m 644 {REMOTE}/{name}/deploy/{name}.service /etc/systemd/system/{unit} && "
                 "sudo systemctl daemon-reload")
        if tool.get("udev"):
            install_udev(host, tool, log)
        screen = False
        if tool.get("home"):
            screen = install_kiosk(host, tool, log)
            if screen:
                take_screen(host, tool, log)
        elif tool.get("kiosk"):
            home = home_tool(host, name)
            if home:
                log(f"{home} is this device's home screen: {tool['title']} opens inside it")
            else:
                screen = install_kiosk(host, tool, log)
        _record(host, tool, meta)
        if start:
            host.run(f"sudo systemctl enable -q {unit} && sudo systemctl restart {unit}")
            if screen:
                ku = kiosk_unit.unit_name(name)
                host.run(f"sudo systemctl enable -q {ku} && sudo systemctl restart --no-block {ku}")
    else:
        log("Copying files")
        _unpack(host, name, bundle, keep_venv=False, owner_is_login=True)
        log("Running the installer: " + tool["source"]["install"])
        out = host.run(f"cd {REMOTE}/{name} && {tool['source']['install']}", timeout=3600)
        for line in out.splitlines()[-15:]:
            log("  " + line)
        _record(host, tool, meta)
        held = yield_screen(host, tool, log)
        wanted = [u for u in tool["start"] if u not in held]
        if start:
            # Installers usually start their units already; this makes sure, and
            # puts back any the installer of another tool turned off.
            if wanted:
                host.run(f"sudo systemctl enable -q {_units(wanted)} && sudo systemctl restart {_units(wanted)}")
        else:
            stop(host, tool)
    if start:
        wait_healthy(host, tool, log)
    else:
        log("Installed and left stopped")


def install_kiosk(host: Host, tool: dict, log: Log = _quiet) -> bool:
    """Put the tool's page on the device's screen. False, and nothing installed, when no screen is connected."""
    if not host.run(kiosk_unit.HAS_SCREEN, check=False):
        log("No screen connected: the kiosk is not installed. Install the tool again once one is plugged in.")
        return False
    log("Setting up the kiosk on the screen")
    host.run(kiosk_unit.PACKAGES, timeout=1800)
    host.run(kiosk_unit.USER_SETUP)
    host.run(f"sudo tee {kiosk_unit.LAUNCHER} >/dev/null && sudo chmod 755 {kiosk_unit.LAUNCHER}",
             stdin=kiosk_unit.LAUNCHER_SCRIPT)
    host.run(f"sudo rm -rf {kiosk_unit.ADDON} && sudo mkdir -p {kiosk_unit.ADDON} && "
             f"sudo tar -xzf - -C {kiosk_unit.ADDON} --no-same-owner && sudo chmod -R a+rX {kiosk_unit.ADDON}",
             stdin=kiosk_unit.addon_bundle())
    ku = kiosk_unit.unit_name(tool["name"])
    host.run(f"sudo tee /etc/systemd/system/{ku} >/dev/null && sudo chmod 644 /etc/systemd/system/{ku} && "
             "sudo systemctl daemon-reload", stdin=kiosk_unit.unit(tool))
    return True


def home_tool(host: Host, other_than: str = "") -> str:
    """The installed tool that is the device's home screen (the launcher), or ''."""
    out = host.run(f"grep -ls '\"home\": true' {ETC}/*.json 2>/dev/null || true", check=False)
    for path in out.split():
        name = path.rsplit("/", 1)[-1].removesuffix(".json")
        if name != other_than and re.fullmatch(r"[a-z][a-z0-9-]{1,40}", name):
            return name
    return ""


# Units that draw on the screen: anything run under cage, and the kiosk units
# (and their rotation helpers) that tools from other repositories install.
SCREEN_UNITS = r"""for f in /etc/systemd/system/*.service; do
  u=${f##*/}
  [ -f "$f" ] || continue
  case "$u" in *kiosk*) echo "$u"; continue;; esac
  grep -Eq '^ExecStart=.*cage( |$)' "$f" && echo "$u"
done; true"""


def screen_units(host: Host, other_than: str = "") -> list[str]:
    """The installed units that put something on the screen, other_than excepted."""
    out = host.run(SCREEN_UNITS, check=False)
    return [u for u in out.split() if u != other_than and UNIT.fullmatch(u)]


def _turn_off(host: Host, units: list[str]) -> None:
    for u in units:
        q = shlex.quote(u)
        host.run(f"sudo systemctl disable -q --now {q} 2>/dev/null || true; "
                 f"sudo systemctl reset-failed {q} 2>/dev/null || true")


def take_screen(host: Host, tool: dict, log: Log = _quiet) -> None:
    """The home tool takes the screen: every other kiosk goes off, and its page opens inside the home tool.

    DDT's own kiosk units are removed. A tool from another repository keeps its
    unit files (its installer owns them), turned off.
    """
    mine = kiosk_unit.unit_name(tool["name"])
    others = screen_units(host, mine)
    _turn_off(host, others)
    for u in others:
        if re.fullmatch(r"ddt-[a-z0-9-]+-kiosk\.service", u):
            host.run(f"sudo rm -f /etc/systemd/system/{shlex.quote(u)}")
    if others:
        host.run("sudo systemctl daemon-reload")
        log(f"{tool['title']} has the screen now; turned off " + ", ".join(others))


def yield_screen(host: Host, tool: dict, log: Log = _quiet) -> list[str]:
    """After another repository's installer runs, give the screen back to the home tool.

    Those installers often set up a kiosk of their own. With a home tool on the
    device it fights the home tool's kiosk for the screen and ignores the
    screen's rotation, so it goes off and the tool's page opens in the home tool.
    Answers the units turned off.
    """
    home = home_tool(host, tool["name"])
    if not home:
        return []
    ku = kiosk_unit.unit_name(home)
    others = screen_units(host, ku)
    _turn_off(host, others)
    if others:
        host.run(f"sudo systemctl reset-failed {ku} 2>/dev/null || true; sudo systemctl restart --no-block {ku}")
        log(f"{home} keeps the screen: turned off " + ", ".join(others) + f"; {tool['title']} opens inside it")
    return others


def install_udev(host: Host, tool: dict, log: Log = _quiet) -> None:
    """Install deploy/<name>.rules, so the tool's user can open the USB devices it drives."""
    name = tool["name"]
    host.run(f"sudo install -m 644 {REMOTE}/{name}/deploy/{name}.rules {udev_path(name)} && "
             # A container has no udev of its own: the rule is of no use there, and no reason to stop.
             "{ sudo udevadm control --reload && "
             "sudo udevadm trigger --action=add --subsystem-match=usb --subsystem-match=hidraw; } 2>/dev/null || true")
    log("USB access rule installed")


def udev_path(name: str) -> str:
    return f"/etc/udev/rules.d/70-ddt-{name}.rules"


def set_screen(host: Host, rotate: int, log: Log = _quiet) -> list[str]:
    """Turn the kiosk screen (and its touch) by rotate degrees clockwise; restart the kiosks showing on it."""
    conf, rule = kiosk_unit.screen_files(rotate)
    host.run("command -v wlr-randr >/dev/null || { sudo apt-get update -qq && "
             "sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq wlr-randr >/dev/null; }", timeout=900)
    host.run(f"sudo mkdir -p /etc/ddt && sudo tee {kiosk_unit.SCREEN_FILE} >/dev/null", stdin=conf)
    host.run(f"sudo tee {kiosk_unit.TOUCH_RULE} >/dev/null && sudo udevadm control --reload && "
             "sudo udevadm trigger --subsystem-match=input", stdin=rule)
    running = host.run("systemctl list-units --no-legend --plain --state=active 'ddt-*-kiosk.service' "
                       "| awk '{print $1}'", check=False).split()
    for u in running:
        host.run(f"sudo systemctl restart --no-block {shlex.quote(u)}")
    log(f"Screen turned {rotate} degrees" + (f"; restarted {', '.join(running)}" if running else ""))
    return running


# Joins the console's websocket to the device's own VNC server (loopback only), through ssh's stdin and stdout.
SCREEN_BRIDGE = (f"exec 3<>/dev/tcp/127.0.0.1/{kiosk_unit.VNC_PORT} || exit 3; "
                 "cat <&3 & exec cat >&3")


def screen_argv(host: Host) -> list[str]:
    """The ssh command that carries the device's screen (RFB) on stdin and stdout."""
    return ["ssh", *host.opts, host.target, "bash -c " + shlex.quote(SCREEN_BRIDGE)]


def health_url(tool: dict, address: str = "127.0.0.1") -> str:
    return f"http://{address}:{tool['port']}{tool['health']}"


def wait_healthy(host: Host, tool: dict, log: Log = _quiet, tries: int = 30) -> None:
    url = health_url(tool)
    for _ in range(tries):
        body = host.run(f"curl -fsS -m 3 {shlex.quote(url)} || true", check=False)
        if body and (not tool["health_says"] or tool["health_says"] in body):
            log(f"Up: http://{host.address}:{tool['port']}/")
            return
        time.sleep(2)
    tail = host.run(f"sudo journalctl -u {shlex.quote(tool['start'][0])} -n 30 --no-pager", check=False)
    raise FlightError(f"{tool['name']} did not answer its health check\n{tail}")


def start(host: Host, tool: dict, log: Log = _quiet) -> None:
    units = tool["start"]
    if tool.get("source") is not None and home_tool(host, tool["name"]):
        # The home tool has the screen: the tool's own kiosk stays off.
        held = set(screen_units(host))
        units = [u for u in units if u not in held]
    optional = [kiosk_unit.unit_name(tool["name"])] if tool.get("kiosk") else []
    needed = [u for u in units if u not in optional]
    host.run(f"sudo systemctl reset-failed {_units(units)} 2>/dev/null || true; "
             f"sudo systemctl enable -q --now {_units(needed)}")
    # The kiosk is there only on a device with a screen.
    for u in optional:
        host.run(f"if [ -f /etc/systemd/system/{u} ]; then sudo systemctl enable -q {u} && "
                 f"sudo systemctl restart --no-block {u}; fi")
    wait_healthy(host, tool, log)


def stop(host: Host, tool: dict, log: Log = _quiet) -> None:
    host.run(f"for u in {_units(tool['units'])}; do sudo systemctl disable -q --now $u 2>/dev/null || true; done")
    log(f"Stopped {tool['name']}")


def remove(host: Host, tool: dict, purge: bool = False, log: Log = _quiet) -> None:
    name = tool["name"]
    stop(host, tool)
    if tool["source"] is None:
        files = " ".join(f"/etc/systemd/system/{u}" for u in tool["units"])
        host.run(f"sudo rm -f {files}; sudo systemctl daemon-reload")
        if tool.get("udev"):
            host.run(f"sudo rm -f {udev_path(name)} && sudo udevadm control --reload")
        if tool.get("home"):
            log("The screen is free again: install a tool with a kiosk again to put it on the screen")
        if purge:
            host.run(f"sudo rm -rf /var/lib/{name} {ETC}/{name}.keyhash; sudo userdel ddt-{name} 2>/dev/null || true")
            for secret in tool.get("secrets", []):
                host.run(f"sudo rm -f {ETC}/{name}.{secret}")
    # Writes go off with the tool, so a later install starts read-only again.
    host.run(f"sudo rm -rf {REMOTE}/{name} {ETC}/{name}.json {writes_path(name)}")
    if tool["source"] is not None:
        log(f"Removed {name}'s files. Its installer's own units and packages are left in place, stopped.")
    else:
        log(f"Removed {name}" + (" and its data" if purge else ". Its data and key were kept."))


def writes_path(name: str) -> str:
    return f"{ETC}/{name}.allow-writes"


def set_writes(host: Host, tool: dict, on: bool, by: str = "", log: Log = _quiet) -> None:
    """Turn a tool's writes on or off: Modbus writes, supply setpoints, transmitting on a bus.

    The tool reads the switch file each time something asks to write, and asks
    the person to confirm each write as well. Production devices never get
    here: the console refuses before and again while the job runs.
    """
    if not tool.get("writes"):
        raise FlightError(f"{tool['name']} has no writes to turn on")
    path = writes_path(tool["name"])
    if on:
        stamp = json.dumps({"on": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "by": by[:120]})
        host.run(f"sudo mkdir -p {ETC} && sudo tee {path} >/dev/null && sudo chmod 644 {path}", stdin=stamp + "\n")
        log(f"Writes on for {tool['name']}: {tool['writes']}")
    else:
        host.run(f"sudo rm -f {path}")
        log(f"Writes off for {tool['name']}. It only reads now.")


SECRET_NAME = re.compile(r"^[a-z][a-z0-9-]{0,30}$")


def put_secret(host: Host, tool: dict, name: str, value: str, log: Log = _quiet) -> None:
    """Write one of the tool's secrets to /etc/ddt/<tool>.<name>, readable by root and the tool's user only."""
    if name not in tool.get("secrets", []):
        raise FlightError(f"{tool['name']} takes no secret called {name}. It takes: {', '.join(tool.get('secrets', [])) or 'none'}")
    if not SECRET_NAME.match(name) or not value or len(value) > 8192 or "\n" in value.strip("\n"):
        raise FlightError("a secret is one line of at most 8 KB")
    path = f"{ETC}/{tool['name']}.{name}"
    group = f"ddt-{tool['name']}" if tool["source"] is None else "root"
    host.run(f"sudo mkdir -p {ETC} && sudo install -m 640 -o root -g {shlex.quote(group)} /dev/null {path} && "
             f"sudo tee {path} >/dev/null", stdin=value.strip("\n") + "\n")
    log(f"Saved {name} for {tool['name']} (only its SHA-256 prefix is shown: "
        f"{hashlib.sha256(value.encode()).hexdigest()[:8]})")


def conflicts(tool: dict, others: Iterable[dict], shared_screen: bool = False) -> list[dict]:
    """Other tools that hold one of this tool's claims (the screen, a serial adapter).

    With shared_screen (a home tool such as the launcher is installed), the
    screen is not claimed: every tool's page opens inside the home screen.
    """
    mine = set(tool["claims"]) - ({"screen"} if shared_screen else set())
    return [o for o in others if o["name"] != tool["name"] and mine & set(o["claims"])]


# The interfaces the console can switch, by the name raspi-config gives them (CAN is a
# config.txt overlay, read but set by hand: its overlay depends on the HAT).
INTERFACE_NAMES = {"i2c": "i2c", "spi": "spi", "serial": "serial_hw", "onewire": "onewire", "can": "can"}
SWITCHABLE = ("i2c", "spi", "serial", "onewire")


def set_interfaces(host: Host, wanted: dict[str, bool], log: Log = _quiet) -> list[str]:
    """Turn the Pi's interfaces on or off with raspi-config. Returns what changed; a reboot finishes it."""
    bad = [k for k in wanted if k not in SWITCHABLE or not isinstance(wanted[k], bool)]
    if bad:
        raise FlightError("Unknown interface: " + ", ".join(sorted(map(str, bad))))
    now = inspect(host, [])["interfaces"]
    changed = [k for k, on in wanted.items() if now.get(k) != on]
    for k in changed:
        on = wanted[k]
        host.run(f"sudo raspi-config nonint do_{INTERFACE_NAMES[k]} {0 if on else 1}", timeout=120)
        log(f"{INTERFACE_LABELS[k]} {'on' if on else 'off'}")
    if changed:
        host.run("sudo touch /run/ddt-reboot")
        log("Restart the device to finish")
    else:
        log("Nothing to change")
    return changed


INTERFACE_LABELS = {"i2c": "I2C", "spi": "SPI", "serial": "Serial port (UART)", "onewire": "1-Wire", "can": "CAN"}


def reboot(host: Host, log: Log = _quiet) -> None:
    """Restart the device. The connection drops as it goes down; that is the expected end."""
    log("Restarting")
    host.run("sudo systemd-run --on-active=2 --timer-property=AccuracySec=100ms /bin/systemctl reboot",
             check=False, timeout=30)


INSPECT = r"""
echo "hostname=$(hostname)"
echo "model=$(tr -d '\0' </proc/device-tree/model 2>/dev/null || true)"
. /etc/os-release 2>/dev/null && echo "os=$PRETTY_NAME"
echo "kernel=$(uname -r)"
echo "uptime=$(cut -d' ' -f1 /proc/uptime)"
echo "load=$(cut -d' ' -f1-3 /proc/loadavg)"
echo "mem=$(awk '/MemTotal/{t=$2}/MemAvailable/{a=$2}END{print t" "a}' /proc/meminfo)"
echo "disk=$(df -Pk / | awk 'NR==2{print $2" "$4}')"
echo "temp=$(cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null || true)"
if command -v vcgencmd >/dev/null; then
  echo "throttled=$(vcgencmd get_throttled 2>/dev/null | cut -d= -f2 || true)"
  echo "volts=$(vcgencmd measure_volts core 2>/dev/null | cut -d= -f2 || true)"
  echo "input_volts=$(vcgencmd pmic_read_adc EXT5V_V 2>/dev/null | sed -n 's/.*=//p' || true)"
fi
ip -br addr 2>/dev/null | while read -r ifname state addrs; do
  [ "$ifname" = lo ] || echo "net=$ifname $state $addrs"
done
for d in /sys/bus/usb/devices/*; do
  [ -f "$d/idVendor" ] && echo "usb=$(cat "$d/idVendor"):$(cat "$d/idProduct") $(cat "$d/product" 2>/dev/null || true)"
done
for c in /sys/class/drm/card*-*; do
  [ -f "$c/status" ] && echo "display=$(basename "$c") $(cat "$c/status")"
done
for f in /etc/ddt/*.json; do
  [ -f "$f" ] && echo "installed=$(tr -d '\n' < "$f")"
done
for f in /etc/ddt/*.allow-writes; do
  [ -f "$f" ] && echo "writes=$(basename "$f" .allow-writes)"
done
# The Pi's interfaces: raspi-config answers 0 for on.
if command -v raspi-config >/dev/null 2>&1; then
  for i in i2c spi serial_hw onewire; do echo "iface=$i $(sudo -n raspi-config nonint get_$i 2>/dev/null || true)"; done
fi
cfg=/boot/firmware/config.txt; [ -f "$cfg" ] || cfg=/boot/config.txt
[ -f "$cfg" ] && echo "iface=can $(grep -Eq '^dtoverlay=(mcp2515|mcp251xfd|seeed-can-fd|spi[0-9]-mcp2515)' "$cfg" && echo 0 || echo 1)"
echo "rotate=$(sed -n 's/^rotate=\([0-9]*\)$/\1/p' /etc/ddt/screen 2>/dev/null | tail -n 1)"
if [ -e /run/ddt-reboot ] || [ -e /var/run/reboot-required ]; then echo "reboot=yes"; fi
for u in $UNITS; do
  a=$(systemctl is-active "$u" 2>/dev/null || true)
  e=$(systemctl is-enabled "$u" 2>/dev/null || true)
  if systemctl cat "$u" >/dev/null 2>&1; then p=present; else p=absent; fi
  echo "unit=$u ${a:-unknown} ${e:-unknown} $p"
done
"""


def inspect(host: Host, tools: Iterable[dict]) -> dict:
    units = sorted({u for t in tools for u in t.get("units", [])})
    out = host.run(f"UNITS={shlex.quote(' '.join(units))}\n" + INSPECT + station.INSPECT + _built_in("show") + " || true\n", timeout=30)
    facts: dict = {"usb": [], "displays": [], "net": [], "installed": {}, "units": {}, "writes": [],
                   "interfaces": {}, "rotate": 0, "reboot": False, "ports": [], "station": 0,
                   "built_in": [], "built_in_error": ""}
    on_port = {}
    for line in out.splitlines():
        key, _, value = line.partition("=")
        if key == "net":
            parts = value.split()
            if len(parts) >= 2:
                facts["net"].append({"name": parts[0].split("@")[0], "state": parts[1], "addresses": parts[2:]})
        elif key == "usb":
            usb_id, _, product = value.partition(" ")
            facts["usb"].append({"id": usb_id, "product": product})
        elif key == "display":
            conn, _, status = value.partition(" ")
            if "Writeback" in conn:
                continue
            facts["displays"].append({"connector": conn.split("-", 1)[-1], "status": status})
        elif key == "installed":
            try:
                record = json.loads(value)
                facts["installed"][record["tool"]] = record
            except (ValueError, KeyError):
                pass
        elif key == "writes":
            if re.fullmatch(r"[a-z][a-z0-9-]{1,40}", value):
                facts["writes"].append(value)
        elif key == "iface":
            name, _, state = value.partition(" ")
            if name in INTERFACE_NAMES.values() and state in ("0", "1"):
                facts["interfaces"][{v: k for k, v in INTERFACE_NAMES.items()}[name]] = state == "0"
        elif key == "station":
            facts["station"] = int(value) if value.isdigit() else 0
        elif key == "port":
            name, _, path = value.partition(" ")
            if station.PORT.match("/dev/serial/by-id/" + name):
                facts["ports"].append({"path": "/dev/serial/by-id/" + name, "name": name, "tty": path})
        elif key == "tty":
            if station.PORT.match(value) and value not in [p["tty"] for p in facts["ports"]]:
                facts["ports"].append({"path": value, "name": value.rsplit("/", 1)[-1], "tty": value})
        elif key in ("builtin", "board"):
            try:
                got = json.loads(value)
            except ValueError:
                continue
            if key == "builtin" and built_in.clean(got):
                facts["built_in"].append(built_in.clean(got))
            elif key == "board" and isinstance(got, dict):
                on_port[got.get("tty")] = {k: built_in.text(got.get(k), 80) for k in ("usb", "serial", "socket", "product", "built_in")}
        elif key == "builtin_error":
            facts["built_in_error"] = value
        elif key == "rotate":
            facts["rotate"] = int(value) if value in ("90", "180", "270") else 0
        elif key == "reboot":
            facts["reboot"] = value == "yes"
        elif key == "unit":
            parts = value.split()
            if len(parts) == 4:
                facts["units"][parts[0]] = {"active": parts[1], "enabled": parts[2], "present": parts[3] == "present"}
        elif key in ("hostname", "model", "os", "kernel", "uptime", "load", "mem", "disk", "temp", "throttled",
                     "volts", "input_volts"):
            # vcgencmd answers "Command not registered" on boards without the reading.
            if key in ("volts", "input_volts") and not re.fullmatch(r"[0-9.]+ ?V", value):
                continue
            facts[key] = value
    for p in facts["ports"]:
        p.update(on_port.get(p["tty"], {}))
    return facts


def tool_state(tool: dict, facts: dict) -> str:
    """running, stopped, partial, installed-elsewhere or absent, from inspect() facts."""
    units = [facts["units"].get(u) for u in tool["units"]]
    present = [u for u in units if u and u["present"]]
    if not present and tool["name"] not in facts["installed"]:
        return "absent"
    # The first unit in start is the tool's own service. The rest (a kiosk on
    # the screen, say) may be shared with other tools, so they alone never
    # make a tool look started.
    if not tool["start"]:
        return "stopped"
    main = facts["units"].get(tool["start"][0])
    if not main or main["active"] != "active":
        return "stopped"
    # A catalog tool's kiosk exists only on a device with a screen: absent, it is not missed.
    kiosk = kiosk_unit.unit_name(tool["name"]) if tool.get("kiosk") else None
    wanted = [s for s in tool["start"] if s != kiosk or (facts["units"].get(s) or {}).get("present")]
    # Another repository's kiosk turned off because the home tool has the screen is not missed either.
    if tool.get("source") is not None:
        wanted = [s for s in wanted if "kiosk" not in s or (facts["units"].get(s) or {}).get("enabled") == "enabled"]
    active = [u for u in (facts["units"].get(s) for s in wanted) if u and u["active"] == "active"]
    return "running" if len(active) == len(wanted) else "partial"
