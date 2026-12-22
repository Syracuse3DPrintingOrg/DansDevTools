import math

import pytest

from ddt_map import geo


def test_distance_and_bearing():
    assert geo.distance(40, -100, 41, -100) == pytest.approx(111.2, abs=0.1)
    assert geo.bearing(40, -100, 41, -100) == pytest.approx(0)
    assert geo.bearing(0, 0, 0, 5) == pytest.approx(90)
    assert geo.bearing(0, 179.5, 0, -179.5) == pytest.approx(90)      # over the date line, not round the world
    assert geo.distance(0, 179.5, 0, -179.5) == pytest.approx(111.2, abs=0.1)
    assert geo.point_name(359) == "N" and geo.point_word(130) == "southeast"


def test_a_place_is_rounded_before_it_leaves():
    assert (geo.rounded(40.12345), geo.rounded(-100.54321), geo.rounded(-0.02)) == (40.1, -100.5, 0.0)
    assert str(geo.rounded(-0.02)) == "0.0"


# Year, height in km, latitude, longitude, declination: from WMM2025_TestValues.txt, which comes with the model.
@pytest.mark.parametrize("year, high, lat, lon, east", [(2025.0, 28, 89, -121, -99.77)])
def test_declination_matches_the_models_own_test_values(year, high, lat, lon, east):
    assert geo.declination(lat, lon, (year - 1970) * 31556952, high) == pytest.approx(east, abs=0.006)


def test_declination_across_the_model():
    # The rest of that file, a handful from each year and part of the world.
    for year, high, lat, lon, east in TEST_VALUES:
        assert geo.declination(lat, lon, (year - 1970) * 31556952, high) == pytest.approx(east, abs=0.006)


def test_free_space_loss_and_fresnel():
    assert geo.free_space_loss(1, 1000) == pytest.approx(92.45, abs=0.01)
    assert geo.free_space_loss(20, 1000) - geo.free_space_loss(10, 1000) == pytest.approx(6.02, abs=0.01)
    assert geo.fresnel_radius(10, 2400) == pytest.approx(17.67, abs=0.05)         # the figure in every Wi-Fi bridge guide
    assert geo.horizon(100) + geo.horizon(100) == pytest.approx(82.5, abs=0.1)


# Power in kW, antenna height in m, frequency, distance in km, and the field the FCC says is met there, in dBuV/m
# (47 CFR 73.211 class contours; 73.622 for TV, which is for 90 % of the time and so may read higher here).
@pytest.mark.parametrize("kw, high, mhz, km, field, slack", [
    (6, 100, 98, 28.3, 60, 3), (25, 100, 98, 44.7, 57, 3), (50, 150, 98, 65.1, 54, 4), (100, 299, 98, 72.3, 60, 3), (100, 600, 98, 91.8, 60, 3), (1000, 300, 600, 99, 41, 8)])
def test_field_strength_agrees_with_the_fccs_contours(kw, high, mhz, km, field, slack):
    assert geo.field(kw, km, mhz, high, 9.1) == pytest.approx(field, abs=slack)


def test_the_field_only_falls_with_distance_and_rises_with_height():
    last = 1e9
    for km in range(1, 300, 3):
        now = geo.field(10, km, 98, 200, 5)
        assert now < last + 0.01 and math.isfinite(now)
        last = now
    assert geo.field(10, 60, 98, 200, 30) > geo.field(10, 60, 98, 200, 3)


def test_medium_wave_over_the_ground():
    assert geo.ground_wave(1, 1, 0.6) == pytest.approx(109.5, abs=0.5)            # 300 mV/m a kilometre from a kilowatt
    assert geo.ground_wave(1, 80, 0.55) > geo.ground_wave(1, 80, 1.6) + 10        # the low end carries much further


def test_path_says_when_the_far_end_is_over_the_horizon():
    near, far = geo.path(20, 162.4, 100, 5), geo.path(90, 162.4, 100, 5)
    assert near["in_view"] and not far["in_view"] and far["earth_db"] > near["earth_db"]
    assert "loss_db" not in geo.path(20, None, None, 5)


TEST_VALUES = [
    (2025.0, 28, 89, -121, -99.77),
    (2025.0, 18, 0, 21, 1.29),
    (2025.5, 44, 33, -118, 11.10),
    (2026.0, 82, -64, 87, -81.74),
    (2026.5, 12, -79, 115, -137.58),
    (2027.0, 44, -43, -111, 24.31),
    (2027.5, 60, 27, 65, 1.85),
    (2028.0, 86, -85, -79, 41.09),
    (2028.5, 39, -65, -88, 29.45),
    (2029.0, 95, -70, 42, -55.06),
    (2029.5, 31, 13, -132, 9.04),
    (2029.5, 77, -18, 138, 4.45),
]
