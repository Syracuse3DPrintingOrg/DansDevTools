"""The pretend scope against what is known of the real one, the driver, the stream and its meter of losses."""

import errno
import time

import numpy as np
import pytest

from oscilloscope import hantek
from oscilloscope.check import check
from oscilloscope.fake import FakeBus
from oscilloscope.hantek import Hantek, ScopeError, Setup
from oscilloscope.stream import Losses, Ring, Stream, slot_for
from oscilloscope.usbfs import Entry, UsbError, listing


def opened(scene="square", **kw):
    bus = FakeBus(scene, **kw)
    bus.perfect = True
    entry, model, _ = hantek.find(bus)[0]
    return bus, Hantek(bus, entry, model)


def run(scope, setup, seconds, size=1 << 22):
    scope.setup(setup)
    s = Stream(scope, Ring(size), lambda: None)
    s.start()
    time.sleep(seconds)
    s.stop()
    return s


# Finding and starting it ----------------------------------------------------------------------

def test_every_model_is_known_before_and_after_its_firmware():
    for m in hantek.MODELS:
        for vid, pid in m.cold:
            assert hantek.model_of(Entry(vid, pid, 0, "1-1", "x")) == (m, False)
    assert hantek.model_of(Entry(*hantek.WARM, 3, "1-1", "x"))[0].id == "6022bl"
    assert hantek.model_of(Entry(*hantek.WARM, 0x77, "1-1", "x")) == (None, True), "the same USB id on something else"
    assert hantek.model_of(Entry(0x1D50, 0x608C, 1, "1-1", "x")) == (None, False), "a logic analyzer of the same family"


def test_firmware_is_loaded_and_the_scope_comes_back(firmware):
    bus = FakeBus(cold=True)
    entry, model, warm = hantek.find(bus)[0]
    assert not warm
    hantek.load_firmware(bus, entry, model)
    assert bus.loaded == (firmware / model.firmware).read_bytes()
    assert hantek.find(bus) == [], "it leaves the bus first"
    bus.appears = 0.0
    entry, _, warm = hantek.find(bus)[0]
    assert warm
    Hantek(bus, entry, model).close()


def test_missing_and_damaged_firmware_are_said_in_words(tmp_path):
    bus = FakeBus(cold=True)
    entry, model, _ = hantek.find(bus)[0]
    with pytest.raises(ScopeError, match="sigrok-firmware-fx2lafw"):
        hantek.load_firmware(bus, entry, model, tmp_path)
    (tmp_path / model.firmware).write_bytes(b"x" * 10)
    with pytest.raises(ScopeError, match="damaged"):
        hantek.load_firmware(bus, entry, model, tmp_path)


def test_what_goes_wrong_is_explained():
    for code, words in ((errno.EBUSY, "in use by"), (errno.EACCES, "not allowed"), (errno.ENODEV, "unplugged"), (errno.EPROTO, "plug it back in")):
        text = str(hantek.explain(UsbError(code, "x")))
        assert words in text and "rrno" not in text


def test_sysfs_is_read_without_opening_anything(tmp_path):
    d = tmp_path / "1-1.2"
    d.mkdir()
    for k, v in {"idVendor": "04b4", "idProduct": "6022", "bcdDevice": "0000", "busnum": "1", "devnum": "9", "speed": "480"}.items():
        (d / k).write_text(v + "\n")
    (tmp_path / "1-1.2:1.0").mkdir()
    (tmp_path / "usb1").mkdir()
    got = listing(tmp_path)
    assert [(e.vid, e.pid, e.path, e.node, e.speed) for e in got] == [(0x04B4, 0x6022, "1-1.2", "/dev/bus/usb/001/009", 480)]
    assert listing(tmp_path / "none") == []


# Streaming ------------------------------------------------------------------------------------

def test_reads_are_small_enough_to_look_alive():
    assert slot_for(24e6) == 65536 and slot_for(200e3) == 512
    for flow in (2e5, 1e6, 8e6, 24e6):
        assert slot_for(flow) / flow <= 0.0052


def test_two_channels_come_apart_and_in_volts():
    _, scope = opened("square")
    s = run(scope, Setup(1e6, 2, [5.0, 5.0]), 0.5)
    raw = s.ring.data[8192:8192 + 40000]
    a, b = raw[0::2].astype(float), raw[1::2].astype(float)
    volts = (a - 128) * 10 / 256
    assert volts.max() == pytest.approx(3.3, abs=0.1) and abs(np.corrcoef(a, b)[0, 1]) < 0.1, "channel 2 is a quarter of a period away"
    assert s.error is None and s.losses.seconds == 0


