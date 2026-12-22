"""A trouble code explained: what it is called, what it means, what causes it, what to look at first and how soon.

The names of the generic codes, and the causes of the ones advice.py does not
cover, are from obdex (tables/codes.tsv.gz, CC0). A maker's own code is said to
be one and is not guessed at: the same number means different things on different
makes, and the lists on the web copy each other.
"""

from __future__ import annotations

import gzip
import re
from functools import lru_cache
from pathlib import Path

from . import advice
from .uds import failure

TABLE = Path(__file__).parent / "tables" / "codes.tsv.gz"
CODE = re.compile(r"^[PCBU][0-3][0-9A-F]{3}$")
SYSTEM = {"P": "engine and transmission", "C": "brakes, steering and suspension", "B": "body and airbags", "U": "network between the modules"}
URGENCY = {"later": ("Drive on", "ok"), "soon": ("Go soon", "warn"), "stop": ("Stop now", "bad")}
# Families that never keep a car from being driven: vapor, rear sensors, the fuel gauge.
MILD = re.compile(r"^P04([456]|9[6-9])|^P24[01]|^P01(1[0-4]|3[6-9]|4|5[6-9]|6)")

# What the last words of a standard name mean, for a code with no advice of its own.
ENDINGS = (
    (r"Circuit(/Open)?$|Circuit Open|Circuit/Open", "Its wiring or the part itself is broken."),
    (r"Low( Voltage| Input)?\b", "Its signal is lower than it can really be: often a wire touching metal, or the part itself."),
    (r"High( Voltage| Input)?\b", "Its signal is higher than it can really be: often a loose plug or a broken wire."),
    (r"Range/Performance|Performance", "It gives a value that does not fit the rest."),
    (r"Intermittent|Erratic", "It comes and goes: often a loose plug or a wire that rubs."),
    (r"No Signal|No Activity", "Nothing is heard from it."),
    (r"Lost Communication", "The other modules no longer hear it: its power, its ground, its plug, or the module itself."),
    (r"Invalid Data", "It answers, but with something that makes no sense: often an update is missing or the module was replaced."),
    (r"Stuck", "It does not move."),
)


@lru_cache(maxsize=1)
def _index() -> dict[str, tuple[int, int]]:
    """Where each code's row starts. The text itself stays packed: it is read again when a code is looked up."""
    out, at = {}, 0
    for line in gzip.decompress(TABLE.read_bytes()).split(b"\n"):
        if line:
            out[line[:5].decode()] = (at, len(line))
        at += len(line) + 1
    return out


@lru_cache(maxsize=256)
def row(code: str) -> tuple[str, bool, tuple[str, ...]] | None:
    """(name, may go into limp mode, causes) from the table."""
    at = _index().get(code)
    if not at:
        return None
    line = gzip.decompress(TABLE.read_bytes())[at[0]:at[0] + at[1]].decode()
    _, name, limp, causes = line.split("\t")
    return name, limp == "1", tuple(x for x in causes.split("|") if x)


def own(code: str) -> bool:
    """Whether the car's maker defines this number, by its second and third character (SAE J2012)."""
    kind, first, second = code[0], code[1], code[2]
    if kind == "P":
        return first == "1" or (first == "3" and second in "0123")
    return first in "12"


def explain(code: str, ftb: int | None = None, make: str = "") -> dict:
    code = code.upper()[:5]
    got, known = row(code) if CODE.match(code) else None, advice.find(code)
    name = got[0] if got else ""
    out = {"code": code, "full": f"{code}-{ftb:02X}" if ftb else code, "name": name, "says": "", "why": [], "check": [], "urgency": "soon", "own": own(code), "system": SYSTEM.get(code[0], ""),
           "kind": failure(ftb) if ftb else "", "source": ""}
    if known:
        out |= known | {"source": "ddt"}
    elif got:
        says = next((text for pattern, text in ENDINGS if re.search(pattern, name)), "")
        out |= {"says": says or f"A fault in the {out['system']}.", "why": list(got[2]), "urgency": "soon" if got[1] or not MILD.match(code) else "later", "source": "obdex",
                "check": ["Look at the plug and the wires of that part for corrosion, chafing and a loose fit before you buy anything."]}
        if code[0] == "B" and code[1] == "0":
            out["says"] = (says + " An airbag or seat belt may not work in a crash.").strip()
            out["check"] = ["Do not touch or measure anything on an airbag: it can go off. This one is for a shop."]
    elif out["own"]:
        who = make or "the car's maker"
        out |= {"name": f"A code of {who}'s own", "says": f"Only {who} says what this number means, and lists on the web often guess. It is about the {out['system']}.",
                "check": [f"Search for \"{(make + ' ' if make else '') + out['full']}\" with the model and year, and trust service bulletins over forums."]}
    else:
        out |= {"name": "Not in the standard list", "says": f"It is about the {out['system']}. This number is reserved, or newer than this tool's list.", "check": ["Search for the code with the make, model and year of the car."]}
    out["urgency_says"], out["tone"] = URGENCY[out["urgency"]]
    return out


def worst(rows: list[dict]) -> str:
    order = {"later": 0, "soon": 1, "stop": 2}
    return max((r["urgency"] for r in rows), key=order.__getitem__, default="")
