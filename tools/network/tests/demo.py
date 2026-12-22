"""The tool on a made-up network: two USB adapters, two switches, a capture and some results. For looking at the pages
and for scripts/press_all.py, which presses everything.

    uv run python tests/demo.py [port]
"""

import asyncio
import struct
import sys
import tempfile
import time
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from network_tester import autotest, infra, omada, lab, perf, verdicts, wire  # noqa: E402
from network_tester.app import create_app  # noqa: E402

OWN, OWN_MAC, ROUTER = "192.0.2.5", "02:00:00:00:00:05", "192.0.2.1"
LINK = {"up": True, "present": True, "speed": 1000, "duplex": "full", "wifi": False, "mac": OWN_MAC, "changes": 1, "mtu": 1500}
ADAPTERS = [{"name": "enx020000000011", "mac": "02:00:00:00:00:11", "driver": "r8152", "up": True, "speed": "1000", "why_not": "", "usb": "0bda:8156", "product": "USB 2.5G LAN", "maker": "Example", "bus_speed": 5000, "socket": "2-1"},
            {"name": "enx020000000012", "mac": "02:00:00:00:00:12", "driver": "ax88179_178a", "up": False, "speed": "", "why_not": "", "usb": "0b95:1790", "product": "USB Gigabit", "maker": "Example", "bus_speed": 480, "socket": "1-2"}]


def switch(host: str, name: str, far: tuple[str, str, str], count: int, first: int) -> dict:
    ports = []
    for i in range(1, count + 1):
        up = i % 3 != 0
        fast = 100 if i == 4 else 1000
        rate = {k: 0 for k in infra.KEYS} | {"seconds": 6.0, "in_bits": 2.1e6 * i, "out_bits": 830e6 if i == 5 else 9e5 * i, "in_frames": 4000, "out_frames": 9000, "crc": 12 if i == 2 else 0}
        ports.append({"index": i, "name": f"gi1/0/{i}", "about": f"gigabitEthernet 1/0/{i}", "label": {1: "Uplink", 2: "Workshop"}.get(i, ""), "type": 6, "mtu": 1500, "mac": f"02:00:00:0{first}:00:{i:02x}", "enabled": True, "up": up, "state": "Up" if up else "Down", "speed": fast if up else None,
                      "duplex": "full" if up else None, "changed": 100, "real": True, "vlan": 10 if i % 2 else 20, "vlans": [[10, False], [20, True]] if i == 1 else [], "poe": {"state": "On", "class": 4} if i in (2, 5) else {"state": "Waiting", "class": None}, "stp": "Forwarding" if up else "Off",
                      "devices": [{"mac": f"02:00:00:0{first}:01:{i:02x}", "vlan": 10, "ip": f"192.0.2.{first * 20 + i}", "name": f"Camera {i}", "maker": ""}] if up and i > 1 else [], "neighbours": [{"name": far[0], "far_port": far[1], "about": "Example switch", "address": far[2], "mac": "", "with": "LLDP"}] if i == 1 else [],
                      "rate": rate if up else None, "total": {k: 1000 * i for k in infra.KEYS} | {"up": up, "wide": True, "crc": 40 if i == 2 else 0, "in_errors": 0}, "problems": []})
    for p in ports:
        p["problems"] = infra.problems(p, 900000)
    wrong = [{"port": p["name"], "index": p["index"], **w} for p in ports for w in p["problems"]]
    return {"host": host, "t": time.time() - 40, "name": name, "about": "Example 24-Port Managed Switch", "up": 900000, "contact": "", "place": "Rack 1", "kind": "Switch", "ports": ports, "problems": wrong, "poe": {"watts": 250, "used": 61, "ok": True}, "cpu": 14, "vlans": [[10, "Office"], [20, "Cameras"]], "root": "", "changes": 2, "arp": {}}


