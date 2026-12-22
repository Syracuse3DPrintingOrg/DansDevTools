"""Switches and routers from the inside: their ports, what hangs on each, what is wrong, and how it all fits together.

Everything is read with SNMP (snmp.py), and nothing is changed on any device. What a switch does not tell is left out:
small ones often have the port table and nothing else."""

from __future__ import annotations

import asyncio
import ipaddress
import time

from . import oui, snmp
from .snmp import Client, SnmpError, mac, text
from .verdicts import duration, speed_text

IF, IFX, ETHER = "1.3.6.1.2.1.2.2.1", "1.3.6.1.2.1.31.1.1.1", "1.3.6.1.2.1.10.7.2.1"
LLDP_LOCAL, LLDP_FAR, LLDP_ADDR = "1.0.8802.1.1.2.1.3.7.1", "1.0.8802.1.1.2.1.4.1.1", "1.0.8802.1.1.2.1.4.2.1.3"
CDP = "1.3.6.1.4.1.9.9.23.1.2.1.1"
BRIDGE_PORT, FDB, QFDB, PVID, STP = "1.3.6.1.2.1.17.1.4.1.2", "1.3.6.1.2.1.17.4.3.1", "1.3.6.1.2.1.17.7.1.2.2.1", "1.3.6.1.2.1.17.7.1.4.5.1.1", "1.3.6.1.2.1.17.2"
VLAN_NAMES, VLAN_OUT, VLAN_PLAIN = "1.3.6.1.2.1.17.7.1.4.3.1.1", "1.3.6.1.2.1.17.7.1.4.2.1.4", "1.3.6.1.2.1.17.7.1.4.2.1.5"
POE, POE_MAIN, ARP = "1.3.6.1.2.1.105.1.1.1", "1.3.6.1.2.1.105.1.3.1.1", "1.3.6.1.2.1.4.22.1.2"
CPU = "1.3.6.1.2.1.25.3.3.1.2"
PHYSICAL = {6, 62, 69, 117, 161}                    # Ethernet by its various names, and a bundle of ports
STATES = {1: "Up", 2: "Down", 3: "Testing", 5: "Waiting", 6: "Not there", 7: "Lower layer down"}
STP_STATES = {1: "Off", 2: "Blocked", 3: "Listening", 4: "Learning", 5: "Forwarding", 6: "Broken"}
LIMITS = {"use": 70, "errors": 0, "discards": 100}        # % of the port, per million frames, per million frames


def number(v) -> int:
    return v if isinstance(v, int) else 0


