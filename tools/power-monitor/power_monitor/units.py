"""Readings and their units.

Every value a channel reports is a key (voltage, pv-power, l1_current), a
number and a unit. Units are brought to one form before they are logged, so
a chart of watts from a plug and from a meter share a scale: W, V, A, Wh, Hz,
C, %.
"""

from __future__ import annotations

import math
import re

MEASURES = ("voltage", "current", "power", "apparent-power", "reactive-power", "energy", "frequency",
            "power-factor", "temperature", "soc", "resistance", "capacitance", "state", "setpoint", "other")
KEY = re.compile(r"^[a-z0-9][a-z0-9_-]{0,60}$")

# unit as written by a device -> (factor, unit kept)
UNITS = {
    "w": (1, "W"), "kw": (1000, "W"), "mw": (0.001, "W"),
    "wh": (1, "Wh"), "kwh": (1000, "Wh"), "mwh": (1_000_000, "Wh"),
    "v": (1, "V"), "mv": (0.001, "V"), "kv": (1000, "V"),
    "a": (1, "A"), "ma": (0.001, "A"),
    "hz": (1, "Hz"), "c": (1, "C"), "°c": (1, "C"), "degc": (1, "C"),
    "%": (1, "%"), "va": (1, "VA"), "kva": (1000, "VA"), "var": (1, "var"), "kvar": (1000, "var"),
}


def normalize(value: float, unit: str) -> tuple[float, str]:
    """(value, unit) in the units the log keeps. Unknown units pass through."""
    factor, kept = UNITS.get((unit or "").strip().lower(), (1, unit or ""))
    return value * factor, kept


def measure_of(key: str) -> str:
    """What a key measures: the measure it is, or ends in (pv-voltage is a voltage)."""
    plain = key.replace("_", "-")
    for m in sorted(MEASURES, key=len, reverse=True):
        if plain == m or plain.endswith("-" + m):
            return m
    if plain in ("soc", "state-of-charge"):
        return "soc"
    if plain.endswith("-pf") or plain == "pf":
        return "power-factor"
    return "other"


class Reading:
    """What one poll of a channel found."""

    def __init__(self) -> None:
        self.values: dict[str, dict] = {}
        self.faults: list[str] = []
        self.info: dict[str, str] = {}

    def add(self, key: str, value, unit: str = "", measure: str = "", text: str = "", keep: bool = True) -> None:
        """keep: False for one that is shown and not logged."""
        if not KEY.match(key):
            raise ValueError(f"{key!r} is not a reading name")
        if isinstance(value, bool):
            value = int(value)
        if value is not None:
            try:
                value = float(value)
            except (TypeError, ValueError):
                value = None
        if value is not None and not math.isfinite(value):
            value = None
        if value is not None:
            value, unit = normalize(value, unit)
        self.values[key] = {"value": value, "unit": unit, "measure": measure or measure_of(key), "text": text[:120]}
        if not keep:
            self.values[key]["keep"] = False

    def fault(self, text: str) -> None:
        text = str(text)[:200]
        if text and text not in self.faults:
            self.faults.append(text)

    def public(self) -> dict:
        return {"values": self.values, "faults": self.faults, "info": self.info}
