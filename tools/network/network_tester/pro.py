"""AutoTest, test ports, performance, switches and captures: the state of each and its part of the API.

GET  /api/autotest                 profiles, what runs, where it can run;  POST {"op": "start" | "stop" | "save" | "remove", ...}
GET  /api/tests?kind=, /api/tests/<id>, /api/tests/<id>/report, /api/tests.csv;  POST /api/tests/clear
GET  /api/lab                      USB adapters and the test ports;  POST {"op": "take" | "give" | "join" | "tune" | "cable" | "worse", ...}
GET  /api/perf                     the performance test;  POST {"op": "start" | "stop" | "serve", ...};  POST /api/peer is the other end's
GET  /api/switches, /api/switch?host=;  POST /api/switches {"op": "login" | "remove_login" | "add" | "remove" | "find" | "read"}
GET  /api/switches/map, /api/switches/where?mac=, /api/switches/path?a=&b=
GET  /api/cable                    cable tests by an Omada switch;  POST {"op": "login" | "remove_login" | "look" | "start", ...}
GET  /api/captures, /api/capture?id=, .../rows, .../packet, .../file;  POST /api/captures {"op": "start" | "stop" | "delete"}
"""

from __future__ import annotations

import asyncio
import csv
import io
import ipaddress
import json
import os
import time
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response

from . import autotest, capture, icmp, infra, omada, perf, speed, system, verdicts
from .lab import Lab, LabError
from .peer import Far, Host, Local, PeerError
from .snmp import SnmpError

OWN = "own"
FREE_MBITS = 10                       # what a performance test may send into a network without asking
TEST_NET = ("198.18.77.1", "198.18.77.2")
MOST_SWITCHES, MOST_LOGINS = 40, 10
WRONG = (LabError, PeerError, SnmpError, omada.OmadaError, autotest.BadProfile, capture.BadFilter)


