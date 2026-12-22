"""Packets, kept in a file that Wireshark opens, and what is in them at a glance.

tcpdump does the taking, with a filter made here from fields that were checked. What the page shows, who talks to whom
and with what, is read from the file by the code below."""

from __future__ import annotations

import asyncio
import collections
import ctypes
import ipaddress
import re
import shutil
import socket
import struct
import time
from pathlib import Path

from . import wire

IDENT = re.compile(r"^\d{8}-\d{6}-[A-Za-z0-9_.-]{1,15}$")
SIZES = {1: "1 MB", 10: "10 MB", 100: "100 MB", 500: "500 MB"}
SLICES = (0, 64, 128, 256)
KEEP, KEEP_BYTES, KEEP_FREE = 30, 1 << 30, 1 << 30
PROTOCOLS = {"": "Everything", "arp": "ARP", "icmp": "Ping (ICMP)", "tcp": "TCP", "udp": "UDP", "dns": "DNS", "dhcp": "DHCP", "http": "Web", "stp": "Spanning tree", "lldp": "LLDP and CDP", "ip6": "IPv6", "eapol": "802.1X", "multicast": "Broadcast and multicast"}
FILTERS = {"arp": "arp", "icmp": "(icmp or icmp6)", "tcp": "tcp", "udp": "udp", "dns": "port 53", "dhcp": "(port 67 or port 68)", "http": "(tcp port 80 or tcp port 443 or tcp port 8080)", "stp": "stp", "ip6": "ip6",
           "lldp": "(ether proto 0x88cc or ether host 01:00:0c:cc:cc:cc)", "eapol": "ether proto 0x888e", "multicast": "ether multicast"}
PORTS = {20: "FTP", 21: "FTP", 22: "SSH", 23: "Telnet", 25: "Mail", 53: "DNS", 67: "DHCP", 68: "DHCP", 80: "HTTP", 123: "NTP", 137: "NetBIOS", 138: "NetBIOS", 161: "SNMP", 443: "HTTPS", 445: "Windows files", 502: "Modbus", 554: "RTSP",
         1883: "MQTT", 1900: "UPnP", 3389: "Remote desktop", 5060: "SIP", 5201: "iperf3", 5353: "mDNS", 8080: "HTTP", 8443: "HTTPS", 8883: "MQTT", 9100: "Printing"}


class BadFilter(ValueError):
    """What to tell the person."""


def expression(f: dict) -> str:
    """tcpdump's filter from the page's fields. Every part is made here: nothing typed goes in as it is."""
    parts = []
    if f.get("host"):
        text = str(f["host"]).strip()
        try:
            net = ipaddress.ip_network(text, strict=False)
            parts.append(f"host {net.network_address}" if net.num_addresses == 1 else f"net {net}")
        except ValueError:
            try:
                parts.append(f"ether host {wire.mac_text(wire.mac_bytes(text))}")
            except ValueError:
                raise BadFilter("Type an IP address, a network such as 192.0.2.0/24, or a MAC address.") from None
    if f.get("port") not in (None, "", 0):
        if isinstance(f["port"], bool) or not isinstance(f["port"], int) or not 1 <= f["port"] <= 65535:
            raise BadFilter("A port is a number from 1 to 65535.")
        parts.append(f"port {f['port']}")
    kind = f.get("protocol") or ""
    if kind not in PROTOCOLS:
        raise BadFilter("Choose the protocol from the list.")
    if kind:
        parts.append(FILTERS[kind])
    if f.get("without"):
        try:
            parts.append(f"not host {ipaddress.ip_address(str(f['without']))}")
        except ValueError:
            raise BadFilter("Leave out one IP address.") from None
    text = " and ".join(parts)
    if f.get("vlan") not in (None, "", 0):
        if isinstance(f["vlan"], bool) or not isinstance(f["vlan"], int) or not 1 <= f["vlan"] <= 4094:
            raise BadFilter("A VLAN is a number from 1 to 4094.")
        text = f"vlan {f['vlan']}" + (f" and {text}" if text else "")          # what follows is looked for behind the tag
    return text


