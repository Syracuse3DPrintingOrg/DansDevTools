"""What every kind of device is turned into, so that one screen can show them all.

A driver has two halves. look() reads a device and returns a view (the dict view() starts). act(), put() and the
rest only build requests, as lists of Ask; the caller sends them through the door and then looks again, because a
device that says yes has not always done it.
"""

from __future__ import annotations

import hashlib
import math
import re

from ..asks import Ask
from ..wire import Reply, Trouble

# What a recipe can set, in the order it is done. The address is last: after it the device is somewhere else.
SETTINGS = ("name", "power_on", "tz", "mqtt", "cloud", "password", "address")
LABELS = {"name": "Name", "power_on": "After a Power Cut", "tz": "Time Zone", "mqtt": "MQTT Server", "cloud": "Maker's Cloud", "password": "Password", "address": "Address"}
POWER_ON = {"off": "Stays off", "on": "Turns on", "last": "Goes back to how it was", "switch": "Follows its wall switch"}


class Refused(Trouble):
    """The device was asked and said no."""


class Cannot(Trouble):
    """This kind of device has no such thing, or not with this value."""


def view(**more) -> dict:
    """An empty view: None is "it does not say"."""
    return {"model": "", "name": "", "host": "", "mac": "", "firmware": "", "newer": "", "signal": None, "ssid": "", "uptime": None, "boots": None,
            "why": "", "password": None, "cloud": None, "mqtt": None, "address": None, "heat": None, "clock": None, "faults": [], "notes": [],
            "controls": [], "readings": [], "watts": None, "settings": {}, "offers": [], "log": "", "update": {"online": False, "file": False, "how": ""},
            "backup": False, "restore": "", "restart": False, "web": False, "restart_needed": False, **more}


def control(ident: str, kind: str, name: str, **more) -> dict:
    return {"id": ident, "type": kind, "name": str(name)[:80], **more}


def reading(name: str, value, unit: str = "", digits: int | None = None) -> dict:
    if isinstance(value, float):
        value = round(value, 1 if digits is None else digits)
    return {"name": str(name)[:60], "value": value, "unit": str(unit)[:12]}


def num(value) -> float | None:
    """A number out of a device's answer, or None: some send numbers as text, some send NaN."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        got = float(value)
    except (TypeError, ValueError):
        return None
    return got if math.isfinite(got) and abs(got) < 1e15 else None


def text(value, most: int = 120) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in value).split())[:most] if isinstance(value, str) else ""


def table(value) -> dict:
    return value if isinstance(value, dict) else {}


def rows(value, most: int = 64) -> list[dict]:
    return [v for v in value if isinstance(v, dict)][:most] if isinstance(value, list) else []


def said(reply: Reply, driver: Driver) -> dict:
    """The JSON of an answer, or Refused in words."""
    got = reply.json()
    if reply.status >= 400:
        driver.check(reply)
        raise Refused(driver.words(reply, got))
    if not isinstance(got, (dict, list)):
        raise Trouble("Its answer makes no sense to this tool.")
    return got if isinstance(got, dict) else {"list": got}


class Driver:
    kind = ""
    make = ""
    own = ""                                    # the maker's word for a sentence: "a Shelly"

    async def look(self, door, t, deep: bool) -> dict:
        """The device now. Not deep leaves out what seldom changes (its configuration), which t.view has already."""
        raise NotImplementedError

    def words(self, reply: Reply, got) -> str:
        """Why it refused, as far as it says."""
        return "The device refused: " + (text(re.sub(r"<[^>]*>", " ", reply.text()), 140) or f"it answered with code {reply.status}") + "."

    def check(self, reply: Reply) -> None:
        """Raises Refused when the answer to a change says no. Some say it inside a 200."""
        if reply.status >= 400:
            raise Refused(self.words(reply, reply.json()))

    def act(self, v: dict, c: dict, verb: str, value) -> list[Ask]:
        raise Cannot("This device cannot be controlled from here.")

    def put(self, v: dict, setting: str, value) -> list[Ask]:
        raise Cannot(f"{self.make} does not offer this here.")

    def matches(self, v: dict, setting: str, want) -> bool | None:
        """Whether a device just read has a setting as it was asked for. None when it cannot say."""
        now = v["settings"].get(setting)
        if setting == "password":
            return True if v["password"] else None if v["password"] is None else False
        if now is None:
            return None
        if setting == "mqtt":
            return now["on"] == want["on"] and (not want["on"] or now["server"] == f"{want['host']}:{want['port']}" and now["user"] == want.get("user", ""))
        if setting == "address":
            return now["mode"] == want["mode"] and (want["mode"] == "dhcp" or now["ip"] == want["ip"])
        return now == want

    def after(self, setting: str) -> bool:
        """Whether a setting takes a restart to work."""
        return False

    def restart(self, v: dict) -> Ask:
        raise Cannot("This device cannot be restarted from here.")

    def update(self, v: dict) -> Ask:
        """Fetch and install the newest firmware by itself."""
        raise Cannot("This device cannot fetch its own firmware.")

    def upload(self, v: dict, t, name: str, data: bytes) -> list[Ask]:
        """Install a firmware file."""
        raise Cannot("This device does not take a firmware file from here.")

    async def backup(self, door, t) -> dict:
        raise Cannot("This device does not hand out its configuration.")

    def restore(self, v: dict, saved: dict) -> tuple[list[Ask], list[str]]:
        """(the requests that put a backup back, what they leave out in words)."""
        raise Cannot("This device's configuration cannot be put back from here.")


def form(field: str, name: str, data: bytes) -> tuple[bytes, str]:
    """A file as a browser's form sends it: (body, content type)."""
    mark = "ddt" + hashlib.sha256(data).hexdigest()[:24]
    head = f'--{mark}\r\nContent-Disposition: form-data; name="{field}"; filename="{re.sub(r"[^A-Za-z0-9._/-]", "_", name)[:80]}"\r\nContent-Type: application/octet-stream\r\n\r\n'
    return head.encode() + data + f"\r\n--{mark}--\r\n".encode(), f"multipart/form-data; boundary={mark}"


def switch_verb(c: dict, verb: str) -> bool:
    if verb not in ("on", "off"):
        raise Cannot("That is not something this can do.")
    return verb == "on"


def whole(value, low: int, high: int) -> int:
    v = num(value)
    if v is None or not low <= v <= high:
        raise Cannot(f"Choose a number from {low} to {high}.")
    return round(v)


def colour(value) -> list[int]:
    if not isinstance(value, list) or len(value) != 3 or any(isinstance(x, bool) or not isinstance(x, int) or not 0 <= x <= 255 for x in value):
        raise Cannot("That is not a colour.")
    return value


def plain(value: str, bad: str = "") -> str:
    """A setting's text, without what would mean something else to the device."""
    if not isinstance(value, str) or not value or re.search(r"[\x00-\x1f\x7f]", value) or any(c in value for c in bad):
        raise Cannot("This has a character in it that the device would take for something else." if value else "This is empty.")
    return value
