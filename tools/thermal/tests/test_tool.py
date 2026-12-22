import json

import numpy as np
import pytest

from thermal_camera import guides, marks, words
from thermal_camera.marks_rules import MarkError, change, make, turn
from thermal_camera.tool import DEFAULTS, ToolError, settings_from
from thermal_camera.watch import HOLD, MOST, Alarms, Series, Watch


def hot(value, room=22.0, at=(8, 20)):
    p = np.full((24, 32), room)
    p[at[0] - 1:at[0] + 2, at[1] - 1:at[1] + 2] = value
    return p


# What it says ------------------------------------------------------------------------------------

def test_the_line_over_the_picture():
    say = lambda h, c, m, unit="C": words.picture(h, c, m, 300, -40, unit)  # noqa: E731
    assert say(78, 35, 37) == "The hottest spot is 78 \u00b0C, 41 above the rest of the picture."
    assert say(23.4, 22.1, 22.8) == "Everything in the picture is between 22.1 and 23.4 \u00b0C."
    assert say(21, 12, 20.5) == "The coldest spot is 12.0 \u00b0C, 8.5 below the rest of the picture."
    assert say(78, 35, 37, "F") == "The hottest spot is 172 \u00b0F, 74 above the rest of the picture."
    assert "more than this sensor" in say(301, 20, 25) and "less than" in say(20, -41, 15)
    assert words.temp(-0.04) == "0.0 \u00b0C"


def test_breaker_bands_are_the_standards():
    said = [guides.verdict("breaker", 30 + d, 30)["text"] for d in (0.5, 3, 10, 20)]
    assert "no warmer" in said[0] and "possible" in said[1] and "probable" in said[2] and "serious" in said[3]


# Marks -----------------------------------------------------------------------------------------------

def test_marks_measure_what_they_lie_on():
    p = hot(80.0)
    assert marks.measure({"kind": "spot", "x": 20.5 / 32, "y": 8.5 / 24}, p)["v"] == 80
    a = marks.measure({"kind": "area", "x": 0.5, "y": 0.2, "x2": 0.8, "y2": 0.6}, p)
    assert (a["max"], a["min"]) == (80, 22) and 22 < a["avg"] < 40 and a["v"] == 80
    line = marks.measure({"kind": "line", "x": 0.1, "y": 8.5 / 24, "x2": 0.9, "y2": 8.5 / 24}, p)
    assert line["max"] == 80 and abs(line["x"] - 20.5 / 32) < 0.06
    tiny = marks.measure({"kind": "area", "x": 0.500, "y": 0.5, "x2": 0.505, "y2": 0.505}, p)
    assert tiny["v"] == 22


@pytest.mark.parametrize("bad", [
    {"kind": "circle", "x": 0.5, "y": 0.5}, {"kind": "spot", "x": 1.5, "y": 0.5}, {"kind": "spot", "x": "0.5", "y": 0.5}, {"kind": "spot", "x": True, "y": 0.5},
    {"kind": "spot", "x": float("nan"), "y": 0.5}, {"kind": "area", "x": 0.5, "y": 0.5, "x2": 0.51, "y2": 0.9}, {"kind": "line", "x": 0.5, "y": 0.5, "x2": 0.5, "y2": 0.5}, {"kind": "area", "x": 0.1, "y": 0.1}])
def test_marks_that_make_no_sense_are_refused(bad):
    with pytest.raises(MarkError):
        make(bad, [])


def test_mark_names_limits_and_numbers():
    m = make({"kind": "spot", "x": 0.2, "y": 0.2, "name": "  Fuse\n<b> "}, [])
    assert m["name"] == "Fuse <b>" and m["id"] == 1
    assert make({"kind": "spot", "x": 0.2, "y": 0.2}, [m])["name"] == "Point 1"
    with pytest.raises(MarkError):
        change({**m, "above": 50}, {"below": 60})
    with pytest.raises(MarkError):
        [make({"kind": "spot", "x": 0.2, "y": 0.2}, [{"id": i, "name": str(i)} for i in range(8)])]


