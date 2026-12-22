import time

import pytest

from conftest import until
from ir_remote.bench import TRIAL, Refused
from ir_remote.pretend import remote_presses
from ir_remote.store import Store, StoreError
from ir_remote.wire import WireError


def nec(c, a=4):
    return {"protocol": "NEC", "address": a, "command": c}


def press(bench, light, signal, **how):
    n = bench.count
    remote_presses(light, signal, **how)
    return until(bench, lambda s: s["n"] > n)


def test_a_press_is_named(bench, light):
    r = bench.store.add_remote("TV", "tv", [{"name": "Mute", "signal": nec(9)}])
    s = press(bench, light, nec(9))
    assert s["last"]["words"]["line"] == "NEC, address 04, command 09" and s["last"]["is"][0]["key"] == r["keys"][0]["id"] and s["last"]["quality"] == "good"


def test_the_pin_is_let_go_when_nobody_looks(bench, light):
    assert len(light.receivers) == 1
    bench.looked = -100.0
    end = time.monotonic() + 3
    while light.receivers and time.monotonic() < end:
        time.sleep(0.05)
    assert light.receivers == []
    until(bench, lambda s: s["listening"])


def test_a_pin_somebody_else_has(bench, light):
    light.plugged = False
    s = until(bench, lambda s: s["trouble"])
    assert "Pins and Buses" in s["trouble"]
    light.plugged = True
    until(bench, lambda s: s["listening"] and not s["trouble"])


def test_learning_key_by_key(bench, light):
    r = bench.store.add_remote("TV", "tv")
    bench.learn("start", r["id"], ["Power", "Mute", "Input", "Menu"])
    s = press(bench, light, nec(1))
    assert s["learning"]["name"] == "Mute"
    s = press(bench, light, nec(1))                       # the same key again: is it meant?
    assert s["learning"]["state"] == "twin" and s["learning"]["twin"] == "Power"
    bench.learn("retry")
    press(bench, light, nec(2))
    bench.learn("skip")
    s = press(bench, light, nec(4))
    assert s["learning"]["state"] == "done" and s["learning"]["done"] == ["Power", "Mute", "Menu"]
    assert [(k["name"], k["signal"]["command"]) for k in bench.store.remote(r["id"])["keys"]] == [("Power", 1), ("Mute", 2), ("Menu", 4)]


def test_a_raw_key_is_asked_for_twice(bench, light):
    r = bench.store.add_remote("Fan", "fan")
    a = {"protocol": "raw", "frequency": 38000, "data": [1300, 420, 1300, 420, 460, 1260, 1300, 420, 460, 1260, 460, 1260, 1300]}
    b = {**a, "data": [1300, 420, 460, 1260, 460, 1260, 1300, 420, 460, 1260, 460, 1260, 460]}
    bench.learn("start", r["id"], ["Power"])
    assert press(bench, light, a)["learning"]["state"] == "again"
    s = press(bench, light, b)
    assert s["learning"]["state"] == "again" and "not the same" in s["learning"]["says"]
    assert press(bench, light, b)["learning"]["state"] == "done"


def test_a_lamp_teaches_nothing(bench, light):
    r = bench.store.add_remote("TV", "tv")
    bench.learn("start", r["id"], ["Power"])
    light.shine([40, 300, 35, 900, 50, 420, 45, 1200, 38])
    s = until(bench, lambda s: s["learning"]["says"])
    assert "lamp" in s["learning"]["says"] and bench.store.remote(r["id"])["keys"] == []


def test_which_keys_are_dead(bench, light):
    r = bench.store.add_remote("TV", "tv", [{"name": n, "signal": nec(i)} for i, n in enumerate(("Power", "Mute", "OK"))])
    bench.test("start", r["id"])
    press(bench, light, nec(0))
    press(bench, light, nec(0))
    s = press(bench, light, nec(77))
    ids = [k["id"] for k in r["keys"]]
    assert set(s["testing"]["keys"]) == {ids[0]} and s["testing"]["keys"][ids[0]]["count"] == 2 and len(s["testing"]["others"]) == 1