class Port:
    gone, since = False, time.time()

    def __init__(self, names: list[str]) -> None:
        self.names, self.joined, self.effects, self.test, self.cap = names, False, {}, None, None

    ident = property(lambda self: "+".join(self.names))

    def close(self) -> None:
        self.gone = True

    async def do(self, what: str, timeout: float = 15, **more) -> dict:
        a = {"ip": "192.0.2.77", "gateway": ROUTER, "subnet": "192.0.2.0/24", "mask": "255.255.255.0", "ip6": [], "gateway6": ""} if self.joined else {"ip": "", "gateway": "", "subnet": "", "mask": "", "ip6": [], "gateway6": ""}
        if what == "state":
            if len(self.names) == 2:
                return {"tap": True, "effects": self.effects, "ports": [{"iface": n, "link": LINK, "counters": {"rx_bytes": 123456789}} for n in self.names], "capture": self.cap, "test": None}
            return {"iface": self.names[0], "active": self.names[0], "link": LINK, "address": a, "dns": [ROUTER] if self.joined else [], "errors": {"damaged frames": 0}, "since": 60, "counters": {"rx_bytes": 1}, "neighbours": [], "lease": self.joined, "capture": self.cap, "test": self.test}
        if what in ("join", "address"):
            self.joined = True
            lease = {"ip": "192.0.2.77", "prefix": 24, "server": ROUTER, "server_mac": "02:00:00:00:00:01", "relay": "", "rows": [["Router", ROUTER], ["Lease", "1 day"]]}
            return {**await self.do("state"), "dhcp": {"ok": True, "stage": "", "lease": lease, "offer_ms": 12.0, "ack_ms": 8.0, "says": ""}, "servers": [ROUTER]}
        if what == "leave":
            self.joined = False
        if what == "cable":
            return {"can": True, "tone": "bad", "says": "Pair C: broken or not connected at 14 m.", "pairs": [{"pair": p, "says": "Good" if p != "C" else "Broken or not connected", "metres": 14.0 if p == "C" else None, "ok": p != "C"} for p in "ABCD"]}
        if what == "worse":
            self.effects = more
        if what == "ping":
            return {"avg": 0.4}
        if what == "autotest":
            self.test = {**RESULT, "t": time.time(), "running": False}
        if what == "capture":
            self.cap = {"id": f"20261201-100000-{self.names[0]}"[:31], "iface": self.names[0], "t": time.time(), "filter": "", "size": 10, "seconds": 0, "why": "", "running": True, "bytes": 90000, "for": 12}
        if what == "capture_stop":
            self.cap = None
        return {}


class Omada:
    """A controller with two switches: this tester hangs on port 1 of the second, which hangs on port 8 of the first."""
    asked: list = []
    answer = {"port": 3, "state": 1, "length": 14, "stateList": [0, 0, 1, 0], "lengthList": [31, 31, 14, 31]}

    def __init__(self, login: dict) -> None:
        self.login, self.print = login, login.get("print") or "ab" * 32
        if login["password"] == "wrong":
            raise omada.OmadaError("The controller refuses this user name or password.")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def switches(self) -> list[dict]:
        def ports(count: int, on: dict) -> list[dict]:
            return [omada.port({"port": n, "standardPort": {"unit": 1, "slot": 0, "port": n}, "type": 1, "name": f"Port{n}", "editEnable": n != count, "isUpperPort": n == count, "downlinkDevices": on.get(n, [])}) for n in range(1, count + 1)]
        far = "02-00-00-00-0B-00"
        return [{"site": "s", "site_name": "Home", "mac": "02-00-00-00-0A-00", "name": "Rack 1", "model": "Example 10", "ip": "192.0.2.2", "ports": ports(10, {8: [{"name": "Workshop", "mac": far, "type": "switch", "ip": "192.0.2.3"}], 2: [{"name": "Access Point", "mac": "02-00-00-00-0C-01", "type": "ap"}]})},
                {"site": "s", "site_name": "Home", "mac": far, "name": "Workshop", "model": "Example 24", "ip": "192.0.2.3", "ports": ports(24, {1: [{"name": "Tester", "mac": OWN_MAC.replace(":", "-").upper(), "ip": OWN, "isClient": True}], 3: [{"name": "Printer", "mac": "02-00-00-00-0C-02", "isClient": True}]})}]

    def start(self, site, mac, ports) -> None:
        self.asked.append((mac, [p["port"] for p in ports]))
        self.ports = ports

    def progress(self, site, mac) -> int:
        return 2

    def result(self, site, mac):
        return 2, [omada.outcome({**self.answer, "port": p["port"]}) for p in self.ports]


