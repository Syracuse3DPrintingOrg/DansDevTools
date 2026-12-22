"""WLED, over its JSON API (kno.wled.ge/interfaces/json-api), and its own source for what the configuration takes."""

from __future__ import annotations

import json

from .. import zones
from ..asks import Ask
from ..wire import Reply, Trouble
from .base import Cannot, Driver, Refused, colour, control, form, num, plain, reading, rows, said, switch_verb, table, text, view, whole


class Wled(Driver):
    kind, make, own = "wled", "WLED", "a WLED light"

    def words(self, reply: Reply, got) -> str:
        if reply.status == 401:
            return "It is locked with a PIN. Unlock it in its own settings, then try again."
        if reply.status == 403:
            return "It takes this only from its own page. Its security settings decide that."
        return super().words(reply, got)

    async def look(self, door, t, deep: bool) -> dict:
        now = said(await door.read(t, Ask(self.kind, "/json/si")), self)
        raw = t.view.get("raw")
        if deep or not raw:
            raw = {"cfg": {}, "effects": [], "presets": {}, "lit": {}, "locked": False}
            got = await door.read(t, Ask(self.kind, "/json/cfg"))
            raw["cfg"], raw["locked"] = table(got.json()), got.status in (401, 403)
            for key, path in (("effects", "/json/eff"), ("presets", "/presets.json")):
                try:
                    found = (await door.read(t, Ask(self.kind, path))).json()
                except Trouble:
                    continue
                if key == "effects":
                    raw[key] = [text(x, 40) for x in found][:300] if isinstance(found, list) else []
                else:
                    own = {k: table(p) for k, p in table(found).items() if k.isdigit() and k != "0" and p}
                    raw[key] = {k: text(p.get("n"), 40) or f"Preset {k}" for k, p in own.items()}
                    raw["lit"] = {k: p.get("on") is not False for k, p in own.items()}      # whether it turns the light on
        return self.view(table(now.get("state")), table(now.get("info")), raw)

    def view(self, s: dict, i: dict, raw: dict) -> dict:
        c, wifi, leds = raw["cfg"], table(i.get("wifi")), table(i.get("leds"))
        mqtt, default, ntp = table(table(c.get("if")).get("mqtt")), table(c.get("def")), table(table(c.get("if")).get("ntp"))
        ins = rows(table(c.get("nw")).get("ins"))
        ip = [x for x in ins[0].get("ip", []) if isinstance(x, int)] if ins and isinstance(ins[0].get("ip"), list) else []
        quad = lambda k: ".".join(str(x) for x in ins[0].get(k, [])) if ins and isinstance(ins[0].get(k), list) else ""    # noqa: E731
        arch, brand = text(i.get("arch"), 20), text(i.get("product"), 40)
        v = view(model=(brand if brand and brand not in ("FOSS", "DIY light") else "WLED") + (f" on {arch.upper().replace('ESP32-', 'ESP32-')}" if arch else ""), name=text(i.get("name")), host=text(table(c.get("id")).get("mdns"), 63),
                 firmware=text(i.get("ver"), 40), mac=text(i.get("mac"), 20).lower(), signal=num(wifi.get("rssi")), ssid=text(ins[0].get("ssid"), 40) if ins else "", uptime=num(i.get("uptime")),
                 password=None if not raw["locked"] else True, mqtt={"on": bool(mqtt.get("en")), "server": f"{text(mqtt.get('broker'))}:{mqtt.get('port', 1883)}" if mqtt.get("broker") else "",
                                                                    "user": text(mqtt.get("user")), "connected": None} if c else None,
                 address={"mode": "static", "ip": quad("ip"), "mask": quad("sn"), "gateway": quad("gw"), "dns": ""} if any(ip) else {"mode": "dhcp"} if c else None,
                 clock=not str(i["time"]).startswith("1970") if i.get("time") and ntp.get("en") else None, backup=not raw["locked"], restore="part", restart=True, web=True, raw=raw)
        v["release"], v["chip"], v["repo"] = text(i.get("release"), 40), arch, text(i.get("repo"), 60)
        # Its releases are built by name: without that name this tool cannot know which file is its.
        official = bool(v["release"]) and v["repo"].lower() in ("", "wled/wled", "aircoookie/wled", "unknown")
        v["update"] = {"online": official, "file": True, "how": f"This tool fetches the {v['release']} build from WLED's releases and hands it over." if official
                       else "It does not say which build it runs, so it needs a file."}
        segments = rows(s.get("seg"))
        main = next((g for g in segments if g.get("id") == s.get("mainseg", 0)), segments[0] if segments else {})
        col = main.get("col")[0] if isinstance(main.get("col"), list) and main["col"] and isinstance(main["col"][0], list) else [255, 255, 255]
        level = num(s.get("bri")) or 0
        v["controls"].append(control("light", "light", "Light", on=bool(s.get("on")), level=max(1, round(level / 2.55)) if level else 0, can=["level", "rgb"], rgb=[int(x) for x in col[:3]] if len(col) >= 3 else [255, 255, 255],
                                     kelvin=None, kmin=2700, kmax=6500))
        if raw["presets"]:
            now = str(s.get("ps", -1))
            v["controls"].append(control("preset", "select", "Preset", options=list(raw["presets"].values())[:100], value=raw["presets"].get(now, "")))
        if raw["effects"]:
            n = main.get("fx")
            v["controls"].append(control("effect", "select", "Effect", options=[e for e in raw["effects"] if e and e not in ("RSVD", "-")], value=raw["effects"][n] if isinstance(n, int) and 0 <= n < len(raw["effects"]) else ""))
        v["main"] = main.get("id", 0)
        if num(leds.get("count")):
            v["readings"].append(reading("LEDs", int(leds["count"])))
        if num(leds.get("pwr")):
            v["readings"].append(reading("Current, Estimated", num(leds["pwr"]) / 1000, "A", 2))
        if num(leds.get("fps")) is not None:
            v["readings"].append(reading("Frames a Second", int(num(leds["fps"]))))
        if num(leds.get("maxpwr")) and num(leds.get("pwr")) and leds["pwr"] >= leds["maxpwr"] * 0.95:
            v["notes"].append(["warn", "It is at its current limit", "WLED dims the strip to stay inside the limit in its LED settings. Colours can look wrong.", "", "At Its Limit"])
        if len(segments) > 1:
            v["readings"].append(reading("Segments", len(segments)))
        if c:
            v["settings"] = {"name": v["name"], "power_on": "on" if default.get("on") else "off", "tz": ntp.get("tz") if ntp.get("en") else None, "mqtt": v["mqtt"], "address": v["address"]}
            boot = str(default.get("ps") or "")
            if boot and not default.get("on") and raw["lit"].get(boot, True):
                v["settings"]["power_on"] = "preset"
                v["notes"].append(["", "It turns on after a power cut", f"It is set to stay off, but it starts with the preset {raw['presets'].get(boot, boot)}, which turns the light on.", "settings"])
            v["offers"] = ["name", "power_on", "tz", "mqtt"] + (["address"] if ins else [])
        elif raw["locked"]:
            v["notes"].append(["", "Its settings are locked with a PIN", "Unlock it in its own settings to back it up or change them from here.", ""])
        return v

    def _post(self, path: str, says: str, body: dict, timeout: float = 8.0) -> Ask:
        return Ask(self.kind, path, method="POST", body=json.dumps(body, separators=(",", ":")).encode(), mime="application/json", says=says, timeout=timeout)

    def act(self, v, c, verb, value):
        if c["id"] == "light":
            if verb == "level":
                return [self._post("/json/state", f"light to {value}%", {"on": True, "bri": max(1, round(whole(value, 1, 100) * 2.55))})]
            if verb == "rgb":
                return [self._post("/json/state", "light colour", {"on": True, "seg": [{"id": v["main"], "col": [colour(value)]}]})]
            return [self._post("/json/state", f"light {verb}", {"on": switch_verb(c, verb)})]
        if verb != "pick" or value not in c["options"]:
            raise Cannot("That is not one of its choices.")
        if c["id"] == "preset":
            return [self._post("/json/state", f"preset {value}", {"ps": int(next(k for k, n in v["raw"]["presets"].items() if n == value))})]
        return [self._post("/json/state", f"effect {value}", {"seg": [{"id": v["main"], "fx": v["raw"]["effects"].index(value)}]})]

    def put(self, v, setting, value):
        cfg = lambda says, body: [self._post("/json/cfg", says, body)]    # noqa: E731
        if setting == "name":
            if len(plain(value)) > 32:
                raise Cannot("WLED takes a name of at most 32 characters.")
            return cfg(f"name {value}", {"id": {"name": value}})
        if setting == "power_on":
            if value not in ("off", "on"):
                raise Cannot("WLED cannot go back to how it was: it stays off or turns on.")
            return cfg(f"after a power cut: {value}", {"def": {"on": value == "on", **({"ps": 0} if value == "off" else {})}})
        if setting == "tz":
            zone = zones.WLED.get(value.removeprefix("Etc/"))
            if zone is None:
                raise Cannot("WLED has a short list of time zones, and this one is not in it.")
            return cfg(f"time zone {value}", {"if": {"ntp": {"en": True, "tz": zone, "offset": 0}}})
        if setting == "mqtt":
            if not value["on"]:
                return cfg("MQTT off", {"if": {"mqtt": {"en": False}}})
            if len(value["host"]) > 32 or len(value.get("user", "")) > 40 or len(value.get("password", "")) > 64:
                raise Cannot("WLED takes a server's name of at most 32 characters, a user of 40 and a password of 64.")
            more = {"user": plain(value["user"]), "psk": plain(value["password"])} if value.get("user") else {"user": ""}
            return cfg(f"MQTT server {value['host']}:{value['port']}", {"if": {"mqtt": {"en": True, "broker": plain(value["host"]), "port": value["port"], **more}}})
        if setting == "address":
            # The whole list goes back, because an entry that is left out of it is taken as gone.
            ins = [dict(x) for x in rows(table(v["raw"]["cfg"].get("nw")).get("ins"))]
            if not ins:
                raise Cannot("The device did not say how its Wi-Fi is set up, so its address was left alone.")
            quad = lambda a: [int(x) for x in a.split(".")]    # noqa: E731
            zero = "0.0.0.0"
            ins[0].update({"ip": quad(value["ip"]), "gw": quad(value["gateway"]), "sn": quad(value["mask"])} if value["mode"] == "static" else {"ip": quad(zero), "gw": quad(zero), "sn": [255, 255, 255, 0]})
            return cfg(f"address {value.get('ip', 'from the router')}", {"nw": {"ins": ins, **({"dns": quad(value["dns"])} if value["mode"] == "static" else {})}})
        raise Cannot("WLED has no cloud." if setting == "cloud" else "WLED has no password for its page. Its security settings can lock it with a PIN." if setting == "password" else "WLED does not offer this.")

    def matches(self, v, setting, want):
        if setting == "tz":
            now = v["settings"].get("tz")
            return None if "tz" not in v["settings"] else now == zones.WLED.get(want.removeprefix("Etc/"))
        return super().matches(v, setting, want)

    def after(self, setting):
        return setting in ("mqtt", "address")

    def restart(self, v):
        return self._post("/json/state", "restart", {"rb": True})

    def upload(self, v, t, name, data):
        body, mime = form("update", name, data)
        return [Ask(self.kind, "/update", method="POST", body=body, mime=mime, says=f"firmware file {name}", timeout=150.0)]

    async def backup(self, door, t):
        return {"cfg": said(await door.read(t, Ask(self.kind, "/json/cfg")), self), "presets": said(await door.read(t, Ask(self.kind, "/presets.json")), self)}

    def restore(self, v, saved):
        cfg = {k: x for k, x in table(saved.get("cfg")).items() if k in ("id", "eth", "hw", "light", "def", "if", "ol", "timers", "um")}
        out = [self._post("/json/cfg", "its saved settings", cfg, 15.0)] if cfg else []
        if table(saved.get("presets")):
            body, mime = form("data", "/presets.json", json.dumps(saved["presets"]).encode())
            out.append(Ask(self.kind, "/upload", method="POST", body=body, mime=mime, says="its saved presets", timeout=20.0))
        if not out:
            raise Cannot("There is nothing in this backup to put back.")
        return out, ["Wi-Fi and the address", "Passwords"]

    def check(self, reply):
        if reply.status >= 400:
            raise Refused(self.words(reply, reply.json()))
        if table(reply.json()).get("error"):
            raise Refused("The device refused: it could not use what was sent.")
