#!/usr/bin/env python3
"""Build vehicle/tables/wmi.tsv.gz from NHTSA's vPIC service, which is in the public domain.

    python3 tools/vehicle/scripts/make_wmi.py OUT.tsv.gz

The first three characters of a VIN say who made the car, and the eleventh which
plant built it. vPIC answers both for a VIN with everything else left out, so no
real VIN is asked about. Takes about 45 minutes: it is one service for
everyone, so this waits between questions.
"""

from __future__ import annotations

import collections
import gzip
import json
import sys
import time
import urllib.parse
import urllib.request

API = "https://vpic.nhtsa.dot.gov/api/vehicles/"
MAKERS = ("acura", "alfa romeo", "aston martin", "audi", "bentley", "bmw", "bugatti", "chrysler", "daimler", "ferrari", "fca", "fiat", "fisker", "ford", "general motors", "geely",
          "genesis", "honda", "hyundai", "ineos", "isuzu", "jaguar", "kia", "lamborghini", "land rover", "lotus", "lucid", "maserati", "mazda", "mclaren", "mercedes", "mitsubishi motors",
          "nissan", "polestar", "porsche", "rivian", "rolls-royce", "saab", "smart", "stellantis", "subaru", "suzuki", "tesla", "toyota", "vinfast", "volkswagen", "volvo car", "zhejiang", "mini", "scout")
TYPES = ("car", "truck", "mpv")
YEARS = {"8": 2008, "C": 2012, "G": 2016, "L": 2020, "P": 2023, "S": 2025}
# Where a maker's code beginning with this was built. vPIC knows a plant by its letter and the model, and without the
# model it can name one of another country: those are left out.
BUILT = {"1": "UNITED STATES", "4": "UNITED STATES", "5": "UNITED STATES", "7": "UNITED STATES", "2": "CANADA", "3": "MEXICO"}
PLANTS = "ABCDEFGHJKLMNPRSTUVWXYZ0123456789"


def get(path: str, data: dict | None = None) -> list[dict]:
    body = urllib.parse.urlencode(data).encode() if data else None
    for wait in (2, 8, 30, 0):
        try:
            with urllib.request.urlopen(urllib.request.Request(API + path, body), timeout=60) as r:
                return json.load(r)["Results"]
        except (OSError, ValueError):
            if not wait:
                raise
            time.sleep(wait)
    return []


def main() -> None:
    wmis: dict[str, str] = {}
    for maker in MAKERS:
        for kind in TYPES:
            for row in get(f"GetWMIsForManufacturer/{urllib.parse.quote(maker)}?vehicletype={kind}&format=json"):
                if len(row["WMI"]) == 3:   # six characters are makers of a few hundred vehicles a year
                    wmis.setdefault(row["WMI"].upper(), (row["Country"] or "").title().replace("(Usa)", "").strip())
            time.sleep(0.3)
    print(len(wmis), "makers' codes", file=sys.stderr)
    rows = []
    for n, wmi in enumerate(sorted(wmis)):
        makes, plants, kinds = collections.Counter(), collections.defaultdict(dict), collections.Counter()
        asked = [f"{wmi}******{y}{p}" for y in YEARS for p in PLANTS]
        for i in range(0, len(asked), 50):
            for r in get("DecodeVINValuesBatch/", {"format": "json", "data": ";".join(asked[i:i + 50])}):
                if r.get("Make"):
                    makes[r["Make"].title()] += 1
                kinds[(r.get("VehicleType") or "").title()] += 1
                city, land = (r.get("PlantCity") or "").strip().title(), (r.get("PlantCountry") or "").strip().title()
                here, home = land.upper(), BUILT.get(wmi[0])
                fits = here.startswith(home) if home else not here.startswith(tuple(BUILT.values()))
                if city and fits:
                    plants[r["VIN"][10]][YEARS[r["VIN"][9]]] = ", ".join(x for x in (city, (r.get("PlantState") or "").strip().title() or land.replace("United States (Usa)", "United States")) if x)
            time.sleep(0.25)
        maker = makes.most_common(1)[0][0] if makes else ""
        if not maker:      # one code for several makes, such as KMH for Hyundai and Genesis: then the company
            d = (get(f"decodewmi/{wmi}?format=json") or [{}])[0]
            maker = (d.get("CommonName") or d.get("Make") or d.get("ManufacturerName") or "").split(",")[0].title()
        said = []
        for code, years in sorted(plants.items()):
            was = None
            for year, place in sorted(years.items()):
                if place != was:
                    said.append(f"{code}{year}={place}")
                    was = place
        rows.append("\t".join((wmi, maker, kinds.most_common(1)[0][0], wmis[wmi], "|".join(said))))
        if n % 20 == 0:
            print(n, rows[-1][:120], file=sys.stderr, flush=True)
    with gzip.GzipFile(sys.argv[1], "wb", mtime=0) as f:
        f.write(("\n".join(rows) + "\n").encode())


if __name__ == "__main__":
    main()
