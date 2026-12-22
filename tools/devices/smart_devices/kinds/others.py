"""TP-Link Kasa's older local protocol, and Govee's LAN API: found, read and switched, and not much more.

Newer Kasa and Tapo firmware speaks only after a sign-in with the owner's TP-Link account. Those are found and
named here and left at that. Govee answers only while LAN Control is on in its app.
"""

from __future__ import annotations

import json

from ..asks import Ask
from ..wire import Trouble
from .base import Cannot, Driver, Refused, colour, control, num, plain, reading, rows, switch_verb, table, text, view, whole


class Kasa(Driver):
    kind, make, own = "kasa", "TP-Link", "a TP-Link device"

    def _ask(self, body: dict, says: str = "", child: str = "") -> Ask:
        if child:
            body = {"context": {"child_ids": [child]}, **body}
        return Ask(self.kind, "", data=json.dumps(body, separators=(",", ":")), says=says, timeout=4.0)

    async def look(self, door, t, deep: bool) -> dict:
        if table(t.facts.get("kasa")).get("new"):
            k = t.facts["kasa"]
            return view(model=f"TP-Link {text(k.get('model'), 60)}".strip(), mac=t.key if len(t.key) == 12 else "", notes=[["", "It speaks only to its own app", "Its newer firmware wants the owner's TP-Link account before it says anything. Home Assistant can add it with that account.", ""]])
        s = table(table((await door.read(t, self._ask({"system": {"get_sysinfo": {}}}))).json()).get("system")).get("get_sysinfo")
        if not isinstance(s, dict):
            raise Trouble("Its answer makes no sense to this tool.")
        meter = {}
        if "ENE" in str(s.get("feature", "")) or s.get("light_state"):
            try:
                service = "smartlife.iot.common.emeter" if s.get("light_state") else "emeter"
                if service == "emeter" and not s.get("children"):
                    meter = table(table(table((await door.read(t, self._ask({"emeter": {"get_realtime": {}}}))).json()).get("emeter")).get("get_realtime"))
            except Trouble:
                pass
        return self.view(s, meter)

    def view(self, s: dict, meter: dict) -> dict:
        v = view(model=f"TP-Link {text(s.get('model'), 30)}", name=text(s.get("alias")), firmware=text(s.get("sw_ver"), 60).split(" Build")[0], mac=text(s.get("mac") or s.get("mic_mac"), 20).replace(":", "").lower(),
                 signal=num(s.get("rssi")), password=False, restart=True, raw={"id": s.get("deviceId")})
        lamp = table(s.get("light_state"))
        if s.get("children"):
            for i, c in enumerate(rows(s["children"])):
                v["controls"].append(control(f"child:{text(c.get('id'), 60)}", "switch", text(c.get("alias")) or f"Outlet {i + 1}", on=bool(c.get("state"))))
        elif lamp:
            seen = {**table(lamp.get("dft_on_state")), **lamp}
            can = ["level"] + (["kelvin"] if s.get("is_variable_color_temp") else [])
            v["controls"].append(control("lamp", "light", "Light", on=bool(lamp.get("on_off")), level=round(num(seen.get("brightness")) or 0), can=can, rgb=None, kelvin=num(seen.get("color_temp")) or None, kmin=2500, kmax=6500))
        elif "brightness" in s:
            v["controls"].append(control("dimmer", "light", "Light", on=bool(s.get("relay_state")), level=round(num(s.get("brightness")) or 0), can=["level"], rgb=None, kelvin=None, kmin=0, kmax=0))
        elif "relay_state" in s:
            v["controls"].append(control("relay", "switch", "Output", on=bool(s.get("relay_state"))))
        for key, name, unit, by, digits in (("power", "Power", "W", 1000, 1), ("voltage", "Voltage", "V", 1000, 0), ("current", "Current", "A", 1000, 2)):
            small = {"power": "power_mw", "voltage": "voltage_mv", "current": "current_ma"}[key]
            got = num(meter.get(small))
            got = got / by if got is not None else num(meter.get(key))
            if got is not None:
                v["readings"].append(reading(name, got, unit, digits))
                if key == "power":
                    v["watts"] = round(got, 1)
        total = num(meter.get("total_wh"))
        if total is not None or num(meter.get("total")) is not None:
            v["readings"].append(reading("Energy", total / 1000 if total is not None else num(meter["total"]), "kWh", 2))
        v["settings"], v["offers"] = {"name": v["name"]}, ["name"]
        return v

    def act(self, v, c, verb, value):
        if c["id"] == "lamp":
            state = {"level": lambda: {"on_off": 1, "brightness": whole(value, 1, 100)}, "kelvin": lambda: {"on_off": 1, "color_temp": whole(value, 2500, 6500)}}.get(verb, lambda: {"on_off": int(switch_verb(c, verb))})()
            return [self._ask({"smartlife.iot.smartbulb.lightingservice": {"transition_light_state": {"ignore_default": 1, **state}}}, f"light {verb}")]
        if c["id"] == "dimmer" and verb == "level":
            return [self._ask({"smartlife.iot.dimmer": {"set_brightness": {"brightness": whole(value, 1, 100)}}}, f"light to {value}%")]
        on = int(switch_verb(c, verb))
        return [self._ask({"system": {"set_relay_state": {"state": on}}}, f"{c['name']} {verb}", c["id"][6:] if c["id"].startswith("child:") else "")]

    def put(self, v, setting, value):
        if setting != "name":
            return super().put(v, setting, value)
        if len(plain(value)) > 31:
            raise Cannot("TP-Link takes a name of at most 31 characters.")
        return [self._ask({"system": {"set_dev_alias": {"alias": value}}}, f"name {value}")]

    def restart(self, v):
        return self._ask({"system": {"reboot": {"delay": 1}}}, "restart")

    def check(self, reply):
        for service in table(reply.json()).values():
            for answer in table(service).values():
                if table(answer).get("err_code"):
                    raise Refused(f"The device refused: {text(table(answer).get('err_msg'), 100) or 'it did not say why'}.")


