#!/usr/bin/env python3
"""Build vehicle/tables/codes.tsv.gz from obdex, an open database of the generic trouble codes.

    curl -O https://foerbsnavi.github.io/OBDex/generic.min.json
    python3 tools/vehicle/scripts/make_codes.py generic.min.json tools/vehicle/vehicle/tables/codes.tsv.gz

obdex (github.com/foerbsnavi/OBDex) is dedicated to the public domain, CC0 1.0. A
row is a code, its title, whether it may put the engine in limp mode, and up to
four likely causes, the likeliest first.
"""

import gzip
import json
import re
import sys

RANK = {"high": 0, "medium": 1, "low": 2}


def tidy(text: str) -> str:
    # The dashes and quotes of the source, in this tool's own style.
    text = re.sub(r"\s*[\u2013\u2014]\s*", ", ", " ".join(text.split())).replace("\u2019", "'")
    return text.replace("\t", " ").replace("|", "/").replace("petrol", "gasoline").replace("Petrol", "Gasoline")


def main() -> None:
    rows = []
    for c in sorted(json.load(open(sys.argv[1])), key=lambda c: c["code"]):
        causes = sorted(c.get("common_causes") or [], key=lambda x: RANK.get(x.get("likelihood"), 3))
        rows.append("\t".join((c["code"], tidy(c["title"]["en"]), "1" if (c.get("flags") or {}).get("limp_mode_possible") else "",
                               "|".join(tidy(x["label"]["en"]) for x in causes[:4]))))
    with gzip.GzipFile(sys.argv[2], "wb", mtime=0) as f:
        f.write(("\n".join(rows) + "\n").encode())
    print(len(rows), "codes")


if __name__ == "__main__":
    main()
