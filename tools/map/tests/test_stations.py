import pytest

from conftest import HERE, am_line, fm_line, tower_zip, tv_line
from ddt_map import geo, net, stations


def test_fm_rows():
    text = "\n".join([fm_line(), fm_line("KBBB", "101.1", kw="6.", fac="2", status="CP"), fm_line("K250AA", "97.9", "FX", kw="0.25", fac="3"),
                      fm_line("KAAA", service="FS", kw="1.", fac="1"), fm_line("KCCC", fac="4", country="ZZ"), "<html>noise</html>", fm_line("KDDD", kw="", fac="5"),
                      fm_line("KEEE", fac="6", lat=("", "", ""))])
    got = {r["call"]: r for r in stations.parse_query("fm", text)}
    assert sorted(got) == ["K250AA", "KAAA"]           # licensed and complete; not a permit, a spare transmitter or half a row
    a = got["KAAA"]
    assert (a["mhz"], a["kw"], a["haat"], a["agl"], a["amsl"], a["lat"], a["lon"]) == (98.5, 50, 150, 120, 900, 40.0, -100.5)
    assert a["city"] == "North Platte" and got["K250AA"]["service"] == "Translator"


def test_a_licence_stands_over_a_temporary_authority():
    both = [fm_line(kw="50."), fm_line(kw="10.", status="STA")]
    for rows in (both, both[::-1]):
        got = stations.parse_query("fm", "\n".join(rows))
        assert len(got) == 1 and got[0]["kw"] == 50 and got[0]["status"] == ""
    assert stations.parse_query("fm", both[1])[0]["status"] == "Temporary"


def test_am_day_and_night_become_one_station():
    rows = [am_line("KXXX", 1010, "Daytime", "50."), am_line("KXXX", 1010, "Nighttime", "5."), am_line("KXXX", 1010, "Critical Hours", "20."),
            am_line("KYYY", 850, "Unlimited", "10.", fac="10"), am_line("KZZZ", 1490, "Daytime", "1.", fac="11")]
    for text in ("\n".join(rows), "\n".join(rows[::-1])):
        got = {r["call"]: r for r in stations.parse_query("am", text)}
        assert (got["KXXX"]["kw"], got["KXXX"]["night_kw"], got["KXXX"]["mhz"]) == (50, 5, 1.01)
        assert got["KYYY"]["night_kw"] == 10 and got["KZZZ"]["night_kw"] is None
    seen = {r["call"]: stations.expect(r, 40.2, -100.5, 3, night=True)["grade"] for r in stations.parse_query("am", "\n".join(rows))}
    assert seen["KYYY"] == "strong" and seen["KZZZ"] == "unlikely"         # off the air at night


def test_tv_channels():
    got = stations.parse_query("tv", "\n".join([tv_line("KTVA", 35, 4), tv_line("KTVB", 9, "7.1", fac="21"), tv_line("KTVC", 5, "", fac="22"), tv_line("KTVD", 51, 51, fac="23")]))
    assert {r["call"]: (r["mhz"], r["channel"], r["virtual"]) for r in got} == {"KTVA": (599, "35", "4"), "KTVB": (189, "9", "7.1"), "KTVC": (79, "5", "")}
    sites = stations.parse_query("tv", "\n".join([tv_line("KTVE", 20, 2, "DTS", fac="30"), tv_line("KTVE", 20, 2, "DTS", fac="30", lat=(41, 0, 0))]))
    assert len(sites) == 2                                                  # one station, two transmitters


def test_weather_radio_comes_once_per_station():
    def county(n, call, status="NORMAL", mhz="162.550", lat="40.5"):
        return "".join(f'{k}[{n}] = "{v}";\n' for k, v in (("SITENAME", "Broken Bow"), ("SITESTATE", "NE"), ("FREQ", mhz), ("CALLSIGN", call), ("LAT", lat), ("LON", "-100.1"), ("PWR", "300"), ("STATUS", status)))
    got = stations.parse_weather_radio("var ST = [];\n" + county(0, "WXL01") + county(1, "WXL01") + county(2, "KEC02", "OUT OF SERVICE", "162.400") + county(3, "BAD!!") + county(4, "WXL05", mhz="99.9") + county(5, "WXL06", lat="x"))
    assert [(r["call"], r["mhz"], r["kw"], r["channel"], r["status"]) for r in got] == [("WXL01", 162.55, 0.3, "1", ""), ("KEC02", 162.4, 0.3, "2", "Out of Service")]