class Lab(lab.Lab):
    async def look(self) -> dict:
        taken = [n for p in self.ports.values() for n in p.names]
        out = [{**a, "chip": lab.DRIVERS[a["driver"]], "title": f"{a['maker']} {a['product']}", "limit": "" if a["bus_speed"] >= 5000 else "It is in a USB 2 socket, or is a USB 2 adapter: about 300 Mb/s is the most it can carry."} for a in ADAPTERS if a["name"] not in taken]
        return {"adapters": out, "why": "", "held": [{"id": p.ident, "names": p.names, "since": p.since, **await p.do("state")} for p in self.ports.values()]}

    async def take(self, names):
        p = self.ports["+".join(names)] = Port(names)
        return p


def way(got: int, lost: int) -> dict:
    return {"got": got, "sent": got + lost, "lost": lost, "own": 0, "loss": 100 * lost / (got + lost), "late": 0, "doubled": 0, "damaged": 0, "gaps": lost, "longest": 2 if lost else 0, "jitter": 0.04, "ms": {"min": 0.2, "avg": 0.31, "max": 1.4}, "mbits": 941.2, "sent_mbits": 943.0, "fault": ""}


async def trial(a, b, frame, mbits, seconds, both, tos=0, beat=None):
    await asyncio.sleep(0.3)
    return {"up": way(100000, 0), "down": way(100000, 3) if both else None, "frame": frame, "want": mbits, "seconds": seconds}


STEPS = [verdicts.step("link", "ok", "The cable and the port are good.", "1 Gb/s full duplex", facts=[["Speed", "1 Gb/s"], ["Errors", "None"]]), verdicts.step("address", "ok", "192.0.2.77 from 192.0.2.1, in 20 ms.", "192.0.2.77", facts=[["Router", ROUTER], ["Lease", "1 day"]]),
         verdicts.step("gateway", "ok", "The router answers.", "0.6 ms", facts=[["Average", "0.6 ms"]]), {**verdicts.step("target", "bad", "Port 9100 does not open.", "Closed", "Is the printer on?", [["Address", "192.0.2.30"]]), "title": "Connect: printer.example.com:9100"}]
RESULT = {"running": False, "t": 0.0, "profile": "Office", "steps": STEPS, "at": "", "tone": "bad", "says": "Failed: Connect: printer.example.com:9100. Port 9100 does not open.", "do": "Is the printer on?", "figures": {"speed": 1000, "address": "192.0.2.77", "gateway": ROUTER, "gateway_ms": 0.6, "switch_port": "gi1/0/7 on Rack 1"}, "took": 7.2, "step": "target", "more": 0}


