"""Multimeters: an OWON with its quirks, a SCPI meter on the network, and the UT61E+ behind both of its cables."""

import socketserver
import threading
import time

import pytest

from power_monitor import drivers, find
from power_monitor.channels import ChannelError, check
from power_monitor.drivers import dmm
from power_monitor.drivers.serialdev import LineError
from power_monitor.meterbench import Sorter
from power_monitor.pretend import FakeSerial, FakeUnit, FakeXdm


def owon(meter, baud=115200):
    cfg = check({"type": "dmm", "id": "m", "port": "/dev/ttyUSB0", "baudrate": baud})
    d = dmm.ScpiDmm(cfg, drivers.Context({}, serial_factory=lambda p, b, t: FakeSerial(meter, b)))
    d.period = 0.0
    d.watched = time.monotonic() + 100
    return d


def steps(d, n=4):
    """Read by hand: the port opened, and so many rounds."""
    port = d.connect()
    d.begin(port)
    for _ in range(n):
        d.step(port)
    return port


# OWON --------------------------------------------------------------------------------------------------

def test_an_owon_says_what_it_reads_and_is_never_locked():
    m = FakeXdm()
    d = owon(m)
    steps(d)
    rd = d.take()
    assert rd.values["voltage"]["value"] == pytest.approx(12.03, abs=0.05) and rd.values["voltage"]["text"].endswith(" V")
    assert rd.values["function"]["text"] == "DC Voltage" and "XDM1041" in rd.info["identity"] and d.now.auto is True
    assert not m.locked and not [c for c in m.heard if "?" not in c]                 # it was only asked


def test_a_value_of_the_function_before_is_never_shown_in_the_new_unit():
    """12.03 V read as 12.03 ohms: the meter answers late, and with the old value, after a change."""
    m = FakeXdm()
    d = owon(m)
    port = steps(d, 3)
    m.answer("CONF:RES AUTO")
    m.changed = time.monotonic()                                                       # somebody pressed its button
    seen, end = [], time.monotonic() + 3.2
    while time.monotonic() < end:
        d.step(port)
        if d.now.func == "ohm" and d.now.value is not None:
            seen.append(d.now.value)
    assert seen and min(seen) > 500
    assert d.changed == 2 and all(r[1] != r[1] or r[1] > 500 for r in d.ring.after(0)[1])       # and the line starts anew


def test_an_open_line_has_no_number():
    m = FakeXdm(func="ohm", clock=lambda: 2.0)                                          # nothing between the probes
    d = owon(m)
    steps(d)
    item = d.take().values["resistance"]
    assert item["value"] is None and item["text"] == "Open" and d.now.over


@pytest.mark.parametrize("version,mode,want", [("V4.3.0", "cont", "cont"), ("V4.3.0", "diode", "diode"), ("V2.1.0", "cont", "cont"), ("V2.1.0", "diode", "diode")])
def test_diode_and_continuity_are_told_apart_on_old_firmware(version, mode, want):
    m = FakeXdm(version, mode)
    d = owon(m)
    steps(d)
    assert d.now.func == want and ("MEAS1:SHOW?" in m.heard) == (version == "V2.1.0")


def test_answers_to_commands_that_ask_nothing_are_not_readings():
    m = FakeXdm("V2.1.2")                                                               # OK, nOK, nOK after each
    d = owon(m)
    port = steps(d, 2)
    port.write(b"CONF:CAP AUTO\n")
    end = time.monotonic() + 2.6
    while time.monotonic() < end:
        d.step(port)
    assert d.now.func == "cap" and d.now.value == pytest.approx(47.2e-9, rel=0.01)


def test_a_meter_that_stops_for_three_seconds_is_waited_for_and_stays_in_step():
    m = FakeXdm(func="temp")
    d = owon(m)
    port = steps(d, 3)
    m.stopped = time.monotonic() + 1.3
    for _ in range(3):
        d.step(port)
    for _ in range(4):
        d.step(port)
    assert d.missed == 0 and d.now.func == "temp" and 20 < d.now.value < 27


def test_the_wrong_speed_and_a_pulled_cable():
    with pytest.raises(LineError, match="no answer from the multimeter"):
        steps(owon(FakeXdm(), baud=9600))
    d = owon(FakeXdm())
    port = steps(d, 2)
    port.dev.gone = True
    with pytest.raises(LineError):
        d.step(port)


