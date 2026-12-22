"""What is overhead: satellites, the sun and the moon.

Satellites come from CelesTrak's element sets through SGP4 (the sgp4 package).
The sun is NOAA's solar calculator and the moon is Meeus chapter 47 cut short,
which is good to about a twentieth of a degree: an antenna or an eye needs no
better. Azimuth is clockwise from true north, elevation above a flat horizon.
"""

from __future__ import annotations

import csv
import io
import math
import re

from sgp4 import omm
from sgp4.api import Satrec


LIGHT = 299792.458                 # km/s
FLAT = 1 / 298.257223563
WIDE = 6378.137
SPIN = 7.292115e-5                 # rad/s
sind, cosd = (lambda d: math.sin(math.radians(d))), (lambda d: math.cos(math.radians(d)))

# What is worth listening for, and where. Checked in December 2026 against the
# SatNOGS database (CC BY-SA 4.0) and what its stations had heard that month. NOAA 15, 18
# and 19 are left out: they still fly, but their picture downlinks were switched off in 2025.
#   freqs: (MHz, what it is, how it is sent, uplink MHz or None, note)
SATELLITES = [
    {"id": 25544, "name": "ISS", "kind": "station", "about": "The space station. Voice, packet and pictures on the amateur bands.",
     "freqs": [(437.800, "Voice repeater", "FM", 145.990, "67 Hz tone up"), (145.825, "Packet (APRS)", "FM 1200 baud", 145.825, ""),
               (145.800, "Crew voice and pictures", "FM, SSTV", None, "On announced dates")]},
    {"id": 57166, "name": "METEOR-M2 3", "kind": "weather", "about": "Weather pictures as it passes, in colour.",
     "freqs": [(137.900, "Pictures (LRPT)", "QPSK 72k", None, "137.1 MHz is the spare"), (1700.0, "Full pictures (HRPT)", "Needs a dish", None, "")]},
    {"id": 59051, "name": "METEOR-M2 4", "kind": "weather", "about": "Weather pictures as it passes, in colour.",
     "freqs": [(137.900, "Pictures (LRPT)", "QPSK 72k", None, "137.1 MHz is the spare"), (1700.0, "Full pictures (HRPT)", "Needs a dish", None, "")]},
    {"id": 38771, "name": "MetOp-B", "kind": "weather", "about": "European weather satellite. Needs a dish that follows it.",
     "freqs": [(1701.3, "Full pictures (AHRPT)", "Needs a dish", None, "")]},
    {"id": 43689, "name": "MetOp-C", "kind": "weather", "about": "European weather satellite. Needs a dish that follows it.",
     "freqs": [(1701.3, "Full pictures (AHRPT)", "Needs a dish", None, "")]},
    {"id": 27607, "name": "SO-50", "kind": "amateur", "about": "Voice repeater.",
     "freqs": [(436.795, "Voice repeater", "FM", 145.850, "67 Hz tone up")]},
    {"id": 61781, "name": "AO-123", "kind": "amateur", "about": "Voice repeater and pictures.",
     "freqs": [(435.400, "Voice repeater", "FM", 145.850, "Switched on by schedule"), (436.210, "Pictures", "BPSK 9600", None, "")]},
    {"id": 43017, "name": "AO-91", "kind": "amateur", "about": "Voice repeater, only while the sun is on it.",
     "freqs": [(145.960, "Voice repeater", "FM", 435.250, "Works in daylight only")]},
    {"id": 43678, "name": "PO-101", "kind": "amateur", "about": "Voice repeater, on some days.",
     "freqs": [(145.900, "Voice repeater", "FM", 437.500, "Switched on by schedule")]},
    {"id": 44909, "name": "RS-44", "kind": "amateur", "about": "Wide band for voice and Morse, high up, with long passes.",
     "freqs": [(435.605, "Beacon", "Morse", None, ""), (435.640, "Voice and Morse", "SSB, CW", 145.965, "435.610 to 435.670")]},
    {"id": 43803, "name": "JO-97", "kind": "amateur", "about": "Band for voice and Morse.",
     "freqs": [(145.865, "Voice and Morse", "SSB, CW", 435.110, "145.855 to 145.875"), (145.840, "Telemetry", "BPSK 1200", None, "")]},
    {"id": 24278, "name": "FO-29", "kind": "amateur", "about": "Band for voice and Morse, while the sun is on it.",
     "freqs": [(435.795, "Beacon", "Morse", None, ""), (435.850, "Voice and Morse", "SSB, CW", 145.950, "435.800 to 435.900")]},
    {"id": 39444, "name": "AO-73", "kind": "amateur", "about": "Telemetry, and a band for voice at times.",
     "freqs": [(145.935, "Telemetry", "BPSK 1200", None, ""), (145.960, "Voice and Morse", "SSB, CW", 435.140, "145.950 to 145.970")]},
    {"id": 7530, "name": "AO-7", "kind": "amateur", "about": "Flying since 1974, and still heard while the sun is on it.",
     "freqs": [(145.9775, "Beacon", "Morse", None, ""), (145.950, "Voice and Morse", "SSB, CW", 432.150, "Mode B"), (29.450, "Voice and Morse", "SSB, CW", 145.900, "Mode A")]},
    {"id": 59112, "name": "SONATE-2", "kind": "amateur", "about": "Pictures and packet from a student satellite.",
     "freqs": [(145.880, "Pictures", "SSTV", None, "On announced dates"), (145.825, "Packet (APRS)", "FM 1200 baud", 145.825, ""), (437.025, "Telemetry", "GMSK 9600", None, "")]},
    {"id": 40908, "name": "LilacSat-2", "kind": "amateur", "about": "Telemetry and packet.",
     "freqs": [(437.200, "Telemetry", "BPSK 9600", None, ""), (144.390, "Packet (APRS)", "FM 1200 baud", 144.390, "")]},
    {"id": 60133, "name": "GOES-19 (East)", "kind": "fixed", "about": "Whole earth pictures. It stays in one spot of the sky.",
     "freqs": [(1694.1, "Pictures (HRIT)", "BPSK, needs a dish", None, "")]},
    {"id": 51850, "name": "GOES-18 (West)", "kind": "fixed", "about": "Whole earth pictures. It stays in one spot of the sky.",
     "freqs": [(1694.1, "Pictures (HRIT)", "BPSK, needs a dish", None, "")]},
    {"id": 43700, "name": "QO-100", "kind": "fixed", "about": "Amateur relay over Africa. It stays in one spot of the sky.",
     "freqs": [(10489.750, "Voice and Morse", "SSB, CW, needs a dish", 2400.250, "")]},
]
BY_ID = {s["id"]: s for s in SATELLITES}
GROUPS = ("weather", "amateur")            # the ISS and QO-100 are in amateur


