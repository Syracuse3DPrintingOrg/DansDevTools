"""Distances, bearings, the compass and how far a signal gets. Plain math, nothing asked of anybody.

Bearings are degrees clockwise from north. Heights are metres, distances
kilometres and frequencies MHz unless a name says otherwise.
"""

from __future__ import annotations

import functools
import math
import re
import time
from pathlib import Path

EARTH_KM = 6371.0088
BENT_KM = 8500.0           # the earth's radius to a radio wave, bent by ordinary air (four thirds)
POINTS = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")
WORDS = ("north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest")


def distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    a, b = math.radians(lat1), math.radians(lat2)
    h = math.sin((b - a) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(h)))


def bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    a, b, d = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    return math.degrees(math.atan2(math.sin(d) * math.cos(b),
                                   math.cos(a) * math.sin(b) - math.sin(a) * math.cos(b) * math.cos(d))) % 360


def box(lat: float, lon: float, km: float) -> tuple[float, float, float, float]:
    """west, south, east, north of a square that holds a circle."""
    up = math.degrees(km / EARTH_KM)
    side = up / max(0.05, math.cos(math.radians(min(89.0, abs(lat) + up))))
    return max(-180.0, lon - side), max(-85.0, lat - up), min(180.0, lon + side), min(85.0, lat + up)


def point_name(degrees: float) -> str:
    return POINTS[round(degrees / 22.5) % 16]


def point_word(degrees: float) -> str:
    return WORDS[round(degrees / 45) % 8]


def rounded(value: float) -> float:
    """A coordinate as it may leave the device: to a tenth of a degree, about 10 km."""
    return round(value, 1) + 0.0


# The compass ------------------------------------------------------------------------

@functools.lru_cache(1)
def _model() -> tuple[float, dict]:
    lines = (Path(__file__).parent / "bundled" / "WMM.COF").read_text().splitlines()
    rows = {}
    for line in lines[1:]:
        p = line.split()
        if len(p) == 6 and re.fullmatch(r"[0-9]{1,2}", p[0]):
            rows[int(p[0]), int(p[1])] = tuple(float(x) for x in p[2:])
    return float(lines[0].split()[0]), rows


def declination(lat: float, lon: float, when: float | None = None, height_km: float = 0.0) -> float:
    """How far a compass needle points east of true north here, from NOAA's World Magnetic Model."""
    epoch, rows = _model()
    now = time.time() if when is None else when
    year = 1970 + now / 31556952
    # The model is good for five years. After that its drift is not known, so it is held.
    t = max(-1.0, min(6.0, year - epoch))
    phi, lam = math.radians(max(-89.99, min(89.99, lat))), math.radians(lon)
    a, f = 6378.137, 1 / 298.257223563
    e2 = f * (2 - f)
    n_ = a / math.sqrt(1 - e2 * math.sin(phi) ** 2)
    p, z = (n_ + height_km) * math.cos(phi), (n_ * (1 - e2) + height_km) * math.sin(phi)
    r = math.hypot(p, z)
    gc = math.asin(z / r)             # latitude as seen from the earth's centre
    s, c = math.sin(gc), math.cos(gc)
    top = 12
    # Schmidt semi-normalised Legendre functions of sin(gc), and their slope.
    P = {(0, 0): 1.0}
    dP = {(0, 0): 0.0}
    for n in range(1, top + 1):
        for m in range(n + 1):
            if n == m:
                k = math.sqrt(1 - 1 / (2 * m)) if m > 1 else 1.0
                P[n, m] = k * c * P[n - 1, m - 1]
                dP[n, m] = k * (c * dP[n - 1, m - 1] - s * P[n - 1, m - 1])
            else:
                k1 = (2 * n - 1) / math.sqrt(n * n - m * m)
                k2 = math.sqrt(((n - 1) ** 2 - m * m) / (n * n - m * m)) if n > 1 else 0.0
                P[n, m] = k1 * s * P[n - 1, m] - k2 * P.get((n - 2, m), 0.0)
                dP[n, m] = k1 * (s * dP[n - 1, m] + c * P[n - 1, m]) - k2 * dP.get((n - 2, m), 0.0)
    x = y = zz = 0.0
    for (n, m), (g, h, gd, hd) in rows.items():
        g, h = g + t * gd, h + t * hd
        q = (6371.2 / r) ** (n + 2)
        cos_, sin_ = math.cos(m * lam), math.sin(m * lam)
        x -= q * (g * cos_ + h * sin_) * dP[n, m]
        y += q * m * (g * sin_ - h * cos_) * P[n, m] / c
        zz -= q * (n + 1) * (g * cos_ + h * sin_) * P[n, m]
    tilt = gc - phi
    north = x * math.cos(tilt) - zz * math.sin(tilt)
    return math.degrees(math.atan2(y, north))


# Signals ------------------------------------------------------------------------------

def free_space_loss(km: float, mhz: float) -> float:
    """dB between two antennas with nothing in the way."""
    return 32.45 + 20 * math.log10(max(km, 0.001)) + 20 * math.log10(max(mhz, 0.001))


def fresnel_radius(km: float, mhz: float, share: float = 0.5) -> float:
    """Metres of the first Fresnel zone's radius, share of the way along the path."""
    wave = 299.792458 / mhz
    return math.sqrt(wave * km * 1000 * share * (1 - share))


def bulge(km: float, share: float = 0.5) -> float:
    """Metres the earth rises between the two ends, share of the way along."""
    return km * km * share * (1 - share) / (2 * BENT_KM) * 1000


