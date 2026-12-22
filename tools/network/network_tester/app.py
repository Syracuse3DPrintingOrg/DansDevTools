"""The network tester: is this network working, what is on it, which port is this, is it slow, and lookups.

GET  /api/state                    the port, the network, the check that runs or ran last, the switches
POST /api/check                    {"op": "start" | "stop"}
GET  /api/checks, /api/checks/<id>  earlier checks;  GET /api/checks/<id>/report  as text;  POST /api/checks/clear
GET  /api/devices?scope=&rev=      the list;  POST /api/devices/sweep {"range": text}  .../known  .../stop
GET  /api/device?scope=&key=       one device;  POST /api/device {"op": "edit" | "look" | "ping" | "forget" | "wake", ...}
GET  /api/port                     the switch port, VLANs, the port light;  POST /api/port {"op": "blink" | "announce", ...}
GET  /api/ping?since=&run=, POST /api/ping        pings that go on
GET  /api/path, POST /api/path                    the way to a target, hop by hop
GET  /api/lan, POST /api/lan                      iperf3, as client and as server
GET  /api/internet, POST /api/internet            the speed test
POST /api/lookup/<what>            dns, port, tls, whois, mac, subnet, wifi
GET  /api/qr?text=                 an address as a code to scan
POST /api/settings, GET /api/summary
AutoTest, test ports, performance, switches and captures are in pro.py.
"""

from __future__ import annotations

import asyncio
import os
import socket
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from benchkit import gate, web

from . import __version__, devices, ear, icmp, lookups, pro, speed, system, verdicts, wire
from . import uibroker_theme as theme
from .check import Checker
from .store import Store
from .watch import Watcher

STATIC = Path(__file__).parent / "static"
TOOL = "network"


