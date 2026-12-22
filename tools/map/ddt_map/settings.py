"""What the person chose: the device's place, the antenna, units and starred satellites. One JSON file."""

from __future__ import annotations

import json
import logging
import math
import threading
import time
from pathlib import Path

from . import net

log = logging.getLogger("map")
UNITS = ("us", "metric")
SOURCES = ("person", "gps")


class SettingError(ValueError):
    """A sentence for the screen."""


def number(value, what: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise SettingError(f"{what} is a number from {low:g} to {high:g}.")
    return float(value)


def text(value, limit: int) -> str:
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


class Settings:
    def __init__(self, path: Path) -> None:
        self.path, self.lock = path, threading.Lock()
        self.place: dict | None = None
        self.units, self.near_m, self.watch, self.stars = "us", 5.0, True, [25544, 57166, 59051]
        try:
            kept = json.loads(path.read_text())
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            log.warning("the settings could not be read, starting afresh")
            return
        if isinstance(kept, dict):
            for part in ({"place": kept.get("place")}, {k: v for k, v in kept.items() if k in ("units", "near_m", "watch", "stars")}):
                try:
                    self._take(part)
                except SettingError:
                    continue

    def _take(self, d: dict) -> None:
        if "place" in d:
            p = d["place"]
            if p is None:
                self.place = None
            elif isinstance(p, dict):
                self.place = {"lat": round(number(p.get("lat"), "The latitude", -85, 85), 6), "lon": round(number(p.get("lon"), "The longitude", -180, 180), 6),
                              "name": text(p.get("name"), 60), "elev": None if p.get("elev") is None else round(number(p["elev"], "The height above the sea", -500, 9000), 1),
                              "source": p.get("source") if p.get("source") in SOURCES else "person",
                              "country": text(p.get("country"), 2), "region": text(p.get("region"), 3), "changed": int(number(p.get("changed", time.time()), "The time", 0, 1e11))}
            else:
                raise SettingError("The place needs a latitude and a longitude.")
        if "units" in d:
            if d["units"] not in UNITS:
                raise SettingError("Pick miles or kilometres.")
            self.units = d["units"]
        if "near_m" in d:
            self.near_m = round(number(d["near_m"], "The height of your antenna", 1, 300), 1)
        if "watch" in d:
            if not isinstance(d["watch"], bool):
                raise SettingError("Warnings are on or off.")
            self.watch = d["watch"]
        if "stars" in d:
            if not isinstance(d["stars"], list) or len(d["stars"]) > 40 or any(isinstance(s, bool) or not isinstance(s, int) for s in d["stars"]):
                raise SettingError("The starred satellites are a list of their numbers.")
            self.stars = sorted(set(d["stars"]))

    def change(self, d: dict) -> None:
        with self.lock:
            self._take(d)
            body = {"place": self.place, "units": self.units, "near_m": self.near_m, "watch": self.watch, "stars": self.stars}
            net.write(self.path, json.dumps(body, indent=1).encode())

    def public(self) -> dict:
        return {"units": self.units, "near_m": self.near_m, "watch": self.watch, "stars": self.stars}
