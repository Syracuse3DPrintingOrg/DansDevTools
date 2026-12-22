"""What Is Hot: that it names the right part, keeps quiet about a good board, and never starts by itself."""

import numpy as np
import pytest

from thermal_camera.board import Board


def check(rig, fault, seconds=25.0, tell=False):
    rig.demo.board.fault = fault
    rig.run(4)
    rig.tool.board.cold()
    rig.run(9)
    assert rig.tool.board.state == "wait", rig.tool.board.verdict()
    rig.demo.press({"power": True})
    if tell:
        rig.tool.board.powered(rig.clock.t)
    rig.run(seconds)
    rig.tool.board.finish()
    return rig.tool.board


@pytest.mark.parametrize("bus_hz", [100_000, 400_000])
@pytest.mark.parametrize("seed", [1, 2])
def test_the_shorted_part_is_number_one(tmp_path, clock, bus_hz, seed):
    from conftest import Rig
    rig = Rig(tmp_path, clock, bus_hz, noise=0.14)
    rig.demo.chip.rng = np.random.default_rng(seed)
    b = check(rig, True)
    first = b.ranked()[0]
    assert (round(first["x"] * 32 - 0.5), round(first["y"] * 24 - 0.5)) in {(x, y) for x in (20, 21, 22) for y in (7, 8, 9)}
    assert first["rise"] > 70 and first["rate"] > 5
    assert b.verdict()["title"] == "Look at number 1 first" and b.verdict()["tone"] == "bad"
    rig.tool.close()


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_good_board_is_not_accused(tmp_path, clock, seed):
    from conftest import Rig
    rig = Rig(tmp_path, clock, noise=0.14)
    rig.demo.chip.rng = np.random.default_rng(seed)
    b = check(rig, False)
    assert b.verdict()["title"] == "Several parts warm up together" and b.verdict()["tone"] == "ok"
    rig.tool.close()


@pytest.mark.parametrize("seed", range(4))
def test_flicker_does_not_start_the_clock(tmp_path, clock, seed):
    from conftest import Rig
    rig = Rig(tmp_path, clock, noise=0.14)
    rig.demo.chip.rng = np.random.default_rng(seed)
    rig.run(4)
    rig.tool.board.cold()
    rig.run(60)
    assert rig.tool.board.state == "wait"
    rig.tool.close()


def feed(b, pictures, noise=0.1, start=1000.0, step=0.125):
    for i, p in enumerate(pictures):
        b.take(start + i * step, np.asarray(p, dtype=float), noise)
    return start + len(pictures) * step


def flat(rng, v=25.0):
    return v + rng.normal(0, 0.1, (24, 32))


def test_nothing_warms_up():
    rng, b = np.random.default_rng(1), Board()
    b.cold()
    t = feed(b, [flat(rng) for _ in range(50)])
    b.powered(t)
    t = feed(b, [flat(rng) for _ in range(400)], start=t)
    assert b.verdict()["title"] == "Nothing warmed up" and "draws current" in b.verdict()["text"]


def test_a_board_that_was_moved_is_noticed():
    rng, b = np.random.default_rng(1), Board()
    y, x = np.mgrid[0:24, 0:32]
    board = np.where((x > 6) & (x < 24) & (y > 5) & (y < 18), 34.0, 24.0)
    b.cold()
    t = feed(b, [board + rng.normal(0, 0.1, board.shape) for _ in range(50)])
    b.powered(t)
    feed(b, [np.roll(board, 5, axis=1) + rng.normal(0, 0.1, board.shape) for _ in range(30)], start=t)
    assert b.verdict()["title"] == "Start again" and "moved" in b.verdict()["text"] and b.state == "done"


def test_a_board_that_was_still_cooling_is_said():
    rng, b = np.random.default_rng(1), Board()
    y, x = np.mgrid[0:24, 0:32]
    warm = np.exp(-((x - 10) ** 2 + (y - 10) ** 2) / 8)
    b.cold()
    feed(b, [flat(rng) + warm * (20 - i * 0.2) for i in range(50)])
    assert b.state == "wait" and "cooling" in b.verdict()["text"]