def parse_elements(text: str) -> dict[int, dict]:
    """The element sets of the satellites above, from CelesTrak's CSV."""
    out = {}
    for row in csv.DictReader(io.StringIO(text)):
        number = str(row.get("NORAD_CAT_ID", ""))
        if re.fullmatch(r"[0-9]{1,9}", number) and int(number) in BY_ID:
            try:
                build(row)
            except (KeyError, ValueError, TypeError):
                continue
            out[int(number)] = {k: str(v)[:80] for k, v in row.items() if k and v is not None}
    return out


def build(row: dict) -> Satrec:
    sat = Satrec()
    omm.initialize(sat, {**row, "CLASSIFICATION_TYPE": row.get("CLASSIFICATION_TYPE") or "U"})
    if sat.sgp4(sat.jdsatepoch, sat.jdsatepochF)[0]:
        raise ValueError("the elements do not describe an orbit")
    return sat


def epoch(sat: Satrec) -> float:
    return (sat.jdsatepoch - 2440587.5 + sat.jdsatepochF) * 86400


# Turning the sky -------------------------------------------------------------------------

def sidereal(t: float) -> float:
    """Greenwich mean sidereal time in degrees."""
    d = t / 86400 + 2440587.5 - 2451545
    c = d / 36525
    return (280.46061837 + 360.98564736629 * d + 0.000387933 * c * c - c ** 3 / 38710000) % 360


