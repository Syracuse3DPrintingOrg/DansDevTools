"""Frames, ISO-TP and the ELM327's text, against a car that answers frame by frame."""

import threading
import time

import pytest

from vehicle import elm, fake, fakeelm, frames
from vehicle.car import Car
from vehicle.frames import Frame
from vehicle.isotp import Asker, Unit


def test_a_long_answer_needs_our_flow_control(bus):
    car, ask = bus(chatty=False)
    got = ask.ask(b"\x09\x02")
    assert [a.data[3:].decode() for a in got] == ["1FAXX0X0XER000001"]
    sent = [(i, d) for _, i, d in car.asked]
    assert sent[0] == (0x7DF, bytes([2, 9, 2, 0, 0, 0, 0, 0]))
    # To the engine itself and not to everybody, with block size and separation time 0 (ISO 15765-4 table 7).
    assert sent[1] == (0x7E0, bytes([0x30, 0, 0, 0, 0, 0, 0, 0])) and len(sent) == 2


def test_without_flow_control_the_fake_drops_its_answer_like_a_real_unit(bus):
    car, ask = bus(chatty=False)
    port = car.wires[0].port()
    port.send(0x7DF, bytes([2, 9, 2, 0, 0, 0, 0, 0]))
    assert port.recv(0.5).data[0] >> 4 == 1
    time.sleep(fake.N_BS + 0.05)
    port.send(0x7E0, bytes([0x30, 0, 0, 0, 0, 0, 0, 0]))
    assert port.recv(0.1) is None


def test_two_units_answer_one_question_at_once_in_many_frames(bus):
    car, ask = bus()
    car.units[0].stored = [f"P{n:04d}" for n in range(300, 330)]
    car.units[1].stored = [f"P{n:04d}" for n in range(700, 720)]
    got = {a.unit.key: a.data for a in ask.ask(b"\x03")}
    assert len(got["7E0"]) == 62 and len(got["7E1"]) == 42 and ask.stats.broken == 0


def test_response_pending_is_waited_for(bus):
    _, ask = bus()
    start = time.monotonic()
    got = ask.ask(b"\x22\xf1\x87", to=Unit(0x760, 0x768))
    assert got[0].data[3:] == b"DEMO-2C219-AE" and time.monotonic() - start > 0.3


def test_29_bit_addresses(bus):
    _, ask = bus()
    got = ask.ask(b"\x22\xf1\x97", to=Unit(0x18DA53F1, 0x18DAF153, True))
    assert got[0].data[3:] == b"Airbags"


class Script:
    """A port that says exactly what a test tells it to."""

    def __init__(self, *say):
        self.say, self.sent = list(say), []

    def hear(self, wanted):
        self.wanted = wanted

    def drain(self):
        pass

    def send(self, i, d, ext=False):
        self.sent.append((i, d, ext))

    def recv(self, timeout):
        if self.say:
            return Frame(*self.say.pop(0), time.time())
        time.sleep(min(timeout, 0.005))


def test_answers_to_somebody_elses_question_are_left_alone():
    p = Script((0x7E8, False, b"\x03\x41\x0d\x00\0\0\0\0"), (0x7E8, False, b"\x03\x7f\x01\x12\0\0\0\0"), (0x7E8, False, b"\x02\x43\x00\0\0\0\0\0"))
    assert [a.data for a in Asker(p).ask(b"\x03")] == [b"\x43\x00"]


def test_a_missing_frame_loses_the_answer_and_is_not_glued_over():
    p = Script((0x7E8, False, b"\x10\x14\x49\x02\x01123"), (0x7E8, False, b"\x214567890"), (0x7E8, False, b"\x23ABCDEFG"))
    ask = Asker(p)
    assert ask.ask(b"\x09\x02") == [] and ask.stats.broken == 1


def test_short_and_wrong_frames_do_not_upset_it():
    p = Script((0x7E8, False, b""), (0x7E8, False, b"\x00"), (0x7E8, False, b"\x05\x41"), (0x7E8, False, b"\x21\x00"), (0x7E8, False, b"\x10\x02\x41\0\0\0\0\0"), (0x7E8, False, b"\x03\x41\x05\x82\0\0\0\0"))
    assert [a.data for a in Asker(p).ask(b"\x01\x05")] == [b"\x41\x05\x82"]


