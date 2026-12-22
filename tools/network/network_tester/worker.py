"""What lives on a test port: one program in a network of its own, started by the root helper.

It has its orders from the tool over a socket, a line of JSON each: {"n": 1, "do": "join", ...} and back {"n": 1, "ok":
{...}} or {"n": 1, "wrong": "a sentence"}. When the tool closes the socket this program ends, its network goes with it,
and the port returns to the device. It runs as the tool's own user, with rights over the ports in here and nothing else."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import signal
import socket
import sys
import tempfile
import time
from pathlib import Path

from . import autotest, capture, dhcp, ear, icmp, system, wire
from .streams import Streams
from .verdicts import step

log = logging.getLogger("worker")
VLAN_PORT, TAP = "vlan0", "tap0"
IP_PATH = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"}


class Wrong(Exception):
    """What to tell the person."""


async def sh(*argv: str, timeout: float = 10, quiet: bool = False) -> str:
    """Run one of the system's programs, and say so when it fails."""
    proc = await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, env=IP_PATH)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise Wrong("The port did not answer in time.") from None
    text = out.decode("utf-8", "replace")
    if proc.returncode and not quiet:
        log.info("%s: %s", " ".join(argv[:4]), text.strip()[:300])
        raise Wrong("The port did not take that setting.")
    return text


class Ears:
    """Listens on the port itself, where switches introduce themselves, and asks by ARP where the address is."""

    def __init__(self) -> None:
        self.port, self.net = ear.Ear(), ear.Ear()

    def open(self, iface: str, active: str, mac: str) -> None:
        if self.port.iface != iface or not self.port.ok:
            self.port.open(iface, mac)
        if active != iface:
            self.net.open(active, mac)

    def _asks(self) -> ear.Ear:
        return self.net if self.net.ok else self.port

    ok = property(lambda self: self._asks().ok)
    vlans = property(lambda self: self.port.vlans)

    def current(self):
        return self.port.current()

    def listen_vlans(self, on: bool) -> None:
        self.port.listen_vlans(on)

    async def who_has(self, *a, **k):
        return await self._asks().who_has(*a, **k)

    async def dhcp_servers(self, *a, **k):
        return await self._asks().dhcp_servers(*a, **k)

    def leave_net(self) -> None:
        self.net.close()
        self.net = ear.Ear()

    def close(self) -> None:
        self.port.close()
        self.net.close()


