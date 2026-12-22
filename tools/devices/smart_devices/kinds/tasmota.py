"""Tasmota, over /cm?cmnd=, as its Commands page and its web server's source have it.

A command without a value reads and one with a value sets, all of it by GET, so only the reading ones listed in
asks.py pass as reads. WebPassword and MqttPassword without a value print the password: they are never asked.
"""

from __future__ import annotations

import base64
import re

from .. import zones
from ..asks import Ask
from .base import Cannot, Driver, Refused, colour, control, form, num, plain, reading, said, switch_verb, table, text, view, whole

STATES = {0: "off", 1: "on", 3: "last"}
UNITS = {"Temperature": "\u00b0", "Humidity": "%", "Pressure": "hPa", "Illuminance": "lx", "CarbonDioxide": "ppm", "Distance": "cm", "DewPoint": "\u00b0"}
ENERGY = (("Power", "Power", "W", 1), ("Voltage", "Voltage", "V", 0), ("Current", "Current", "A", 2), ("Today", "Energy Today", "kWh", 2), ("Total", "Energy", "kWh", 1))


def seconds(uptime) -> float | None:
    """"1T02:33:26" or "1 02:33:26"."""
    m = re.fullmatch(r"(?:(\d+)[T ])?(\d+):(\d\d):(\d\d)", uptime) if isinstance(uptime, str) else None
    return ((int(m[1] or 0) * 24 + int(m[2])) * 60 + int(m[3])) * 60 + int(m[4]) if m else None


