"""The check: down the chain from the cable to the internet, one step after another, each shown as it is known.

Every probe is bound to the port under test, so a device that also has Wi-Fi
does not pass a dead cable. `verdicts.py` says what the numbers mean.
"""

from __future__ import annotations

import asyncio
import logging
import random
import secrets
import socket
import struct
import time

from . import dns, fetch, icmp, oui, system, verdicts

log = logging.getLogger("network")
OUTSIDE = ("1.1.1.1", "8.8.8.8")
PUBLIC_DNS = "1.1.1.1"
OUTSIDE6 = "2606:4700:4700::1111"
# A name whose address never changes, to catch a server that answers with something else.
FIXED_NAME, FIXED = "one.one.one.one", {"1.1.1.1", "1.0.0.1"}
PORTAL = ("connectivitycheck.gstatic.com", "/generate_204")
PORTAL2 = ("nmcheck.gnome.org", "/check_network_status.txt")
NTP_NAME = "pool.ntp.org"
NTP_EPOCH = 2208988800
ADDRESS_WAIT, COUNT_FOR = 15.0, 1.2     # seconds for DHCP after a plug-in, and to count what is sent to everybody


async def tcp_time(address: str, port: int, device: str, timeout: float = 3.0) -> float | None:
    """Milliseconds for a connection to open, or None."""
    s = socket.socket(socket.AF_INET6 if ":" in address else socket.AF_INET, socket.SOCK_STREAM)
    s.setblocking(False)
    try:
        if device:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, device.encode())
        t0 = time.perf_counter()
        await asyncio.wait_for(asyncio.get_running_loop().sock_connect(s, (address, port)), timeout)
        return round((time.perf_counter() - t0) * 1000, 1)
    except (OSError, asyncio.TimeoutError):
        return None
    finally:
        s.close()


async def ntp(address: str, device: str, timeout: float = 2.0, port: int = 123) -> float | None:
    """How far this device's clock is ahead of a time server's, in seconds."""
    s = dns.udp_socket(device=device)
    loop = asyncio.get_running_loop()
    try:
        s.connect((address, port))
        t1 = time.time()
        stamp = struct.pack("!II", int(t1) + NTP_EPOCH & 0xFFFFFFFF, int(t1 % 1 * 2**32))
        await loop.sock_sendall(s, b"\x23" + b"\0" * 39 + stamp)
        data = await asyncio.wait_for(loop.sock_recv(s, 128), timeout)
        t4 = time.time()
    except (OSError, asyncio.TimeoutError):
        return None
    finally:
        s.close()
    if len(data) < 48 or data[0] & 7 != 4 or not 1 <= data[1] <= 15 or data[24:32] != stamp:
        return None
    whole = struct.unpack("!IIII", data[32:48])
    t2, t3 = whole[0] - NTP_EPOCH + whole[1] / 2**32, whole[2] - NTP_EPOCH + whole[3] / 2**32
    return -((t2 - t1) + (t3 - t4)) / 2


async def ask_dns(server: str, device: str) -> dict:
    """One server: how long it takes, and whether it makes answers up."""
    out = {"server": server, "ms": None, "error": "", "lies": ""}
    try:
        got = await dns.ask(server, FIXED_NAME, 1, device=device)
    except dns.DnsError as err:
        out["error"] = str(err)
        return out
    found = set(dns.values(got, 1))
    out["ms"] = got["ms"]
    if got["code"] in (2, 5):
        out["error"] = dns.CODES[got["code"]]
    elif not found:
        out["lies"] = "it says a well-known name does not exist"
    elif not found & FIXED:
        out["lies"] = "it gives another address for a well-known name"
    else:
        try:
            made_up = await dns.ask(server, f"no-such-name-{secrets.token_hex(5)}.example.com", 1, device=device)
            if dns.values(made_up, 1):
                out["lies"] = "it gives an address for a name that does not exist"
        except dns.DnsError:
            pass
    return out


