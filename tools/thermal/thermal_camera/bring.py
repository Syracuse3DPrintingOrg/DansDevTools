"""Bringing in the pictures a FLIR camera saved, with their temperatures, as if they had been kept here."""

from __future__ import annotations

import time
from pathlib import PurePath

import numpy as np

from . import fff, words
from .marks_rules import name as clean
from .record_errors import ImportProblem, ShelfError
from .shelf import Shelf


def one(shelf: Shelf, name: str, jpeg: bytes, unit: str = "C") -> tuple[str, bool]:
    """(the picture's number here, whether it is new)"""
    source = f"{name} {len(jpeg)}"
    was = shelf.same(source)
    if was:
        return was, False
    s = fff.still(jpeg)
    cal, picture = s.cal, fff.temperatures(s.cal, s.numbers, s.cal.emissivity, s.cal.around).astype(np.float32)
    title = cal.model or "FLIR camera"
    return shelf.add(picture, {"name": clean(PurePath(name).stem, "FLIR picture"), "note": "", "t": cal.taken or time.time(), "sensor": title, "marks": [], "emissivity": round(cal.emissivity, 3),
                               "surface": "own", "reflected": round(cal.around, 1), "why": "import", "source": source, "align": s.align, "private": False, "band": [cal.b, cal.f],
                               "says": words.picture(float(picture.max()), float(picture.min()), float(np.median(picture)), cal.high, cal.low, unit)},
                     s.photo if s.align else None), True


def several(shelf: Shelf, some, unit: str = "C") -> dict:
    """Bring in each (name, picture). One that has no temperatures does not stop the others: it is named with the reason."""
    out = {"new": [], "had": [], "failed": []}
    try:
        for name, jpeg in some:
            try:
                ident, new = one(shelf, name, jpeg, unit)
                out["new" if new else "had"].append(ident)
            except fff.NotRadiometric as err:
                out["failed"].append({"name": name, "why": str(err)})
    except (ShelfError, ValueError) as err:          # the shelf is full, or the camera was unplugged on the way
        if not out["new"]:
            raise ImportProblem(str(err)) from None
        out["stopped"] = str(err)
    if out["failed"] and not out["new"] and not out["had"]:
        raise ImportProblem(out["failed"][0]["why"])
    return out
