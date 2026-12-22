"""What is set on the device's screen and is not part of a channel: prices, totals, batteries, presets, timers.

Kept in panel.json beside channels.json, so the channel settings stay as the
web page writes them. Passwords and tokens are in vault.py.
"""

from __future__ import annotations

import json
import math
import re
import threading
from pathlib import Path

from .channels import ID, write_json

TOOL = "power-monitor"
NAME = re.compile(r"^[^\x00-\x1f<>]{1,40}$")
READING = re.compile(r"^[a-z0-9][a-z0-9_-]{0,60}$")
CURRENCY = re.compile(r"^[^\x00-\x1f<>&0-9]{1,4}$")

PRESETS = [{"volts": 3.3, "amps": 1.0}, {"volts": 5.0, "amps": 1.0}, {"volts": 12.0, "amps": 1.0}, {"volts": 24.0, "amps": 1.0}]
# Voltage at rest when full, and the voltage to stop at, per cell in series.
CHEMISTRIES = {"lead": {"title": "Lead acid", "cells": {"6 V": 3, "12 V": 6, "24 V": 12, "48 V": 24}, "full": 2.12, "empty": 1.75},
               "lifepo4": {"title": "LiFePO4", "cells": {"12.8 V": 4, "25.6 V": 8, "51.2 V": 16}, "full": 3.4, "empty": 2.8},
               "liion": {"title": "Li-ion", "cells": {"3.7 V": 1, "7.4 V": 2, "11.1 V": 3, "14.8 V": 4, "18.5 V": 5, "22.2 V": 6,
                                                       "36 V": 10, "48 V": 13}, "full": 4.2, "empty": 3.2},
               "nimh": {"title": "NiMH", "cells": {"4.8 V": 4, "7.2 V": 6, "9.6 V": 8, "12 V": 10}, "full": 1.35, "empty": 1.0}}


class SettingsError(ValueError):
    pass


def number(value, what: str, lo: float, hi: float, blank: bool = False) -> float | None:
    if value is None or value == "":
        if blank:
            return None
        raise SettingsError(f"{what} is needed.")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise SettingsError(f"{what} is a number.")
    if not lo <= value <= hi:
        raise SettingsError(f"{what} is from {lo:g} to {hi:g}.")
    return float(value)


def check_battery(data) -> dict:
    """A channel that is a battery: what it is, when it is empty, and when it was last full."""
    if not isinstance(data, dict):
        raise SettingsError("A battery is an object.")
    out = {}
    for key in ("volts", "amps"):
        got = data.get(key) or ""
        if got and (not isinstance(got, str) or not READING.match(got)):
            raise SettingsError("The battery's voltage and current are readings of the channel.")
        out[key] = got
    if not out["volts"]:
        raise SettingsError("Choose which reading is the battery's voltage.")
    out["empty"] = number(data.get("empty"), "The empty voltage", 0.1, 1000)
    out["capacity"] = number(data.get("capacity"), "The capacity", 0.01, 100_000, blank=True)
    out["reverse"] = data.get("reverse") is True      # this channel's current is positive while charging
    out["full_at"] = number(data.get("full_at"), "The time it was full", 0, 1e11, blank=True)
    return out


def check_presets(data) -> list[dict]:
    if not isinstance(data, list) or len(data) > 12:
        raise SettingsError("At most 12 presets.")
    out = []
    for item in data:
        if not isinstance(item, dict):
            raise SettingsError("A preset has volts and amps.")
        one = {"volts": number(item.get("volts"), "The voltage", 0, 1000), "amps": number(item.get("amps"), "The current limit", 0, 1000)}
        name = item.get("name")
        if name:
            if not isinstance(name, str) or not NAME.match(name):
                raise SettingsError("A preset's name is up to 40 characters, without < or >.")
            one["name"] = name.strip()
        out.append(one)
    return out


def check_timer(data) -> dict:
    if not isinstance(data, dict):
        raise SettingsError("A timer has a time.")
    out = {"until": number(data.get("until"), "The time", 0, 1e11, blank=True),
           "below": number(data.get("below"), "The current", 0.001, 1000, blank=True)}
    if out["until"] is None and out["below"] is None:
        raise SettingsError("A timer needs a time or a current.")
    return out


class Settings:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.Lock()
        self.price: float | None = None       # per kWh
        self.currency = "$"
        self.total: dict[str, bool] = {}      # channels a person has put in, or taken out of, the total
        self.battery: dict[str, dict] = {}
        self.presets: list[dict] = [dict(p) for p in PRESETS]
        self.timers: dict[str, dict] = {}
        try:
            raw = json.loads(path.read_text()[:500_000])
        except (OSError, ValueError):
            raw = {}
        if isinstance(raw, dict):
            for key in ("price", "currency", "total", "battery", "presets", "timers"):
                if key in raw:
                    try:
                        setattr(self, key, self._check(key, raw[key]))
                    except SettingsError:
                        pass                   # one bad entry keeps its default, and the rest still load

    @staticmethod
    def _check(key: str, value):
        if key == "price":
            return number(value, "The price", 0, 100_000, blank=True)
        if key == "currency":
            if not isinstance(value, str) or not CURRENCY.match(value.strip()):
                raise SettingsError("The currency is up to 4 characters, such as $ or EUR.")
            return value.strip()
        if key == "presets":
            return check_presets(value)
        if not isinstance(value, dict) or len(value) > 200 or any(not isinstance(k, str) or not ID.match(k) for k in value):
            raise SettingsError("That names no channel.")
        if key == "total":
            return {k: bool(v) for k, v in value.items()}
        return {k: (check_battery if key == "battery" else check_timer)(v) for k, v in value.items()}

    def change(self, **changes) -> None:
        """Set some of it, all checked before anything is kept."""
        checked = {k: self._check(k, v) for k, v in changes.items()}
        with self.lock:
            for k, v in checked.items():
                setattr(self, k, v)
            write_json(self.path, {"format": "power-monitor-panel/1", **self.public(), "timers": self.timers})

    def public(self) -> dict:
        return {"price": self.price, "currency": self.currency, "total": self.total, "battery": self.battery, "presets": self.presets}
