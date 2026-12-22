"""What the device itself knows about its network ports: the link, the address and the lease.

Reads only. The kernel answers most of it (/sys/class/net, /proc/net and three
ioctls) with no program run; ethtool and NetworkManager are asked during a
check, and every one of them may be missing.
"""

from __future__ import annotations

import asyncio
import fcntl
import ipaddress
import json
import os
import re
import shutil
import socket
import struct
import time
from pathlib import Path

SYS = Path("/sys/class/net")
PROC = Path("/proc")
IFACE = re.compile(r"^[A-Za-z0-9_.-]{1,15}$")
SIOCGIFADDR, SIOCGIFNETMASK = 0x8915, 0x891B
ERRORS = {"rx_crc_errors": "damaged frames", "rx_frame_errors": "misaligned frames", "rx_errors": "receive errors",
          "tx_errors": "send errors", "collisions": "collisions", "tx_carrier_errors": "carrier losses"}
MODE = re.compile(r"^(\d+)base[^/]*/(Half|Full)$")


async def run(argv: list[str], timeout: float = 5.0, limit: int = 262144) -> str | None:
    """A program's output, or None when it is missing, fails or is too slow."""
    path = shutil.which(argv[0], path="/usr/sbin:/usr/bin:/sbin:/bin:/usr/local/bin")
    if not path:
        return None
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            path, *argv[1:], stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, env={"LC_ALL": "C", "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"})
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        return out[:limit].decode("utf-8", "replace") if proc.returncode == 0 else None
    except (OSError, asyncio.TimeoutError):
        if proc and proc.returncode is None:
            proc.kill()
            await proc.wait()
        return None


def _read(path: Path, default: str = "") -> str:
    try:
        return path.read_text().strip()
    except (OSError, UnicodeDecodeError):       # speed and carrier refuse to be read while a port is down
        return default


def _int(path: Path) -> int | None:
    try:
        return int(_read(path))
    except ValueError:
        return None


def interfaces() -> list[dict]:
    """The real network ports: not bridges, containers or tunnels."""
    out = []
    try:
        names = sorted(os.listdir(SYS))
    except OSError:
        return []
    for name in names:
        base = SYS / name
        if not IFACE.match(name) or not (base / "device").exists() or _read(base / "type") != "1":
            continue
        wifi = (base / "wireless").exists() or (base / "phy80211").exists()
        out.append({"name": name, "wifi": wifi, "up": _read(base / "carrier") == "1", "mac": _read(base / "address")})
    return sorted(out, key=lambda i: (i["wifi"], i["name"]))


def pick(chosen: str, found: list[dict]) -> str:
    """The port to test: the one chosen, else the first Ethernet port with a cable, else the first there is."""
    names = [i["name"] for i in found]
    if chosen in names:
        return chosen
    wired = [i for i in found if not i["wifi"]]
    return next((i["name"] for i in wired if i["up"]), None) or next((i["name"] for i in wired), None) or \
        next((i["name"] for i in found if i["up"]), "") or (names[0] if names else "")


def boot_id() -> str:
    return _read(PROC / "sys/kernel/random/boot_id")


def counters(name: str) -> dict:
    base = SYS / name / "statistics"
    return {k: _int(base / k) or 0 for k in (*ERRORS, "rx_packets", "tx_packets", "rx_bytes", "tx_bytes", "multicast",
                                             "rx_dropped")}


def link(name: str) -> dict:
    """The port as it is now, from the kernel alone."""
    base = SYS / name
    speed = _int(base / "speed")
    return {"iface": name, "present": base.exists(), "up": _read(base / "carrier") == "1",
            "mac": _read(base / "address"), "speed": speed if speed and speed > 0 else None,
            "duplex": _read(base / "duplex").replace("unknown", ""), "mtu": _int(base / "mtu"),
            "changes": _int(base / "carrier_changes") or 0,
            "wifi": (base / "wireless").exists() or (base / "phy80211").exists()}


def _ioctl(name: str, code: int) -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            got = fcntl.ioctl(s.fileno(), code, struct.pack("256s", name.encode()[:15]))
        except OSError:
            return ""
    return socket.inet_ntoa(got[20:24])


def address(name: str) -> dict:
    """The port's IPv4 address, network and gateway, and its IPv6 addresses, without running anything."""
    ip, mask = _ioctl(name, SIOCGIFADDR), _ioctl(name, SIOCGIFNETMASK)
    subnet = str(ipaddress.ip_network(f"{ip}/{mask}", strict=False)) if ip and mask else ""
    return {"ip": ip, "mask": mask, "subnet": subnet, "gateway": gateway(name), "ip6": addresses6(name),
            "gateway6": gateway6(name)}


def gateway(name: str) -> str:
    best = None
    for line in _read(PROC / "net/route").splitlines()[1:]:
        f = line.split()
        if len(f) > 7 and f[0] == name and f[1] == "00000000" and int(f[3], 16) & 2:
            if best is None or int(f[6]) < best[0]:
                best = (int(f[6]), socket.inet_ntoa(struct.pack("=I", int(f[2], 16))))
    return best[1] if best else ""