async def portal(servers: list[str], device: str) -> dict:
    """Asks for a page known to be empty. Anything else in its place is a sign-in page."""
    failed = 0
    for name, path in (PORTAL, PORTAL2):
        address = ""
        for server in servers[:2]:
            try:
                found = dns.values(await dns.ask(server, name, 1, device=device), 1)
            except dns.DnsError:
                continue
            if found:
                address = found[0]
                break
        if not address or address.startswith("127.") or address == "0.0.0.0":  # noqa: S104
            failed += 1
            continue
        try:
            r = await fetch.get(address, 80, path, name=name, timeout=5, limit=4096)
        except fetch.FetchError:
            failed += 1
            continue
        if r.status == 204 or r.status == 200 and r.body.startswith(b"NetworkManager is online"):
            return {"state": "open", "url": "", "date": r.headers.get("date", "")}
        to = r.headers.get("location", "")
        if not to.startswith(("http://", "https://")):
            to = f"http://{name}/"                    # any plain page is turned into the sign-in page
        elif len(to) > 200:                           # too long for a code to scan: its front page leads there too
            to = "/".join(to.split("/")[:3])[:200] + "/"
        return {"state": "portal", "url": to, "date": ""}
    return {"state": "blocked" if failed else "unknown", "url": "", "date": ""}


def http_offset(date: str) -> float | None:
    """This clock against a web server's Date header, good to a second."""
    from email.utils import parsedate_to_datetime
    try:
        return time.time() - parsedate_to_datetime(date).timestamp()
    except (ValueError, TypeError):
        return None