def test_a_held_key_goes_on_until_it_is_let_go(bench, light):
    bench.hw.spi.real_time = True
    bench.down(nec(3))
    time.sleep(0.5)
    assert bench.state()["sending"]
    bench.up()
    until(bench, lambda s: not s["sending"])
    s = until(bench, lambda s: s["n"] >= 1)
    assert s["last"]["own"] and s["last"]["repeats"] >= 3 and s["last"]["signal"] == nec(3)


def test_a_page_that_goes_away_lets_go(bench, monkeypatch):
    monkeypatch.setattr("ir_remote.bench.HOLD_S", 0.3)
    bench.down(nec(3))
    until(bench, lambda s: not s["sending"], 2)


def test_two_keys_at_once(bench):
    bench.down(nec(3))
    with pytest.raises(Refused, match="Another key"):
        bench.down(nec(4))
    bench.up()


def test_what_the_tool_sends_itself_is_not_learned(bench, light):
    r = bench.store.add_remote("TV", "tv")
    bench.learn("start", r["id"], ["Power"])
    n = bench.count
    bench.tap(nec(5))
    until(bench, lambda s: s["n"] > n)
    assert bench.learning.name == "Power" and bench.store.remote(r["id"])["keys"] == []


def test_trying_the_led(bench, light):
    bench.try_led()
    assert until(bench, lambda s: s["trial"]["state"] != "sending")["trial"]["state"] == "heard"
    light.mirror = False
    bench.try_led()
    assert until(bench, lambda s: s["trial"]["state"] != "sending", 6)["trial"]["state"] == "silent"
    assert bench.store.find(TRIAL) == []


def test_without_spi_it_says_why(bench):
    bench.hw.no_spi = True
    with pytest.raises(WireError, match="dtparam=spi=on"):
        bench.down(nec(1))


def test_a_sequence_runs_and_stops(bench, light):
    r = bench.store.add_remote("TV", "tv", [{"name": n, "signal": nec(i)} for i, n in enumerate(("Power", "Mute"))])
    a, b = [k["id"] for k in r["keys"]]
    q = bench.store.put_sequence("", "Evening", [{"remote": r["id"], "key": a, "times": 2, "pause": 100}, {"remote": r["id"], "key": b, "times": 1, "pause": 0}])
    bench.start_run(q["id"])
    s = until(bench, lambda s: not s["run"]["on"])
    assert s["run"]["says"] == "Done." and len(bench.hw.spi.sent) == 3
    bench.store.edit_key(r["id"], a, "Off")
    assert bench.store.sequences()[0]["steps"][0]["says"] == "TV: Off"
    bench.store.put_sequence(q["id"], "Evening", [{"remote": r["id"], "key": a, "times": 1, "pause": 5000}, {"remote": r["id"], "key": b, "times": 1, "pause": 0}])
    bench.start_run(q["id"])
    time.sleep(0.1)
    bench.stop_run()
    assert until(bench, lambda s: not s["run"]["on"], 2)["run"]["says"] == "Stopped."
    bench.store.drop_key(r["id"], a)
    assert bench.store.sequences()[0]["steps"][0]["gone"]
    with pytest.raises(Refused, match="was deleted"):
        bench.start_run(q["id"])


def test_what_is_learned_is_still_there_tomorrow(tmp_path):
    s = Store(tmp_path / "r.json")
    r = s.add_remote("TV", "tv", [{"name": "Power", "signal": nec(1)}])
    s.add_remote("TV")
    again = Store(tmp_path / "r.json")
    assert [x["name"] for x in again.remotes()] == ["TV", "TV 2"] and again.remote(r["id"])["keys"][0]["signal"] == nec(1)
    (tmp_path / "r.json").write_text("{broken")
    assert Store(tmp_path / "r.json").remotes() == [] and (tmp_path / "r.damaged").read_text() == "{broken"
    with pytest.raises(StoreError):
        again.put_sequence("", "x", [{"remote": r["id"], "key": "nope", "times": 1, "pause": 0}])
