"""What the measurements mean, in words. Pure functions: a dict of facts in, one step of the Check page out.

A step is {id, title, state, says, value, do, facts}: `state` is ok, warn, bad
or skip, `says` a plain verdict, `value` the short figure beside it, `do`
what to do about it, and `facts` the numbers behind it.
"""

from __future__ import annotations

import time

STEPS = (("link", "Cable and Link"), ("address", "Address"), ("gateway", "Router"), ("dns", "Name Lookup"),
         ("internet", "Internet"), ("time", "Time"))
TITLES = {**dict(STEPS), "poe": "Power (PoE)", "eap": "Sign-in (802.1X)", "vlan": "VLAN", "switch": "Switch Port", "target": "Target"}
RANK = {"ok": 0, "skip": 0, "warn": 1, "bad": 2}


def step(ident: str, state: str, says: str, value: str = "", do: str = "", facts: list | None = None) -> dict:
    return {"id": ident, "title": TITLES[ident], "state": state, "says": says, "value": value, "do": do,
            "facts": [f for f in facts or [] if f and f[1] not in ("", None)]}


def speed_text(mbps: int | None) -> str:
    if not mbps:
        return ""
    return f"{mbps / 1000:g} Gb/s" if mbps >= 1000 else f"{mbps} Mb/s"


def ms_text(ms: float | None) -> str:
    if ms is None:
        return ""
    return f"{ms:.0f} ms" if ms >= 10 else f"{ms:.1f} ms"


def duration(seconds: float | None) -> str:
    if seconds is None:
        return ""
    s = int(seconds)
    if s < 90:
        return f"{s} seconds"
    if s < 5400:
        return f"{round(s / 60)} minutes"
    if s < 129600:
        return f"{round(s / 3600)} hours"
    if s < 730 * 86400:
        return f"{round(s / 86400)} days"
    return f"{round(s / 86400 / 365.25)} years"


def _offers(modes: list[str]) -> str:
    """["100baseT/Full", ...] as "10, 100 and 1000 Mb/s"."""
    speeds = sorted({int(m.split("base")[0]) for m in modes})
    if not speeds:
        return ""
    words = [str(s) for s in speeds]
    return (", ".join(words[:-1]) + " and " + words[-1] if len(words) > 1 else words[0]) + " Mb/s"


def judge_link(link: dict, modes: dict, errors: dict[str, int], since: float | None, crowd: float | None) -> dict:
    """link from system.link, modes from ethtool, errors counted since `since`, crowd in frames a second to everybody."""
    from .system import best_mode
    if not link.get("present"):
        return step("link", "bad", "This device has no network port.", do="Plug in a USB Ethernet adapter.")
    if not link["up"]:
        return step("link", "bad", "There is no link on this cable.", "No link",
                    "Push both plugs in until they click, and check that the other end is on. Then try another cable and another port.",
                    [["Port", link["iface"]], ["Link", "Down"]])
    if link.get("wifi"):
        return step("link", "ok", "Connected by Wi-Fi. Plug a cable in to test the wiring.", "Wi-Fi", facts=[["Port", link["iface"]]])
    speed, duplex = link["speed"], link["duplex"]
    ours, theirs = best_mode(modes.get("ours", [])), best_mode(modes.get("theirs", []))
    common = best_mode([m for m in modes.get("ours", []) if m in modes.get("theirs", [])])
    total = sum(errors.values())
    value = " ".join(filter(None, (speed_text(speed), duplex + " duplex" if duplex else "")))
    facts = [["Port", link["iface"]], ["Speed", speed_text(speed)], ["Duplex", duplex.title()],
             ["This Device Offers", _offers(modes.get("ours", []))], ["The Other End Offers", _offers(modes.get("theirs", []))],
             ["Errors", "None" if not total else ", ".join(f"{n} {what}" for what, n in errors.items() if n)],
             ["Errors Counted For", duration(since)], ["Largest Packet", f"{link['mtu']} bytes" if link.get("mtu") else ""],
             ["Sent to Everybody", f"{crowd:.0f} frames a second" if crowd is not None else ""], ["MAC Address", link.get("mac", "")]]
    if duplex == "half":
        return step("link", "bad", f"The link is up at {speed_text(speed)}, but only in half duplex, so it is slow and drops traffic.", value,
                    "One end has its speed set by hand. Set both ends to automatic.", facts)
    if speed and common and speed < common[0]:
        return step("link", "warn", f"The link runs at {speed_text(speed)}, though both ends can do {speed_text(common[0])}.", value,
                    "A pair in the cable is probably broken or badly crimped. Try another cable.", facts)
    if total >= 10:
        return step("link", "warn", f"The link is up at {speed_text(speed)}, with {total} errors on it.", value,
                    "The cable, a plug or a port is damaged, or it runs beside power lines. Try another cable first.", facts)
    if crowd is not None and crowd >= 1000:
        return step("link", "warn", f"The link is good, but {crowd:.0f} frames a second are sent to everybody on this network.", value,
                    "That is a storm. Look for a loop: two switch ports joined by a cable, or a device repeating what it hears.", facts)
    if speed and ours and theirs and speed < ours[0]:
        return step("link", "ok", f"The cable is good. The other end offers no more than {speed_text(theirs[0])}.", value, facts=facts)
    if not speed:
        return step("link", "ok", "The link is up. This port does not say how fast.", "Up", facts=facts)
    return step("link", "ok", "The cable and the port are good.", value, facts=facts)


