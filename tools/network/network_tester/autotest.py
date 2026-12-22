"""AutoTest: the same list of checks at every wall socket, with limits of your own, on any port.

A profile says what a good port is: how fast, on which VLAN, how it gets its address, which places have to answer and how
quickly. run() goes through it step by step and calls each one ok, warn or bad. It runs on this device's own port,
where it only looks, and on a test port (worker.py), where it also signs in, joins a VLAN and gets an address first."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import time
from urllib.parse import urlsplit

from . import check, dns, fetch, icmp, oui, speed, system, verdicts, wire
from .verdicts import ms_text, speed_text, step

KINDS = {"ping": "Ping", "tcp": "Connect", "http": "Web Page"}
SPEEDS = (0, 100, 1000, 2500, 5000, 10000)
MOST_TARGETS, MOST_PROFILES = 12, 60
EAPS = ("PEAP", "TTLS", "MD5")
BLANK = {"name": "", "speed": 1000, "full": True, "poe": 0, "vlan": 0, "priority": 0, "sees_vlans": [], "address": "dhcp", "ip": "", "prefix": 24, "gateway": "", "dns": [], "eap": "", "identity": "",
         "switch": "", "port": "", "lookup": "example.com", "offer_ms": 5000, "dns_ms": 500, "gateway_ms": 50, "internet": True, "targets": []}


class BadProfile(ValueError):
    """What to tell the person."""


def number(value, low: int, high: int, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise BadProfile(f"{what} has to be from {low} to {high}.")
    return value


def address(value, what: str) -> str:
    try:
        return str(ipaddress.IPv4Address(str(value).strip()))
    except ValueError:
        raise BadProfile(f"{what} has to be an IPv4 address, such as 192.0.2.10.") from None


def words(value, most: int, what: str) -> str:
    if not isinstance(value, str):
        raise BadProfile(f"{what} must be text.")
    value = " ".join(value.split())
    if len(value) > most or not value.isprintable():
        raise BadProfile(f"{what} is too long. The most is {most} characters.")
    return value


def target(raw) -> dict:
    """One place that has to answer."""
    if not isinstance(raw, dict) or raw.get("kind") not in KINDS:
        raise BadProfile("Choose Ping, Connect or Web Page for each target.")
    kind, limit = raw["kind"], number(raw.get("limit", {"ping": 100, "tcp": 200, "http": 2000}[raw["kind"]]), 1, 30000, "The limit in ms")
    if kind == "http":
        url = words(raw.get("host"), 300, "The address")
        url = url if "://" in url else "http://" + url
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not speed.good_host(parts.hostname) or parts.username or not url.isascii():
            raise BadProfile("Type a web address, such as https://example.com/page.")
        return {"kind": kind, "host": url, "limit": limit, "contains": words(raw.get("contains", ""), 80, "The words on the page")}
    host = speed.good_host(raw.get("host"))
    if not host:
        raise BadProfile("Type a name such as example.com, or an address, for each target.")
    out = {"kind": kind, "host": host, "limit": limit}
    if kind == "tcp":
        out["port"] = number(raw.get("port"), 1, 65535, "The port")
    return out


def clean(raw) -> dict:
    """A profile from the page, checked. What is left out has its usual value."""
    if not isinstance(raw, dict):
        raise BadProfile("That is not a profile.")
    p = {**BLANK, **{k: raw[k] for k in BLANK if k in raw}}
    p["name"] = words(p["name"], 40, "The name")
    if not p["name"]:
        raise BadProfile("Give the profile a name.")
    if p["speed"] not in SPEEDS:
        raise BadProfile("Choose the speed from the list.")
    p["poe"] = number(p["poe"], 0, 8, "The PoE class")
    p["vlan"], p["priority"] = number(p["vlan"], 0, 4094, "The VLAN"), number(p["priority"], 0, 7, "The VLAN priority")
    if not isinstance(p["sees_vlans"], list) or len(p["sees_vlans"]) > 32:
        raise BadProfile("Type the VLANs as numbers with commas between them.")
    p["sees_vlans"] = sorted({number(v, 1, 4094, "Each VLAN") for v in p["sees_vlans"]})
    if p["address"] not in ("dhcp", "static"):
        raise BadProfile("Choose DHCP or a fixed address.")
    if p["address"] == "static":
        p["ip"], p["prefix"] = address(p["ip"], "The address"), number(p["prefix"], 1, 30, "The prefix")
        p["gateway"] = address(p["gateway"], "The router") if p["gateway"] else ""
    else:
        p["ip"], p["prefix"], p["gateway"] = "", 24, ""
    if not isinstance(p["dns"], list) or len(p["dns"]) > 4:
        raise BadProfile("Type up to four DNS servers.")
    p["dns"] = [address(d, "Each DNS server") for d in p["dns"]]
    if p["eap"] not in ("", *EAPS):
        raise BadProfile("Choose how to sign in from the list.")
    p["identity"] = words(p["identity"], 120, "The user name")
    p["switch"], p["port"] = words(p["switch"], 80, "The switch"), words(p["port"], 80, "The switch port")
    p["lookup"] = speed.good_host(p["lookup"]) if p["lookup"] else ""
    for key, what in (("offer_ms", "The DHCP limit"), ("dns_ms", "The DNS limit"), ("gateway_ms", "The router limit")):
        p[key] = number(p[key], 1, 30000, what)
    p["internet"], p["full"] = p["internet"] is True, p["full"] is True
    if not isinstance(p["targets"], list) or len(p["targets"]) > MOST_TARGETS:
        raise BadProfile(f"{MOST_TARGETS} targets is the most.")
    p["targets"] = [target(t) for t in p["targets"]]
    return p


# The steps ------------------------------------------------------------------------------------------------


def judge_speed(got: dict, link: dict, p: dict) -> dict:
    """The link step of the check, held against the profile."""
    if got["state"] == "bad" or not p["speed"]:
        return got
    if link.get("speed") and link["speed"] < p["speed"]:
        return {**got, "state": "bad", "says": f"The link runs at {speed_text(link['speed'])}. This profile asks for {speed_text(p['speed'])}.", "do": got["do"] or "Try another cable, and look at the speed set on the switch port."}
    return got


def judge_poe(near: list[dict], wanted: int) -> dict:
    poe = next((n["poe"] for n in near if n["poe"]), None)
    if not poe:
        return step("poe", "warn", "The switch says nothing about power on this port.", "Not known", "It is off on this port, or the switch does not say so with LLDP. This tester cannot draw power to find out: a PoE tester or splitter can.")
    given = poe["class"]
    watts = poe["watts"] or (wire.POE_CLASS_WATTS.get(given) if given is not None else None)
    facts = [["Class", str(given) if given is not None else ""], ["Power", f"{watts:g} W" if watts else ""], ["In Use", "Yes" if poe["on"] else "No"], ["Said With", poe["source"]]]
    need = wire.POE_CLASS_WATTS[wanted]
    if watts and watts < need:
        return step("poe", "bad", f"The port gives {watts:g} W. This profile asks for class {wanted}, {need:g} W.", f"{watts:g} W", "Set the port to a higher class on the switch, or use an injector.", facts)
    return step("poe", "ok", f"The switch offers power on this port{f', {watts:g} W' if watts else ''}. That is what it says: nothing was drawn to test it.", f"{watts:g} W" if watts else "Offered", facts=facts)


def judge_switch(near: list[dict], p: dict, waited: float) -> dict | None:
    """Which switch port this is, and whether it is the one that was expected."""
    from .ear import is_switch
    n = next((n for n in near if is_switch(n)), None)
    if not n:
        if p["switch"] or p["port"]:
            return step("switch", "warn", f"No switch introduced itself within {waited:.0f} seconds.", "Not known", "LLDP and CDP may be off on it, or it is an unmanaged one.")
        return None
    where = f"{n['port_label'] or n['port']} on {n['name'] or n['chassis']}"
    facts = [["Switch", n["name"]], ["Port", n["port"]], ["Port Name", n["port_label"]], ["Model", n["model"] or n["about"]], ["Address", n["address"]], ["Untagged VLAN", str(n["vlan"] or "")], ["Voice VLAN", str(n["voice_vlan"] or "")], ["Heard By", n["protocol"]]]
    wrong = [what for want, have, what in ((p["switch"], [n["name"], n["address"], n["chassis"]], "switch"), (p["port"], [n["port"], n["port_label"]], "port")) if want and want.lower() not in (h.lower() for h in have)]
    if wrong:
        return step("switch", "bad", f"This is {where}. The profile expects {p['port'] or 'any port'} on {p['switch'] or 'any switch'}.", where, "The cable is patched to another place.", facts)
    return step("switch", "ok", f"This is {where}.", where, facts=facts)


def judge_vlans(seen: dict[int, dict], p: dict) -> dict:
    missing = [v for v in p["sees_vlans"] if v not in seen]
    facts = [["Tagged Traffic", ", ".join(f"{v} ({seen[v]['frames']} frames)" for v in sorted(seen))]]
    if missing:
        return step("vlan", "warn", f"No traffic with VLAN {', '.join(map(str, missing))} was seen.", f"{len(p['sees_vlans']) - len(missing)} of {len(p['sees_vlans'])}", "The port does not carry it, or it was quiet for these seconds.", facts)
    return step("vlan", "ok", f"VLAN {', '.join(map(str, p['sees_vlans']))}: all seen on this port.", "All seen", facts=facts)


def judge_dhcp(got: dict, limit: int, others: list[str]) -> dict:
    le = got["lease"]
    if not got["ok"]:
        return step("address", "bad", got["says"], "No address", "Check that the DHCP server is on, that it has addresses left, and that this port is in the right VLAN." if got["stage"] == "discover" else "Look at the server's log: the address may be taken, or this device not allowed.",
                    [["Got As Far As", {"discover": "Asking for servers", "request": "Asking for the address"}[got["stage"]]]])
    facts = [["Address", f"{le['ip']}/{le['prefix']}"], ["Offer After", ms_text(got["offer_ms"])], ["Confirmed After", ms_text(got["ack_ms"])], *le["rows"], ["Server's MAC Address", le["server_mac"]], ["Relayed By", le["relay"]]]
    if len(others) > 1:
        return step("address", "warn", f"{len(others)} DHCP servers answer: {', '.join(others[:4])}. Devices get different settings by chance.", le["ip"], "Only one should be on. The other is often a router plugged in as a switch.", facts)
    if got["offer_ms"] > limit:
        return step("address", "warn", f"The DHCP server took {ms_text(got['offer_ms'])} to offer an address. The limit is {limit} ms.", le["ip"], "The server is far away or busy, or the switch holds a new port closed at first (spanning tree without fast start).", facts)
    return step("address", "ok", f"{le['ip']} from {le['server']}, in {ms_text(got['offer_ms'] + got['ack_ms'])}.", le["ip"], facts=facts)


def over(got: dict, ms: float | None, limit: int, what: str) -> dict:
    """The same step, not good enough when it took longer than the profile allows."""
    if got["state"] == "ok" and ms is not None and ms > limit:
        return {**got, "state": "warn", "says": f"{what} took {ms_text(ms)}. The limit is {limit} ms."}
    return got


async def try_target(t: dict, servers: list[str], dev: str) -> dict:
    """One target, graded. The step's title is the target."""
    kind, limit = t["kind"], t["limit"]
    if kind == "http":
        out = await _page(t, servers, dev)
    else:
        ip = await find(t["host"], servers, dev)
        if not ip:
            out = step("target", "bad", f"There is no address for {t['host']}.", "Not found", "Check the spelling, and the DNS server.")
        elif kind == "ping":
            got = await icmp.ping(ip, 5, 0.2, max(1.0, limit / 1000 * 2), dev)
            facts = [["Address", ip], ["Answers", f"{got['sent'] - got['lost']} of {got['sent']}"], ["Fastest", ms_text(got["min"])], ["Slowest", ms_text(got["max"])]]
            if got["avg"] is None:
                out = step("target", "bad", "It does not answer.", "No answer", facts=facts)
            else:
                state = "warn" if got["lost"] or got["avg"] > limit else "ok"
                out = step("target", state, f"{got['sent'] - got['lost']} of {got['sent']} answers, {ms_text(got['avg'])} on average" + (f". The limit is {limit} ms." if got["avg"] > limit else "."), ms_text(got["avg"]), facts=facts)
        else:
            times = [await check.tcp_time(ip, t["port"], dev, max(1.0, limit / 1000 * 3)) for _ in range(3)]
            good = [x for x in times if x is not None]
            avg = sum(good) / len(good) if good else None
            facts = [["Address", ip], ["Connections", f"{len(good)} of 3"], ["Times", ", ".join(ms_text(x) for x in good)]]
            out = step("target", "bad", f"Port {t['port']} does not open.", "Closed", facts=facts) if not good else step(
                "target", "warn" if len(good) < 3 or avg > limit else "ok", f"Port {t['port']} opens in {ms_text(avg)}" + (f". The limit is {limit} ms." if avg > limit else "."), ms_text(avg), facts=facts)
    return {**out, "title": f"{KINDS[kind]}: {t['host']}{':' + str(t['port']) if kind == 'tcp' else ''}"}


