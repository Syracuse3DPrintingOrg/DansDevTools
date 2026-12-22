"""The drivers on fakes that talk like the firmware does, over real pseudo-terminals."""

import threading
import time

import pytest

from antenna_analyzer import instruments, usb
from antenna_analyzer.demo import FakeLite, FakeNanoVna, FakeOldNanoVna, FakeOther, FakeSmallTinySa, FakeTinySa, FakeV2
from antenna_analyzer.serialport import Port, PortError


@pytest.fixture
def meet(world):
    """meet(fake class) plugs one in and asks it who it is."""
    ports = []

    def run(make, **more):
        fake = world.add(make(world, **more))
        port = Port(fake.port)
        ports.append(port)
        return fake, instruments.who(port)
    yield run
    for p in ports:
        p.close()


def heard(fake):
    return b"".join(fake.got).decode("latin-1").split("\r")


def test_who_is_who_over_usb(world):
    for i, make in enumerate((FakeNanoVna, FakeOldNanoVna, FakeOther, FakeV2, FakeLite, FakeTinySa, FakeSmallTinySa)):
        world.add(make(world, f"1-1.{i + 1}", f"ttyACM{i}"))
    got = {d["name"]: (d["family"], d["sure"]) for d in usb.scan(world.sys, world.dev)}
    assert got["NanoVNA-H4"] == ("vna", True)
    assert got["ChibiOS/RT Virtual COM Port"] == ("vna", False)            # the original: a person has to say so
    assert got["STM32 Virtual ComPort"] == ("vna", False)                    # and so does any other board on that id
    assert got["NanoVNA_V2"] == got["LiteVNA"] == ("v2", True)
    assert got["tinySA4"] == got["tinySA"] == ("sa", True)
    assert usb.family("0483", "5740", "Betaflight STM32F405", "Betaflight") == ("", False)      # it says what it is
    assert usb.family("10c4", "ea60", "CP2102N", "Silicon Labs") == ("", False)
    assert not any(f.got for f in world.fakes), "looking must not open or ask anything"


def test_the_h4(meet, world):
    fake, i = meet(FakeNanoVna)
    assert (i.model, i.version, i.most, i.high) == ("NanoVNA-H4", "1.2.52", 401, 1_500_000_000)
    assert i.breaks == [300_000_100, 900_000_300] and i.battery() == 4.012 and not i.own
    freqs, s11, s21 = i.scan(800_000_000, 1_000_000_000, 201)
    assert len(freqs) == len(s11) == len(s21) == 201 and (freqs[0], freqs[-1]) == (800e6, 1000e6)
    assert min(abs(v) for v in s11) < 0.2


def test_its_own_calibration_is_put_aside_and_given_back(meet, world):
    fake, i = meet(FakeNanoVna, applied=True)
    fake.delay = 120.0
    assert i.own
    world.on = "short"
    i.uncorrected(True)
    raw = i.scan(500_000_000, 600_000_000, 11)[1]
    assert abs(raw[0] + 1) > 0.1                                           # what the bare bridge sees
    assert not fake.applied and fake.delay == 0
    i.uncorrected(False)
    assert fake.applied and fake.delay == 120.0
    assert abs(i.scan(500_000_000, 600_000_000, 11)[1][0] + 1) < 0.01
    i.speed("precise")
    assert fake.bw == 39 and fake.n == 11
    i.uncorrected(True)
    i.finish()
    assert fake.applied and fake.bw == 0 and fake.running and (fake.f0, fake.f1, fake.n) == (50_000, 900_000_000, 401)


def test_more_points_than_it_takes(meet):
    fake, i = meet(FakeNanoVna)
    fake.points = 201
    with pytest.raises(instruments.Fewer):
        i.scan(1_000_000, 2_000_000, 401)
    assert i.most == 201 and len(i.scan(1_000_000, 2_000_000, 201)[0]) == 201


def test_the_original_without_a_mask(meet, world):
    fake, i = meet(FakeOldNanoVna)
    assert (i.model, i.most, i.high) == ("NanoVNA", 101, 900_000_000)
    freqs, s11, s21 = i.scan(800_000_000, 900_000_000, 101)
    assert len(freqs) == 101 and not i.masks and "data 0" in heard(fake)
    i.speed("normal")
    assert fake.bw == 3
    freqs, _, _ = i.scan(800_000_000, 900_000_000, 51)
    assert len(freqs) == 51


@pytest.mark.parametrize("make,model,high", [(FakeV2, "NanoVNA V2 Plus4", 4_400_000_000), (FakeLite, "LiteVNA", 6_300_000_000)])
def test_the_v2_family(meet, world, make, model, high):
    fake, i = meet(make)
    assert (i.model, i.high) == (model, high)
    assert i.battery() == (3.985 if make is FakeLite else None)
    world.on = "pad"
    freqs, s11, s21 = i.scan(2_400_000_000, 2_500_000_000, 201)
    e00, e11, track, through, leak = fake.terms(2_400_000_000)
    assert len(freqs) == 201 and freqs[0] == 2.4e9 and freqs[-1] == 2.5e9
    assert abs(s21[0]) == pytest.approx(abs(through) * 10 ** (-10.05 / 20), rel=0.01)       # the random phase is divided out
    i.speed("precise")
    assert len(i.scan(2_400_000_000, 2_500_000_000, 101)[0]) == 101
    i.finish()
    time.sleep(0.05)
    assert not fake.usb_mode


