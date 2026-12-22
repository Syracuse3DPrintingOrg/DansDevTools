"""USB testers: the drivers against fakes that speak their protocol, and what is made of the samples. No USB."""

import math
import struct
import time

import pytest

from power_monitor import charger, drivers, hid
from power_monitor.channels import check
from power_monitor.drivers.serialdev import LineError
from power_monitor.drivers.stream import Ring, thin
from power_monitor.drivers.usbtester import KM_ASK, Steady, UsbTester, command, crc8
from power_monitor.pretend import FakeFnirsi, FakePowerZ


class Clock:
    """Time that passes only when somebody waits, so a minute of samples takes no time."""

    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr("power_monitor.drivers.usbtester.time.monotonic", c)
    return c


def unit(fake, clock, model="fnb58"):
    cfg = check({"type": "usbtester", "id": "usb", "model": model})
    d = UsbTester(cfg, drivers.Context({}, hid_factory=lambda *a: fake))
    d.clock, d.sleep = clock, clock.sleep
    d.halt.wait = clock.sleep
    return d


def listen(d, fake, seconds):
    end = d.clock() + seconds
    while d.clock() < end:
        d.step(fake)


# FNIRSI ------------------------------------------------------------------------------------------------

def test_commands_carry_the_sums_every_source_gives():
    assert {c: command(c)[-1] for c in (0x81, 0x82, 0x83, 0x84, 0x85, 0x86, 0x87, 0x89)} == \
        {0x81: 0x8E, 0x82: 0x96, 0x83: 0x9E, 0x84: 0xA6, 0x85: 0xAE, 0x86: 0xB6, 0x87: 0xBE, 0x89: 0xCE}
    assert len(command(0x81)) == 64 and crc8(b"") == 0x42


@pytest.mark.parametrize("model", ["fnb58", "fnb48s", "fnb48", "c1"])
def test_a_hundred_samples_a_second_from_each_model(clock, model):
    fake = FakeFnirsi(model, clock=clock, sleep=clock.sleep)
    fake.circuit.pick("bare")
    d = unit(fake, clock, model)
    d.begin(fake)
    assert not fake.frozen                                             # it was given its pauses
    listen(d, fake, 10)
    _, rows = d.ring.after(0)
    assert 950 <= len(rows) <= 1010
    steps = [b[0] - a[0] for a, b in zip(rows, rows[1:])]
    assert min(steps) > 0 and max(steps) < 0.03                         # evenly spaced, whatever the packets did
    rd = d.take()
    assert rd.values["voltage"]["value"] == pytest.approx(5.13 - 2.0 * 0.06, abs=0.003)
    assert rd.values["power"]["value"] == pytest.approx(10.02, abs=0.03) and rd.values["temperature"]["value"] == 28.5


def test_commands_without_a_pause_freeze_it_as_the_real_one():
    fake = FakeFnirsi()
    for code in (0x81, 0x82, 0x82):
        fake.write(command(code))
    assert fake.frozen


def test_new_firmware_that_waits_to_be_asked_is_found_out(clock):
    fake = FakeFnirsi("fnb58", every_packet=True, clock=clock, sleep=clock.sleep)
    d = unit(fake, clock)
    d.begin(fake)
    listen(d, fake, 4)
    assert d.pace == 0.0                                                # it is asked after each packet from here on
    before = d.ring.n
    listen(d, fake, 5)
    assert d.ring.n - before > 450


def test_a_damaged_packet_is_left_out_and_a_wrong_crc_in_all_is_not(clock):
    fake = FakeFnirsi(clock=clock, sleep=clock.sleep)
    d = unit(fake, clock)
    d.begin(fake)
    listen(d, fake, 1)
    had, broken = d.ring.n, bytearray(fake.packet())
    broken[5] ^= 0xFF
    assert not d._believed(bytes(broken)) and d.ring.n == had
    wrong = FakeFnirsi(bad_crc=True, clock=clock, sleep=clock.sleep)
    w = unit(wrong, clock)
    w.begin(wrong)
    listen(w, wrong, 3)
    assert w.good == 0 and w.ring.n > 200                                # believed on its values, after a few
    mad = bytearray(wrong.packet())
    mad[2:6] = (9_000_000).to_bytes(4, "little")                         # 90 V from a 28 V tester
    assert not w._believed(bytes(mad))