class Checker:
    """Runs one check at a time. `now` is what the page shows, step by step."""

    def __init__(self, ear, store, watcher) -> None:
        self.ear, self.store, self.watcher = ear, store, watcher
        self.now: dict | None = None
        self.task: asyncio.Task | None = None

    def busy(self) -> bool:
        return bool(self.task and not self.task.done())

    def start(self, why: str = "button") -> None:
        if not self.busy():
            self.now = {"running": True, "t": time.time(), "why": why, "tone": "", "says": "", "do": "", "step": "",
                        "steps": [], "at": "link", "figures": {}, "changes": [], "iface": self.watcher.iface}
            self.task = asyncio.get_running_loop().create_task(self._guarded())

    def stop(self) -> None:
        if self.busy():
            self.task.cancel()
            self.now = None

    async def _guarded(self) -> None:
        try:
            await asyncio.wait_for(self._run(), 90)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 (the page must hear that it ended)
            log.exception("a check stopped early")
            self.now.update(running=False, tone="warn", says="The check stopped before the end.", do="Run it again.", took=0)

    def _step(self, s: dict, then: str) -> bool:
        self.now["steps"].append(s)
        self.now["at"] = then
        return s["state"] != "bad"

    async def _run(self) -> None:
        r, fig, dev = self.now, self.now["figures"], self.watcher.iface
        t0 = time.monotonic()

        # The cable and the link
        link = system.link(dev) if dev else {"present": False}
        before = system.counters(dev) if dev else {}
        c0 = time.monotonic()
        modes = await system.modes(dev) if link.get("up") and not link.get("wifi") else {}
        errors, since = self.watcher.errors()
        crowd = None
        if link.get("up"):
            await asyncio.sleep(max(0.0, COUNT_FOR - (time.monotonic() - c0)))
            crowd = (system.counters(dev)["multicast"] - before["multicast"]) / (time.monotonic() - c0)
        fig.update(speed=link.get("speed"), duplex=link.get("duplex"))
        if not self._step(verdicts.judge_link(link, modes, errors, since, crowd), "address") and not link.get("up"):
            return self._finish(t0, "there is no link")

        # The address: a cable just plugged in may have to wait for one
        a0 = time.monotonic()
        while not system.address(dev)["ip"] and time.monotonic() - a0 < ADDRESS_WAIT:
            await asyncio.sleep(0.5)
        waited = time.monotonic() - a0
        addr = system.address(dev)
        self.watcher.look()
        lease, servers, conflict = await asyncio.gather(
            system.lease(dev), self.ear.dhcp_servers(), self.ear.who_has("0.0.0.0", addr["ip"], 1.2) if self.ear.ok and addr["ip"] else _none())  # noqa: S104
        self._step(verdicts.judge_address(addr, lease, conflict, servers, waited), "gateway")
        fig.update(address=addr["ip"], subnet=addr["subnet"], gateway=addr["gateway"])
        if not addr["ip"] or addr["ip"].startswith("169.254."):
            return self._finish(t0, "there is no IPv4 address")

        # The router
        if addr["gateway"]:
            ping, macs = await asyncio.gather(icmp.ping(addr["gateway"], 10, 0.12, 1.0, dev),
                                              self.ear.who_has(addr["ip"], addr["gateway"]) if self.ear.ok else _none())
            if macs is None:
                known = system.neighbours(dev).get(addr["gateway"])
                macs = [known] if known else None
            self._step(verdicts.judge_gateway(addr["gateway"], ping, macs, oui.maker(macs[0]) if macs else ""), "dns")
            fig["gateway_ms"] = ping["avg"]
        else:
            self._step(verdicts.skipped("gateway", "Not checked: there is no router set."), "dns")

        # Names
        names = system.resolvers()
        found = list(await asyncio.gather(*(ask_dns(s, dev if ":" not in s else "") for s in names)))
        outside = await ask_dns(PUBLIC_DNS, dev) if not found or all(s["error"] for s in found) else None
        dns_ok = any(not s["error"] and not s["lies"] for s in found)
        self._step(verdicts.judge_dns(found, outside), "internet")
        fig["dns_ms"] = min((s["ms"] for s in found if s["ms"] is not None and not s["error"]), default=None)

        # The internet
        usable = [s["server"] for s in found if not s["error"]] or ([PUBLIC_DNS] if outside and not outside["error"] else [])
        v6 = [a for a in addr["ip6"] if not a.startswith(("fe80", "fc", "fd"))]
        tcp1, tcp2, ping, door, six = await asyncio.gather(
            tcp_time(OUTSIDE[0], 443, dev), tcp_time(OUTSIDE[1], 443, dev), icmp.ping(OUTSIDE[0], 10, 0.12, 1.5, dev),
            portal(usable, dev), tcp_time(OUTSIDE6, 443, dev) if v6 else _none())
        inet = verdicts.judge_internet({OUTSIDE[0]: tcp1, OUTSIDE[1]: tcp2}, ping, door, (six is not None) if v6 else None, dns_ok)
        self._step(inet, "time")
        fig["internet_ms"] = ping["avg"] if ping["avg"] is not None else min((t for t in (tcp1, tcp2) if t is not None), default=None)
        if door["state"] == "portal":
            r["portal"] = door["url"]

        # The time
        if inet["state"] == "bad" and not lease.get("ntp"):
            self._step(verdicts.skipped("time", "Not checked: there is no internet."), "")
        else:
            self._step(await self._time(lease.get("ntp", []), usable, dev, http_offset(door.get("date", ""))), "")
        self._finish(t0)

    async def _time(self, given: list[str], servers: list[str], dev: str, fallback: float | None) -> dict:
        tries = [(a, a) for a in given[:1]]
        for server in servers[:1]:
            try:
                found = dns.values(await dns.ask(server, f"{random.randrange(4)}.{NTP_NAME}", 1, device=dev), 1)
                tries += [(NTP_NAME, a) for a in found[:2]]
            except dns.DnsError:
                pass
        for name, address in tries:
            offset = await ntp(address, dev)
            if offset is not None:
                return verdicts.judge_time(name, offset, fallback)
        return verdicts.judge_time(tries[0][0] if tries else NTP_NAME, None, fallback)

    def _finish(self, t0: float, because: str = "") -> None:
        r = self.now
        done = {s["id"] for s in r["steps"]}
        for ident, _title in verdicts.STEPS:
            if ident not in done:
                r["steps"].append(verdicts.skipped(ident, f"Not checked: {because}."))
        port = next(iter(self.ear.current()), None)
        if port:
            r["figures"]["switch_port"] = f"{port['port_label'] or port['port']} on {port['name'] or port['chassis']}"
        r.update(verdicts.overall(r["steps"]), at="", took=round(time.monotonic() - t0, 1))
        network = self.watcher.network
        stored = {k: v for k, v in r.items() if k not in ("running", "at")}
        ident = self.store.add_check(network, stored)
        before = self.store.check_before(network, ident) if network else None
        r["changes"] = verdicts.compare(before, stored) if before else []
        r.update(id=ident, running=False)


async def _none():
    return None