def judge_address(addr: dict, lease: dict, conflict: list[str], servers: list[dict] | None, waited: float) -> dict:
    ip = addr["ip"]
    dhcp = lease.get("method") == "dhcp"
    named = [s["server"] for s in servers or []]
    how = "By DHCP" if dhcp else "Set by hand" if lease.get("method") == "static" else ""
    facts = [["Address", ip], ["Network", addr["subnet"]], ["Mask", addr["mask"]], ["Router", addr["gateway"]], ["Given Out", how],
             ["DHCP Server", lease.get("server") or ", ".join(named)], ["Lease", duration(lease.get("seconds"))],
             ["Lease Left", duration(lease.get("left"))], ["Domain", lease.get("domain", "")],
             ["Used Twice", "No" if conflict == [] else ", ".join(conflict) if conflict else "Not checked"],
             *([["DHCP Servers Heard", ", ".join(named) if named else "None"]] if servers is not None else []),
             *([["IPv6 Address", a] for a in addr["ip6"][:4]])]
    if not ip and any(not a.startswith("fe80") for a in addr["ip6"]):
        return step("address", "warn", "There is an IPv6 address and no IPv4 one. The steps after this one are for IPv4.", "IPv6 only",
                    "This is right on an IPv6-only network. Otherwise, check the DHCP server.", facts)
    if not ip:
        if servers:
            return step("address", "bad", "A DHCP server is there, but this device has no address from it.", "No address",
                        "The server may be out of addresses, or allow only devices it knows.", facts)
        return step("address", "bad", f"No address after {duration(waited)}. Nothing on this cable gives addresses out.", "No address",
                    "Check that the router is on. If the port has a VLAN of its own, it may have no DHCP server.", facts)
    if ip.startswith("169.254."):
        return step("address", "bad", "No DHCP server answered, so the device made up an address that reaches nobody.", ip,
                    "Check that the router or DHCP server is on, and that this port is in the right VLAN.", facts)
    if conflict:
        return step("address", "bad", f"Another device uses {ip} too, so both lose traffic.", ip,
                    f"Find the device with MAC address {conflict[0]} and give it another address.", facts)
    if servers is not None and len(named) > 1:
        return step("address", "warn", f"{len(named)} DHCP servers answer, {' and '.join(named[:3])}. Devices get different settings by chance.", ip,
                    "Only one should be on. The other is often a router plugged in as a switch.", facts)
    if not addr["gateway"]:
        return step("address", "warn", "There is an address, but no router to leave this network by.", ip,
                    "This is right for a closed network. Otherwise, check the DHCP server's router setting.", facts)
    says = "The address came from the DHCP server." if dhcp else "The address was set by hand." if how else "There is an address."
    return step("address", "ok", says, ip, facts=facts)


