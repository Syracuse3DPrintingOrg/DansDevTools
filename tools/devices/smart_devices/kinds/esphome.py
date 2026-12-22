"""ESPHome, through its web server: the event stream for everything it knows and its log, REST for what it does.

Most ESPHome devices have no web server and talk to Home Assistant over an encrypted connection of their own. What
those say of themselves by mDNS is shown, and firmware goes to them by ESPHome's update protocol.
"""

from __future__ import annotations

import asyncio
import json
import re
from urllib.parse import quote

from ..asks import Ask
from ..wire import Closed, NoAnswer, Reply
from .base import Cannot, Driver, Refused, colour, control, form, num, reading, switch_verb, table, text, view, whole

PORTS = {"ESP8266": 8266, "ESP32": 3232, "RP2040": 2040, "BK72XX": 8892, "RTL87XX": 8892, "LN882X": 8892}
RISKY = re.compile(r"factory|reset|erase|safe mode|bootloader", re.I)


class Feed:
    """What one event stream has said so far: the entities by id, the device's own words, and its log."""

    def __init__(self) -> None:
        self.entities: dict[str, dict] = {}
        self.about: dict = {}
        self.lines: list[str] = []

    def take(self, kind: str, data: str) -> bool:
        """Takes in one event. True when it was news of something already known."""
        if kind == "log":
            self.lines.append(data[:2000])
            return False
        try:
            got = json.loads(data)
        except (ValueError, RecursionError):
            return False
        if not isinstance(got, dict):
            return False
        if kind == "ping":
            self.about.update({k: v for k, v in got.items() if isinstance(v, (str, bool, int, float))})
        elif kind in ("state", "state_detail_all"):
            ident = got.get("name_id") or got.get("id")
            if isinstance(ident, str) and 3 <= len(ident) <= 250 and (ident in self.entities or len(self.entities) < 400):
                # The first one tells everything about an entity, the later ones only what changed.
                again = ident in self.entities
                self.entities[ident] = {**self.entities.get(ident, {}), **got}
                return again
        return False


def parts(ident: str) -> tuple[str, list[str]]:
    """("switch", ["Relay"]) from "switch/Relay", or from the "switch-relay" of older firmware."""
    if "/" in ident:
        domain, *rest = ident.split("/")
        return domain, rest
    domain, _, rest = ident.partition("-")
    return domain, [rest]