class Tester:
    """Everything that runs, in one place."""

    def __init__(self, state_dir: Path) -> None:
        self.store = Store(state_dir / "network.db")
        self.ear = ear.Ear()
        self.devices = devices.Devices(self.store, self.ear)
        self.ear.on_arp = self.devices.arp
        self.watcher = Watcher(self.store, self.ear, self.devices, state_dir)
        self.checker = Checker(self.ear, self.store, self.watcher)
        self.watcher.checker = self.checker
        self.monitor, self.iperf, self.internet = speed.Monitor(), speed.Iperf(), speed.Internet()
        self.path: icmp.Path | None = None
        self.path_task: asyncio.Task | None = None
        self.naming: asyncio.Task | None = None
        self.confirms = gate.Confirmations()
        self.port_wanted = 0.0
        self.pro = pro.Pro(self, state_dir)

    async def close(self) -> None:
        await self.pro.close()
        self.monitor.stop()
        self.stop_path()
        self.iperf.stop()
        self.internet.stop()
        self.checker.stop()
        await self.iperf.serve(False)
        await self.watcher.stop()
        await asyncio.sleep(0)
        self.store.close()

    # State -----------------------------------------------------------------------------------

    def network_name(self) -> str:
        return self.store.network_name(self.watcher.network) if self.watcher.network else ""

    def last(self) -> dict | None:
        """The check on the page: the one running, or the last one, with a mark when the cable has moved since."""
        if self.checker.now:
            return self.checker.now
        rows = self.store.checks()
        if not rows:
            return None
        got = self.store.check(rows[0]["id"])
        before = self.store.check_before(got["network"], got["id"])
        self.checker.now = {**got, "running": False, "changes": verdicts.compare(before, got) if before else []}
        return self.checker.now

    def state(self) -> dict:
        link, addr, last = self.watcher.link, self.watcher.addr, self.last()
        stale = bool(last and not last["running"] and self.watcher.changed > last["t"])
        return {"version": __version__, "writes": gate.writes_state(TOOL)["on"], "iface": self.watcher.iface,
                "link": {k: link.get(k) for k in ("up", "speed", "duplex", "wifi", "present")}, "address": addr["ip"],
                "subnet": addr["subnet"], "network": self.watcher.network, "network_name": self.network_name(),
                "check": last, "stale": stale, "steps": [list(s) for s in verdicts.STEPS], "devices": self.devices.counts(),
                "listening": self.ear.ok, "busy": self.busy_with()}

    def busy_with(self) -> str:
        """What is loading the line now, so that two tests do not spoil each other."""
        return "lan" if self.iperf.busy() else "internet" if self.internet.busy() else "check" if self.checker.busy() else "perf" if self.pro.perf.busy() else ""

    def summary(self) -> dict:
        link, last = self.watcher.link, self.checker.now
        counts = self.devices.counts()
        many = f"{counts['here']} device{'s' if counts['here'] != 1 else ''}" if counts["here"] > 1 else ""
        if not link.get("up"):
            return {"text": "No cable", "tone": "", "badge": "", "alerts": []}
        if last and last["running"]:
            return {"text": "Checking", "tone": "", "badge": "", "alerts": []}
        settings = self.store.settings()
        alerts = []
        if last and last["tone"] == "bad" and last.get("id") and time.time() - last["t"] < 86400:
            alerts.append({"id": f"check-{last['id']}", "title": last["says"], "text": last["do"], "tone": "bad"})
        if settings["watch"] and counts["new"]:
            alerts.append({"id": f"new-{self.watcher.network}-{counts['new']}", "tone": "warn",
                           "title": f"{counts['new']} new device{'s' if counts['new'] != 1 else ''} on this network", "text": "See Devices in the Network Tester."})
        if last and last["t"] > self.watcher.changed and last["tone"]:
            word = {"ok": "Works", "warn": "Look at " + _step_name(last), "bad": _step_name(last) + " fault"}[last["tone"]]
        else:
            word = verdicts.speed_text(link.get("speed")) or "Link up"
        return {"text": ", ".join(filter(None, (word, many))), "tone": last["tone"] if last and last["t"] > self.watcher.changed else "",
                "badge": str(counts["new"]) if counts["new"] else "", "alerts": alerts}

    # The switch port -----------------------------------------------------------------------------

    def port(self) -> dict:
        self.port_wanted = time.monotonic()
        self.ear.listen_vlans(True)
        now = time.time()
        near, link = self.ear.current(), self.watcher.link
        waited = now - self.ear.since if self.ear.ok else 0
        vlans = sorted(self.ear.vlans.values(), key=lambda v: v["id"])
        named = {v["id"]: v["name"] for n in near for v in n["vlans"]}
        says = ear.port_says(near, bool(link.get("up")), self.ear.ok, self.ear.why, waited, vlans)
        return {**says, "waited": round(waited), "neighbours": [_neighbour(n, now) for n in near[:8]],
                "vlans": [{**v, "name": named.get(v["id"], "")} for v in vlans[:64]], "vlan_seconds": round(now - self.ear.vlans_since) if self.ear.tags else 0,
                "blinking": self.ear.is_blinking(), "blink_left": max(0, round(self.ear.blink_until - now)) if self.ear.is_blinking() else 0,
                "can_blink": self.ear.ok and bool(link.get("up")), "writes": gate.writes_state(TOOL)["on"], "speed": verdicts.speed_text(link.get("speed"))}

    # A path -----------------------------------------------------------------------------------------

    def stop_path(self) -> None:
        if self.path_task:
            self.path_task.cancel()
            self.path_task = None

    async def start_path(self, host: str) -> None:
        self.stop_path()
        ip = await icmp.resolve(host)
        if not ip:
            raise HTTPException(400, f"There is no address for {host}. Check the spelling.")
        if ":" in ip:
            raise HTTPException(400, "Only IPv4 paths can be followed. Type an IPv4 address.")
        try:
            self.path = icmp.Path(host, ip, 1.0, self.watcher.iface)
        except OSError:
            raise HTTPException(503, "This device does not let the tool ping.") from None
        self.path_task = asyncio.get_running_loop().create_task(self.path.run(600))

    async def path_state(self) -> dict:
        p = self.path
        if not p:
            return {"running": False, "target": "", "hops": [], "says": "", "tone": ""}
        hops = p.table()
        missing = [h["ip"] for h in hops if h["ip"] and h["ip"] not in p.names][:8]
        for ip in missing:
            p.names[ip] = ""
        if missing:
            self.naming = asyncio.get_running_loop().create_task(self._name_hops(p, missing))
        near = _inside(p.ip, self.watcher.addr["subnet"])
        said = icmp.path_says(hops, p.target, p.length < icmp.MAX_HOPS, near) if p.rounds >= 3 else {"tone": "", "says": "Following the path."}
        return {"running": p.running, "target": p.target, "ip": p.ip, "rounds": p.rounds, "hops": hops, **said}

    async def _name_hops(self, p: icmp.Path, ips: list[str]) -> None:
        from . import dns
        servers = system.resolvers()[:1]

        async def one(ip: str) -> None:
            t = self.devices.here
            if t and ip in t.by_ip:
                p.names[ip] = t.row(t.rows[t.by_ip[ip]])["title"]
                return
            try:
                names = dns.values(await dns.ask(servers[0], dns.reverse_name(ip), 12, 2.0), 12) if servers else []
            except dns.DnsError:
                names = []
            p.names[ip] = str(names[0]).rstrip(".")[:100] if names else ""
        await asyncio.gather(*(one(ip) for ip in ips))


