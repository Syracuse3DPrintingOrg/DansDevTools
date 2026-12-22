"""1-Wire through the kernel's w1 driver: which devices are on the wire, and their temperatures over time."""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import deque
from pathlib import Path

FAMILIES = {
    "28": ("DS18B20", "Temperature sensor"), "10": ("DS18S20", "Temperature sensor"), "22": ("DS1822", "Temperature sensor"),
    "3b": ("DS1825 or MAX31850", "Temperature sensor"), "42": ("DS28EA00", "Temperature sensor"),
    "01": ("DS1990A or DS2401", "Serial number (an iButton key)"), "05": ("DS2405", "One switch"), "12": ("DS2406", "Two switches"),
    "14": ("DS2430A", "Memory"), "1d": ("DS2423", "Counter"), "1f": ("DS2409", "Coupler"), "20": ("DS2450", "Four voltages"),
    "23": ("DS2433", "Memory"), "24": ("DS2415", "Clock"), "26": ("DS2438", "Battery monitor"), "29": ("DS2408", "Eight switches"),
    "2d": ("DS2431", "Memory"), "30": ("DS2760", "Battery monitor"), "3a": ("DS2413", "Two switches"), "43": ("DS28EC20", "Memory"),
    "ff": ("DS2408-style LCD", "Display")}
WARM = ("10", "22", "28", "3b", "42")
DEVICE = re.compile(r"^([0-9a-f]{2})-[0-9a-f]{12}$")
OFF = {"title": "1-Wire is off on this device",
       "text": "GPIO 4 is an ordinary pin until 1-Wire is switched on in the device's start-up settings. It takes one line and a "
               "restart.", "steps": [["/boot/firmware/config.txt", "dtoverlay=w1-gpio"]]}


class OneWire:
    FAST, SLOW, WATCHED = 5.0, 60.0, 15.0

    def __init__(self, state_dir: Path, root: str = "/sys/bus/w1/devices") -> None:
        self.root, self.path = Path(root), state_dir / "names.json"
        self.lock = threading.Lock()
        self.history: dict[str, deque] = {}
        self.last: dict[str, dict] = {}
        self.watched, self.stop, self.thread = 0.0, threading.Event(), None
        try:
            names = json.loads(self.path.read_text())
            self.names = {k: str(v)[:40] for k, v in names.items() if DEVICE.match(k)}
        except (OSError, ValueError, AttributeError):
            self.names = {}

    def masters(self) -> list[str]:
        return sorted(p.name for p in self.root.glob("w1_bus_master*")) if self.root.exists() else []

    def ids(self) -> tuple[list[str], bool]:
        """The devices, and whether the wire is only making noise: with no pull-up the kernel finds things like 00-8000..."""
        found = sorted(p.name for p in self.root.iterdir() if DEVICE.match(p.name)) if self.root.exists() else []
        real = [f for f in found if not f.startswith("00-")]
        return real, bool(found) and not real

    def read(self, ident: str) -> tuple[float | None, str]:
        """Degrees, or None and why not. Takes most of a second: the sensor measures while this waits."""
        try:
            text = (self.root / ident / "w1_slave").read_text()
        except OSError:
            return None, "Not answering. Check its wires."
        m = re.search(r"t=(-?\d+)", text)
        if "YES" not in text or not m:
            return None, "The answer came with a wrong check byte. The wire may be too long, or the pull-up too weak."
        value = int(m[1]) / 1000
        if value == 85.0:
            return None, "It reads 85 \u00b0C, which is what it says before it has measured. Check its power wire."
        if value == -127.0 or not -56 <= value <= 126:
            return None, "The figure is outside what the sensor can measure. Check its wires."
        return value, ""

    def start(self) -> None:
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        due = 0.0
        while not self.stop.wait(0.5):
            now = time.monotonic()
            gap = self.FAST if now - self.watched < self.WATCHED else self.SLOW
            due = min(due, now + gap)
            if now >= due:
                self.look()
                due = time.monotonic() + gap

    def look(self) -> None:
        for ident in self.ids()[0]:
            if ident[:2] not in WARM or self.stop.is_set():
                continue
            value, why = self.read(ident)
            with self.lock:
                before = self.last.get(ident, {})
                self.last[ident] = {"value": value, "why": why, "t": time.time(), "good": before.get("good") or value is not None}
                if value is not None:
                    self.history.setdefault(ident, deque(maxlen=20000)).append((round(time.time(), 1), value))

    def state(self) -> dict:
        self.watched = time.monotonic()
        masters = self.masters()
        if not masters:
            return {"off": OFF, "devices": [], "noise": False}
        found, noise = self.ids()
        with self.lock:
            # One that answered before and is gone now stays, greyed, so a loose wire does not look like a removed sensor.
            gone = [i for i, l in self.last.items() if i not in found and l["good"] and time.time() - l["t"] < 3600]
            devices = []
            for ident in found + gone:
                family = ident[:2]
                name, what = FAMILIES.get(family, (f"Family {family}", "Not known to this tool"))
                last = self.last.get(ident)
                devices.append({"id": ident, "name": self.names.get(ident, ""), "part": name, "what": what, "warm": family in WARM,
                                "value": last["value"] if last and ident in found else None, "t": last["t"] if last else None,
                                "why": "Gone from the wire." if ident in gone else last["why"] if last else ""})
        return {"off": None, "devices": devices, "noise": noise}

    def points(self, ident: str, since: float) -> list:
        with self.lock:
            return [p for p in self.history.get(ident, ()) if p[0] > since]

    def name(self, ident: str, name: str) -> None:
        with self.lock:
            if name:
                self.names[ident] = name
            else:
                self.names.pop(ident, None)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.names))
            os.replace(tmp, self.path)

    def close(self) -> None:
        self.stop.set()
