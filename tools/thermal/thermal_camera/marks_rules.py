"""Points, areas and lines on the picture: what they may be, and how they are changed.

Places are fractions of the picture, 0 to 1 from the top left, so they hold for every sensor and for a picture that was
turned."""

from __future__ import annotations

import math

MOST = 8
KINDS = {"spot": "Point", "area": "Area", "line": "Line"}


class MarkError(ValueError):
    pass


def number(value, low: float, high: float, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise MarkError(f"{what} has to be between {low:g} and {high:g}.")
    return float(value)


def name(value, default: str) -> str:
    text = " ".join(str(value or "").split())[:40]
    return "".join(ch for ch in text if ch.isprintable()) or default


def make(data: dict, others: list[dict]) -> dict:
    """A new mark from what the page sent."""
    if len(others) >= MOST:
        raise MarkError(f"{MOST} marks is the most. Take one away first.")
    kind = data.get("kind")
    if kind not in KINDS:
        raise MarkError("Choose a point, an area or a line.")
    ident = next(i for i in range(1, MOST + 2) if all(o["id"] != i for o in others))
    n = next(i for i in range(1, MOST + 2) if all(o["name"] != f"{KINDS[kind]} {i}" for o in others))
    out = {"id": ident, "kind": kind, "name": name(data.get("name"), f"{KINDS[kind]} {n}"), "above": None, "below": None}
    return {**out, **place(kind, data)}


def place(kind: str, data: dict) -> dict:
    x, y = number(data.get("x"), 0, 1, "The place"), number(data.get("y"), 0, 1, "The place")
    if kind == "spot":
        return {"x": x, "y": y}
    x2, y2 = number(data.get("x2"), 0, 1, "The place"), number(data.get("y2"), 0, 1, "The place")
    if kind == "area":
        x, x2, y, y2 = min(x, x2), max(x, x2), min(y, y2), max(y, y2)
        if x2 - x < 0.03 or y2 - y < 0.03:
            raise MarkError("That area is too small. Drag across the part to measure.")
    elif math.hypot(x2 - x, y2 - y) < 0.03:
        raise MarkError("That line is too short. Drag from one end to the other.")
    return {"x": x, "y": y, "x2": x2, "y2": y2}


def change(mark: dict, data: dict) -> dict:
    """A mark with what the page wants different."""
    out = dict(mark)
    if "name" in data:
        out["name"] = name(data["name"], mark["name"])
    if "x" in data:
        out.update(place(mark["kind"], data))
    for side in ("above", "below"):
        if side in data:
            out[side] = None if data[side] is None else number(data[side], -100, 1000, "The limit")
    if out["above"] is not None and out["below"] is not None and out["below"] >= out["above"]:
        raise MarkError("The lower limit has to be under the upper one.")
    return out


def turn(mark: dict, quarter_turns: int = 0, mirror: bool = False) -> dict:
    """The mark after the picture was mirrored and then turned clockwise."""
    out = dict(mark)
    for a, b in (("x", "y"), ("x2", "y2")):
        if a in out:
            x, y = out[a], out[b]
            if mirror:
                x = 1 - x
            for _ in range(quarter_turns % 4):
                x, y = 1 - y, x
            out[a], out[b] = x, y
    if out["kind"] == "area":
        out["x"], out["x2"] = sorted((out["x"], out["x2"]))
        out["y"], out["y2"] = sorted((out["y"], out["y2"]))
    return out
