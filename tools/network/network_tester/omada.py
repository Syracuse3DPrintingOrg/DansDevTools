"""The cable test that is built into Omada switches, asked for through their controller.

The switch sends pulses into the cable on one port and times the echo: for each pair whether it is whole, broken or
shorted, and how far away. Its controller (a gateway, an OC200, or the software) is signed in to as its own pages do.
Those addresses are not a published interface, so every answer is checked before it is used.

A controller has a certificate of its own making. The first sign-in keeps its fingerprint, and a controller that shows
another one later is not given the password."""

from __future__ import annotations

import asyncio
import hashlib
import http.client
import ipaddress
import json
import re
import ssl
import time
from urllib.parse import quote

MOST_PORTS = 12
WAIT = 150
STATES = {0: ("Good", True), 1: ("Broken or not connected", False), 2: ("Shorted", False), 3: ("Shorted to another pair", False), 4: ("Could not be measured", False), 5: ("Cannot be tested", False), 6: ("Shorted", False)}
MAC = re.compile(r"^([0-9A-F]{2}-){5}[0-9A-F]{2}$")


class OmadaError(Exception):
    """What to tell the person."""


def words(value, most: int = 80) -> str:
    return "".join(c for c in str(value or "") if c.isprintable())[:most]


class Controller:
    """One signed-in run. login: {"host", "port", "user", "password", "print"}; "print" may be missing the first time."""

    def __init__(self, login: dict) -> None:
        self.login, self.token, self.cookies, self.ident, self.print = login, "", {}, "", login.get("print", "")
        self.made = self.connect

    def connect(self) -> http.client.HTTPSConnection:
        context = ssl.create_default_context()
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE        # its fingerprint is checked instead
        c = http.client.HTTPSConnection(self.login["host"], self.login["port"], timeout=15, context=context)
        c.connect()
        seen = hashlib.sha256(c.sock.getpeercert(True)).hexdigest()
        if self.print and seen != self.print:
            c.close()
            raise OmadaError("The controller shows another certificate than before. If you replaced it or updated it, add its login again.")
        self.print = seen
        return c

    def call(self, path: str, body: dict | None = None):
        c = None
        try:
            c = self.made()
            head = {"Content-Type": "application/json", "Omada-Request-Source": "web-local"}
            if self.token:
                head["Csrf-Token"] = self.token
            if self.cookies:
                head["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
            c.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body), head)
            r = c.getresponse()
            for k, v in r.getheaders():
                if k.lower() == "set-cookie" and "=" in v:
                    name, _, rest = v.partition("=")
                    self.cookies[name.strip()] = rest.split(";")[0]
            raw = r.read(4_000_000)
            if r.status in (301, 302, 401, 403):
                raise OmadaError("The controller ended the session, or this account may not do that. A cable test needs an account that may change things.")
            got = json.loads(raw)
        except (OSError, ValueError, http.client.HTTPException):
            raise OmadaError("The controller does not answer as an Omada controller does. Check its address and port.") from None
        finally:
            if c:
                c.close()
        if not isinstance(got, dict):
            raise OmadaError("The controller does not answer as an Omada controller does.")
        code = got.get("errorCode")
        if code == -30109:
            raise OmadaError("The controller refuses this user name or password.")
        if code != 0:
            raise OmadaError(f"The controller refuses the request (error {code if isinstance(code, int) else 'unknown'}). The account may only be allowed to look.")
        return got.get("result")

    def __enter__(self) -> Controller:
        self.ident = quote(words((self.call("/api/info") or {}).get("omadacId")), safe="")
        if not self.ident:
            raise OmadaError("The controller does not answer as an Omada controller does.")
        got = self.call(f"/{self.ident}/api/v2/login", {"username": self.login["user"], "password": self.login["password"]})
        self.token = words((got or {}).get("token"), 500)
        return self

    def __exit__(self, *_) -> None:
        try:
            self.call(f"/{self.ident}/api/v2/logout", {})
        except OmadaError:
            pass

    def sites(self) -> list[tuple[str, str]]:
        # Rows of this list also hold the password the switches share: only the two fields are ever taken out.
        rows = (self.call(f"/{self.ident}/api/v2/sites?currentPage=1&currentPageSize=100") or {}).get("data") or []
        return [(quote(words(r.get("id")), safe=""), words(r.get("name"))) for r in rows if isinstance(r, dict) and r.get("id")]

    def switches(self) -> list[dict]:
        """Every switch that can test a cable, with its ports and what is on each."""
        out = []
        for site, name in self.sites():
            for d in self.call(f"/{self.ident}/api/v2/sites/{site}/devices") or []:
                if not isinstance(d, dict) or d.get("type") != "switch" or d.get("statusCategory") != 1 or not MAC.match(str(d.get("mac"))):
                    continue
                try:
                    raw = self.call(self.path(site, d["mac"], "ports")) or []
                except OmadaError:
                    continue                                       # an older switch without the test
                out.append({"site": site, "site_name": name, "mac": d["mac"], "name": words(d.get("name")) or d["mac"], "model": words(d.get("model")), "ip": words(d.get("ip")), "ports": [port(p) for p in raw if isinstance(p, dict) and isinstance(p.get("port"), int)]})
        return out

    def path(self, site: str, mac: str, what: str) -> str:
        return f"/openapi/v1/{self.ident}/sites/{site}/cable-test/device/{mac}/{what}/switch"

    def start(self, site: str, mac: str, ports: list[dict]) -> None:
        self.call(self.path(site, mac, "start"), {"portList": [{"port": p["port"], **({"standardPort": p["standard"]} if p["standard"] else {})} for p in ports]})

    def result(self, site: str, mac: str) -> tuple[int, list[dict]]:
        got = self.call(self.path(site, mac, "full-results")) or {}
        return got.get("status") if isinstance(got.get("status"), int) else 0, [outcome(r) for r in got.get("data") or [] if isinstance(r, dict) and isinstance(r.get("port"), int)]

    def progress(self, site: str, mac: str) -> int:
        got = self.call(self.path(site, mac, "increment-results")) or {}
        return got.get("status") if isinstance(got.get("status"), int) else 0