class Pro:
    def __init__(self, tester, state_dir: Path) -> None:
        self.t, self.folder = tester, state_dir / "captures"
        self.lab, self.perf, self.host = Lab(), perf.Performance(), Host()
        self.capture = capture.Capture(self.folder, capture.give_net_raw)
        self.logins_file, self.omada_file = state_dir / "snmp.json", state_dir / "omada.json"
        self.cable = omada.CableTest()
        self.own_test: dict | None = None
        self.task: asyncio.Task | None = None
        self.runs: dict[str, dict] = {}                        # AutoTests on test ports, until their result is kept
        self.read: dict[str, dict] = {}
        self.reading: dict[str, str] = {}
        self.wrong: dict[str, str] = {}
        self.finding = False
        self.tasks: set[asyncio.Task] = set()

    async def close(self) -> None:
        for t in (self.task, *self.tasks):
            if t:
                t.cancel()
        self.perf.stop()
        await self.capture.stop()
        await self.host.turn(False)
        self.lab.close()

    def go(self, what) -> None:
        t = asyncio.get_running_loop().create_task(what)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)

    # AutoTest --------------------------------------------------------------------------------------------

    def profiles(self) -> list[dict]:
        kept = self.t.store.settings()["profiles"]
        return kept if any(p["name"] == "Standard" for p in kept) else [autotest.clean({"name": "Standard"}), *kept]

    def save_profile(self, raw: dict, was: str) -> dict:
        p = autotest.clean(raw)
        kept = self.profiles()
        if p["name"] != was and any(k["name"].lower() == p["name"].lower() for k in kept):
            raise autotest.BadProfile("There is a profile with that name already.")
        at = next((i for i, k in enumerate(kept) if k["name"] == was), None)
        if at is None and len(kept) >= autotest.MOST_PROFILES:
            raise autotest.BadProfile("That is as many profiles as fit.")
        kept[at:at + 1] = [p] if at is not None else []
        if at is None:
            kept.append(p)
        self.t.store.set("profiles", kept)
        return p

    def profile(self, name) -> dict:
        got = next((p for p in self.profiles() if p["name"] == name), None)
        if not got:
            raise autotest.BadProfile("That profile is gone. Choose another one.")
        return got

    def keep(self, r: dict, jack: str, port: str) -> None:
        r["jack"], r["port"] = jack, port
        if r["tone"]:
            r["id"] = self.t.store.add_test("autotest", jack or r["figures"].get("switch_port") or r["profile"], r)

    async def start_own(self, p: dict, jack: str) -> None:
        if self.task and not self.task.done():
            raise autotest.BadProfile("A test is running on this port already.")
        r = self.own_test = {"running": True, "t": time.time(), "profile": p["name"], "steps": [], "at": "link", "tone": "", "says": "", "do": "", "jack": jack, "port": self.t.watcher.iface}

        def tell(s: dict, then: str) -> None:
            r["steps"].append(s)
            r["at"] = then

        async def run() -> None:
            try:
                got = await asyncio.wait_for(autotest.run(p, autotest.Own(self.t.watcher, self.t.ear), tell), 240)
                r.update({k: v for k, v in got.items() if k != "steps"})
                self.keep(r, jack, self.t.watcher.iface)
            except asyncio.CancelledError:
                r.update(says="Stopped.")
            except Exception as err:  # noqa: BLE001 (the page must hear that it ended)
                r.update(tone="warn", says="The test stopped before the end.", do="Run it again.", why=type(err).__name__)
            r["running"] = False
        self.task = asyncio.get_running_loop().create_task(run())

    async def start_on(self, ident: str, p: dict, jack: str, password: str) -> None:
        port = self.lab.get(ident)
        await port.do("autotest", profile=p, password=password)
        self.runs[ident] = {"jack": jack}
        self.go(self._follow(ident, port, jack))

    async def _follow(self, ident: str, port, jack: str) -> None:
        for _ in range(520):
            await asyncio.sleep(0.5)
            try:
                got = (await port.do("state"))["test"]
            except LabError as err:
                got = {"running": False, "tone": "", "says": str(err), "steps": [], "do": "", "profile": "", "t": time.time()}
            self.runs[ident] = {**got, "jack": jack, "port": ident}
            if not got["running"]:
                if got["tone"]:
                    self.keep(self.runs[ident], jack, ident)
                return

    async def autotest_state(self) -> dict:
        ports = [{"id": OWN, "title": f"This Port ({self.t.watcher.iface})", "test": self.own_test}]
        self.lab.tidy()
        for k, p in self.lab.ports.items():
            if len(p.names) == 1:
                r = self.runs.get(k)
                ports.append({"id": k, "title": f"Test Port ({k})", "test": r if r and "tone" in r else None})
        return {"profiles": self.profiles(), "ports": ports, "titles": verdicts.TITLES, "kinds": autotest.KINDS, "speeds": autotest.SPEEDS, "eaps": autotest.EAPS}

    # Performance -------------------------------------------------------------------------------------------

    async def ends(self, body: dict) -> tuple[perf.End, perf.End, bool]:
        """The two ends, ready, and whether what is between them is only a cable."""
        a, b = body.get("a"), body.get("b")
        link = self.t.watcher.link.get("speed")
        if b == "peer":
            host = speed.good_host(body.get("host"))
            ip = await icmp.resolve(host) if host else ""
            if not ip or not ipaddress.ip_address(ip).is_private or ":" in ip:
                raise PeerError("Type the IPv4 address of the other device, on a private network.")
            far = Far(ip)
            hello = await far.hello()
            if a != OWN:
                raise PeerError("A test against another device uses this device's own port.")
            here = Local(self.host.streams, lambda: system.counters(self.t.watcher.iface))
            return perf.End(here, self.t.watcher.addr["ip"], link, "This device"), perf.End(far, ip, hello.get("link"), host, clock=ip), False
        if a == b:
            raise PeerError("Choose two different test ports.")
        ports = [self.lab.get(a), self.lab.get(b)]
        if any(len(p.names) != 1 for p in ports):
            raise LabError("These adapters are joined to one wire. Take them apart first.")
        direct = await perf.is_direct(*ports)
        out = []
        for p, ip in zip(ports, TEST_NET):
            got = await p.do("address", ip=ip, prefix=24)
            if not got["link"]["up"]:
                raise LabError(f"There is no link on {p.ident}. Plug the cable in.")
            out.append(perf.End(p, ip, got["link"].get("speed"), p.ident))
        if (await ports[0].do("ping", ip=TEST_NET[1]))["avg"] is None:
            raise LabError("The two test ports do not reach each other. Join them with a cable, or plug both into the same VLAN of the network.")
        return *out, direct

    def kept_perf(self, r: dict) -> None:
        r["running"] = False
        title = {"service": "Service", "capacity": "Capacity", "cable": "Cable Quality"}[r["kind"]]
        r["id"] = self.t.store.add_test("perf", f"{title}, {r['a']} to {r['b']}", r)

    # Switches ------------------------------------------------------------------------------------------------

    def logins(self) -> list[dict]:
        try:
            got = json.loads(self.logins_file.read_text())
            return got if isinstance(got, list) else []
        except (OSError, ValueError):
            return []

    def save_logins(self, logins: list[dict]) -> None:
        _keep_shut(self.logins_file, logins)

    def omada_login(self) -> dict | None:
        try:
            got = json.loads(self.omada_file.read_text())
            return got if isinstance(got, dict) and got.get("host") else None
        except (OSError, ValueError):
            return None

    async def look_omada(self, login: dict) -> None:
        """Read the switches, and keep the login once it has worked."""
        _, seen = await self.cable.look(login)
        if login.get("print") != seen:
            _keep_shut(self.omada_file, {**login, "print": seen})

    def cable_state(self) -> dict:
        login = self.omada_login()
        own = omada.above(self.cable.known, {self.t.watcher.link.get("mac", "")}, {self.t.watcher.addr["ip"]})
        switches = [{**{k: s[k] for k in ("mac", "name", "model", "ip")}, "ports": [{"port": p["port"], "name": p["name"], "devices": [d["name"] for d in p["devices"]][:20], "why": p["why"] or (OWN_WAY if (s["mac"], p["port"]) in own else "")} for p in s["ports"]]} for s in self.cable.known]
        return {"controller": login and {"host": login["host"], "port": login["port"], "user": login["user"]}, "switches": switches, "now": self.cable.now}

    def names(self) -> dict[str, str]:
        here = self.t.devices.here
        return {d["mac"]: here.row(d)["title"] for d in here.rows.values() if d["mac"]} if here else {}

    def switches(self) -> dict:
        kept = self.t.store.settings()["switches"]
        rows = []
        for s in kept:
            r = self.read.get(s["host"])
            rows.append({"host": s["host"], "login": s["login"], "reading": self.reading.get(s["host"], ""), "wrong": self.wrong.get(s["host"], ""), "t": r and r["t"], "name": r["name"] if r else s.get("name", ""), "kind": r and r["kind"], "about": r["about"][:120] if r else "",
                         "ports": len([p for p in r["ports"] if p["real"]]) if r else None, "up": len([p for p in r["ports"] if p["real"] and p["up"]]) if r else None, "problems": r["problems"][:50] if r else []})
        return {"items": rows, "logins": [infra.shown(x) for x in self.logins()], "finding": self.finding, "gateway": self.t.watcher.addr["gateway"],
                "heard": next((n["address"] for n in self.t.ear.current() if n["address"]), "")}

    def add_switches(self, found: list[tuple[str, str]]) -> None:
        kept = self.t.store.settings()["switches"]
        for host, login in found:
            old = next((s for s in kept if s["host"] == host), None)
            if old:
                old["login"] = login
            elif len(kept) < MOST_SWITCHES:
                kept.append({"host": host, "login": login, "name": ""})
        self.t.store.set("switches", kept)

    def start_read(self, host: str) -> None:
        if host in self.reading:
            return
        kept = self.t.store.settings()["switches"]
        s = next((x for x in kept if x["host"] == host), None)
        login = next((x for x in self.logins() if s and x["name"] == s["login"]), None)
        if not login:
            raise SnmpError("Its login is gone. Remove the device and add it again.")
        self.reading[host] = "Starting"

        async def run() -> None:
            try:
                got = await asyncio.wait_for(infra.read(host, login, self.names(), lambda text: self.reading.__setitem__(host, text)), 150)
                self.read[host] = got
                self.wrong.pop(host, None)
                now = self.t.store.settings()["switches"]
                for x in now:
                    if x["host"] == host and got["name"] and x.get("name") != got["name"]:
                        x["name"] = got["name"]
                        self.t.store.set("switches", now)
            except SnmpError as err:
                self.wrong[host] = str(err)
            except asyncio.TimeoutError:
                self.wrong[host] = "It took too long to answer everything."
            except (ValueError, KeyError, IndexError, TypeError):
                self.wrong[host] = "It answered in a way that makes no sense."
            finally:
                self.reading.pop(host, None)
        self.go(run())

    async def find_switches(self) -> None:
        self.finding = True
        try:
            here, logins = self.t.devices.here, self.logins()
            hosts = {d["ip"] for d in here.rows.values()} if here else set()
            hosts |= {x for x in (self.t.watcher.addr["gateway"], *(n["address"] for n in self.t.ear.current())) if x}
            hosts = [h for h in hosts if _v4(h) and h != self.t.watcher.addr["ip"]][:1024]
            found = [(h, login["name"]) for h, login in await infra.discover(hosts, logins)]
            self.add_switches(found)
            for h, _ in found[:MOST_SWITCHES]:
                try:
                    self.start_read(h)
                except SnmpError:
                    pass
        finally:
            self.finding = False