class Port:
    own = False

    def __init__(self, iface: str) -> None:
        self.iface = self.active = iface
        self.ear = Ears()
        self.addr: dict = {"ip": "", "subnet": "", "gateway": "", "mask": "", "ip6": [], "gateway6": ""}
        self.lease: dict | None = None
        self.names: list[str] = []
        self.base, self.since = system.counters(iface), time.time()
        self.supplicant: asyncio.subprocess.Process | None = None

    def mac(self) -> str:
        return system.link(self.iface)["mac"]

    async def up(self) -> None:
        await sh("ip", "link", "set", "dev", self.iface, "up")
        self.ear.open(self.iface, self.iface, self.mac())

    async def wait_link(self, seconds: float) -> dict:
        end = time.monotonic() + seconds
        while not system.link(self.iface)["up"] and time.monotonic() < end:
            await asyncio.sleep(0.2)
        return system.link(self.iface)

    def errors(self) -> tuple[dict[str, int], float]:
        now = system.counters(self.iface)
        out = {what: max(0, now[k] - self.base[k]) for k, what in system.ERRORS.items()}
        out["receive errors"] = max(0, out["receive errors"] - out["damaged frames"] - out["misaligned frames"])
        return out, time.time() - self.since

    def resolvers(self) -> list[str]:
        return self.names

    # The port itself ------------------------------------------------------------------------------------

    async def tune(self, speed: int = 0, mac: str = "", mtu: int = 1500) -> dict:
        """Speed 0 is automatic. A fixed speed is offered as the only one, which leaves the other end's choice automatic too."""
        await self.leave()
        await sh("ip", "link", "set", "dev", self.iface, "down")
        if mac:
            try:
                raw = wire.mac_bytes(mac)
            except ValueError:
                raise Wrong("That is not a MAC address.") from None
            if raw[0] & 1 or raw == bytes(6):
                raise Wrong("That MAC address is for groups. Its second digit has to be even.")
            await sh("ip", "link", "set", "dev", self.iface, "address", wire.mac_text(raw))
        if not 576 <= mtu <= 9216:
            raise Wrong("The largest packet has to be from 576 to 9216 bytes.")
        await sh("ip", "link", "set", "dev", self.iface, "mtu", str(mtu))
        try:
            if speed:
                modes = {10: "0x002", 100: "0x008", 1000: "0x020", 2500: "0x800000000000", 5000: "0x1000000000000", 10000: "0x1000"}
                if speed not in modes:
                    raise Wrong("Choose the speed from the list.")
                await sh("ethtool", "-s", self.iface, "autoneg", "on", "advertise", modes[speed])
            else:
                await sh("ethtool", "-s", self.iface, "autoneg", "on", quiet=True)
        finally:
            self.ear.close()
            self.ear = Ears()
            await self.up()
        return system.link(self.iface)

    async def cable(self) -> dict:
        """Ask the port's own chip to send pulses into the cable and time the echo (TDR). Few USB adapters can."""
        text = await sh("ethtool", "--cable-test", self.iface, timeout=20, quiet=True)
        return read_cable(text)

    # On the network ----------------------------------------------------------------------------------------

    async def leave(self) -> None:
        if self.lease:
            dhcp.release(self.active, wire.mac_bytes(self.mac()), self.lease)
        self.lease, self.names = None, []
        self.addr = {"ip": "", "subnet": "", "gateway": "", "mask": "", "ip6": [], "gateway6": ""}
        self.ear.leave_net()
        await sh("ip", "addr", "flush", "dev", self.iface, "scope", "global", quiet=True)
        if self.active != self.iface:
            await sh("ip", "link", "del", "dev", self.active, quiet=True)
        self.active = self.iface

    async def join(self, p: dict) -> tuple[dict | None, list[str]]:
        """VLAN and address, as the profile says. (what DHCP came to, every server that answered)"""
        await self.leave()
        if p["vlan"]:
            await sh("ip", "link", "add", "link", self.iface, "name", VLAN_PORT, "type", "vlan", "id", str(p["vlan"]), "egress-qos-map", *(f"{i}:{p['priority']}" for i in range(8)))
            await sh("ip", "link", "set", "dev", VLAN_PORT, "up")
            self.active = VLAN_PORT
        self.ear.open(self.iface, self.active, self.mac())
        if p["address"] == "static":
            await self.address(p["ip"], p["prefix"], p["gateway"])
            self.names = list(p["dns"])
            return None, []
        others = asyncio.get_running_loop().create_task(self.ear.dhcp_servers(3.0))
        got = await dhcp.ask(self.active, wire.mac_bytes(self.mac()))
        servers = [s["server"] for s in await others or []]
        if got["ok"]:
            self.lease = got["lease"]
            await self.address(self.lease["ip"], self.lease["prefix"], self.lease["gateway"])
            self.names = self.lease["dns"]
        return got, servers

    async def address(self, ip: str, prefix: int, gateway: str = "") -> None:
        await sh("ip", "addr", "flush", "dev", self.active, "scope", "global", quiet=True)
        await sh("ip", "addr", "add", f"{ip}/{prefix}", "dev", self.active)
        if gateway:
            await sh("ip", "route", "replace", "default", "via", gateway, "dev", self.active, "onlink")
        self.addr = system.address(self.active)

    async def sign_in(self, p: dict, password: str = "") -> dict:
        """802.1X, with the system's wpa_supplicant. The password goes in a file that is gone a moment later."""
        password = password or getattr(self, "password", "")
        self.password = ""
        if not p["identity"]:
            return step("eap", "bad", "The profile has no user name to sign in with.", do="Add it to the profile.")
        await self.sign_out()
        fd, path = tempfile.mkstemp(prefix="eap-")
        try:
            with os.fdopen(fd, "w") as f:                # as hex, so that nothing in it can end a line or a quote
                inner = 'phase2="auth=MSCHAPV2"\n' if p["eap"] in ("PEAP", "TTLS") else ""
                f.write(f"ap_scan=0\nnetwork={{\nkey_mgmt=IEEE8021X\neapol_flags=0\neap={p['eap']}\nidentity={p['identity'].encode().hex()}\npassword={(password or ' ').encode().hex()}\n{inner}}}\n")
            try:
                proc = await asyncio.create_subprocess_exec("wpa_supplicant", "-D", "wired", "-i", self.iface, "-c", path, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, env=IP_PATH)
            except FileNotFoundError:
                return step("eap", "skip", "The wpa_supplicant program is not on this device.", do="Install the tool again from the DDT console.")
            t0, said, server = time.perf_counter(), "", ""
            self.supplicant = proc
            while time.perf_counter() - t0 < 25:
                try:
                    line = (await asyncio.wait_for(proc.stdout.readline(), 25)).decode("utf-8", "replace").strip()
                except asyncio.TimeoutError:
                    break
                if not line:
                    break
                m = re.search(r"EAP-PEER-CERT depth=0 subject='([^']*)'", line)
                server = m.group(1)[:120] if m else server
                if "EAP-SUCCESS" in line:
                    ms = (time.perf_counter() - t0) * 1000
                    asyncio.get_running_loop().create_task(self._drain(proc))
                    return step("eap", "ok", f"The switch accepts {p['identity']}, in {ms / 1000:.1f} s.", "Accepted", facts=[["Method", p["eap"]], ["User", p["identity"]], ["Server's Certificate", server], ["Certificate Checked", "No: this test accepts any" if server else ""]])
                if "EAP-FAILURE" in line:
                    said = "refused"
                    break
                if "CTRL-EVENT-EAP-STARTED" in line:
                    said = "started"
            await self.sign_out()
            if said == "refused":
                return step("eap", "bad", f"The switch refuses {p['identity']}.", "Refused", "Check the user name and password, and the log of the RADIUS server.", [["Method", p["eap"]], ["Server's Certificate", server]])
            return step("eap", "bad", "The sign-in did not come to an end." if said else "The switch does not ask for a sign-in.", "No answer", "802.1X may be off on this port, or the switch cannot reach its RADIUS server.")
        finally:
            Path(path).unlink(missing_ok=True)

    @staticmethod
    async def _drain(proc) -> None:
        while await proc.stdout.read(4096):
            pass

    async def sign_out(self) -> None:
        if self.supplicant and self.supplicant.returncode is None:
            self.supplicant.terminate()
            try:
                await asyncio.wait_for(self.supplicant.wait(), 3)
            except asyncio.TimeoutError:
                self.supplicant.kill()
        self.supplicant = None

    def view(self) -> dict:
        errors, since = self.errors()
        return {"iface": self.iface, "active": self.active, "link": system.link(self.iface), "address": self.addr, "dns": self.names, "errors": errors, "since": round(since), "counters": system.counters(self.iface),
                "neighbours": self.ear.current()[:4], "lease": bool(self.lease)}


