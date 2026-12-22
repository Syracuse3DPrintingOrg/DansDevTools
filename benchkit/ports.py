"""Who has a serial port, asked without opening it.

Opening a port to see whether it is free is not harmless: it raises DTR and RTS,
which restarts many boards, and a second reader takes bytes from the first.
Tools here open serial ports with exclusive=True, which is a lock on the device
node, and the kernel lists its locks in /proc/locks for everyone to read. From
there the process leads to its unit, and the unit to the tool's title.

A program that opens a port without a lock is not seen here (avrdude is one).
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

LOCK = re.compile(r"^\d+: (?:FLOCK|POSIX|OFDLCK)\s+\S+\s+WRITE (\d+) ([0-9a-f]+):([0-9a-f]+):(\d+) ", re.M)
UNIT = re.compile(r"/ddt-([a-z0-9][a-z0-9-]{0,40})\.service\b")


def _title(pid: int, proc: Path, etc: Path) -> str:
    try:
        unit = UNIT.search((proc / str(pid) / "cgroup").read_text())
    except OSError:
        unit = None
    if not unit:
        return "another program"
    try:
        title = json.loads((etc / f"{unit[1]}.json").read_text()).get("title")
    except (OSError, ValueError, AttributeError):
        title = None
    return str(title or unit[1])[:60]


def holder(path: str | Path, proc: Path = Path("/proc"), etc: Path | None = None) -> str:
    """The title of the tool that has this port open, "another program", or "" when it is free or this process has it."""
    try:
        node = os.stat(path)
        locks = (proc / "locks").read_text()
    except OSError:
        return ""
    for pid, major, minor, inode in LOCK.findall(locks):
        if int(inode) == node.st_ino and os.makedev(int(major, 16), int(minor, 16)) == node.st_dev and int(pid) != os.getpid():
            return _title(int(pid), proc, etc or Path(os.environ.get("DDT_ETC", "/etc/ddt")))
    return ""


def require_free(path: str | Path) -> None:
    """Raise "port in use by NAME" when another tool has the port, before anything opens it."""
    who = holder(path)
    if who:
        raise OSError(f"port in use by {who}")