def test_a_hand_in_the_cold_picture_does_not_blind_it():
    """The part that fails lies where the hand was."""
    rng, b = np.random.default_rng(1), Board()
    y, x = np.mgrid[0:24, 0:32]
    part, hand = np.exp(-((x - 21) ** 2 + (y - 8) ** 2) / 2), np.where((x > 12) & (y < 14), 9.0, 0.0)
    b.cold()
    t = feed(b, [flat(rng) + (hand if 3 < i < 10 else 0) for i in range(50)])
    b.powered(t)
    feed(b, [flat(rng) + 20 * min(1, i / 20) * part for i in range(60)], start=t)
    assert not b.uneasy and round(b.ranked()[0]["x"] * 32 - 0.5) == 21 and b.ranked()[0]["after"] < 1.5


def test_a_hand_after_the_power_is_not_a_part():
    rng, b = np.random.default_rng(1), Board()
    y, x = np.mgrid[0:24, 0:32]
    part, hand = np.exp(-((x - 21) ** 2 + (y - 8) ** 2) / 2), np.where((x < 12) & (y > 8), 9.0, 0.0)
    b.cold()
    t = feed(b, [flat(rng) for _ in range(50)])
    b.powered(t)
    t = feed(b, [flat(rng) + hand for _ in range(30)], start=t)
    assert b.verdict()["title"] == "Something warm is in the picture" and b.ranked() == []
    feed(b, [flat(rng) + 20 * min(1, i / 30) * part for i in range(80)], start=t)
    assert [round(s["x"] * 32 - 0.5) for s in b.ranked()] == [21]


def test_only_what_warmed_up_is_shown():
    rng, b = np.random.default_rng(1), Board()
    noise = np.full((24, 32), 0.1)
    noise[0, 0] = 1.0                                   # a corner that flickers
    b.cold()
    t = feed(b, [flat(rng) for _ in range(50)], noise)
    warm = np.zeros((24, 32))
    warm[0, 0], warm[10, 10] = 1.6, 1.6
    feed(b, [flat(rng) + warm for _ in range(30)], noise, start=t)
    assert b.shown[10, 10] > 1.2 and b.shown[0, 0] <= 0.5 and b.rise[0, 0] > 1.2


def test_the_sensors_own_drift_is_not_heat():
    rng, b = np.random.default_rng(1), Board()
    b.cold()
    t = feed(b, [flat(rng) for _ in range(50)])
    feed(b, [flat(rng, 25 + i * 0.004) for i in range(240)], start=t)       # everything rises by one degree
    assert b.state == "wait"


def test_two_parts_warming_are_two_spots_and_the_copper_between_is_none():
    rng, b = np.random.default_rng(1), Board()
    y, x = np.mgrid[0:24, 0:32]
    a, c = np.exp(-((x - 8) ** 2 + (y - 12) ** 2) / 5), np.exp(-((x - 24) ** 2 + (y - 12) ** 2) / 5)
    b.cold()
    t = feed(b, [flat(rng) for _ in range(50)])
    b.powered(t)
    feed(b, [flat(rng) + 12 * min(1, i / 60) * a + 11 * min(1, max(0, i - 40) / 60) * c for i in range(200)], start=t)
    spots = [s for s in b.ranked() if not s["minor"]]
    assert [round(s["x"] * 32 - 0.5) for s in spots] == [8, 24] and spots[1]["after"] > spots[0]["after"] + 3


def test_another_camera_in_the_middle_starts_over():
    rng, b = np.random.default_rng(1), Board()
    b.cold()
    t = feed(b, [flat(rng) for _ in range(50)])
    b.take(t, np.zeros((8, 8)), 0.1)
    assert b.state == "aim"