def test_a_mark_stays_on_what_it_marks_when_the_picture_is_turned():
    p, m = hot(80.0), {"kind": "spot", "x": 20.5 / 32, "y": 8.5 / 24}
    for quarter in range(4):
        for mirror in (False, True):
            shown = np.rot90(np.fliplr(p) if mirror else p, -quarter)
            assert marks.measure(turn(m, quarter, mirror), shown)["v"] == pytest.approx(80)


# Settings ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("bad", [{"unit": "K"}, {"turn": 45}, {"turn": True}, {"emissivity": 0}, {"emissivity": 2}, {"distance": -1}, {"nothing": 1}, {"palette": "pink"}, {"lens": "9"},
                                 {"reflected": 1e9}, {"surface": "gold"}])
def test_settings_are_checked(bad):
    with pytest.raises((ToolError, MarkError)):
        settings_from(bad, DEFAULTS, {"55": (55, 35)})


def test_shiny_metal_cannot_be_chosen():
    with pytest.raises(ToolError, match="tape"):
        settings_from({"surface": "shiny"}, DEFAULTS)


# Time ----------------------------------------------------------------------------------------------------

def test_a_long_series_keeps_its_peaks_and_its_size():
    s, t0 = Series(), 1e9
    for i in range(20_000):
        s.add(t0 + i, {0: 90.0 if i == 7777 else 20.0})
    assert len(s.times) < MOST and max(v for v in s.high[0]) == 90 and s.step >= 4
    view = s.view([0], most=300)
    assert len(view["t"]) == len(view["lines"][0]) <= 300 and max(view["lines"][0]) == 90
    again = Series.load(json.loads(json.dumps(s.keep())))
    assert again.high[0] == s.high[0]


def test_a_mark_added_later_has_no_past():
    s = Series()
    for i in range(10):
        s.add(i, {0: 20.0} if i < 5 else {0: 20.0, 3: 50.0})
    lines = s.view([0, 3])["lines"]
    assert len(lines[0]) == len(lines[1]) and lines[1][0] is None and lines[1][-1] == 50


def mark(**more):
    return {"id": 1, "kind": "spot", "name": "Bearing", "above": 75.0, "below": None, **more}


def test_an_alarm_needs_a_few_seconds_and_goes_when_it_is_over():
    a, on = Alarms(), []
    def temp(t):
        return 20 if t < 10 else 90 if t < 11 else 20 if t < 20 else 80 if t < 40 else 74.6 if t < 60 else 60
    for i in range(0, 800):
        t = i / 10
        a.look(t, [mark()], {1: temp(t)})
        on.append((t, bool(a.on)))
    assert not any(o for t, o in on if t < 20 + HOLD - 0.05)             # a hand for one second is nothing
    assert all(o for t, o in on if 20 + HOLD + 0.1 < t < 60 + HOLD - 0.1)     # just under the limit is not over yet
    assert not any(o for t, o in on if t > 60 + HOLD + 0.1)
    assert a.count == 1


def test_an_alarm_for_getting_too_cold():
    a = Alarms()
    for t in range(6):
        a.look(t, [mark(above=None, below=5.0)], {1: 2.0})
    assert a.on[(1, "below")]["worst"] == 2.0
    a.look(7, [], {})
    assert not a.on                                                         # its mark was removed


def test_a_watch_is_still_on_after_a_restart():
    kept = {}
    w = Watch(None, lambda d: kept.update(json.loads(json.dumps(d))))
    w.begin(1000)
    for i in range(100):
        w.take(1000 + i, [mark()], {0: 30.0, 1: 40.0 + i / 10})
    w.write(1100)
    again = Watch(lambda: kept, None)
    assert again.on and again.start == 1000 and again.top["name"] == "Bearing" and len(again.series.times) == len(w.series.times)
    assert not Watch(lambda: {"on": True, "nonsense": 1}).on