def test_towers(tmp_path):
    archive = tmp_path / "t.zip"
    archive.write_bytes(tower_zip([(1000001, "C", "", 90, 900, "L", "Tall Towers LLC", 40.2, -100.5), (1000002, "C", "05/05/2015", 80, 800, "L", "Gone Inc", 40.2, -100.6),
                                   (1000003, "G", "", 70, 700, "L", "Not Built Yet", 40.2, -100.7), (1000004, "C", "", 60, 600, "I", "", 40.3, -100.5)]))
    db = tmp_path / "towers.db"
    assert stations.build_towers(db, archive, 5.0) == 2
    got = {r["id"]: r for r in stations.inside(db, "towers", (-101, 40, -100, 41), 10)}
    assert sorted(got) == [1000001, 1000004]
    a = got[1000001]
    assert (a["height"], a["top"], a["type"], a["owner"], a["city"]) == (90, 900, "Lattice tower", "Tall Towers LLC", "Small Town")
    assert a["lat"] == pytest.approx(40.2) and a["lon"] == pytest.approx(-100.5)
    # The public file names people who own a tower themselves. The map does not.
    assert got[1000004]["owner"] == "Private owner" and b"Pat" not in db.read_bytes()
    assert [r["id"] for r in stations.inside(db, "towers", (-101, 40, -100, 41), 1)] == [1000001]      # the tallest, when there are too many
    archive.write_bytes(tower_zip([(1000009, "G", "", 1, 1, "L", "x", 40, -100)]))
    with pytest.raises(net.NetError):
        stations.build_towers(db, archive, 6.0)
    assert stations.about(db)["towers"] == 5.0                              # a bad file leaves the good list alone


def rows():
    return stations.parse_query("fm", "\n".join([
        fm_line("KNEAR", "98.5", kw="6.", haat="100.", fac="1", lat=(40, 12, 0)), fm_line("KFAR", "99.5", kw="100.", haat="300.", fac="2", lat=(41, 0, 0)),
        fm_line("KOUT", "101.5", kw="100.", haat="300.", fac="3", lat=(45, 0, 0)), fm_line("KLOW", "88.5", "FL", kw="0.1", haat="20.", agl="20.", amsl="800.", fac="4", lat=(40, 40, 0))]))


def test_nearby_puts_the_strongest_first(tmp_path):
    db = tmp_path / "stations.db"
    stations.save_stations(db, rows(), {"fm": 1.0})
    got = stations.nearby(db, HERE["lat"], HERE["lon"], 5, False)
    assert [r["call"] for r in got][:2] == ["KNEAR", "KFAR"] and "KOUT" not in [r["call"] for r in got]
    assert got[0]["grade"] == "strong" and got[0]["km"] == pytest.approx(9.3, abs=0.3) and got[0]["bearing"] == pytest.approx(23, abs=3)
    assert all(a["over"] >= b["over"] for a, b in zip(got, got[1:]))


def test_a_short_mast_on_a_mountain_is_a_tall_one():
    low = next(r for r in rows() if r["call"] == "KLOW")
    assert stations.height(low) == 20 and stations.height(low, 200.0) == 600
    assert stations.expect(low, 40.1, -100.5, 5, False, 200.0)["field"] > stations.expect(low, 40.1, -100.5, 5, False, 790.0)["field"] + 10


def test_each_kind_keeps_its_own_age_and_rows(tmp_path):
    db = tmp_path / "stations.db"
    stations.save_stations(db, rows(), {"fm": 1.0})
    stations.save_stations(db, stations.parse_query("am", am_line("KXXX", 1010, "Unlimited", "50.")), {"am": 2.0})
    assert stations.about(db) == {"fm": 1.0, "am": 2.0} and len(stations.all_stations(db)) == 5
    assert stations.inside(db, "stations; DROP TABLE stations", (-180, -90, 180, 90), 5) == []


def test_the_packed_list_reads_back_the_same():
    want = rows() + stations.parse_query("tv", tv_line("KTVA", 35, 4)) + stations.parse_query("am", am_line("KXXX", 1010, "Daytime", "0.0052"))
    assert stations.unpack(stations.pack(want)) == [{k: r.get(k) for k in stations.FIELDS} for r in want]


def test_the_list_that_ships_with_the_tool(tmp_path):
    db = tmp_path / "stations.db"
    stations.seed(db)
    kinds = {r["kind"] for r in stations.all_stations(db)}
    assert "wx" in kinds and set(stations.about(db)) == kinds
    assert all(-90 <= r["lat"] <= 90 and -180 <= r["lon"] <= 180 and 0.5 < r["mhz"] < 700 and r["kw"] > 0 for r in stations.all_stations(db))
    assert geo.NEEDS
