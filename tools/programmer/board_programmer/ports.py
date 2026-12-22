"""Who is using a board, asked twice, and marking a board as this tool's while it works on it.

benchkit.ports reads the kernel's list of locks, which the tools here put on a port they open. The root
helper sees every program that has the board open, locked or not. A board is free only when both say so.
It fails closed: a board nobody can vouch for is not touched.
"""

from __future__ import annotations

import errno
import fcntl
import json
import os
import re
import socket
import threading
import time
from pathlib import Path

from benchkit import ports as locks
from benchkit.gate import etc_dir

from . import helper

SOCKET = Path(os.environ.get("PROGRAMMER_HELPER", helper.SOCKET))
UNIT = re.compile(r"^ddt-([a-z][a-z0-9-]{1,40}?)(?:-[a-z]+)?\.service$")


class HelperError(RuntimeError):
    """Said to the person as it is."""


def ask(m: dict, timeout: float = 5.0) -> dict:
    """One question to the root helper."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect(str(SOCKET))
            s.sendall(json.dumps(m).encode() + b"\n")
            raw = b""
            while not raw.endswith(b"\n") and len(raw) < 4_000_000:
                part = s.recv(65536)
                if not part:
                    break
                raw += part
        got = json.loads(raw)
    except (OSError, ValueError):
        raise HelperError("The part of this tool that checks which boards are in use is not running. Restart the tool: hold its tile on the home screen.") from None
    if not got.get("ok"):
        raise HelperError(str(got.get("says") or "The device could not do that.")[:300])
    return got


def title(unit: str, name: str) -> tuple[str, str]:
    """(a tool's name or '', what to call whoever has the port)."""
    m = UNIT.match(unit)
    for tool in ([unit[4:-8]] if unit.startswith("ddt-") and unit.endswith(".service") else []) + ([m.group(1)] if m else []):
        try:
            record = json.loads((etc_dir() / f"{tool}.json").read_text()[:32_000])
            return tool, str(record.get("title") or tool)[:60]
        except (OSError, ValueError, AttributeError):
            continue
    if unit.startswith("docker-"):
        return "", "a container"
    return "", f"the program {name}" if name else "another program"


def named(by: str) -> str:
    """The tool with this title, or ''. The lock list gives only the title, and a page wants to open the tool."""
    for path in sorted(etc_dir().glob("*.json")):
        try:
            if str(json.loads(path.read_text()[:32_000]).get("title")) == by:
                return path.stem
        except (OSError, ValueError, AttributeError):
            continue
    return ""


def installed() -> list[dict]:
    """The tools on this device, by title."""
    out = []
    for path in etc_dir().glob("*.json"):
        try:
            record = json.loads(path.read_text()[:32_000])
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and record.get("tool") == path.stem and path.stem != "programmer" and not record.get("home"):
            out.append({"name": path.stem, "title": str(record.get("title") or path.stem)[:60]})
    return sorted(out, key=lambda t: t["title"].lower())


class Keeper:
    """The lock that shows other tools this one has a port, held through a job and not only while a program runs.

    esptool takes the same lock itself, so it is let go of just before esptool opens the port and taken back
    right after. avrdude takes none and stm32flash another kind, so for those it is held all the way through.
    Two locks by one process on one port still exclude each other: let go before opening the port here.
    """

    def __init__(self) -> None:
        self.fd, self.path = -1, ""

    def hold(self, path: str) -> None:
        """Take the lock, or raise OSError naming who has it."""
        if self.fd >= 0 and path == self.path:
            return
        self.release()
        locks.require_free(path)
        fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            raise OSError(errno.EBUSY, f"port in use by {locks.holder(path) or 'another program'}") from None
        self.fd, self.path = fd, path

    def again(self) -> None:
        """Take it back after a program let go, when the port is still there."""
        path = self.path
        try:
            if self.fd < 0 and path:
                self.hold(path)
        except OSError:
            self.path = path   # gone while the board restarts: the next step looks again who has it

    def pause(self) -> None:
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def release(self) -> None:
        self.pause()
        self.path = ""


class Watch:
    """What is open now. look() is None when it cannot be known."""

    def __init__(self, source=None, every: float = 3.0, proc: Path = Path("/proc")) -> None:
        self.source, self.every, self.proc = source or self.system, every, proc
        self.lock = threading.Lock()
        self.at, self.got, self.why = 0.0, None, ""

    @staticmethod
    def system() -> dict:
        try:
            return ask({"do": "holders"})
        except HelperError as err:
            # Without the helper (run by hand, as root or on a desk) look directly, and only believe a full view.
            found, blind = helper.look()
            if blind:
                raise err
            return {"holders": found, "mounted": []}

    def look(self, fresh: bool = False) -> dict | None:
        with self.lock:
            if fresh or time.monotonic() - self.at > self.every:
                try:
                    self.got, self.why = self.source(), ""
                except (HelperError, OSError) as err:
                    self.got, self.why = None, str(err)
                self.at = time.monotonic()
            return self.got

    def of(self, nodes: list[str], paths: list[str], fresh: bool = False) -> dict:
        """{state: free | used | unknown, by, tool} for a board, by its device numbers and its ports. Its own work does not count."""
        got = self.look(fresh)
        me, ours = os.getpid(), False
        for h in (got or {}).get("holders", []):
            if h["node"] not in nodes:
                continue
            if h["pid"] == me or me in h.get("parents", []):
                ours = True
                continue
            tool, by = h["title"] if "title" in h else title(h.get("unit", ""), h.get("name", ""))
            return {"state": "used", "by": by, "tool": tool}
        # A flasher this tool started has the lock under its own number; the helper has just said it is ours.
        who = "" if ours else next((w for w in (locks.holder(p, self.proc) for p in paths) if w), "")
        if who:
            return {"state": "used", "by": who, "tool": named(who)}
        if got is None:
            return {"state": "unknown", "by": "", "tool": ""}
        if any(n in got.get("mounted", []) for n in nodes):
            return {"state": "used", "by": "the device's Files", "tool": ""}
        return {"state": "free", "by": "", "tool": ""}