class Here:
    """An observer, with what every look needs worked out once."""

    def __init__(self, lat: float, lon: float, height_m: float = 0.0) -> None:
        self.lat, self.lon = lat, lon
        s, c = sind(lat), cosd(lat)
        e2 = FLAT * (2 - FLAT)
        n = WIDE / math.sqrt(1 - e2 * s * s)
        h = height_m / 1000
        self.at = ((n + h) * c * cosd(lon), (n + h) * c * sind(lon), (n * (1 - e2) + h) * s)
        self.up = (c * cosd(lon), c * sind(lon), s)
        self.east = (-sind(lon), cosd(lon), 0.0)
        self.north = (-s * cosd(lon), -s * sind(lon), c)

    def look(self, spot: tuple) -> tuple[float, float, float]:
        """Azimuth, elevation and distance of a point given in earth-fixed kilometres."""
        d = [spot[i] - self.at[i] for i in range(3)]
        far = math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2)
        e, n, u = (sum(d[i] * v[i] for i in range(3)) for v in (self.east, self.north, self.up))
        return math.degrees(math.atan2(e, n)) % 360, math.degrees(math.asin(max(-1.0, min(1.0, u / far)))), far


def fixed(spot, t: float) -> tuple[float, float, float]:
    """From the frame SGP4 answers in to one that turns with the earth."""
    g = sidereal(t)
    c, s = cosd(g), sind(g)
    return c * spot[0] + s * spot[1], -s * spot[0] + c * spot[1], spot[2]


def ground(spot: tuple) -> tuple[float, float, float]:
    """Latitude, longitude and height in km under a point."""
    x, y, z = spot
    p, e2 = math.hypot(x, y), FLAT * (2 - FLAT)
    lat = math.atan2(z, p * (1 - e2))
    for _ in range(4):
        n = WIDE / math.sqrt(1 - e2 * math.sin(lat) ** 2)
        lat = math.atan2(z + e2 * n * math.sin(lat), p)
    n = WIDE / math.sqrt(1 - e2 * math.sin(lat) ** 2)
    high = p / math.cos(lat) - n if abs(math.degrees(lat)) < 89 else abs(z) - n * (1 - e2)
    return math.degrees(lat), math.degrees(math.atan2(y, x)), high


def place(sat: Satrec, t: float) -> tuple | None:
    """Where it is, in earth-fixed kilometres, or None when the elements no longer say."""
    whole = math.floor(t / 86400)
    wrong, spot, _ = sat.sgp4(whole + 2440587.5, t / 86400 - whole)
    return None if wrong else fixed(spot, t)


def state(sat: Satrec, here: Here, t: float) -> dict | None:
    a, b = place(sat, t), place(sat, t + 1)
    if a is None or b is None:
        return None
    az, el, far = here.look(a)
    lat, lon, high = ground(a)
    return {"az": round(az, 1), "el": round(el, 1), "km": round(far), "speed": round(here.look(b)[2] - far, 3), "lat": round(lat, 3),
            "lon": round(lon, 3), "high": round(high), "lit": lit(a, t)}


def track(sat: Satrec, start: float, seconds: float, step: float = 30) -> list[list[float]]:
    """[[time, latitude, longitude, height]] for the line on the map."""
    out = []
    for i in range(int(seconds / step) + 1):
        spot = place(sat, start + i * step)
        if spot:
            lat, lon, high = ground(spot)
            out.append([round(start + i * step), round(lat, 3), round(lon, 3), round(high)])
    return out


