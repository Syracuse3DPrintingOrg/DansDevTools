"""The card tester, on files that act as good, fake, worn and pulled cards."""

import random

import pytest

from conftest import MIB, Bad, Ends, File, Pulled, Wraps, job
from usb_drives.pretend import GB, Virtual
from usb_drives.root import engine
from usb_drives.root.engine import Trouble


def test_a_good_card_passes_and_little_of_it_is_written(card):
    disk = card(File, 1024 * MIB)
    out = engine.quick(job(disk), disk)
    assert out["verdict"] == "good" and out["claims"] == 1024 * MIB
    assert disk.wrote < 80 * MIB


def test_a_card_that_says_1_gb_and_wraps_after_128_mb_is_fake_and_its_real_size_is_told(card):
    disk = card(Wraps, 1024 * MIB, 128 * MIB)
    out = engine.quick(job(disk), disk)
    assert (out["verdict"], out["how"], out["real"]) == ("fake", "wraps", 128 * MIB)


@pytest.mark.parametrize("real", [40 * MIB, 41 * MIB, 77 * MIB, 127 * MIB, 300 * MIB, 511 * MIB, 513 * MIB, 900 * MIB, 1000 * MIB, 1023 * MIB])
def test_a_wrap_shows_wherever_it_is_and_not_only_at_powers_of_two(card, real):
    disk = card(Wraps, 1024 * MIB, real)
    out = engine.quick(job(disk), disk)
    assert (out["verdict"], out["real"]) == ("fake", real)


def test_wraps_on_big_cards():
    rng = random.Random(4)
    for size in (32 * GB, 64 * GB, 512 * GB, 2000 * GB):
        for _ in range(3):
            real = rng.randrange(6000, size // 65536 - 1) * 65536
            disk = Virtual(size // MIB * MIB, real, "wraps")
            out = engine.quick(job(disk), disk, 65536)
            assert (out["verdict"], out["real"]) == ("fake", real), (size, real)


@pytest.mark.parametrize("errors", [False, True])
def test_a_card_that_throws_away_what_is_past_its_end(card, errors):
    disk = card(Ends, 1024 * MIB, 300 * MIB, errors)
    out = engine.quick(job(disk), disk)
    assert out["verdict"] == ("short" if errors else "fake") and out["how"] == "ends"
    assert abs(out["real"] - 300 * MIB) <= MIB


def test_the_end_of_a_big_card_that_ends_is_found_closely():
    disk = Virtual(256 * GB // MIB * MIB, 31 * GB // MIB * MIB, "ends")
    out = engine.quick(job(disk), disk, 65536)
    assert out["verdict"] == "fake" and abs(out["real"] - 31 * GB) < 0.02 * GB


def test_data_left_by_an_earlier_test_is_not_taken_for_this_one(card):
    disk = card(File, 1024 * MIB)
    engine.quick(job(disk), disk)

    class Deaf(type(disk)):
        def write(self, buf, at):
            pass
    disk.__class__ = Deaf
    assert engine.quick(job(disk), disk)["verdict"] == "dead"


def test_a_card_with_bad_blocks_is_worn_and_not_fake_and_the_places_are_shown(card):
    disk = card(Bad, 256 * MIB, [(100 * MIB + 8192, 100 * MIB + 12288), (200 * MIB, 201 * MIB)])
    j = job(disk)
    out = engine.whole(j, disk)
    assert out["verdict"] == "bad" and out["bad_bytes"] == 65536 + MIB
    assert [100 * MIB, 100 * MIB + 65536] in j.areas and [200 * MIB, 201 * MIB] in j.areas


def test_wrong_bits_are_found(card):
    disk = card(File, 64 * MIB)
    read = disk.read

    def flips(buf, at):
        read(buf, at)
        if at <= 50 * MIB < at + len(buf):
            view = memoryview(buf)
            view[50 * MIB - at + 77] ^= 1
    disk.read = flips
    j = job(disk)
    out = engine.whole(j, disk)
    assert out["verdict"] == "bad" and out["kinds"]["bits"] == 1 and out["bad_bytes"] == 4096


def test_the_full_test_stops_at_a_fake_before_it_writes_all_of_it(card):
    disk = card(Wraps, 1024 * MIB, 128 * MIB)
    out = engine.whole(job(disk), disk)
    assert out["verdict"] == "fake" and disk.wrote < 100 * MIB


def test_a_whole_good_card_is_good_and_has_a_curve(card):
    disk = card(File, 128 * MIB)
    j = job(disk)
    out = engine.whole(j, disk)
    assert out["verdict"] == "good" and out["bad_bytes"] == 0
    seen = j.view(True)["curves"]
    assert all(v is not None for v in seen["write"][:200:8]) and set(seen) == {"write", "read"}


@pytest.mark.parametrize("work,after", [("quick", 10), ("quick", 60), ("whole", 200), ("look", 30), ("speed", 20), ("wipe", 40)])
def test_a_card_pulled_half_way_ends_the_work_with_that_word(card, work, after):
    disk = card(Pulled, 512 * MIB, after * MIB)
    with pytest.raises(Trouble) as err:
        getattr(engine, work)(job(disk), disk)
    assert err.value.why == "gone" and "pulled" in str(err.value)


def test_the_check_without_changes_changes_nothing(card):
    disk = card(Bad, 128 * MIB, [(64 * MIB, 64 * MIB + 4096)])
    out = engine.look(job(disk), disk)
    assert out["verdict"] == "bad" and out["bad_bytes"] == 65536 and disk.wrote == 0


def test_slow_stretches_are_told():
    disk = Virtual(32 * GB // MIB * MIB, slow=((10 * GB, 12 * GB, 0.05),))
    out = engine.look(job(disk), disk, 64 * MIB)
    assert out["verdict"] == "good" and out["slow"]
    assert abs(out["slow"][0][0] - 10 * GB) < 0.3 * GB and abs(out["slow"][-1][1] - 12 * GB) < 0.3 * GB


def test_speed_is_that_of_the_drive():
    disk = Virtual(32 * GB // MIB * MIB, write_speed=31e6, read_speed=88e6, seek=0.0004, small=0.001)
    out = engine.speed(job(disk), disk)
    assert 28e6 < out["write"] < 33e6 and 80e6 < out["read"] < 95e6
    assert out["write_worst"] <= out["write"] and 1800 < out["random_read"] < 2600 and 400 < out["random_write"] < 750


def test_stop_stops(card):
    disk = card(File, 256 * MIB)
    j = job(disk)
    j.cancel.set()
    with pytest.raises(engine.Stopped):
        engine.whole(j, disk)


def test_a_wipe_leaves_zeros_and_says_what_did_not_take(card):
    disk = card(File, 64 * MIB)
    disk.write(b"secret" * 1000, 30 * MIB)
    assert engine.wipe(job(disk), disk)["verdict"] == "erased"
    buf = bytearray(6000)
    disk.read(buf, 30 * MIB)
    assert not any(buf)
    disk.write = lambda buf, at: None
    engine.Disk.write(disk, b"left over", 5 * MIB)
    out = engine.wipe(job(disk), disk)
    assert out["verdict"] == "bad" and out["bad_bytes"] == 4 * MIB


def test_a_locked_card_says_so():
    disk = Virtual(GB // MIB * MIB, locked=True)
    with pytest.raises(Trouble) as err:
        engine.quick(job(disk), disk)
    assert err.value.why == "locked"
