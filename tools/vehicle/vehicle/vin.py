"""What a VIN says by itself, with no network: maker, year, plant, and whether it was read right.

The form is 49 CFR 565.15: positions 1 to 3 the maker, 9 the check digit, 10 the
model year, 11 the plant. A letter in position 7 means 2010 or later on cars and
light trucks. Makers and plants are from NHTSA's vPIC (tables/wmi.tsv.gz, public
domain; scripts/make_wmi.py builds it).

A VIN names one car, and with it its owner. It is kept on this device to know the
car again, never logged, masked on the screen, and never sent anywhere: online()
sends the first eight characters, the year and the plant, which thousands of cars
share, and leaves out the serial number.
"""

from __future__ import annotations

import gzip
import json
import re
import time
import urllib.error
import urllib.request
from functools import lru_cache
from pathlib import Path

TABLE = Path(__file__).parent / "tables" / "wmi.tsv.gz"
SHAPE = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")
WORTH = dict(zip("ABCDEFGH", range(1, 9))) | dict(zip("JKLMN", range(1, 6))) | {"P": 7, "R": 9} | dict(zip("STUVWXYZ", range(2, 10))) | {str(n): n for n in range(10)}
WEIGHT = (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2)
YEARS = "ABCDEFGHJKLMNPRSTVWXY123456789"
LAND = {"1": "United States", "4": "United States", "5": "United States", "7": "United States", "2": "Canada", "3": "Mexico", "J": "Japan", "K": "South Korea", "L": "China", "M": "India or Thailand", "S": "United Kingdom or Germany",
        "T": "Central Europe", "V": "France, Spain or Austria", "W": "Germany", "Y": "Sweden or Belgium", "Z": "Italy", "6": "Australia", "9": "Brazil", "8": "Argentina", "N": "Turkey"}
VPIC = "https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/"


def clean(text: str) -> str:
    v = re.sub(r"[^A-Za-z0-9]", "", text).upper()
    return v if SHAPE.match(v) else ""


def check(vin: str) -> bool:
    got = sum(WORTH[c] * w for c, w in zip(vin, WEIGHT)) % 11
    return vin[8] == ("X" if got == 10 else str(got))


def year(vin: str, now: int | None = None) -> int | None:
    if vin[9] not in YEARS:
        return None
    early = 1980 + YEARS.index(vin[9])
    late = early + 30
    # A digit in position 7: before 2010, or a heavy truck. Cars for other countries do not follow the rule at all, so
    # a year in the future is never believed, and nothing older than the diagnostic socket (1996) either.
    if late > (now or time.gmtime().tm_year) + 1:
        return early
    return late if vin[6].isalpha() or early < 1996 else early


@lru_cache(maxsize=4)
def _maker(wmi: str) -> tuple[str, str, str]:
    """(make, land, plants) of a maker's code. The table is read through and not kept."""
    try:
        with gzip.open(TABLE, "rt", encoding="utf-8") as f:
            for line in f:
                if line.startswith(wmi):
                    _, make, _, land, plants = line.rstrip("\n").split("\t")
                    return make, land, plants
    except OSError:
        pass
    return "", "", ""


def plant(plants: str, code: str, when: int | None) -> str:
    """The plant for a code, as it was in that year: makers use a letter again when a plant closes."""
    best = ""
    for item in plants.split("|"):
        if item[:1] == code:
            since, _, place = item[1:].partition("=")
            if not best or (when and int(since) <= when):
                best = place
    return best


def decode(vin: str) -> dict:
    if not SHAPE.match(vin):
        return {"ok": False, "make": "", "year": None, "plant": "", "land": "", "says": "The car did not give a VIN that can be read."}
    make, land, plants = _maker(vin[:3])
    y = year(vin)
    where = plant(plants, vin[10], y)
    good = check(vin)
    return {"ok": True, "valid": good, "make": {"Bmw": "BMW", "Gmc": "GMC", "Mini": "MINI", "Fiat": "FIAT", "Smart": "smart", "Ram": "Ram"}.get(make, make), "year": y, "land": land or LAND.get(vin[0], ""), "plant": where, "plant_code": vin[10],
            "says": "" if good else "The check digit does not fit. In the United States that means the VIN was read wrong or changed; a car made for another country may not have one."}


def mask(vin: str) -> str:
    return vin[:3] + "\u2022" * 14 if vin else ""


def shared_part(vin: str) -> str:
    """The part of a VIN that thousands of cars share: no serial number, and no check digit, which follows from it."""
    return vin[:8] + "*" + vin[9:11]


def online(vin: str, opener=urllib.request.urlopen) -> dict:
    """Model, engine and trim from NHTSA. Only when a person asks. ValueError in words when it does not work."""
    part = shared_part(vin)
    try:
        with opener(urllib.request.Request(f"{VPIC}{part}?format=json", headers={"User-Agent": "scan-tool/1.0"}), timeout=15) as r:
            row = json.loads(r.read(400_000))["Results"][0]
    except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError, TypeError):
        raise ValueError("NHTSA's service did not answer. Check that this device has the internet, and try again.") from None

    def text(key: str) -> str:
        v = str(row.get(key) or "").strip()
        return "" if v.lower() in ("not applicable", "null") else v[:80]
    liters = text("DisplacementL")
    try:
        liters = f"{float(liters):.1f} L" if liters else ""
    except ValueError:
        liters = ""
    cylinders = text("EngineCylinders")
    engine = " ".join(x for x in (liters, f"{cylinders} cylinders" if cylinders else "", text("EngineModel"), text("Turbo") and "Turbo" if text("Turbo") == "Yes" else "") if x)
    rows = [["Model", text("Model")], ["Trim", " ".join(x for x in (text("Series"), text("Trim")) if x)], ["Body", text("BodyClass")], ["Engine", engine], ["Fuel", text("FuelTypePrimary")], ["Drive", text("DriveType")],
            ["Transmission", " ".join(x for x in (text("TransmissionSpeeds") and text("TransmissionSpeeds") + " speed", text("TransmissionStyle")) if x)], ["Built In", ", ".join(x.title() for x in (text("PlantCity"), text("PlantState")) if x)]]
    return {"model": text("Model"), "rows": [r for r in rows if r[1]]}
