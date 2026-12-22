"""The pinouts and tables, one TOML file each under facts/, read once and checked.

A pinout is a face with pins in it:

    title, group, words (what people search for), says (the one line that matters)
    view     what is drawn, in words; flip, what it is when mirrored
    shape    the outline to draw round the pins (see static/pinout.js)
    rows     lines of pins from the top of the drawing, "-" for a gap; or
    columns  two columns of pins from the top, for a board; or an [at] table of places
    pins     [name on the drawing, signal, kind, what it does, wire colours...]
    sources  where it was checked: name, url and the face that source shows. At least two

A table is title, group, words, says, columns, rows of text, and sources.
A file that does not hold together stops the tool, and its test, rather than showing a wrong pin.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

DATA = Path(__file__).parent / "facts"
KINDS = {"gnd", "power", "v3", "io", "adc", "bus", "ctl", "nc", "care"}
SHAPES = {"header", "header1", "header2", "shroud", "board", "usb-a", "usb-b", "usb-c", "usb-micro", "rj", "dsub", "terminal", "obd", "round",
          "hdmi", "dp", "sata", "latch", "molex4", "jst", "grove", "fan"}
COLOURS = {"black", "brown", "red", "orange", "yellow", "green", "blue", "violet", "grey", "white", "gold", "silver", "pink", "tan", "teal",
           "clear", "bare"}
PINOUT_GROUPS = ("Boards", "USB", "Network", "Serial", "Video", "Power", "Small Connectors", "Debug")
PINOUT_KEYS = {"title", "group", "words", "says", "view", "flip", "shape", "rows", "columns", "at", "shift", "step", "usb", "antenna", "pitch",
               "notes", "pins", "colours", "sources"}
TABLE_KEYS = {"title", "group", "words", "says", "columns", "rows", "swatches", "notes", "sources"}


class BadData(ValueError):
    pass


def _need(ok: bool, where: str, says: str) -> None:
    if not ok:
        raise BadData(f"{where}: {says}")


def _common(d: dict, where: str, keys: set[str]) -> None:
    _need(not set(d) - keys, where, f"unknown {', '.join(sorted(set(d) - keys))}")
    for k in ("title", "group", "words", "says"):
        _need(isinstance(d.get(k), str) and d[k].strip() != "", where, f"{k} is missing")
    _need(all(isinstance(n, str) for n in d.get("notes", [])), where, "notes are lines of text")
    for s in d.get("sources", []):
        _need(isinstance(s, dict) and bool(s.get("name")) and str(s.get("url", "https://")).startswith("https://"), where, "a source has a name and an https address")


def pinout(d: dict, where: str) -> dict:
    _common(d, where, PINOUT_KEYS)
    _need(d["group"] in PINOUT_GROUPS, where, "unknown group")
    _need(d.get("shape") in SHAPES, where, "unknown shape")
    _need(bool(d.get("view")) and bool(d.get("flip")), where, "say which face it shows, in view and flip")
    pins = d.get("pins", [])
    ids = [p[0] for p in pins]
    _need(len(ids) == len(set(ids)) and len(ids) > 0, where, "each pin is listed once")
    colours = d.get("colours", [])
    for p in pins:
        _need(4 <= len(p) <= 6 and all(isinstance(x, str) for x in p), where, f"pin {p[0]} is name, signal, kind, what it does")
        _need(p[2] in KINDS, where, f"pin {p[0]} has an unknown kind, {p[2]}")
        for c in p[4:]:
            _need(set(c.split("/")) <= COLOURS, where, f"pin {p[0]} has an unknown colour, {c}")
        _need(len(p) == 4 or len(p) - 4 <= max(1, len(colours)), where, f"pin {p[0]} has a colour with no heading")
    lines = d.get("rows") or d.get("columns") or []
    placed = [x for line in lines for x in line.split() if x != "-"]
    if "at" in d:
        placed = list(d["at"])
        _need(all(isinstance(v, list) and len(v) == 2 for v in d["at"].values()), where, "at is [x, y] for each pin")
    _need(sorted(placed) == sorted(ids), where, f"pins and places differ: {sorted(set(placed) ^ set(ids)) or 'one is placed twice'}")
    _need("columns" not in d or len(d["columns"]) == 2, where, "a board has two columns")
    return d


def table(d: dict, where: str) -> dict:
    _common(d, where, TABLE_KEYS)
    n = len(d.get("columns", []))
    _need(n >= 2 and len(d.get("rows", [])) > 0, where, "a table has columns and rows")
    for r in d["rows"]:
        _need(len(r) == n and all(isinstance(x, str) for x in r), where, f"the row {r[0]!r} does not have {n} cells of text")
    return d


def load(root: Path = DATA) -> dict:
    out: dict = {"pinouts": [], "tables": []}
    for name, check in (("pinouts", pinout), ("tables", table)):
        for path in sorted((root / name).glob("*.toml")):
            try:
                d = tomllib.loads(path.read_text())
            except tomllib.TOMLDecodeError as err:
                raise BadData(f"{path.name}: {err}") from None
            out[name].append({"id": path.stem, **check(d, path.name)})
    return out
