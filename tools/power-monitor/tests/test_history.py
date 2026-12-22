"""Charts and totals: what a month looks like has to agree with the samples it came from."""

import time

import pytest

from power_monitor.history import SETTLE, History, PowerLog, gaps

NOW = 1_797_900_000.0


@pytest.fixture
def store(tmp_path):
    log = PowerLog(tmp_path / "power.db", keep_days=30)
    hist = History(tmp_path / "power.db")
    yield log, hist
    hist.close()
    log.close()


def fill(log, name, start, seconds, step, fn):
    log.add_samples([(start + i * step, name, fn(i * step)) for i in range(int(seconds / step))])


def test_minutes_agree_with_the_samples(store):
    log, hist = store
    start = NOW - 6 * 3600
    fill(log, "a.power", start, 6 * 3600, 2, lambda t: 100 + (t % 600) / 10)
    before = hist.stats("a.power", start, NOW)          # nothing added up yet: read from the samples
    hist.add_up(NOW)
    after = hist.stats("a.power", start, NOW)
    assert after["average"] == pytest.approx(before["average"], rel=1e-3)
    assert after["sum"] == pytest.approx(before["sum"], rel=2e-3) and after["sum"] == pytest.approx(6 * 129.9, rel=0.01)
    assert (after["lowest"], after["highest"]) == (before["lowest"], before["highest"]) == (100, 159.8)
    assert after["highest_t"] == pytest.approx(before["highest_t"], abs=0.001)


def test_a_one_second_peak_shows_over_a_month(store):
    log, hist = store
    start = NOW - 20 * 86400
    fill(log, "a.power", start, 20 * 86400, 60, lambda t: 50.0)
    peak = start + 7 * 86400 + 30
    log.add_samples([(peak, "a.power", 900.0)])
    hist.add_up(NOW)
    d = hist.chart(["a.power"], NOW - 30 * 86400, NOW, 400)
    assert max(v for v in d["hi"][0] if v) == 900.0
    assert max(v for v in d["y"][0] if v) < 200          # the line itself is the average
    assert len(d["x"]) < 900
    assert hist.stats("a.power", NOW - 30 * 86400, NOW)["highest_t"] == pytest.approx(peak)


def test_a_slow_poll_is_not_lost_from_its_minute(store):
    log, hist = store
    fill(log, "a.power", NOW - 7200, 7200 - SETTLE, 10, lambda t: 10.0)
    hist.add_up(NOW)
    # Logged late, with the time its request began: still inside the wait.
    log.add_samples([(NOW - SETTLE + 5, "a.power", 500.0)])
    hist.add_up(NOW + 120)
    assert hist.stats("a.power", NOW - 7200 * 2, NOW + 1)["highest"] == 500.0


def test_gaps_break_the_line_and_another_series_does_not(store):
    log, hist = store
    fill(log, "a.power", NOW - 3000, 600, 2, lambda t: 1.0)
    fill(log, "a.power", NOW - 1200, 600, 2, lambda t: 2.0)
    fill(log, "b.power", NOW - 3001, 2400, 30, lambda t: 3.0)
    d = hist.chart(["a.power", "b.power"], NOW - 3600, NOW, 5000)
    a, b = d["y"]
    assert a.count(None) == 1 and b.count(None) == 0      # one stretch nobody read
    assert False in a and False in b                      # and moments that belong to the other
    assert len(a) == len(b) == len(d["x"]) and d["x"] == sorted(d["x"])


def test_a_channel_read_faster_than_before_has_no_gaps():
    slow = [i * 20.0 for i in range(100)]
    fast = [slow[-1] + 1 + i for i in range(1000)]
    assert len(gaps(slow + fast)) <= 1                    # not the hundred the usual step would make of them
    assert gaps([0, 2, 4, 6, 8, 900, 902, 904, 906]) == [4]
    assert gaps([0, 2, 4, 6]) == []


def test_energy_does_not_bridge_time_nobody_read(store):
    log, hist = store
    fill(log, "a.power", NOW - 20 * 3600, 3600, 10, lambda t: 100.0)
    fill(log, "a.power", NOW - 2 * 3600, 3600, 10, lambda t: 100.0)
    hist.add_up(NOW)
    s = hist.stats("a.power", NOW - 86400, NOW)
    assert s["sum"] == pytest.approx(200, rel=0.02) and s["covered"] == pytest.approx(7200, rel=0.03)


def test_a_damaged_summary_is_made_again(tmp_path):
    log = PowerLog(tmp_path / "power.db")
    fill(log, "a.power", NOW - 7200, 7000, 10, lambda t: 5.0)
    (tmp_path / "power-minutes.db").write_bytes(b"not a database at all" * 100)
    hist = History(tmp_path / "power.db")
    assert hist.add_up(NOW) > 100
    assert hist.stats("a.power", NOW - 3 * 3600, NOW)["average"] == 5.0
    hist.close()
    log.close()


def test_series_names_and_forgetting(store):
    log, hist = store
    for name in ("plug.power", "plug.voltage", "plug-2.power", "psu.current"):
        fill(log, name, NOW - 4000, 3000, 10, lambda t: 1.0)
    log.add_event("plug", "error", {})
    log.add_event("plug-2", "error", {})
    hist.add_up(NOW)
    assert hist.series() == ["plug-2.power", "plug.power", "plug.voltage", "psu.current"]
    log.forget("plug")
    hist.forget("plug")
    assert hist.series() == ["plug-2.power", "psu.current"]      # and not the one whose name begins the same
    assert [e["source"] for e in log.events()] == ["plug-2"]


def test_usual_needs_a_few_hours(store):
    log, hist = store
    fill(log, "a.power", NOW - 5 * 3600, 5 * 3600, 20, lambda t: 40.0)
    hist.add_up(NOW)
    assert hist.usual("a.power", NOW) is None
    fill(log, "a.power", NOW - 30 * 3600, 20 * 3600, 20, lambda t: 40.0 if t % 3600 < 3500 else 400.0)
    hist.forget("a")
    hist.add_up(NOW)
    low, high = hist.usual("a.power", NOW)
    assert low == 40.0 and high < 200


def test_a_table_for_a_spreadsheet(store):
    log, hist = store
    log.add_samples([(NOW - 20, "a.power", 1.5), (NOW - 20, "a.voltage", 12.0), (NOW - 10, "a.power", 2.5)])
    rows = hist.csv({"a.power": "Bench power (W)", "a.voltage": "Bench voltage (V)"}, NOW - 60, NOW).splitlines()
    assert rows[0] == "time_utc,Bench power (W),Bench voltage (V)"
    assert rows[1].endswith("Z,1.5,12.0") and rows[2].endswith("Z,2.5,")


def test_a_month_is_quick(store):
    log, hist = store
    now = time.time()
    fill(log, "a.power", now - 30 * 86400, 30 * 86400, 60, lambda t: t % 97)
    hist.add_up(now)
    t = time.perf_counter()
    hist.chart(["a.power"], now - 30 * 86400, now, 700)
    hist.stats("a.power", now - 30 * 86400, now)
    assert time.perf_counter() - t < 1.0