def _step_name(check: dict) -> str:
    return verdicts.TITLES.get(check.get("step", ""), "network").lower() if check["tone"] == "warn" else verdicts.TITLES.get(check.get("step", ""), "Network")


def _inside(ip: str, subnet: str) -> bool:
    import ipaddress
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network(subnet)
    except ValueError:
        return False


def _neighbour(n: dict, now: float) -> dict:
    """One neighbour's facts, as rows to show."""
    poe = n["poe"]
    power = ""
    if poe:
        power = "On" if poe["on"] else "Offered, not in use"
        if poe["class"] is not None:
            power += f", class {poe['class']} (up to {wire.POE_CLASS_WATTS.get(poe['class'], 0):g} W)"
        if poe["watts"]:
            power += f", {poe['watts']:g} W given"
    facts = [["Switch", n["name"]], ["Port", n["port"]], ["Port Name", n["port_label"]], ["Model", n["model"]], ["Description", n["about"]],
             ["Address", n["address"]], ["Untagged VLAN", str(n["vlan"]) if n["vlan"] else ""],
             ["VLANs on the Port", ", ".join(f"{v['id']} {v['name']}".strip() for v in n["vlans"])],
             ["Voice VLAN", str(n["voice_vlan"]) if n["voice_vlan"] else ""], ["Power (PoE)", power], ["Port Speed", n["speed"]],
             ["Largest Packet", f"{n['mtu']} bytes" if n["mtu"] else ""], ["Kind", ", ".join(n["does"])], ["MAC Address", n["mac"]], ["Heard By", n["protocol"]]]
    return {"title": n["name"] or n["address"] or n["chassis"], "switch": ear.is_switch(n), "protocol": n["protocol"], "ago": round(now - n["seen"]),
            "port": n["port_label"] or n["port"], "facts": [f for f in facts if f[1]]}


def _text(body: dict, key: str, limit: int, need: bool = False) -> str:
    value = body.get(key, "")
    if not isinstance(value, str):
        raise HTTPException(400, f"{key} must be text")
    value = " ".join(value.split()) if key != "note" else value.strip()
    if len(value) > limit:
        raise HTTPException(400, f"That is too long. The most is {limit} characters.")
    if need and not value:
        raise HTTPException(400, "Fill this in first.")
    return value


