"""Touchstone files, version 1: .s1p and .s2p, the format every network analyzer and simulator reads and writes.

A line starting with # says the unit, the kind of numbers and the reference impedance:  # HZ S RI R 50
After it come rows of: frequency, then a pair of numbers for each S parameter, in the order S11 S21 S12 S22 for two
ports. The IBIS Open Forum's "Touchstone File Format Specification" 1.1 and 2.0 is the source.
"""

from __future__ import annotations

import cmath
import math
import re

MOST_BYTES = 8_000_000
MOST_POINTS = 20_000
UNITS = {"HZ": 1.0, "KHZ": 1e3, "MHZ": 1e6, "GHZ": 1e9}


class FileError(ValueError):
    """Said to the person as it is."""


def _pair(kind: str, a: float, b: float) -> complex:
    if kind == "RI":
        return complex(a, b)
    if kind == "DB":
        a = 10 ** (max(-400.0, min(200.0, a)) / 20)
    return cmath.rect(a, math.radians(b))


def renormal(s11: complex, s21: complex, s12: complex, s22: complex, old: float, new: float) -> tuple[complex, complex, complex, complex]:
    """The same two-port seen by another reference impedance, the same on both ports: S' = (S - r)(1 - r S)^-1."""
    r = (new - old) / (new + old)
    a, b, c, d = 1 - r * s11, -r * s12, -r * s21, 1 - r * s22
    det = a * d - b * c
    if abs(det) < 1e-15:
        return s11, s21, s12, s22
    p, q, u, v = s11 - r, s12, s21, s22 - r
    return (p * d - q * c) / det, (u * d - v * c) / det, (-p * b + q * a) / det, (-u * b + v * a) / det


def read(text: str, name: str = "") -> dict:
    """{"freqs", "s11", "s21" or None, "ports", "z0" (what the file was in), "notes"}: always seen from 50 ohm."""
    if len(text) > MOST_BYTES:
        raise FileError("That file is too big: 8 MB is the most.")
    ports = {"s1p": 1, "s2p": 2}.get(name.lower().rsplit(".", 1)[-1], 0)
    if re.search(r"\.s\d+p$", name.lower()) and not ports:
        raise FileError("Only files for one port (.s1p) and two ports (.s2p) can be opened here.")
    unit, kind, z0, seen = 1e9, "MA", 50.0, False
    notes: list[str] = []
    numbers: list[float] = []
    rows: list[int] = []
    for line in text.splitlines():
        line, _, note = line.partition("!")
        if note.strip() and not numbers and len(notes) < 12:
            notes.append("".join(c for c in note.strip() if c.isprintable())[:160])
        line = line.strip()
        if not line:
            continue
        if line.startswith("["):
            raise FileError("This is a version 2 Touchstone file. Save it as version 1 (.s1p or .s2p) to open it here.")
        if line.startswith("#"):
            if seen:
                continue                     # only the first counts, says the specification
            seen, words = True, line[1:].upper().split()
            for i, w in enumerate(words):
                if w in UNITS:
                    unit = UNITS[w]
                elif w in ("RI", "MA", "DB"):
                    kind = w
                elif w in ("Y", "Z", "G", "H"):
                    raise FileError("This file holds other parameters than S. Save it as S parameters to open it here.")
                elif w == "R" and i + 1 < len(words):
                    try:
                        z0 = float(words[i + 1])
                    except ValueError:
                        raise FileError("The reference impedance in this file is not a number.") from None
            continue
        try:
            row = [float(x) for x in line.replace(",", " ").split()]
        except ValueError:
            if not numbers:
                continue                     # a heading some programs write
            raise FileError("A line in this file is not made of numbers.") from None
        if not all(math.isfinite(x) for x in row):
            raise FileError("A number in this file is not finite.")
        if ports != 1 and len(row) == 5 and len(numbers) >= 9 and len(numbers) % 9 == 0 and row[0] <= numbers[-9]:
            break                            # noise figures follow the S parameters of a two-port, and start again at a low frequency
        rows.append(len(row))
        numbers += row
        if len(numbers) > MOST_POINTS * 9:
            raise FileError(f"That file has too many points: {MOST_POINTS} is the most.")
    if not numbers:
        raise FileError("There is no measurement in that file.")
    if not math.isfinite(z0) or not 0.1 <= z0 <= 10000:
        raise FileError("The reference impedance in this file cannot be right.")
    ports = ports or (2 if rows[0] in (9, 5) else 1)
    wide = 9 if ports == 2 else 3
    points = []
    for i in range(0, len(numbers) - wide + 1, wide):
        f = numbers[i] * unit
        points.append((f, [_pair(kind, numbers[i + k], numbers[i + k + 1]) for k in range(1, wide, 2)]))
    if len(points) < 2:
        raise FileError("There are too few points in that file to draw.")
    points.sort(key=lambda p: p[0])
    clean = [p for i, p in enumerate(points) if p[0] > 0 and (i == 0 or p[0] > points[i - 1][0])]
    if len(clean) < 2 or clean[-1][0] > 1e13:
        raise FileError("The frequencies in that file cannot be right.")
    s11, s21 = [], []
    for _, s in clean:
        if ports == 2:
            a, b, _c, _d = renormal(*s, z0, 50.0) if z0 != 50 else s
            s11.append(a)
            s21.append(b)
        else:
            s11.append(renormal(s[0], 0j, 0j, 0j, z0, 50.0)[0] if z0 != 50 else s[0])
    if max(abs(v) for v in s11 + s21) > 1e6:
        raise FileError("The numbers in that file cannot be S parameters.")
    return {"freqs": [round(p[0]) if p[0] >= 1000 else p[0] for p in clean], "s11": s11, "s21": s21 if ports == 2 else None, "ports": ports, "z0": z0, "notes": notes}


def write(freqs: list[float], s11: list[complex], s21: list[complex] | None, notes: list[str]) -> str:
    """One port when s21 is None. Two ports otherwise, with S12 and S22 as 0 and a line that says they were not measured."""
    out = ["! " + "".join(c for c in n if c.isprintable() and c != "!")[:200] for n in notes if n]
    if s21 is not None:
        out.append("! S12 and S22 are 0 here: this analyzer sends from port 1 only, so they were not measured")
    out.append("# HZ S RI R 50")
    for i, f in enumerate(freqs):
        row = f"{f:.0f} {s11[i].real:.8g} {s11[i].imag:.8g}"
        if s21 is not None:
            row += f" {s21[i].real:.8g} {s21[i].imag:.8g} 0 0 0 0"
        out.append(row)
    return "\n".join(out) + "\n"