def test_one_that_says_nothing_and_one_that_is_pulled_out(clock):
    fake = FakeFnirsi(clock=clock, sleep=clock.sleep)
    d = unit(fake, clock)                                              # never started
    with pytest.raises(LineError, match="sends no readings"):
        fake.frozen = True
        listen(d, fake, 30)
    fake = FakeFnirsi(clock=clock, sleep=clock.sleep)
    d = unit(fake, clock)
    d.begin(fake)
    listen(d, fake, 1)
    fake.unplugged = True
    with pytest.raises(hid.HidError, match="unplugged"):
        listen(d, fake, 1)


def test_the_thread_starts_ends_and_comes_back():
    fake = FakeFnirsi()
    d = UsbTester(check({"type": "usbtester", "id": "usb"}), drivers.Context({}, hid_factory=lambda *a: fake))
    assert d.read_sync().values["voltage"]["value"] > 4
    fake.unplugged = True
    with pytest.raises(Exception, match="unplugged"):
        for _ in range(40):
            time.sleep(0.05)
            d.read_sync()
    fake.unplugged, fake.started, fake.said = False, False, []
    assert d.read_sync().values["voltage"]["value"] > 4                   # plugged in again
    d.close_sync()
    assert fake.closed and not d.running


# POWER-Z ---------------------------------------------------------------------------------------------------

def test_a_power_z_is_asked_for_its_readings_and_nothing_else(clock):
    fake = FakePowerZ(clock=clock, sleep=clock.sleep)
    fake.circuit.pick("bare")
    d = unit(fake, clock, "km003c")
    d.begin(fake)
    listen(d, fake, 2)
    assert 90 <= d.ring.n <= 101
    rd = d.take()
    assert rd.values["current"]["value"] == pytest.approx(2.0, abs=0.01)     # its sign is only the way through
    assert rd.values["temperature"]["value"] == 28.5 and d.cc == pytest.approx((1.68, 0.0))
    assert {struct.unpack("<BBH", w)[2] >> 1 for w in fake.written} == {KM_ASK} == {1}
    fake.write(struct.pack("<BBH", 0x0C, 1, 0x0010 << 1))                    # its PD messages, over HID: it restarts
    assert fake.unplugged


def test_a_real_adc_answer_is_read_and_a_stranger_is_not(clock):
    fake = FakePowerZ(clock=clock, sleep=clock.sleep)
    d = unit(fake, clock, "km003c")
    d.tid = 7
    block = struct.pack("<6i", 5_034_120, -1_998_400, 0, 0, 0, 0) + struct.pack("<hHHHHHHHHH", -32768, 16520, 30, 6010, 6000, 33000, 0x8000, 0, 0, 0)
    head = struct.pack("<BBH", 0x41, 7, 10 << 6) + struct.pack("<I", 1 | 44 << 22)
    v, a, dp, dn = d._block(head + block)
    assert (v, a) == (5.03412, 1.9984) and dp == 0.601 and d.temp is None     # -32768 is "not measured"
    assert d._block(b"\x03\x07\x00\x00") is None                               # it says goodbye after ten idle seconds
    d.tid = 8
    assert d._block(head + block) is None


