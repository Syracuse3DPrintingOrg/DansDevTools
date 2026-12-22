"""Listening on the wire: which switch port this is, which VLANs are on it, and who answers for an address.

Needs CAP_NET_RAW, which the unit gives it. Without it `ok` is False and the
pages say what they cannot show. The socket that is always open carries a
filter in the kernel, so on a busy network the tool still wakes a few times a
second at most. Nothing here takes the link down.
"""

from __future__ import annotations

import asyncio
import secrets
import time

from . import wire


class Ear:
    def __init__(self, on_arp=None, clock=time.time) -> None:
        self.on_arp = on_arp or (lambda ip, mac: None)
        self.clock = clock
        self.iface, self.mac, self.ok, self.why = "", b"", False, ""
        self.sock = self.tags = None
        self.since = 0.0                                  # when this plug-in began to be listened to
        self.neighbours: dict[tuple[str, str], dict] = {}
        self.vlans: dict[int, dict] = {}
        self.vlans_since = 0.0
        self.arp_waits: list[tuple[str, dict[str, None]]] = []
        self.blinking: asyncio.Task | None = None
        self.blink_until = 0.0

    # The sockets --------------------------------------------------------------------------

    def open(self, iface: str, mac: str) -> None:
        self.close()
        self.iface, self.ok, self.why = iface, False, ""
        self.forget()
        try:
            self.mac = wire.mac_bytes(mac)
            self.sock = wire.open_raw(iface, wire.HEAR, (wire.LLDP_MAC, wire.CDP_MAC, bytes.fromhex("0180c2000003"),
                                                         bytes.fromhex("0180c2000000")))
        except PermissionError:
            self.why = "This device does not let the tool listen on the wire. Install it again from the DDT console."
            return
        except (OSError, ValueError):
            self.why = "The network port cannot be listened on right now."
            return
        self.ok = True
        asyncio.get_running_loop().add_reader(self.sock.fileno(), self._read)

    def close(self) -> None:
        self.stop_blink()
        self.listen_vlans(False)
        if self.sock:
            asyncio.get_running_loop().remove_reader(self.sock.fileno())
            self.sock.close()
            self.sock = None

    def forget(self) -> None:
        """A new cable or a new port: what was heard belongs to the old one."""
        self.neighbours.clear()
        self.vlans.clear()
        self.since = self.vlans_since = self.clock()

    def _read(self) -> None:
        for _ in range(64):
            try:
                frame, vlan, kind = wire.receive(self.sock)
            except (BlockingIOError, InterruptedError):
                return
            except OSError:                               # the port went away; the watcher opens it again
                return
            if kind != 4:                                 # not a frame of our own going out
                self.heard(frame, vlan)

    def heard(self, frame: bytes, vlan: int | None = None) -> None:
        if len(frame) < 14 or vlan:                       # another VLAN's devices are not on this network
            return
        kind = frame[12:14]
        if kind == b"\x08\x06":
            got = wire.parse_arp(frame)
            if got:
                for ip, macs in self.arp_waits:
                    if got["ip"] == ip:
                        macs[got["mac"]] = None
                if got["ip"] != "0.0.0.0":  # noqa: S104 (an address probe, not a bind)
                    self.on_arp(got["ip"], got["mac"])
            return
        n = wire.parse_lldp(frame) if kind == b"\x88\xcc" else wire.parse_cdp(frame)
        if n and n["mac"] != wire.mac_text(self.mac):
            now = self.clock()
            key = (n["protocol"], n["chassis"] or n["mac"])
            if key in self.neighbours or len(self.neighbours) < 32:
                n["first"] = self.neighbours.get(key, {}).get("first", now)
                self.neighbours[key] = {**n, "seen": now}

    # Which port ----------------------------------------------------------------------------

    def current(self) -> list[dict]:
        """Who has introduced itself on this cable and not gone quiet, switches first, LLDP before CDP."""
        now = self.clock()
        live = [n for n in self.neighbours.values() if now - n["seen"] <= max(30, min(n["ttl"], 600))]
        return sorted(live, key=lambda n: (not is_switch(n), n["protocol"] != "LLDP", n["first"]))

    def listen_vlans(self, on: bool) -> None:
        """Tagged frames come in the hundreds a second on some ports, so only while somebody looks."""
        if on and self.ok and not self.tags:
            try:
                self.tags = wire.open_raw(self.iface, wire.TAGGED)
            except OSError:
                return
            asyncio.get_running_loop().add_reader(self.tags.fileno(), self._read_tags)
        elif not on and self.tags:
            asyncio.get_running_loop().remove_reader(self.tags.fileno())
            self.tags.close()
            self.tags = None

    def _read_tags(self) -> None:
        for _ in range(256):
            try:
                _frame, vlan, kind = wire.receive(self.tags)
            except OSError:
                return
            if vlan and kind != 4:
                v = self.vlans.setdefault(vlan, {"id": vlan, "frames": 0, "seen": 0.0})
                v["frames"] += 1
                v["seen"] = self.clock()

    # Asking by ARP ---------------------------------------------------------------------------

    def send(self, frame: bytes) -> bool:
        try:
            self.sock.send(frame)
            return True
        except (OSError, AttributeError):
            return False

    async def who_has(self, ip: str, target: str, wait: float = 1.0, tries: int = 2) -> list[str]:
        """Every MAC address that answers for target. More than one is a conflict."""
        entry = (target, {})
        self.arp_waits.append(entry)
        try:
            for _ in range(tries):
                self.send(wire.arp_request(self.mac, ip, target))
                await asyncio.sleep(wait / tries)
        finally:
            self.arp_waits.remove(entry)
        return [m for m in entry[1] if m != wire.mac_text(self.mac)]

    async def sweep(self, ip: str, targets: list[str], rate: float = 300.0, macs: dict[str, str] | None = None) -> None:
        """Asks for each address once, spread out: everybody, or the device known to have it. Answers arrive through on_arp."""
        t0 = time.monotonic()
        for i, target in enumerate(targets):
            to = wire.mac_bytes(macs[target]) if macs else wire.BROADCAST
            self.send(wire.arp_request(self.mac, ip, target, to))
            ahead = i / rate - (time.monotonic() - t0)
            if ahead > 0.02:
                await asyncio.sleep(ahead)

    async def dhcp_servers(self, wait: float = 2.5) -> list[dict] | None:
        """Every DHCP server that makes an offer. None when it cannot be asked. No lease is taken."""
        if not self.ok:
            return None
        try:
            s = wire.open_raw(self.iface, wire.OFFERS)
        except OSError:
            return None
        found: dict[str, dict] = {}
        xid = secrets.randbits(32)
        try:
            loop = asyncio.get_running_loop()
            end = loop.time() + wait
            self.send(wire.dhcp_discover(self.mac, xid))
            while loop.time() < end:
                try:
                    frame, vlan, _kind = wire.receive(s)
                except BlockingIOError:
                    await asyncio.sleep(0.03)
                    continue
                except OSError:
                    break
                got = None if vlan else wire.parse_offer(frame, xid)
                if got:
                    found.setdefault(got["server"], got)
        finally:
            s.close()
        return list(found.values())

    # The port light ----------------------------------------------------------------------------

    def blink(self, seconds: float = 120.0) -> bool:
        """Three short flashes and a pause, again and again, from frames that light this port alone."""
        if not self.ok:
            return False
        self.blink_until = self.clock() + min(600.0, max(5.0, seconds))
        if not self.blinking or self.blinking.done():
            self.blinking = asyncio.get_running_loop().create_task(self._blink())
        return True

    def stop_blink(self) -> None:
        self.blink_until = 0.0
        if self.blinking:
            self.blinking.cancel()
            self.blinking = None

    async def _blink(self) -> None:
        frame = wire.blink_frame(self.mac)
        while self.clock() < self.blink_until:
            for _flash in range(3):
                for _ in range(16):                       # a light holds on at about 60 frames a second
                    if not self.send(frame):
                        return
                    await asyncio.sleep(0.016)
                await asyncio.sleep(0.25)
            await asyncio.sleep(0.9)

    def is_blinking(self) -> bool:
        return bool(self.blinking and not self.blinking.done() and self.clock() < self.blink_until)