def judge_gateway(gateway: str, ping: dict, macs: list[str] | None, maker: str) -> dict:
    """macs answered for the router's address; None when that could not be asked."""
    facts = [["Router", gateway], ["Made By", maker], ["MAC Address", ", ".join(macs or [])],
             ["Average", ms_text(ping["avg"])], ["Slowest", ms_text(ping["max"])], ["Jitter", ms_text(ping["jitter"])],
             ["Lost", f"{ping['lost']} of {ping['sent']}"]]
    if macs and len(macs) > 1:
        return step("gateway", "bad", f"Two devices say they are the router at {gateway}.", ms_text(ping["avg"]),
                    f"One of {' and '.join(macs[:2])} has the router's address by mistake. Unplug it or change its address.", facts)
    if ping["lost"] == ping["sent"]:
        if macs:
            return step("gateway", "ok", "The router is there. It does not answer ping, which some are set to.", "No ping", facts=facts)
        return step("gateway", "bad", f"The router at {gateway} does not answer.", "No answer",
                    "Check that it is on and plugged into the same network as this port.", facts)
    if ping["loss"] >= 5:
        return step("gateway", "warn", f"The router drops {ping['loss']:g} % of the packets sent to it.", ms_text(ping["avg"]),
                    "Look at the cables between here and the router, and at how busy it is.", facts)
    if ping["avg"] > 20:
        return step("gateway", "warn", f"The router is slow to answer: {ms_text(ping['avg'])} where 1 ms is usual.", ms_text(ping["avg"]),
                    "The network or the router is overloaded. Watch it on the Speed and Path page.", facts)
    return step("gateway", "ok", "The router answers quickly, with nothing lost.", ms_text(ping["avg"]), facts=facts)


def judge_dns(servers: list[dict], outside: dict | None) -> dict:
    """servers: [{server, ms, error, lies}]; outside: the same for a public server, asked when these fail."""
    if not servers:
        return step("dns", "bad", "No DNS server is set, so names cannot be looked up.", "None set",
                    "Check the DHCP server's DNS setting.")
    good = [s for s in servers if not s.get("error")]
    facts = [[s["server"], s["error"] or f"{ms_text(s['ms'])}" + (f", {s['lies']}" if s.get("lies") else "")] for s in servers]
    if outside:
        facts.append([f"{outside['server']} (public)", outside["error"] or ms_text(outside["ms"])])
    names = " and ".join(s["server"] for s in servers if s.get("error"))
    if not good:
        if outside and not outside["error"]:
            return step("dns", "bad", f"The DNS server {names} does not answer, but a public one does.", "No answer",
                        "Restart the router, or set the DNS server to 1.1.1.1 in its DHCP settings.", facts)
        return step("dns", "bad", f"No DNS server answers, so names cannot be looked up. Tried {names}.", "No answer",
                    "If the internet is down too, fix that first. Otherwise restart the router.", facts)
    best = min(s["ms"] for s in good)
    lying = next((s for s in good if s.get("lies")), None)
    if lying:
        return step("dns", "warn", f"The DNS server {lying['server']} gives wrong answers: {lying['lies']}.", ms_text(best),
                    "A sign-in page, a filter or the internet provider changes the answers. Sign in, or use another DNS server.", facts)
    if len(good) < len(servers):
        return step("dns", "warn", f"One of the DNS servers does not answer: {names}. Lookups wait for it now and then.", ms_text(best),
                    "Take it out of the DHCP server's settings, or get it running again.", facts)
    if best > 300:
        return step("dns", "warn", f"Names are looked up slowly: {ms_text(best)}.", ms_text(best),
                    "Try another DNS server on the Lookups page and compare.", facts)
    return step("dns", "ok", "Names are looked up quickly and correctly.", ms_text(best), facts=facts)