class Capture:
    """One capture at a time on a port. keep(cap): run in the child before tcpdump starts, to hand it the right to listen."""

    def __init__(self, folder: Path, rights=None) -> None:
        self.folder, self.rights = folder, rights
        self.proc: asyncio.subprocess.Process | None = None
        self.now: dict | None = None
        self.task: asyncio.Task | None = None

    @staticmethod
    def program() -> str | None:
        return shutil.which("tcpdump", path="/usr/sbin:/usr/bin:/sbin:/bin")

    def running(self) -> bool:
        return bool(self.proc and self.proc.returncode is None)

    async def start(self, iface: str, body: dict) -> dict:
        if self.running():
            raise BadFilter("A capture is running on this port already.")
        program = self.program()
        if not program:
            raise BadFilter("The tcpdump program is not on this device. Install the tool again from the DDT console.")
        size, cut = body.get("size", 10), body.get("slice", 0)
        if size not in SIZES or cut not in SLICES:
            raise BadFilter("Choose the size from the list.")
        seconds = body.get("seconds", 0)
        if isinstance(seconds, bool) or not isinstance(seconds, int) or not 0 <= seconds <= 86400:
            raise BadFilter("A capture runs for a day at most.")
        what = expression(body)
        self.folder.mkdir(parents=True, exist_ok=True)
        make_room(self.folder, size << 20)
        ident = time.strftime("%Y%m%d-%H%M%S-") + iface
        path = self.folder / f"{ident}.pcap"
        self.proc = await asyncio.create_subprocess_exec(
            program, "-i", iface, "-n", "-U", "-w", str(path), *(["-s", str(cut)] if cut else []), *(["--", what] if what else []), stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE, env={"PATH": "/usr/sbin:/usr/bin", "LC_ALL": "C"}, preexec_fn=self.rights)
        self.now = {"id": ident, "iface": iface, "t": time.time(), "filter": what, "size": size, "seconds": seconds, "why": ""}
        await asyncio.sleep(0.25)
        if self.proc.returncode is not None:
            said = (await self.proc.stderr.read(2000)).decode("utf-8", "replace")
            path.unlink(missing_ok=True)
            self.now = None
            raise BadFilter("This device does not let the tool listen on the port." if "permission" in said.lower() else "The capture did not start. Check the filter.")
        self.task = asyncio.get_running_loop().create_task(self._mind(path, size << 20, seconds))
        return self.view()

    async def _mind(self, path: Path, most: int, seconds: int) -> None:
        begin = time.monotonic()
        while self.running():
            await asyncio.sleep(0.5)
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            if size >= most or seconds and time.monotonic() - begin >= seconds or shutil.disk_usage(self.folder).free < KEEP_FREE // 2:
                self.now["why"] = "size" if size >= most else "time" if seconds and time.monotonic() - begin >= seconds else "disk"
                await self.stop()

    async def stop(self) -> None:
        if self.running():
            self.proc.terminate()
            try:
                await asyncio.wait_for(self.proc.wait(), 4)
            except asyncio.TimeoutError:
                self.proc.kill()
                await self.proc.wait()

    def view(self) -> dict | None:
        if not self.now:
            return None
        try:
            size = (self.folder / f"{self.now['id']}.pcap").stat().st_size
        except OSError:
            size = 0
        return {**self.now, "running": self.running(), "bytes": size, "for": round(time.time() - self.now["t"])}


def give_net_raw() -> None:
    """For a program that has to listen: the tool keeps this right out of every other one it starts."""
    libc = ctypes.CDLL(None)
    libc.prctl(47, 2, 13, 0, 0)                            # PR_CAP_AMBIENT_RAISE, CAP_NET_RAW


def make_room(folder: Path, want: int) -> None:
    if shutil.disk_usage(folder).free < KEEP_FREE + want:
        raise BadFilter("The device's storage is nearly full. Delete some captures or files first.")
    files = sorted(folder.glob("*.pcap"), key=lambda p: p.stat().st_mtime, reverse=True)
    total = want
    for n, path in enumerate(files):
        total += path.stat().st_size
        if n >= KEEP - 1 or total > KEEP_BYTES:
            path.unlink(missing_ok=True)


def listing(folder: Path) -> list[dict]:
    out = []
    for path in folder.glob("*.pcap") if folder.is_dir() else []:
        if IDENT.match(path.stem):
            st = path.stat()
            out.append({"id": path.stem, "iface": path.stem.split("-", 2)[2], "t": st.st_mtime, "bytes": st.st_size})
    return sorted(out, key=lambda c: c["id"], reverse=True)