def test_an_owon_is_set_from_here():
    m = FakeXdm()
    d = owon(m)
    d.period = 0.01
    d.read_sync()
    d.set_function("freq")
    end = time.monotonic() + 6
    while time.monotonic() < end and d.now.func != "freq":
        time.sleep(0.05)
    assert d.now.func == "freq" and d.now.value == pytest.approx(60.01, abs=0.1)
    d.close_sync()
    assert m.closed


# Another meter, on the network -----------------------------------------------------------------------------

class Bench(socketserver.BaseRequestHandler):
    said = {"*IDN?": "Siglent Technologies,SDM3055,SDM00000,1.01.01.25", "FUNC?": '"CURR:AC"', "READ?": "+1.23400000E-02"}

    def handle(self):
        for line in self.request.makefile("rb"):
            answer = self.said.get(line.decode().strip())
            if answer:
                self.request.sendall(answer.encode() + b"\n")


@pytest.fixture
def bench():
    s = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Bench)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    yield s.server_address[1]
    s.shutdown()


def test_any_scpi_meter_on_the_network(bench, monkeypatch):
    d = dmm.ScpiDmm(check({"type": "dmm", "id": "m", "model": "scpi", "transport": "tcp", "host": "127.0.0.1", "tcp_port": bench}), drivers.Context({}))
    d.watched = time.monotonic() + 100
    steps(d, 3)
    assert d.take().values["ac-current"]["value"] == 0.01234
    monkeypatch.setitem(Bench.said, "READ?", "+9.90000000E+37")
    steps(d, 3)
    assert d.now.over


def test_who_answered_is_told_by_its_model():
    """An Owon meter and an Owon supply both say OWON."""
    at = {"port": "/dev/ttyUSB0"}
    assert find.instrument("OWON,XDM1041,2212345,V4.3.0,3", at)["config"] == {"type": "dmm", "model": "owon-xdm", **at}
    assert find.instrument("OWON,SPE3103,0000,FV:V1.0", at)["config"]["type"] == "scpi"
    got = find.instrument("Siglent Technologies,SDM3055,SDM00000,1.01", {"host": "192.0.2.7"})
    assert got["config"] == {"type": "dmm", "model": "scpi", "host": "192.0.2.7", "transport": "tcp"} and "SDM3055" in got["title"]
    assert find.instrument("RIGOL TECHNOLOGIES,DS1054Z,DS1,00.04", at) is None and find.instrument("", at) is None


# UNI-T ------------------------------------------------------------------------------------------------------------

def unit(fake):
    d = dmm.UnitDmm(check({"type": "dmm", "id": "m", "model": "ut61eplus"}), drivers.Context({}, hid_factory=lambda *a: fake))
    d.period = 0.0
    d.watched = time.monotonic() + 100
    return d


@pytest.mark.parametrize("chip", ["cp2110", "ch9329", "ch9329-fast"])
def test_a_unit_through_each_of_its_cables(chip):
    fake = FakeUnit(chip)
    d = unit(fake)
    steps(d, 2)
    rd = d.take()
    assert rd.values["voltage"]["value"] == 3.3012 and rd.values["voltage"]["text"] == "3.3012 V" and rd.info["identity"] == "UNI-T UT61E+"
    assert {bytes(w) for w in fake.written} == {bytes.fromhex("abcd035f01da"), bytes.fromhex("abcd035e01d9")}      # its name and its reading


def test_a_unit_that_was_not_told_to_send():
    d = unit(FakeUnit(sending=False))
    with pytest.raises(LineError, match="meter sends nothing"):
        steps(d, 10)


@pytest.mark.parametrize("mode,rng,text,flags,func,value,extra", [
    (0x06, 1, " 4.7012", (0, 0, 0), "ohm", 4701.2, ()), (0x06, 5, "  22.01", (0, 4, 0), "ohm", 22.01e6, ()), (0x09, 0, "  4.700", (0, 0, 0), "cap", 4.7e-9, ()),
    (0x09, 4, " 220.00", (0, 0, 0), "cap", 220e-6, ()), (0x03, 0, "-12.345", (0, 0, 1), "dcv", -0.012345, ()), (0x0C, 1, " 1200.0", (0, 0, 0), "dca", 0.0012, ()),
    (0x04, 2, " 1.2500", (0, 0, 0), "freq", 1250.0, ()), (0x00, 2, " 239.10", (0, 1, 0), "acv", 239.1, ("Over 30 V",)), (0x02, 1, " 5.0000", (2, 2, 0), "dcv", 5.0, ("Hold", "Low battery")),
    (0x06, 0, "    OL ", (0, 0, 0), "ohm", None, ()), (0x0B, 0, "   70.7", (0, 0, 0), "temp", 21.5, ()), (0x14, 0, "   EF  ", (0, 0, 0), "ncv", 0, ()), (0x14, 0, "    ---", (0, 0, 0), "ncv", 3, ())])