MODELS = {"H6168": "TV Backlight", "H6159": "Light Strip", "H6199": "Immersion", "H61A0": "Neon Rope", "H7060": "Flood Lights", "H6072": "Floor Lamp", "H6076": "Floor Lamp", "H6046": "Light Bars"}


class Govee(Driver):
    kind, make, own = "govee", "Govee", "a Govee light"

    def _ask(self, cmd: str, data: dict, says: str = "") -> Ask:
        return Ask(self.kind, "", data=json.dumps({"msg": {"cmd": cmd, "data": data}}, separators=(",", ":")), says=says, timeout=4.0)

    async def look(self, door, t, deep: bool) -> dict:
        got = table(table(table((await door.read(t, self._ask("devStatus", {}))).json()).get("msg")).get("data"))
        return self.view(got, table(t.facts.get("govee")))

    def view(self, s: dict, who: dict) -> dict:
        sku, c = text(who.get("sku"), 12), table(s.get("color"))
        v = view(model=f"Govee {sku} {MODELS.get(sku, '')}".strip(), firmware=text(who.get("wifiVersionSoft"), 20), password=False)
        v["controls"].append(control("light", "light", "Light", on=bool(s.get("onOff")), level=round(num(s.get("brightness")) or 0), can=["level", "rgb", "kelvin"],
                                     rgb=[int(num(c.get(k)) or 0) for k in "rgb"], kelvin=num(s.get("colorTemInKelvin")) or None, kmin=2000, kmax=9000))
        v["notes"].append(["", "Only its light can be set from here", "Govee's local interface has no names, no settings and no updates. Those are in its app.", ""])
        return v

    def act(self, v, c, verb, value):
        if verb == "level":
            return [self._ask("brightness", {"value": whole(value, 1, 100)}, f"light to {value}%")]
        if verb == "rgb":
            return [self._ask("colorwc", {"color": dict(zip("rgb", colour(value))), "colorTemInKelvin": 0}, "light colour")]
        if verb == "kelvin":
            return [self._ask("colorwc", {"color": {"r": 0, "g": 0, "b": 0}, "colorTemInKelvin": whole(value, 2000, 9000)}, f"light to {value} K")]
        return [self._ask("turn", {"value": int(switch_verb(c, verb))}, f"light {verb}")]