def addresses6(name: str) -> list[str]:
    out = []
    for line in _read(PROC / "net/if_inet6").splitlines():
        f = line.split()
        if len(f) == 6 and f[5] == name:
            out.append(str(ipaddress.IPv6Address(bytes.fromhex(f[0]))))
    return sorted(out, key=lambda a: a.startswith("fe80"))[:8]


def gateway6(name: str) -> str:
    for line in _read(PROC / "net/ipv6_route").splitlines():
        f = line.split()
        if len(f) == 10 and f[9] == name and f[0] == "0" * 32 and f[1] == "00" and f[4] != "0" * 32:
            return str(ipaddress.IPv6Address(bytes.fromhex(f[4])))
    return ""


def neighbours(name: str) -> dict[str, str]:
    """The kernel's own table: address to MAC, for those that answered."""
    out = {}
    for line in _read(PROC / "net/arp").splitlines()[1:]:
        f = line.split()
        if len(f) == 6 and f[5] == name and int(f[2], 16) & 2 and f[3] != "00:00:00:00:00:00":
            out[f[0]] = f[3].lower()
    return out


def resolvers() -> list[str]:
    """The DNS servers in use. A loopback stub hides the real ones, which systemd-resolved lists beside it."""
    for path in (Path("/etc/resolv.conf"), Path("/run/systemd/resolve/resolv.conf")):
        found = []
        for line in _read(path).splitlines():
            m = re.match(r"^\s*nameserver\s+(\S+)", line)
            if m:
                try:
                    a = ipaddress.ip_address(m.group(1).split("%")[0])
                except ValueError:
                    continue
                if not a.is_loopback and str(a) not in found:
                    found.append(str(a))
        if found:
            return found[:4]
    return []


# Asked during a check -------------------------------------------------------------------


async def modes(name: str) -> dict:
    """What each end of the cable offers, from ethtool. Empty when it cannot say."""
    out = await run(["ethtool", "--json", name])
    try:
        got = json.loads(out or "")[0]
    except (ValueError, IndexError, KeyError, TypeError):
        return {}

    def tidy(key: str) -> list[str]:
        found = got.get(key)
        return [m for m in found if isinstance(m, str) and MODE.match(m)] if isinstance(found, list) else []
    return {"ours": tidy("advertised-link-modes"), "theirs": tidy("link-partner-advertised-link-modes"),
            "auto": got.get("auto-negotiation") is True,
            "their_auto": got.get("link-partner-advertised-auto-negotiation") is True}


def best_mode(modes_: list[str]) -> tuple[int, str] | None:
    """The fastest of a list such as 1000baseT/Full: (1000, "full")."""
    found = [(int(m.group(1)), m.group(2) == "Full") for m in map(MODE.match, modes_) if m]
    if not found:
        return None
    speed, full = max(found)
    return speed, "full" if full else "half"


async def lease(name: str) -> dict:
    """How the port got its address: {method: dhcp|static|"", server, seconds, left, domain, dns, ntp}."""
    out = {"method": "", "server": "", "seconds": None, "left": None, "domain": "", "dns": [], "ntp": []}
    text = await run(["nmcli", "-t", "-f", "GENERAL.STATE,IP4,DHCP4", "device", "show", name])
    options: dict[str, str] = {}
    for line in (text or "").splitlines():
        key, _, value = line.partition(":")
        if key.startswith("DHCP4.OPTION"):
            k, _, v = value.partition(" = ")
            options[k.strip()] = v.strip()[:200]
        elif key.startswith("IP4.DNS"):
            out["dns"].append(value.strip()[:60])
    if options:
        out.update(method="dhcp", server=options.get("dhcp_server_identifier", ""),
                   domain=options.get("domain_name", ""), ntp=options.get("ntp_servers", "").split()[:4])
        try:
            out["seconds"] = int(options.get("dhcp_lease_time", ""))
            out["left"] = max(0, int(int(options.get("expiry", "")) - time.time()))
        except ValueError:
            pass
        return out
    try:
        for entry in json.loads(await run(["ip", "-j", "-4", "addr", "show", "dev", name]) or "[]"):
            for a in entry.get("addr_info", []):
                if a.get("scope") == "global":
                    out["method"] = "dhcp" if a.get("dynamic") else "static"
                    if a.get("dynamic") and isinstance(a.get("valid_life_time"), int):
                        out["left"] = a["valid_life_time"]
    except (ValueError, AttributeError):
        pass
    return out


def keep_capabilities() -> None:
    """Keep CAP_NET_RAW in this process and out of every program it runs."""
    import ctypes
    try:
        ctypes.CDLL(None).prctl(47, 4, 0, 0, 0)      # PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL
    except (OSError, AttributeError):
        pass