CABLE = re.compile(r"Pair ([A-D])(?:,? code ([^\n]+)|, fault length: ([\d.]+) ?m)", re.I)
CODES = {"ok": "Good", "open circuit": "Broken or not connected", "short within pair": "Short in the pair", "short to another pair": "Short to another pair", "impedance mismatch": "Damaged, or a bad joint", "noise": "Too much noise to measure", "resolution not possible": "Could not be measured"}


def read_cable(text: str) -> dict:
    """ethtool's answer as {"can", "pairs": [{"pair", "says", "metres", "ok"}], "tone", "says"}."""
    pairs: dict[str, dict] = {}
    for m in CABLE.finditer(text):
        one = pairs.setdefault(m.group(1).upper(), {"pair": m.group(1).upper(), "says": "", "metres": None, "ok": False})
        if m.group(2):
            code = m.group(2).strip().lower()
            one.update(says=CODES.get(code, m.group(2).strip()[:60]), ok=code == "ok")
        else:
            one["metres"] = float(m.group(3))
    if not pairs:
        return {"can": False, "pairs": [], "tone": "warn", "says": "This adapter's chip cannot measure a cable by itself. A link at full speed, and the Cable test between two adapters on the Performance page, tell whether the cable is good."}
    bad = [p for p in pairs.values() if not p["ok"]]
    says = "All pairs are good." if not bad else "; ".join(f"Pair {p['pair']}: {p['says'].lower()}" + (f" at {p['metres']:g} m" if p["metres"] else "") for p in bad) + "."
    return {"can": True, "pairs": sorted(pairs.values(), key=lambda p: p["pair"]), "tone": "bad" if bad else "ok", "says": says}


