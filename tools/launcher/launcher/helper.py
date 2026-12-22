"""The launcher's root helper: the few things a device's screen may do that need root.

It listens on a Unix socket only the launcher's user can open, takes one JSON
object per connection and answers with one. Every command is in DO below. None
takes a path, a unit name or a command line: a tool is named, and its units come
from its install record in /etc/ddt, which only root can write.

    start, stop, restart, log     a tool's units
    brightness, screen            the panel's backlight
    screenshot                    a PNG of what the screen shows
    power, kiosk                  restart or shut down the device; restart its screen
    wifi                          list networks, join one, forget it, turn it on or off
    time                          the time zone
    usb                           sticks: list, copy a file from the launcher's folder, eject

Standard library only: it runs on the system's Python as root
(ddt-launcher-helper.service).
"""

from __future__ import annotations

import base64
import glob
import json
import os
import pwd
import re
import select
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

SOCKET = "/run/ddt-launcher/helper.sock"
RECORDS = Path("/etc/ddt")
FILES = Path("/var/lib/launcher/files")
MEDIA = Path("/run/ddt-launcher/media")
APP_USER = "ddt-launcher"
KIOSK_USER = "ddt-kiosk"
KIOSK_UNIT = "ddt-launcher-kiosk.service"
NAME = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
UNIT = re.compile(r"^[A-Za-z0-9@._-]{1,80}\.service$")
FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ ()-]{0,119}$")
ZONE = re.compile(r"^[A-Za-z][A-Za-z0-9_+-]{0,30}(/[A-Za-z0-9_+-]{1,30}){0,2}$")
STICK = re.compile(r"^sd[a-z][0-9]{0,2}$")
STICK_FS = {"vfat": "vfat", "exfat": "exfat", "ntfs": "ntfs3", "ext4": "ext4", "ext3": "ext3", "ext2": "ext2"}
SAFE = "nosuid,nodev,noexec,noatime"
usb_lock = threading.Lock()


class Refused(ValueError):
    """Said to the person as it is."""