def is_switch(n: dict) -> bool:
    return any(d in ("Switch", "Router") for d in n["does"])


def port_says(neighbours: list[dict], link_up: bool, ok: bool, why: str, waited: float, vlans: list[dict]) -> dict:
    """The large line on the Port page: {state, title, text, tone}."""
    if not link_up:
        return {"state": "down", "tone": "bad", "title": "No link",
                "text": "Plug a cable into this device. The switch then says which port it is in."}
    if not ok:
        return {"state": "off", "tone": "warn", "title": "Not listening", "text": why}
    if not neighbours:
        if waited < 65:
            return {"state": "wait", "tone": "", "title": "Listening for the switch",
                    "text": "A switch says which port this is every 30 seconds, some every 60."}
        return {"state": "silent", "tone": "warn", "title": "The switch does not say",
                "text": "It is an unmanaged switch, or LLDP and CDP are off on it. Blink the port light and look at the switch."}
    n = neighbours[0]
    if not is_switch(n):
        who = n["name"] or n["mac"]
        return {"state": "other", "tone": "warn", "title": f"No switch, but {who} is on this cable",
                "text": "A small switch in between passes its announcement on, and does not say which port this is."}
    port = n["port"]
    label = n["port_label"]
    where = n["name"] or n["address"] or n["chassis"]
    # A port's own number is what is printed on the switch; a MAC address in its place is not.
    title = label if (":" in port and label) or not port else port
    others = [x for x in neighbours[1:] if is_switch(x) and x["chassis"] != n["chassis"] and x["name"] != n["name"]]
    text = f"on {where}"
    if others:
        text += f". {len(others) + 1} switches are heard on this cable, so a small one without LLDP sits in between"
    return {"state": "ok", "tone": "warn" if others else "ok", "title": title, "text": text,
            "label": label if label and label.lower() != title.lower() else ""}