def test_never_faster_than_a_scan_tool(bus):
    car, _ = bus()
    ask = Asker(car.wires[0].port(), gap=0.05)
    start = time.monotonic()
    for _ in range(5):
        ask.ask(b"\x01\x0c", expect=1)
    assert time.monotonic() - start >= 0.2


def test_nobody_acknowledges(bus):
    car, ask = bus(chatty=False)
    car.awake = False
    assert ask.ask(b"\x01\x00") == [] and ask.stats.unanswered == 1


def test_unplugged_is_said_in_words(bus):
    car, ask = bus()
    car.wires[0].unplugged = True
    with pytest.raises(frames.PortError, match="unplugged"):
        ask.ask(b"\x01\x00")


# A CANable with the firmware it ships with -----------------------------------------------------------

@pytest.mark.parametrize("line, frame", [
    (b"t7E8803410582000000AA", (0x7E8, False, bytes.fromhex("03410582000000AA"))), (b"T18DAF1102027E", (0x18DAF110, True, b"\x02\x7e")), (b"r1230", (0x123, False, b"")),
    (b"t7E8", None), (b"t7E88034", None), (b"tXYZ0", None), (b"", None), (b"V1.0", None), (b"t7E8903410582000000AAFF", None),
])
def test_slcan_lines(line, frame):
    got = frames.Slcan.parse(line, 1.0)
    assert got == (Frame(*frame, 1.0) if frame else None)


def test_slcan_sets_the_speed_before_it_opens_and_reads_split_lines():
    class Serial:
        in_waiting = 0

        def __init__(self):
            self.wrote, self.give = b"", [b"t7E8", b"8034105", b"82000000AA\rt12", b"3100\r"]

        def write(self, d):
            self.wrote += d

        def read(self, n):
            time.sleep(0.002)
            return self.give.pop(0) if self.give else b""

        def close(self):
            pass
    s = Serial()
    hub = frames.Slcan(s)
    port = hub.port()
    hub.up(500000, listen_only=True)
    assert s.wrote == b"C\rS6\rM1\rA1\rO\r"
    assert port.recv(1).data[2] == 0x05 and port.recv(1).id == 0x123
    port.send(0x7DF, b"\x02\x01\x00\0\0\0\0\0")
    port.send(0x18DB33F1, b"\x02\x01\x00\0\0\0\0\0", True)
    hub.close()
    assert s.wrote.endswith(b"t7DF80201000000000000\rT18DB33F180201000000000000\rC\r")


# ELM327 ---------------------------------------------------------------------------------------------

def plug(car=None, **kw):
    car = car or fake.Car(vin="1FAXX0X0XER000001")
    s = fakeelm.FakeElm(car, **kw)
    return car, s, elm.Elm(s)


@pytest.mark.parametrize("kw, copy, words", [
    ({"claims": "1.4b"}, False, "does what that version should"), ({"claims": "2.3"}, False, "does what"), ({"claims": "1.2a"}, False, "does what"),
    ({"claims": "1.5", "really": "1.3", "copy": True}, True, "was never made"), ({"claims": "2.1", "really": "1.3a", "copy": True}, True, "does not know a command"),
    ({"claims": "1.3a", "stn": "STN2120 v5.6.19", "speed": 115200}, False, "OBDLink SX r4.2"),
])
def test_what_an_adapter_says_it_is_and_what_it_is(kw, copy, words):
    _, _, e = plug(**kw)
    e.serial.right = kw.get("speed", 38400)
    about = e.start(first=e.serial.right)
    assert about["copy"] is copy and words in about["says"]


def test_something_else_on_that_port_is_not_taken_for_one(monkeypatch):
    class Board:
        baudrate, in_waiting = 115200, 0

        def reset_input_buffer(self):
            pass

        def write(self, d):
            pass

        def read(self, n):
            time.sleep(0.001)
            return b""
    monkeypatch.setattr(elm.Elm, "_stop", lambda self: None)
    clock = iter(x / 2 for x in range(100000))
    with pytest.raises(elm.ElmError, match="does not speak like an ELM327"):
        elm.Elm(Board(), clock=lambda: next(clock)).start()


