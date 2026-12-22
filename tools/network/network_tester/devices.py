"""What is on this network: sweeps, the list they add up to, and what each device says about itself.

A sweep asks every address of the attached network once or twice (ARP), asks
the groups (mDNS, UPnP, WS-Discovery), and looks at each device it does not
know yet: a short list of ports, its front page, and its maker's own open
address. While somebody looks at the page, a quiet refresh repeats only the
first step each minute. Nothing beyond the attached network is asked unless a
person types it.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
import time

from . import discover, dns, icmp, identify, oui, system
from .store import KEEP_DEVICES, Store
from .wire import wake_packet

log = logging.getLogger("network")
MOST = 1024                 # addresses in one sweep
REFRESH, WATCH, WANTED = 60.0, 300.0, 90.0
ASK_AGAIN = 600.0           # the groups (mDNS, UPnP) in a quiet refresh: small devices miss a question now and then
KNOWN_FOR = 6 * 3600.0      # a device's ports and pages are looked at again after this
STAYS = 180.0               # and while no sweep has run yet, those last seen together count as here
FIRST_PORTS = (80, 443, 22, 445, 8080, 9100, 554, 62078, 5201)


class BadRange(ValueError):
    pass


def parse_range(text: str) -> tuple[str, list[str]]:
    """A typed range as its name and addresses: a network, a first and last address, or one address."""
    text = text.replace(" ", "").replace("to", "-")
    if len(text) > 60:
        raise BadRange("Type a range such as 192.0.2.0/24 or 192.0.2.10-192.0.2.50.")
    try:
        if "-" in text:
            a, b = text.split("-", 1)
            first = ipaddress.IPv4Address(a)
            last = ipaddress.IPv4Address(b if "." in b else a.rsplit(".", 1)[0] + "." + b)
            if last < first:
                raise BadRange("The last address comes before the first.")
            count = int(last) - int(first) + 1
            ends, name = (first, last), f"{first}-{last}"
        else:
            net = ipaddress.IPv4Network(text, strict=False)
            count, ends, name = net.num_addresses, (net[0], net[-1]), str(net) if net.prefixlen < 32 else str(net[0])
    except BadRange:
        raise
    except ValueError:
        raise BadRange("Type a range such as 192.0.2.0/24 or 192.0.2.10-192.0.2.50.") from None
    for a in ends:
        if a.is_global or a.is_multicast or a.is_loopback or a.is_unspecified or a.is_link_local or int(a) >= 0xF0000000:
            raise BadRange("Only private addresses can be swept, such as those starting 192.168 or 10.")
    if count > MOST:
        raise BadRange(f"That is {count:,} addresses. The most in one sweep is {MOST:,}, which is a /22.")
    if "-" not in text and count > 2:
        return name, [str(ends[0] + i) for i in range(1, count - 1)]
    return name, [str(ends[0] + i) for i in range(count)]


def targets_of(subnet: str, own: str) -> tuple[list[str], str]:
    """The addresses to ask on the attached network, and a line when they are not all of them."""
    net = ipaddress.IPv4Network(subnet)
    if net.num_addresses <= MOST:
        return [str(a) for a in net.hosts() if str(a) != own], ""
    near = ipaddress.IPv4Network(f"{own}/24", strict=False)
    return [str(a) for a in near.hosts() if str(a) != own], \
        f"This network has room for {net.num_addresses - 2:,} devices. The sweep asks the 254 addresses around this device's own."


class Table:
    """The devices of one network, or of a range somebody typed."""

    def __init__(self, store: Store, ident: str, subnet: str, own: str = "", own_mac: str = "", gateway: str = "") -> None:
        self.store, self.id, self.subnet = store, ident, subnet
        self.own, self.own_mac, self.gateway = own, own_mac, gateway
        self.rows = store.devices(ident)
        self.by_ip = {d["ip"]: k for k, d in self.rows.items()}
        self.rev = 1
        self.dirty: set[str] = set()
        self.first_time = store.never_swept(ident)      # until a sweep has ended, nothing is new
        self.misses: dict[str, int] = {}         # sweeps in a row that a device did not answer
        self.newest = max((d["last"] for d in self.rows.values()), default=0.0)
        self.last_sweep = self.last_asked = 0.0
        self.limited = ""

    def saw(self, ip: str, mac: str, now: float | None = None) -> str | None:
        """An address answered. Returns the key of a device never seen on this network before."""
        now = now or time.time()
        key = mac or f"ip:{ip}"
        d = self.rows.get(key)
        fresh = d is None
        if fresh:
            if len(self.rows) >= KEEP_DEVICES:
                return None
            d = self.rows[key] = {"network": self.id, "key": key, "ip": ip, "mac": mac, "first": now, "last": now,
                                  "looked": 0.0, "name": "", "note": "", "new": not self.first_time and mac != self.own_mac,
                                  "facts": {}}
        ips = d["facts"].setdefault("ips", [])
        if ip not in ips:
            ips.append(ip)
            del ips[:-16]
        if fresh or d["ip"] != ip and (now - d["last"] > 30 or d["ip"] not in ips):
            d["ip"] = ip
            self.rev += 1
            self.dirty.add(key)
        elif now - d["last"] > STAYS or self.misses.get(key):
            self.rev += 1
            self.dirty.add(key)
        self.misses[key] = 0
        d["last"] = now
        self.by_ip[ip] = key
        return key if fresh else None

    def learn(self, key: str, **facts) -> None:
        d = self.rows.get(key)
        if d is None:
            return
        changed = {k: v for k, v in facts.items() if d["facts"].get(k) != v}
        if changed:
            d["facts"].update(changed)
            self.rev += 1
            self.dirty.add(key)

    def save(self) -> None:
        for key in self.dirty:
            if key in self.rows:
                self.store.save_device(self.rows[key])
        self.dirty.clear()

    # As the page shows it ---------------------------------------------------------------------

    def facts(self, d: dict) -> dict:
        return {**d["facts"], "mac": d["mac"], "maker": oui.maker(d["mac"]), "private": bool(d["mac"]) and oui.is_private(d["mac"]),
                "gateway": bool(self.gateway) and self.gateway in d["facts"].get("ips", [d["ip"]])}

    def is_here(self, d: dict) -> bool:
        """One missed sweep is a nap, two are an absence. Before the first sweep, as it was when the tool last looked."""
        if self.last_sweep:
            return self.misses.get(d["key"], 0) < 2
        return max(self.newest, d["last"]) - d["last"] < STAYS

    def count(self) -> None:
        """After a sweep: who answered it."""
        for key, d in self.rows.items():
            missed = d["last"] < self.last_sweep - 1
            self.misses[key] = (self.misses.get(key, 0) + 1 if d["last"] > self.newest - STAYS or self.misses.get(key) else 2) if missed else 0
        self.rev += 1

    def row(self, d: dict) -> dict:
        facts = self.facts(d)
        if d["mac"] and d["mac"] == self.own_mac or d["ip"] == self.own:
            g = {"kind": "tester", "what": "This tester", "make": "", "model": "", "sure": 2, "why": ["It is the device in your hand."]}
            auto = "This Tester"
        else:
            g = identify.guess(facts)
            auto = identify.best_name(facts, g["kind"])
        what = g["what"]
        if g["kind"] == "unknown":
            what = f"Something by {g['make']}" if g["make"] else "Hides its maker" if facts["private"] else what
        return {"key": d["key"], "ip": d["ip"], "mac": d["mac"], "maker": facts["maker"], "private": facts["private"],
                "title": d["name"] or auto or (what if g["kind"] != "unknown" and g["sure"] or g["make"] else d["ip"]), "auto": auto, "name": d["name"],
                "note": d["note"], "what": what, "kind": g["kind"], "model": g["model"], "sure": g["sure"], "why": g["why"],
                "here": self.is_here(d), "new": d["new"], "first": d["first"],
                "last": d["last"], "own": d["ip"] == self.own, "gateway": facts["gateway"], "shared": self.shared(d)}

    def shared(self, d: dict) -> str:
        """The other MAC address that answers for this one's address, if one did in the last sweep."""
        other = self.rows.get(self.by_ip.get(d["ip"], ""), d)
        if other is d:
            other = next((o for o in self.rows.values() if o is not d and o["ip"] == d["ip"]), d)
        return other["mac"] if other is not d and other["ip"] == d["ip"] and abs(other["last"] - d["last"]) < 30 else ""

    def listing(self) -> list[dict]:
        rows = [self.row(d) for d in self.rows.values()]
        return sorted(rows, key=lambda r: tuple(int(p) for p in r["ip"].split(".")) if r["ip"].count(".") == 3 else (999,))

    def detail(self, key: str) -> dict | None:
        d = self.rows.get(key)
        if d is None:
            return None
        f, out = d["facts"], self.row(d)
        api, web = f.get("api") or {}, f.get("web") or {}
        ports = [{"port": p, "what": identify.PORTS.get(p, ("Open port", ""))[0],
                  "url": page_url(d["ip"], p)} for p in f.get("ports", [])]
        out.update(ports=ports, looked=d["looked"], ips=f.get("ips", []), version=api.get("version", ""), live=api.get("live", []),
                   page=next((p["url"] for p in ports if p["port"] == web.get("port")), "") or next((p["url"] for p in ports if p["url"]), ""),
                   page_title=web.get("title", ""),
                   names=[list(n) for n in dict.fromkeys(filter(lambda n: n[1], (
                       ("Name on the Network", f.get("dns", "")), ("Own Name", f.get("host", "")),
                       ("Windows Name", (f.get("netbios") or {}).get("name", "")), ("Workgroup", (f.get("netbios") or {}).get("group", "")),
                       ("UPnP Name", (f.get("upnp") or {}).get("name", "")), ("Web Page", web.get("title", "")),
                       ("Web Server", web.get("server", "")))))],
                   services=sorted({s["type"].split(".")[0].lstrip("_") for s in f.get("services", [])}))
        return out