def test_channel_one_alone_takes_half_the_bytes():
    _, scope = opened()
    run(scope, Setup(8e6, 1), 0.1)            # the first one spends some of its time drawing the signal
    one = run(scope, Setup(8e6, 1), 0.4).ring.written
    two = run(scope, Setup(8e6, 2), 0.4).ring.written
    assert two == pytest.approx(2 * one, rel=0.15)


def test_nothing_is_lost_at_the_rates_the_tool_uses_and_much_beyond_them():
    _, scope = opened()
    s = run(scope, Setup(24e6, 1), 0.8, 1 << 24)
    assert scope.dev.lost == 0 and s.losses.share(time.monotonic()) == 0
    s = run(scope, Setup(24e6, 2), 1.5, 1 << 24)
    assert scope.dev.lost > 0
    assert s.losses.share(time.monotonic(), 1.0) == pytest.approx(1 - 33 / 48, abs=0.12)


def test_a_pause_of_the_computer_is_noticed():
    rng, meter, gone = np.random.default_rng(2), Losses(24e6), []
    for i in range(1, 1100):
        when = i * 65536 / 24e6 + (0.030 if i * 65536 > 1.5 * 24e6 else 0)              # 30 ms never came
        gone.append(meter.note(i * 65536, when + 0.0004 * rng.random()))
    assert sum(gone) == pytest.approx(0.030, abs=0.003) and sum(1 for g in gone if g) == 1
    assert meter.inside(int(1.5 * 24e6), int(1.55 * 24e6)) and not meter.inside(0, int(1.0 * 24e6))


def test_a_late_computer_that_catches_up_has_lost_nothing():
    rng, now, meter = np.random.default_rng(1), 0.0, Losses(24e6)
    while now < 3.0:
        now += 0.0027
        late = 0.02 if rng.random() < 0.05 else 0.0005 * rng.random()
        meter.note(int((now - late) * 24e6), now)
    assert meter.seconds == 0


def test_burst_is_whole_and_starts_after_the_old_samples(firmware):
    _, scope = opened("clock")
    scope.setup(Setup(48e6, 1))
    room, catch = np.zeros(5120, np.uint8), [np.zeros(4096, np.uint8), np.zeros(512, np.uint8), np.zeros(512, np.uint8)]
    good = 0
    for _ in range(8):
        if not scope.burst(room, catch):
            continue
        good += 1
        x = room[hantek.SETTLE - 1024:hantek.BURST_SURE - 1024].astype(float)
        t = np.arange(x.size)
        turn = np.exp(-2j * np.pi * t / 6)    # 8 MHz at 48 MS/s: six samples a period, and a gap would shift the phase
        first, last = np.angle(np.dot(x[:1200], turn[:1200])), np.angle(np.dot(x[-1200:], turn[-1200:]))
        assert abs(np.angle(np.exp(1j * (first - last)))) < 0.05
    assert good >= 6


def test_unplugged_in_the_middle():
    bus, scope = opened()
    scope.setup(Setup(1e6, 2))
    s = Stream(scope, Ring(1 << 20), lambda: None)
    s.start()
    time.sleep(0.2)
    bus.unplug()
    s.join(2)
    assert not s.is_alive() and "unplugged" in str(s.error)


def test_a_scope_that_goes_silent_is_an_error_and_not_a_spin():
    bus, scope = opened()
    scope.setup(Setup(1e6, 2))
    s = Stream(scope, Ring(1 << 20), lambda: None)
    scope.start = scope.dev.stale.clear       # it takes the order and does nothing
    began, cpu = time.monotonic(), time.process_time()
    s.start()
    s.join(4)
    assert "stopped answering" in str(s.error)
    assert time.monotonic() - began >= 1.4 and time.process_time() - cpu < 0.5


def test_the_link_check(firmware):
    said = []
    assert check(FakeBus(cold=True), 0.35, said.append) == 0
    assert "Came back" in said[1] and "48.0 MS/s x 1" in said[-2] and "clean" in said[-1]
    assert check(type("None_", (), {"list": lambda self: []})(), 0.1, said.append) == 1