OWN_WAY = "This tester is reached through this port."


def _keep_shut(path: Path, what) -> None:
    """A file with secrets in it, which only the tool can read."""
    part = path.with_suffix(".part")
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(what, f)
    part.replace(path)


def _v4(text: str) -> bool:
    try:
        return ipaddress.IPv4Address(text).is_private
    except ValueError:
        return False


def _table(rows: list[list]) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    for r in rows:
        w.writerow([f"'{c}" if isinstance(c, str) and c[:1] in "=+-@\t\r" and c else c for c in r])
    return out.getvalue()


def _mac(text: str) -> str:
    from . import wire
    try:
        return wire.mac_text(wire.mac_bytes(text))
    except ValueError:
        raise HTTPException(400, "Choose a device with a MAC address.") from None


def cable_report(r: dict) -> str:
    lines = ["Cable test", time.strftime("%Y-%m-%d %H:%M", time.localtime(r["t"])), f"Switch {r['switch']}", "", r["says"], ""]
    for x in r["results"]:
        lines += [f"Port {x['port']}: {x['says']}", *(f"    Pair {p['pair']}: {p['says']}" + (f", {p['length']}" if p["length"] else "") for p in x["pairs"]), ""]
    return "\n".join(lines).rstrip() + "\n"


def perf_report(r: dict) -> str:
    kind = {"service": "Service", "capacity": "Capacity", "cable": "Cable Quality"}[r["kind"]]
    lines = [f"Performance test: {kind}", time.strftime("%Y-%m-%d %H:%M", time.localtime(r["t"])), f"From {r['a']} to {r['b']}" + (f", port speed {verdicts.speed_text(r['link'])}" if r["link"] else ""), "", r["says"], ""]
    for key, name in (("up", "Out"), ("down", "Back")):
        w = r.get(key)
        if w:
            lines += [name, f"    Rate: {w['mbits']:.1f} Mb/s", f"    Frames: {w['got']} of {w['sent']} arrived, {w['lost']} lost ({w['loss'] or 0:.4g} %)", f"    Out of order: {w['late']}, doubled: {w['doubled']}, damaged: {w['damaged']}"]
            lines += [f"    Delay: {verdicts.ms_text(w['ms']['avg'])} on average, {verdicts.ms_text(w['ms']['max'])} at most", f"    Jitter: {verdicts.ms_text(w['jitter'])}"] if w["ms"] else []
            lines += [f"    Not counted, dropped in this tester: {w['own']}"] if w["own"] else []
            lines.append("")
    lines += [f"{x['frame']} bytes: {x['mbits']:.0f} Mb/s ({x['share']:.0f} %)" + (", the tester's limit" if x["limited"] else "") for x in r["rows"] if x["mbits"] is not None]
    return "\n".join(lines).rstrip() + "\n"