# What the samples say ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("v,dp,dn,cc,want,sure", [
    (0.1, 0, 0, None, "none", True), (5.1, 0.62, 0.61, None, "dcp", True), (5.1, 2.7, 2.7, None, "a12", True), (5.1, 2.7, 2.0, None, "a10", True),
    (5.1, 2.0, 2.7, None, "a5", True), (5.1, 1.2, 1.2, None, "s12", True), (5.0, 0.0, 0.0, None, "five", False), (5.05, 0.6, 0.0, None, "qc", True),
    (9.1, 3.3, 0.6, None, "qc2", True), (12.0, 0.6, 0.6, None, "qc2", True), (20.1, 3.25, 3.3, None, "qc2", True), (7.2, 0.6, 3.3, None, "qc3", True),
    (9.0, 0.0, 0.0, None, "pd", False), (20.2, 0.0, 0.0, None, "pd", False), (8.2, 0.0, 0.0, None, "other", False),
    (5.1, 0, 0, (1.68, 0.0), "c30", True), (5.1, 0, 0, (0.0, 0.93), "c15", True), (5.1, 0, 0, (0.41, 0.0), "c05", True)])
def test_a_charger_in_words(v, dp, dn, cc, want, sure):
    got = charger.fast_charge(v, dp, dn, cc)
    assert (got["id"], got["sure"]) == (want, sure) and got["title"] and got["text"].endswith(".")


def feed(v, a, seconds, t0=0.0, dp=0.6, dn=0.6):
    return [(t0 + i / 100, v, a, dp, dn) for i in range(int(seconds * 100))]


def test_a_session_begins_with_the_plug_and_ends_with_it():
    s = charger.Session()
    s.feed(feed(5.13, 0.0, 3))
    s.feed(feed(4.9, 2.0, 5, 3))
    s.feed(feed(8.8, 2.2, 5, 8, 0, 0))
    got = s.public()
    assert got["free"] == pytest.approx(5.13) and got["low"] == pytest.approx(4.9) and got["watts"] == pytest.approx(19.36)
    assert got["levels"] == [5, 9] and got["kind"] == "USB Power Delivery, 9 V"
    s.feed(feed(0.0, 0.0, 3, 13))
    assert s.public()["since"] is None and s.public()["watts"] == 0            # another charger starts from nothing


def test_cable_arithmetic_and_verdicts():
    # 5.13 V free, 60 milliohms in the charger, a cable of 115 at 2 A
    got = charger.cable((5.01, 2.0), (4.78, 2.0), 5.13)
    assert got["milliohms"] == 115 and got["good_for"] == 5 and got["drops"][2] == [3, 0.345, 1.03]
    assert charger.cable((5.01, 2.0), (4.78, 2.0))["milliohms"] == 115          # the same without the free voltage, at one current
    # The load took less through the cable. With the charger's own sag known that does not matter.
    assert charger.cable((5.01, 2.0), (5.13 - 1.5 * 0.35, 1.5), 5.13)["milliohms"] == 290
    rough = charger.cable((5.01, 2.0), (5.13 - 1.5 * 0.35, 1.5))
    assert rough["rough"] and rough["milliohms"] != 290
    for ohms, good in ((0.149, 5), (0.151, 3), (0.249, 3), (0.26, 2), (0.4, 1), (0.8, 0)):
        assert charger.cable((5.0, 1.0), (5.0 - ohms, 1.0))["good_for"] == good, ohms


@pytest.mark.parametrize("bare,through,says", [((5.0, 0.1), (4.9, 0.1), "Too little current"), ((9.0, 2.0), (5.0, 2.0), "gave 9"), ((5.0, 1.0), (5.3, 1.0), "higher with the cable")])
def test_a_measurement_that_means_nothing_is_not_a_verdict(bare, through, says):
    with pytest.raises(ValueError, match=says):
        charger.cable(bare, through)


def test_level_waits_until_it_is_still():
    lv = charger.Level()
    lv.feed(feed(5.0, 1.0, 1))
    assert lv.steady() is None                                                  # too short
    lv.feed(feed(5.0, 1.0, 1))
    assert lv.steady() == pytest.approx((5.0, 1.0))
    lv.feed([(0, 5.0, 1.0 + i / 100, 0, 0) for i in range(150)])
    assert lv.steady() is None