# The whole tool -------------------------------------------------------------------------------------------

def test_a_limit_becomes_a_notification_and_a_picture(rig):
    rig.scene(hot(40.0))
    tool = rig.run(3)
    tool.mark({"do": "add", "kind": "area", "x": 0, "y": 0, "x2": 1, "y2": 1, "name": "Whole Picture"})
    tool.mark({"do": "change", "id": 1, "above": 60})
    tool.watch.begin(rig.clock.t)
    assert rig.run(6).summary()["text"].startswith("Watching, 4")
    rig.scene(hot(85.0))
    rig.run(8)
    s = tool.summary()
    assert s["tone"] == "bad" and [a["title"] for a in s["alerts"]] == ["Whole Picture is over its limit"] and "limit is 60" in s["alerts"][0]["text"]
    first = s["alerts"][0]["id"]
    kept = tool.shelf.listing()
    assert len(kept) == 1 and kept[0]["why"] == "alarm" and kept[0]["hot"] > 60
    rig.scene(hot(30.0))
    assert rig.run(8).summary()["alerts"] == []
    rig.scene(hot(85.0))
    rig.run(8)
    assert tool.summary()["alerts"][0]["id"] != first                       # a second time is a new notification


def test_a_watch_that_has_gone_blind_says_so(rig):
    rig.scene(hot(40.0))
    tool = rig.run(3)
    tool.watch.begin(rig.clock.t)
    rig.run(3)
    rig.demo.chip.gone = True
    rig.demo.look = lambda: []
    tool.wake.wait = lambda s=None: rig.clock.sleep(s or 0.1)
    rig.run(12)
    s = tool.summary()
    assert s["alerts"][0]["title"] == "The thermal camera has stopped measuring" and "wire came loose" in s["alerts"][0]["text"] and s["text"] == "Watching, but the camera is silent"
    assert tool.state()["sensor"] is None


def test_one_missed_answer_is_not_the_end(rig):
    rig.scene(hot(40.0))
    tool = rig.run(2)
    plain, n = rig.demo.chip.transfer, [0]

    def flaky(address, write=b"", read=0):
        n[0] += 1
        if n[0] == 5:
            from thermal_camera.i2c import NoAnswer
            raise NoAnswer("x")
        return plain(address, write, read)
    rig.demo.chip.transfer = flaky
    before = tool.n
    assert rig.run(3).n > before + 5 and tool.sensor is not None


def test_it_rests_when_nobody_looks(rig):
    tool = rig.run(3)
    tool.wake.wait = lambda s=None: rig.clock.sleep(s or 0.1)
    tool.until = 0.0
    rig.run(20)
    reads = rig.demo.chip.reads
    rig.run(60)
    assert rig.demo.chip.reads == reads and tool.body() is None             # not one transfer in a minute
    assert tool.summary()["tone"] == "ok"
    tool.until = float("inf")
    assert rig.run(3).body() is not None


def test_turning_the_picture_keeps_the_marks_in_place(rig):
    rig.scene(hot(70.0))
    tool = rig.run(4)
    tool.mark({"do": "add", "kind": "spot", "x": 20.5 / 32, "y": 8.5 / 24})
    for change_ in ({"turn": 90}, {"mirror": True}, {"turn": 270}, {"mirror": False}, {"turn": 0}):
        tool.set(change_)
        rig.run(2)
        assert tool.shot.facts["marks"][0]["v"] == pytest.approx(70, abs=1), change_
    assert tool.marks[0]["x"] == pytest.approx(20.5 / 32) and tool.marks[0]["y"] == pytest.approx(8.5 / 24)


def test_the_surface_changes_the_numbers(rig):
    rig.scene(hot(90.0), emissivity=0.96)
    tool = rig.run(4)
    tool.set({"surface": "tape"})
    assert rig.run(3).shot.facts["hot"]["v"] == pytest.approx(90, abs=1)
    tool.set({"surface": "rust"})
    assert rig.run(3).shot.facts["hot"]["v"] > 100