@pytest.mark.parametrize("protocol, vins", [("6", True), ("2", True), ("4", True)])
def test_the_same_answers_over_an_elm(protocol, vins):
    _, _, e = plug(protocol=protocol)
    e.start()
    e.connect()
    c = Car(e)
    assert c.meet() and c.vin() == "1FAXX0X0XER000001"
    engine = c.units[0].key
    assert c.codes(3)[engine] == ["P0171", "P0442"] and c.codes(7)[engine] == ["P0302"]
    assert c.freeze()[0]["code"] == "P0171" and c.values(["0C"])["0C"] > 600


def test_a_code_list_over_several_old_messages():
    car, _, e = plug(protocol="2")
    car.units[0].stored = ["P0300", "P0301", "P0171", "P0420", "P0442"]
    e.start()
    e.connect()
    assert Car(e).codes(3)["010"] == ["P0300", "P0301", "P0171", "P0420", "P0442"]


def test_long_answers_past_sixteen_lines():
    car, _, e = plug()
    car.units[0].stored = [f"P{n:04d}" for n in range(100, 180)]
    e.start()
    e.connect()
    assert Car(e).codes(3)["7E0"] == car.units[0].stored


def test_a_copy_that_loses_lines_does_not_make_codes_up():
    car, _, e = plug(most_lines=3)
    car.units[0].stored = [f"P{n:04d}" for n in range(100, 120)]
    e.start()
    e.connect()
    assert "7E0" not in Car(e).codes(3) and "keep up" in e.note


def test_an_elm_before_2_1_does_not_wait_for_a_slow_unit():
    _, s, e = plug(claims="1.4b")
    e.start()
    e.connect()
    got = e.ask(b"\x22\xf1\x87", to=Unit(0x760, 0x768))
    assert got[0].data[3:] == b"DEMO-2C219-AE" and s.asked.count("22F187") == 2


def test_after_one_unit_it_asks_everybody_again():
    _, _, e = plug()
    e.start()
    e.connect()
    e.ask(b"\x3e\x00", to=Unit(0x760, 0x768))
    assert len(e.ask(b"\x01\x00")) == 2


def test_a_copy_that_cannot_aim_says_so():
    _, _, e = plug(claims="1.5", really="1.3", copy=True)
    e.start()
    e.connect()
    with pytest.raises(elm.ElmError, match="one module by its address") as err:
        e.ask(b"\x3e\x00", to=Unit(0x760, 0x768))
    assert err.value.kind == "cannot"


def test_ignition_off_and_unplugged():
    car, s, e = plug()
    car.awake = False
    e.start()
    with pytest.raises(elm.ElmError, match="ignition") as err:
        e.connect()
    assert err.value.kind == "silent"
    s.gone = True
    with pytest.raises(elm.ElmError, match="unplugged"):
        e.say("ATI")


def test_the_half_minute_search_can_be_stopped():
    class Slow(fakeelm.FakeElm):
        def _question(self, q):
            self.out.extend(b"SEARCHING")          # and nothing more for a long time
    e = elm.Elm(Slow(fake.Car(vin="1FAXX0X0XER000001")))
    e.start()
    start = time.monotonic()
    e.halt = lambda: time.monotonic() - start > 0.2
    with pytest.raises(elm.ElmError, match="Stopped"):
        e.connect()
    assert time.monotonic() - start < 2


@pytest.mark.parametrize("line, kind", [("CAN ERROR", "fault"), ("BUS INIT: ...ERROR", "silent"), ("LV RESET", "fault"), ("?", "cannot"), ("FB ERROR", "fault"), ("ERR94", "fault")])
def test_every_error_of_the_data_sheet_has_words(line, kind):
    _, _, e = plug()
    with pytest.raises(elm.ElmError) as err:
        e._lines(line)
    assert err.value.kind == kind and str(err.value).endswith(".") and len(str(err.value)) > 40


def test_threads_end(bus):
    car, _ = bus()
    car.wires[0].close()
    time.sleep(0.6)
    assert not [t for t in threading.enumerate() if t.name == "fake-car" and car.thread is t]

