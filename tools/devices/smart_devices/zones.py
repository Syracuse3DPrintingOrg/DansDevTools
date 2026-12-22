"""A time zone's name turned into what each kind of device wants to hear.

Shelly takes the name. Tasmota takes the rules, which the system's own time zone files end with as a POSIX line
("EST5EDT,M3.2.0,M11.1.0"). WLED takes a number from its own short list.
"""

from __future__ import annotations

import re
from pathlib import Path

HOME = Path("/usr/share/zoneinfo")
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_+-]{1,30}(?:/[A-Za-z0-9_+-]{1,30}){0,2}")
# WLED's table (wled00/ntp.cpp), by the name of a place in each.
WLED = {"UTC": 0, "Europe/London": 1, "Europe/Dublin": 1, "Europe/Lisbon": 1, "Europe/Berlin": 2, "Europe/Paris": 2, "Europe/Madrid": 2, "Europe/Rome": 2, "Europe/Vienna": 2,
        "Europe/Amsterdam": 2, "Europe/Brussels": 2, "Europe/Zurich": 2, "Europe/Prague": 2, "Europe/Warsaw": 2, "Europe/Budapest": 2, "Europe/Copenhagen": 2, "Europe/Oslo": 2,
        "Europe/Stockholm": 2, "Europe/Helsinki": 3, "Europe/Athens": 3, "Europe/Sofia": 3, "Europe/Bucharest": 3, "Europe/Kyiv": 3, "Europe/Riga": 3, "Europe/Tallinn": 3,
        "Europe/Vilnius": 3, "America/New_York": 4, "America/Detroit": 4, "America/Toronto": 4, "America/Chicago": 5, "America/Winnipeg": 5, "America/Denver": 6, "America/Edmonton": 6,
        "America/Phoenix": 7, "America/Los_Angeles": 8, "America/Vancouver": 8, "Asia/Shanghai": 9, "Asia/Singapore": 9, "Asia/Hong_Kong": 9, "Asia/Tokyo": 10, "Australia/Sydney": 11,
        "Australia/Melbourne": 11, "Australia/Hobart": 11, "Pacific/Auckland": 12, "Asia/Kolkata": 14, "America/Regina": 15, "Australia/Darwin": 16, "Australia/Adelaide": 17,
        "Pacific/Honolulu": 18, "Asia/Novosibirsk": 19, "America/Anchorage": 20, "America/Mexico_City": 21, "Asia/Karachi": 22, "America/Sao_Paulo": 23, "Australia/Perth": 24}


def known(name: str) -> bool:
    return bool(isinstance(name, str) and NAME.fullmatch(name) and (HOME / name).is_file())


def names() -> list[str]:
    """Every place, without the old spellings."""
    out = []
    for line in _read("tzdata.zi").splitlines():
        if line.startswith("Z "):
            out.append(line.split()[1])
    if not out:
        out = [line.split("\t")[2] for line in _read("zone1970.tab").splitlines() if line.count("\t") >= 2 and not line.startswith("#")]
    keep = [n for n in out if "/" in n and not n.startswith("Etc/")]
    return sorted({*keep, *(n for n in WLED if known(n))})


def _read(name: str) -> str:
    try:
        return (HOME / name).read_text()
    except (OSError, UnicodeDecodeError):
        return ""


def here() -> str:
    """This device's own time zone."""
    try:
        got = str(Path("/etc/localtime").resolve()).partition("zoneinfo/")[2]
    except OSError:
        return ""
    return got if known(got) else ""


def posix(name: str) -> str:
    """The rule line at the end of a time zone file."""
    if not known(name):
        return ""
    try:
        return (HOME / name).read_bytes().rstrip(b"\n").rsplit(b"\n", 1)[-1].decode("ascii")
    except (OSError, UnicodeDecodeError):
        return ""


LINE = re.compile(r"(?:[A-Za-z]{3,}|<[^>]+>)([+-]?\d{1,2})(?::(\d{2}))?(?:(?:[A-Za-z]{3,}|<[^>]+>)(?:([+-]?\d{1,2})(?::(\d{2}))?)?,"
                  r"M(\d+)\.(\d)\.(\d)(?:/(-?\d+))?,M(\d+)\.(\d)\.(\d)(?:/(-?\d+))?)?")


def tasmota(rule: str) -> list[str]:
    """The commands for a POSIX rule, or nothing when Tasmota cannot say it (a change at a time before midnight)."""
    m = LINE.fullmatch(rule)
    if not m:
        return []
    hours, minutes, dst_h, dst_m, *rest = m.groups()

    def east(h: str, mi: str | None) -> int:    # POSIX counts west as more
        n = abs(int(h)) * 60 + int(mi or 0)
        return n if h.startswith("-") else -n
    std = east(hours, minutes)
    if rest[0] is None:
        return [f"Timezone {'-' if std < 0 else '+'}{abs(std) // 60:02d}:{abs(std) % 60:02d}"]
    dst = east(dst_h, dst_m) if dst_h else std + 60
    start, end = [int(x) if x is not None else 2 for x in rest[:4]], [int(x) if x is not None else 2 for x in rest[4:]]
    if not 0 <= start[3] <= 23 or not 0 <= end[3] <= 23:
        return []
    south = int(start[0] > end[0])
    say = lambda r, off: f"{south},{0 if r[1] == 5 else r[1]},{r[0]},{r[2] + 1},{r[3]},{off}"    # noqa: E731
    return [f"TimeStd {say(end, std)}", f"TimeDst {say(start, dst)}", "Timezone 99"]
