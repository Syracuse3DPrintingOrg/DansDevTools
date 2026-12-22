import calendar

import pytest

from ddt_map import orbits

# Element sets as CelesTrak wrote them on 21 December 2026.
ELEMENTS = """OBJECT_NAME,OBJECT_ID,EPOCH,MEAN_MOTION,ECCENTRICITY,INCLINATION,RA_OF_ASC_NODE,ARG_OF_PERICENTER,MEAN_ANOMALY,EPHEMERIS_TYPE,CLASSIFICATION_TYPE,NORAD_CAT_ID,ELEMENT_SET_NO,REV_AT_EPOCH,BSTAR,MEAN_MOTION_DOT,MEAN_MOTION_DDOT
ISS (ZARYA),1998-067A,2026-12-21T23:06:47.796480,15.49944934,.00068542,51.6326,90.7088,153.8566,206.2770,0,U,25544,999,60086,.76697021E-4,.3915E-4,0
GOES 19,2024-119A,2026-12-21T22:50:34.895328,1.00271334,.00011945,0.0453,152.8420,156.3263,48.8169,0,U,60133,999,884,0,-.226E-5,0
BAD THING,1998-067Z,2026-12-21T23:06:47.796480,not a number,0,0,0,0,0,0,U,57166,999,1,0,0,0
UNKNOWN,2000-001A,2026-12-21T23:06:47.796480,15.4,.0006,51.6,90.7,153.8,206.2,0,U,99999,999,60086,.76E-4,.39E-4,0
"""


def when(*parts):
    return calendar.timegm((*parts, 0, 0, 0)[:6])


# NOAA's own spreadsheet: 21 June 2010, 40 north, 105 west. The last row is low enough for the air to bend it.
@pytest.mark.parametrize("hour, az, el", [(13, 71.3721272242721, 14.5538438427532), (19, 178.533230037881, 73.4384793439627), (12, 62.43193124015926, 4.122732654774856)])
def test_the_sun(hour, az, el):
    got = orbits.sun(40, -105, when(2010, 6, 21, hour))
    assert got["az"] == pytest.approx(az, abs=1e-3) and got["el"] == pytest.approx(el, abs=1e-3)


def test_the_moon():
    # Meeus, example 47.a: 12 April 1992, 0 h dynamical time.
    lon, lat, km = orbits.moon_at(when(1992, 4, 12) - 69)
    assert lon == pytest.approx(133.162655, abs=0.01) and lat == pytest.approx(-3.229126, abs=0.01) and km == pytest.approx(368409.7, abs=60)
    # Full on 3 January 2026, new on 18 January.
    assert orbits.moon(40, -100, when(2026, 1, 3, 10))["phase"] == "Full Moon" and orbits.moon(40, -100, when(2026, 1, 18, 20))["lit"] == 0


def test_rises_and_sets_of_the_sun():
    # The US Naval Observatory gives 5:31 and 20:32 mountain daylight time here.
    day = orbits.rises(lambda t: orbits.sun(40, -105, t)["el"], when(2010, 6, 21, 8), -0.27)
    assert day["rise"] == pytest.approx(when(2010, 6, 21, 11, 32), abs=120) and day["set"] == pytest.approx(when(2010, 6, 22, 2, 32), abs=120)
    # In the far north in June it does neither.
    assert orbits.rises(lambda t: orbits.sun(75, 0, t)["el"], when(2010, 6, 21), -0.27) == {"rise": None, "set": None}


def test_elements_are_read_and_rubbish_is_left_out():
    got = orbits.parse_elements(ELEMENTS)
    assert sorted(got) == [25544, 60133]
    assert orbits.parse_elements("<html>busy</html>") == {}


def test_passes_agree_with_skyfield():
    sat, here = orbits.build(orbits.parse_elements(ELEMENTS)[25544]), orbits.Here(40.0, -100.0, 800)
    got = orbits.passes(sat, here, START, 24)
    assert len(got) == len(PASSES)
    for p, (rise, peak, fall, high, az) in zip(got, PASSES):
        assert (p["rise"], p["peak"], p["set"]) == pytest.approx((rise, peak, fall), abs=2)
        assert p["el"] == pytest.approx(high, abs=0.1) and p["az"][0] == pytest.approx(az, abs=1)
    # A pass that has begun is still given, from its rise.
    under = orbits.passes(sat, here, PASSES[0][1], 6)
    assert under[0]["rise"] == pytest.approx(PASSES[0][0], abs=2)


def test_where_it_is_and_how_fast():
    sat, here = orbits.build(orbits.parse_elements(ELEMENTS)[25544]), orbits.Here(40.0, -100.0, 800)
    now = orbits.state(sat, here, START)
    assert (now["az"], now["el"]) == pytest.approx(STATE[:2], abs=0.1) and now["km"] == pytest.approx(STATE[2], abs=3)
    assert (now["lat"], now["lon"]) == pytest.approx(STATE[3:5], abs=0.02) and now["high"] == pytest.approx(STATE[5], abs=2)
    first = orbits.passes(sat, here, START, 24)[0]
    assert orbits.state(sat, here, first["rise"])["speed"] < -5 < 5 < orbits.state(sat, here, first["set"])["speed"]
    assert orbits.doppler(437.8, -7) == pytest.approx(10.22, abs=0.01)       # nearer sounds higher
    line = orbits.track(sat, START, 600)
    assert len(line) == 21 and all(-52 < p[1] < 52 for p in line)
    path = orbits.path(sat, here, first["rise"], first["set"])
    assert path[0][2] == pytest.approx(0, abs=0.2) and max(p[2] for p in path) == pytest.approx(first["el"], abs=0.5)


def test_a_fixed_satellite_has_no_passes_and_stays_put():
    sat, here = orbits.build(orbits.parse_elements(ELEMENTS)[60133]), orbits.Here(40.0, -100.0, 800)
    assert orbits.passes(sat, here, START, 24) == []
    a, b = orbits.state(sat, here, START), orbits.state(sat, here, START + 40000)
    assert a["az"] == pytest.approx(b["az"], abs=0.5) and a["el"] == pytest.approx(b["el"], abs=0.5) and a["el"] > 30


def test_turning_from_the_sun():
    assert orbits.beside(200, 180) == "20 degrees to the right" and orbits.beside(350, 10) == "20 degrees to the left" and orbits.beside(90, 90.4) == "straight at it"


def test_every_satellite_is_written_out_in_full():
    ids = [s["id"] for s in orbits.SATELLITES]
    assert len(ids) == len(set(ids)) and not {25338, 28654, 33591} & set(ids)      # NOAA 15, 18 and 19 send no pictures now
    for s in orbits.SATELLITES:
        assert s["kind"] in ("station", "weather", "amateur", "fixed") and s["freqs"] and all(len(f) == 5 and f[0] > 20 for f in s["freqs"])


# From Skyfield with the same elements: rise, peak, set, degrees high, bearing of the rise.
START = 1797897600
PASSES = [
    (1797928274.3, 1797928589.9, 1797928906.4, 34.41, 211.6),
    (1797934081.2, 1797934396.1, 1797934711.5, 29.44, 257.5),
    (1797939975.4, 1797940251.2, 1797940526.7, 12.21, 294.0),
    (1797945840.5, 1797946124.0, 1797946406.3, 13.86, 312.1),
    (1797951646.6, 1797951968.8, 1797952288.3, 44.1, 310.7),
    (1797957464.4, 1797957760.8, 1797958055.1, 19.73, 294.3),
]
STATE = (237.0, -40.05, 8815.2, -20.65, -162.781, 419.7)