class Tasmota(Driver):
    kind, make, own = "tasmota", "Tasmota", "a device with Tasmota"

    def words(self, reply, got) -> str:
        return "The device refused" + (f" (code {reply.status})." if reply.status != 200 else ". Its firmware does not know this command.")

    def check(self, reply):
        if reply.status >= 400 or table(reply.json()).get("Command") in ("Unknown", "Error"):
            raise Refused(self.words(reply, None))
        if b"Failed" in reply.body and b"Upload" in reply.body:
            raise Refused("The device did not take the file: " + (text(re.sub(r"<[^>]*>", " ", reply.text().partition("Failed")[2]), 100) or "it did not say why") + ".")

    def _read(self, command: str) -> Ask:
        return Ask(self.kind, "/cm", (("cmnd", command),))

    def _do(self, command: str, says: str) -> Ask:
        return Ask(self.kind, "/cm", (("cmnd", command),), says=says, timeout=8.0)

    async def look(self, door, t, deep: bool) -> dict:
        s = said(await door.read(t, self._read("Status 0")), self)
        more = t.view.get("raw", {}).get("more")
        if deep or more is None:
            more = {}
            for c in ("IPAddress1", "TimeStd", "TimeDst", "SetOption73"):
                more[c] = said(await door.read(t, self._read(c)), self).get(c)
        return self.view(s, {"more": more}, door.signed(t))

    def view(self, s: dict, raw: dict, signed: bool = False) -> dict:
        top, prm, fwr, net, mqt, tim, sns, sts, log = (table(s.get(k)) for k in ("Status", "StatusPRM", "StatusFWR", "StatusNET", "StatusMQT", "StatusTIM", "StatusSNS", "StatusSTS", "StatusLOG"))
        more, wifi = raw["more"], table(sts.get("Wifi"))
        names = top.get("FriendlyName") if isinstance(top.get("FriendlyName"), list) else [top.get("FriendlyName")]
        version = text(fwr.get("Version"), 60)
        chip = text(fwr.get("Hardware"), 30)
        # "192.0.2.9 (192.0.2.9)" when it is set by hand, "0.0.0.0 (...)" or "(IP unset) (...)" when it is not.
        m = re.match(r"\d+\.\d+\.\d+\.\d+", str(more.get("IPAddress1") or ""))
        static = m.group(0) if m else ""
        zone = tim.get("Timezone")
        v = view(model=f"Tasmota on {chip}" if chip else "Tasmota", name=text(top.get("DeviceName")) or text(names[0]), host=text(net.get("Hostname"), 63), firmware=re.sub(r"\(.*", "", version),
                 mac=text(net.get("Mac"), 20).replace(":", "").lower(), signal=num(wifi.get("Signal")), ssid=text(wifi.get("SSId"), 40), password=signed,
                 uptime=num(sts.get("UptimeSec")) or seconds(sts.get("Uptime") or prm.get("Uptime")), boots=int(num(prm.get("BootCount"))) if num(prm.get("BootCount")) is not None else None,
                 why=RESTART.get(text(prm.get("RestartReason")), text(prm.get("RestartReason"), 60)),
                 mqtt={"on": bool(mqt.get("MqttHost")), "server": f"{text(mqt.get('MqttHost'))}:{mqt.get('MqttPort')}" if mqt.get("MqttHost") else "", "user": text(mqt.get("MqttUser")),
                       "connected": None} if mqt else {"on": False, "server": "", "user": "", "connected": False},
                 address={"mode": "static", "ip": static, "mask": text(net.get("Subnetmask")), "gateway": text(net.get("Gateway")), "dns": text(net.get("DNSServer1") or net.get("DNSServer"))}
                 if static and static != "0.0.0.0" else {"mode": "dhcp"},
                 clock=not str(tim.get("UTC") or "1970").startswith("1970") and "1970" not in str(tim.get("UTC")), heat=num(table(sns.get("ESP32")).get("Temperature")),
                 log="live" if num(log.get("WebLog")) else "off", backup=True, restore="whole", restart=True, web=True, raw=raw)
        v["ota"], v["chip"] = text(prm.get("OtaUrl"), 200), chip
        variant = re.search(r"\((?:release-)?([^)]*)\)", version)
        v["update"] = {"online": bool(v["ota"]), "file": chip.startswith("ESP8") or not chip, "how": f"It fetches {v['ota'].rsplit('/', 1)[-1]} from the address in its own settings, so it needs to reach that."
                       if v["ota"] else "It has no address to fetch firmware from. Use a file."}
        v["variant"] = variant.group(1) if variant else ""
        energy = table(sns.get("ENERGY"))
        powers = [(k, sts[k]) for k in sorted(sts, key=lambda k: (len(k), k)) if re.fullmatch(r"POWER\d{0,2}", k)]
        light = "Dimmer" in sts or "Color" in sts or "CT" in sts
        for i, (k, now) in enumerate(powers):
            on = str(now).upper() in ("ON", "1") if not isinstance(now, dict) else str(now.get("STATE")).upper() == "ON"
            name = text(names[i]) if i < len(names) and names[i] else ""
            if light and i == len(powers) - 1:
                can = ["level"] if "Dimmer" in sts else []
                rgb = None
                if "HSBColor" in sts:
                    can.append("rgb")
                    hexa = str(sts.get("Color") or "")
                    rgb = [int(hexa[n:n + 2], 16) for n in (0, 2, 4)] if re.fullmatch(r"[0-9A-Fa-f]{6,10}", hexa) else [int(x) for x in hexa.split(",")[:3]] if re.fullmatch(r"\d+(,\d+){2,4}", hexa) else [255, 255, 255]
                if "CT" in sts:
                    can.append("kelvin")
                ct = num(sts.get("CT"))
                v["controls"].append(control(f"power:{k[5:] or ''}", "light", name or "Light", on=on, level=round(num(sts.get("Dimmer")) or 0), can=can, rgb=rgb,
                                             kelvin=round(1e6 / ct) if ct else None, kmin=2000, kmax=6500))
            else:
                v["controls"].append(control(f"power:{k[5:] or ''}", "switch", name if len(powers) == 1 and name else name or f"Output {i + 1}", on=on,
                                             watts=num(energy.get("Power")) if len(powers) == 1 else None, loose=table(more).get("SetOption73") == "ON"))
        for k in sns:
            m = re.fullmatch(r"(?:Shutter|SHUTTER)(\d)", k)
            if m:
                now = table(sns[k])
                v["controls"].append(control(f"shutter:{m[1]}", "cover", f"Shutter {m[1]}", position=num(now.get("Position")),
                                             state={1: "opening", -1: "closing"}.get(now.get("Direction"), "stopped")))
        for key, name, unit, digits in ENERGY:
            got = energy.get(key)
            got = num(got[0]) if isinstance(got, list) and got else num(got)
            if got is not None:
                v["readings"].append(reading(name, got, unit, digits))
                if key == "Power":
                    v["watts"] = got
        degree = "\u00b0" + (text(sns.get("TempUnit"), 1) or "C")
        for sensor, got in list(sns.items())[:20]:
            for k, x in table(got).items() if sensor not in ("ENERGY", "ESP32") else ():
                if k in UNITS and num(x) is not None:
                    v["readings"].append(reading(k if k not in {r["name"] for r in v["readings"]} else f"{sensor} {k}", num(x), degree if UNITS[k] == "\u00b0" else UNITS[k]))
        v["settings"] = {"name": v["name"], "power_on": STATES.get(top.get("PowerOnState"), "other"), "mqtt": v["mqtt"], "address": v["address"],
                         "tz": {"zone": str(zone), "std": _rule(more.get("TimeStd"), "TimeStd"), "dst": _rule(more.get("TimeDst"), "TimeDst")}}
        v["offers"] = ["name", "tz", "mqtt", "password", "address"] + (["power_on"] if powers else [])
        return v

    def act(self, v, c, verb, value):
        where, i = c["id"].split(":")
        name = c["name"]
        if where == "shutter":
            i = int(i)
            if verb == "position":
                return [self._do(f"ShutterPosition{i} {whole(value, 0, 100)}", f"{name} to {value}%")]
            if verb not in ("open", "close", "stop"):
                raise Cannot("That is not something this can do.")
            return [self._do(f"Shutter{verb.title()}{i}", f"{name} {verb}")]
        if c["type"] == "light" and verb == "level" and "level" in c["can"]:
            return [self._do(f"Dimmer {whole(value, 1, 100)}", f"{name} to {value}%")]
        if c["type"] == "light" and verb == "rgb" and "rgb" in c["can"]:
            return [self._do("Color2 " + ",".join(map(str, colour(value))), f"{name} colour")]
        if c["type"] == "light" and verb == "kelvin" and "kelvin" in c["can"]:
            return [self._do(f"CT {max(153, min(500, round(1e6 / whole(value, 2000, 6500))))}", f"{name} to {value} K")]
        return [self._do(f"Power{i or 1} {'ON' if switch_verb(c, verb) else 'OFF'}", f"{name} {verb}")]

    def put(self, v, setting, value):
        if setting == "name":
            if len(plain(value, ";")) > 32 or value in ("0", "1", '"'):
                raise Cannot("Tasmota takes a name of 2 to 32 characters.")
            return [self._do(f"DeviceName {value}", f"name {value}"), self._do(f"FriendlyName1 {value}", f"name {value}")]
        if setting == "power_on":
            if value not in STATES.values():
                raise Cannot("It can stay off, turn on, or go back to how it was.")
            return [self._do(f"PowerOnState {next(k for k, s in STATES.items() if s == value)}", f"after a power cut: {value}")]
        if setting == "tz":
            commands = zones.tasmota(zones.posix(value))
            if not commands:
                raise Cannot("Tasmota has no way to follow this time zone's rules.")
            return [self._do(c, f"time zone {value}") for c in commands]
        if setting == "mqtt":
            if not value["on"]:
                return [self._do("SetOption3 0", "MQTT off")]
            if value["port"] < 2 or value["port"] > 32766:
                raise Cannot("Tasmota takes a port from 2 to 32766.")
            who = f"; MqttUser {plain(value['user'], ';')}; MqttPassword {plain(value['password'], ';')}" if value.get("user") else "; MqttUser 0; MqttPassword 0"
            if value.get("user") and len(value["password"]) < 5:
                raise Cannot("Tasmota takes an MQTT password of at least 5 characters.")
            # In one Backlog, because each of these alone would restart it.
            return [self._do(f"Backlog SetOption3 1; MqttHost {plain(value['host'], ';')}; MqttPort {value['port']}{who}", f"MQTT server {value['host']}:{value['port']}")]
        if setting == "password":
            if not 2 <= len(plain(value, ";")) <= 32:
                raise Cannot("Tasmota takes a password of 2 to 32 characters.")
            return [self._do(f"WebPassword {value}", "password set")]
        if setting == "address":
            if value["mode"] == "dhcp":
                return [self._do("IPAddress1 0.0.0.0", "address from the router")]
            return [self._do(f"IPAddress{n} {value[k]}", f"address {value['ip']}") for n, k in ((1, "ip"), (2, "gateway"), (3, "mask"), (4, "dns"))]
        raise Cannot("Tasmota has no cloud." if setting == "cloud" else "Tasmota does not offer this.")

    def matches(self, v, setting, want):
        if setting != "tz":
            return super().matches(v, setting, want)
        now, commands = v["settings"]["tz"], zones.tasmota(zones.posix(want))
        if len(commands) == 1:                  # one fixed distance from UTC, which older versions give as a number of hours
            m = re.fullmatch(r"([+-]?)(\d{1,2})(?::(\d\d))?", now["zone"])
            return bool(m) and f"Timezone {m[1] or '+'}{int(m[2]):02d}:{m[3] or '00'}" == commands[0]
        return now["zone"] == "99" and [f"TimeStd {now['std']}", f"TimeDst {now['dst']}"] == commands[:2]

    def after(self, setting):
        return setting == "address"

    def restart(self, v):
        return self._do("Restart 1", "restart")

    def update(self, v):
        return self._do("Upgrade 1", "firmware update")

    def upload(self, v, t, name, data):
        # Its Firmware Upgrade page has to be opened first: that is what tells it what the next file is.
        body, mime = form("u2", name, data)
        return [Ask(self.kind, "/up", says="ready for a firmware file"), Ask(self.kind, "/u2", method="POST", body=body, mime=mime, says=f"firmware file {name}", timeout=150.0)]

    async def backup(self, door, t):
        out = {"status": said(await door.read(t, self._read("Status 0")), self), "commands": {}}
        for c in ("PowerOnState", "Timezone", "TimeStd", "TimeDst", "Template", "Module", "OtaUrl", "SetOption19", "SetOption73"):
            out["commands"][c] = said(await door.read(t, self._read(c)), self)
        got = await door.read(t, Ask(self.kind, "/dl", timeout=15.0))
        if got.status == 200 and 1000 < len(got.body) < 200_000:
            out["file"] = base64.b64encode(got.body).decode()
        for k in ("StatusSNS", "StatusSTS", "StatusTIM"):
            out["status"].pop(k, None)
        return out

    def restore(self, v, saved):
        if not saved.get("file"):
            raise Cannot("This backup does not hold the device's own configuration file, so there is nothing to put back.")
        body, mime = form("u2", "config.dmp", base64.b64decode(saved["file"]))
        return [Ask(self.kind, "/rs", says="ready for its configuration"), Ask(self.kind, "/u2", method="POST", body=body, mime=mime, says="its saved configuration", timeout=60.0)], []


def _rule(value, name: str) -> str:
    """{"Hemisphere":0,"Week":2,"Month":3,"Day":1,"Hour":2,"Offset":-240} as "0,2,3,1,2,-240"."""
    d = table(value)
    return ",".join(str(d.get(k)) for k in ("Hemisphere", "Week", "Month", "Day", "Hour", "Offset")) if d else ""


RESTART = {"Power On": "Its power came back", "Software/System restart": "It was told to restart", "Exception": "Its firmware crashed", "Hardware Watchdog": "Its firmware got stuck",
           "Software Watchdog": "Its firmware got stuck", "External System": "Its reset button or its supply restarted it", "Vbat power on reset": "Its power came back",
           "Software reset CPU": "It was told to restart", "Brownout": "Its supply voltage dipped"}