def test_a_count_starts_and_ends_by_itself():
    c = charger.Count("charge", "Phone", 0.0)
    c.feed(feed(5.0, 0.01, 20))
    assert c.state == "waiting"
    c.feed(feed(9.0, 2.0, 1800, 20))
    assert c.state == "running" and c.wh == pytest.approx(9.0, rel=0.002) and c.ah == pytest.approx(1.0, rel=0.002)
    c.feed(feed(9.0, 0.02, 90, 1820))                                             # the trickle
    assert c.state == "done" and "full" in c.why and c.seconds == pytest.approx(1800, abs=20)
    gone = charger.Count("charge", "Phone", 0.0)
    gone.feed(feed(5.0, 1.0, 30) + feed(0.0, 0.0, 9, 30))
    assert gone.state == "done" and "unplugged" in gone.why and gone.seconds == pytest.approx(30, abs=1)


def test_a_count_makes_nothing_up_for_time_it_did_not_see():
    c = charger.Count("charge", "Phone", 0.0)
    c.feed(feed(5.0, 1.0, 60))
    wh = c.wh
    c.feed(feed(5.0, 1.0, 1, 3660))                                                # an hour later
    assert c.missed == pytest.approx(3600, abs=1) and c.wh == pytest.approx(wh * 61 / 60, rel=0.01)


def test_what_comes_back_out_of_a_power_bank():
    runs = [{"name": "Bank", "kind": "bank", "wh": 31.45, "label": 10000}, {"name": "Phone", "kind": "charge", "wh": 9.0}, {"name": "Bank", "kind": "charge", "wh": 37.0}]
    assert charger.bank(runs) == [{"name": "Bank", "out_wh": 31.45, "in_wh": 37.0, "label": 10000, "percent": 85.0, "cells": 8500}]
    assert charger.bank(runs[:1])[0]["percent"] is None


# The samples in memory --------------------------------------------------------------------------------------------------

def test_the_ring_keeps_the_newest_and_a_readers_place():
    r = Ring(1, 100)
    for i in range(250):
        r.add(1000 + i, (i,))
    at, rows = r.after(0)
    assert at == 250 and [x[1] for x in rows] == list(range(150, 250))
    assert r.after(at) == (250, [])
    r.add(1250, (None,))
    assert math.isnan(r.after(at)[1][0][1])
    assert [x[1] for x in r.between(1200, 1203)] == [200, 201, 202] and r.between(0, 1100) == []
    r.clear()
    assert r.after(at)[1] == [] and r.between(0, 9e9) == []
    r.add(2000, (7,))
    assert [x[1] for x in r.after(at)[1]] == [7]


def test_thinning_keeps_a_dip_and_a_peak():
    rows = [(i / 100, 5.0, 1.0) for i in range(6000)]
    rows[3210] = (32.10, 4.2, 6.5)
    got = thin(rows, 900)
    assert len(got) <= 900 and min(r[1] for r in got) == 4.2 and max(r[2] for r in got) == 6.5
    assert all(b[0] > a[0] for a, b in zip(got, got[1:])) and thin(rows[:50], 900) == rows[:50]


def test_times_are_even_and_follow_the_clock():
    s = Steady(0.01)
    out = []
    for k in range(500):                                                            # packets that come up to 15 ms late, from a tester 1 % slow
        out += s.times(100 + k * 0.0404 + (0.015 if k % 3 else 0), 4)
    steps = [b - a for a, b in zip(out, out[1:])]
    assert min(steps) > 0.005 and max(steps) < 0.02 and out[-1] == pytest.approx(100 + 499 * 0.0404, abs=0.05)


def test_a_dip_inside_a_second_is_logged_and_a_calm_one_is_not(clock):
    fake = FakeFnirsi(clock=clock, sleep=clock.sleep)
    fake.circuit.pick("bare")
    d = unit(fake, clock)
    d.begin(fake)
    listen(d, fake, 1)
    assert d.take().values["voltage-low"].get("keep") is False
    listen(d, fake, 1)
    d.ring.add(clock(), (3.9, 2.0, 0.6, 0.6))
    rd = d.take()
    assert rd.values["voltage-low"]["value"] == pytest.approx(3.9) and "keep" not in rd.values["voltage-low"]