def find(folder: Path, ident) -> Path:
    if not isinstance(ident, str) or not IDENT.match(ident) or not (folder / f"{ident}.pcap").is_file():
        raise BadFilter("That capture is not here any more.")
    return folder / f"{ident}.pcap"


# Reading one --------------------------------------------------------------------------------------------


def packets(path: Path, most: int = 400_000):
    """(time, length on the wire, the frame) from a pcap file."""
    with open(path, "rb") as f:
        head = f.read(24)
        if len(head) < 24:
            return
        way = {b"\xd4\xc3\xb2\xa1": ("<", 1e6), b"\xa1\xb2\xc3\xd4": (">", 1e6), b"\x4d\x3c\xb2\xa1": ("<", 1e9), b"\xa1\xb2\x3c\x4d": (">", 1e9)}.get(head[:4])
        if not way or struct.unpack(way[0] + "I", head[20:24])[0] & 0xFFFF != 1:
            return
        for _ in range(most):
            h = f.read(16)
            if len(h) < 16:
                return
            sec, part, kept, whole = struct.unpack(way[0] + "IIII", h)
            if kept > 262144:
                return
            data = f.read(kept)
            if len(data) < kept:
                return
            yield sec + part / way[1], whole, data


def read(frame: bytes) -> dict:
    """What one frame is: {"from", "to", "vlan", "protocol", "info"}. Nothing in it is trusted."""
    if len(frame) < 14:
        return {"from": "", "to": "", "vlan": None, "protocol": "Damaged", "info": ""}
    to, source, at, vlan = wire.mac_text(frame[:6]), wire.mac_text(frame[6:12]), 12, None
    kind = struct.unpack("!H", frame[12:14])[0]
    while kind in (0x8100, 0x88A8) and len(frame) >= at + 6:
        vlan, kind, at = struct.unpack("!H", frame[at + 2:at + 4])[0] & 0xFFF, struct.unpack("!H", frame[at + 4:at + 6])[0], at + 4
    body = frame[at + 2:]
    out = {"from": source, "to": to, "vlan": vlan, "protocol": f"0x{kind:04x}", "info": ""}
    if kind < 0x600:
        out["protocol"] = "Spanning tree" if body[:3] == b"\x42\x42\x03" else "CDP" if body[:8] == wire.CDP_SNAP else "LLC"
    elif kind == 0x0806:
        got = wire.parse_arp(frame[:12] + frame[at:])
        out["protocol"] = "ARP"
        if got:
            out.update({"from": got["ip"], "to": got["target"], "info": f"Who has {got['target']}?" if got["op"] == 1 else f"{got['ip']} is at {got['mac']}"})
    elif kind == 0x0800 and len(body) >= 20:
        ihl = (body[0] & 15) * 4
        out.update({"from": socket.inet_ntoa(body[12:16]), "to": socket.inet_ntoa(body[16:20])})
        out.update(_inner(body[9], body[ihl:], bool(struct.unpack("!H", body[6:8])[0] & 0x1FFF)))
    elif kind == 0x86DD and len(body) >= 40:
        out.update({"from": str(ipaddress.IPv6Address(body[8:24])), "to": str(ipaddress.IPv6Address(body[24:40]))})
        out.update(_inner(body[6], body[40:], False))
    else:
        out["protocol"] = {0x88CC: "LLDP", 0x888E: "802.1X", 0x8809: "LACP", 0x8863: "PPPoE", 0x8864: "PPPoE", 0x88B5: "Port light", 0x8892: "PROFINET", 0x88F7: "PTP", 0x8899: "Realtek"}.get(kind, out["protocol"])
    return out