class Esphome(Driver):
    kind, make, own = "esphome", "ESPHome", "a device with ESPHome"

    def words(self, reply: Reply, got) -> str:
        if reply.status == 404:
            return "The device does not know this control any more. Look at it again."
        if reply.status == 409:
            return "The device cannot do that."
        return super().words(reply, got)

    def check(self, reply):
        if reply.status >= 400:
            raise Refused(self.words(reply, None))
        if b"Update Failed" in reply.body:
            raise Refused("The device did not take the firmware. It may be for another chip, or not fit.")

    async def look(self, door, t, deep: bool) -> dict:
        feed = t.feed
        if not feed or not feed.entities and not feed.about:
            try:
                feed = await self.first(door, t)
            except Closed:
                return self.view(None, table(t.facts.get("esphome")))
        return self.view(feed, table(t.facts.get("esphome")), door.signed(t))

    async def first(self, door, t) -> Feed:
        """The state of everything, which it sends to whoever connects. Then it is left alone."""
        feed, stream = Feed(), door.listen(t, Ask(self.kind, "/events"))
        try:
            async with asyncio.timeout(6.0):
                while True:
                    async with asyncio.timeout(0.8 if feed.entities else 4.0):
                        if feed.take(*await anext(stream)):
                            break               # it has told everything once, and starts on what is new
        except (TimeoutError, asyncio.TimeoutError, StopAsyncIteration, NoAnswer) as err:
            if not feed.entities and not feed.about:
                if isinstance(err, NoAnswer):
                    raise
                raise NoAnswer("It answers, but says nothing about itself.") from None
        finally:
            await stream.aclose()
        return feed

    def view(self, feed: Feed | None, who: dict, signed: bool = False) -> dict:
        about = feed.about if feed else {}
        board, platform = text(who.get("board"), 40), text(who.get("platform"), 20).upper()
        project = text(who.get("project_name"), 60)
        v = view(model=project.replace(".", " ") if project else f"ESPHome on {platform.replace('ESP32-', 'ESP32-')}" if platform else "ESPHome", name=text(about.get("title")) or text(who.get("friendly_name")) or text(who.get("host")),
                 host=text(who.get("host"), 63), firmware=text(who.get("version"), 30), mac=text(who.get("mac"), 20).lower(), uptime=num(about.get("uptime")), password=signed if feed else None,
                 web=bool(feed), log="live" if feed and about.get("log", True) else "", backup=bool(feed), restore="part",
                 update={"online": False, "file": bool(platform) or bool(about.get("ota")), "how": "Its firmware is built from its own ESPHome configuration."})
        v["platform"], v["board"], v["ota_web"], v["esphome"] = platform, board, about.get("ota") is True, v["firmware"]
        if feed is None:
            v["notes"].append(["", "It speaks only to Home Assistant", ("Its connection is encrypted with its own key. " if who.get("api_encryption") else "") +
                               "For its readings, controls and log here, add web_server: to its ESPHome configuration and update it.", ""])
            return v
        for ident, e in feed.entities.items():
            domain, where = parts(ident)
            name = text(e.get("name"), 80) or " ".join(where).replace("_", " ")
            if isinstance(e.get("device"), str) and e["device"]:
                name = f"{text(e['device'], 40)} {name}"
            state, value, unit = e.get("state"), e.get("value"), text(e.get("uom"), 12)
            if domain == "switch":
                v["controls"].append(control(ident, "switch", name, on=value is True or state == "ON", minor=e.get("entity_category") in (1, 2)))
            elif domain == "light":
                rgb, mireds, level = table(e.get("color")), num(e.get("color_temp")), num(e.get("brightness"))
                can = (["level"] if level is not None else []) + (["rgb"] if {"r", "g", "b"} <= set(rgb) else []) + (["kelvin"] if mireds else [])
                v["controls"].append(control(ident, "light", name, on=state == "ON", level=max(1, round(level / 2.55)) if level else 0, can=can, rgb=[int(num(rgb.get(k)) or 0) for k in "rgb"] if "rgb" in can else None,
                                             kelvin=round(1e6 / mireds) if mireds else None, kmin=2000, kmax=6500))
            elif domain == "cover":
                at = num(e.get("position", value))
                v["controls"].append(control(ident, "cover", name, state={"OPENING": "opening", "CLOSING": "closing"}.get(e.get("current_operation"), "closed" if state == "CLOSED" else "open"),
                                             position=round(at * 100) if at is not None and "position" in e else None))
            elif domain == "fan":
                v["controls"].append(control(ident, "switch", name, on=value is True or state == "ON"))
            elif domain == "button":
                v["controls"].append(control(ident, "button", name, minor=e.get("entity_category") in (1, 2), risky=bool(RISKY.search(name))))
                if re.fullmatch(r"(?:.* )?(?:restart|reboot)", name, re.I):
                    v["restart"], v["restart_id"] = True, ident
            elif domain == "number":
                low, high = num(e.get("min_value")), num(e.get("max_value"))
                v["controls"].append(control(ident, "number", name, value=num(value), min=low if low is not None else 0, max=high if high is not None else 100, step=num(e.get("step")) or 1, unit=unit, minor=True))
            elif domain == "select":
                options = [text(o, 60) for o in e.get("option") or [] if isinstance(o, str)][:100] if isinstance(e.get("option"), list) else []
                v["controls"].append(control(ident, "select", name, options=options, value=text(value if isinstance(value, str) else state, 60), minor=True))
            elif domain == "update":
                if isinstance(state, str) and state.upper() in ("UPDATE AVAILABLE", "AVAILABLE"):
                    v["newer"] = text(value, 40)
                v["update"].update(online=True, how="It fetches its firmware from the address in its ESPHome configuration.")
                v["update_id"], v["firmware"] = ident, text(e.get("current_version"), 40) or v["firmware"]
            elif domain in ("sensor", "binary_sensor", "text_sensor", "lock", "climate", "valve"):
                got = num(value)
                if domain == "sensor":
                    if unit == "dBm" and got is not None:
                        v["signal"] = got
                    elif re.search(r"uptime", name, re.I) and got is not None and v["uptime"] is None:
                        v["uptime"] = got * {"h": 3600, "min": 60, "d": 86400}.get(unit, 1)
                    elif unit == "W" and got is not None and v["watts"] is None:
                        v["watts"] = round(got, 1)
                    elif unit == "\u00b0C" and got is not None and re.search(r"internal|chip|cpu|esp", name, re.I):
                        v["heat"] = got
                    v["readings"].append(reading(name, got if got is not None else "Not known", unit if got is not None else "", 2 if got is not None and abs(got) < 10 else 1))
                elif domain == "binary_sensor":
                    v["readings"].append(reading(name, "On" if value is True or state == "ON" else "Off" if value is False or state == "OFF" else "Not known"))
                else:
                    shown = text(value if isinstance(value, str) else state, 100)
                    if re.search(r"version", name, re.I) and not v["firmware"]:
                        m = re.search(r"\d{4}\.\d+\.\d+", shown)
                        v["firmware"] = m.group(0) if m else ""
                    if re.search(r"reset reason", name, re.I):
                        v["why"] = shown
                    if re.search(r"ssid", name, re.I):
                        v["ssid"] = shown
                    v["readings"].append(reading(name, shown or "Not known"))
        order = {"cover": 0, "light": 1, "switch": 2, "button": 3, "select": 4, "number": 5}
        v["controls"].sort(key=lambda c: (bool(c.get("minor")), order.get(c["type"], 9)))
        v["readings"].sort(key=lambda r: r["name"])
        return v

    def _post(self, ident: str, verb: str, says: str, **query) -> Ask:
        domain, where = parts(ident)
        path = "/" + "/".join(quote(p, safe="") for p in (domain, *where, verb))
        return Ask(self.kind, path, tuple((k, str(x)) for k, x in query.items()), method="POST", says=says)

    def act(self, v, c, verb, value):
        kind, name = c["type"], c["name"]
        if kind == "cover":
            if verb == "position":
                return [self._post(c["id"], "set", f"{name} to {value}%", position=whole(value, 0, 100) / 100)]
            if verb not in ("open", "close", "stop"):
                raise Cannot("That is not something this can do.")
            return [self._post(c["id"], verb, f"{name} {verb}")]
        if kind == "button":
            if verb != "press":
                raise Cannot("A button can only be pressed.")
            return [self._post(c["id"], "press", f"pressed {name}")]
        if kind == "number":
            got = num(value)
            if verb != "set" or got is None or not c["min"] <= got <= c["max"]:
                raise Cannot(f"Choose a number from {c['min']:g} to {c['max']:g}.")
            return [self._post(c["id"], "set", f"{name} to {got:g}", value=f"{got:g}")]
        if kind == "select":
            if verb != "pick" or value not in c["options"]:
                raise Cannot("That is not one of its choices.")
            return [self._post(c["id"], "set", f"{name} to {value}", option=value)]
        if kind == "light" and verb == "level" and "level" in c["can"]:
            return [self._post(c["id"], "turn_on", f"{name} to {value}%", brightness=max(1, round(whole(value, 1, 100) * 2.55)))]
        if kind == "light" and verb == "rgb" and "rgb" in c["can"]:
            r, g, b = colour(value)
            return [self._post(c["id"], "turn_on", f"{name} colour", r=r, g=g, b=b)]
        if kind == "light" and verb == "kelvin" and "kelvin" in c["can"]:
            return [self._post(c["id"], "turn_on", f"{name} to {value} K", color_temp=round(1e6 / whole(value, 2000, 6500)))]
        return [self._post(c["id"], "turn_on" if switch_verb(c, verb) else "turn_off", f"{name} {verb}")]

    def put(self, v, setting, value):
        raise Cannot("ESPHome keeps this in the device's configuration file. Change it there and update the device.")

    def restart(self, v):
        if not v.get("restart_id"):
            raise Cannot("Its firmware has no restart button. Add one in its ESPHome configuration, or unplug it for a moment.")
        return self._post(v["restart_id"], "press", "restart")

    def update(self, v):
        if not v.get("update_id"):
            raise Cannot("This device cannot fetch its own firmware.")
        return self._post(v["update_id"], "install", "firmware update")

    def upload(self, v, t, name, data):
        if v.get("ota_web"):
            body, mime = form("update", name, data)
            return [Ask(self.kind, "/update", method="POST", body=body, mime=mime, says=f"firmware file {name}", timeout=150.0)]
        port = PORTS.get(v.get("platform", "").split("-")[0])
        if not port:
            raise Cannot("The device did not say what chip it has, so this tool does not know how to send it firmware.")
        return [Ask("espota", str(port), method="POST", body=data, says=f"firmware file {name}", timeout=240.0)]

    async def backup(self, door, t):
        feed = await self.first(door, t)
        keep = ("name", "state", "value", "option", "min_value", "max_value", "step", "uom", "entity_category")
        return {"about": feed.about, "device": table(t.facts.get("esphome")), "entities": {k: {x: e[x] for x in keep if x in e} for k, e in sorted(feed.entities.items())}}

    def restore(self, v, saved):
        out, here = [], {c["id"]: c for c in v["controls"]}
        for ident, e in table(saved.get("entities")).items():
            c = here.get(ident)
            if c and c["type"] == "number" and num(e.get("value")) is not None and c["min"] <= num(e["value"]) <= c["max"]:
                out += self.act(v, c, "set", num(e["value"]))
            elif c and c["type"] == "select" and e.get("value", e.get("state")) in c["options"]:
                out += self.act(v, c, "pick", e.get("value", e.get("state")))
        if not out:
            raise Cannot("There is nothing in this backup to put back. ESPHome keeps the rest in the device's configuration file.")
        return out, ["Everything in its ESPHome configuration file. Keep that file."]
