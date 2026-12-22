"""Which register map fits a device: by the register that names the model, or by whether the numbers make sense.

A few maps say which register holds the model and what it reads (`identify`).
For the rest, the values are decoded with the map and judged: a mains
frequency is 45 to 65 Hz, a power factor is never above 1, and power is
voltage times current. A wrong map gives a voltage of 1e-38 V, so this tells
most of them apart, but it is a guess and is shown as one.
"""

from __future__ import annotations

import math

from benchkit import regmap

LIKELY = 0.6


def model_register(m: dict) -> dict | None:
    """The register that names the model, for a map that has one: {"table", "address", "words", ...}."""
    ident = m.get("identify")
    return m["registers"].get(ident["register"]) if ident else None


def is_model(m: dict, raw) -> bool:
    ident = m.get("identify") or {}
    lo, hi = ident.get("min"), ident.get("max")
    if not isinstance(raw, int) or lo is None or hi is None:
        return False
    return lo <= raw <= hi and raw not in ident.get("exclude", [])


def _judge(reg: dict, value) -> tuple[float, float]:
    """(points, most points) for one value. No points either way for a zero: an idle device is full of them."""
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return -3, 1
    kind, a = reg["measure"], abs(value)
    if value == 0:
        return 0, 0
    if reg["type"].startswith("f") and a < 1e-6:
        return -3, 1  # a float that small is a wrong map, not a small reading
    if kind == "frequency":
        return (3, 3) if 45 <= value <= 65 else (-3, 3)
    if kind == "power-factor":
        return (1, 1) if a <= 1.0001 else (-3, 1)
    if kind == "voltage":
        return (1, 1) if 0.5 <= value <= 1000 else (-3, 1)
    if kind == "current":
        return (0.5, 0.5) if a <= 1000 else (-3, 0.5)
    if kind in ("power", "apparent-power", "reactive-power"):
        return (0.5, 0.5) if a <= 1e6 else (-3, 0.5)
    if kind == "temperature":
        return (1, 1) if -40 <= value <= 150 else (-2, 1)
    if kind == "soc":
        return (1, 1) if 0 <= value <= 100 else (-3, 1)
    if kind == "energy":
        return (0.3, 0.3) if 0 <= value <= 1e9 else (-1, 0.3)
    return 0, 0


def plausible(m: dict, decoded: dict[str, dict]) -> tuple[float, list[str]]:
    """How well the values fit the map, 0 to 1, and the values that say so."""
    points = most = 0.0
    seen: dict[str, float] = {}
    why = []
    for name, d in decoded.items():
        reg = m["registers"][name]
        if reg["enum"] and reg["measure"] == "state":
            got, top = (0.5, 0.5) if d["raw"] in reg["enum"] else (-1, 0.5)
        else:
            got, top = _judge(reg, d["value"])
        points, most = points + got, most + top
        if got > 0 and isinstance(d["value"], (int, float)):
            if reg["measure"] in ("voltage", "current", "power", "power-factor") and reg["measure"] not in seen:
                seen[reg["measure"]] = d["value"]
            if len(why) < 3 and reg["measure"] in ("voltage", "frequency", "temperature", "soc", "current"):
                why.append(name)
    if {"voltage", "current", "power"} <= set(seen) and seen["power"]:
        expect = seen["voltage"] * seen["current"] * abs(seen.get("power-factor", 1))
        if abs(expect - abs(seen["power"])) <= 0.25 * max(expect, abs(seen["power"])) + 2:
            points, most = points + 3, most + 3
        else:
            points, most = points - 1, most + 3
    if most < 1.5:
        return 0.0, []  # too little to judge by
    # Two or three good values prove less than ten.
    return max(0.0, points / most) * min(1.0, most / 4), why


def from_blocks(maps: dict, blocks: list[tuple[str, int, list[int]]], transport: str = "") -> list[dict]:
    """Maps that fit the blocks (table, first register, values) heard from one unit, best first."""
    out = []
    for m in maps.values():
        if transport and m["transport"] != transport:
            continue
        decoded: dict = {}
        for table, start, values in blocks:
            decoded.update(regmap.decode_block(m, table, start, values))
        if not decoded:
            continue
        reg = model_register(m)
        if reg and reg["name"] in decoded:
            if is_model(m, decoded[reg["name"]]["raw"]):
                out.append({"id": m["id"], "title": m["title"], "score": 1.0, "sure": True, "why": [reg["name"]]})
            continue  # it names another model
        # A map that explains a sliver of what was read is no match for it.
        covered = sum(m["registers"][n]["words"] for n in decoded)
        heard = sum(len(v) for _, _, v in blocks)
        score, why = plausible(m, decoded)
        score *= 0.5 + 0.5 * min(1.0, covered / max(1, min(heard, sum(r["words"] for r in m["registers"].values()))))
        if score >= LIKELY:
            out.append({"id": m["id"], "title": m["title"], "score": round(score, 3), "sure": False, "why": why})
    return sorted(out, key=lambda x: (-x["score"], x["id"]))