def passes(sat: Satrec, here: Here, start: float, hours: float = 48, lowest: float = 10) -> list[dict]:
    """Every pass that climbs to lowest degrees or more. One already under way is given from its rise."""
    def el(t: float) -> float:
        spot = place(sat, t)
        return here.look(spot)[1] if spot else -90.0

    def cross(lo: float, hi: float) -> float:       # when it goes through the horizon, to a second
        up = el(hi) > 0
        while hi - lo > 0.5:
            mid = (lo + hi) / 2
            lo, hi = (lo, mid) if (el(mid) > 0) == up else (mid, hi)
        return hi

    out: list[dict] = []
    t, end = start, start + hours * 3600
    if el(t) > 0:                                    # go back to where this one rose
        while el(t) > 0 and start - t < 7200:
            t -= 60
        if start - t >= 7200:
            return []                                # it never sets
    was, last = el(t), t
    while t < end and len(out) < 60:
        # Far under the horizon it takes a while to come up, so look less often.
        t = last + (30 if was > -4 else min(600.0, -was * 8))
        now = el(t)
        if was <= 0 < now:
            rise = cross(last, t)
            peak, top, u, gone = rise, 0.0, t, now
            while gone > 0 and u - rise < 14400:
                if gone > top:
                    peak, top = u, gone
                u += 20
                gone = el(u)
            fall = cross(u - 20, u)
            a, b = max(rise, peak - 20), min(fall, peak + 20)
            while b - a > 0.5:
                m1, m2 = a + (b - a) / 3, b - (b - a) / 3
                a, b = (m1, b) if el(m1) < el(m2) else (a, m2)
            peak = (a + b) / 2
            top = el(peak)
            if top >= lowest and fall > start:
                spots = [place(sat, x) for x in (rise, peak, fall)]
                if None not in spots:
                    dark = sun(here.lat, here.lon, peak)["el"] < -4
                    out.append({"rise": round(rise), "peak": round(peak), "set": round(fall), "el": round(top, 1),
                                "az": [round(here.look(s)[0]) for s in spots], "lit": lit(spots[1], peak), "seen": dark and lit(spots[1], peak)})
            t, now = u, gone
        was, last = now, t
    return out


def path(sat: Satrec, here: Here, rise: float, fall: float, points: int = 40) -> list[list[float]]:
    """[[time, azimuth, elevation]] across a pass, for the sky plot."""
    out = []
    for i in range(points + 1):
        t = rise + (fall - rise) * i / points
        spot = place(sat, t)
        if spot:
            az, el, _ = here.look(spot)
            out.append([round(t), round(az, 1), round(max(0.0, el), 1)])
    return out


def doppler(mhz: float, km_per_s: float) -> float:
    """How far off its frequency it is heard, in kHz. Coming nearer is up."""
    return round(-mhz * 1000 * km_per_s / LIGHT, 2)


# The sun and the moon -----------------------------------------------------------------------

def _sun(t: float) -> tuple[float, float, float, float]:
    """Apparent longitude, obliquity, declination and equation of time (NOAA's solar calculator)."""
    c = (t / 86400 + 2440587.5 - 2451545) / 36525
    l0 = (280.46646 + c * (36000.76983 + c * 0.0003032)) % 360
    m = 357.52911 + c * (35999.05029 - 0.0001537 * c)
    e = 0.016708634 - c * (0.000042037 + 0.0000001267 * c)
    centre = sind(m) * (1.914602 - c * (0.004817 + 0.000014 * c)) + sind(2 * m) * (0.019993 - 0.000101 * c) + sind(3 * m) * 0.000289
    lon = l0 + centre - 0.00569 - 0.00478 * sind(125.04 - 1934.136 * c)
    tilt = 23 + (26 + (21.448 - c * (46.815 + c * (0.00059 - c * 0.001813))) / 60) / 60 + 0.00256 * cosd(125.04 - 1934.136 * c)
    dec = math.degrees(math.asin(sind(tilt) * sind(lon)))
    y = math.tan(math.radians(tilt / 2)) ** 2
    eot = 4 * math.degrees(y * sind(2 * l0) - 2 * e * sind(m) + 4 * e * y * sind(m) * cosd(2 * l0) - 0.5 * y * y * sind(4 * l0) - 1.25 * e * e * sind(2 * m))
    return lon % 360, tilt, dec, eot


