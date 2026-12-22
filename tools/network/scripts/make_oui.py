"""Make network_tester/oui.tsv.gz from the IEEE's own lists of who makes what.

    python3 scripts/make_oui.py            fetch the three lists and write the file
    python3 scripts/make_oui.py FOLDER     from oui.csv, mam.csv and oui36.csv there

One line a block: the first 6, 7 or 9 hex digits of its addresses, a tab, and the maker's name.
"""

import csv
import gzip
import io
import sys
import urllib.request
from pathlib import Path

LISTS = {"oui": "oui/oui.csv", "mam": "oui28/mam.csv", "oui36": "oui36/oui36.csv"}
OUT = Path(__file__).resolve().parent.parent / "network_tester" / "oui.tsv.gz"


def read(name: str) -> str:
    if len(sys.argv) > 1:
        return (Path(sys.argv[1]) / f"{name}.csv").read_text(encoding="utf-8")
    with urllib.request.urlopen("https://standards-oui.ieee.org/" + LISTS[name], timeout=120) as res:
        return res.read().decode("utf-8")


def main() -> None:
    makers = {}
    for name in LISTS:
        for row in csv.DictReader(io.StringIO(read(name))):
            block, maker = row["Assignment"].strip().lower(), " ".join(row["Organization Name"].split())
            # The IEEE gives these blocks out again in smaller pieces, or keeps the maker's name to itself.
            if maker and maker not in ("Private", "IEEE Registration Authority") and len(block) in (6, 7, 9):
                makers[block] = maker
    if len(makers) < 40_000:
        sys.exit(f"Only {len(makers)} blocks: a list is not whole, so nothing was written")
    text = "".join(f"{k}\t{v}\n" for k, v in sorted(makers.items()))
    OUT.write_bytes(gzip.compress(text.encode(), 9, mtime=0))
    print(f"{len(makers)} blocks, {OUT.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