def test_frames_in_base_units(mode, rng, text, flags, func, value, extra):
    body = bytes((mode, 0x30 | rng)) + text.encode() + bytes((0, 0)) + bytes(0x30 | f for f in flags)
    s = dmm.read_unit(body)
    assert s.func == func and (s.value is None if value is None else s.value == pytest.approx(value)) and set(extra) <= set(s.flags)
    assert s.over == (value is None)


def test_ac_and_dc_by_turns_are_two_readings():
    fake = FakeUnit("ch9329")
    fake.mode, fake.text = 0x19, " 1.6100"
    d = unit(fake)
    steps(d, 6)
    values = d.take().values
    assert values["voltage"]["value"] == 1.61 and values["ac-voltage"]["value"] == 0.05
    assert {round(r[1], 4) for r in d.ring.after(0)[1]} == {1.61}                    # the line does not jump between them


def test_a_damaged_frame_is_passed_over():
    good, buf = dmm.frame(b"\x02\x30 3.3012" + bytes((0, 0, 0x30, 0x30, 0x30))), bytearray()
    assert good[:3] == b"\xab\xcd\x10" and len(good) == 19
    bad = bytearray(good)
    bad[8] ^= 1
    buf += b"\x00\xab" + bad + good[:7]
    assert dmm.unframe(buf) is None
    buf += good[7:]
    assert dmm.unframe(buf) == good[3:-2] and not buf


# On the page ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("value,unit_,counts,want", [
    (12.0345, "V", 55000, ("12.034", "V")), (0.0456, "V", 55000, ("45.600", "mV")), (0.0, "V", 55000, ("0.0000", "V")), (-3.1, "V", 55000, ("-3.1000", "V")),
    (4701.2, "\u03a9", 55000, ("4.7012", "k\u03a9")), (47e-9, "F", 55000, ("47.000", "nF")), (230.44, "V", 6000, ("230.4", "V")), (21.72, "C", 55000, ("21.7", "\u00b0C")), (None, "\u03a9", 55000, ("OL", "\u03a9"))])
def test_a_reading_as_a_display_has_it(value, unit_, counts, want):
    assert dmm.face(value, unit_, counts) == want


def run(sorter, values, t=0.0, step=0.15):
    for v in values:
        sorter.feed(t, v)
        t += step
    return t


def test_sorting_judges_each_part_once():
    nan = float("nan")
    s = Sorter("ohm", 990, 1010)
    t = run(s, [nan, 600, 850, 998, 999, 998, 999, 998, 998, 998])
    assert (s.good, s.bad) == (1, 0) and s.last["value"] == pytest.approx(998.4, abs=1)
    t = run(s, [1050] * 8, t)                                                                    # still the same part: no gap between them
    assert (s.good, s.bad) == (1, 0)
    t = run(s, [nan, nan, 1050, 1050, 1050, 1051, 1050], t)
    t = run(s, [nan, 0.2, 0.2, 0.2, 0.2, 0.2], t)                                                 # a short is a bad part, not a gap
    assert (s.good, s.bad) == (1, 2) and [p[1] for p in s.parts] == [True, False, False]


def test_a_gap_between_capacitors_is_near_nothing():
    s = Sorter("cap", 90e-9, 110e-9)
    run(s, [2e-11, 2e-11, 101e-9, 101e-9, 101e-9, 101e-9, 101e-9, 3e-11, 70e-9, 70e-9, 70e-9, 70e-9, 70e-9])
    assert (s.good, s.bad) == (1, 1)


@pytest.mark.parametrize("cfg", [{"model": "ut999"}, {"model": "owon-xdm", "port": "/etc/passwd"}, {"model": "owon-xdm", "transport": "tcp", "host": "a b"}, {"model": "ut61eplus", "which": "a\nb"}, {"model": "scpi", "transport": "tcp"}])
def test_settings_are_checked(cfg):
    with pytest.raises(ChannelError):
        check({"type": "dmm", "id": "m", **cfg})