def port(p: dict) -> dict:
    """One port. "why" is why it cannot be tested, "" when it can."""
    on = [{"name": words(d.get("name")) or words(d.get("mac")), "mac": words(d.get("mac")).upper(), "ip": words(d.get("ip")), "type": words(d.get("type") or d.get("deviceType")).lower(), "client": d.get("isClient") is True} for d in (p.get("downlinkDevices") or [])[:300] if isinstance(d, dict)]
    why = ""
    if p.get("editEnable") is not True:
        why = "This is the way to the controller." if p.get("isUpperPort") else "The port is turned off." if p.get("isDisabled") else "Not a copper port." if p.get("type") != 1 else "The controller does not allow a test here."
    standard = p.get("standardPort")
    good = isinstance(standard, dict) and all(isinstance(v, int) for v in standard.values())
    return {"port": p["port"], "name": words(p.get("name")) or f"Port{p['port']}", "standard": {k: standard[k] for k in ("unit", "slot", "port") if k in standard} if good else None, "devices": on, "why": why}


def metres(n) -> str:
    """The switch does not tell short lengths apart."""
    return "" if isinstance(n, bool) or not isinstance(n, (int, float)) or n < 0 else "under 10 m" if n < 10 else f"{n:g} m"


def outcome(r: dict) -> dict:
    """One tested port as {"port", "tone", "says", "pairs": [{"pair", "says", "length", "ok"}]}."""
    states, lengths = r.get("stateList") or [], r.get("lengthList") or []
    pairs = []
    for i, s in enumerate(states[:4]):
        says, ok = STATES.get(s, STATES[4])
        pairs.append({"pair": i + 1, "says": says, "ok": ok, "length": metres(lengths[i]) if i < len(lengths) else ""})
    whole, length = r.get("state"), metres(r.get("length"))
    if whole == 5:
        return {"port": r["port"], "tone": "warn", "says": "This port cannot test its cable.", "pairs": pairs}
    bad = [p for p in pairs if not p["ok"]]
    if whole == 0 and not bad:
        return {"port": r["port"], "tone": "ok", "says": "The cable is good" + (f", about {length} long." if length else "."), "pairs": pairs}
    if bad and len(bad) == len(pairs) and all(p["says"] == STATES[1][0] for p in bad) and len({p["length"] for p in bad}) == 1:
        return {"port": r["port"], "tone": "bad", "says": "All pairs end" + (f" at {bad[0]['length']}" if bad[0]["length"] else " open") + ": the cable is cut there, or nothing is plugged in at its far end.", "pairs": pairs}
    if bad:
        return {"port": r["port"], "tone": "bad", "says": ". ".join(f"Pair {p['pair']}: {p['says'].lower()}" + (f", {p['length']} from the switch" if p["length"] else "") for p in bad) + ".", "pairs": pairs}
    return {"port": r["port"], "tone": "bad" if whole in (1, 2, 3, 6) else "warn", "says": STATES.get(whole, STATES[4])[0] + (f", {length} from the switch." if length else "."), "pairs": pairs}