async def _page(t: dict, servers: list[str], dev: str) -> dict:
    parts = urlsplit(t["host"])
    port = parts.port or (443 if parts.scheme == "https" else 80)
    t0 = time.perf_counter()
    ip = await find(parts.hostname, servers, dev)
    if not ip:
        return step("target", "bad", f"There is no address for {parts.hostname}.", "Not found", "Check the spelling, and the DNS server.")
    named = time.perf_counter()
    opened = await check.tcp_time(ip, port, dev, 4.0)
    if opened is None:
        return step("target", "bad", "The web server does not answer.", "No answer", facts=[["Address", ip]])
    t1 = time.perf_counter()
    try:
        r = await fetch.get(ip, port, (parts.path or "/") + (f"?{parts.query}" if parts.query else ""), name=parts.hostname, tls=parts.scheme == "https", timeout=max(4.0, t["limit"] / 1000 * 2), limit=512 * 1024)
    except fetch.FetchError as err:
        return step("target", "bad", str(err), "No page", facts=[["Address", ip]])
    took = (named - t0 + time.perf_counter() - t1) * 1000
    facts = [["Address", ip], ["Name Lookup", ms_text((named - t0) * 1000)], ["Connection", ms_text(opened)], ["Page", ms_text((time.perf_counter() - t1) * 1000)], ["Answer", str(r.status)], ["Size", f"{len(r.body)} bytes"], ["Leads To", r.headers.get("location", "")[:120]]]
    if r.status >= 400:
        return step("target", "bad", f"The server answers with an error, {r.status}.", str(r.status), facts=facts)
    if t["contains"] and t["contains"] not in r.text():
        return step("target", "bad", "The page came, without the words that should be on it.", "Other page", "A sign-in page or a proxy may have answered instead.", facts)
    slow = took > t["limit"]
    return step("target", "warn" if slow else "ok", f"The page came in {ms_text(took)}" + (f". The limit is {t['limit']} ms." if slow else "."), ms_text(took), facts=facts)


