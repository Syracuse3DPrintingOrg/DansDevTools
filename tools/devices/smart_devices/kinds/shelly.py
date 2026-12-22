"""Shelly: the first generation over plain HTTP, and the second to fourth over its RPC.

From the published documents: shelly-api-docs.shelly.cloud/gen1 and /gen2. In the first generation every setting
is a GET with a query, so nothing here with a query is a read (asks.py).
"""

from __future__ import annotations

import hashlib
import json
import re

from ..asks import Ask
from ..wire import NeedsPassword, Trouble
from .base import Cannot, Driver, Refused, colour, control, num, plain, reading, rows, said, switch_verb, table, text, view, whole

GEN1 = {"SHSW-1": "Shelly 1", "SHSW-L": "Shelly 1L", "SHSW-PM": "Shelly 1PM", "SHSW-21": "Shelly 2", "SHSW-25": "Shelly 2.5", "SHSW-44": "Shelly 4Pro",
        "SHPLG-1": "Shelly Plug", "SHPLG2-1": "Shelly Plug", "SHPLG-S": "Shelly Plug S", "SHPLG-U1": "Shelly Plug US", "SHDM-1": "Shelly Dimmer", "SHDM-2": "Shelly Dimmer 2",
        "SHIX3-1": "Shelly i3", "SHUNI-1": "Shelly Uni", "SHEM": "Shelly EM", "SHEM-3": "Shelly 3EM", "SHBLB-1": "Shelly Bulb", "SHBDUO-1": "Shelly Duo",
        "SHCB-1": "Shelly Duo RGBW", "SHVIN-1": "Shelly Vintage", "SHRGBW2": "Shelly RGBW2", "SHHT-1": "Shelly H&T", "SHWT-1": "Shelly Flood", "SHDW-1": "Shelly Door/Window",
        "SHDW-2": "Shelly Door/Window 2", "SHBTN-1": "Shelly Button 1", "SHBTN-2": "Shelly Button 1", "SHMOS-01": "Shelly Motion", "SHSM-01": "Shelly Smoke", "SHGS-1": "Shelly Gas",
        "SHTRV-01": "Shelly TRV", "SHSPOT-1": "Shelly Spot"}
APPS = {"Plus1": "Shelly Plus 1", "Plus1PM": "Shelly Plus 1PM", "Plus2PM": "Shelly Plus 2PM", "PlusPlugUS": "Shelly Plus Plug US", "PlusPlugS": "Shelly Plus Plug S",
        "PlusPlugUK": "Shelly Plus Plug UK", "PlusPlugIT": "Shelly Plus Plug IT", "PlusI4": "Shelly Plus i4", "PlusHT": "Shelly Plus H&T", "Plus1Mini": "Shelly Plus 1 Mini",
        "Plus1PMMini": "Shelly Plus 1PM Mini", "PlusPMMini": "Shelly Plus PM Mini", "PlusRGBWPM": "Shelly Plus RGBW PM", "Plus10V": "Shelly Plus 0-10V Dimmer",
        "PlusWallDimmer": "Shelly Plus Wall Dimmer", "Pro1": "Shelly Pro 1", "Pro1PM": "Shelly Pro 1PM", "Pro2": "Shelly Pro 2", "Pro2PM": "Shelly Pro 2PM", "Pro3": "Shelly Pro 3",
        "Pro4PM": "Shelly Pro 4PM", "Pro3EM": "Shelly Pro 3EM", "ProEM": "Shelly Pro EM", "PlugSG3": "Shelly Plug S Gen3", "PlugUSG4": "Shelly Plug US Gen4"}
WRONG = {"overtemp": "It is too hot and has switched off.", "overtemperature": "It is too hot and has switched off.", "overpower": "Its load drew too much power, so it switched off.",
         "overvoltage": "The mains voltage is too high.", "undervoltage": "The mains voltage is too low.", "overcurrent": "Its load drew too much current, so it switched off."}
# esp_reset_reason(), which newer firmware passes on.
RESETS = {1: "Its power came back", 3: "It was told to restart", 4: "Its firmware crashed", 5: "Its firmware got stuck", 6: "Its firmware got stuck", 7: "Its firmware got stuck",
          8: "It woke from sleep", 9: "Its supply voltage dipped"}