def test_a_v2_that_starts_in_the_middle_of_its_sweep(meet, world):
    fake, i = meet(FakeV2)
    run_on = fake.run_on
    fake.run_on = lambda n: run_on(n + 37)                                    # far ahead, and dropping what does not fit
    world.on = "whip868"
    freqs, s11, _ = i.scan(800_000_000, 1_000_000_000, 301)
    e = [fake.terms(f) for f in freqs]
    want = [world.network(f)[0] for f in freqs]
    got = [(m - t[0]) / (t[2] + (m - t[0]) * t[1]) for m, t in zip(s11, e)]
    assert max(abs(a - b) for a, b in zip(got, want)) < 0.005                 # each value is at its own frequency


def test_early_v2_firmware_loses_its_wrong_first_value(meet, world):
    fake, i = meet(FakeV2, firmware=(1, 1), sums=False, board=2)
    assert i.high == 3_000_000_000 and i.skip == 1
    world.on = "nothing"
    assert max(abs(v) for v in i.scan(1_000_000_000, 1_100_000_000, 51)[2]) < 0.01


def test_a_v2_in_its_bootloader(meet):
    with pytest.raises(instruments.Unknown, match="bootloader"):
        meet(FakeV2, firmware=(255, 1))


def test_a_board_that_is_no_analyzer(meet):
    with pytest.raises(instruments.Unknown, match="Nothing on that port answers"):
        meet(FakeOther)


def test_the_tinysa_ultra(meet):
    fake, i = meet(FakeTinySa)
    assert i.model == "tinySA Ultra+ ZS-407" and i.high == 7_300_000_000 and i.battery() == 3.874
    i.ready(88_000_000, 108_000_000, None, None)
    freqs, level = i.scan(88_000_000, 108_000_000, 450)
    assert len(level) == 450 and max(level) > -60 and "ultra on" not in heard(fake)
    i.ready(2_400_000_000, 2_500_000_000, 100, 10)
    assert fake.wide and fake.rbw_ == 100 and fake.att == "10"


def test_a_ten_that_is_printed_as_a_colon(meet):
    assert instruments.number("-:.000000e+01") == -100
    assert instruments.number("-9.531200e+01") == pytest.approx(-95.312)
    fake, i = meet(FakeTinySa)
    fake.exponent = lambda v: "-:.000000e+01"
    assert i.scan(88_000_000, 108_000_000, 51)[1] == [-100.0] * 51
    with pytest.raises(ValueError):
        instruments.number("nan")


def test_the_small_tinysa_has_two_plugs(meet):
    fake, i = meet(FakeSmallTinySa)
    assert (i.model, i.most, i.high) == ("tinySA", 290, 960_000_000)
    i.ready(400_000_000, 500_000_000, None, None)
    assert fake.mode == "high input"
    i.ready(1_000_000, 300_000_000, None, None)
    assert fake.mode == "low input"
    with pytest.raises(PortError, match="two inputs"):
        i.ready(100_000_000, 900_000_000, None, None)


def test_the_generator_is_quiet_before_it_is_set_and_after(meet):
    fake, i = meet(FakeSmallTinySa)
    i.send(433_920_000, -20, "fm")
    said = heard(fake)
    assert fake.out and fake.mode == "high output" and fake.f == 433_920_000 and fake.db == -20 and fake.mod == "nfm"
    assert said.index("mode high output") < said.index("output off", said.index("mode high output")) < said.index("sweep cw 433920000")
    assert said.index("level -20") < said.index("output on")
    i.finish()
    assert not fake.out and fake.mode == "low input" and fake.running
    for f, level in ((10_000_000, 5), (2_000_000_000, -20)):
        with pytest.raises(PortError):
            i.send(f, level)
    assert not i.sending


def test_a_keypad_left_open_is_said_in_words(meet):
    fake, i = meet(FakeTinySa)
    fake.keypad = True
    with pytest.raises(PortError, match="keypad is open"):
        i.scan(88_000_000, 108_000_000, 51)


def test_pulled_out_in_the_middle_of_a_sweep(meet):
    fake, i = meet(FakeNanoVna)
    fake.after = 900
    with pytest.raises(PortError) as err:
        i.scan(1_000_000, 100_000_000, 401)
    assert err.value.gone and "unplugged" in str(err.value)


def test_silence_ends_in_a_sentence(meet):
    fake, i = meet(FakeNanoVna)
    fake.mute = True
    with pytest.raises(PortError, match="stopped answering"):
        i.shell.ask("info", idle=0.2)


def test_garbage_is_not_a_measurement(meet):
    fake, i = meet(FakeNanoVna)
    fake.do_scan = lambda *a: fake.tell("100 0.1 0.2 0.3 0.4", "200 0.1 0.2 0.3")
    with pytest.raises(PortError, match="garbled"):
        i.scan(100, 200, 2)
    fake.do_scan = lambda *a: fake.tell("100 0.1 0.2 0.3 0.4")
    with pytest.raises(PortError, match="fewer points"):
        i.scan(100, 200, 2)


def test_a_wait_can_be_ended(meet):
    fake, i = meet(FakeNanoVna)
    fake.mute = True
    threading.Timer(0.15, i.shell.quit.set).start()
    began = time.monotonic()
    with pytest.raises(instruments.Stopped):
        i.shell.ask("info", idle=9)
    assert time.monotonic() - began < 1


def test_two_programs_do_not_share_a_port(world):
    fake = world.add(FakeNanoVna(world))
    a = Port(fake.port)
    with pytest.raises(PortError):
        Port(fake.port)
    a.close()
    Port(fake.port).close()
    with pytest.raises(PortError) as err:
        Port(str(world.dev / "ttyACM9"))
    assert err.value.gone


def test_the_checksum_of_a_v2_record():
    # c = ((c ^ ((c << 1) | 1)) ^ b), from 0x46, over 31 zero bytes, worked out by hand for the first steps.
    c = 0x46
    for _ in range(31):
        c = (c ^ ((c << 1) | 1)) & 0xFF
    assert instruments.checksum(bytes(31)) == c
