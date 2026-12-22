"""The scope's settings, their steps, and the check of whatever the page asks for. Nothing here needs numpy."""

from __future__ import annotations

import json
import logging
import math
import os
from pathlib import Path

log = logging.getLogger("scope")
ACROSS, DOWN = 10, 8                          # divisions
TDIVS = [m * 10.0 ** e for e in range(-7, 1) for m in (1, 2, 5)]          # 100 ns to 5 s
VDIVS = [m * 10.0 ** e for e in (-2, -1, 0) for m in (1, 2, 5)]           # 10 mV to 5 V at the socket, times the probe
PROBES = (1, 10, 100)
KINDS = ("rise", "fall", "either", "longer", "shorter")
HOWS = ("peak", "smooth", "average")
CHANNEL = {"on": True, "vdiv": 1.0, "pos": 0.0, "probe": 1, "coupling": "dc", "name": ""}
DEFAULTS = {
    "ch": [dict(CHANNEL), dict(CHANNEL, on=False)],
    "tdiv": 1e-3, "pos": 0.0,
    "trigger": {"source": 0, "kind": "rise", "level": 0.5, "width": 1e-3, "high": True, "mode": "auto"},
    "acquire": "peak", "averages": 16, "sampling": "auto",
    "warned": False,                          # whether the safety page was read
}


class ToolError(ValueError):
    """Something the person asked for cannot be done. Its text says why."""


def number(value, lo: float, hi: float, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ToolError(f"{what} has to be a number.")
    if not lo <= value <= hi:
        raise ToolError(f"{what} goes from {lo:g} to {hi:g}.")
    return float(value)


def choice(value, among, what: str = "That"):
    if isinstance(value, bool) != isinstance(among[0], bool) or value not in among:
        raise ToolError(f"{what} is not one of the choices.")
    return value


def name(value, default: str = "") -> str:
    text = "".join(ch for ch in str(value if value is not None else "") if ch.isprintable()).strip()[:60]
    return text or default


def step_of(value, steps: list[float], what: str) -> float:
    """The nearest step. A pinch asks for anything."""
    v = number(value, steps[0] / 2, steps[-1] * 2, what)
    return min(steps, key=lambda s: abs(math.log(s / v)))


def at_least(value: float, steps: list[float]) -> float:
    return next((s for s in steps if s >= value * 0.999), steps[-1])


def change(now: dict, asked: dict) -> dict:
    """The settings with what the page changed, every value checked."""
    if not isinstance(asked, dict) or not asked:
        raise ToolError("Nothing to change.")
    out = json.loads(json.dumps(now))
    for key, value in asked.items():
        if key == "ch":
            if not isinstance(value, dict):
                raise ToolError("Choose a channel.")
            for which, more in value.items():
                if which not in ("0", "1") or not isinstance(more, dict):
                    raise ToolError("Choose a channel.")
                _channel(out, int(which), more)
        elif key == "tdiv":
            out["tdiv"] = step_of(value, TDIVS, "Time/div")
        elif key == "pos":
            out["pos"] = number(value, -1000, 1000, "The position")
        elif key == "trigger":
            if not isinstance(value, dict):
                raise ToolError("Nothing to change.")
            _trigger(out, value)
        elif key == "acquire":
            out["acquire"] = choice(value, HOWS)
        elif key == "averages":
            out["averages"] = choice(value, (4, 16, 64, 256))
        elif key == "sampling":
            out["sampling"] = choice(value, ("auto", "whole", "fast"))
        elif key == "warned":
            out["warned"] = value is True
        else:
            raise ToolError("There is no such setting.")
    if not out["ch"][0]["on"] and not out["ch"][1]["on"]:
        raise ToolError("One channel has to stay on.")
    if not out["ch"][out["trigger"]["source"]]["on"]:
        out["trigger"]["source"] = 0 if out["ch"][0]["on"] else 1
    return out


def _channel(out: dict, i: int, asked: dict) -> None:
    ch = out["ch"][i]
    for key, value in asked.items():
        if key == "on":
            ch["on"] = value is True
        elif key == "probe":
            value = choice(value, PROBES, "The probe")
            # The picture stays as it was: the volts it stands for change.
            ch["vdiv"] = ch["vdiv"] / ch["probe"] * value
            if out["trigger"]["source"] == i:
                out["trigger"]["level"] = out["trigger"]["level"] / ch["probe"] * value
            ch["probe"] = value
        elif key == "vdiv":
            ch["vdiv"] = step_of(number(value, 1e-4, 1e4, "Volts/div") / ch["probe"], VDIVS, "Volts/div") * ch["probe"]
        elif key == "pos":
            ch["pos"] = number(value, -40, 40, "The position")
        elif key == "coupling":
            ch["coupling"] = choice(value, ("dc", "ac", "nodc"), "The coupling")
        elif key == "name":
            ch["name"] = name(value)[:20]
        else:
            raise ToolError("There is no such setting.")


def _trigger(out: dict, asked: dict) -> None:
    t = out["trigger"]
    for key, value in asked.items():
        if key == "source":
            t["source"] = choice(value, (0, 1), "The channel")
            out["ch"][t["source"]]["on"] = True
        elif key == "kind":
            t["kind"] = choice(value, KINDS)
        elif key == "mode":
            t["mode"] = choice(value, ("auto", "normal"))
        elif key == "level":
            t["level"] = number(value, -5000, 5000, "The level")
        elif key == "width":
            t["width"] = number(value, 40e-9, 10, "The width")
        elif key == "high":
            t["high"] = value is True
        else:
            raise ToolError("There is no such setting.")


def sound(data) -> dict:
    """Settings read back from a file, with whatever is wrong in them put right."""
    out = json.loads(json.dumps(DEFAULTS))
    if not isinstance(data, dict):
        return out
    for i, ch in enumerate(data.get("ch") or []):
        if i < 2 and isinstance(ch, dict):
            for key in ("probe", "on", "vdiv", "pos", "coupling", "name"):
                if key in ch:
                    try:
                        _channel(out, i, {key: ch[key]})
                    except ToolError:
                        pass
    for key in ("tdiv", "pos", "trigger", "acquire", "averages", "sampling", "warned"):
        if key in data:
            try:
                out = change(out, {key: data[key]})
            except ToolError:
                pass
    if not any(ch["on"] for ch in out["ch"]):
        out["ch"][0]["on"] = True
    if not out["ch"][out["trigger"]["source"]]["on"]:
        out["trigger"]["source"] = 0 if out["ch"][0]["on"] else 1
    return out


class Store:
    """Small JSON files in the state folder, written whole."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)

    def load(self, name: str, default=None):
        try:
            return json.loads((self.folder / f"{name}.json").read_text())
        except (OSError, ValueError):
            return default

    def save(self, name: str, data) -> None:
        tmp = self.folder / f"{name}.part"
        try:
            tmp.write_text(json.dumps(data))
            os.replace(tmp, self.folder / f"{name}.json")
        except OSError as err:
            log.warning("could not save %s: %s", name, err)