def above(switches: list[dict], macs: set[str], ips: set[str]) -> set[tuple[str, int]]:
    """The ports this device is reached through: (switch, port), from its own up to the controller."""
    out: set[tuple[str, int]] = set()
    looking = {m.upper().replace(":", "-") for m in macs if m}
    while True:
        found = {(s["mac"], p["port"]) for s in switches for p in s["ports"] if any(d["mac"] in looking or d["ip"] and d["ip"] in ips for d in p["devices"])} - out
        if not found:
            return out
        out |= found
        looking |= {mac for mac, _ in found}


def clean_login(raw: dict) -> dict:
    host = str(raw.get("host") or "").strip()
    host = re.sub(r"^https?://", "", host).rstrip("/")
    name, _, port_ = host.partition(":")
    try:
        if not ipaddress.IPv4Address(name).is_private:
            raise ValueError
        number = int(port_ or 443)
        if not 1 <= number <= 65535:
            raise ValueError
    except ValueError:
        raise OmadaError("Type the controller's address on a private network, with its port when it is not 443, such as 192.0.2.1:8043.") from None
    user, password = raw.get("user"), raw.get("password")
    if not isinstance(user, str) or not 1 <= len(user) <= 128 or not isinstance(password, str) or not 1 <= len(password) <= 200:
        raise OmadaError("Type the user name and password.")
    return {"host": name, "port": number, "user": user, "password": password}


class CableTest:
    """One test at a time. `now` is what the page shows."""

    def __init__(self, made=Controller) -> None:
        self.made, self.now, self.task = made, None, None
        self.known: list[dict] = []

    def busy(self) -> bool:
        return bool(self.task and not self.task.done())

    async def look(self, login: dict) -> tuple[list[dict], str]:
        def run():
            with self.made(login) as c:
                return c.switches(), c.print
        self.known, seen = await asyncio.to_thread(run)
        return self.known, seen

    def pick(self, mac, numbers) -> tuple[dict, list[dict]]:
        switch = next((s for s in self.known if s["mac"] == mac), None)
        if not switch:
            raise OmadaError("That switch is not in the list any more. Read the list again.")
        if not isinstance(numbers, list) or not 1 <= len(numbers) <= MOST_PORTS:
            raise OmadaError(f"Choose one to {MOST_PORTS} ports.")
        ports = [p for p in switch["ports"] if p["port"] in numbers]
        if len(ports) != len(set(map(str, numbers))):
            raise OmadaError("That port is not on this switch.")
        for p in ports:
            if p["why"]:
                raise OmadaError(f"{p['name']}: {p['why']}")
        return switch, ports

    def start(self, login: dict, switch: dict, ports: list[dict], done) -> None:
        self.now = {"running": True, "t": time.time(), "switch": switch["name"], "mac": switch["mac"], "ports": [{"port": p["port"], "name": p["name"], "devices": [d["name"] for d in p["devices"]][:20]} for p in ports], "results": [], "tone": "", "says": "Measuring."}

        def run() -> tuple[int, list[dict]]:
            with self.made(login) as c:
                c.start(switch["site"], switch["mac"], ports)
                end = time.monotonic() + WAIT
                while time.monotonic() < end:
                    time.sleep(PAUSE)
                    if c.progress(switch["site"], switch["mac"]) != 1:
                        break
                return c.result(switch["site"], switch["mac"])

        async def go() -> None:
            r = self.now
            try:
                status, results = await asyncio.to_thread(run)
                wanted = {p["port"] for p in ports}
                r["results"] = [x for x in results if x["port"] in wanted]
                r.update(summary(r["results"], len(wanted), status))
            except OmadaError as err:
                r.update(tone="warn", says=str(err))
            r["running"] = False
            if r["results"]:
                done(r)
        self.task = asyncio.get_running_loop().create_task(go())


PAUSE = 3.0


def summary(results: list[dict], asked: int, status: int) -> dict:
    if not results:
        return {"tone": "warn", "says": "The switch did not finish in time." if status in (1, 3) else "The switch gave no result."}
    if asked == 1:
        return {"tone": results[0]["tone"], "says": results[0]["says"]}
    bad = [r for r in results if r["tone"] == "bad"]
    return {"tone": "bad" if bad else "ok" if all(r["tone"] == "ok" for r in results) and len(results) == asked else "warn", "says": f"{len(bad)} of {asked} cables have a fault." if bad else f"{sum(r['tone'] == 'ok' for r in results)} of {asked} cables are good."}