async def find(host: str, servers: list[str], dev: str) -> str:
    try:
        return str(ipaddress.IPv4Address(host))
    except ValueError:
        pass
    for server in servers[:3]:
        try:
            got = dns.values(await dns.ask(server, host, 1, device=dev), 1)
            if got:
                return got[0]
        except (dns.DnsError, ValueError):
            continue
    return ""


async def run(p: dict, port, tell) -> dict:
    """Go through the profile. port: what this port can do (Own below, or worker.Port). tell(step, next title) after each step."""
    t0, steps, figures = time.monotonic(), [], {}

    def add(s: dict | None, then: str) -> bool:
        if s:
            steps.append(s)
            tell(s, then)
        return bool(s) and s["state"] == "bad"

    def end(why: str = "") -> dict:
        got = {"steps": steps, "figures": figures, "took": round(time.monotonic() - t0, 1), "profile": p["name"]}
        bad, warn = [s for s in steps if s["state"] == "bad"], [s for s in steps if s["state"] == "warn"]
        first = (bad or warn or [None])[0]
        return {**got, "tone": "bad" if bad else "warn" if warn else "ok", "step": first["id"] if first else "", "more": max(0, len(bad) + len(warn) - 1),
                "says": f"Failed: {first['title']}. {first['says']}" if bad else f"Passed, with a warning. {first['title']}: {first['says']}" if warn else "Passed.", "do": first["do"] if first else why}

    dev = port.iface
    link = await port.wait_link(12)
    if link.get("up"):
        await asyncio.sleep(1.0)
        link = system.link(dev)
    errors, since = port.errors()
    figures.update(speed=link.get("speed"), duplex=link.get("duplex"))
    if add(judge_speed(verdicts.judge_link(link, await system.modes(dev) if link.get("up") else {}, errors, since, None), link, p), "poe" if p["poe"] else "address") and not link.get("up"):
        return end()
    if p["eap"]:
        if port.own:
            add(step("eap", "skip", "Not done on this device's own port.", do="Use a USB adapter as a test port to sign in."), "address")
        elif add(await port.sign_in(p), "address"):
            return end()
    if p["address"] == "dhcp" and not port.own or p["address"] == "static" and not port.own:
        got, others = await port.join(p)
        if add(judge_dhcp(got, p["offer_ms"], others) if got else step("address", "ok", f"{p['ip']}/{p['prefix']}, as the profile says.", p["ip"], facts=[["Router", p["gateway"]], ["VLAN", str(p["vlan"] or "")]]), "gateway"):
            return end()
        dev = port.active
        conflict = await port.ear.who_has("0.0.0.0", port.addr["ip"], 1.0) if port.ear.ok else []  # noqa: S104
        if conflict:
            add(step("address", "bad", f"Another device uses {port.addr['ip']} too.", port.addr["ip"], f"Find the device with MAC address {conflict[0]}, {oui.maker(conflict[0]) or 'maker unknown'}."), "gateway")
    else:
        addr = system.address(dev)
        lease, servers = await asyncio.gather(system.lease(dev), port.ear.dhcp_servers())
        if add(verdicts.judge_address(addr, lease, await port.ear.who_has("0.0.0.0", addr["ip"], 1.2) if port.ear.ok and addr["ip"] else None, servers, 0), "gateway"):  # noqa: S104
            return end()
        port.addr = addr
    a = port.addr
    figures.update(address=a["ip"], subnet=a["subnet"], gateway=a["gateway"])
    if a["gateway"]:
        ping, macs = await asyncio.gather(icmp.ping(a["gateway"], 10, 0.1, 1.0, dev), port.ear.who_has(a["ip"], a["gateway"]) if port.ear.ok else _none())
        add(over(verdicts.judge_gateway(a["gateway"], ping, macs, oui.maker(macs[0]) if macs else ""), ping["avg"], p["gateway_ms"], "The router"), "dns")
        figures["gateway_ms"] = ping["avg"]
    names = p["dns"] or port.resolvers()
    if p["lookup"]:
        found = list(await asyncio.gather(*(_lookup(s, p["lookup"], dev) for s in names)))
        add(judge_lookup(found, p), "internet")
        figures["dns_ms"] = min((f["ms"] for f in found if f["ms"] is not None), default=None)
    if p["internet"]:
        tcp1, tcp2, ping, door = await asyncio.gather(check.tcp_time(check.OUTSIDE[0], 443, dev), check.tcp_time(check.OUTSIDE[1], 443, dev), icmp.ping(check.OUTSIDE[0], 5, 0.12, 1.5, dev), check.portal(names, dev))
        add(verdicts.judge_internet({check.OUTSIDE[0]: tcp1, check.OUTSIDE[1]: tcp2}, ping, door, None, True), "target")
        figures["internet_ms"] = ping["avg"]
    for t in p["targets"]:
        add(await try_target(t, names, dev), "target")
    # The switch says who it is every 30 seconds. By now most have, and the rest is waited for only when it matters.
    if p["switch"] or p["port"] or p["poe"]:
        while not port.ear.current() and time.monotonic() - t0 < 65:
            await asyncio.sleep(0.5)
    if p["poe"]:
        add(judge_poe(port.ear.current(), p["poe"]), "switch")
    add(judge_switch(port.ear.current(), p, time.monotonic() - t0), "vlan")
    if p["sees_vlans"]:
        port.ear.listen_vlans(True)
        until = time.monotonic() + 12
        while time.monotonic() < until and not set(p["sees_vlans"]) <= set(port.ear.vlans):
            await asyncio.sleep(0.5)
        add(judge_vlans(port.ear.vlans, p), "")
    n = next(iter(port.ear.current()), None)
    if n:
        figures["switch_port"] = f"{n['port_label'] or n['port']} on {n['name'] or n['chassis']}"
    return end()


