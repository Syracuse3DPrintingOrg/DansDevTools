"""What the device is and how it is doing, read from /proc and /sys, and the way to its root helper."""

from __future__ import annotations

import asyncio
import json
import os
import platform
import re
import shutil
import socket
import time
from pathlib import Path

from .helper import SOCKET

SYS = Path(os.environ.get("LAUNCHER_SYS_DIR", "/"))
PAGE = os.sysconf("SC_PAGE_SIZE")
VIRTUAL = re.compile(r"^(lo|docker|br-|veth|virbr|tun|tap)")


class HelperError(RuntimeError):
    """A sentence for the person."""


async def ask(command: dict, timeout: float = 150) -> dict:
    """One command to the root helper."""
    path = os.environ.get("LAUNCHER_HELPER", SOCKET)
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_unix_connection(path, limit=64 * 1024 * 1024), 3)
    except (OSError, asyncio.TimeoutError):
        raise HelperError("The device's helper is not running. Restart the device, or install the launcher again.") from None
    try:
        writer.write(json.dumps(command).encode() + b"\n")
        await writer.drain()
        answer = json.loads(await asyncio.wait_for(reader.readline(), timeout))
    except (OSError, ValueError, asyncio.TimeoutError):
        raise HelperError("The device did not answer. Try again.") from None
    finally:
        writer.close()
    if not answer.pop("ok", False):
        raise HelperError(str(answer.get("says") or "The device could not do that."))
    return answer


def _read(path: str, default: str = "") -> str:
    try:
        return (SYS / path.lstrip("/")).read_text().replace("\0", "").strip()
    except (OSError, UnicodeDecodeError):
        return default


def _int(path: str) -> int | None:
    try:
        return int(_read(path))
    except ValueError:
        return None


def address() -> str:
    """The device's address on its network (the one its default route uses), or ''."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # no packet is sent: this only picks the route
            return s.getsockname()[0]
    except OSError:
        return ""


def links() -> list[dict]:
    """The device's own network ports, wired first."""
    out = []
    root = SYS / "sys/class/net"
    for p in sorted(root.iterdir()) if root.is_dir() else []:
        if VIRTUAL.match(p.name):
            continue
        base = f"/sys/class/net/{p.name}"
        wifi = (p / "wireless").exists() or (p / "phy80211").exists()
        up = _read(f"{base}/carrier") == "1"
        out.append({"name": p.name, "kind": "wifi" if wifi else "wired", "up": up, "mac": _read(f"{base}/address"),
                    "speed": _int(f"{base}/speed") if up and not wifi else None})
    return sorted(out, key=lambda x: (x["kind"] != "wired", x["name"]))


class Meter:
    """CPU use between two looks."""

    def __init__(self) -> None:
        self.last: tuple[int, int] | None = None
        self.use = 0.0

    def look(self) -> float:
        head = _read("/proc/stat").splitlines()[:1]
        parts = [int(x) for x in head[0].split()[1:]] if head else []
        if len(parts) >= 5:
            busy, total = sum(parts) - parts[3] - parts[4], sum(parts)
            if self.last and total > self.last[1]:
                self.use = 100 * (busy - self.last[0]) / (total - self.last[1])
            self.last = (busy, total)
        return self.use


def vitals(meter: Meter) -> dict:
    mem = {k: int(v.split()[0]) for k, _, v in (line.partition(":") for line in _read("/proc/meminfo").splitlines()) if v.split()}
    disk = shutil.disk_usage("/")
    temp = _int("/sys/class/thermal/thermal_zone0/temp")
    light = next(iter(sorted((SYS / "sys/class/backlight").glob("*"))), None) if (SYS / "sys/class/backlight").is_dir() else None
    level = None
    if light is not None:
        now, most = _int(f"/sys/class/backlight/{light.name}/brightness"), _int(f"/sys/class/backlight/{light.name}/max_brightness")
        level = round(100 * now / most) if now is not None and most else None
    # The Pi's own supply watch: 1 while the 5 V input is under about 4.6 V.
    low = any(_read(f"/sys/class/hwmon/{h.name}/in0_lcrit_alarm") == "1" for h in (SYS / "sys/class/hwmon").glob("*")
              if _read(f"/sys/class/hwmon/{h.name}/name") == "rpi_volt")
    try:
        uptime = float(_read("/proc/uptime").split()[0])
    except (IndexError, ValueError):
        uptime = None
    return {"cpu": round(meter.look(), 1), "load": _read("/proc/loadavg").split(" ")[0], "temp": temp / 1000 if temp else None,
            "memory": {"total": mem.get("MemTotal", 0) * 1024, "free": mem.get("MemAvailable", 0) * 1024},
            "disk": {"total": disk.total, "free": disk.free}, "uptime": uptime, "brightness": level, "low_power": low}


def about() -> dict:
    release = dict(line.split("=", 1) for line in _read("/etc/os-release").splitlines() if "=" in line)
    zone = ""
    try:
        zone = os.path.realpath(SYS / "etc/localtime").split("zoneinfo/", 1)[1]
    except (OSError, IndexError):
        pass
    return {"name": socket.gethostname()[:63], "model": _read("/proc/device-tree/model") or platform.machine(),
            "system": release.get("PRETTY_NAME", "").strip('"'), "kernel": platform.release(), "zone": zone, "now": time.time()}


# What the tools use ------------------------------------------------------------------

def usage(units: dict[str, list[str]]) -> dict[str, dict]:
    """Memory of each tool's services, from their control groups: {tool: {memory}}."""
    out = {}
    for tool, names in units.items():
        total = 0
        for unit in names:
            group = f"/sys/fs/cgroup/system.slice/{unit}"
            got = _int(f"{group}/memory.current")
            if got is None:
                # Raspberry Pi OS leaves the memory counter off: add up the processes instead.
                for pid in _read(f"{group}/cgroup.procs").split()[:200]:
                    size = _read(f"/proc/{pid}/statm").split()
                    total += int(size[1]) * PAGE - int(size[2]) * PAGE // 2 if len(size) > 2 else 0
                continue
            if got:
                # Files the kernel keeps in memory in case are not the tool's need.
                stat = dict(line.split() for line in _read(f"/sys/fs/cgroup/system.slice/{unit}/memory.stat").splitlines() if len(line.split()) == 2)
                total += max(0, got - int(stat.get("inactive_file", 0)))
        if total:
            out[tool] = {"memory": total}
    return out


def zones() -> list[str]:
    try:
        rows = (SYS / "usr/share/zoneinfo/tzdata.zi").exists() and (SYS / "usr/share/zoneinfo/zone1970.tab").read_text().splitlines()
    except OSError:
        rows = []
    return sorted({"UTC", *(line.split("\t")[2] for line in rows or [] if line and not line.startswith("#") and line.count("\t") >= 2)})
