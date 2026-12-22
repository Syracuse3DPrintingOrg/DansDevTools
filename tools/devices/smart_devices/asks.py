"""What can be asked of a device, and which of it only reads.

Several of these devices change state on a plain GET (Shelly's /relay/0?turn=on, Tasmota's /cm?cmnd=Power,
Tasmota's /up, which arms an upload), so the method says nothing. reads() is a list of what is known to be
harmless; everything it does not know is a change, and only door.Door.change sends one of those.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from urllib.parse import quote, urlencode


@dataclass(frozen=True)
class Ask:
    kind: str                                   # the driver that made it, which decides what is a read
    path: str = "/"
    query: tuple[tuple[str, str], ...] = ()
    method: str = "GET"
    body: bytes | None = None
    mime: str = ""
    data: str = ""                              # the JSON of the two that do not speak HTTP, Kasa and Govee
    says: str = ""                              # a change in words, for the history
    timeout: float = 5.0
    limit: int = 256 * 1024

    def target(self) -> str:
        return self.path + ("?" + urlencode(self.query, quote_via=quote) if self.query else "")

    def params(self) -> dict[str, str]:
        return dict(self.query)


SHELLY1 = re.compile(r"/(?:shelly|status|settings|ota|debug/log1?|settings/actions|(?:settings/)?(?:relay|roller|light|color|white)/[0-9]|e?meter/[0-9])")
SHELLY2 = {"Shelly.GetDeviceInfo", "Shelly.GetStatus", "Shelly.GetConfig", "Shelly.ListMethods", "Script.List", "Script.GetCode", "Schedule.List", "Webhook.List"}
TASMOTA = {"Status 0", *(f"Status {n}" for n in range(1, 12)), "State", "PowerOnState", "DeviceName", "FriendlyName1", "Timezone", "TimeStd", "TimeDst",
           "MqttHost", "MqttPort", "MqttUser", "OtaUrl", "Template", "Module", "SetOption19", "SetOption73", "ButtonTopic", "WebLog",
           "IPAddress1", "IPAddress2", "IPAddress3", "IPAddress4"}
WLED = {"/", "/json", "/json/info", "/json/state", "/json/cfg", "/json/si", "/json/eff", "/presets.json"}
KASA = {("system", "get_sysinfo"), ("emeter", "get_realtime")}
NUMBER = re.compile(r"[0-9]{1,10}")


def reads(ask: Ask) -> bool:
    """Whether a request is known to change nothing. False for anything not known."""
    if ask.kind in ("kasa", "govee"):
        return _packet(ask)
    if ask.method != "GET" or ask.body is not None or ask.data:
        return False
    q = ask.params()
    if len(q) != len(ask.query):                # the same name twice: a device may read the other one
        return False
    if ask.kind == "web":
        return ask.path in ("/", "/shelly") and not q
    if ask.kind == "shelly1":
        return bool(SHELLY1.fullmatch(ask.path)) and not q
    if ask.kind == "shelly2":
        if ask.path == "/debug/log":
            return not q
        if ask.path == "/shelly":
            return not q
        return ask.path.startswith("/rpc/") and ask.path[5:] in SHELLY2 and set(q) <= {"id", "offset", "len"} and all(NUMBER.fullmatch(v) for v in q.values())
    if ask.kind == "esphome":
        return ask.path in ("/", "/events") and not q
    if ask.kind == "tasmota":
        if ask.path == "/cm":
            return set(q) == {"cmnd"} and q["cmnd"] in TASMOTA
        if ask.path == "/cs":
            return set(q) == {"c2"} and bool(NUMBER.fullmatch(q["c2"]))
        return ask.path in ("/", "/dl") and not q
    if ask.kind == "wled":
        return ask.path in WLED and not q
    return False


def _packet(ask: Ask) -> bool:
    try:
        d = json.loads(ask.data)
    except ValueError:
        return False
    if not isinstance(d, dict) or not d:
        return False
    if ask.kind == "govee":
        return set(d) == {"msg"} and isinstance(d["msg"], dict) and d["msg"].get("cmd") in ("scan", "devStatus")
    for service, calls in d.items():
        if service == "context":
            continue
        if not isinstance(calls, dict) or not calls or any((service, call) not in KASA or args for call, args in calls.items()):
            return False
    return True