def create_app(state_dir: Path | None = None, watch: bool = True) -> FastAPI:
    state_dir = state_dir or Path(os.environ.get("NETWORK_STATE_DIR", "state"))
    state_dir.mkdir(parents=True, exist_ok=True)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.tester = Tester(state_dir)
        tidy = None
        if watch:
            app.state.tester.watcher.start()
            system.keep_capabilities()
            tidy = asyncio.create_task(_tidy(app.state.tester))
        yield
        if tidy:
            tidy.cancel()
        await app.state.tester.close()

    async def _tidy(t: Tester) -> None:
        """Stops listening for VLANs once nobody looks at the Port page."""
        while True:
            await asyncio.sleep(5)
            if time.monotonic() - t.port_wanted > 15 and not t.checker.busy():
                t.ear.listen_vlans(False)

    app = FastAPI(title="Network Tester", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static/touch", StaticFiles(directory=web.TOUCH), name="touch")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    def me() -> Tester:
        return app.state.tester

    @app.middleware("http")
    async def origin_guard(request: Request, call_next):
        if not web.same_origin(request.method, request.headers.get("origin"), request.headers.get("host")):
            return JSONResponse({"detail": "Refused: this request came from another site's page."}, status_code=403)
        return await call_next(request)

    def writes() -> None:
        try:
            gate.require_writes(TOOL)
        except gate.WritesOff as err:
            raise HTTPException(403, str(err)) from None

    def confirmed(action: dict, token, says: str) -> dict | None:
        """None when this one was confirmed, else what to ask."""
        if me().confirms.redeem(token if isinstance(token, str) else "", action):
            return None
        return {"confirm": me().confirms.issue(action), "says": says}

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "version": __version__, "listening": me().ear.ok}

    @app.get("/favicon.ico")
    async def favicon():
        return Response((STATIC / "favicon.ico").read_bytes(), media_type="image/x-icon")

    @app.get("/")
    @app.get("/panel")
    async def panel(request: Request):
        text = web.page((STATIC / "panel.html").read_text(), request.cookies, theme, desk=request.url.path == "/").replace("__V__", __version__)
        return Response(text, media_type="text/html", headers={"cache-control": "no-store"})

    @app.get("/api/state")
    async def state():
        return me().state()

    @app.get("/api/summary")
    async def summary():
        return me().summary()

    # Check -------------------------------------------------------------------------------------

    @app.post("/api/check")
    async def check(body: dict = Body(...)):
        t = me()
        if body.get("op") == "stop":
            t.checker.stop()
        elif body.get("op") == "start":
            if t.busy_with() in ("lan", "internet", "perf"):
                raise HTTPException(409, "A speed test is running, and it would spoil the check. Stop it or wait for it.")
            t.checker.start()
        else:
            raise HTTPException(400, "Unknown action")
        return {"ok": True}

    @app.get("/api/checks")
    async def checks():
        return {"items": me().store.checks()}

    def one_check(ident: int) -> dict:
        got = me().store.check(ident)
        if not got:
            raise HTTPException(404, "That check is no longer kept")
        before = me().store.check_before(got["network"], ident) if got["network"] else None
        return {**got, "running": False, "changes": verdicts.compare(before, got) if before else []}

    @app.get("/api/checks/{ident}")
    async def check_one(ident: int):
        return one_check(ident)

    @app.get("/api/checks/{ident}/report")
    async def check_report(ident: int):
        got = one_check(ident)
        return PlainTextResponse(verdicts.report(got, me().store.network_name(got["network"])))

    @app.post("/api/checks/clear")
    async def checks_clear():
        me().store.clear_checks()
        if not me().checker.busy():
            me().checker.now = None
        return {"ok": True}

    # Devices -------------------------------------------------------------------------------------

    def scope_of(value) -> str:
        return "range" if value == "range" else "here"

    @app.get("/api/devices")
    async def device_list(scope: str = "here", rev: int = 0):
        d = me().devices
        if scope != "range":
            d.wanted = time.monotonic()
        t = d.table(scope_of(scope))
        head = {"sweep": d.progress, "online": bool(d.here), "subnet": t.subnet if t else "", "range": d.other.subnet if d.other else "",
                "name": me().network_name() if scope != "range" else "", "network": me().watcher.network}
        if not t:
            return {**head, "rev": 0, "items": [], "last_sweep": 0, "limited": "", "sweeps": 0}
        head.update(rev=t.rev, last_sweep=t.last_sweep, limited=t.limited, first_time=t.first_time)
        return head if rev == t.rev and rev else {**head, "items": t.listing()}

    @app.post("/api/devices/sweep")
    async def sweep(body: dict = Body(default={})):
        try:
            me().devices.sweep(_text(body, "range", 60))
        except devices.BadRange as err:
            raise HTTPException(400, str(err)) from None
        return {"ok": True}

    @app.post("/api/devices/stop")
    async def sweep_stop():
        me().devices.stop()
        return {"ok": True}

    @app.post("/api/devices/known")
    async def all_known(body: dict = Body(default={})):
        me().devices.all_known(scope_of(body.get("scope")))
        return {"ok": True}

    def find(scope, key) -> tuple[devices.Table, dict]:
        t = me().devices.table(scope_of(scope))
        got = t.detail(key) if t and isinstance(key, str) and len(key) < 60 else None
        if not got:
            raise HTTPException(404, "That device is no longer in the list")
        return t, got

    @app.get("/api/device")
    async def device(key: str, scope: str = "here"):
        return find(scope, key)[1]

    @app.post("/api/device")
    async def device_act(body: dict = Body(...)):
        t, d = find(body.get("scope"), body.get("key"))
        op, scope, all_ = body.get("op"), scope_of(body.get("scope")), me()
        if op == "edit":
            all_.devices.edit(scope, d["key"], _text(body, "name", 60) if "name" in body else None,
                              _text(body, "note", 500) if "note" in body else None, body.get("known") is True)
            return {"ok": True}
        if op == "look":
            await asyncio.wait_for(all_.devices.look(scope, d["key"]), 45)
            return find(scope, d["key"])[1]
        if op == "ping":
            return await icmp.ping(d["ip"], 10, 0.2, 1.0)
        if op == "forget":
            all_.devices.forget(scope, d["key"])
            return {"ok": True}
        if op == "wake":
            writes()
            if not d["mac"] or scope != "here":
                raise HTTPException(409, "Only a device on this network, with a MAC address, can be woken.")
            ask = confirmed({"wake": d["mac"]}, body.get("confirm"), f"Wake {d['title']}? It starts only if it is set to wake from the network.")
            if ask:
                return ask
            try:
                devices.wake(d["mac"], all_.watcher.addr["ip"], all_.watcher.addr["subnet"])
            except (OSError, ValueError):
                raise HTTPException(503, "The packet could not be sent. Check the link.") from None
            return {"ok": True, "says": f"Sent. {d['title']} should answer within a minute."}
        raise HTTPException(400, "Unknown action")

    # Port --------------------------------------------------------------------------------------------

    @app.get("/api/port")
    async def port():
        return me().port()

    @app.post("/api/port")
    async def port_act(body: dict = Body(...)):
        t = me()
        if body.get("op") == "blink":
            if body.get("on") is not True:
                t.ear.stop_blink()
            elif not t.watcher.link.get("up") or not t.ear.blink(300):
                raise HTTPException(409, "The port light cannot be blinked without a link." if t.ear.ok else t.ear.why or "The port light cannot be blinked right now.")
            return {"ok": True}
        if body.get("op") == "announce":
            writes()
            if not t.ear.ok or not t.watcher.link.get("up"):
                raise HTTPException(409, "There is no link to announce on.")
            ask = confirmed({"announce": t.watcher.iface}, body.get("confirm"),
                            "Send this tester's name to the switch with LLDP? It then shows in the switch's list of neighbours for 30 seconds, and many switches answer at once.")
            if ask:
                return ask
            frame = wire.lldp_announce(t.ear.mac, t.watcher.iface, socket.gethostname(), "Network Tester", t.watcher.addr["ip"])
            for _ in range(3):
                t.ear.send(frame)
                await asyncio.sleep(0.3)
            return {"ok": True, "says": "Sent. The answer shows here when the switch gives one."}
        raise HTTPException(400, "Unknown action")

    # Speed and path -------------------------------------------------------------------------------------

    def host_of(body: dict) -> str:
        host = speed.good_host(body.get("host"))
        if not host:
            raise HTTPException(400, "Type a name such as example.com, or an address.")
        return host

    @app.get("/api/ping")
    async def ping_state(since: int = 0, run: int = 0):
        t = me()
        return {**t.monitor.snapshot(since, run), "chosen": t.store.settings()["ping"], "gateway": t.watcher.addr["gateway"]}

    @app.post("/api/ping")
    async def ping_act(body: dict = Body(...)):
        t = me()
        if body.get("op") == "stop":
            t.monitor.stop()
            return {"ok": True}
        chosen = body.get("targets", t.store.settings()["ping"])
        if not isinstance(chosen, list) or not 1 <= len(chosen) <= speed.MAX_TARGETS:
            raise HTTPException(400, f"Pick one to {speed.MAX_TARGETS} targets.")
        gap = body.get("gap", 1.0)
        if gap not in (0.2, 0.5, 1, 1.0, 5, 5.0):
            raise HTTPException(400, "Pick how often from the list.")
        wanted, names = [], []
        for c in chosen:
            if c == "gateway":
                if not t.watcher.addr["gateway"]:
                    if len(chosen) == 1:
                        raise HTTPException(409, "There is no router on this network to ping.")
                    names.append(c)
                    continue
                wanted.append({"name": "Router", "host": t.watcher.addr["gateway"]})
                names.append(c)
                continue
            host = host_of({"host": c})
            known = t.devices.here
            key = known.by_ip.get(host) if known else None
            title = known.row(known.rows[key])["title"] if key in (known.rows if known else {}) else ""
            wanted.append({"name": title or {"1.1.1.1": "Internet"}.get(host, host), "host": host})
            names.append(host)
        if not wanted:
            raise HTTPException(409, "There is nothing to ping. Plug a cable in first.")
        try:
            await t.monitor.start(wanted, float(gap), "")
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        t.store.set("ping", list(dict.fromkeys(names)))
        return {"ok": True}

    @app.get("/api/path")
    async def path_state():
        return await me().path_state()

    @app.post("/api/path")
    async def path_act(body: dict = Body(...)):
        if body.get("op") == "stop":
            me().stop_path()
        else:
            await me().start_path(host_of(body))
        return {"ok": True}

    def free_line() -> None:
        busy = me().busy_with()
        if busy:
            raise HTTPException(409, {"check": "A check is running. It takes a few seconds.", "lan": "A LAN speed test is running already.",
                                      "internet": "An internet speed test is running already.", "perf": "A performance test is running."}[busy])

    @app.get("/api/lan")
    async def lan_state():
        t = me()
        i = t.iperf
        return {"there": i.there(), "serving": i.serving(), "serve_left": max(0, round(i.server_until - time.time())) if i.serving() else 0,
                "address": t.watcher.addr["ip"], "result": i.result, "found": i.found, "link": t.watcher.link.get("speed")}

    @app.post("/api/lan")
    async def lan_act(body: dict = Body(...)):
        t, op = me(), body.get("op")
        if op == "stop":
            t.iperf.stop()
            return {"ok": True}
        if op == "serve" and body.get("on") is False:
            await t.iperf.serve(False)
            return {"ok": True}
        if op == "find":
            t.iperf.found = await t.devices.find_port(5201)
            return {"found": t.iperf.found}
        if not t.iperf.there():
            raise HTTPException(503, "The iperf3 program is not on this device. Install the tool again from the DDT console.")
        if op == "serve":
            await t.iperf.serve(True)
            return {"ok": True}
        if op == "run":
            seconds = body.get("seconds", 5)
            if seconds not in (5, 10, 30):
                raise HTTPException(400, "Pick how long from the list.")
            host = host_of(body)
            free_line()
            t.iperf.run(host, seconds, t.watcher.link.get("speed"))
            return {"ok": True}
        raise HTTPException(400, "Unknown action")

    @app.get("/api/internet")
    async def internet_state():
        return {**me().internet.state, "sizes": speed.SIZES, "link": me().watcher.link.get("speed")}

    @app.post("/api/internet")
    async def internet_act(body: dict = Body(...)):
        if body.get("op") == "stop":
            me().internet.stop()
            return {"ok": True}
        size = body.get("size")
        if not isinstance(size, str) or size not in speed.SIZES:
            raise HTTPException(400, "Pick how much from the list.")
        free_line()
        me().internet.run(size, me().watcher.link.get("speed"))
        return {"ok": True}

    # Lookups ------------------------------------------------------------------------------------------------

    @app.post("/api/lookup/{what}")
    async def lookup(what: str, body: dict = Body(...)):
        g = body.get
        try:
            if what == "dns":
                return await lookups.dns_lookup(g("name"), str(g("type", "common"))[:10], str(g("server", "auto"))[:60], system.resolvers(), me().watcher.iface)
            if what == "port":
                return await lookups.port_test(g("host"), g("port"))
            if what == "scan":
                return await lookups.port_scan(g("host"), g("first"), g("last"))
            if what == "tls":
                return await lookups.certificate(g("host"), g("port", 443))
            if what == "whois":
                return await lookups.whois(g("what"))
            if what == "mac":
                got = lookups.mac(g("mac"))
                t, n = me().devices.here, lookups.oui.norm(str(g("mac"))[:40])
                hit = next((d for d in t.rows.values() if n and lookups.oui.norm(d["mac"]) == n), None) if t else None
                if hit:
                    got["facts"].insert(0, ["On This Network", f"{t.row(hit)['title']}, {hit['ip']}"])
                return got
            if what == "subnet":
                return lookups.subnet(g("network"), g("inside", ""))
            if what == "wifi":
                return lookups.wifi_code(g("name"), g("password"), g("security"), g("hidden") is True)
        except lookups.Wrong as err:
            raise HTTPException(400, str(err)) from None
        raise HTTPException(404, "There is no such lookup")

    @app.get("/api/qr")
    async def qr_code(text: str):
        if not text.startswith(("http://", "https://")) or len(text) > 200:
            raise HTTPException(400, "Only a web address can be shown as a code here.")
        return Response(lookups.code(text), media_type="image/svg+xml", headers={"cache-control": "max-age=3600"})

    pro.routes(app, me, writes, confirmed)

    # Settings --------------------------------------------------------------------------------------------------

    @app.get("/api/settings")
    async def get_settings():
        s = me().store.settings()
        return {**s, "ports": system.interfaces(), "using": me().watcher.iface, "network_name": me().network_name(), "network": me().watcher.network}

    @app.post("/api/settings")
    async def settings(body: dict = Body(...)):
        t = me()
        for key in ("auto_check", "watch"):
            if key in body:
                if not isinstance(body[key], bool):
                    raise HTTPException(400, f"{key} is on or off")
                t.store.set(key, body[key])
        if "iface" in body:
            if body["iface"] not in ("", *(i["name"] for i in system.interfaces())):
                raise HTTPException(400, "That port is no longer there. Pick another one.")
            t.store.set("iface", body["iface"])
        if "network_name" in body:
            if not t.watcher.network:
                raise HTTPException(409, "There is no network to name. Plug a cable in first.")
            t.store.rename_network(t.watcher.network, _text(body, "network_name", 40))
        return {"ok": True}

    return app