def horizon(height_m: float) -> float:
    """Kilometres to the radio horizon from this height over smooth ground."""
    return math.sqrt(2 * BENT_KM * max(0.0, height_m) / 1000)


def smooth_earth_loss(km: float, mhz: float, h1: float, h2: float) -> float:
    """dB lost to the curve of the earth on top of free space (ITU-R P.526, spherical earth, first term)."""
    h1, h2 = max(1.0, h1, h2), max(1.0, min(h1, h2))
    wave = 299.792458 / mhz

    def beyond(radius_km: float) -> float:
        x = 2.188 * mhz ** (1 / 3) * radius_km ** (-2 / 3) * km
        k = 0.36 * (radius_km * mhz) ** (-1 / 3) * ((22 - 1) ** 2 + (18000 * 0.003 / mhz) ** 2) ** -0.25
        floor = 2 + 20 * math.log10(k)

        def g(h: float) -> float:
            y = 9.575e-3 * mhz ** (2 / 3) * radius_km ** (-1 / 3) * h
            if y > 2:
                return 17.6 * math.sqrt(y - 1.1) - 5 * math.log10(y - 1.1) - 8
            return max(floor, 20 * math.log10(y + 0.1 * y ** 3))
        far = 11 + 10 * math.log10(x) - 17.6 * x if x >= 1.6 else -20 * math.log10(x) - 5.6488 * x ** 1.425
        return -(far + g(h1) + g(h2))

    if km >= horizon(h1) + horizon(h2):
        return max(0.0, beyond(BENT_KM))
    d, a = km * 1000, BENT_KM * 1000
    m = d * d / (4 * a * (h1 + h2))
    c = (h1 - h2) / (h1 + h2)
    inner = max(-1.0, min(1.0, 1.5 * c * math.sqrt(3 * m / (m + 1) ** 3)))
    b = 2 * math.sqrt((m + 1) / (3 * m)) * math.cos(math.pi / 3 + math.acos(inner) / 3)
    d1 = d / 2 * (1 + b)
    d2 = d - d1
    if d1 <= 0 or d2 <= 0:
        return 0.0
    clear = ((h1 - d1 * d1 / (2 * a)) * d2 + (h2 - d2 * d2 / (2 * a)) * d1) / d
    need = 0.552 * math.sqrt(d1 * d2 * wave / d)
    if clear > need:
        return 0.0
    edge = 0.5 * (km / (math.sqrt(h1 / 1000) + math.sqrt(h2 / 1000))) ** 2
    return max(0.0, (1 - clear / need) * beyond(edge))


def field(erp_kw: float, km: float, mhz: float, h1: float, h2: float) -> float:
    """Field strength in dBuV/m from a VHF or UHF transmitter over ordinary country.

    Smooth earth reads high once the path grazes the ground: hills and trees take
    more, and take more as the frequency goes up. That share is fitted to the FCC's
    service contours (47 CFR 73.211 and 73.622), which this meets within about 4 dB.
    """
    km = max(km, 0.05)
    earth = smooth_earth_loss(km, mhz, h1, h2)
    rough = max(0.0, 6.5 + 16 * math.log10(mhz / 98)) * min(1.0, earth / 15)
    return 106.92 + 10 * math.log10(max(erp_kw, 1e-6)) - 20 * math.log10(km) - earth - rough


def ground_wave(kw: float, km: float, mhz: float, conductivity: float = 0.008) -> float:
    """Field strength in dBuV/m of a medium wave station by day, over average ground (Sommerfeld and Norton)."""
    km = max(km, 0.1)
    p = math.pi * km * 1000 * mhz / 299.792458 / (18 * conductivity / mhz * 1000)
    shrink = (2 + 0.3 * p) / (2 + p + 0.6 * p * p)
    # The flat earth formula reads high past the distance where the ground curves away.
    past = max(0.0, km - 80 / mhz ** (1 / 3))
    curve = 0.1 * mhz ** (1 / 3) * past
    return 20 * math.log10(300 * math.sqrt(max(kw, 1e-6)) / km * shrink * 1000) - curve


def dbm(field_dbuv: float, mhz: float) -> float:
    """What a plain dipole hands a 50 ohm receiver in a field of this strength."""
    return field_dbuv - 20 * math.log10(mhz) - 75.1


# What a receiver needs, in dBuV/m, by kind of station. Strong is 20 dB over it.
NEEDS = {"fm": 48.0, "tv-low": 35.0, "tv-high": 36.0, "tv-uhf": 41.0, "am": 54.0, "wx": 26.0}


def grade(field_dbuv: float, need: float) -> str:
    over = field_dbuv - need
    return "strong" if over >= 20 else "good" if over >= 0 else "weak" if over >= -15 else "unlikely"


def path(km: float, mhz: float | None, far_m: float | None, near_m: float) -> dict:
    """The figures of one path, for a detail sheet: loss, Fresnel clearance and whether the far end is in view."""
    out: dict = {"km": round(km, 3)}
    if far_m is not None:
        reach = horizon(far_m) + horizon(near_m)
        out["reach_km"] = round(reach, 1)
        out["in_view"] = km <= reach
    if mhz:
        radius = fresnel_radius(km, mhz)
        out["loss_db"] = round(free_space_loss(km, mhz), 1)
        out["fresnel_m"] = round(radius, 1)
        out["clear_m"] = round(0.6 * radius + bulge(km), 1)     # how high the middle of the path must be
        if far_m is not None:
            out["earth_db"] = round(smooth_earth_loss(max(km, 0.05), mhz, far_m, near_m), 1)
    return out