def short(version: str) -> str:
    """"20230913-114010/v1.14.0-gcb84623" as "1.14.0"."""
    m = re.search(r"v?(\d+(?:\.\d+)+(?:-(?:beta|rc)[\w.]*)?)", version.rsplit("/", 1)[-1])
    return m.group(1) if m else text(version, 40)


def broker(value: dict) -> str:
    return f"{value['host']}:{value['port']}"


class Shelly1(Driver):
    kind, make, own = "shelly1", "Shelly", "a Shelly of the first generation"

    def words(self, reply, got) -> str:
        said_ = text(re.sub(r"<[^>]*>", " ", reply.text()), 120).rstrip(".!")
        return f"The device refused: {said_}." if said_ and not said_.startswith("{") else f"The device refused (code {reply.status})."

    async def look(self, door, t, deep: bool) -> dict:
        old = t.view
        if deep or not old.get("raw"):          # this one it tells anybody, so a locked device has a name at least
            who = said(await door.read(t, Ask(self.kind, "/shelly")), self)
            t.facts["said"] = {"model": GEN1.get(text(who.get("type"), 30), "Shelly"), "firmware": short(str(who.get("fw") or ""))}
        s = said(await door.read(t, Ask(self.kind, "/status")), self)
        if deep or not old.get("raw"):
            c = said(await door.read(t, Ask(self.kind, "/settings")), self)
            raw = {"settings": {k: c.get(k) for k in ("mode", "name", "timezone", "mqtt", "cloud", "wifi_sta", "debug_enable", "fw", "device", "max_power")},
                   "relays": rows(c.get("relays")), "lights": rows(c.get("lights")), "rollers": rows(c.get("rollers")), "auth": bool(who.get("auth"))}
        else:
            raw = old["raw"]
        return self.view(s, raw)

    def view(self, s: dict, raw: dict) -> dict:
        c = raw["settings"]
        kind = text(table(c.get("device")).get("type"), 30)
        wifi, up, mqtt, sta = table(s.get("wifi_sta")), table(s.get("update")), table(c.get("mqtt")), table(c.get("wifi_sta"))
        # Those without a meter give one all the same, which always reads 0.
        rollers, meters = c.get("mode") == "roller", rows(s.get("meters")) if kind not in ("SHSW-1", "SHIX3-1", "SHUNI-1") else []
        v = view(model=GEN1.get(kind, f"Shelly {kind}".strip()), name=text(c.get("name")), host=text(table(c.get("device")).get("hostname")), firmware=short(str(c.get("fw") or "")),
                 mac=text(s.get("mac"), 20).lower(), signal=num(wifi.get("rssi")), ssid=text(wifi.get("ssid"), 40), uptime=num(s.get("uptime")), password=raw["auth"],
                 cloud="off" if not table(c.get("cloud")).get("enabled") else "connected" if table(s.get("cloud")).get("connected") else "on",
                 mqtt={"on": bool(mqtt.get("enable")), "server": text(mqtt.get("server")), "user": text(mqtt.get("user")), "connected": bool(table(s.get("mqtt")).get("connected"))},
                 address={"mode": "static", "ip": text(sta.get("ip")), "mask": text(sta.get("mask")), "gateway": text(sta.get("gw")), "dns": text(sta.get("dns"))}
                 if sta.get("ipv4_method") == "static" else {"mode": "dhcp"},
                 heat=num(table(s.get("tmp")).get("tC")) if isinstance(s.get("tmp"), dict) else num(s.get("temperature")), clock=bool(s.get("unixtime")),
                 newer=short(str(up.get("new_version") or "")) if up.get("has_update") or s.get("has_update") else "",
                 log="live" if c.get("debug_enable") else "off", update={"online": True, "file": False, "how": "It fetches its firmware from Shelly, so it needs the internet."},
                 backup=True, restore="part", restart=True, web=True, raw=raw)
        v["faults"] = [WRONG[k] for k in ("overtemperature", "overpower") if s.get(k) is True]
        relays, lights = [], rows(s.get("lights"))
        if not rollers:
            for i, r in enumerate(rows(s.get("relays"))):
                own = raw["relays"][i] if i < len(raw["relays"]) else {}
                watts = num(meters[i].get("power")) if i < len(meters) and meters[i].get("is_valid", True) else None
                relays.append(own)
                v["controls"].append(control(f"relay:{i}", "switch", text(own.get("name")) or (f"Output {i + 1}" if len(rows(s.get("relays"))) > 1 else "Output"), on=bool(r.get("ison")),
                                             watts=watts, loose=own.get("btn_type") == "detached"))
                if r.get("overpower"):
                    v["faults"].append(WRONG["overpower"])
        for i, r in enumerate(rows(s.get("rollers")) if rollers else []):
            v["controls"].append(control(f"roller:{i}", "cover", "Shutter", state={"open": "opening", "close": "closing"}.get(r.get("state"), "stopped"),
                                         position=whole(r["current_pos"], 0, 100) if r.get("positioning") and num(r.get("current_pos")) is not None and 0 <= r["current_pos"] <= 100 else None, watts=num(r.get("power"))))
        if kind != "SHUNI-1":
            for i, r in enumerate(lights):
                can = ["level"]
                if r.get("mode") == "color" or c.get("mode") == "color":
                    can.append("rgb")
                elif "temp" in r:
                    can.append("kelvin")
                where = "color" if kind == "SHRGBW2" and c.get("mode") == "color" else "white" if kind == "SHRGBW2" else "light"
                level = num(r.get("gain") if "rgb" in can else r.get("brightness"))
                v["controls"].append(control(f"{where}:{i}", "light", f"Light {i + 1}" if len(lights) > 1 else "Light", on=bool(r.get("ison")), level=round(level) if level is not None else 0, can=can,
                                             rgb=[whole(r.get(k, 0) or 0, 0, 255) for k in ("red", "green", "blue")] if "rgb" in can else None,
                                             kelvin=num(r.get("temp")) if "kelvin" in can else None, kmin=2700 if kind == "SHBDUO-1" else 3000, kmax=6500))
        watts = [m["power"] for m in meters if num(m.get("power")) is not None and m.get("is_valid", True)]
        for i, m in enumerate(rows(s.get("emeters"))):
            name = f" {i + 1}"
            v["readings"] += [reading("Power" + name, num(m.get("power")), "W"), reading("Voltage" + name, num(m.get("voltage")), "V")]
            if num(m.get("total")) is not None:
                v["readings"].append(reading("Energy" + name, num(m["total"]) / 1000, "kWh", 2))
            watts.append(num(m.get("power")) or 0)
        if watts:
            v["watts"] = round(sum(watts), 1)
            if not s.get("emeters"):
                v["readings"].append(reading("Power", v["watts"], "W"))
                total = sum(num(m.get("total")) or 0 for m in meters)       # watt-minutes
                v["readings"].append(reading("Energy", total / 60000, "kWh", 2))
        for key, name in (("ext_temperature", "Temperature"), ("ext_humidity", "Humidity")):
            for n, m in table(s.get(key)).items():
                got = num(table(m).get("tC", table(m).get("hum")))
                if got is not None:
                    v["readings"].append(reading(f"{name} {int(n) + 1}" if str(n).isdigit() else name, got, "\u00b0C" if key == "ext_temperature" else "%"))
        if isinstance(s.get("tmp"), dict) and kind in ("SHHT-1", "SHDW-2", "SHMOS-01"):
            v["readings"].append(reading("Temperature", num(s["tmp"].get("tC")), "\u00b0C"))
        if isinstance(s.get("hum"), dict):
            v["readings"].append(reading("Humidity", num(s["hum"].get("value")), "%"))
        if isinstance(s.get("bat"), dict):
            v["readings"].append(reading("Battery", num(s["bat"].get("value")), "%"))
        states = {text(o.get("default_state")) for o in (relays or raw["lights"]) if o.get("default_state")}
        v["settings"] = {"name": v["name"], "tz": text(c.get("timezone")), "mqtt": v["mqtt"], "cloud": bool(table(c.get("cloud")).get("enabled")), "address": v["address"]}
        v["offers"] = ["name", "tz", "mqtt", "cloud", "password", "address"]
        if states:
            v["settings"]["power_on"] = states.pop() if len(states) == 1 else "mixed"
            v["offers"].append("power_on")
        return v

    def _ask(self, path: str, says: str, **query) -> Ask:
        return Ask(self.kind, path, tuple((k, str(v)) for k, v in query.items()), says=says, timeout=8.0)

    def act(self, v, c, verb, value):
        where, i = c["id"].split(":")
        path = f"/{where}/{int(i)}"
        if c["type"] == "switch":
            on = switch_verb(c, verb)
            return [self._ask(path, f"{c['name']} {verb}", turn="on" if on else "off")]
        if c["type"] == "cover":
            if verb == "position":
                return [self._ask(path, f"{c['name']} to {value}%", go="to_pos", roller_pos=whole(value, 0, 100))]
            if verb not in ("open", "close", "stop"):
                raise Cannot("That is not something this can do.")
            return [self._ask(path, f"{c['name']} {verb}", go=verb)]
        if verb == "level":
            return [self._ask(path, f"{c['name']} to {value}%", turn="on", **{"gain" if "rgb" in c["can"] else "brightness": whole(value, 1, 100)})]
        if verb == "rgb" and "rgb" in c["can"]:
            r, g, b = colour(value)
            return [self._ask(path, f"{c['name']} colour", turn="on", red=r, green=g, blue=b)]
        if verb == "kelvin" and "kelvin" in c["can"]:
            return [self._ask(path, f"{c['name']} to {value} K", turn="on", temp=whole(value, c["kmin"], c["kmax"]))]
        return [self._ask(path, f"{c['name']} {verb}", turn="on" if switch_verb(c, verb) else "off")]

    def put(self, v, setting, value):
        if setting == "name":
            return [self._ask("/settings", f"name {value}", name=plain(value))]
        if setting == "power_on":
            if value not in ("off", "on", "last"):
                raise Cannot("It can stay off, turn on, or go back to how it was.")
            outs = [c["id"].split(":") for c in v["controls"] if c["type"] in ("switch", "light")]
            return [self._ask(f"/settings/{'relay' if w == 'relay' else w}/{int(i)}", f"after a power cut: {value}", default_state=value) for w, i in outs]
        if setting == "tz":
            return [self._ask("/settings", f"time zone {value}", tzautodetect="false", timezone=plain(value))]
        if setting == "mqtt":
            if not value["on"]:
                return [self._ask("/settings", "MQTT off", mqtt_enable="false")]
            more = {"mqtt_user": plain(value["user"]), "mqtt_pass": plain(value["password"])} if value.get("user") else {"mqtt_user": ""}
            return [self._ask("/settings", f"MQTT server {broker(value)}", mqtt_enable="true", mqtt_server=broker(value), **more)]
        if setting == "cloud":
            return [self._ask("/settings/cloud", "cloud off" if not value else "cloud on", enabled=1 if value else 0)]
        if setting == "password":
            if len(plain(value)) > 50:
                raise Cannot("A Shelly of the first generation takes at most 50 characters.")
            return [self._ask("/settings/login", "password set", enabled=1, username="admin", password=value)]
        if setting == "address":
            if value["mode"] == "dhcp":
                return [self._ask("/settings/sta", "address from the router", ipv4_method="dhcp")]
            return [self._ask("/settings/sta", f"address {value['ip']}", ipv4_method="static", ip=value["ip"], netmask=value["mask"], gateway=value["gateway"], dns=value["dns"])]
        raise Cannot("This Shelly does not offer this.")

    def after(self, setting):
        return setting == "mqtt"

    def restart(self, v):
        return self._ask("/reboot", "restart")

    def update(self, v):
        return self._ask("/ota", "firmware update", update="true")

    def log_on(self, on: bool) -> Ask:
        return self._ask("/settings", f"log {'on' if on else 'off'}", debug_enable="true" if on else "false")

    async def backup(self, door, t):
        got = said(await door.read(t, Ask(self.kind, "/settings")), self)
        got["actions"] = said(await door.read(t, Ask(self.kind, "/settings/actions")), self).get("actions")
        for part in ("wifi_sta", "wifi_sta1", "wifi_ap", "mqtt", "login"):
            for k in ("key", "password", "pass"):
                table(got.get(part)).pop(k, None)
        got.pop("pin_code", None)
        return {k: v for k, v in got.items() if k not in ("time", "unixtime")}

    def restore(self, v, saved):
        out: list[Ask] = []
        if saved.get("name"):
            out += self.put(v, "name", saved["name"])
        if saved.get("timezone"):
            out += self.put(v, "tz", saved["timezone"])
        out += self.put(v, "cloud", bool(table(saved.get("cloud")).get("enabled")))
        for part, keys in (("relays", ("name", "default_state", "btn_type", "auto_on", "auto_off", "max_power")), ("lights", ("name", "default_state", "btn_type", "auto_on", "auto_off"))):
            for i, r in enumerate(rows(saved.get(part))[:8]):
                q = {k: r[k] for k in keys if isinstance(r.get(k), (str, int, float)) and not isinstance(r.get(k), bool) and r.get(k) != ""}
                if q:
                    out.append(self._ask(f"/settings/{'relay' if part == 'relays' else 'light'}/{i}", f"settings of output {i + 1}", **q))
        return out, ["Wi-Fi and the address", "Passwords", "MQTT, which needs its password", "Schedules and web actions"]