def run(*argv: str, timeout: float = 20, stdin: bytes | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, timeout=timeout, input=stdin, check=False,
                          env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C.UTF-8"})


def text(p: subprocess.CompletedProcess) -> str:
    return p.stdout.decode(errors="replace").strip()


# Tools ---------------------------------------------------------------------------

def units(tool) -> tuple[list[str], list[str]]:
    """(every unit the tool owns, the ones that start it), from its install record."""
    if not isinstance(tool, str) or not NAME.match(tool) or tool == "launcher":
        raise Refused("That tool cannot be changed from here.")
    try:
        record = json.loads((RECORDS / f"{tool}.json").read_text()[:32_000])
    except (OSError, ValueError):
        raise Refused("That tool is not installed.") from None
    owned = [u for u in record.get("units") or [f"ddt-{tool}.service"] if isinstance(u, str) and UNIT.match(u)]
    first = [u for u in record.get("start") or owned if u in owned]
    # The launcher has the screen: another kiosk would take it away.
    first = [u for u in first if "kiosk" not in u]
    if not first:
        raise Refused("That tool has no service to start.")
    return owned, first


def start(m: dict) -> dict:
    _, first = units(m.get("tool"))
    run("systemctl", "reset-failed", *first)
    p = run("systemctl", "enable", "--now", *first, timeout=60)
    if p.returncode:
        raise Refused("It did not start. Its log says why.")
    return {}


def stop(m: dict) -> dict:
    owned, _ = units(m.get("tool"))
    for u in owned:
        run("systemctl", "disable", "--now", u, timeout=60)
    return {}


def restart(m: dict) -> dict:
    _, first = units(m.get("tool"))
    if run("systemctl", "restart", *first, timeout=60).returncode:
        raise Refused("It did not start again. Its log says why.")
    return {}


def log(m: dict) -> dict:
    owned, _ = units(m.get("tool"))
    argv = ["journalctl", "--no-pager", "-o", "short-iso", "-n", "300"]
    for u in owned:
        argv += ["-u", u]
    return {"lines": [line[:600] for line in text(run(*argv)).splitlines()][-300:]}


# Screen --------------------------------------------------------------------------

def backlight() -> Path | None:
    found = sorted(glob.glob("/sys/class/backlight/*"))
    return Path(found[0]) if found else None


def brightness(m: dict) -> dict:
    light, level = backlight(), m.get("level")
    if light is None:
        raise Refused("This screen has no brightness to set.")
    if isinstance(level, bool) or not isinstance(level, int) or not 1 <= level <= 100:
        raise Refused("Brightness is from 1 to 100.")
    most = int((light / "max_brightness").read_text())
    (light / "brightness").write_text(str(max(1, round(most * level / 100))))
    return {}


def screen(m: dict) -> dict:
    light = backlight()
    if light is None or not (light / "bl_power").exists():
        raise Refused("This screen cannot be turned off from here.")
    (light / "bl_power").write_text("0" if m.get("on") else "4")
    if not m.get("on") and not any(t.name == "wake" and t.is_alive() for t in threading.enumerate()):
        threading.Thread(target=wake, args=(light / "bl_power",), name="wake", daemon=True).start()
    return {}


# A dark screen must come back at a touch whatever the page thinks: it may have crashed, or have been loaded anew and
# not know that the light is off. So this watches the touch screen itself, and only while the light is off.
FINGER, CLICK, LETTER = 0x14A, 0x110, 30      # BTN_TOUCH, BTN_LEFT and KEY_A: a touch screen, a mouse, a keyboard


def wakers(root: Path = Path("/sys/class/input")) -> list[str]:
    """The input devices a person would wake a screen with. Not a television's remote on HDMI, which also has keys."""
    out = []
    for at in sorted(root.glob("event*")):
        try:
            name = (at / "device/name").read_text().strip()
            words = [int(w, 16) for w in (at / "device/capabilities/key").read_text().split()]
        except (OSError, ValueError):
            continue
        bits = sum(w << 8 * struct.calcsize("l") * n for n, w in enumerate(reversed(words)))
        if not name.startswith("vc4-hdmi") and any(bits >> k & 1 for k in (FINGER, CLICK, LETTER)):
            out.append(f"/dev/input/{at.name}")
    return out


def wake(power: Path, find=wakers, settle: float = 1.0, again: float = 10.0) -> None:
    """Turn the light on at the first touch, click or key. Ends when it is on, by whoever."""
    held: dict[str, int] = {}
    begin = time.monotonic()                   # the finger that turned it off is still leaving the glass
    try:
        while power.read_text().strip() != "0":
            for path in set(find()) - set(held):
                try:
                    held[path] = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
                except OSError:
                    continue
            ready, _, _ = select.select(list(held.values()), [], [], min(again, 1.0))
            for path, fd in list(held.items()):
                if fd not in ready:
                    continue
                try:
                    touched = bool(os.read(fd, 4096))
                except BlockingIOError:
                    continue
                except OSError:
                    touched = False
                if not touched:                # it was unplugged
                    os.close(held.pop(path))
                elif time.monotonic() - begin > settle:
                    power.write_text("0")
                    return
    except OSError:
        return
    finally:
        for fd in held.values():
            os.close(fd)


def screenshot(m: dict) -> dict:
    try:
        who = pwd.getpwnam(KIOSK_USER)
    except KeyError:
        raise Refused("This device has no screen to picture.") from None
    folder = f"/run/user/{who.pw_uid}"
    found = sorted(p for p in glob.glob(f"{folder}/wayland-*") if not p.endswith(".lock"))
    if not found or not shutil.which("grim"):
        raise Refused("The screen cannot be pictured on this device.")
    p = run("setpriv", f"--reuid={who.pw_uid}", f"--regid={who.pw_gid}", "--init-groups", "env",
            f"XDG_RUNTIME_DIR={folder}", f"WAYLAND_DISPLAY={os.path.basename(found[0])}", "grim", "-", timeout=15)
    if p.returncode or not p.stdout.startswith(b"\x89PNG"):
        raise Refused("The picture did not come out. Try again.")
    return {"png": base64.b64encode(p.stdout).decode()}


def power(m: dict) -> dict:
    verb = {"restart": "reboot", "off": "poweroff"}.get(m.get("action"))
    if not verb:
        raise Refused("Unknown action.")
    threading.Timer(1.0, lambda: run("systemctl", "--no-wall", verb)).start()   # the answer goes out first
    return {}


def kiosk(m: dict) -> dict:
    threading.Timer(0.5, lambda: run("systemctl", "restart", KIOSK_UNIT, timeout=60)).start()
    return {}


# Wi-Fi ---------------------------------------------------------------------------

def nm(*argv: str, timeout: float = 20) -> subprocess.CompletedProcess:
    if not shutil.which("nmcli"):
        raise Refused("This device does not manage its Wi-Fi with NetworkManager.")
    return run("nmcli", "--terse", "--escape", "no", *argv, timeout=timeout)


def wifi_device() -> tuple[str, str]:
    """(name, state) of the first Wi-Fi device, or ('', '')."""
    for line in text(nm("--fields", "DEVICE,TYPE,STATE", "device")).splitlines():
        name, kind, state = (line.split(":", 2) + ["", ""])[:3]
        if kind == "wifi":
            return name, state
    return "", ""


def wifi(m: dict) -> dict:
    dev, state = wifi_device()
    action = m.get("action", "status")
    if not dev:
        return {"device": "", "state": "none", "networks": [], "saved": []}
    if action == "status":
        now = text(nm("--fields", "GENERAL.CONNECTION,IP4.ADDRESS", "device", "show", dev)).splitlines()
        pick = {k: v for k, _, v in (line.partition(":") for line in now)}
        saved = [n for n, _, k in (line.rpartition(":") for line in text(nm("--fields", "NAME,TYPE", "connection")).splitlines()) if "wireless" in k]
        return {"device": dev, "state": state, "on": text(nm("radio", "wifi")) == "enabled",
                "joined": pick.get("GENERAL.CONNECTION", "") if state == "connected" else "",
                "address": pick.get("IP4.ADDRESS[1]", "").split("/")[0], "saved": saved[:50]}
    if state == "unmanaged":
        raise Refused("Another tool is using the Wi-Fi radio. Give it back there first: in SDR Monitor, Receivers, Use for Network.")
    if action == "scan":
        rows: dict[str, dict] = {}
        out = text(nm("--fields", "IN-USE,SIGNAL,SECURITY,FREQ,SSID", "device", "wifi", "list", "--rescan", "yes", timeout=30))
        for line in out.splitlines():
            used, signal, security, freq, ssid = (line.split(":", 4) + [""] * 5)[:5]
            if ssid and (ssid not in rows or int(signal or 0) > rows[ssid]["signal"]):
                rows[ssid] = {"ssid": ssid[:32], "signal": int(signal or 0), "security": security if security != "--" else "",
                              "band": "5 GHz" if freq[:1] == "5" else "6 GHz" if freq[:1] in "67" else "2.4 GHz", "joined": used == "*"}
        return {"networks": sorted(rows.values(), key=lambda r: -r["signal"])[:60]}
    if action in ("on", "off"):
        nm("radio", "wifi", action)
        return {}
    ssid = m.get("ssid")
    if not isinstance(ssid, str) or not 1 <= len(ssid.encode()) <= 32 or not ssid.isprintable():
        raise Refused("That is not a network name.")
    if action == "forget":
        nm("connection", "delete", "id", ssid)
        return {}
    if action != "join":
        raise Refused("Unknown action.")
    password = m.get("password") or ""
    if not isinstance(password, str) or (password and not 8 <= len(password) <= 63) or not password.isprintable():
        raise Refused("A Wi-Fi password has 8 to 63 characters.")
    if not password and ssid in wifi({"action": "status"})["saved"]:
        p = nm("connection", "up", "id", ssid, timeout=45)
    else:
        # A profile written here, so the password is never on a command line.
        quoted = ssid.encode()
        profile = ["[connection]", f"id={ssid}", f"uuid={uuid.uuid4()}", "type=wifi", "[wifi]", "mode=infrastructure",
                   "ssid=" + ";".join(str(b) for b in quoted) + ";"]
        if password:
            profile += ["[wifi-security]", "key-mgmt=wpa-psk", "psk=" + password.replace("\\", "\\\\")]
        profile += ["[ipv4]", "method=auto", "[ipv6]", "method=auto", ""]
        nm("connection", "delete", "id", ssid)
        path = Path("/etc/NetworkManager/system-connections") / f"ddt-{uuid.uuid4().hex[:12]}.nmconnection"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write("\n".join(profile))
        nm("connection", "load", str(path))
        p = nm("connection", "up", "id", ssid, timeout=45)
        if p.returncode:
            nm("connection", "delete", "id", ssid)
    if p.returncode:
        raise Refused(f"Could not join {ssid}. Check the password, and that the network is in range.")
    return {}


def set_time(m: dict) -> dict:
    zone = m.get("zone")
    if not isinstance(zone, str) or not ZONE.match(zone) or not (Path("/usr/share/zoneinfo") / zone).is_file():
        raise Refused("That is not a time zone.")
    if run("timedatectl", "set-timezone", zone).returncode:
        raise Refused("The time zone could not be changed.")
    return {}


# USB sticks ------------------------------------------------------------------------
# Mounted by the helper, read only except while a file is written, so a stick can be
# pulled as soon as the copy is done. A disk the system itself runs from is left alone.

def mounts() -> list[tuple[str, str]]:
    """(target, disk) of every mount that is on a block device."""
    out = []
    for line in text(run("findmnt", "-rn", "-o", "TARGET,MAJ:MIN")).splitlines():
        target, _, number = line.rpartition(" ")
        node = Path("/sys/dev/block") / number
        if node.exists():
            real = node.resolve()
            out.append((target.replace("\\x20", " "), (real.parent if (real / "partition").exists() else real).name))
    return out


def sticks() -> list[dict]:
    have = mounts()
    for target, _ in have:   # a stick pulled out leaves its mount behind
        if target.startswith(str(MEDIA) + "/") and not (Path("/sys/class/block") / Path(target).name).exists():
            run("umount", "-l", target)
    system = {disk for target, disk in have if not target.startswith(str(MEDIA) + "/")}
    found = []
    for disk in sorted(glob.glob("/sys/block/sd*")):
        name = os.path.basename(disk)
        if "/usb" not in os.path.realpath(disk) or name in system:
            continue
        for part in sorted(os.path.basename(p) for p in glob.glob(f"{disk}/{name}[0-9]*")) or [name]:
            info = dict(line.split("=", 1) for line in text(run("blkid", "-o", "export", f"/dev/{part}")).splitlines() if "=" in line)
            kind = STICK_FS.get(info.get("TYPE", ""))
            if not kind:
                continue
            at = MEDIA / part
            if not any(t == str(at) for t, _ in have):
                at.mkdir(parents=True, exist_ok=True)
                if run("mount", "-t", kind, "-o", f"ro,{SAFE}", f"/dev/{part}", str(at)).returncode:
                    continue
            room = shutil.disk_usage(at)
            found.append({"id": part, "label": (info.get("LABEL") or "USB stick")[:40], "free": room.free, "size": room.total})
    return found


def usb(m: dict) -> dict:
    action = m.get("action", "list")
    with usb_lock:
        found = sticks()
        if action == "list":
            return {"sticks": found}
        ident = m.get("stick")
        if not isinstance(ident, str) or not STICK.match(ident) or ident not in {s["id"] for s in found}:
            raise Refused("That stick is not plugged in any more.")
        at = MEDIA / ident
        if action == "eject":
            run("sync", timeout=60)
            run("umount", str(at))
            disk = re.sub(r"[0-9]+$", "", ident)
            (Path("/sys/block") / disk / "device/delete").write_text("1")
            return {}
        if action != "copy":
            raise Refused("Unknown action.")
        names = m.get("files")
        if not isinstance(names, list) or not 1 <= len(names) <= 200 or not all(isinstance(n, str) and FILE.match(n) for n in names):
            raise Refused("Choose the files to copy.")
        if run("mount", "-o", f"remount,rw,{SAFE}", str(at)).returncode:
            raise Refused("The stick cannot be written to. It may be locked or damaged.")
        try:
            folder = at / "DDT"
            folder.mkdir(exist_ok=True)
            for n in names:
                src = FILES / n
                if src.is_symlink() or not src.is_file():
                    continue
                with open(src, "rb") as a, open(folder / n, "wb") as b:
                    shutil.copyfileobj(a, b, 1 << 20)
                    b.flush()
                    os.fsync(b.fileno())
        except OSError as err:
            raise Refused("The stick is full." if err.errno == 28 else "The copy did not finish. Try another stick.") from None
        finally:
            run("sync", timeout=120)
            run("mount", "-o", f"remount,ro,{SAFE}", str(at), timeout=60)
        return {"folder": "DDT"}


DO = {"start": start, "stop": stop, "restart": restart, "log": log, "brightness": brightness, "screen": screen,
      "screenshot": screenshot, "power": power, "kiosk": kiosk, "wifi": wifi, "time": set_time, "usb": usb}


def answer(raw: bytes) -> dict:
    try:
        m = json.loads(raw)
        job = DO.get(m.get("do")) if isinstance(m, dict) else None
        if job is None:
            raise Refused("Unknown command.")
        return {"ok": True, **job(m)}
    except Refused as err:
        return {"ok": False, "says": str(err)}
    except subprocess.TimeoutExpired:
        return {"ok": False, "says": "That took too long."}
    except Exception as err:  # noqa: BLE001  the helper outlives a bad request
        print(f"{type(err).__name__}: {err}", file=sys.stderr, flush=True)
        return {"ok": False, "says": "The device could not do that. The launcher's log says why."}


def serve_one(conn: socket.socket, allowed: set[int]) -> None:
    with conn:
        conn.settimeout(10)
        _, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid not in allowed:
            return
        raw = b""
        try:
            while not raw.endswith(b"\n") and len(raw) < 65_536:
                part = conn.recv(8192)
                if not part:
                    break
                raw += part
            conn.settimeout(150)
            conn.sendall(json.dumps(answer(raw)).encode() + b"\n")
        except OSError:
            pass


def main() -> None:
    who = pwd.getpwnam(APP_USER)
    path = Path(SOCKET)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o177)
    server.bind(SOCKET)
    os.umask(old)
    os.chown(SOCKET, who.pw_uid, who.pw_gid)
    server.listen(16)
    while True:
        conn, _ = server.accept()
        threading.Thread(target=serve_one, args=(conn, {who.pw_uid, 0}), daemon=True).start()
        time.sleep(0)


if __name__ == "__main__":
    main()