def _inner(kind: int, body: bytes, piece: bool) -> dict:
    if piece:
        return {"protocol": "IP", "info": "A piece of a larger packet"}
    if kind in (6, 17) and len(body) >= 8:
        a, b = struct.unpack("!HH", body[:4])
        name = PORTS.get(b) or PORTS.get(a) or ("TCP" if kind == 6 else "UDP")
        info = f"{a} to {b}"
        if kind == 6 and len(body) >= 14:
            flags = [n for bit, n in ((2, "SYN"), (1, "FIN"), (4, "RST"), (16, "ACK")) if body[13] & bit]
            info += f", {' '.join(flags)}" if flags != ["ACK"] else ""
        return {"protocol": name, "info": info, "ports": (a, b), "flags": body[13] if kind == 6 and len(body) >= 14 else 0}
    if kind == 1 and body:
        return {"protocol": "ICMP", "info": {0: "Ping answer", 3: "Cannot be reached", 5: "Use another router", 8: "Ping", 11: "Went too far"}.get(body[0], f"Type {body[0]}")}
    if kind == 58 and body:
        return {"protocol": "ICMPv6", "info": {128: "Ping", 129: "Ping answer", 133: "Asks for a router", 134: "A router introduces itself", 135: "Who has it?", 136: "It is here"}.get(body[0], f"Type {body[0]}")}
    return {"protocol": {2: "IGMP", 47: "GRE", 50: "IPsec", 51: "IPsec", 89: "OSPF", 112: "VRRP", 103: "PIM"}.get(kind, f"IP {kind}"), "info": ""}


def summary(path: Path) -> dict:
    """Who talks to whom, with what, and what stands out."""
    n = size = resets = 0
    first = last = None
    protocols, talkers, pairs, vlans, seconds = (collections.Counter() for _ in range(5))
    counts = collections.Counter()
    everybody = 0
    for t, whole, frame in packets(path):
        n, size = n + 1, size + whole
        first = t if first is None else first
        last = t
        r = read(frame)
        protocols[r["protocol"]] += whole
        counts[r["protocol"]] += 1
        talkers[r["from"]] += whole
        pairs[tuple(sorted((r["from"], r["to"])))] += whole
        if r["vlan"] is not None:
            vlans[r["vlan"]] += 1
        everybody += bool(frame and frame[0] & 1)
        resets += bool(r.get("flags", 0) & 4)
        if first is not None and len(seconds) < 3600:
            seconds[int(t - first)] += whole
    took = max(0.001, (last or 0) - (first or 0))
    says = []
    if n and everybody / n > 0.5 and n > 100:
        says.append(f"{100 * everybody // n} % of the frames are sent to everybody.")
    if resets > 20 and resets > n / 50:
        says.append(f"{resets} connections were cut off (RST): something refuses or closes them.")
    top = lambda c, k: [[str(a), b] for a, b in c.most_common(k)]  # noqa: E731
    return {"packets": n, "bytes": size, "seconds": round(took, 3), "start": first, "rate": size * 8 / took if n > 1 else 0, "protocols": [[p, b, counts[p]] for p, b in protocols.most_common(12)], "talkers": top(talkers, 12),
            "pairs": [[a, b, v] for (a, b), v in pairs.most_common(12)], "vlans": sorted(vlans.items()), "everybody": everybody, "says": " ".join(says), "line": [seconds[i] * 8 for i in range(int(took) + 1)][:3600] if n else []}


def rows(path: Path, start: int = 0, count: int = 200, find_: str = "") -> dict:
    """A stretch of the packets, one line each."""
    out, n, matched, first = [], 0, 0, None
    want = find_.lower()
    for t, whole, frame in packets(path):
        first = t if first is None else first
        n += 1
        r = read(frame)
        if want and want not in f"{r['from']} {r['to']} {r['protocol']} {r['info']} {r['vlan'] or ''}".lower():
            continue
        matched += 1
        if start < matched <= start + count:
            out.append([n, round(t - first, 6), r["from"], r["to"], r["protocol"], whole, (f"VLAN {r['vlan']}. " if r["vlan"] is not None else "") + r["info"]])
    return {"rows": out, "matched": matched, "packets": n}


def one(path: Path, number: int) -> dict:
    """One packet, with its bytes."""
    for n, (t, whole, frame) in enumerate(packets(path), 1):
        if n == number:
            r = read(frame)
            lines = [f"{i:04x}  {frame[i:i + 16].hex(' '):<47}  {''.join(chr(b) if 32 <= b < 127 else '.' for b in frame[i:i + 16])}" for i in range(0, min(len(frame), 4096), 16)]
            return {"n": n, "t": t, "length": whole, "bytes": "\n".join(lines), "facts": [["From", r["from"]], ["To", r["to"]], ["MAC Addresses", f"{wire.mac_text(frame[6:12])} to {wire.mac_text(frame[:6])}"], ["Protocol", r["protocol"]], ["VLAN", str(r["vlan"] or "")], ["What", r["info"]], ["Length", f"{whole} bytes"]]}
    raise BadFilter("There is no such packet.")
