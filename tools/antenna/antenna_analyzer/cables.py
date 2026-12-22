"""Coaxial cables: how fast a wave goes in them, and what they lose.

vf is the velocity factor, z the impedance. Loss in dB per 100 m is k1 sqrt(f) + k2 f, f in MHz, good from `low` to
`high` MHz. LMR figures are Times Microwave's own formula; the others are fitted to the maker's table named, and are
the same ones tools/reference uses. Cables with no k1 are here for their speed only.
"""

from __future__ import annotations

import math

CABLES = [
    {"id": "lmr100", "name": "LMR-100A", "vf": 0.66, "z": 50, "k1": 2.32657, "k2": 0.005709, "low": 30, "high": 5800, "source": "Times Microwave"},
    {"id": "lmr195", "name": "LMR-195", "vf": 0.80, "z": 50, "k1": 1.1708, "k2": 0.001542, "low": 30, "high": 5800, "source": "Times Microwave"},
    {"id": "lmr200", "name": "LMR-200", "vf": 0.83, "z": 50, "k1": 1.05282, "k2": 0.001083, "low": 30, "high": 5800, "source": "Times Microwave"},
    {"id": "lmr240", "name": "LMR-240", "vf": 0.84, "z": 50, "k1": 0.79423, "k2": 0.001083, "low": 30, "high": 5800, "source": "Times Microwave"},
    {"id": "lmr400", "name": "LMR-400", "vf": 0.85, "z": 50, "k1": 0.40121, "k2": 0.000853, "low": 30, "high": 5800, "source": "Times Microwave"},
    {"id": "lmr600", "name": "LMR-600", "vf": 0.87, "z": 50, "k1": 0.24787, "k2": 0.000853, "low": 30, "high": 5800, "source": "Times Microwave"},
    {"id": "rg58", "name": "RG-58, solid", "vf": 0.66, "z": 50, "k1": 1.4935, "k2": 0.02721, "low": 10, "high": 1000, "source": "Belden 8259"},
    {"id": "rg174", "name": "RG-174", "vf": 0.66, "z": 50, "k1": 2.5205, "k2": 0.02642, "low": 100, "high": 1000, "source": "Fairview RG174"},
    {"id": "rg213", "name": "RG-213", "vf": 0.66, "z": 50, "k1": 0.5267, "k2": 0.00935, "low": 10, "high": 4000, "source": "Belden 8267"},
    {"id": "rg316", "name": "RG-316", "vf": 0.70, "z": 50, "k1": 2.6419, "k2": 0.01081, "low": 10, "high": 3000, "source": "Belden 83284"},
    {"id": "rg6", "name": "RG-6, foam (75 ohm)", "vf": 0.82, "z": 75, "k1": 0.6281, "k2": 0.00095, "low": 50, "high": 3000, "source": "Belden 1694A"},
    {"id": "rg59", "name": "RG-59, solid (75 ohm)", "vf": 0.66, "z": 75, "source": "Belden 8241"},
    {"id": "rg8x", "name": "RG-8X, foam", "vf": 0.82, "z": 50, "source": "Belden 9258"},
    {"id": "mini113", "name": "1.13 mm pigtail (U.FL)", "vf": 0.69, "z": 50, "source": "PTFE insulation, 1/sqrt(2.1)"},
    {"id": "semi", "name": "Semi-rigid, PTFE", "vf": 0.70, "z": 50, "source": "PTFE insulation, 1/sqrt(2.1)"},
    {"id": "air", "name": "Air, open wire", "vf": 0.95, "z": 0, "source": "Between 0.95 and 0.98"},
]
BY_ID = {c["id"]: c for c in CABLES}


def loss(cable: dict, f: float, length: float) -> float | None:
    """dB for a length in metres, from the maker's figures. None where they do not reach."""
    mhz = f / 1e6
    if "k1" not in cable or not cable["low"] * 0.5 <= mhz <= cable["high"] * 1.05:
        return None
    return (cable["k1"] * math.sqrt(mhz) + cable["k2"] * mhz) * length / 100