async def about(c: Client) -> dict:
    said, up, contact, name, place, services = await c.get(*(f"1.3.6.1.2.1.1.{i}.0" for i in (1, 3, 4, 5, 6, 7)))
    layers = number(services)
    kind = "Switch" if layers & 2 and not layers & 4 else "Router" if layers & 4 and not layers & 2 else "Switch and router" if layers & 6 == 6 else "Device"
    return {"name": text(name), "about": text(said), "up": number(up) // 100, "contact": text(contact), "place": text(place), "kind": kind}


async def counters(c: Client) -> dict[int, dict]:
    """Octets, frames, errors and discards of every port, now."""
    basic, more, ether = await c.table(IF, 8, 10, 11, 13, 14, 16, 17, 19, 20), await c.table(IFX, 2, 4, 6, 7, 10, 11), await c.table(ETHER, 2, 3, 4, 8)
    out = {}
    for row, b in basic.items():
        if not row.isdigit():
            continue
        x, e = more.get(row, {}), ether.get(row, {})
        wide = x.get(6) is not None
        ins, outs = number(x.get(7)) if wide else number(b.get(11)), number(x.get(11)) if wide else number(b.get(17))
        out[int(row)] = {"up": b.get(8) == 1, "wide": wide, "in": number(x.get(6)) if wide else number(b.get(10)), "out": number(x.get(10)) if wide else number(b.get(16)), "in_frames": ins, "out_frames": outs,
                         "in_errors": number(b.get(14)), "out_errors": number(b.get(20)), "in_discards": number(b.get(13)), "out_discards": number(b.get(19)),
                         "alignment": number(e.get(2)), "crc": number(e.get(3)), "collisions": number(e.get(4)), "late": number(e.get(8))}
    return out


KEYS = ("in", "out", "in_frames", "out_frames", "in_errors", "out_errors", "in_discards", "out_discards", "alignment", "crc", "collisions", "late")


def rates(before: dict[int, dict], after: dict[int, dict], seconds: float) -> dict[int, dict]:
    """What happened between two readings. A 32 bit counter that went round is put right; one that was cleared is left out."""
    out = {}
    for i, b in after.items():
        a = before.get(i)
        if not a:
            continue
        d = {}
        for k in KEYS:
            n = b[k] - a[k]
            if n < 0:
                n = n + (1 << 32) if not b["wide"] and a[k] > 1 << 31 else 0
            d[k] = n
        out[i] = {**d, "seconds": seconds, "in_bits": d["in"] * 8 / seconds, "out_bits": d["out"] * 8 / seconds}
    return out


async def ports(c: Client) -> list[dict]:
    basic, more = await c.table(IF, 2, 3, 4, 5, 6, 7, 8, 9), await c.table(IFX, 1, 15, 18)
    duplex = await c.walk(ETHER + ".19")
    out = []
    for row, b in basic.items():
        if not row.isdigit():
            continue
        x = more.get(row, {})
        fast = number(x.get(15)) or number(b.get(5)) // 1_000_000
        out.append({"index": int(row), "name": text(x.get(1)) or text(b.get(2)) or row, "about": text(b.get(2)), "label": text(x.get(18)), "type": number(b.get(3)), "mtu": number(b.get(4)), "mac": mac(b.get(6)), "enabled": b.get(7) == 1,
                    "up": b.get(8) == 1, "state": STATES.get(b.get(8), "Not known") if b.get(7) == 1 else "Turned off", "speed": fast if b.get(8) == 1 else None, "duplex": {2: "half", 3: "full"}.get(duplex.get(row)), "changed": number(b.get(9)) // 100,
                    "real": number(b.get(3)) in PHYSICAL, "vlan": None, "vlans": [], "poe": None, "stp": "", "devices": [], "neighbours": [], "rate": None, "total": None, "problems": []})
    return sorted(out, key=lambda p: p["index"])


def bits_set(v) -> set[int]:
    """Port numbers from a list of bits, the first one being port 1."""
    return {i * 8 + n + 1 for i, byte in enumerate(v if isinstance(v, bytes) else b"") for n in range(8) if byte & 0x80 >> n}


async def learned(c: Client) -> tuple[list[dict], dict[int, int]]:
    """MAC addresses the switch has learned: [{"mac", "vlan", "port" (interface index)}], and which bridge port is which interface."""
    bridge = {int(k): number(v) for k, v in (await c.walk(BRIDGE_PORT)).items() if k.isdigit()}
    out = []
    by_vlan = await c.table(QFDB, 2, 3)
    for row, v in by_vlan.items():
        p = [int(x) for x in row.split(".")]
        if len(p) == 7 and v.get(3) != 4 and v.get(2):               # 4 is one of the switch's own
            out.append({"mac": bytes(x & 255 for x in p[1:]).hex(":"), "vlan": p[0], "port": bridge.get(number(v[2]), number(v[2]))})
    if not out:
        for row, v in (await c.table(FDB, 2, 3)).items():
            p = [int(x) for x in row.split(".")]
            if len(p) == 6 and v.get(3) != 4 and v.get(2):
                out.append({"mac": bytes(x & 255 for x in p).hex(":"), "vlan": None, "port": bridge.get(number(v[2]), number(v[2]))})
    return out, bridge


async def neighbours(c: Client) -> list[dict]:
    """Who the switch hears next to it, with LLDP and with CDP: [{"port" (name or index), "name", "far_port", "about", "address", "mac"}]"""
    out = []
    here = await c.table(LLDP_LOCAL, 2, 3, 4)
    addresses = {}
    for row in await c.walk(LLDP_ADDR):
        p = row.split(".")
        if len(p) == 9 and p[3:5] == ["1", "4"]:
            addresses[".".join(p[:3])] = ".".join(p[5:])
    for row, v in (await c.table(LLDP_FAR, 4, 5, 6, 7, 8, 9, 10)).items():
        p = row.split(".")
        if len(p) != 3:
            continue
        mine = here.get(p[1], {})
        chassis, far = v.get(5), v.get(7)
        out.append({"number": int(p[1]), "port": text(mine.get(3)) if mine.get(2) != 3 else mac(mine.get(3)), "port_about": text(mine.get(4)), "name": text(v.get(9)), "about": text(v.get(10)), "mac": mac(chassis) if number(v.get(4)) == 4 else "",
                    "far_port": text(v.get(8)) or (mac(far) if number(v.get(6)) == 3 else text(far)), "address": addresses.get(row, ""), "with": "LLDP"})
    for row, v in (await c.table(CDP, 4, 6, 7, 8)).items():
        p = row.split(".")
        address = v.get(4)
        out.append({"number": None, "index": int(p[0]), "port": "", "port_about": "", "name": text(v.get(6)), "about": text(v.get(8)), "mac": "", "far_port": text(v.get(7)), "address": ".".join(map(str, address)) if isinstance(address, bytes) and len(address) == 4 else "", "with": "CDP"})
    return out


async def arp(c: Client) -> dict[str, str]:
    """MAC address: IP address, as a router knows them."""
    out = {}
    for row, v in (await c.walk(ARP)).items():
        p = row.split(".")
        if len(p) == 5 and mac(v):
            out[mac(v)] = ".".join(p[1:])
    return out


async def power(c: Client, by_bridge: dict[int, int]) -> tuple[dict[int, dict], dict | None]:
    """PoE by port number, and the whole budget."""
    each = {}
    for row, v in (await c.table(POE, 3, 6, 10)).items():
        p = row.split(".")
        if len(p) == 2:
            state = {1: "Off", 2: "Waiting", 3: "On", 4: "Fault", 5: "Test", 6: "Fault"}.get(v.get(6), "")
            each[int(p[1])] = {"state": state, "class": number(v.get(10)) - 1 if v.get(6) == 3 and v.get(10) else None}
    main = next(iter((await c.table(POE_MAIN, 2, 3, 4)).values()), None)
    return each, {"watts": number(main.get(2)), "used": number(main.get(4)), "ok": main.get(3) == 1} if main else None


def label_ports(found: list[dict], near: list[dict], macs: list[dict], ips: dict[str, str], names: dict[str, str]) -> None:
    """Put neighbours and devices on their ports."""
    by = {p["index"]: p for p in found}
    real = [p for p in found if p["real"]]
    for n in near:
        p = by.get(n.get("index")) or next((p for p in found if n["port"] and n["port"].lower() in (p["name"].lower(), p["about"].lower(), p["label"].lower(), p["mac"])), None) or \
            next((p for p in found if n["port_about"] and n["port_about"].lower() in (p["name"].lower(), p["about"].lower(), p["label"].lower())), None) or by.get(n["number"]) or \
            (real[n["number"] - 1] if n["number"] and n["number"] <= len(real) else None)
        if p and not any(o["name"] == n["name"] and o["far_port"] == n["far_port"] for o in p["neighbours"]):
            p["neighbours"].append({k: n[k] for k in ("name", "far_port", "about", "address", "mac", "with")})
    seen = set()
    for m in macs:
        p = by.get(m["port"])
        if p and (m["mac"], p["index"]) not in seen and len(p["devices"]) < 300:
            seen.add((m["mac"], p["index"]))
            ip = ips.get(m["mac"], "")
            p["devices"].append({"mac": m["mac"], "vlan": m["vlan"], "ip": ip, "name": names.get(m["mac"], ""), "maker": oui.maker(m["mac"])})


def problems(p: dict, up: int) -> list[dict]:
    """What is wrong with one port: [{"tone", "says", "do"}]"""
    out, r, t = [], p["rate"], p["total"] or {}
    if p["up"] and p["duplex"] == "half":
        out.append({"tone": "bad", "says": "It runs at half duplex.", "do": "One end has a fixed speed and the other is on automatic. Set both the same."})
    if p["up"] and p["speed"] in (10, 100) and p["real"]:
        out.append({"tone": "warn", "says": f"It runs at {speed_text(p['speed'])}.", "do": "Normal for a small device. For a computer or an access point, a pair in the cable is broken."})
    if r and p["speed"]:
        use = 100 * max(r["in_bits"], r["out_bits"]) / (p["speed"] * 1e6)
        if use > LIMITS["use"]:
            out.append({"tone": "warn", "says": f"It is {use:.0f} % full.", "do": "A faster port, or a second one beside it, gives it room."})
        spoilt = r["in_errors"] + r["crc"] + r["alignment"]
        if spoilt:
            out.append({"tone": "bad", "says": f"{spoilt} damaged frames came in during {r['seconds']:.0f} seconds.", "do": "Change the cable on this port, then look at the plug and the device."})
        elif t.get("in_errors", 0) + t.get("crc", 0) > 100:
            out.append({"tone": "warn", "says": f"{t['in_errors'] or t['crc']:,} damaged frames since it started. None just now.", "do": "Look again in an hour. If the number grows, change the cable."})
        frames, dropped = r["out_frames"] + r["in_frames"], r["out_discards"] + r["in_discards"]
        if dropped and dropped * 1e6 / max(1, frames) > LIMITS["discards"]:
            out.append({"tone": "warn", "says": f"{dropped} frames were thrown away in {r['seconds']:.0f} seconds.", "do": "More comes in than this port can pass on, usually a fast port feeding a slow one."})
        if r["late"]:
            out.append({"tone": "bad", "says": "Late collisions.", "do": "The two ends do not agree on the duplex setting."})
    if p["poe"] and p["poe"]["state"] == "Fault":
        out.append({"tone": "bad", "says": "PoE reports a fault.", "do": "A short in the cable, or a device that asks for more than the port gives."})
    if p["stp"] == "Broken":
        out.append({"tone": "bad", "says": "Spanning tree calls this port broken.", "do": "Look at the switch's log."})
    if up and p["up"] and 0 < p["changed"] and up - p["changed"] < 300 and up > 900:
        out.append({"tone": "warn", "says": f"The link came up {duration(up - p['changed'])} ago.", "do": "If nobody touched it, watch it: a loose plug does this."})
    return out


async def read(host: str, login: dict, names: dict[str, str] | None = None, tell=None, gap: float = 6.0, port: int = 161) -> dict:
    """The whole device. gap: seconds between the two readings of the counters that the rates come from."""
    names, tell = names or {}, tell or (lambda text_: None)
    async with Client(host, login, port) as c:
        tell("Asking who it is")
        out = {"host": host, "t": time.time(), **await about(c)}
        first, t0 = await counters(c), time.monotonic()
        tell("Reading the ports")
        found = await ports(c)
        tell("Reading which devices it knows")
        near = await neighbours(c)
        macs, bridge = await learned(c)
        ips = await arp(c)
        each, budget = await power(c, bridge)
        pvid, stp = await c.walk(PVID), await c.walk(STP + ".15.1.3")
        plain, tagged, vlan_names = await c.walk(VLAN_PLAIN), await c.walk(VLAN_OUT), await c.walk(VLAN_NAMES)
        loads = [number(v) for v in (await c.walk(CPU, 64)).values()]
        root, changes = await c.get(STP + ".5.0", STP + ".4.0")
        tell("Watching the ports for a few seconds")
        await asyncio.sleep(max(0.5, gap - (time.monotonic() - t0)))
        second, took = await counters(c), time.monotonic() - t0
    moved = rates(first, second, took)
    by = {p["index"]: p for p in found}
    label_ports(found, near, macs, ips, names)
    by_bridge = {b: by[i] for b, i in bridge.items() if i in by}
    for b, p in by_bridge.items():
        p["vlan"] = number(pvid.get(str(b))) or None
        p["stp"] = STP_STATES.get(stp.get(str(b)), "")
    for row, v in tagged.items():
        vlan = int(row.split(".")[-1])
        bare = bits_set(plain.get(row))
        for b in bits_set(v):
            if b in by_bridge:
                by_bridge[b]["vlans"].append([vlan, b not in bare])
    real = [p for p in found if p["real"]]
    for n, p in each.items():
        at = by.get(n) if n in by and by[n]["real"] else by_bridge.get(n) or (real[n - 1] if 0 < n <= len(real) else None)
        if at:
            at["poe"] = p
    for p in found:
        p["rate"], p["total"] = moved.get(p["index"]), second.get(p["index"])
        p["problems"] = problems(p, out["up"])
        p["devices"].sort(key=lambda d: (not d["name"], d["name"].lower(), d["mac"]))
    wrong = [{"port": p["name"], "index": p["index"], **w} for p in found for w in p["problems"]]
    if loads and sum(loads) / len(loads) > 85:
        wrong.append({"port": "", "index": None, "tone": "warn", "says": f"Its processor is {sum(loads) / len(loads):.0f} % busy.", "do": "A loop or a flood of broadcasts does this. Capture on one of its ports."})
    if budget and budget["watts"] and budget["used"] > 0.9 * budget["watts"]:
        wrong.append({"port": "", "index": None, "tone": "warn", "says": f"PoE uses {budget['used']} of {budget['watts']} W.", "do": "The next device may not get power."})
    if out["up"] < 900:
        wrong.append({"port": "", "index": None, "tone": "warn", "says": f"It started {duration(out['up'])} ago.", "do": "If nobody restarted it, look at its power."})
    return {**out, "ports": found, "problems": sorted(wrong, key=lambda w: w["tone"] != "bad"), "poe": budget, "cpu": round(sum(loads) / len(loads)) if loads else None, "vlans": [[int(k), text(v)] for k, v in vlan_names.items() if k.isdigit()],
            "root": root[2:].hex(":") if isinstance(root, bytes) and len(root) == 8 else "", "changes": number(changes) if changes is not None else None, "arp": ips}


# Across devices ------------------------------------------------------------------------------------------------


def uplink(p: dict) -> bool:
    """A port that leads to another switch rather than to a device."""
    return any(n["name"] or n["address"] for n in p["neighbours"]) and len(p["devices"]) != 1 or len(p["devices"]) > 8


def where(devices: list[dict], address: str) -> list[dict]:
    """The switch ports a MAC address was learned on, the one it is really plugged into first."""
    out = []
    for d in devices:
        for p in d["ports"]:
            if p["real"] and any(m["mac"] == address for m in p["devices"]):
                out.append({"host": d["host"], "switch": d["name"] or d["host"], "port": p["name"], "label": p["label"], "vlan": next(m["vlan"] for m in p["devices"] if m["mac"] == address), "others": len(p["devices"]) - 1, "speed": p["speed"], "direct": not uplink(p)})
    return sorted(out, key=lambda w: (not w["direct"], w["others"]))


def graph(devices: list[dict]) -> dict:
    """Which device hangs on which: {"nodes": [...], "links": [...]} for the map."""
    nodes, links, by_name = {}, {}, {}
    for d in devices:
        nodes[d["host"]] = {"id": d["host"], "name": d["name"] or d["host"], "kind": d["kind"], "read": True, "problems": len(d["problems"]), "address": d["host"]}
        by_name[d["name"].lower()] = by_name[d["host"]] = d["host"]
        for p in d["ports"]:
            if p["mac"]:
                by_name.setdefault(p["mac"], d["host"])
    for d in devices:
        for p in d["ports"]:
            for n in p["neighbours"]:
                far = by_name.get(n["address"]) or by_name.get(n["name"].lower() or "-") or by_name.get(n["mac"] or "-")
                if not far:
                    far = n["address"] or n["mac"] or n["name"]
                    if not far:
                        continue
                    nodes.setdefault(far, {"id": far, "name": n["name"] or n["address"] or n["mac"], "kind": "", "read": False, "problems": 0, "address": n["address"], "about": n["about"][:80]})
                if far == d["host"]:
                    continue
                key = tuple(sorted((d["host"], far)))
                link = links.setdefault(key, {"a": key[0], "b": key[1], "ports": {}, "speed": p["speed"], "tone": ""})
                link["ports"][d["host"]] = p["name"]
                link["ports"].setdefault(far, n["far_port"])
                if any(w["tone"] == "bad" for w in p["problems"]):
                    link["tone"] = "bad"
    return {"nodes": list(nodes.values()), "links": list(links.values())}


def path(devices: list[dict], a: str, b: str) -> list[dict] | None:
    """The switches between two MAC addresses, with the ports in and out of each. None when either was not seen."""
    start, end = where(devices, a), where(devices, b)
    if not start or not end:
        return None
    links = graph(devices)["links"]
    near: dict[str, list] = {}
    for k in links:
        near.setdefault(k["a"], []).append((k["b"], k))
        near.setdefault(k["b"], []).append((k["a"], k))
    came: dict[str, tuple | None] = {start[0]["host"]: None}
    queue = [start[0]["host"]]
    while queue and end[0]["host"] not in came:
        at = queue.pop(0)
        for other, k in near.get(at, []):
            if other not in came:
                came[other] = (at, k)
                queue.append(other)
    if end[0]["host"] not in came:
        return None
    by = {d["host"]: d for d in devices}
    chain, at, out_port = [], end[0]["host"], end[0]["port"]
    while True:
        step = came[at]
        in_port = start[0]["port"] if step is None else step[1]["ports"].get(at, "")
        d = by.get(at)
        wrong = [w["says"] for p in (d["ports"] if d else []) if p["name"] in (in_port, out_port) for w in p["problems"]]
        chain.append({"host": at, "name": d["name"] or at if d else at, "in": in_port, "out": out_port, "problems": wrong})
        if step is None:
            return chain[::-1]
        out_port, at = step[1]["ports"].get(step[0], ""), step[0]


async def discover(hosts: list[str], logins: list[dict], most_hops: int = 0) -> list[tuple[str, dict]]:
    """Which of these answer SNMP, and with which login. One small question each."""
    gate = asyncio.Semaphore(48)

    async def one(host: str) -> tuple[str, dict] | None:
        for login in logins:
            async with gate:
                try:
                    async with Client(host, login, timeout=0.8, tries=2) as c:
                        if (await c.get("1.3.6.1.2.1.1.2.0"))[0] is not None:
                            return host, login
                except SnmpError:
                    continue
        return None
    got = await asyncio.gather(*(one(h) for h in hosts))
    return sorted((g for g in got if g), key=lambda g: int(ipaddress.IPv4Address(g[0])))


# The logins -----------------------------------------------------------------------------------------------------


def clean_login(raw: dict, old: dict | None = None) -> dict:
    """A login from the page. A password that was left empty is the one that is kept already."""
    old = old or {}

    def words(key: str, most: int, least: int = 1) -> str:
        v = raw.get(key) or old.get(key) or ""
        if not isinstance(v, str) or not least <= len(v) <= most or not v.isprintable():
            raise SnmpError({"community": "Type the community, 64 characters at most.", "user": "Type the user name.", "auth_password": "The authentication password has at least 8 characters.", "privacy_password": "The privacy password has at least 8 characters."}[key])
        return v
    version = raw.get("version")
    name = " ".join(str(raw.get("name") or "").split())[:40]
    if version in ("1", "2c"):
        return {"name": name or f"Version {version}", "version": version, "community": words("community", 64)}
    if version != "3":
        raise SnmpError("Choose the version from the list.")
    out = {"name": name or "Version 3", "version": "3", "user": words("user", 32)}
    if raw.get("auth"):
        if raw["auth"] not in snmp.AUTHS:
            raise SnmpError("Choose the authentication from the list.")
        out.update(auth=raw["auth"], auth_password=words("auth_password", 64, 8))
    if raw.get("privacy"):
        if raw["privacy"] != "AES" or not raw.get("auth"):
            raise SnmpError("Privacy is AES, and needs authentication.")
        out.update(privacy="AES", privacy_password=words("privacy_password", 64, 8))
    return out


def shown(login: dict) -> dict:
    """A login without what is secret in it."""
    return {k: v for k, v in login.items() if k not in ("community", "auth_password", "privacy_password")}
