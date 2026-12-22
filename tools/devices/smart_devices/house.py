"""The devices: finding them, keeping what they say fresh, and doing one thing to one of them.

Known devices are asked in turn, slowly: each every few minutes when nobody looks (Settings says how often, or
never), every minute while the list is on the screen, every two seconds while a device's own page is.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time

from . import doctor, wire
from .asks import Ask
from .door import Door, Thing
from .kinds import DRIVERS, Cannot, Refused
from .kinds.base import num, table, text
from .store import KEEP_DEVICES, Store
from .wire import Closed, NeedsPassword, NoAnswer, Trouble

log = logging.getLogger("devices")
WANTED, DEEP, HERE = 30.0, 600.0, 900.0         # how long a page counts as open; how old a configuration may be; how long a device counts as here
CAREFUL = re.compile(r"heat|furnace|boiler|radiator|pump|sump|fridge|freez|refriger|oven|stove|kettle|\biron\b|router|modem|gateway|\bnas\b|server|network|access point|"
                     r"garage|\bgate\b|\bdoor\b|aquarium|fish|terrarium|medical|cpap|oxygen|compressor|\bups\b|alarm|well\b", re.I)
MUCH = 300.0                                    # watts: worth a question before it is cut off


def key_of(mac: str, ip: str) -> str:
    mac = re.sub(r"[^0-9a-f]", "", (mac or "").lower())
    return mac if len(mac) == 12 else f"ip:{ip}"


class House:
    def __init__(self, store: Store, door: Door, releases=None) -> None:
        self.store, self.door, self.releases = store, door, releases
        self.things: dict[str, Thing] = {}
        self.rev = 1
        self.finding: asyncio.Task | None = None
        self.progress = {"running": False, "phase": "", "done": 0, "of": 0, "says": "", "tone": ""}
        self.found_at = 0.0
        self.list_wanted = 0.0
        self.page_wanted: dict[str, float] = {}
        self.turn: asyncio.Task | None = None
        self._counted: tuple = (None, {})
        self.new: set[str] = set()              # found since somebody last looked at the list
        for row in store.devices():
            if row.get("kind") in DRIVERS:
                self.things[row["key"]] = self._load(row)

    # Remembering ----------------------------------------------------------------------------------------

    @staticmethod
    def _load(row: dict) -> Thing:
        t = Thing(row["key"], row["kind"], row["ip"], row.get("port", 80), bool(row.get("tls")))
        for k in ("facts", "first", "last", "note", "careful", "starts", "uptime", "flashed", "asks_password"):
            if k in row:
                setattr(t, k, row[k])
        t.view = row.get("view") or {}
        return t

    def save(self, t: Thing) -> None:
        t.saved = time.time()
        view = {k: v for k, v in t.view.items() if k != "raw"}
        self.store.save_device(t.key, t.last, {"kind": t.kind, "ip": t.ip, "port": t.port, "tls": t.tls, "facts": t.facts, "first": t.first, "last": t.last, "note": t.note,
                                               "careful": t.careful, "starts": t.starts[-60:], "uptime": t.uptime, "flashed": t.flashed, "asks_password": t.asks_password, "view": view})

    def changed(self) -> None:
        self.rev += 1

    def get(self, key: str) -> Thing | None:
        return self.things.get(key)

    def met(self, kind: str, ip: str, mac: str = "", **facts) -> Thing:
        """A device answered as this kind at this address."""
        key = key_of(mac, ip)
        # Some have two: the one the network sees (a wired port's, say) and the one they give as their own.
        t = self.things.get(key) or next((o for o in self.things.values() if o.facts.get("arp") == key), None)
        if t is None and key.startswith("ip:"):
            t = next((o for o in self.things.values() if o.ip == ip and o.kind == kind), None)
        if t is None:
            if len(self.things) >= KEEP_DEVICES:
                raise Trouble("There are too many devices in the list. Forget some that are gone.")
            before = self.things.pop(f"ip:{ip}", None)
            t = self.things[key] = Thing(key, kind, ip)
            t.first = before.first if before else time.time()
            if before:
                t.note, t.careful = before.note, before.careful
                self.store.forget_device(before.key)
            self.new.add(key)
        if t.kind != kind:                      # reflashed since
            t.kind, t.view, t.facts, t.asks_password, t.locked = kind, {}, {}, False, False
        if t.ip != ip:
            t.ip, t.port, t.tls, t.locked, t.wrong, t.looked = ip, 80, False, False, False, 0.0
        t.facts.update({k: v for k, v in facts.items() if v})
        for o in self.things.values():          # whoever had this address before has it no more
            if o is not t and o.ip == ip:
                o.ip, o.error = "", "It is not at its address any more. Search for it again."
        self.changed()
        return t

    def rekey(self, t: Thing) -> Thing:
        """A device met by its address, or by the MAC the network sees, has now said its own."""
        key = key_of(t.view.get("mac", ""), t.ip)
        if key == t.key or key.startswith("ip:"):
            return t
        if len(t.key) == 12:
            t.facts["arp"] = t.key
        self.things.pop(t.key, None)
        self.store.forget_device(t.key)
        self.new.discard(t.key)
        other = self.things.get(key)
        if other:
            if other.ip != t.ip:
                other.ip, other.port, other.tls, other.locked = t.ip, t.port, t.tls, False
            other.kind, other.view, other.last, other.error = t.kind, t.view, t.last, ""
            other.facts.update(t.facts)
            return other
        t.key = key
        self.things[key] = t
        self.new.add(key)
        return t

    def forget(self, t: Thing) -> None:
        self.things.pop(t.key, None)
        self.new.discard(t.key)
        self.store.forget_device(t.key)
        for name in ("web", "ota"):
            self.door.vault.forget(f"{t.key}:{name}")
        self.changed()

    # Looking at one ------------------------------------------------------------------------------------------

    async def look(self, t: Thing, deep: bool = False, patient: bool = True) -> Thing:
        """Ask a device how it is. What goes wrong ends up in t.error, in words; the thing may get its real key."""
        async with t.looking:
            deep = deep or time.time() - t.deep > DEEP or not t.view.get("raw")
            try:
                for tries in range(2 if patient else 1):
                    try:
                        got = await DRIVERS[t.kind].look(self.door, t, deep)
                        break
                    except NoAnswer:            # Wi-Fi loses a request now and then
                        if tries or not patient:
                            raise
                        await asyncio.sleep(0.4)
            except (Trouble, Refused, Cannot) as err:
                t.error = str(err)
                if isinstance(err, NeedsPassword) or not isinstance(err, NoAnswer):
                    t.last = time.time()        # it is there all the same
                t.looked = time.time()
                self.changed()
                return t
            except Exception:  # noqa: BLE001 (a device that answers nonsense must not stop the others)
                log.exception("a %s device answered in a way that was not expected", t.kind)
                t.error, t.looked = "Its answer makes no sense to this tool.", time.time()
                self.changed()
                return t
            now = time.time()
            if t.kind == "esphome" and t.view.get("name") and got["name"] != t.view["name"] and got["web"]:
                # It gives no MAC on its page, only its name.
                t.ip, t.looked, t.error = "", now, f"{got['name']} is at its address now. Search for it again."
                self.changed()
                return t
            if t.view.get("mac") and got["mac"] and got["mac"] != t.view["mac"]:
                # The router has given its address to another device of the same make. What is meant for this one
                # must not go there, so it has no address until it is found again.
                ip, port, tls = t.ip, t.port, t.tls
                other = self.met(t.kind, ip, got["mac"])
                other.port, other.tls, other.error, other.last, other.looked = port, tls, "", now, 0.0
                if deep:                        # else half of it is this one's configuration
                    other.view = got
                t.ip, t.looked, t.error = "", now, f"{self.title(other)} is at its address now. Search for it again."
                self.changed()
                return t
            t.view, t.error, t.locked, t.last, t.looked = got, "", False, now, now
            if deep:
                t.deep = now
            self._started(t, now)
            if got["signal"] is not None:
                t.signals = [*t.signals[-7:], got["signal"]]
            if t.recent and now - t.recent[-1][0] > 120:
                t.recent = []
            t.recent.append([round(now, 1), got["watts"], got["signal"]])
            del t.recent[:-900]
            t = self.rekey(t)
            if deep and now - t.saved > 60:     # those without a configuration of their own are always looked at whole
                self.save(t)
            self.changed()
            return t

    @staticmethod
    def _started(t: Thing, now: float) -> None:
        """Notes when it started, from how long it says it has been up, and how often since the last look."""
        up, boots = t.view.get("uptime"), t.view.get("boots")
        if up is None:
            return
        start = now - up
        ours = abs(start - t.expected) < 300
        if not t.uptime:
            t.starts.append([start, ours])
        else:
            was_up, was_at, was_boots = (*t.uptime, None)[:3]
            if up + 5 < was_up or start > was_at + 5:           # it counts from later than before
                extra = boots - was_boots - 1 if boots is not None and was_boots is not None and boots > was_boots else 0
                t.starts += [[start, False]] * min(extra, 20) + [[start, ours]]
        del t.starts[:-60]
        t.uptime = [up, now, boots]

    # Finding ---------------------------------------------------------------------------------------------------

    def busy(self) -> bool:
        return bool(self.finding and not self.finding.done())

    def find(self, typed: str = "") -> None:
        if self.busy():
            if not typed:
                return
            self.finding.cancel()
        targets = wire.parse_range(typed) if typed else None
        self.progress = {"running": True, "phase": "Asking devices to introduce themselves", "done": 0, "of": 0, "says": "", "tone": ""}
        self.finding = asyncio.get_running_loop().create_task(self._guarded(self._find(targets)))

    def stop(self) -> None:
        if self.busy():
            self.finding.cancel()

    async def _guarded(self, work) -> None:
        says, tone = "", ""
        try:
            says, tone = await work
        except asyncio.CancelledError:
            says = "Stopped."
            raise
        except Trouble as err:
            says, tone = str(err), "warn"
        except Exception:  # noqa: BLE001
            log.exception("a search stopped early")
            says, tone = "The search stopped early. Try again.", "warn"
        finally:
            self.progress = {**self.progress, "running": False, "phase": "", "says": says, "tone": tone}
            self.found_at = time.time()
            self.changed()

    async def _find(self, targets: list[str] | None) -> tuple[str, str]:
        net, before, started = self.door.network(), set(self.things), time.time()
        if not net:
            raise Trouble("This device has no network. Connect it to the network your smart devices are on.")
        hosts: dict[str, dict] = {}
        if targets is None:
            hosts, shouts = await asyncio.gather(self.door.announced(), self.door.shouted())
            macs = self.door.macs()
            for ip, h in hosts.items():
                self._introduced(ip, h, macs.get(ip, ""))
            for kind, ip, said in shouts:
                self._answered(kind, ip, said, macs.get(ip, ""))
        self.progress.update(phase="Asking every address", done=0)
        asking = targets if targets is not None else wire.targets(net["subnet"], net["ip"])
        known = {t.ip for t in self.things.values() if t.last > started - 1}
        asking = [ip for ip in asking if ip not in known and ip != net["ip"]]
        open_ = await self.door.open_ports(asking, lambda done, of: self.progress.update(done=done, of=of))
        macs = self.door.macs()
        self.progress.update(phase="Finding out what each one is", done=0, of=len(open_) or 1)
        # Announced from another of the router's networks: not in the sweep, but worth the same question.
        others = [ip for ip, h in hosts.items() if ip not in known and ip not in open_ and "_http._tcp" in h["services"] and self._hint(h)]
        slots = asyncio.Semaphore(8)

        async def one(ip: str, ports: list[int]) -> None:
            async with slots:
                await self._who(ip, ports, macs.get(ip, ""), hosts.get(ip))
            self.progress["done"] += 1
        await asyncio.gather(*(one(ip, ports) for ip, ports in [*open_.items(), *((ip, [80]) for ip in others)]))
        fresh = [t for t in self.things.values() if t.ip and (t.looked < started - 30 or t.error or not t.view)]
        self.progress.update(phase="Reading each device", done=0, of=len(fresh))

        async def read(t: Thing) -> None:
            async with slots:
                await self.look(t, deep=not t.view)
            self.progress["done"] += 1
        await asyncio.gather(*(read(t) for t in fresh))
        new = len(set(self.things) - before)
        if not before:                          # the first search ever: nothing in it is news
            self.new.clear()
        here = sum(1 for t in self.things.values() if t.last >= started)
        if targets is not None and not any(t.ip in set(targets) and t.last >= started for t in self.things.values()):
            return "Nothing there is a smart device this tool knows.", "warn"
        if not here:
            return "No smart device answered on this network.", "warn"
        return f"{new} new." if new else "Nothing new.", "ok"

    def _introduced(self, ip: str, h: dict, mac: str) -> None:
        """From an mDNS introduction to a device, when that says enough."""
        s = h["services"]
        if "_esphomelib._tcp" in s:
            own = s["_esphomelib._tcp"]
            say = {k: text(v, 80) for k, v in own["txt"].items() if k in ("friendly_name", "version", "mac", "platform", "board", "network", "project_name", "project_version", "api_encryption")}
            self.met("esphome", ip, say.get("mac") or mac, esphome={**say, "host": own["name"]}).last = time.time()
        elif "_shelly._tcp" in s:
            own = s["_shelly._tcp"]
            m = re.search(r"-([0-9a-fA-F]{12})$", own["name"])
            self.met("shelly2", ip, m.group(1) if m else mac).last = time.time()
        elif "_wled._tcp" in s:
            self.met("wled", ip, s["_wled._tcp"]["txt"].get("mac") or mac).last = time.time()
        elif re.match(r"shelly", h["host"], re.I) and "_http._tcp" in s and not s["_http._tcp"]["txt"].get("gen"):
            m = re.search(r"-([0-9a-fA-F]{12})$", h["host"])
            self.met("shelly1", ip, m.group(1) if m else mac).last = time.time()

    async def introduce(self, t: Thing) -> None:
        """Asks again what one device says of itself on the network."""
        said = (await self.door.announced()).get(t.ip)
        if said:
            self._introduced(t.ip, said, "")

    @staticmethod
    def _hint(h: dict) -> bool:
        return bool(re.search(r"shelly|tasmota|wled|esphome|sonoff", h["host"] + " " + " ".join(x["name"] for x in h["services"].values()), re.I))

    def _answered(self, kind: str, ip: str, said: dict, mac: str) -> None:
        if kind == "kasa":
            s = table(table(said.get("system")).get("get_sysinfo"))
            if s:
                self.met("kasa", ip, text(s.get("mac") or s.get("mic_mac"), 20) or mac).last = time.time()
        elif kind == "kasa-new":
            r = table(said.get("result"))
            if r and not any(t.ip == ip and t.kind == "kasa" and t.view.get("controls") for t in self.things.values()):
                self.met("kasa", ip, text(r.get("mac"), 20) or mac, kasa={"new": True, "model": text(r.get("device_model"), 40)}).last = time.time()
        elif kind == "govee":
            d = table(table(said.get("msg")).get("data"))
            if d.get("sku"):
                self.met("govee", ip, mac, govee={k: text(d.get(k), 40) for k in ("sku", "device", "wifiVersionSoft")}).last = time.time()

    async def _who(self, ip: str, ports: list[int], mac: str, h: dict | None) -> Thing | None:
        """What answers at an address, from its front page and, when that looks like a Shelly, its own /shelly."""
        here = next((t for t in self.things.values() if t.ip == ip), None)
        ask = Thing(f"ip:{ip}", "web", ip)
        try:
            if 80 not in ports:
                return self.met("esphome", ip, mac, esphome={"host": text((h or {}).get("host", ""), 63), "api_encryption": "?"}) if 6053 in ports and (here is None or here.kind == "esphome") else None
            try:
                page = await self.door.read(ask, Ask("web", "/", limit=65536, timeout=4.0))
                server, body, real = page.headers.get("server", ""), page.text(), page.headers.get("www-authenticate", "")
            except NeedsPassword:
                server, body, real = "", "", "locked"
            kind = "tasmota" if server.startswith("Tasmota/") or "Tasmota" in body and "tasmota" in body.lower() else "wled" if re.search(r"<title>\s*WLED", body) else \
                "esphome" if "esp-app" in body or "oi.esphome.io" in body or 6053 in ports else ""
            if not kind and (server.startswith("ShellyHTTP") or "shelly" in body.lower() or real or here and here.kind.startswith("shelly") or h and self._hint(h)):
                try:
                    who = (await self.door.read(ask, Ask("web", "/shelly", timeout=4.0))).json()
                except NeedsPassword:
                    who = None
                if isinstance(who, dict) and who.get("mac"):
                    kind, mac = ("shelly2" if num(who.get("gen")) else "shelly1"), str(who["mac"])
            if not kind and real == "locked":
                try:
                    await self.door.read(ask, Ask("tasmota", "/cm", (("cmnd", "Status 0"),)))
                except NeedsPassword as err:
                    kind = "tasmota" if err.server.startswith("Tasmota/") else here.kind if here else ""
            if not kind:
                return None
            t = self.met(kind, ip, mac)
            t.port, t.tls = ask.port, ask.tls
            return t
        except Trouble:
            return None

    async def add(self, typed: str) -> Thing:
        """One address a person typed."""
        targets = wire.parse_range(typed)
        if len(targets) != 1:
            raise Trouble("Type one address, such as 192.0.2.40. To search a range, use Search Another Range.")
        ports = (await self.door.open_ports(targets)).get(targets[0], [])
        if not ports:
            raise Trouble("Nothing answers at that address. Check that the device is on, and its address in your router.")
        t = await self._who(targets[0], ports, self.door.macs().get(targets[0], ""), None)
        if not t:
            raise Trouble("Something answers there, but it is not a smart device this tool knows.")
        return await self.look(t, deep=True)

    # Keeping fresh ---------------------------------------------------------------------------------------------

    async def keep_fresh(self) -> None:
        while True:
            await asyncio.sleep(1.0)
            try:
                await self._round()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("a round of looking stopped early")

    async def _round(self) -> None:
        now = time.monotonic()
        looked_at = now - self.list_wanted < WANTED
        watch = num(self.store.setting("watch")) or 0
        every = 60.0 if looked_at else watch * 60.0
        if not every or self.busy():
            return
        due = [t for t in self.things.values() if time.time() - t.looked > (every if not t.error or t.locked else max(every, 120.0))]
        due.sort(key=lambda t: t.looked)
        # A few at a time: a minute's round over two hundred devices is still only four a second.
        await asyncio.gather(*(self.look(t, patient=False) for t in due[:4]))

    def is_here(self, t: Thing) -> bool:
        return not t.error or t.locked or time.time() - t.last < 90

    # For the screen ----------------------------------------------------------------------------------------------

    def ask_first(self, t: Thing) -> tuple[bool, str]:
        """Whether each switch of a device is asked about first, and why."""
        if t.careful is not None:
            return bool(t.careful), "It asks first because you said so." if t.careful else ""
        m = CAREFUL.search(f"{self.title(t)} {t.note} " + " ".join(c["name"] for c in t.view.get("controls", [])))
        return (True, f"It asks first because its name has \u201c{m.group(0)}\u201d in it.") if m else (False, "")

    def title(self, t: Thing) -> str:
        own, told = table(t.facts.get("esphome")), table(t.facts.get("said"))
        return t.view.get("name") or text(told.get("name")) or text(own.get("friendly_name") or own.get("host")) or t.view.get("model") or text(told.get("model")) or t.view.get("host") or f"{DRIVERS[t.kind].make} at {t.ip}"

    def newest(self, t: Thing) -> str:
        """A newer firmware than its own, by its own word or its project's releases."""
        v = t.view
        if v.get("newer"):
            return v["newer"]
        latest = self.releases.latest(t.kind) if self.releases else ""
        return latest if latest and v.get("firmware") and doctor.older(v["firmware"], latest) else ""

    def row(self, t: Thing) -> dict:
        v, here = t.view, self.is_here(t)
        found = doctor.findings(t, self.newest(t), here)
        on = [c for c in v.get("controls", []) if c["type"] in ("switch", "light") and not c.get("minor")]
        covers = [c for c in v.get("controls", []) if c["type"] == "cover"]
        state = "" if not here or t.locked else cover_words(covers[0]) if covers else ("On" if any(c["on"] for c in on) else "Off") if on else ""
        worst = found[0] if found else None
        return {"key": t.key, "kind": t.kind, "make": DRIVERS[t.kind].make, "title": self.title(t), "model": v.get("model") or text(table(t.facts.get("said")).get("model")) or DRIVERS[t.kind].make, "ip": t.ip, "mac": v.get("mac") or (t.key if len(t.key) == 12 else ""),
                "firmware": v.get("firmware") or text(table(t.facts.get("said")).get("firmware")), "newer": self.newest(t), "signal": v.get("signal"), "here": here, "state": state, "watts": v.get("watts"), "locked": t.locked,
                "type": covers and "cover" or (on[0]["type"] if on else "sensor" if v.get("readings") else "other"), "new": t.key in self.new,
                "chip": worst["chip"] if worst else "", "tone": worst["tone"] if worst else "ok", "careful": self.ask_first(t)[0], "last": t.last, "first": t.first, "note": t.note}

    def listing(self) -> list[dict]:
        return sorted((self.row(t) for t in list(self.things.values())), key=lambda r: (r["title"].lower(), r["ip"]))

    def counts(self) -> dict:
        """Asked for every few seconds by the page and by the launcher, so it is worked out once for each change."""
        mark = (self.rev, int(time.time() / 20))
        if self._counted[0] != mark:
            self._counted = (mark, self._count())
        return self._counted[1]

    def _count(self) -> dict:
        rows = self.listing()
        return {"all": len(rows), "here": sum(r["here"] for r in rows), "look": sum(r["tone"] in ("warn", "bad") for r in rows), "updates": sum(bool(r["newer"]) for r in rows), "new": sum(r["new"] for r in rows)}

    # Doing something -----------------------------------------------------------------------------------------------

    def question(self, t: Thing, c: dict, verb: str, value) -> str:
        """What to ask before a control is used, or nothing."""
        careful, why = self.ask_first(t)
        what = {"on": "Turn on", "off": "Turn off", "open": "Open", "close": "Close", "press": "Press", "position": "Move", "level": "Change", "rgb": "Change", "kelvin": "Change", "set": "Change", "pick": "Change"}.get(verb)
        if verb == "stop" or not what:
            return ""
        name = self.title(t) if c["name"] in (self.title(t), "Output", "Light", "Shutter") else f"{c['name']} on {self.title(t)}"
        watts = c.get("watts") if c.get("watts") is not None else t.view.get("watts")
        draws = f" It is drawing {watts:,.0f} W now." if verb == "off" and watts and watts >= 5 else ""
        if c["type"] == "button":
            return f"Press {name}?" + (" This may erase its settings or stop it from working." if c.get("risky") else "")
        if careful:
            return f"{what} {name}?{draws}\n{why}"
        return f"Turn off {name}?{draws}" if verb == "off" and watts and watts >= MUCH else ""

    async def act(self, t: Thing, ident: str, verb: str, value=None) -> dict:
        """Use a control, then look whether it did."""
        driver = DRIVERS[t.kind]
        if time.time() - t.looked > 20 or t.error:              # what is on the screen may be old
            t = await self.look(t)
            if t.error:
                raise Trouble(t.error)
        c = next((x for x in t.view.get("controls", []) if x["id"] == ident), None)
        if not c:
            raise Cannot("The device does not have this any more. Look at it again.")
        for ask in driver.act(t.view, c, verb, value):
            driver.check(await self.door.change(t, ask))
        for wait in (0.15, 0.5, 1.2):
            await asyncio.sleep(wait)
            t = await self.look(t, deep=not t.view.get("raw"), patient=False)
            if t.error:
                raise Trouble("It was told, but it does not answer now, so nobody knows whether it did it. " + t.error)
            now = next((x for x in t.view["controls"] if x["id"] == ident), None)
            if now and _took(now, verb, value):
                return now
        raise Trouble(f"It said yes, but it is still {'on' if verb == 'off' else 'off'}." if verb in ("on", "off") else "It said yes, but nothing changed.")

    async def back(self, t: Thing, ip: str = "", seconds: float = 180.0, went: float | None = None) -> bool:
        """Waits for a device that was restarted, updated or moved to answer again, as the same device. With an
        address it is looked for only there: a device goes on answering at its old one for a moment."""
        old, end = (t.ip, t.port, t.tls), time.monotonic() + seconds
        before = went if went is not None else time.time()
        while time.monotonic() < end:
            await asyncio.sleep(self.pace)
            if ip and ip != old[0]:
                t.ip, t.port, t.tls = ip, 80, False
            await self.look(t, deep=True, patient=False)
            up = t.view.get("uptime")
            if t.locked or not t.error and (up is None or time.time() - up > before - 10):
                return True
            t.ip, t.port, t.tls = old
        return False

    pace = 3.0


def cover_words(c: dict) -> str:
    at = c.get("position")
    if c["state"] in ("opening", "closing"):
        return c["state"].title()
    if at is not None:
        return "Closed" if at <= 0 else "Open" if at >= 100 else f"{at:.0f}% Open"
    return c["state"].title()


def _took(c: dict, verb: str, value) -> bool:
    if verb in ("on", "off"):
        return c["on"] is (verb == "on")
    if verb == "level":
        return c["on"] and abs(c["level"] - value) <= 3
    if verb in ("set", "pick"):
        return c["value"] == value or isinstance(value, (int, float)) and num(c["value"]) is not None and abs(num(c["value"]) - value) <= (c.get("step") or 1) / 2
    return True                                 # a cover on its way, a colour the lamp rounds, a button


__all__ = ["House", "Closed", "key_of"]