def judge_internet(tcp: dict[str, float | None], ping: dict | None, portal: dict, v6: bool | None, dns_ok: bool) -> dict:
    """tcp: public address to ms or None. portal: {state: open|portal|blocked|unknown, url}."""
    reached = [ms for ms in tcp.values() if ms is not None]
    pinged = ping and ping["lost"] < ping["sent"]
    delay = ping["avg"] if pinged else min(reached) if reached else None
    facts = [*([f"Connection to {a}", ms_text(ms) if ms is not None else "No answer"] for a, ms in tcp.items()),
             ["Ping", (ms_text(ping["avg"]) + (f", {ping['loss']:g} % lost" if ping["lost"] else "")) if pinged else "No answer" if ping else ""],
             ["Sign-In Page", {"open": "None", "portal": portal.get("url") or "Yes", "blocked": "Could not check"}.get(portal["state"], "")],
             ["IPv6", {True: "Works", False: "Has an address, but does not reach the internet", None: "Not used here"}[v6]]]
    if portal["state"] == "portal":
        return step("internet", "warn", "This network wants a sign-in before it lets anyone out.", "Sign-in needed",
                    "Open the sign-in page on a phone or computer on this network, or ask who runs it.", facts)
    if not reached and not pinged:
        if portal["state"] == "open":
            return step("internet", "ok", "Web pages open. Other traffic is held back, as on many company networks.", "Web only", facts=facts)
        return step("internet", "bad", "The internet does not answer.", "No answer",
                    "The router has no connection out. Look at the modem or the provider's box, then ring the provider.", facts)
    if ping and pinged and ping["loss"] >= 5:
        return step("internet", "warn", f"The internet answers, but {ping['loss']:g} % of the packets are lost.", ms_text(delay),
                    "Follow the path on the Speed and Path page to see where they go missing.", facts)
    if delay is not None and delay > 200:
        return step("internet", "warn", f"The internet answers slowly: {ms_text(delay)}.", ms_text(delay),
                    "Usual for satellite. Otherwise something is filling the line: look at who is uploading.", facts)
    if v6 is False:
        return step("internet", "warn", "The internet works, but not over IPv6, so some pages start slowly.", ms_text(delay),
                    "The router gives out IPv6 addresses it has no connection for. Turn IPv6 off there, or fix it.", facts)
    return step("internet", "ok", "The internet answers, with no sign-in page in the way." if portal["state"] == "open" and dns_ok
                else "The internet answers.", ms_text(delay), facts=facts)


def judge_time(server: str, offset: float | None, fallback: float | None) -> dict:
    """offset: how far this device's clock is ahead of the time server's, in seconds."""
    if offset is not None:
        off = abs(offset)
        far = f"{off * 1000:.0f} ms" if off < 1 else duration(off) if off >= 90 else f"{off:.1f} seconds"
        facts = [["Time Server", server], ["This Device's Clock", f"{far} {'ahead' if offset > 0 else 'behind'}"]]
        if off > 5:
            return step("time", "warn", f"A time server answers, and this device's clock is {far} off.", far,
                        "The clock sets itself within a few minutes. If it does not, restart the device.", facts)
        return step("time", "ok", "A time server answers, and this device's clock is right.", far, facts=facts)
    facts = [["Time Server", f"{server}, no answer"]]
    if fallback is not None and abs(fallback) <= 5:
        return step("time", "warn", "No time server answers, though the clock is right by a web server's.", "No answer",
                    "This network blocks NTP (UDP port 123). Devices that keep time by it will drift.", facts)
    return step("time", "warn", "No time server answers.", "No answer",
                "This network blocks NTP (UDP port 123), or has no internet. Clocks here will drift.", facts)