class Shelly2(Driver):
    kind, make, own = "shelly2", "Shelly", "a Shelly"

    def words(self, reply, got) -> str:
        said_ = text(table(got).get("message") or table(table(got).get("error")).get("message"), 140).rstrip(".!")
        return f"The device refused: {said_}." if said_ else f"The device refused (code {reply.status})."

    def check(self, reply):
        if reply.status >= 400 or table(reply.json()).get("error"):
            raise Refused(self.words(reply, reply.json()))

    async def _get(self, door, t, method: str, **query) -> dict:
        return said(await door.read(t, Ask(self.kind, f"/rpc/{method}", tuple((k, str(v)) for k, v in query.items()))), self)

    async def look(self, door, t, deep: bool) -> dict:
        deep = deep or not t.view.get("raw")
        if deep:                                # this one it tells anybody, so a locked device has a name at least
            who = said(await door.read(t, Ask(self.kind, "/shelly")), self)
            t.facts["said"] = {"name": text(who.get("name")), "model": self.model(who), "firmware": text(who.get("ver"), 40)}
        s = await self._get(door, t, "Shelly.GetStatus")
        return self.view(s, {"who": who, "config": await self._get(door, t, "Shelly.GetConfig")} if deep else t.view["raw"])

    @staticmethod
    def model(who: dict) -> str:
        app, gen = text(who.get("app"), 40), num(who.get("gen")) or 2
        model = APPS.get(app) or ("Shelly " + re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", app) if app else f"Shelly {text(who.get('model'), 30)}")
        return model + (f" Gen{int(gen)}" if gen > 2 and "Gen" not in model else "")

    def view(self, s: dict, raw: dict) -> dict:
        who, c = raw["who"], raw["config"]
        sys, wifi, cs, sta = table(s.get("sys")), table(s.get("wifi")), table(c.get("sys")), table(table(c.get("wifi")).get("sta"))
        mqtt, ap = table(c.get("mqtt")), table(table(c.get("wifi")).get("ap"))
        fresh = table(table(sys.get("available_updates")).get("stable"))
        v = view(model=self.model(who), name=text(table(cs.get("device")).get("name")), host=text(who.get("id"), 63), firmware=text(who.get("ver"), 40),
                 mac=text(sys.get("mac") or who.get("mac"), 20).lower(), signal=num(wifi.get("rssi")), ssid=text(wifi.get("ssid"), 40), uptime=num(sys.get("uptime")), password=bool(who.get("auth_en")),
                 cloud="off" if not table(c.get("cloud")).get("enable") else "connected" if table(s.get("cloud")).get("connected") else "on",
                 mqtt={"on": bool(mqtt.get("enable")), "server": text(mqtt.get("server")), "user": text(mqtt.get("user")), "connected": bool(table(s.get("mqtt")).get("connected"))},
                 address={"mode": "static", "ip": text(sta.get("ip")), "mask": text(sta.get("netmask")), "gateway": text(sta.get("gw")), "dns": text(sta.get("nameserver"))}
                 if sta.get("ipv4mode") == "static" else {"mode": "dhcp"},
                 clock=bool(sys.get("unixtime")), why=RESETS.get(sys.get("reset_reason"), ""), newer=text(fresh.get("version"), 40), restart_needed=bool(sys.get("restart_required")),
                 log="live" if table(table(cs.get("debug")).get("websocket")).get("enable") else "off",
                 update={"online": True, "file": False, "how": "It fetches its firmware from Shelly, so it needs the internet."}, backup=True, restore="part", restart=True, web=True, raw=raw)
        if ap.get("enable") and ap.get("is_open"):
            v["notes"].append(["warn", "Its own setup Wi-Fi is still open", "Anybody near it can join that and change its settings. Turn the access point off on its web page.", "", "Open Wi-Fi"])
        watts, states, many = [], set(), {}
        for key in s:
            many[key.split(":")[0]] = many.get(key.split(":")[0], 0) + 1
        for key, now in sorted(s.items()):
            kind, _, n = key.partition(":")
            if not isinstance(now, dict):
                continue
            own = table(c.get(key))
            label = lambda word: text(own.get("name")) or (f"{word} {int(n) + 1}" if many.get(kind, 1) > 1 and n.isdigit() else word)    # noqa: E731, B023
            for wrong in now.get("errors") or [] if isinstance(now.get("errors"), list) else []:
                if wrong in WRONG:
                    v["faults"].append(WRONG[wrong])
            heat = num(table(now.get("temperature")).get("tC"))
            if heat is not None and kind in ("switch", "light", "cover", "rgb", "rgbw", "cct", "rgbcct", "pm1"):
                v["heat"] = max(v["heat"] or -99, heat)
            power = num(now.get("apower"))
            if power is not None:
                watts.append(abs(power))
            if kind == "switch":
                v["controls"].append(control(key, "switch", label("Output"), on=bool(now.get("output")), watts=power, loose=own.get("in_mode") == "detached"))
            elif kind in ("light", "rgb", "rgbw", "cct", "rgbcct"):
                can = ["level"] + (["rgb"] if kind.startswith("rgb") else []) + (["kelvin"] if kind in ("cct",) else [])
                rgb = now.get("rgb")
                span = own.get("ct_range") if isinstance(own.get("ct_range"), list) and len(own.get("ct_range")) == 2 else [2700, 6500]
                v["controls"].append(control(key, "light", label("Light"), on=bool(now.get("output")), level=round(num(now.get("brightness")) or 0), can=can, watts=power,
                                             rgb=rgb if isinstance(rgb, list) and len(rgb) == 3 else [255, 255, 255] if "rgb" in can else None, kelvin=num(now.get("ct")), kmin=span[0], kmax=span[1]))
            elif kind == "cover":
                v["controls"].append(control(key, "cover", label("Shutter"), state=text(now.get("state"), 20), position=num(now.get("current_pos")) if now.get("pos_control") else None, watts=power))
            elif kind == "input" and isinstance(now.get("state"), bool):
                v["readings"].append(reading(label("Input"), "On" if now["state"] else "Off"))
            elif kind == "temperature":
                v["readings"].append(reading(label("Temperature"), num(now.get("tC")), "\u00b0C"))
            elif kind == "humidity":
                v["readings"].append(reading(label("Humidity"), num(now.get("rh")), "%"))
            elif kind == "devicepower":
                v["readings"].append(reading("Battery", num(table(now.get("battery")).get("percent")), "%"))
            elif kind == "em":
                for p in "abc":
                    if num(now.get(f"{p}_act_power")) is not None:
                        v["readings"] += [reading(f"Phase {p.upper()} Power", num(now[f"{p}_act_power"]), "W"), reading(f"Phase {p.upper()} Voltage", num(now.get(f"{p}_voltage")), "V")]
                if num(now.get("total_act_power")) is not None:
                    watts.append(abs(num(now["total_act_power"])))
            elif kind == "em1" and num(now.get("act_power")) is not None:
                watts.append(abs(num(now["act_power"])))
                v["readings"].append(reading(label("Meter"), num(now["act_power"]), "W"))
            if num(now.get("voltage")) is not None and kind in ("switch", "light", "cover", "pm1", "em1") and not any(r["name"] == "Voltage" for r in v["readings"]):
                v["readings"].append(reading("Voltage", num(now["voltage"]), "V"))
            if num(now.get("current")) is not None and kind in ("switch", "pm1") and many[kind] == 1:
                v["readings"].append(reading("Current", num(now["current"]), "A", 2))
            total = num(table(now.get("aenergy")).get("total"))
            if total is not None:
                v["readings"].append(reading("Energy" if many[kind] == 1 else f"{label('Output')} Energy", total / 1000, "kWh", 2))
            if kind in ("switch", "light", "rgb", "rgbw", "cct", "rgbcct") and own.get("initial_state"):
                states.add({"restore_last": "last", "match_input": "switch"}.get(own["initial_state"], own["initial_state"]))
        if watts:
            v["watts"] = round(sum(watts), 1)
            v["readings"].insert(0, reading("Power", v["watts"], "W"))
        v["settings"] = {"name": v["name"], "tz": text(table(cs.get("location")).get("tz")), "mqtt": v["mqtt"], "cloud": bool(table(c.get("cloud")).get("enable")), "address": v["address"]}
        v["offers"] = ["name", "tz", "mqtt", "cloud", "password"] + (["address"] if sta.get("enable") else [])
        if states:
            v["settings"]["power_on"] = states.pop() if len(states) == 1 else "mixed"
            v["offers"].append("power_on")
        return v

    def _call(self, method: str, says: str, timeout: float = 8.0, **params) -> Ask:
        body = json.dumps({"id": 1, "method": method, "params": params}, separators=(",", ":"))
        return Ask(self.kind, "/rpc", method="POST", body=body.encode(), mime="application/json", says=says, timeout=timeout)

    def act(self, v, c, verb, value):
        kind, i = c["id"].split(":")
        i, name = int(i), c["name"]
        if c["type"] == "cover":
            if verb == "position":
                return [self._call("Cover.GoToPosition", f"{name} to {value}%", id=i, pos=whole(value, 0, 100))]
            if verb not in ("open", "close", "stop"):
                raise Cannot("That is not something this can do.")
            return [self._call(f"Cover.{verb.title()}", f"{name} {verb}", id=i)]
        method = {"switch": "Switch", "light": "Light", "rgb": "RGB", "rgbw": "RGBW", "cct": "CCT", "rgbcct": "RGBCCT"}[kind] + ".Set"
        if c["type"] == "light" and verb == "level":
            return [self._call(method, f"{name} to {value}%", id=i, on=True, brightness=whole(value, 1, 100))]
        if c["type"] == "light" and verb == "rgb" and "rgb" in c["can"]:
            return [self._call(method, f"{name} colour", id=i, on=True, rgb=colour(value))]
        if c["type"] == "light" and verb == "kelvin" and "kelvin" in c["can"]:
            return [self._call(method, f"{name} to {value} K", id=i, on=True, ct=whole(value, c["kmin"], c["kmax"]))]
        return [self._call(method, f"{name} {verb}", id=i, on=switch_verb(c, verb))]

    def put(self, v, setting, value):
        if setting == "name":
            return [self._call("Sys.SetConfig", f"name {value}", config={"device": {"name": plain(value)}})]
        if setting == "power_on":
            if value not in ("off", "on", "last"):
                raise Cannot("It can stay off, turn on, or go back to how it was.")
            names = {"switch": "Switch", "light": "Light", "rgb": "RGB", "rgbw": "RGBW", "cct": "CCT", "rgbcct": "RGBCCT"}
            outs = [c["id"].split(":") for c in v["controls"] if c["type"] in ("switch", "light")]
            state = {"last": "restore_last"}.get(value, value)
            return [self._call(f"{names[k]}.SetConfig", f"after a power cut: {value}", id=int(i), config={"initial_state": state}) for k, i in outs]
        if setting == "tz":
            return [self._call("Sys.SetConfig", f"time zone {value}", config={"location": {"tz": plain(value)}})]
        if setting == "mqtt":
            if not value["on"]:
                return [self._call("MQTT.SetConfig", "MQTT off", config={"enable": False})]
            more = {"user": plain(value["user"]), "pass": plain(value["password"])} if value.get("user") else {"user": None}
            return [self._call("MQTT.SetConfig", f"MQTT server {broker(value)}", config={"enable": True, "server": broker(value), **more})]
        if setting == "cloud":
            return [self._call("Cloud.SetConfig", "cloud on" if value else "cloud off", config={"enable": bool(value)})]
        if setting == "password":
            if not v["host"]:
                raise Cannot("The device did not say its id, which a password needs.")
            digest = hashlib.sha256(f"admin:{v['host']}:{plain(value)}".encode()).hexdigest()
            return [self._call("Shelly.SetAuth", "password set", user="admin", realm=v["host"], ha1=digest)]
        if setting == "address":
            sta = {"ipv4mode": "dhcp"} if value["mode"] == "dhcp" else {"ipv4mode": "static", "ip": value["ip"], "netmask": value["mask"], "gw": value["gateway"], "nameserver": value["dns"]}
            return [self._call("WiFi.SetConfig", f"address {value.get('ip', 'from the router')}", config={"sta": sta})]
        raise Cannot("This Shelly does not offer this.")

    def after(self, setting):
        return setting == "mqtt"

    def restart(self, v):
        return self._call("Shelly.Reboot", "restart")

    def update(self, v):
        return self._call("Shelly.Update", "firmware update", timeout=20.0, stage="stable")

    def log_on(self, on: bool) -> Ask:
        return self._call("Sys.SetConfig", f"log {'on' if on else 'off'}", config={"debug": {"websocket": {"enable": on}}})

    async def backup(self, door, t):
        out = {"config": await self._get(door, t, "Shelly.GetConfig"), "device": said(await door.read(t, Ask(self.kind, "/shelly")), self)}
        for name, method, key in (("schedules", "Schedule.List", "jobs"), ("webhooks", "Webhook.List", "hooks"), ("scripts", "Script.List", "scripts")):
            try:
                out[name] = (await self._get(door, t, method)).get(key) or []
            except NeedsPassword:
                raise
            except Trouble:                     # not every model has all three
                continue
        for s in rows(out.get("scripts"))[:10]:
            code, left = "", 1
            while left and len(code) < 100_000 and isinstance(s.get("id"), int):
                got = await self._get(door, t, "Script.GetCode", id=s["id"], offset=len(code.encode()), len=1024)
                part, left = got.get("data"), got.get("left")
                if not isinstance(part, str) or not part:
                    break
                code += part
            s["code"] = code
        return out

    def restore(self, v, saved):
        out, names = [], {"switch": "Switch", "light": "Light", "cover": "Cover", "input": "Input", "rgb": "RGB", "rgbw": "RGBW", "cct": "CCT", "rgbcct": "RGBCCT", "ble": "BLE", "cloud": "Cloud"}
        config = table(saved.get("config"))
        sys = table(config.get("sys"))
        part = {k: {i: j for i, j in table(sys.get(k)).items() if i in keep and j is not None} for k, keep in (("device", ("name", "eco_mode", "discoverable")), ("location", ("tz", "lat", "lon")))}
        part = {k: p for k, p in part.items() if p}
        if part:
            out.append(self._call("Sys.SetConfig", "name, place and time zone", config=part))
        for key, own in config.items():
            kind, _, n = key.partition(":")
            if kind not in names or not isinstance(own, dict) or n and not n.isdigit():
                continue
            if n and key not in table(v["raw"]["config"]):
                continue                        # it has fewer of them now, or another profile
            params = {"config": {k: x for k, x in own.items() if k != "id" and (kind != "cloud" or k == "enable")}}
            out.append(self._call(f"{names[kind]}.SetConfig", f"settings of {key.replace(':', ' ')}", **({"id": int(n)} if n else {}), **params))
        left = ["Wi-Fi and the address", "Passwords", "MQTT, which needs its password"]
        left += [f"{len(rows(saved.get(k)))} {w}" for k, w in (("schedules", "schedules"), ("webhooks", "web actions"), ("scripts", "scripts")) if saved.get(k)]
        return out, left