def _bend(el: float) -> float:
    """What the air adds to a low elevation, in degrees."""
    if el > 85:
        return 0.0
    tan = math.tan(math.radians(el))
    if el > 5:
        a = 58.1 / tan - 0.07 / tan ** 3 + 0.000086 / tan ** 5
    elif el > -0.575:
        a = 1735 + el * (-518.2 + el * (103.4 + el * (-12.79 + el * 0.711)))
    else:
        a = -20.772 / tan
    return a / 3600


def _altaz(lat: float, hour: float, dec: float) -> tuple[float, float]:
    az = math.degrees(math.atan2(sind(hour), cosd(hour) * sind(lat) - math.tan(math.radians(dec)) * cosd(lat))) + 180
    el = math.degrees(math.asin(max(-1.0, min(1.0, sind(lat) * sind(dec) + cosd(lat) * cosd(dec) * cosd(hour)))))
    return az % 360, el


def sun(lat: float, lon: float, t: float) -> dict:
    _, _, dec, eot = _sun(t)
    hour = ((t % 86400) / 60 + eot + 4 * lon) % 1440 / 4 - 180
    az, el = _altaz(lat, hour, dec)
    return {"az": round(az, 4), "el": round(el + _bend(el), 4)}


MOON_LON = ((0, 0, 1, 0, 6288774, -20905355), (2, 0, -1, 0, 1274027, -3699111), (2, 0, 0, 0, 658314, -2955968), (0, 0, 2, 0, 213618, -569925),
            (0, 1, 0, 0, -185116, 48888), (0, 0, 0, 2, -114332, -3149), (2, 0, -2, 0, 58793, 246158), (2, -1, -1, 0, 57066, -152138),
            (2, 0, 1, 0, 53322, -170733), (2, -1, 0, 0, 45758, -204586), (0, 1, -1, 0, -40923, -129620), (1, 0, 0, 0, -34720, 108743),
            (0, 1, 1, 0, -30383, 104755), (2, 0, 0, -2, 15327, 10321), (0, 0, 1, 2, -12528, 0), (0, 0, 1, -2, 10980, 79661),
            (4, 0, -1, 0, 10675, -34782), (0, 0, 3, 0, 10034, -23210), (4, 0, -2, 0, 8548, -21636), (2, 1, -1, 0, -7888, 24208),
            (2, 1, 0, 0, -6766, 30824), (1, 0, -1, 0, -5163, -8379), (1, 1, 0, 0, 4987, -16675), (2, -1, 1, 0, 4036, -12831),
            (2, 0, 2, 0, 3994, -10445), (4, 0, 0, 0, 3861, -11650), (2, 0, -3, 0, 3665, 14403))
MOON_LAT = ((0, 0, 0, 1, 5128122), (0, 0, 1, 1, 280602), (0, 0, 1, -1, 277693), (2, 0, 0, -1, 173237), (2, 0, -1, 1, 55413), (2, 0, -1, -1, 46271),
            (2, 0, 0, 1, 32573), (0, 0, 2, 1, 17198), (2, 0, 1, -1, 9266), (0, 0, 2, -1, 8822), (2, -1, 0, -1, 8216), (2, 0, -2, -1, 4324),
            (2, 0, 1, 1, 4200), (2, 1, 0, -1, -3359))


def moon_at(t: float) -> tuple[float, float, float]:
    """The moon's ecliptic longitude and latitude, and its distance in km."""
    c = (t + 69 - 946728000) / 86400 / 36525         # 69 s from clock time to the time orbits are worked out in
    l_ = 218.3164477 + 481267.88123421 * c - 0.0015786 * c * c
    d = 297.8501921 + 445267.1114034 * c - 0.0018819 * c * c
    m = 357.5291092 + 35999.0502909 * c
    mm = 134.9633964 + 477198.8675055 * c + 0.0087414 * c * c
    f = 93.272095 + 483202.0175233 * c - 0.0036539 * c * c
    e = 1 - 0.002516 * c
    a1, a2, a3 = 119.75 + 131.849 * c, 53.09 + 479264.29 * c, 313.45 + 481266.484 * c
    lon = 3958 * sind(a1) + 1962 * sind(l_ - f) + 318 * sind(a2)
    lat = -2235 * sind(l_) + 382 * sind(a3) + 175 * sind(a1 - f) + 175 * sind(a1 + f) + 127 * sind(l_ - mm) - 115 * sind(l_ + mm)
    far = 0.0
    for i, j, k, n, s, r in MOON_LON:
        w = i * d + j * m + k * mm + n * f
        lon += s * e ** abs(j) * sind(w)
        far += r * e ** abs(j) * cosd(w)
    for i, j, k, n, s in MOON_LAT:
        lat += s * e ** abs(j) * sind(i * d + j * m + k * mm + n * f)
    return (l_ + lon / 1e6) % 360, lat / 1e6, 385000.56 + far / 1000