def routes(app: FastAPI, me, writes, confirmed) -> None:  # noqa: C901 (one place for the whole API of these pages)
    def pro() -> Pro:
        return me().pro

    def said(err: Exception) -> HTTPException:
        return HTTPException(409 if isinstance(err, (LabError, PeerError)) else 400, str(err))

    for kind in WRONG:
        @app.exception_handler(kind)
        async def sentence(request: Request, err: Exception):
            e = said(err)
            return Response(json.dumps({"detail": e.detail}), e.status_code, media_type="application/json")

    def words(body: dict, key: str, most: int) -> str:
        v = body.get(key, "")
        if not isinstance(v, str) or len(v) > most:
            raise HTTPException(400, "That is too long.")
        return " ".join(v.split()) if key != "password" else v

    # AutoTest

    @app.get("/api/autotest")
    async def autotest_state():
        return await pro().autotest_state()

    @app.post("/api/autotest")
    async def autotest_act(body: dict = Body(...)):
        p, op, port = pro(), body.get("op"), body.get("port", OWN)
        if op == "save":
            return p.save_profile(body.get("profile"), str(body.get("was") or ""))
        if op == "remove":
            p.t.store.set("profiles", [k for k in p.profiles() if k["name"] != body.get("name")])
            return {"ok": True}
        if op == "start":
            profile, jack = p.profile(body.get("profile")), words(body, "jack", 60)
            if port == OWN:
                if p.t.busy_with():
                    raise HTTPException(409, "Another test is using this port. Wait for it, or stop it.")
                await p.start_own(profile, jack)
            else:
                await p.start_on(port, profile, jack, words(body, "password", 200))
            return {"ok": True}
        if op == "stop":
            if port == OWN:
                if p.task:
                    p.task.cancel()
            else:
                await p.lab.get(port).do("autotest_stop")
            return {"ok": True}
        raise HTTPException(400, "Unknown action")

    def kind_of(kind: str) -> str:
        if kind not in ("autotest", "perf", "cable"):
            raise HTTPException(400, "Unknown kind of test")
        return kind

    @app.get("/api/tests")
    async def tests(kind: str = "autotest"):
        return {"items": me().store.tests(kind_of(kind))}

    @app.get("/api/tests.csv")
    async def tests_csv(kind: str = "autotest"):
        store, rows = me().store, []
        for t in store.tests(kind_of(kind)):
            r = store.test(t["id"])
            g = r.get("figures", {})
            when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t["t"]))
            result = {"ok": "Pass", "warn": "Warning", "bad": "Fail"}.get(t["tone"], "")
            if kind == "cable":
                rows += [[when, r["switch"], x["port"], {"ok": "Pass", "warn": "Warning", "bad": "Fail"}[x["tone"]], x["says"], *(f"{q['says']} {q['length']}".strip() for q in x["pairs"])] for x in r["results"]]
                continue
            rows.append([when, t["title"], r["profile"], result, t["says"], r.get("port", ""), g.get("speed"), g.get("address"), g.get("gateway"), g.get("gateway_ms"), g.get("dns_ms"), g.get("internet_ms"), g.get("switch_port")] if kind == "autotest" else
                        [when, t["title"], result, t["says"], *(x for k in ("up", "down") for x in ((r[k]["mbits"], r[k]["loss"], (r[k]["ms"] or {}).get("avg"), r[k]["jitter"]) if r.get(k) else ("", "", "", "")))])
        head = ["Time", "Jack", "Profile", "Result", "Finding", "Port", "Speed (Mb/s)", "Address", "Router", "Router (ms)", "DNS (ms)", "Internet (ms)", "Switch Port"] if kind == "autotest" else \
            ["Time", "Test", "Result", "Finding", "Out (Mb/s)", "Out Loss (%)", "Out Delay (ms)", "Out Jitter (ms)", "Back (Mb/s)", "Back Loss (%)", "Back Delay (ms)", "Back Jitter (ms)"]
        head = ["Time", "Switch", "Port", "Result", "Finding", "Pair 1", "Pair 2", "Pair 3", "Pair 4"] if kind == "cable" else head
        return Response(_table([head, *rows]), media_type="text/csv")

    def one_test(ident: int) -> dict:
        got = me().store.test(ident)
        if not got:
            raise HTTPException(404, "That test is no longer kept")
        return got

    @app.get("/api/tests/{ident}")
    async def test_one(ident: int):
        return one_test(ident)

    @app.get("/api/tests/{ident}/report")
    async def test_report(ident: int):
        r = one_test(ident)
        return PlainTextResponse(cable_report(r) if "results" in r else perf_report(r) if "a" in r else verdicts.report(r, f"{r['title']}, profile {r['profile']}").replace("Network check", "AutoTest", 1))

    @app.post("/api/tests/clear")
    async def tests_clear(body: dict = Body(...)):
        me().store.clear_tests(kind_of(body.get("kind")))
        return {"ok": True}

    # Test ports

    @app.get("/api/lab")
    async def lab():
        return {**await pro().lab.look(), "writes": me().state()["writes"]}

    @app.post("/api/lab")
    async def lab_act(body: dict = Body(...)):
        p, op = pro(), body.get("op")
        if op == "take":
            ports = body.get("ports")
            if not isinstance(ports, list) or not 1 <= len(ports) <= 2:
                raise HTTPException(400, "Choose one adapter, or two.")
            for name in ports:
                p.lab.give(name) if isinstance(name, str) else None
            if len(ports) == 2:
                await asyncio.sleep(1.5)                         # they come back to the device first
            return {"id": (await p.lab.take(ports)).ident}
        port = p.lab.get(body.get("id"))
        if op == "give":
            p.lab.give(port.ident)
            p.runs.pop(port.ident, None)
            return {"ok": True}
        if p.perf.busy():
            raise HTTPException(409, "A performance test is using the test ports. Wait for it, or stop it.")
        if op == "join":
            fixed = {k: body[k] for k in ("address", "ip", "prefix", "gateway", "dns", "vlan", "priority") if k in body}
            got = await port.do("join", 30, **autotest.clean({"name": "port", **fixed}))
            d = got.pop("dhcp")
            return {**got, "step": autotest.judge_dhcp(d, 5000, got["servers"]) if d else None}
        if op == "leave":
            return await port.do("leave", 20)
        if op == "tune":
            mac = words(body, "mac", 20)
            if mac:
                writes()
                ask = confirmed({"mac": mac, "port": port.ident}, body.get("confirm"), f"Give {port.ident} the MAC address {mac}? If a device with that address is on the same network, both lose their connection. The adapter's own address comes back when you give it back.")
                if ask:
                    return ask
            return await port.do("tune", 20, speed=body.get("speed", 0), mac=mac, mtu=autotest.number(body.get("mtu", 1500), 576, 9216, "The largest packet"))
        if op == "cable":
            return await port.do("cable", 30)
        if op == "worse":
            o = {k: body.get(k, 0) for k in ("delay", "jitter", "loss", "rate")}
            if any(o.values()):
                writes()
                ask = confirmed({"worse": o, "port": port.ident}, body.get("confirm"), "Make this wire worse on purpose? What is connected through it feels it until you set it back or give the adapters back.")
                if ask:
                    return ask
            return await port.do("worse", 20, **o)
        raise HTTPException(400, "Unknown action")

    # Performance

    @app.get("/api/perf")
    async def perf_state():
        p = pro()
        p.lab.tidy()
        return {"now": p.perf.now, "ports": [k for k, x in p.lab.ports.items() if len(x.names) == 1], "own": me().watcher.addr["ip"], "link": me().watcher.link.get("speed"), "sizes": perf.SIZES, "rates": perf.RATES, "dscp": [[k, v] for k, v in perf.DSCP.items()],
                "serving": p.host.on(), "serve_left": max(0, round(p.host.until - time.time())), "who": p.host.who, "writes": me().state()["writes"], "free": FREE_MBITS}

    @app.post("/api/perf")
    async def perf_act(body: dict = Body(...)):
        p, op = pro(), body.get("op")
        if op == "stop":
            p.perf.stop()
            return {"ok": True}
        if op == "serve":
            await p.host.turn(body.get("on") is True)
            return {"ok": True}
        if op != "start":
            raise HTTPException(400, "Unknown action")
        if p.perf.busy():
            raise HTTPException(409, "A performance test is running already.")
        if me().busy_with():
            raise HTTPException(409, "Another test is running, and the two would spoil each other.")
        o = perf.options(body)
        a, b, direct = await p.ends(body)
        if not direct and (o["kind"] != "service" or o["rate"] > FREE_MBITS):
            writes()
            most = f"{o['rate']:g} Mb/s" if o["kind"] == "service" else "as much as the port carries"
            what = {k: v for k, v in body.items() if k != "confirm"}
            ask = confirmed(what, body.get("confirm"), f"Send {most} through this network, from {a.name} to {b.name}{' and back' if o['both'] else ''}? Everybody on the way feels it while the test runs.")
            if ask:
                return ask
        p.perf.start(a, b, o, p.kept_perf)
        return {"ok": True, "direct": direct}

    @app.post("/api/peer")
    async def peer(request: Request, body: dict = Body(...)):
        return await pro().host.do(request.client.host if request.client else "", me().watcher.link.get("speed"), body)

    # Switches

    @app.get("/api/switches")
    async def switches():
        return pro().switches()

    @app.post("/api/switches")
    async def switches_act(body: dict = Body(...)):
        p, op = pro(), body.get("op")
        logins = p.logins()
        if op == "login":
            was = next((x for x in logins if x["name"] == body.get("was")), None)
            new = infra.clean_login(body, was)
            if any(x["name"] == new["name"] and x is not was for x in logins):
                raise HTTPException(400, "There is a login with that name already.")
            if was:
                kept = p.t.store.settings()["switches"]
                for s in kept:
                    s["login"] = new["name"] if s["login"] == was["name"] else s["login"]
                p.t.store.set("switches", kept)
                logins[logins.index(was)] = new
            elif len(logins) >= MOST_LOGINS:
                raise HTTPException(400, "That is as many logins as fit.")
            else:
                logins.append(new)
            p.save_logins(logins)
            return infra.shown(new)
        if op == "remove_login":
            p.save_logins([x for x in logins if x["name"] != body.get("name")])
            return {"ok": True}
        if op == "find":
            if not logins:
                raise HTTPException(400, "Add an SNMP login first.")
            if not p.finding:
                p.finding = True
                p.go(p.find_switches())
            return {"ok": True}
        host = str(body.get("host") or "").strip()
        if not _v4(host):
            raise HTTPException(400, "Type an IPv4 address on a private network.")
        if op == "add":
            if not any(x["name"] == body.get("login") for x in logins):
                raise HTTPException(400, "Choose a login.")
            p.add_switches([(host, body["login"])])
            p.start_read(host)
            return {"ok": True}
        if op == "remove":
            p.t.store.set("switches", [s for s in p.t.store.settings()["switches"] if s["host"] != host])
            p.read.pop(host, None)
            return {"ok": True}
        if op == "read":
            p.start_read(host)
            return {"ok": True}
        raise HTTPException(400, "Unknown action")

    @app.get("/api/switch")
    async def switch(host: str):
        got = pro().read.get(host)
        if not got:
            raise HTTPException(404, pro().wrong.get(host) or "This device has not been read yet.")
        return {**{k: v for k, v in got.items() if k != "arp"}, "reading": pro().reading.get(host, "")}

    @app.get("/api/switches/map")
    async def switch_map():
        return infra.graph(list(pro().read.values()))

    @app.get("/api/switches/where")
    async def switch_where(mac: str):
        return {"items": infra.where(list(pro().read.values()), _mac(mac)), "read": len(pro().read)}

    @app.get("/api/switches/path")
    async def switch_path(a: str, b: str):
        got = infra.path(list(pro().read.values()), _mac(a), _mac(b))
        if got is None:
            raise HTTPException(404, "The way between them is not known. Both have to hang on switches that were read, and those have to name each other with LLDP or CDP.")
        return {"hops": got}

    # Cable tests by an Omada switch

    @app.get("/api/cable")
    async def cable():
        return {**pro().cable_state(), "writes": me().state()["writes"]}

    @app.post("/api/cable")
    async def cable_act(body: dict = Body(...)):
        p, op = pro(), body.get("op")
        if op == "login":
            await p.look_omada(omada.clean_login(body))
            return p.cable_state()
        if op == "remove_login":
            p.omada_file.unlink(missing_ok=True)
            p.cable.known = []
            return {"ok": True}
        login = p.omada_login()
        if not login:
            raise HTTPException(409, "Add the Omada controller first.")
        if op == "look":
            await p.look_omada(login)
            return p.cable_state()
        if op != "start":
            raise HTTPException(400, "Unknown action")
        writes()
        if p.cable.busy():
            raise HTTPException(409, "A cable test is running already.")
        # What hangs on the ports may have changed since the page was drawn.
        await p.look_omada(login)
        switch, ports = p.cable.pick(body.get("switch"), body.get("ports"))
        shown = next(s for s in p.cable_state()["switches"] if s["mac"] == switch["mac"])
        for x in shown["ports"]:
            if x["port"] in body["ports"] and x["why"]:
                raise HTTPException(409, f"{x['name']}: {x['why']} The test would cut it off.")
        on = [d["name"] for x in ports for d in x["devices"]]
        behind = any(d["type"] == "switch" for x in ports for d in x["devices"])
        who = f"{', '.join(on[:5])}{f' and {len(on) - 5} more' if len(on) > 5 else ''} lose{'s' if len(on) == 1 else ''} the connection for some seconds" if on else "The controller knows of nothing on it, and what is there loses the connection for some seconds"
        which = f"{', '.join(x['name'] for x in ports)} on {switch['name']}"
        ask = confirmed({"cable": switch["mac"], "ports": sorted(x["port"] for x in ports), "on": sorted(on)}, body.get("confirm"), f"Test the cable on {which}? {who}{', with everything behind it' if behind else ''}.")
        if ask:
            return ask
        p.cable.start(login, switch, ports, lambda r: r.update(id=me().store.add_test("cable", f"{which}", r)))
        return {"ok": True}

    # Captures

    def capture_of(ident: str) -> Path:
        try:
            return capture.find(pro().folder, ident)
        except capture.BadFilter as err:
            raise HTTPException(404, str(err)) from None

    @app.get("/api/captures")
    async def captures():
        p = pro()
        running = [x for x in (p.capture.view(),) if x and x["running"]]
        p.lab.tidy()
        for k, port in list(p.lab.ports.items()):
            try:
                v = (await port.do("state", 5))["capture"]
                if v and v["running"]:
                    running.append({**v, "port": k})
            except LabError:
                continue
        busy = {r["id"] for r in running}
        return {"there": bool(capture.Capture.program()), "running": running, "items": [c for c in capture.listing(p.folder) if c["id"] not in busy], "protocols": list(capture.PROTOCOLS.items()), "sizes": list(capture.SIZES.items()),
                "ports": [[OWN, f"This Port ({me().watcher.iface})"], *([k, f"{'Wire' if len(x.names) == 2 else 'Test Port'} ({k})"] for k, x in p.lab.ports.items())]}

    @app.post("/api/captures")
    async def captures_act(body: dict = Body(...)):
        p, op, port = pro(), body.get("op"), body.get("port", OWN)
        if op == "delete":
            capture_of(str(body.get("id"))).unlink(missing_ok=True)
            return {"ok": True}
        if op not in ("start", "stop"):
            raise HTTPException(400, "Unknown action")
        o = {k: body[k] for k in ("host", "port_number", "protocol", "vlan", "without", "size", "slice", "seconds") if k in body}
        o["port"] = o.pop("port_number", None)
        if port == OWN:
            return await p.capture.start(me().watcher.iface, o) if op == "start" else (await p.capture.stop() or {"ok": True})
        at = p.lab.get(port)
        return await at.do("capture", **o) if op == "start" else await at.do("capture_stop")

    @app.get("/api/capture")
    async def capture_one(id: str):  # noqa: A002
        return {"id": id, **await asyncio.to_thread(capture.summary, capture_of(id))}

    @app.get("/api/capture/rows")
    async def capture_rows(id: str, start: int = 0, find: str = ""):  # noqa: A002
        return await asyncio.to_thread(capture.rows, capture_of(id), max(0, start), 200, find[:60])

    @app.get("/api/capture/packet")
    async def capture_packet(id: str, n: int):  # noqa: A002
        return await asyncio.to_thread(capture.one, capture_of(id), n)

    @app.get("/api/capture/file")
    async def capture_file(id: str):  # noqa: A002
        return FileResponse(capture_of(id), media_type="application/vnd.tcpdump.pcap", filename=f"{id}.pcap")
