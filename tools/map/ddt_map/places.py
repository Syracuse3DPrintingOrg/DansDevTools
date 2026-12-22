"""Towns and cities to search, with no internet: GeoNames (CC BY 4.0), packed by scripts/build_data.py."""

from __future__ import annotations

import functools
import gzip
import re
import unicodedata
from pathlib import Path

from . import geo

FILE = Path(__file__).parent / "bundled" / "towns.tsv.gz"


@functools.lru_cache(1)
def _text() -> str:
    # One string, largest towns first. As rows it would take ten times the memory.
    return "\n" + gzip.decompress(FILE.read_bytes()).decode()


def _row(line: str) -> dict:
    name, _, region, country, lat, lon, people, height = line.split("\t")
    return {"name": name, "region": region, "country": country, "lat": float(lat), "lon": float(lon), "people": int(people),
            "elev": float(height) if height else None}


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def _loose(name: str) -> str:
    """What was typed, however the full stops, hyphens and Saints in it are written."""
    words = [w for w in re.split(r"[ .'\u2019-]+", name) if w]
    return r"[ .'\u2019-]+".join("(?:Saint|St)" if w.lower() in ("saint", "st") and i + 1 < len(words) else re.escape(w)
                                for i, w in enumerate(words)) or re.escape(name)


def search(text: str, limit: int = 30) -> list[dict]:
    """Towns whose name begins with the text. "Springfield, IL" and "Springfield IL" name the state too."""
    text = " ".join(text.split())[:60]
    m = re.fullmatch(r"(.+?)(?:\s*,\s*|\s+)([A-Za-z]{2})", text)
    tries = [(m.group(1), m.group(2).upper())] if m else []
    out: list[dict] = []
    for name, region in [*tries, (text.rstrip(" ,"), "")]:
        if len(name) < 2:
            continue
        begin = "|".join(dict.fromkeys(_loose(n) for n in (name, _plain(name))))
        where = rf"\t(?:{region}\t[A-Z]*|[^\t\n]*\t{region})\t" if region else r"\t"
        found = re.compile(rf"\n((?:(?:{begin})[^\t\n]*\t[^\t\n]*|[^\t\n]*\t(?:{begin})[^\t\n]*){where}[^\n]*)", re.I)
        for hit in found.finditer(_text()):
            row = _row(hit.group(1))
            if row not in out:
                out.append(row)
            if len(out) >= limit:
                return out
        if out:
            break
    return out


@functools.lru_cache(16)
def nearest(lat: float, lon: float) -> dict | None:
    """The town a place is in or near, for a name and a first guess at its height above the sea."""
    best, best_km = None, 120.0
    whole = {f"{int(v)}." if v >= 0 or int(v) else "-0." for v in (lat - 1.1, lat, lat + 1.1)}
    near = re.compile(rf"\n([^\t\n]*\t[^\t\n]*\t[^\t\n]*\t[^\t\n]*\t(?:{'|'.join(re.escape(w) for w in sorted(whole | {'0.', '-0.'} if abs(lat) < 1 else whole))})[^\n]*)")
    for hit in near.finditer(_text()):
        row = _row(hit.group(1))
        if abs(row["lat"] - lat) < 1.1:
            km = geo.distance(lat, lon, row["lat"], row["lon"])
            # A large town a little further off says more than a hamlet next door.
            weight = km / (1 + min(4.0, row["people"] / 50000))
            if weight < best_km and km < 120:
                best, best_km = {**row, "km": round(km, 1)}, weight
    return best
