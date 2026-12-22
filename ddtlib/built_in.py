"""The boards that are built into a tester, which nothing may write over by accident.

A tester often has boards of its own inside the case, a radio receiver on an
ESP32 for one, on the same USB as the boards people plug in to flash. This is
the list of the former: /etc/ddt/built-in.json on the device. Whatever writes
firmware asks it right before it writes: the Board Programmer, the console's
Flash over USB, `ddt flash-usb`, and any tool that has a flasher of its own.

A board is known by its own serial number or MAC address. One without either (a
plain CH340 adapter), or one that shows up as something else than it was (an
ESP32-S3 whose firmware brings its own USB), is known by the socket it is in,
since what is built in does not move.

An entry may name the tool the board is for. That tool may still write to it.

Standard library only. The tools import it as benchkit.builtin, and flight.py
runs this same file on a device over SSH.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

FILE = "built-in.json"
MOST = 40
ID = re.compile(r"^[0-9a-f]{8}$")
TTY = re.compile(r"^tty(?:ACM|USB)[0-9]{1,3}$")
PORT = re.compile(r"^/dev/(?:serial/by-id/[A-Za-z0-9._:+-]{1,200}|tty(?:ACM|USB)[0-9]{1,3})$")
SOCKET = re.compile(r"^[0-9]{1,3}-[0-9]{1,2}(?:\.[0-9]{1,2}){0,6}$")
USB = re.compile(r"^[0-9a-f]{4}:[0-9a-f]{4}$")
TOOL = re.compile(r"^(?:[a-z][a-z0-9-]{1,40})?$")


class BuiltInError(Exception):
    """Said to the person as it is."""


def etc_dir() -> Path:
    return Path(os.environ.get("DDT_ETC", "/etc/ddt"))


def text(value, most: int) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in str(value or "")).split())[:most]


def plain(serial: str) -> str:
    """A serial number to compare: a MAC reads the same with and without its colons."""
    return re.sub(r"[^0-9A-Z]", "", serial.upper())


def tells(serial: str) -> bool:
    """Whether a serial number says which board it is. Many adapters all carry 0001 or 123456."""
    s = plain(serial).lstrip("0")
    return len(s) > 4 and len(set(s)) > 2 and s not in ("123456", "12345678", "123456789", "123456789ABCDEF")


def clean(e: dict) -> dict | None:
    """An entry with what belongs in it, or None."""
    if not isinstance(e, dict) or not ID.match(str(e.get("id"))) or not USB.match(str(e.get("usb"))):
        return None
    socket, tool = str(e.get("socket") or ""), str(e.get("tool") or "")
    if (socket and not SOCKET.match(socket)) or not TOOL.match(tool):
        return None
    out = {"id": e["id"], "name": text(e.get("name"), 60) or "Built-in board", "usb": e["usb"], "serial": text(e.get("serial"), 80),
           "mac": text(e.get("mac"), 17), "socket": socket, "tool": tool, "title": text(e.get("title"), 60) or tool,
           "by": text(e.get("by"), 80), "added": text(e.get("added"), 20)}
    return out if tells(out["serial"]) or tells(out["mac"]) or socket else None


def entries(etc: Path | None = None) -> list[dict]:
    """The list. No file is an empty one; a file that cannot be read stops every write, because it may name this very board."""
    path = (etc or etc_dir()) / FILE
    try:
        raw = path.read_text()
    except FileNotFoundError:
        return []
    except OSError:
        raise BuiltInError("The list of built-in boards cannot be read, so nothing was written.") from None
    try:
        got = [clean(e) for e in json.loads(raw)["boards"]]
    except (ValueError, KeyError, TypeError):
        got = [None]
    if None in got:
        raise BuiltInError(f"The list of built-in boards ({path}) is damaged, so nothing was written. Mark them again, or remove the file.")
    return got


def match(e: dict, b: dict) -> str:
    """How an entry is this board: "board" for the board itself, "socket" for what is in its place, or ""."""
    mine, theirs = [plain(x) for x in (e["serial"], e["mac"]) if tells(x)], [plain(x) for x in (b.get("serial", ""), b.get("mac", "")) if tells(x)]
    if set(mine) & set(theirs):
        return "board"
    if e["socket"] and e["socket"] == b.get("socket"):
        # Another board of the same make, with a number of its own, is another board.
        if e["usb"] == b.get("usb") and tells(e["serial"]) and tells(b.get("serial", "")):
            return ""
        return "socket"
    return ""


def find(b: dict, listed: list[dict] | None = None, etc: Path | None = None) -> dict | None:
    """The entry for a board ({usb, serial, socket, mac}) with "how" added, or None."""
    found = None
    for e in entries(etc) if listed is None else listed:
        how = match(e, b)
        if how == "board":
            return {**e, "how": how}
        if how and not found:
            found = {**e, "how": how}
    return found


def refusal(e: dict | None, tool: str = "") -> str:
    """Why this board is not written, or "" when it may be: it is not built in, or it is the asking tool's own."""
    if not e or (tool and e["tool"] == tool):
        return ""
    what = f"{e['name']} is built into this tester" if e["how"] == "board" else f"This is in the socket of {e['name']}, which is built into this tester"
    return what + (f" for {e['title']}" if e["tool"] else "") + ". To write to it, take its Built In mark off first."