class Tap:
    """Two ports joined to one wire, with the tool listening in the middle. It can also make the wire worse on purpose."""

    def __init__(self, ports: list[str]) -> None:
        self.ports, self.effects = ports, {}

    async def on(self) -> None:
        await sh("ip", "link", "add", "name", TAP, "type", "bridge", "stp_state", "0", "forward_delay", "0", "group_fwd_mask", "65528", "mcast_snooping", "0")
        for name in self.ports:
            await sh("ip", "link", "set", "dev", name, "master", TAP)
            await sh("ip", "link", "set", "dev", name, "promisc", "on", "up")
        await sh("ip", "link", "set", "dev", TAP, "up")

    async def worse(self, delay: float, jitter: float, loss: float, rate: float) -> dict:
        """Delay and jitter in ms and loss in % for each direction, rate in Mb/s. All 0 is a plain wire."""
        for value, most, what in ((delay, 2000, "The delay"), (jitter, 1000, "The jitter"), (loss, 100, "The loss"), (rate, 10000, "The rate")):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= most:
                raise Wrong(f"{what} has to be from 0 to {most}.")
        if jitter > delay:
            raise Wrong("The jitter cannot be more than the delay.")
        for name in self.ports:
            await sh("tc", "qdisc", "del", "dev", name, "root", quiet=True)
            if delay or loss or rate:
                await sh("tc", "qdisc", "add", "dev", name, "root", "netem", "limit", "20000", *(["delay", f"{delay}ms", f"{jitter}ms"] if delay else []), *(["loss", f"{loss}%"] if loss else []), *(["rate", f"{rate}mbit"] if rate else []))
        self.effects = {"delay": delay, "jitter": jitter, "loss": loss, "rate": rate}
        return self.effects

    def view(self) -> dict:
        return {"tap": True, "effects": self.effects, "ports": [{"iface": n, "link": system.link(n), "counters": system.counters(n)} for n in self.ports]}