def pcap(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 262144, 1))
        mac = bytes.fromhex("020000000001") + bytes.fromhex("020000000005")
        for i in range(900):
            body = struct.pack("!HHIIBBHHH", 443, 50000 + i % 4, i, i, 0x50, 0x10, 1000, 0, 0) + b"x" * (i % 900)
            ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(body), i, 0, 64, 6, 0, bytes((192, 0, 2, 1 + i % 5)), bytes((192, 0, 2, 5)))
            tag = b"\x81\x00\x00\x0a" if i % 7 == 0 else b""
            frame = mac + tag + b"\x08\x00" + ip + body if i % 11 else wire.arp_request(mac[6:], OWN, ROUTER)
            f.write(struct.pack("<IIII", 1766000000 + i // 40, i % 40 * 25000, len(frame), len(frame)) + frame)


def make(folder: Path):
    lab.helper = None
    perf.trial = trial
    perf.is_direct = lambda a, b: asyncio.sleep(0, True)
    app = create_app(folder, watch=False)
    old = app.router.lifespan_context

    def fill() -> None:
        t = app.state.tester
        t.watcher.iface, t.watcher.link = "eth0", LINK
        t.watcher.addr, t.watcher.network = {"ip": OWN, "mask": "255.255.255.0", "subnet": "192.0.2.0/24", "gateway": ROUTER, "ip6": [], "gateway6": ""}, "net1"
        t.store.network("net1", "192.0.2.0/24", ROUTER)
        t.devices.attach("net1", {"iface": "eth0", "ip": OWN, "mac": OWN_MAC, "subnet": "192.0.2.0/24", "gateway": ROUTER})
        p = t.pro
        p.lab = Lab()
        p.cable = omada.CableTest(Omada)
        p.read = {"192.0.2.2": switch("192.0.2.2", "Rack 1", ("Workshop", "gi1/0/1", "192.0.2.3"), 24, 2), "192.0.2.3": switch("192.0.2.3", "Workshop", ("Rack 1", "gi1/0/1", "192.0.2.2"), 8, 6)}
        p.save_logins([infra.clean_login({"name": "Example", "version": "2c", "community": "example"})])
        t.store.set("switches", [{"host": h, "login": "Example", "name": d["name"]} for h, d in p.read.items()] + [{"host": "192.0.2.9", "login": "Example", "name": "Attic"}])
        p.wrong["192.0.2.9"] = "It does not answer SNMP. It may be off, set for other addresses only, or the community is wrong."
        t.store.set("profiles", [autotest.clean({"name": "Standard"}), autotest.clean({"name": "Office", "poe": 3, "targets": [{"kind": "tcp", "host": "printer.example.com", "port": 9100}, {"kind": "http", "host": "https://example.com/"}]})])
        for i in range(3):
            t.store.add_test("autotest", f"Office {i + 1}", {**RESULT, "t": time.time() - 900 * i, "jack": f"Office {i + 1}", "port": "eth0", "tone": ("bad", "ok", "warn")[i], "says": ("Failed: Connect.", "Passed.", "Passed, with a warning.")[i]})
        rows = [{"frame": s, "mbits": 1000 * s / (s + 20 + i), "share": 99 - 5 / (i + 1), "ms": 0.2, "loss": None, "limited": s == 64, "tries": 3} for i, s in enumerate(perf.SIZES)]
        points = [{"t": i, "up": {"mbits": 940 + i % 5, "lost": 0, "ms": 0.3, "jitter": 0.02}, "down": {"mbits": 930 + i % 9, "lost": 0, "ms": 0.3, "jitter": 0.02}} for i in range(60)]
        base = {"running": False, "t": time.time() - 100, "a": "enx020000000011", "b": "enx020000000012", "link": 1000, "tone": "ok", "at": "", "both": True, "seconds": 60}
        p.perf.now = {**base, "kind": "cable", "points": points, "rows": [], "up": way(9800000, 0), "down": way(9790000, 0), "says": perf.cable_says({"up": way(9800000, 0), "down": way(9790000, 0)}, 0, 1000, 60)["says"]}
        t.store.add_test("perf", "Capacity, A to B", {**base, "kind": "capacity", "points": [], "rows": rows, "up": None, "down": None, "says": "987 Mb/s without loss at 1518 bytes, as much as the port can carry."})
        pcap(p.folder / "20261201-101500-eth0.pcap")

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def life(app_):
        async with old(app_) as got:
            fill()
            yield got
    app.router.lifespan_context = life
    return app


if __name__ == "__main__":
    uvicorn.run(make(Path(tempfile.mkdtemp())), host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8899, log_level="warning")