def skipped(ident: str, because: str) -> dict:
    return step(ident, "skip", because)


def overall(steps: list[dict]) -> dict:
    """The sentence at the end: the first thing that is wrong and what to do, or that all is well."""
    for wanted in ("bad", "warn"):
        for s in steps:
            if s["state"] == wanted:
                more = sum(x["state"] in ("bad", "warn") for x in steps) - 1
                return {"tone": wanted, "says": s["says"], "do": s["do"], "step": s["id"], "more": more}
    by = {s["id"]: s for s in steps}
    value = lambda k: by.get(k, {}).get("value", "")  # noqa: E731
    parts = []
    if value("link") and value("link") not in ("Up", "Wi-Fi"):
        parts.append(f"a {' '.join(value('link').split()[:2])} link")
    if value("gateway").endswith("ms"):
        parts.append(f"the router {value('gateway')} away")
    if value("internet").endswith("ms"):
        parts.append(f"the internet {value('internet')}")
    text = ", ".join(parts[:-1]) + " and " + parts[-1] if len(parts) > 1 else "".join(parts)
    return {"tone": "ok", "says": "This network works.", "do": (text[0].upper() + text[1:] + ".") if text else "", "step": "", "more": 0}


# Two checks beside each other -------------------------------------------------------------


def compare(before: dict, now: dict) -> list[dict]:
    """What changed since the check before, in sentences. Small differences in time are not changes."""
    out = []
    a, b = before.get("figures", {}), now.get("figures", {})
    old = {s["id"]: s for s in before.get("steps", [])}
    for s in now.get("steps", []):
        was = old.get(s["id"])
        if not was or "skip" in (s["state"], was["state"]) or RANK[s["state"]] == RANK[was["state"]]:
            continue
        better = RANK[s["state"]] < RANK[was["state"]]
        out.append({"tone": "ok" if better else s["state"], "says": f"{s['title']} {'is better' if better else 'got worse'}. "
                                                                   f"Before: {was['says'][0].lower() + was['says'][1:]}"})
    for key, what, show in (("speed", "The link speed", speed_text), ("address", "The address", str), ("gateway", "The router", str),
                            ("switch_port", "The switch port", str)):
        if a.get(key) and b.get(key) and a[key] != b[key]:
            out.append({"tone": "warn" if key == "speed" and b[key] < a[key] else "", "says": f"{what} was {show(a[key])}, and is {show(b[key])} now."})
    for key, what, least in (("gateway_ms", "The router", 5), ("dns_ms", "Name lookup", 40), ("internet_ms", "The internet", 20)):
        x, y = a.get(key), b.get(key)
        if x is not None and y is not None and abs(x - y) >= least and (y >= 2 * x or x >= 2 * y):
            out.append({"tone": "warn" if y > x else "ok", "says": f"{what} took {ms_text(x)}, and takes {ms_text(y)} now."})
    return out


def report(result: dict, network: str = "", when: str = "") -> str:
    """A check as a page of text to send to somebody."""
    marks = {"ok": "OK", "warn": "LOOK AT", "bad": "WRONG", "skip": "NOT CHECKED"}
    lines = ["Network check", when or time.strftime("%Y-%m-%d %H:%M", time.localtime(result["t"])), *([network] if network else []), "",
             result["says"], *([result["do"]] if result.get("do") else []), ""]
    for s in result["steps"]:
        lines.append(f"[{marks.get(s['state'], '')}] {s['title']}: {s['says']}")
        if s.get("do"):
            lines.append(f"    What to do: {s['do']}")
        lines += [f"    {k}: {v}" for k, v in s["facts"]]
        lines.append("")
    if result.get("changes"):
        lines += ["Since the check before", *(f"    {c['says']}" for c in result["changes"]), ""]
    return "\n".join(lines).rstrip() + "\n"