class Worker:
    def __init__(self, names: list[str], state: Path) -> None:
        self.names, self.streams = names, Streams()
        self.port = Port(names[0]) if len(names) == 1 else None
        self.tap = Tap(names) if len(names) == 2 else None
        self.capture = capture.Capture(state / "captures")
        self.test: asyncio.Task | None = None
        self.result: dict | None = None

    async def begin(self) -> None:
        await sh("ip", "link", "set", "dev", "lo", "up")
        await (self.port.up() if self.port else self.tap.on())

    def only(self) -> Port:
        if not self.port:
            raise Wrong("These two adapters are joined to one wire. Take them apart first.")
        return self.port

    async def do(self, ask: dict) -> dict:
        what = ask.get("do")
        if what == "state":
            return {**(self.port.view() if self.port else self.tap.view()), "capture": self.capture.view(), "test": self.result}
        if what == "autotest":
            p = self.only()
            p.password = str(ask.get("password") or "")[:200]
            profile = autotest.clean(ask["profile"])
            if self.test and not self.test.done():
                raise Wrong("A test is running on this port already.")
            self.result = {"running": True, "t": time.time(), "profile": profile["name"], "steps": [], "at": "link", "tone": "", "says": "", "do": ""}
            self.test = asyncio.get_running_loop().create_task(self._autotest(profile))
            return {}
        if what == "autotest_stop":
            if self.test:
                self.test.cancel()
            return {}
        if what == "join":
            p = autotest.clean({"name": "port", **{k: v for k, v in ask.items() if k in autotest.BLANK}})
            got, others = await self.only().join(p)
            return {"dhcp": got and {k: v for k, v in got.items()}, "servers": others, **self.port.view()}
        if what == "address":                                # for tests between two ports, with an address of no real network
            p = self.only()
            await p.leave()
            await p.address(autotest.address(ask.get("ip"), "The address"), autotest.number(ask.get("prefix", 24), 8, 30, "The prefix"))
            return p.view()
        if what == "leave":
            await self.only().leave()
            await self.port.sign_out()
            return {}
        if what == "tune":
            return await self.only().tune(ask.get("speed", 0), str(ask.get("mac", ""))[:20], ask.get("mtu", 1500))
        if what == "cable":
            return await self.only().cable()
        if what == "light":                                  # the link off and on again, to see who notices
            await sh("ip", "link", "set", "dev", self.only().iface, "up" if ask.get("on") else "down")
            return {}
        if what == "ping":
            return await icmp.ping(autotest.address(ask.get("ip"), "The address"), 5, 0.1, 0.6, self.only().active)
        if what == "stream":
            o = {k: ask[k] for k in ("to", "port", "frame", "stream", "pps", "seconds", "tos") if k in ask}
            return await self.streams.start("tx" if ask.get("way") == "tx" else "rx", {**o, "device": self.only().active})
        if what == "stream_state":
            return self.streams.state(ask.get("id"))
        if what == "stream_stop":
            return await self.streams.stop(ask.get("id"))
        if what == "worse":
            if not self.tap:
                raise Wrong("Join two adapters to one wire first.")
            return await self.tap.worse(*(ask.get(k, 0) for k in ("delay", "jitter", "loss", "rate")))
        if what == "capture":
            return await self.capture.start(TAP if self.tap else self.names[0], ask)
        if what == "capture_stop":
            await self.capture.stop()
            return self.capture.view() or {}
        raise Wrong("Unknown order.")

    async def _autotest(self, profile: dict) -> None:
        r = self.result

        def tell(s: dict, then: str) -> None:
            r["steps"].append(s)
            r["at"] = then
        try:
            got = await asyncio.wait_for(autotest.run(profile, self.port, tell), 240)
            r.update({k: v for k, v in got.items() if k != "steps"})
        except asyncio.CancelledError:
            r.update(tone="", says="Stopped.")
        except asyncio.TimeoutError:
            r.update(tone="warn", says="The test took too long and was stopped.")
        except Exception:  # noqa: BLE001 (the page must hear that it ended)
            log.exception("autotest")
            r.update(tone="warn", says="The test stopped before the end.", do="Run it again.")
        try:
            await self.port.leave()
            await self.port.sign_out()
        except Wrong:
            pass
        r["running"] = False

    async def close(self) -> None:
        await self.capture.stop()
        await self.streams.close()
        if self.port:
            try:
                await self.port.sign_out()
                await self.port.leave()
            except Wrong:
                pass
            self.port.ear.close()


async def main(names: list[str]) -> None:
    line = socket.socket(fileno=int(os.environ["DDT_LINE"]))
    reader, writer = await asyncio.open_connection(sock=line, limit=1 << 20)
    w = Worker(names, Path(os.environ.get("NETWORK_STATE_DIR", "state")))

    async def one(ask: dict) -> None:
        try:
            out = {"ok": await w.do(ask)}
        except (Wrong, autotest.BadProfile, capture.BadFilter) as err:
            out = {"wrong": str(err)}
        except Exception:  # noqa: BLE001 (one order that fails must not end the port)
            log.exception("order %s", ask.get("do"))
            out = {"wrong": "That did not work on this port. Take it out, put it back, and try again."}
        try:
            writer.write(json.dumps({"n": ask.get("n"), **out}, default=str).encode() + b"\n")
            await writer.drain()
        except (OSError, ConnectionError):
            pass
    try:
        await w.begin()
        tasks: set[asyncio.Task] = set()
        while raw := await reader.readline():
            try:
                ask = json.loads(raw)
            except ValueError:
                continue
            t = asyncio.create_task(one(ask))
            tasks.add(t)
            t.add_done_callback(tasks.discard)
    finally:
        await w.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    asyncio.run(main(sys.argv[1:]))