# What is on a port -------------------------------------------------------------------

def _read(path: Path) -> str:
    try:
        return text(path.read_text(errors="replace"), 80)
    except OSError:
        return ""


def on_port(port: str, root: Path = Path("/")) -> dict:
    """The USB device behind a serial port: {usb, serial, socket, product}. Read from /sys, so the port is not opened."""
    if not PORT.match(port):
        raise BuiltInError("That is not a serial port.")
    tty = os.path.basename(os.path.realpath(root / port.lstrip("/")))
    if TTY.match(tty):
        node = (root / "sys/class/tty" / tty / "device").resolve()
        for at in (node, *node.parents):
            if (at / "idVendor").exists():
                return {"port": port, "tty": f"/dev/{tty}", "usb": f"{_read(at / 'idVendor')}:{_read(at / 'idProduct')}".lower(),
                        "serial": _read(at / "serial"), "socket": at.name if SOCKET.match(at.name) else "",
                        "product": _read(at / "product")}
    raise BuiltInError(f"Nothing is plugged in at {port}.")


def on_ports(root: Path = Path("/")) -> list[dict]:
    out = []
    for at in sorted((root / "sys/class/tty").glob("tty[AU][CS][MB]*")):
        try:
            out.append(on_port(f"/dev/{at.name}", root))
        except BuiltInError:
            continue
    return out


# Changing the list (as root) -----------------------------------------------------------

def save(listed: list[dict], etc: Path | None = None) -> None:
    folder = etc or etc_dir()
    folder.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".built-in-")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump({"boards": listed}, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)   # every tool reads it
        os.replace(tmp, folder / FILE)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def add(b: dict, name: str, tool: str = "", title: str = "", by: str = "", etc: Path | None = None) -> dict:
    """Mark a board. Marking one again changes its name and whose it is."""
    listed = entries(etc)
    old = find(b, listed)
    e = clean({"id": old["id"] if old else os.urandom(4).hex(), "name": name or b.get("product"), "usb": b.get("usb"), "serial": b.get("serial"),
               "mac": b.get("mac") or (old or {}).get("mac"), "socket": b.get("socket"), "tool": tool, "title": title, "by": by,
               "added": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    if not e:
        raise BuiltInError("This board cannot be told apart from another, so it cannot be marked.")
    if not old and len(listed) >= MOST:
        raise BuiltInError(f"At most {MOST} boards can be marked.")
    save([x for x in listed if x["id"] != e["id"]] + [e], etc)
    return e


def remove(ident: str, etc: Path | None = None) -> dict:
    listed = entries(etc)
    gone = next((x for x in listed if x["id"] == ident), None)
    if not gone:
        raise BuiltInError("That board is not marked as built in.")
    save([x for x in listed if x["id"] != ident], etc)
    return gone


def title_of(tool: str, etc: Path | None = None) -> str:
    try:
        return text(json.loads(((etc or etc_dir()) / f"{tool}.json").read_text()).get("title"), 60) or tool
    except (OSError, ValueError, AttributeError):
        return tool


def main(argv: list[str]) -> int:
    """What flight.py runs on a device: show | check PORT [TOOL] | add PORT NAME TOOL BY | remove ID"""
    try:
        do = argv[0] if argv else ""
        if do == "show":
            try:
                listed = entries()
            except BuiltInError as err:
                print("builtin_error=" + text(err, 200))
                return 0
            for e in listed:
                print("builtin=" + json.dumps(e))
            for b in on_ports():
                e = find(b, listed)
                print("board=" + json.dumps({**b, "built_in": e["id"] if e else ""}))
        elif do == "check":
            says = refusal(find(on_port(argv[1])), argv[2] if len(argv) > 2 else "")
            if says:
                raise BuiltInError(says)
        elif do == "add":
            _, port, name, tool, by = argv
            if not TOOL.match(tool):
                raise BuiltInError("That is not a tool's name.")
            e = add(on_port(port), name, tool, title_of(tool) if tool else "", by)
            print(f"{e['name']} is marked as built in" + (f", for {e['title']}" if e["tool"] else ""))
        elif do == "remove":
            print(f"{remove(argv[1])['name']} is no longer marked as built in")
        else:
            raise BuiltInError("Unknown command.")
    except BuiltInError as err:
        print(err)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