def moon(lat: float, lon: float, t: float) -> dict:
    a, b, far = moon_at(t)
    s_lon, tilt, _, _ = _sun(t)
    ra = math.degrees(math.atan2(sind(a) * cosd(tilt) - math.tan(math.radians(b)) * sind(tilt), cosd(a)))
    dec = math.degrees(math.asin(sind(b) * cosd(tilt) + cosd(b) * sind(tilt) * sind(a)))
    az, el = _altaz(lat, sidereal(t) + lon - ra, dec)
    el -= math.degrees(math.asin(6371 / far)) * cosd(el)       # it is near enough that standing on the surface matters
    ahead = (a - s_lon) % 360
    names = ("New Moon", "Waxing Crescent", "First Quarter", "Waxing Gibbous", "Full Moon", "Waning Gibbous", "Last Quarter", "Waning Crescent")
    # The four named days take a day either side; the shapes between them take the rest.
    quarter = round(ahead / 90) % 4
    near = abs((ahead - quarter * 90 + 180) % 360 - 180) < 7
    name = names[quarter * 2] if near else names[int(ahead // 90) * 2 + 1]
    return {"az": round(az, 2), "el": round(el + _bend(el), 2), "km": round(far), "lit": round((1 - cosd(ahead)) / 2 * 100), "phase": name, "age": round(ahead)}


def lit(spot: tuple, t: float) -> bool:
    """Whether the sun shines on a point in earth-fixed kilometres."""
    lon, tilt, _, _ = _sun(t)
    s = fixed((cosd(lon), sind(lon) * cosd(tilt), sind(lon) * sind(tilt)), t)
    along = sum(spot[i] * s[i] for i in range(3))
    return along > 0 or math.sqrt(max(0.0, sum(v * v for v in spot) - along * along)) > 6371


def rises(where, start: float, level: float = 0.0, hours: float = 24) -> dict:
    """When where(t), an elevation, next goes up and down through level."""
    out: dict = {"rise": None, "set": None}
    t, was = start, where(start)
    while t < start + hours * 3600 and None in out.values():
        now = where(t + 600)
        if (was < level) != (now < level):
            lo, hi = t, t + 600
            while hi - lo > 5:
                mid = (lo + hi) / 2
                lo, hi = (mid, hi) if (where(mid) < level) == (was < level) else (lo, mid)
            key = "rise" if was < level else "set"
            out[key] = out[key] or round(hi)
        t, was = t + 600, now
    return out


def almanac(lat: float, lon: float, t: float) -> dict:
    s, m = sun(lat, lon, t), moon(lat, lon, t)
    # The top edge of the sun and moon, seen through the air: half their width under the horizon.
    s.update(rises(lambda x: sun(lat, lon, x)["el"], t, -0.27))
    m.update(rises(lambda x: moon(lat, lon, x)["el"], t, -0.26, 25))
    s["dusk"] = rises(lambda x: sun(lat, lon, x)["el"], t, -6)["set"]
    return {"sun": s, "moon": m}


def beside(target: float, az: float) -> str:
    """Which way to turn from one bearing to another, in words."""
    turn = (target - az + 180) % 360 - 180
    return "straight at it" if abs(turn) < 1.5 else f"{abs(turn):.0f} degrees to the {'right' if turn > 0 else 'left'}"