def test_a_guide_waits_until_its_marks_are_placed(rig):
    rig.scene(hot(40.0))
    tool = rig.run(3)
    tool.set_guide("breaker")
    assert rig.run(1).shot.facts["guide"]["text"].startswith("Drag The Warm One and Its Neighbour")
    tool.mark({"do": "change", "id": 1, "x": 20.5 / 32, "y": 8.5 / 24})
    assert "Drag Its Neighbour to its place" in rig.run(1).shot.facts["guide"]["text"]
    tool.mark({"do": "change", "id": 2, "x": 0.1, "y": 0.8})
    assert "serious fault" in rig.run(1).shot.facts["guide"]["text"]
    tool.set_guide("")
    assert "guide" not in rig.run(1).shot.facts and len(tool.marks) == 2


def test_a_picture_that_is_kept_can_be_brought_back(rig):
    rig.scene(hot(64.0))
    tool = rig.run(4)
    tool.mark({"do": "add", "kind": "area", "x": 0.5, "y": 0.2, "x2": 0.8, "y2": 0.6})
    rig.run(1)
    ident = tool.keep("Regulator")
    shot = tool.shelf.picture(ident)
    assert np.abs(shot - tool.shot.picture).max() <= 0.011 and tool.shelf.get(ident)["marks"][0]["max"] > 60
    csv = tool.shelf.csv(ident)
    assert "# Regulator" in csv and len(csv.strip().splitlines()) == 24 + 5 and csv.strip().splitlines()[-1].count(",") == 31
    tool.shelf.delete(ident)
    assert tool.shelf.listing() == [] and not list(tool.shelf.folder.iterdir())
    tool.shelf.restore(ident)
    assert np.array_equal(tool.shelf.picture(ident), shot)


def test_a_recording_and_its_hottest_moment(rig):
    from thermal_camera.record import RecordError
    rig.scene(hot(30.0))
    tool = rig.run(4)
    ident = tool.start_record("second", "Print")
    rig.run(20)
    rig.scene(hot(88.0, at=(5, 5)))
    rig.run(3)
    rig.scene(hot(55.0))
    rig.run(20)
    with pytest.raises(RecordError):
        tool.recorder.delete(ident)
    assert tool.recorder.end() == ident
    out = tool.recorder.outline(ident)
    assert 40 <= out["count"] <= 45 and max(out["hot"]) > 85 and out["name"] == "Print"
    facts, t, p = tool.recorder.one(ident, out["hottest"])
    assert p.max() > 85 and np.unravel_index(p.argmax(), p.shape)[0] in (4, 5, 6)
    # In the part where the 88 never was, the hottest moment is a later one.
    i = tool.recorder.hottest_in(ident, {"x": 0.5, "y": 0.2, "x2": 0.8, "y2": 0.6})
    assert i > out["hottest"] and 53 < tool.recorder.one(ident, i)[2][8, 20] < 57
    assert tool.recorder.at(ident, t) == out["hottest"]
    assert len("".join(tool.recorder.csv(ident)).splitlines()) == out["count"] + 1
    tool.recorder.rename(ident, "Second print")
    assert tool.recorder.listing()[0]["name"] == "Second print"
    tool.recorder.delete(ident)
    assert tool.recorder.listing() == []


def test_a_recording_that_was_cut_off_still_plays(rig):
    tool = rig.run(4)
    ident = tool.start_record("all", "")
    rig.run(5)
    tool.recorder.file.flush()
    path = tool.recorder.path(ident)
    path.write_bytes(path.read_bytes()[:-700])                 # the power went in the middle of a picture
    assert tool.recorder.facts_of(ident)["count"] > 10 and tool.recorder.one(ident, 10**9)[2].shape == (24, 32)