def page_url(ip: str, port: int) -> str:
    scheme = identify.PORTS.get(port, ("", ""))[1]
    if not scheme:
        return ""
    return f"{scheme}://{ip}" + ("" if port == (443 if scheme == "https" else 80) else f":{port}") + "/"


class Devices:
    def __init__(self, store: Store, ear) -> None:
        self.store, self.ear = store, ear
        self.here: Table | None = None
        self.other: Table | None = None
        self.net: dict = {}                      # {iface, ip, mac, subnet, gateway}
        self.task: asyncio.Task | None = None
        self.progress = {"running": False, "quiet": False, "phase": "", "done": 0, "of": 0, "scope": "here"}
        self.wanted = 0.0

    # Which network this is ----------------------------------------------------------------------

    def attach(self, ident: str, net: dict) -> None:
        """The cable is in a network. Another one than before gets its own list."""
        self.net = net
        if self.here and self.here.id == ident:
            self.here.own, self.here.gateway = net["ip"], net["gateway"]
            return
        self.stop()
        if self.here:
            self.here.save()
        self.here = Table(self.store, ident, net["subnet"], net["ip"], net["mac"], net["gateway"])
        self.here.saw(net["ip"], net["mac"])

    def detach(self) -> None:
        self.stop()
        if self.here:
            self.here.save()
        self.here, self.net = None, {}

    def arp(self, ip: str, mac: str) -> None:
        """Heard on the wire, asked for or not."""
        t = self.here
        if not t or not t.subnet:
            return
        try:
            if ipaddress.ip_address(ip) not in ipaddress.ip_network(t.subnet):
                return
        except ValueError:
            return
        t.saw(ip, mac)

    def table(self, scope: str) -> Table | None:
        return self.other if scope == "range" else self.here

    # Sweeping -------------------------------------------------------------------------------------

    def busy(self) -> bool:
        return bool(self.task and not self.task.done())

    def stop(self) -> None:
        if self.busy():
            self.task.cancel()
        self.progress = {**self.progress, "running": False}

    def sweep(self, typed: str = "", quiet: bool = False) -> None:
        """Starts one. A typed range gets a list of its own."""
        if typed:
            name, targets = parse_range(typed)
            if not self.net:
                raise BadRange("There is no network to sweep from. Plug a cable in first.")
            targets = [t for t in targets if t != self.net["ip"]]
            self.stop()
            self.store.network(f"range {name}", name, "")
            table = Table(self.store, f"range {name}", name)
            self.other = table
            coro = self._sweep_range(table, targets)
        else:
            if not self.here:
                raise BadRange("There is no network to sweep. Plug a cable in first.")
            if self.busy():
                if quiet or not self.progress["quiet"]:
                    return
                self.stop()
            table, coro = self.here, self._sweep_here(self.here, quiet)
        self.progress = {"running": True, "quiet": quiet, "phase": "Asking every address", "done": 0, "of": 0,
                         "scope": "range" if typed else "here"}
        self.task = asyncio.get_running_loop().create_task(self._guarded(coro, table))

    async def _guarded(self, coro, table: Table) -> None:
        mine = asyncio.current_task()
        try:
            await coro
            table.first_time = False
            self.store.swept(table.id)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 (one odd answer must not end sweeping for good)
            log.exception("a sweep stopped early")
        finally:
            table.save()
            if self.task is mine:
                self.progress = {**self.progress, "running": False}

    def _phase(self, text: str, of: int = 0) -> None:
        self.progress.update(phase=text, done=0, of=of)

    async def _present(self, t: Table) -> None:
        targets, t.limited = targets_of(t.subnet, t.own)
        started = time.time()
        if self.ear.ok:
            for _ in range(2):
                await self.ear.sweep(t.own, targets)
                await asyncio.sleep(0.5)
            for _ in range(3):                    # those known from before are asked by name, as it were
                quiet = {d["ip"]: d["mac"] for d in t.rows.values() if d["mac"] and d["last"] < started and d["ip"] != t.own}
                if not quiet:
                    break
                await self.ear.sweep(t.own, list(quiet), macs=quiet)
                await asyncio.sleep(0.5)
        else:
            for part in (targets[i:i + 200] for i in range(0, len(targets), 200)):     # the kernel's table is small
                await discover.nudge(t.own, part)
                await asyncio.sleep(1.2)
                for ip, mac in system.neighbours(self.net["iface"]).items():
                    self.arp(ip, mac)
        t.saw(t.own, t.own_mac)
        for n in self.ear.current():
            if n["address"] in t.by_ip and {"Switch", "Router"} & set(n["does"]):
                t.learn(t.by_ip[n["address"]], lldp={"name": n["name"], "about": n["about"][:80], "does": n["does"]})
        t.last_sweep = started
        t.count()

    async def _sweep_here(self, t: Table, quiet: bool) -> None:
        known = set(t.rows)
        asking = None if quiet and time.time() - t.last_asked < ASK_AGAIN else asyncio.gather(
            discover.mdns(t.own, t.subnet, t.gateway), discover.ssdp(t.own), discover.wsd(t.own))
        try:
            await self._present(t)
            now = time.time()
            due = [k for k, d in t.rows.items() if d["last"] >= t.last_sweep - 5 and d["key"] != t.own_mac
                   and (not d["looked"] or not quiet or now - d["looked"] > KNOWN_FOR)]
            if not asking and due and set(t.rows) - known:
                asking = asyncio.gather(discover.mdns(t.own, t.subnet, t.gateway), discover.ssdp(t.own), discover.wsd(t.own))
            if asking:
                self._phase("Asking devices to introduce themselves")
            mdns, upnp, wsd = await asking if asking else ({}, {}, {})
        finally:
            if asking and not asking.done():
                asking.cancel()
        if mdns:
            t.last_asked = time.time()
        for ip, said in mdns.items():
            key = t.by_ip.get(ip)
            if key and (said["services"] or said["host"]):
                old = {(s["type"], s["name"]): s for s in t.rows[key]["facts"].get("services", [])}
                old.update({(s["type"], s["name"]): s for s in said["services"]})
                t.learn(key, host=said["host"] or t.rows[key]["facts"].get("host", ""),
                        services=sorted(old.values(), key=lambda s: (s["type"], s["name"]))[-40:])
        for ip, said in wsd.items():
            if ip in t.by_ip:
                t.learn(t.by_ip[ip], wsd=said)
        # A device first told apart by its introduction is worth asking for its version.
        due += [k for ip in mdns if (k := t.by_ip.get(ip)) and k not in due and not t.rows[k]["facts"].get("api")
                and any(s["type"] in identify.TELLING for s in t.rows[k]["facts"].get("services", []))]
        if due:
            await self._names(t, due)
            await self._look_at(t, due, upnp)

    async def _names(self, t: Table, keys: list[str]) -> None:
        ips = {t.rows[k]["ip"]: k for k in keys if k in t.rows}
        slots = asyncio.Semaphore(16)
        servers = system.resolvers()[:1]

        async def reverse(ip: str, key: str) -> None:
            if not servers:
                return
            async with slots:
                try:
                    got = await dns.ask(servers[0], dns.reverse_name(ip), 12, 1.2, self.net.get("iface", ""), tries=1)
                except dns.DnsError:
                    return
            names = dns.values(got, 12)
            if names:
                t.learn(key, dns=str(names[0]).rstrip(".")[:120])
        windows, *_ = await asyncio.gather(discover.netbios(self.net["ip"], list(ips)), *(reverse(i, k) for i, k in ips.items()))
        for ip, said in windows.items():
            t.learn(ips[ip], netbios=said)

    async def _look_at(self, t: Table, keys: list[str], upnp: dict) -> None:
        self._phase("Looking at each device", len(keys))
        slots, few = asyncio.Semaphore(64), asyncio.Semaphore(8)

        async def one(key: str) -> None:
            async with few:
                if key in t.rows:
                    await self._look(t, key, slots, upnp.get(t.rows[key]["ip"]))
            self.progress["done"] += 1
        await asyncio.gather(*(one(k) for k in keys))

    async def _look(self, t: Table, key: str, slots: asyncio.Semaphore, upnp: dict | None = None) -> None:
        d = t.rows[key]
        ip = d["ip"]
        # A small device that is busy answers nothing for a while. What it said before still stands then.
        ports = await identify.open_ports(ip, slots) or d["facts"].get("ports", [])
        t.learn(key, ports=ports)
        web = await identify.web_page(ip, ports)
        if web or not ports:
            t.learn(key, web=web or d["facts"].get("web", {}))
        if upnp:
            t.learn(key, upnp=await identify.upnp_page(ip, upnp))
        api = await identify.ask_maker(ip, t.facts(d))
        if api:
            t.learn(key, api=api)
        d["looked"] = time.time()
        t.dirty.add(key)
        t.rev += 1

    async def look(self, scope: str, key: str) -> None:
        """One device again, because somebody asked."""
        t = self.table(scope)
        if t and key in t.rows:
            if t is self.here and self.ear.ok:
                await self.ear.sweep(t.own, [t.rows[key]["ip"]])
            await self._look(t, key, asyncio.Semaphore(16))
            t.save()

    async def _sweep_range(self, t: Table, targets: list[str]) -> None:
        """A range beyond this network's router: no ARP there, so ping, and a few ports for those that ignore ping."""
        self._phase("Asking every address", len(targets))
        slots, few = asyncio.Semaphore(64), asyncio.Semaphore(24)
        t.last_sweep = time.time()

        async def one(ip: str) -> None:
            async with few:
                back = await icmp.ping(ip, 2, 0.15, 1.0)
                if back["lost"] == back["sent"] and not await identify.open_ports(ip, slots, FIRST_PORTS, 1.0):
                    self.progress["done"] += 1
                    return
            t.saw(ip, "")
            self.progress["done"] += 1
        await asyncio.gather(*(one(ip) for ip in targets))
        t.count()
        keys = [k for k, d in t.rows.items() if d["last"] >= t.last_sweep - 5]
        self._phase("Asking for names")
        await self._names(t, keys)
        await self._look_at(t, keys, {})

    async def find_port(self, port: int) -> list[dict]:
        """The devices here with one port open: the way to other iperf3 servers."""
        t = self.here
        if not t:
            return []
        slots = asyncio.Semaphore(64)
        rows = [r for r in t.listing() if r["here"] and not r["own"]]
        got = await asyncio.gather(*(identify.open_ports(r["ip"], slots, (port,)) for r in rows))
        return [{"ip": r["ip"], "title": r["title"]} for r, p in zip(rows, got) if p]

    # Kept fresh -------------------------------------------------------------------------------------

    def tick(self, watch: bool) -> None:
        t = self.here
        if not t or self.busy():
            return
        now = time.time()
        looked_at = time.monotonic() - self.wanted < WANTED and self.wanted
        if looked_at and not t.last_sweep:
            self.sweep(quiet=not t.first_time)
        elif (looked_at and now - t.last_sweep > REFRESH) or (watch and now - t.last_sweep > WATCH):
            self.sweep(quiet=True)

    # Changes by a person --------------------------------------------------------------------------------

    def edit(self, scope: str, key: str, name: str | None, note: str | None, known: bool) -> bool:
        t = self.table(scope)
        d = t.rows.get(key) if t else None
        if d is None:
            return False
        if name is not None:
            d["name"] = name
        if note is not None:
            d["note"] = note
        if known:
            d["new"] = False
        t.rev += 1
        t.dirty.add(key)
        t.save()
        return True

    def all_known(self, scope: str) -> None:
        t = self.table(scope)
        for key, d in (t.rows.items() if t else ()):
            if d["new"]:
                d["new"] = False
                t.dirty.add(key)
        if t:
            t.rev += 1
            t.save()

    def forget(self, scope: str, key: str) -> bool:
        t = self.table(scope)
        d = t.rows.pop(key, None) if t else None
        if d is None:
            return False
        t.by_ip.pop(d["ip"], None)
        t.dirty.discard(key)
        t.rev += 1
        self.store.forget_device(t.id, key)
        return True

    def counts(self) -> dict:
        t = self.here
        if not t:
            return {"here": 0, "new": 0}
        return {"here": sum(t.is_here(d) for d in t.rows.values()),
                "new": sum(d["new"] for d in t.rows.values())}


def wake(mac: str, own_ip: str, subnet: str) -> None:
    """The magic packet, to everyone on this network."""
    packet = wake_packet(mac)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.bind((own_ip, 0))
        for to in {str(ipaddress.IPv4Network(subnet).broadcast_address), "255.255.255.255"}:
            for port in (9, 7):
                s.sendto(packet, (to, port))
