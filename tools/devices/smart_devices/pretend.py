"""A made-up house: devices that answer as the real ones do, for the tests and for /panel?demo=1.

Each fake is written from its maker's published documents, side effects included: a Shelly of the first
generation switches on a GET, and Tasmota takes no upload until its upgrade page has been opened. World answers
the same calls as wire.Wire and has no network at all, so nothing done here can reach a real device. It keeps a
list of every request that changed a device, which is what the tests hold the door to.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import random
import time
from urllib.parse import unquote

from .asks import Ask
from .wire import At, Closed, Moved, NeedsPassword, NoAnswer, Reply


def reply(body, status: int = 200, **headers) -> Reply:
    raw = body if isinstance(body, bytes) else body.encode() if isinstance(body, str) else json.dumps(body).encode()
    return Reply(status, {k.replace("_", "-"): v for k, v in headers.items()}, raw)


def wave(seed: float, middle: float, swing: float, seconds: float = 60.0) -> float:
    t = time.time() / seconds + seed
    return middle + swing * (0.7 * math.sin(t * 6.28) + 0.3 * math.sin(t * 17.1))


class Fake:
    kind = ""
    server = ""
    page = ""

    def __init__(self, ip: str, mac: str, **more) -> None:
        self.ip, self.mac = ip, mac.lower()
        self.s: dict = {}                       # what a change changes
        self.password = more.pop("password", "")
        self.up_since = time.time() - more.pop("up", 86400 * 3.2)
        self.signal, self.off = more.pop("signal", -58), more.pop("off", False)
        self.newer = more.pop("newer", "")
        self.down_until = 0.0
        self.refuse: set[str] = set()           # settings it says no to
        self.lies: set[str] = set()             # settings it says yes to and forgets
        self.stays_down = False                 # after its next restart
        self.old_again = False                  # its next update does not take
        self.pace = 1.0
        self.seed = int(self.mac[-4:], 16) / 9999
        self.tls_only = False
        self.setup(**more)

    def setup(self, **more) -> None:
        raise NotImplementedError

    def handle(self, ask: Ask) -> Reply:
        raise NotImplementedError

    def uptime(self) -> int:
        return max(0, int(time.time() - self.up_since))

    def rssi(self) -> int:
        return round(wave(self.seed, self.signal, 1.6, 40))

    def restart(self, seconds: float = 4.0) -> None:
        self.down_until = time.time() + (1e9 if self.stays_down else seconds * self.pace)
        self.up_since = self.down_until

    def open_to_all(self, ask: Ask) -> bool:
        return False

    def says(self) -> dict | None:
        """Its mDNS introduction."""
        return None


class Shelly1(Fake):
    kind = "shelly1"
    page = "<html><title>Shelly Web Admin</title></html>"

    def setup(self, type="SHPLG-S", name="", watts=0.0, on=True, mode="relay", outputs=1, lights=0, version="1.12.1", loose=False, **more) -> None:
        self.watts = watts
        self.s = {"type": type, "name": name or None, "mode": mode, "relays": [{"name": None, "ison": on, "default_state": "off", "btn_type": "detached" if loose else "toggle", "auto_on": 0, "auto_off": 0} for _ in range(outputs)],
                  "lights": [{"ison": on, "brightness": 60, "default_state": "last"} for _ in range(lights)], "roller": {"state": "stop", "current_pos": 40, "positioning": True},
                  "mqtt": {"enable": False, "server": "192.0.2.3:1883", "user": ""}, "cloud": True, "tz": "Europe/Sofia", "auto_tz": True, "sta": {"ipv4_method": "dhcp", "ip": None, "gw": None, "mask": None, "dns": None},
                  "debug": False, "fw": f"20230913-112003/v{version}-g8cba5e2", **more}

    def host(self) -> str:
        return f"shelly{'plug-s' if self.s['type'] == 'SHPLG-S' else self.s['type'][2:].lower()}-{self.mac[-6:].upper()}"

    def open_to_all(self, ask):
        return ask.path == "/shelly"

    def says(self):
        return {"host": self.host(), "services": {"_http._tcp": {"name": self.host(), "port": 80, "txt": {"id": self.host()}}}}

    def handle(self, ask: Ask) -> Reply:
        s, q, p = self.s, ask.params(), ask.path
        if ask.method != "GET":
            return reply("Method not allowed", 405)
        if p == "/":
            return reply(self.page)
        if p == "/shelly":
            return reply({"type": s["type"], "mac": self.mac.upper(), "auth": bool(self.password), "fw": s["fw"], "longid": 0, "discoverable": True})
        if p == "/status":
            heat = round(wave(self.seed, 44, 2), 1)
            out = {"wifi_sta": {"connected": True, "ssid": "Example", "ip": self.ip, "rssi": self.rssi()}, "cloud": {"enabled": s["cloud"], "connected": s["cloud"]}, "mqtt": {"connected": s["mqtt"]["enable"]},
                   "time": "12:00", "unixtime": int(time.time()), "has_update": bool(self.newer), "mac": self.mac.upper(), "update": {"status": "pending" if self.newer else "idle", "has_update": bool(self.newer),
                                                                                                                                       "new_version": f"20231219-133953/v{self.newer or '1'}-g0", "old_version": s["fw"]},
                   "uptime": self.uptime(), "tmp": {"tC": heat, "is_valid": True}, "temperature": heat, "overtemperature": False}
            out["relays"] = [{"ison": r["ison"], "has_timer": False, "overpower": False} for r in s["relays"]]
            if s["mode"] == "roller":
                out["rollers"] = [{**s["roller"], "power": 0, "is_valid": True}]
            if s["lights"]:
                out["lights"] = [{"ison": x["ison"], "brightness": x["brightness"], "mode": "white"} for x in s["lights"]]
            if s["type"] == "SHSW-1":           # it has no meter, and gives one that reads 0
                out["meters"] = [{"power": 0.0, "is_valid": True}]
            if self.watts:
                out["meters"] = [{"power": round(wave(self.seed, self.watts, self.watts * 0.03), 1) if (s["relays"] or s["lights"])[0]["ison"] else 0.0, "is_valid": True, "total": 4_812_345}]
            return reply(out)
        if p == "/reboot":
            self.restart()
            return reply({"ok": True})
        if p == "/ota":
            if q.get("update") == "true" and self.newer:
                self.restart(8)
                if not self.old_again:
                    s["fw"], self.newer = f"20231219-133953/v{self.newer}-g0", ""
                self.old_again = False
            return reply({"status": "updating" if q else "idle", "has_update": bool(self.newer), "new_version": "", "old_version": s["fw"]})
        if p in ("/debug/log", "/debug/log1"):
            return reply("".join(f"{i * 1000} shelly_http.c:{40 + i}  http request handled\n" for i in range(12)) if s["debug"] else "", 200 if s["debug"] else 404)
        parts = p.strip("/").split("/")
        if parts[0] in ("relay", "light", "roller") and len(parts) == 2 and parts[1].isdigit():
            i, many = int(parts[1]), s["relays"] if parts[0] == "relay" else s["lights"] if parts[0] == "light" else [s["roller"]]
            if i >= len(many):
                return reply("Not found", 404)
            x = many[i]
            if parts[0] == "roller":
                if "go" in q:
                    x["current_pos"] = {"open": 100, "close": 0, "to_pos": int(q.get("roller_pos", 0) or 0)}.get(q["go"], x["current_pos"])
            elif q.get("turn") in ("on", "off", "toggle") and "relay" not in self.lies:
                x["ison"] = not x["ison"] if q["turn"] == "toggle" else q["turn"] == "on"
            if "brightness" in q:
                x["brightness"] = int(q["brightness"])
            return reply(x)
        if parts[0] != "settings":
            return reply("Not Found", 404)
        for key, part in (("name", "name"), ("timezone", "tz"), ("mqtt_enable", "mqtt")):
            if key in q and part in self.refuse:
                return reply(f"Bad {key}!", 400)
        if p == "/settings/login":
            if q.get("enabled") == "1" and "password" not in self.lies:
                self.password = q.get("password", "")
            return reply({"enabled": bool(self.password), "unprotected": False, "username": "admin"})
        if p == "/settings/cloud":
            if "enabled" in q and "cloud" not in self.lies:
                s["cloud"] = q["enabled"] in ("1", "true")
            return reply({"enabled": s["cloud"], "connected": s["cloud"]})
        if p == "/settings/sta":
            if "ipv4_method" in q:
                s["sta"] = {"ipv4_method": q["ipv4_method"], "ip": q.get("ip"), "gw": q.get("gateway"), "mask": q.get("netmask"), "dns": q.get("dns")}
                if q.get("ip"):
                    self.ip = q["ip"]
            return reply({"enabled": True, "ssid": "Example", **s["sta"]})
        if p == "/settings/actions":
            return reply({"actions": {"out_on_url": [{"index": 0, "urls": [], "enabled": False}]}})
        if len(parts) == 3 and parts[1] in ("relay", "light"):
            x = (s["relays"] if parts[1] == "relay" else s["lights"])[int(parts[2])]
            if "default_state" in q and "power_on" in self.refuse:
                return reply("Bad default_state!", 400)
            if "power_on" not in self.lies:
                x.update({k: v for k, v in q.items() if k in x})
            return reply(x)
        if p != "/settings":
            return reply("Not Found", 404)
        if "name" in q and "name" not in self.lies:
            s["name"] = q["name"]
        if "timezone" in q:
            s["tz"], s["auto_tz"] = q["timezone"], q.get("tzautodetect") != "false"
        if "mqtt_enable" in q:
            s["mqtt"] = {"enable": q["mqtt_enable"] == "true", "server": q.get("mqtt_server", s["mqtt"]["server"]), "user": q.get("mqtt_user", s["mqtt"]["user"])}
        if "debug_enable" in q:
            s["debug"] = q["debug_enable"] == "true"
        return reply({"device": {"type": s["type"], "mac": self.mac.upper(), "hostname": self.host()}, "wifi_ap": {"enabled": False, "ssid": self.host(), "key": ""}, "wifi_sta": {"enabled": True, "ssid": "Example", **s["sta"]},
                      "mqtt": {**s["mqtt"], "id": self.host()}, "login": {"enabled": bool(self.password), "unprotected": False, "username": "admin"}, "pin_code": "abc123", "name": s["name"], "fw": s["fw"],
                      "cloud": {"enabled": s["cloud"], "connected": s["cloud"]}, "timezone": s["tz"], "tzautodetect": s["auto_tz"], "time": "12:00", "unixtime": int(time.time()), "debug_enable": s["debug"], "mode": s["mode"],
                      "max_power": 2500, "relays": s["relays"], **({"lights": s["lights"]} if s["lights"] else {}), **({"rollers": [{"default_state": "stop"}]} if s["mode"] == "roller" else {})})


class Shelly2(Fake):
    kind = "shelly2"
    server = "ShellyHTTP/1.0.0"
    page = "<!doctype html><title>Shelly</title>"

    def setup(self, app="PlusPlugUS", model="SNPL-00116US", gen=2, name=None, parts=("switch:0",), watts=None, on=True, version="1.4.4", heat=41.0, loose=False, **more) -> None:
        self.app, self.model, self.gen, self.version, self.watts, self.heat = app, model, gen, version, watts, heat
        self.values = more.pop("values", {})
        cfg: dict = {"sys": {"device": {"name": name, "mac": self.mac.upper(), "fw_id": "20240625-122813/1.3.3-gbdfd9b3", "discoverable": True, "eco_mode": False}, "location": {"tz": "Europe/Sofia", "lat": None, "lon": None},
                             "debug": {"mqtt": {"enable": False}, "websocket": {"enable": more.pop("log", False)}, "udp": {"addr": None}}, "cfg_rev": 10},
                     "wifi": {"ap": {"ssid": self.ident(), "is_open": True, "enable": more.pop("ap", False)}, "sta": {"ssid": "Example", "is_open": False, "enable": True, "ipv4mode": "dhcp", "ip": None, "netmask": None, "gw": None, "nameserver": None}},
                     "cloud": {"enable": more.pop("cloud", True), "server": "iot.shelly.cloud:6012/jrpc"}, "mqtt": {"enable": False, "server": None, "client_id": self.ident(), "user": None, "topic_prefix": self.ident(), "rpc_ntf": True, "status_ntf": False}}
        state: dict = {}
        for p in parts:
            kind, n = p.split(":")
            if kind == "switch":
                cfg[p] = {"id": int(n), "name": None, "in_mode": "detached" if loose else "follow", "initial_state": "restore_last", "auto_on": False, "auto_on_delay": 60.0, "auto_off": False, "auto_off_delay": 60.0, "power_limit": 2300}
                state[p] = {"output": on}
            elif kind in ("light", "rgbw"):
                cfg[p] = {"id": int(n), "name": None, "initial_state": "restore_last", "auto_on": False, "auto_off": False}
                state[p] = {"output": on, "brightness": 70, **({"rgb": [255, 140, 40]} if kind == "rgbw" else {})}
            elif kind == "cover":
                cfg[p] = {"id": int(n), "name": None, "initial_state": "stopped", "maxtime_open": 60.0, "maxtime_close": 60.0}
                state[p] = {"state": "stopped", "current_pos": 55}
            else:
                cfg[p] = {"id": int(n), "name": None}
        self.s = {"config": cfg, "state": state, "restart_required": False}

    def ident(self) -> str:
        return f"shelly{self.app.lower()}-{self.mac}"

    def open_to_all(self, ask):
        return ask.path == "/shelly"

    def says(self):
        txt = {"gen": str(self.gen), "app": self.app, "ver": self.version}
        return {"host": self.ident(), "services": {"_http._tcp": {"name": self.ident(), "port": 80, "txt": txt}, "_shelly._tcp": {"name": self.ident(), "port": 80, "txt": txt}}}

    def who(self) -> dict:
        return {"name": self.s["config"]["sys"]["device"]["name"], "id": self.ident(), "mac": self.mac.upper(), "slot": 0, "model": self.model, "gen": self.gen, "fw_id": "x", "ver": self.version, "app": self.app,
                "auth_en": bool(self.password), "auth_domain": self.ident() if self.password else None}

    def status(self) -> dict:
        c, out = self.s["config"], {}
        for p, now in self.s["state"].items():
            kind = p.split(":")[0]
            row = {"id": int(p.split(":")[1]), "source": "http", **now}
            if self.watts is not None and kind != "cover":
                w = round(wave(self.seed, self.watts, self.watts * 0.03), 1) if now.get("output") else 0.0
                row.update(apower=w, voltage=round(wave(self.seed, 121.3, 0.6, 30), 1), current=round(w / 121, 3), aenergy={"total": 12873.5, "by_minute": [0, 0, 0]}, temperature={"tC": self.heat, "tF": 0})
            elif kind == "cover":
                row.update(pos_control=True, apower=0.0, voltage=121.0, temperature={"tC": self.heat, "tF": 0})
            else:
                row["temperature"] = {"tC": self.heat, "tF": 0}
            out[p] = row
        for p in c:
            kind, _, n = p.partition(":")
            if kind == "input":
                out[p] = {"id": int(n), "state": False}
            elif kind == "temperature":
                out[p] = {"id": int(n), "tC": 21.4, "tF": 70.5}
            elif kind == "em":
                a, b, d = (wave(self.seed + i, w, w * 0.08, 25) for i, w in enumerate((620.0, 410.0, 55.0)))
                out[p] = {"id": 0, "a_act_power": round(a, 1), "a_voltage": 120.8, "b_act_power": round(b, 1), "b_voltage": 121.2, "c_act_power": round(d, 1), "c_voltage": 120.4, "total_act_power": round(a + b + d, 1)}
        out.update({"cloud": {"connected": c["cloud"]["enable"]}, "mqtt": {"connected": c["mqtt"]["enable"] and not self.s["restart_required"]}, "wifi": {"sta_ip": self.ip, "status": "got ip", "ssid": "Example", "rssi": self.rssi()},
                    "sys": {"mac": self.mac.upper(), "restart_required": self.s["restart_required"], "time": "12:00", "unixtime": int(time.time()), "uptime": self.uptime(), "ram_free": 151000,
                            "available_updates": {"stable": {"version": self.newer}} if self.newer else {}, "reset_reason": 3}})
        for k, v in self.values.items():
            out.setdefault(k, {}).update(v)
        return out

    def handle(self, ask: Ask) -> Reply:
        q = ask.params()
        if ask.path == "/":
            return reply(self.page, server=self.server)
        if ask.path == "/shelly":
            return reply(self.who(), server=self.server)
        if ask.path.startswith("/relay/") and q.get("turn"):
            self.s["state"][f"switch:{ask.path[7:]}"]["output"] = q["turn"] == "on"
            return reply({"ison": q["turn"] == "on"})
        if ask.path == "/rpc" and ask.method == "POST":
            body = json.loads(ask.body)
            got = self.call(body["method"], body.get("params") or {})
            return reply({"id": body["id"], "src": self.ident(), **({"error": got} if isinstance(got, dict) and "code" in got and "message" in got else {"result": got})})
        if ask.path.startswith("/rpc/"):
            got = self.call(ask.path[5:], {k: json.loads(v) if v[:1] in '{["0123456789tfn' else v for k, v in q.items()} if ask.method == "GET" else json.loads(ask.body))
            return reply(got, 500 if isinstance(got, dict) and "code" in got and "message" in got else 200)
        return reply("Not Found", 404)

    def call(self, method: str, p: dict):
        s, no = self.s, lambda m, c=-103: {"code": c, "message": m}
        service, _, verb = method.partition(".")
        key = f"{service.lower()}:{p.get('id', 0)}"
        if method == "Shelly.GetDeviceInfo":
            return self.who()
        if method == "Shelly.GetStatus":
            return self.status()
        if method == "Shelly.GetConfig":
            return s["config"]
        if method in ("Script.List", "Schedule.List", "Webhook.List"):
            return {"scripts": [{"id": 1, "name": "night", "enable": True, "running": True}]} if service == "Script" else {"jobs": [], "rev": 0} if service == "Schedule" else {"hooks": [], "rev": 0}
        if method == "Script.GetCode":
            code = "print('good night');"
            return {"data": code[p.get("offset", 0):], "left": 0}
        if method == "Shelly.Reboot":
            s["restart_required"] = False
            self.restart()
            return None
        if method == "Shelly.Update":
            if not self.newer:
                return no("No update info!", -114)
            self.restart(8)
            if not self.old_again:
                self.version, self.newer = self.newer, ""
            self.old_again = False
            return None
        if method == "Shelly.SetAuth":
            if p.get("realm") != self.ident() or p.get("user") != "admin":
                return no("Invalid argument 'realm'!")
            if "password" not in self.lies:
                self.password = "sha256:" + p["ha1"]
            return None
        if verb == "SetConfig":
            new = p["config"]
            for part, name in (("device", "name"), ("location", "tz")):
                if service == "Sys" and part in new and name in self.refuse:
                    return no(f"Invalid argument '{name}'!")
            setting = {"MQTT": "mqtt", "Cloud": "cloud", "WiFi": "address"}.get(service, "power_on" if "initial_state" in new else "name" if "device" in new else "tz" if "location" in new else "")
            if setting in self.refuse:
                return no(f"Invalid argument 'config' for {service}!")
            where = service.lower() if service in ("Sys", "WiFi", "MQTT", "Cloud", "BLE") else key
            if where not in s["config"]:
                return no(f"Argument 'id', value {p.get('id')} not found!", -105)
            if setting not in self.lies:
                merge(s["config"][where], {k: v for k, v in new.items() if k != "pass"})
                if service == "MQTT":
                    s["restart_required"] = True
                if service == "WiFi" and new.get("sta", {}).get("ip"):
                    self.ip = new["sta"]["ip"]
            return {"restart_required": s["restart_required"]}
        if key in s["state"]:
            now = s["state"][key]
            if verb == "Set":
                if key in self.refuse:
                    return no("Overpower condition is active!", -109)
                if key not in self.lies:
                    now.update({k: v for k, v in (("output", p.get("on")), ("brightness", p.get("brightness")), ("rgb", p.get("rgb"))) if v is not None})
                return {"was_on": True}
            if verb in ("Open", "Close", "Stop", "GoToPosition"):
                now["current_pos"] = {"Open": 100, "Close": 0, "GoToPosition": p.get("pos")}.get(verb, now["current_pos"])
                return None
        return no(f"No handler for {method}", 404)


def merge(a: dict, b: dict) -> None:
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(a.get(k), dict):
            merge(a[k], v)
        else:
            a[k] = v


class Esphome(Fake):
    kind = "esphome"
    page = '<!DOCTYPE html><html><head><link rel="icon" href="data:"></head><body><esp-app></esp-app><script src="https://oi.esphome.io/v3/www.js"></script></body></html>'

    def setup(self, host="node", title="", version="2026.11.1", platform="ESP32", board="esp32dev", web=True, entities=(), key=True, project="", old=False, **more) -> None:
        self.about = {"host": host, "title": title, "platform": platform, "board": board, "project": project, "key": key}
        self.web, self.version, self.old, self.ota_password = web, version, old, more.pop("ota", "")
        self.s = {"entities": {e["id"]: dict(e) for e in entities}}
        self.moves = more.pop("moves", {})
        self.flashed = b""

    def says(self):
        a = self.about
        txt = {"friendly_name": a["title"], "version": self.version, "mac": self.mac, "platform": a["platform"], "board": a["board"], "network": "wifi", **({"api_encryption": "Noise_NNpsk0_25519_ChaChaPoly_SHA256"} if a["key"] else {}),
               **({"project_name": a["project"]} if a["project"] else {})}
        return {"host": a["host"], "services": {"_esphomelib._tcp": {"name": a["host"], "port": 6053, "txt": txt}}}

    def now(self, e: dict) -> dict:
        out = dict(e)
        if e["id"] in self.moves:
            middle, swing = self.moves[e["id"]]
            v = round(wave(self.seed, middle, swing), 2)
            out.update(value=v, state=f"{v} {e.get('uom', '')}".strip())
        if e.get("uom") == "dBm":
            out.update(value=self.rssi(), state=f"{self.rssi()} dBm")
        if self.old:                            # before 2026.1.3: "sensor-temperature"
            domain, name = e["id"].split("/", 1)
            out["id"] = f"{domain}-{name.lower().replace(' ', '_')}"
        return out

    def events(self):
        yield "ping", json.dumps({"title": self.about["title"] or self.about["host"], "comment": "", "ota": False, "log": True, "lang": "en", "uptime": self.uptime()})
        for e in self.s["entities"].values():
            yield "state", json.dumps(self.now(e))

    def handle(self, ask: Ask) -> Reply:
        if ask.path == "/":
            return reply(self.page)
        parts = [unquote(p) for p in ask.path.strip("/").split("/")]
        ident = "/".join(parts[:-1])
        if self.old:
            ident = next((k for k in self.s["entities"] if k.split("/")[0] == parts[0] and k.split("/", 1)[1].lower().replace(" ", "_") == parts[1]), "") if len(parts) > 1 else ""
        e, q = self.s["entities"].get(ident), ask.params()
        if ask.method != "POST" or not e:
            return reply(b"", 404)
        verb, domain = parts[-1], ident.split("/")[0]
        if ident in self.lies:
            return reply(b"")
        if domain in ("switch", "light", "fan") and verb in ("turn_on", "turn_off", "toggle"):
            on = verb == "turn_on" or verb == "toggle" and e["state"] == "OFF"
            e["state"] = "ON" if on else "OFF"
            if domain != "light":
                e["value"] = on
            if "brightness" in q:
                e["brightness"] = int(q["brightness"])
            if "r" in q:
                e["color"] = {k: int(q[k]) for k in "rgb"}
            if "color_temp" in q:
                e["color_temp"] = int(q["color_temp"])
        elif domain == "cover" and verb in ("open", "close", "stop", "set"):
            at = {"open": 1.0, "close": 0.0, "set": float(q.get("position", 0))}.get(verb, e["value"])
            e.update(value=at, position=at, state="CLOSED" if at == 0 else "OPEN")
        elif domain == "number" and verb == "set":
            e.update(value=q["value"], state=q["value"])
        elif domain == "select" and verb == "set":
            e.update(value=q["option"], state=q["option"])
        elif domain == "button" and verb == "press":
            e["pressed"] = e.get("pressed", 0) + 1
            if "restart" in ident.lower():
                self.restart()
        else:
            return reply(b"", 404)
        return reply(b"")

    def flash(self, ask: Ask, auth) -> Reply:
        if self.ota_password and (not auth or auth[1] != self.ota_password):
            raise NeedsPassword(bool(auth))
        self.flashed = ask.body
        self.version = "2026.12.2"
        self.restart(6)
        return reply({})


class Tasmota(Fake):
    kind = "tasmota"

    def setup(self, name="Tasmota", power=("ON",), watts=None, version="13.4.0", hardware="ESP8285N08", light=None, boots=14, topic="", sensors=None, **more) -> None:
        self.version, self.hardware, self.watts, self.boots, self.sensors = version, hardware, watts, boots, sensors or {}
        self.page = f"<!DOCTYPE html><html><title>{name} - Main Menu</title><div>Tasmota {version} by Theo Arends</div></html>"
        self.server = f"Tasmota/{version} ({hardware})"
        self.s = {"name": name, "names": [name], "power": list(power), "light": light, "poweron": 3, "mqtt": {"on": True, "host": "", "port": 1883, "user": "DVES_USER"}, "zone": "+01:00", "std": "0,0,10,1,3,60", "dst": "0,0,3,1,2,120",
                  "ip": "0.0.0.0", "armed": "", "ota": "http://ota.tasmota.com/tasmota/release/tasmota.bin.gz", "weblog": 2, "options": {}}
        self.log = ["00:00:00.001 HDW: " + hardware, f"00:00:00.017 Project tasmota - {name} Version {version}(release-tasmota)-2_7_6(2024-02-14T14:10:22)", "00:00:02.331 WIF: Connecting to AP1 Example"]

    def told(self, command: str):
        s = self.s
        word, _, value = command.strip().partition(" ")
        value = value.strip()
        low = word.lower()
        if low.startswith("backlog"):
            for c in value.split(";"):
                self.told(c)
            return {}
        if low == "status" and value in ("", "0"):
            return self.status()
        if low.startswith("status"):
            return {}
        if low.startswith("power") and low != "poweronstate":
            i = int(low[5:] or 1) - 1
            if value and "power" not in self.lies:
                s["power"][i] = "ON" if value.upper() in ("ON", "1") else "OFF" if value.upper() in ("OFF", "0") else "OFF" if s["power"][i] == "ON" else "ON"
            return {f"POWER{i + 1 if len(s['power']) > 1 else ''}": s["power"][i]}
        setting = {"devicename": "name", "poweronstate": "power_on", "timestd": "tz", "timedst": "tz", "timezone": "tz", "mqtthost": "mqtt", "webpassword": "password", "ipaddress1": "address"}.get(low, "")
        if value and setting in self.refuse:
            return {"Command": "Error"}
        if value and setting in self.lies:
            return {word: "Done"}
        if low == "devicename":
            s["name"] = value or s["name"]
            return {"DeviceName": s["name"]}
        if low == "friendlyname1":
            s["names"][0] = value or s["names"][0]
            return {"FriendlyName1": s["names"][0]}
        if low == "poweronstate":
            s["poweron"] = int(value) if value else s["poweron"]
            return {"PowerOnState": s["poweron"]}
        if low == "timezone":
            s["zone"] = value or s["zone"]
            return {"Timezone": s["zone"]}
        if low in ("timestd", "timedst"):
            k = low[4:]
            s[k] = value or s[k]
            return {"Time" + k.title(): dict(zip(("Hemisphere", "Week", "Month", "Day", "Hour", "Offset"), map(int, s[k].split(","))))}
        if low == "webpassword":
            if value:
                self.password = value
            return {"WebPassword": self.password}
        if low in ("mqtthost", "mqttport", "mqttuser", "mqttpassword"):
            if value:
                if low != "mqttpassword":
                    s["mqtt"][low[4:]] = int(value) if low == "mqttport" else "" if value == "0" else value
                self.restart(2)
            return {word: "****" if low == "mqttpassword" else s["mqtt"][low[4:]]}
        if low.startswith("ipaddress"):
            if value and low == "ipaddress1":
                s["ip"] = value
            return {word: f"{s['ip'] if s['ip'] != '0.0.0.0' else '(IP unset)'} ({self.ip})" if low == "ipaddress1" else value or "192.0.2.1"}
        if low == "restart" and value:
            if s["ip"] != "0.0.0.0":
                self.ip = s["ip"]
            self.boots += 1
            self.restart(5)
            return {"Restart": "Restarting"}
        if low == "upgrade" and value:
            if self.version != "16.1.0":        # what its server has
                self.restart(9)
                self.boots += 2
                if not self.old_again:
                    self.version = "16.1.0"
                self.old_again = False
            return {"Upgrade": f"Version {self.version} from {s['ota']}"}
        if low.startswith("setoption"):
            if value:
                s["options"][low[9:]] = value
                if low == "setoption3":
                    s["mqtt"]["on"] = value == "1"
            return {word: "ON" if s["options"].get(low[9:]) == "1" else "OFF"}
        if s["light"] is not None and low in ("dimmer", "color2", "ct"):
            if value:
                s["power"][-1] = "ON"
                s["light"][low] = [int(x) for x in value.split(",")] if low == "color2" else int(value)
            return {word: s["light"][low]}
        if low in ("otaurl", "template", "module", "mqtthost"):
            return {word: s.get("ota") if low == "otaurl" else {"NAME": "Sonoff S31"}}
        return {"Command": "Unknown"}

    def status(self) -> dict:
        s, on = self.s, self.s["power"]
        up = self.uptime()
        clock = f"{up // 86400}T{up % 86400 // 3600:02d}:{up % 3600 // 60:02d}:{up % 60:02d}"
        sns: dict = {"Time": time.strftime("%Y-%m-%dT%H:%M:%S"), **self.sensors}
        if self.watts is not None:
            w = round(wave(self.seed, self.watts, self.watts * 0.04)) if on[0] == "ON" else 0
            sns["ENERGY"] = {"TotalStartTime": "2024-01-01T00:00:00", "Total": 341.774, "Yesterday": 1.21, "Today": 0.63, "Power": w, "ApparentPower": w, "Factor": 0.97, "Voltage": 121, "Current": round(w / 121, 3)}
        sts = {"Time": sns["Time"], "Uptime": clock, "UptimeSec": up, "Heap": 26, **{f"POWER{i + 1 if len(on) > 1 else ''}": p for i, p in enumerate(on)},
               "Wifi": {"AP": 1, "SSId": "Example", "Channel": 6, "RSSI": max(0, min(100, 2 * (self.signal + 100))), "Signal": self.rssi(), "LinkCount": 1}}
        if s["light"] is not None:
            sts.update({"Dimmer": s["light"]["dimmer"], "Color": "%02X%02X%02X" % tuple(s["light"]["color2"]), "HSBColor": "30,80,60", "CT": s["light"]["ct"]})
        zone = s["zone"]
        return {"Status": {"Module": 0, "DeviceName": s["name"], "FriendlyName": s["names"], "Topic": "tasmota_" + self.mac[-6:].upper(), "ButtonTopic": "0", "Power": 1, "PowerOnState": s["poweron"]},
                "StatusPRM": {"Baudrate": 115200, "OtaUrl": s["ota"], "RestartReason": "Software/System restart", "Uptime": clock, "BootCount": self.boots, "SaveCount": 72}, "StatusFWR": {"Version": f"{self.version}(release-tasmota)", "BuildDateTime": "2024-02-14T14:10:22",
                                                                                                                                                                                    "Hardware": self.hardware}, "StatusLOG": {"SerialLog": 2, "WebLog": s["weblog"]}, "StatusMEM": {"ProgramSize": 651, "Free": 352},
                "StatusNET": {"Hostname": f"tasmota-{self.mac[-6:].upper()}-1234", "IPAddress": self.ip, "Gateway": "192.0.2.1", "Subnetmask": "255.255.255.0", "DNSServer1": "192.0.2.1", "DNSServer2": "0.0.0.0", "Mac": ":".join(self.mac[i:i + 2] for i in range(0, 12, 2)).upper()},
                **({"StatusMQT": {"MqttHost": s["mqtt"]["host"], "MqttPort": s["mqtt"]["port"], "MqttUser": s["mqtt"]["user"], "MqttCount": 1}} if s["mqtt"]["on"] else {}),
                "StatusTIM": {"UTC": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "Timezone": int(zone) if zone.lstrip("+-").isdigit() else zone}, "StatusSNS": sns, "StatusSTS": sts}

    def handle(self, ask: Ask) -> Reply:
        p, q, s = ask.path, ask.params(), self.s
        if p == "/":
            return reply(self.page, server=self.server)
        if p == "/cm":
            got = self.told(q.get("cmnd", ""))
            self.log.append(f"{time.strftime('%H:%M:%S')}.120 CMD: {q.get('cmnd', '').split(' ')[0]}")
            return reply(got, server=self.server)
        if p == "/cs":
            if q.get("c1"):
                self.told(q["c1"])
            n = int(q.get("c2", 0) or 0)
            self.log.append(f"{time.strftime('%H:%M:%S')}.402 MQT: tele/tasmota/STATE = {{\"Heap\":26}}")
            del self.log[:-60]
            last = n + 1 if n else len(self.log)
            return reply(f"{last}}}1{1 if n else 0}}}1" + "\n".join(self.log if not n else self.log[-1:]) + "}1", content_type="text/plain")
        if p == "/up":
            s["armed"] = "firmware"
            return reply("<html>Firmware Upgrade</html>")
        if p == "/rs":
            s["armed"] = "settings"
            return reply("<html>Restore Configuration</html>")
        if p == "/dl":
            return reply(b"\x15" * 4096, content_disposition="attachment; filename=Config.dmp")
        if p == "/u2" and ask.method == "POST":
            armed, s["armed"] = s["armed"], ""
            if armed == "firmware":
                if b"\xe9" not in ask.body and b"\x1f\x8b" not in ask.body:
                    return reply("Upload <font color='#f00'>Failed</font></b><br><br>Magic byte is not 0xE9")
                self.version = "16.1.0"
                self.restart(6)
            elif armed == "settings":
                s["restored"] = hashlib.sha256(ask.body).hexdigest()[:8]
                self.restart(4)
            else:                               # what the real one does with a file nobody announced: nothing
                return reply("Upload <font>Successful</font>")
            return reply("Upload <font>Successful</font></b><br>")
        return reply("Not found", 404)


class Wled(Fake):
    kind = "wled"
    page = "<!DOCTYPE html><html><head><title>WLED</title></head></html>"

    def setup(self, name="WLED", version="0.15.0", arch="esp32", release="ESP32", count=120, on=True, pin=False, **more) -> None:
        self.version, self.arch, self.release, self.count, self.pin = version, arch, release, count, pin
        self.s = {"state": {"on": on, "bri": 128, "transition": 7, "ps": -1, "mainseg": 0, "seg": [{"id": 0, "start": 0, "stop": count, "on": True, "bri": 255, "col": [[255, 160, 60], [0, 0, 0], [0, 0, 0]], "fx": 0, "pal": 0}]},
                  "cfg": {"rev": [1, 0], "vid": 2412100, "id": {"mdns": f"wled-{self.mac[-6:]}", "name": name, "inv": "Light"},
                          "nw": {"ins": [{"ssid": "Example", "pskl": 12, "bssid": "", "ip": [0, 0, 0, 0], "gw": [0, 0, 0, 0], "sn": [255, 255, 255, 0]}], "dns": [8, 8, 8, 8]}, "ap": {"ssid": "WLED-AP", "pskl": 8},
                          "hw": {"led": {"total": count, "maxpwr": 850}}, "light": {"tr": {"dur": 7}}, "def": {"ps": 0, "on": True, "bri": 128},
                          "if": {"mqtt": {"en": False, "broker": "", "port": 1883, "user": "", "pskl": 0, "topics": {"device": f"wled/{self.mac[-6:]}", "group": "wled/all"}}, "ntp": {"en": False, "host": "0.wled.pool.ntp.org", "tz": 0, "offset": 0}}},
                  "presets": {"0": {}, "1": {"on": True, "bri": 128, "n": "Evening"}, "2": {"on": True, "bri": 40, "n": "Night Light"}, "3": {"on": True, "bri": 255, "n": "Work"}}}

    def says(self):
        host = self.s["cfg"]["id"]["mdns"]
        return {"host": host, "services": {"_wled._tcp": {"name": host, "port": 80, "txt": {"mac": self.mac}}, "_http._tcp": {"name": host, "port": 80, "txt": {}}}}

    def info(self) -> dict:
        lit = self.s["state"]["on"]
        return {"ver": self.version, "vid": 2412100, "cn": "Kosen", "release": self.release, "leds": {"count": self.count, "pwr": round(self.count * self.s["state"]["bri"] / 20) if lit else 0, "fps": 42 if lit else 2, "maxpwr": 850}, "name": self.s["cfg"]["id"]["name"],
                "wifi": {"bssid": "02:00:00:00:00:01", "rssi": self.rssi(), "signal": 80, "channel": 6}, "arch": self.arch, "core": "v3.3.6", "freeheap": 180000, "uptime": self.uptime(), "time": time.strftime("%Y-%m-%d, %H:%M:%S"), "brand": "WLED", "product": "FOSS", "mac": self.mac, "ip": self.ip}

    def handle(self, ask: Ask) -> Reply:
        s, p = self.s, ask.path
        if self.pin and (p.startswith("/json/cfg") or p == "/upload"):
            return reply({"error": 1}, 401)
        if ask.method == "GET":
            got = {"/": self.page, "/json/si": {"state": s["state"], "info": self.info()}, "/json/info": self.info(), "/json/state": s["state"], "/json/cfg": s["cfg"], "/presets.json": s["presets"],
                   "/json/eff": ["Solid", "Blink", "Breathe", "Wipe", "Rainbow", "Fire 2012", "RSVD", "Twinklefox"]}.get(p)
            if p == "/win":
                s["state"]["on"] = "T=1" in ask.target()
                return reply("<xml/>")
            return reply(got) if got is not None else reply("Not Found", 404)
        if p == "/json/state":
            b = json.loads(ask.body)
            if b.get("rb"):
                self.restart()
                return reply({"success": True})
            if "power" in self.lies:
                return reply({"success": True})
            if "ps" in b and str(b["ps"]) in s["presets"]:
                s["state"].update(ps=b["ps"], on=True, bri=s["presets"][str(b["ps"])].get("bri", 128))
            for k in ("on", "bri"):
                if k in b:
                    s["state"][k] = b[k]
            for seg in b.get("seg", []):
                own = s["state"]["seg"][seg.get("id", 0)]
                own.update({k: v for k, v in seg.items() if k == "fx"})
                if "col" in seg:
                    own["col"][0] = seg["col"][0]
            return reply({"success": True})
        if p == "/json/cfg":
            b = json.loads(ask.body)
            for part, name in (("def", "power_on"), ("id", "name")):
                if part in b and name in self.lies:
                    return reply({"success": True})
            merge(s["cfg"], b)
            s["cfg"]["if"]["mqtt"].pop("psk", None)
            ip = s["cfg"]["nw"]["ins"][0]["ip"]
            s["next_ip"] = ".".join(map(str, ip)) if any(ip) else ""
            return reply({"success": True})
        if p == "/upload":
            s["uploaded"] = len(ask.body)
            return reply("File Uploaded!")
        if p == "/update":
            if self.release.encode() not in ask.body and b"WLED" not in ask.body:
                return reply("<h2>Update failed!</h2>Firmware compatibility mismatch", 500)
            self.version = "16.0.1"
            self.restart(8)
            return reply("Update successful!")
        return reply("Not Found", 404)

    def restart(self, seconds: float = 4.0) -> None:
        super().restart(seconds)
        if self.s.get("next_ip"):
            self.ip = self.s["next_ip"]


class Kasa(Fake):
    kind = "kasa"

    def setup(self, alias="Plug", model="HS110(US)", on=True, watts=None, outlets=(), new=False, bulb=False, **more) -> None:
        self.model, self.watts, self.new = model, watts, new
        self.s = {"alias": alias, "relay": int(on), "kids": [{"id": f"80{i:02d}", "alias": a, "state": int(n % 2 == 0)} for n, (i, a) in enumerate(enumerate(outlets))], "bulb": {"on_off": 1, "brightness": 60, "color_temp": 2700} if bulb else None}

    def info(self) -> dict:
        s = self.s
        out = {"sw_ver": "1.5.4 Build 180815 Rel.121440", "hw_ver": "2.0", "model": self.model, "deviceId": "8006" + self.mac, "alias": s["alias"], "rssi": self.rssi(), "mac": ":".join(self.mac[i:i + 2] for i in range(0, 12, 2)).upper(), "feature": "TIM:ENE" if self.watts is not None else "TIM", "err_code": 0}
        if s["kids"]:
            out["children"] = s["kids"]
        elif s["bulb"]:
            out.update(light_state=s["bulb"], is_variable_color_temp=1)
        else:
            out["relay_state"] = s["relay"]
        return out

    def handle(self, ask: Ask) -> Reply:
        d, s = json.loads(ask.data), self.s
        sys = d.get("system", {})
        if "get_sysinfo" in sys:
            return reply({"system": {"get_sysinfo": self.info()}})
        if "emeter" in d:
            w = wave(self.seed, self.watts, self.watts * 0.03) if s["relay"] else 0
            return reply({"emeter": {"get_realtime": {"current_ma": round(w * 8.3), "voltage_mv": 121300, "power_mw": round(w * 1000), "total_wh": 8123, "err_code": 0}}})
        if "set_relay_state" in sys:
            on = sys["set_relay_state"]["state"]
            for k in s["kids"]:
                if k["id"] in d.get("context", {}).get("child_ids", []):
                    k["state"] = on
            if not s["kids"]:
                s["relay"] = on
            return reply({"system": {"set_relay_state": {"err_code": 0}}})
        if "set_dev_alias" in sys:
            if "name" in self.refuse:
                return reply({"system": {"set_dev_alias": {"err_code": -3, "err_msg": "invalid argument"}}})
            s["alias"] = sys["set_dev_alias"]["alias"]
            return reply({"system": {"set_dev_alias": {"err_code": 0}}})
        if "reboot" in sys:
            self.restart()
            return reply({"system": {"reboot": {"err_code": 0}}})
        light = d.get("smartlife.iot.smartbulb.lightingservice", {}).get("transition_light_state")
        if light and s["bulb"]:
            s["bulb"].update({k: v for k, v in light.items() if k != "ignore_default"})
            return reply({"smartlife.iot.smartbulb.lightingservice": {"transition_light_state": {"err_code": 0}}})
        return reply({"system": {"err_code": -1, "err_msg": "module not support"}})


class Govee(Fake):
    kind = "govee"

    def setup(self, sku="H6159", on=True, **more) -> None:
        self.sku = sku
        self.s = {"onOff": int(on), "brightness": 80, "color": {"r": 120, "g": 60, "b": 255}, "colorTemInKelvin": 0}

    def handle(self, ask: Ask) -> Reply:
        m = json.loads(ask.data)["msg"]
        cmd, d = m["cmd"], m["data"]
        if cmd == "devStatus":
            return reply({"msg": {"cmd": "devStatus", "data": self.s}})
        if cmd == "turn":
            self.s["onOff"] = d["value"]
        elif cmd == "brightness":
            self.s["brightness"] = d["value"]
        elif cmd == "colorwc":
            self.s.update(color=d["color"], colorTemInKelvin=d["colorTemInKelvin"])
        return reply({})


class World:
    """The same calls as wire.Wire, answered by fakes."""

    def __init__(self, devices: list[Fake], pace: float = 1.0) -> None:
        self.devices, self.pace = devices, pace
        self.changed: list[tuple[str, str]] = []            # every request that changed a device: (its address, the request)
        self.asked: list[tuple[str, str]] = []
        self.subnet, self.others = "192.0.2.0/24", 14
        for d in devices:
            d.pace = pace

    def network(self) -> dict:
        return {"iface": "eth0", "ip": "192.0.2.5", "subnet": self.subnet, "router": "192.0.2.1"}

    def macs(self) -> dict[str, str]:
        return {d.ip: d.mac for d in self.devices if self._there(d)}

    @staticmethod
    def _there(d: Fake) -> bool:
        return not d.off and time.time() >= d.down_until

    def _at(self, ip: str) -> Fake:
        d = next((d for d in self.devices if d.ip == ip and self._there(d)), None)
        if not d:
            raise NoAnswer("It does not answer.")
        return d

    def _sign(self, d: Fake, ask: Ask, auth) -> None:
        if not d.password or d.open_to_all(ask):
            return
        given = "" if not auth else hashlib.sha256(f"admin:{d.ident()}:{auth[1]}".encode()).hexdigest() if d.password.startswith("sha256:") else auth[1]
        if given != d.password.removeprefix("sha256:"):
            # As the real one: its command page still says what it is.
            raise NeedsPassword(bool(auth), d.server if ask.path == "/cm" else "")

    async def carry(self, at: At, ask: Ask, auth=None, told=None) -> Reply:
        await asyncio.sleep(0.03 * self.pace)
        d = self._at(at.ip)
        if d.tls_only and not at.tls:           # a Shelly with firmware 2 sends plain requests on to its encrypted port
            raise Moved(443)
        self.asked.append((at.ip, f"{ask.method} {ask.target()}" if not ask.data else ask.data))
        del self.asked[:-5000]
        before = json.dumps([d.s, d.up_since, getattr(d, "version", ""), d.password, d.ip], sort_keys=True, default=str)
        try:
            if ask.kind == "espota" and isinstance(d, Esphome):
                await self._send(ask, told)
                return d.flash(ask, auth)
            if d.kind in ("kasa", "govee") or isinstance(d, Esphome) and not d.web:
                if ask.kind != d.kind or d.kind == "kasa" and d.new or d.kind == "esphome":
                    raise Closed("Its address answers, but not to this kind of request.")
            elif ask.kind in ("kasa", "govee", "espota"):
                raise Closed("Its address answers, but not to this kind of request.")
            self._sign(d, ask, auth)
            await self._send(ask, told)
            return d.handle(ask)
        finally:
            if json.dumps([d.s, d.up_since, getattr(d, "version", ""), d.password, d.ip], sort_keys=True, default=str) != before:
                self.changed.append((at.ip, f"{ask.method} {ask.target()}" if not ask.data else ask.data))

    async def _send(self, ask: Ask, told) -> None:
        if told and ask.body:
            for i in range(1, 11):
                told(len(ask.body) * i // 10, len(ask.body))
                await asyncio.sleep(0.25 * self.pace)

    async def listen(self, at: At, ask: Ask, auth=None):
        d = self._at(at.ip)
        self._sign(d, ask, auth)
        if isinstance(d, Esphome):
            if not d.web:
                raise Closed("Its address answers, but not to this kind of request.")
            for item in d.events():
                yield item
            n = 0
            while self._there(d):
                await asyncio.sleep(1.0 * self.pace + 0.02)
                n += 1
                for e in list(d.s["entities"].values()):
                    if e["id"] in d.moves or n % 3 == 0:
                        yield "state", json.dumps(d.now(e))
                e = random.choice(list(d.s["entities"].values()) or [{"id": "sensor/None"}])
                yield "log", f"\x1b[0;36m[D][sensor:094]: '{e['id'].split('/', 1)[1]}': Sending state\x1b[0m" if n % 5 else "\x1b[0;33m[W][component:237]: Component web_server took a long time for an operation (62 ms).\x1b[0m"
                if n % 10 == 0:
                    yield "ping", json.dumps({"uptime": d.uptime()})
            raise NoAnswer("The connection to it was lost.")
        if isinstance(d, Shelly2):
            if not d.s["config"]["sys"]["debug"]["websocket"]["enable"]:
                raise Closed("It does not offer this.")
            n = 0
            while self._there(d):
                n += 1
                yield "text", json.dumps({"ts": time.time(), "level": 1 if n % 7 == 0 else 2, "data": "shelly_wifi.cpp:412 Weak signal, scanning\n" if n % 7 == 0 else f"shelly_notification:16{n % 9} Status change of switch:0: {{\"id\":0,\"apower\":{n % 40}}}\n"})
                await asyncio.sleep(0.8 * self.pace + 0.02)
            raise NoAnswer("The connection to it was lost.")
        raise Closed("It does not offer this.")

    async def announced(self, seconds: float = 0) -> dict[str, dict]:
        await asyncio.sleep(1.5 * self.pace)
        return {d.ip: d.says() for d in self.devices if self._there(d) and d.says()}

    async def shouted(self, seconds: float = 0) -> list[tuple[str, str, dict]]:
        out = []
        for d in self.devices:
            if self._there(d) and isinstance(d, Kasa):
                out.append(("kasa-new", d.ip, {"result": {"device_model": d.model, "ip": d.ip, "mac": "-".join(d.mac[i:i + 2] for i in range(0, 12, 2)).upper()}, "error_code": 0}) if d.new else ("kasa", d.ip, {"system": {"get_sysinfo": d.info()}}))
            elif self._there(d) and isinstance(d, Govee):
                out.append(("govee", d.ip, {"msg": {"cmd": "scan", "data": {"ip": d.ip, "device": "1F:80:C5:32:32:36:72:4E", "sku": d.sku, "wifiVersionSoft": "1.02.03"}}}))
        return out

    async def open_ports(self, targets: list[str], ports=(80, 6053), told=None, wait: float = 1.0) -> dict[str, list[int]]:
        out = {}
        for i in range(0, len(targets), 32):
            await asyncio.sleep(0.2 * self.pace)
            for ip in targets[i:i + 32]:
                d = next((d for d in self.devices if d.ip == ip and self._there(d)), None)
                if d and d.kind not in ("kasa", "govee"):
                    out[ip] = [6053] if isinstance(d, Esphome) and not d.web else [80, 6053] if isinstance(d, Esphome) else [80]
            if told:
                told(min(i + 32, len(targets)), len(targets))
        return out


def entity(ident: str, state, value=None, uom: str = "", **more) -> dict:
    return {"id": ident, "name": ident.split("/", 1)[1], "state": state if isinstance(state, str) else str(state), "value": value if value is not None else state, **({"uom": uom} if uom else {}), **more}


def house(pace: float = 1.0) -> World:
    """The house of /panel?demo=1. Every name, address and number in it is made up."""
    at = iter(range(20, 250))
    ip = lambda: f"192.0.2.{next(at)}"    # noqa: E731
    mac = lambda n: f"0200000000{n:02x}"    # noqa: E731
    greenhouse = [entity("sensor/Air Temperature", "24.1 \u00b0C", 24.1, "\u00b0C"), entity("sensor/Soil Moisture", "38 %", 38.0, "%"), entity("sensor/Wi-Fi Signal", "-61 dBm", -61, "dBm", entity_category=2), entity("switch/Pump", "OFF", False),
                  entity("light/Grow Light", "ON", None, brightness=200, color={"r": 255, "g": 90, "b": 200}, color_temp=300), entity("number/Pump Seconds", "30", "30", "s", min_value="5", max_value="120", step="5", entity_category=1),
                  entity("select/Watering", "Morning", "Morning", option=["Off", "Morning", "Evening"], entity_category=1), entity("button/Restart", "", "", entity_category=2), entity("button/Factory Reset", "", "", entity_category=2),
                  entity("binary_sensor/Tank Empty", "OFF", False), entity("text_sensor/Reset Reason", "Brown Out", "Brown Out", entity_category=2)]
    garage = [entity("cover/Garage Door", "CLOSED", 0.0, position=0.0, current_operation="IDLE"), entity("binary_sensor/Obstruction", "OFF", False), entity("sensor/Openings", "4183", 4183), entity("sensor/Wi-Fi Signal", "-72 dBm", -72, "dBm", entity_category=2),
              entity("button/Restart", "", "", entity_category=2), entity("update/Firmware", "UPDATE AVAILABLE", "3.4.1", current_version="3.3.0")]
    devices: list[Fake] = [
        Shelly2(ip(), mac(1), app="PlusPlugUS", name="Coffee Machine", watts=2.1, newer="1.7.6"),
        Shelly2(ip(), mac(2), app="Plus1PM", model="SNSW-001P16EU", name="Porch Light", watts=14.0, signal=-83, parts=("input:0", "switch:0"), loose=True),
        Shelly2(ip(), mac(3), app="Plus2PM", model="SNSW-102P16EU", name="Kitchen Blind", parts=("input:0", "input:1", "cover:0"), version="1.7.6", cloud=False),
        Shelly2(ip(), mac(4), app="Pro3EM", model="SPEM-003CEBEU", name="House Meter", parts=("em:0",), version="1.7.6", cloud=False),
        Shelly2(ip(), mac(5), app="PlusRGBWPM", model="SNDC-0D4P10WW", name="Shelf Lights", parts=("rgbw:0",), watts=8.4, version="1.7.6", cloud=False, password=""),
        Shelly2(ip(), mac(6), app="PlusPlugS", name="Office Lamp", watts=6.0, password="lamp-office", version="1.7.6"),
        Shelly1(ip(), mac(7), type="SHPLG-S", name="Space Heater", watts=1240.0),
        Shelly1(ip(), mac(8), type="SHSW-25", name="Bedroom Shutter", mode="roller", outputs=2, version="1.14.0"),
        Shelly1(ip(), mac(9), type="SHDM-2", name="Dining Light", outputs=0, lights=1, watts=31.0, version="1.11.8", newer="1.14.0"),
        Esphome(ip(), mac(10), host="greenhouse", title="Greenhouse", platform="ESP32", entities=greenhouse, moves={"sensor/Air Temperature": (24, 1.5), "sensor/Soil Moisture": (38, 2)}, up=1500),
        Esphome(ip(), mac(11), host="garage-door", title="Garage Door", platform="ESP32", board="esp32-c3-devkitm-1", entities=garage, signal=-72, project="ratgdo.esphome"),
        Esphome(ip(), mac(12), host="hall-motion", title="Hall Motion", platform="ESP8266", board="esp01_1m", web=False),
        Esphome(ip(), mac(13), host="bath-fan", title="Bath Fan", platform="ESP8266", board="esp01_1m", web=False, version="2026.12.1", ota="demo"),
        Tasmota(ip(), mac(14), name="Fridge", watts=92.0, signal=-66),
        Tasmota(ip(), mac(15), name="Reading Lamp", version="16.1.0", light={"dimmer": 60, "color2": [255, 170, 90], "ct": 320}, hardware="ESP8266EX"),
        Tasmota(ip(), mac(16), name="Aquarium", power=("ON", "OFF"), sensors={"DS18B20": {"Temperature": 25.3}, "TempUnit": "C"}, version="16.1.0", hardware="ESP32-D0WD-V3"),
        Wled(ip(), mac(17), name="Desk Strip"),
        Wled(ip(), mac(18), name="Bookcase", version="16.0.1", arch="ESP32-S3", release="ESP32-S3_8MB_qspi", on=False, count=300),
        Kasa(ip(), mac(19), alias="Box Fan", watts=38.0),
        Kasa(ip(), mac(20), alias="Media Shelf", model="HS300(US)", outlets=("TV", "Receiver", "Game Console")),
        Kasa(ip(), mac(21), model="KP125M(US)", new=True),
        Govee(ip(), mac(22), sku="H6159"),
        Shelly2(ip(), mac(23), app="PlugUSG4", model="S4PL-00116US", gen=4, watts=0.0, up=240, ap=True, version="1.7.1", newer="1.7.6"),
        Tasmota(ip(), mac(24), name="Workbench Outlet", watts=0.0, off=True),
    ]
    return World(devices, pace)


def street(n: int) -> World:
    """A great many plugs, to see what a long list does."""
    out: list[Fake] = []
    for i in range(n):
        ip, mac = f"198.18.{i // 250}.{i % 250 + 1}", f"0211{i:08x}"
        out.append(Shelly2(ip, mac, name=f"Outlet {i + 1:03d}", watts=float(i % 60), signal=-50 - i % 40) if i % 3 else Tasmota(ip, mac, name=f"Lamp {i + 1:03d}", watts=float(i % 20)) if i % 2 else Wled(ip, mac, name=f"Strip {i + 1:03d}"))
    w = World(out, 0.0)
    w.subnet = "198.18.0.0/22"
    return w


def topics(book) -> None:
    """Fills an MQTT book as a broker of this house would."""
    for i, (topic, value) in enumerate(_talk()):
        book.heard(topic, value.encode() if isinstance(value, str) else json.dumps(value).encode(), "/config" in topic or i % 3 == 0)


def _talk() -> list[tuple[str, object]]:
    n = time.time()
    dev = {"identifiers": ["greenhouse"], "name": "Greenhouse", "manufacturer": "Example"}
    return [("tele/fridge/STATE", {"Uptime": "3T04:11:20", "POWER": "ON", "Wifi": {"RSSI": 68, "Signal": -66}}), ("tele/fridge/SENSOR", {"ENERGY": {"Power": round(wave(0.2, 92, 8, 20)), "Voltage": 121, "Total": 341.77}}), ("tele/fridge/LWT", "Online"), ("stat/fridge/POWER", "ON"),
            ("greenhouse/air/temperature", f"{wave(0.4, 24, 1.5, 30):.1f}"), ("greenhouse/soil/moisture", f"{wave(0.7, 38, 3, 45):.0f}"), ("greenhouse/status", "online"), ("greenhouse/pump/state", "OFF"),
            ("shellyplus1pm-020000000002/status/switch:0", {"id": 0, "output": True, "apower": round(wave(0.1, 14, 1, 15), 1), "voltage": 121.4}), ("shellyplus1pm-020000000002/online", "true"), ("wled/000011/g", "128"), ("wled/000011/status", "online"),
            ("homeassistant/sensor/greenhouse/air/config", {"name": "Air temperature", "stat_t": "greenhouse/air/temperature", "uniq_id": "greenhouse_air", "dev": dev, "avty_t": "greenhouse/status", "unit_of_meas": "\u00b0C"}),
            ("homeassistant/switch/greenhouse/pump/config", {"name": "Pump", "state_topic": "greenhouse/pump/state", "unique_id": "greenhouse_pump", "device": dev}),
            ("homeassistant/sensor/old_meter/config", {"name": "Meter", "state_topic": "meter/power", "unique_id": "meter_power", "object_id": "meter"}), ("homeassistant/sensor/broken/config", "{'name': 'Broken'}"),
            ("homeassistant/status", "online"), ("ddt/demo/clock", f"{n:.0f}")]