async def _none():
    return None


async def _lookup(server: str, name: str, dev: str) -> dict:
    try:
        got = await dns.ask(server, name, 1, device=dev)
    except dns.DnsError as err:
        return {"server": server, "ms": None, "error": str(err), "found": []}
    return {"server": server, "ms": got["ms"], "error": "" if dns.values(got, 1) else "It has no address for that name.", "found": dns.values(got, 1)}


def judge_lookup(found: list[dict], p: dict) -> dict:
    facts = [[f["server"], f"{', '.join(f['found'][:3])}, {ms_text(f['ms'])}" if f["found"] else f["error"]] for f in found]
    good = [f for f in found if f["found"]]
    if not found:
        return step("dns", "bad", "No DNS server is set.", "None", "Check the DHCP server's DNS setting.")
    if not good:
        return step("dns", "bad", f"No DNS server finds {p['lookup']}.", "Fails", "Try another DNS server, such as 1.1.1.1.", facts)
    best = min(f["ms"] for f in good)
    if len(good) < len(found):
        return step("dns", "warn", f"{len(found) - len(good)} of {len(found)} DNS servers does not find {p['lookup']}.", ms_text(best), "Devices wait for it before they ask the next one.", facts)
    return over(step("dns", "ok", f"{p['lookup']} is found in {ms_text(best)}.", ms_text(best), facts=facts), best, p["dns_ms"], "Name lookup")


class Own:
    """This device's own port, as it is: nothing on it is changed."""

    own = True

    def __init__(self, watcher, ear) -> None:
        self.watcher, self.ear, self.iface, self.active, self.addr = watcher, ear, watcher.iface, watcher.iface, watcher.addr

    async def wait_link(self, seconds: float) -> dict:
        return system.link(self.iface)

    def errors(self):
        return self.watcher.errors()

    @staticmethod
    def resolvers() -> list[str]:
        return system.resolvers()


def file_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._ -]+", "-", text).strip(" .-")[:60] or "profile"



