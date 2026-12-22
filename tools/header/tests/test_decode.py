"""The decoders, on signals made from numbers: what goes in has to come out."""

import random

import pytest

from header_io import capture, decode, waves
from header_io.waves import Wire


@pytest.mark.parametrize("fmt", ["8N1", "8E1", "8O1", "7E1", "7O1", "8N2"])
@pytest.mark.parametrize("baud", [1200, 9600, 115200, 921600])
def test_serial_speed_and_format_are_worked_out(baud, fmt):
    tx = Wire("TX")
    said = b"Hello, bench 0123456789 QUICK brown fox\r\n"
    end = waves.uart(tx, 1e5, said, baud, fmt)
    got = decode.uart(tx.ch, round(end + 1e6))
    assert got["baud"] == baud
    assert bytes(i["value"] for i in got["items"]) == said
    assert got["tone"] == "ok"
    if fmt != "8N2":   # a second stop bit cannot be told from a pause
        assert got["format"] == fmt


def test_serial_on_an_rs232_plug_is_upside_down():
    tx = Wire("TX", 0)
    end = waves.uart(tx, 1e5, b"inverted line", 19200, idle=0)
    got = decode.uart(tx.ch, round(end + 5e6))
    assert got["inverted"] and got["text"] == "inverted line"


def test_serial_survives_the_kernels_timing_noise():
    rng, tx = random.Random(3), Wire("TX")
    said = b"noise of a few microseconds on every edge " * 4
    end = waves.uart(tx, 1e5, said, 19200)
    tx.ch.edges = sorted(round(t + 1500 + abs(rng.gauss(0, 3000))) for t in tx.ch.edges)
    got = decode.uart(tx.ch, round(end + 1e6))
    assert got["baud"] == 19200 and got["text"].encode() == said


def test_a_wrong_speed_is_said_not_hidden():
    tx = Wire("TX")
    end = waves.uart(tx, 1e5, bytes(range(40, 90)), 9600)
    got = decode.uart(tx.ch, round(end + 1e6), baud=19200, fmt="8N1")
    assert got["tone"] == "warn" and "not right" in got["says"]


def test_i2c_transfers():
    scl, sda = Wire("SCL"), Wire("SDA")
    t = waves.i2c(scl, sda, 1e5, 0x76, [0xD0], [0x60])
    t = waves.i2c(scl, sda, t, 0x3C, [0x00, 0xAE])
    t = waves.i2c(scl, sda, t, 0x50, [0x00], answers=False)
    got = decode.i2c(scl.ch, sda.ch, round(t))
    assert [(x["address"], x["read"], x["data"], x["ack"]) for x in got["transfers"]] == [
        (0x76, False, [0xD0], True), (0x76, True, [0x60], True), (0x3C, False, [0x00, 0xAE], True), (0x50, False, [], False)]
    assert "1 got no answer" in got["says"] and "100 kHz" in got["says"]
    assert not [i for i in got["items"] if i["kind"] == "bad" and i.get("value") == 0x60]   # a read ends unanswered


@pytest.mark.parametrize("mode", [0, 1, 2, 3])
def test_spi_in_every_mode(mode):
    clk, mosi, miso, cs = Wire("CLK", mode >> 1), Wire("MOSI", 0), Wire("MISO", 0), Wire("CS")
    t = 1e5
    for _ in range(3):
        t = waves.spi(clk, mosi, miso, cs, t, b"\x9f\x00\x00\x00", b"\x00\xef\x40\x18", mode=mode) + 20000
    got = decode.spi(clk.ch, round(t), mosi.ch, miso.ch, cs.ch)
    assert got["mode"] == mode
    assert got["bytes"] == {"mosi": [0x9F, 0, 0, 0] * 3, "miso": [0, 0xEF, 0x40, 0x18] * 3}
    assert "3 groups" in got["says"]
    assert decode.spi(clk.ch, round(t), mosi.ch, miso.ch)["bytes"]["miso"][:4] == [0, 0xEF, 0x40, 0x18]   # no select


def test_onewire_temperature():
    dq = Wire("DQ")
    t = waves.onewire(dq, 1e5, [0xCC, 0x44])
    t = waves.onewire(dq, t + 1e6, [0xCC, 0xBE] + waves.scratchpad(21.5))
    waves.onewire(dq, t + 1e6, [], present=False)
    got = decode.onewire(dq.ch, round(t + 3e6))
    assert "21.5 \u00b0C" in got["text"] and "Convert temperature" in got["text"]
    assert "3 resets, 2 answered" in got["says"]


def test_crc8_of_a_real_rom_code():
    assert decode.crc8([0x02, 0x1C, 0xB8, 0x01, 0x00, 0x00, 0x00]) == 0xA2   # Maxim application note 27


def test_what_is_it():
    found = {g["decoder"]: g for g in decode.guess(waves.example())}
    assert found["i2c"]["lines"] == {"scl": 0, "sda": 1}
    assert found["uart"]["lines"] == {"rx": 2} and "9600" in found["uart"]["says"]
    assert found["servo"]["lines"] == {"data": 3} and "1500" in found["servo"]["says"]
    clk, mosi, cs, quiet = Wire("a", 0), Wire("b", 0), Wire("c"), Wire("d")
    t = 1e5
    for _ in range(4):
        t = waves.spi(clk, mosi, None, cs, t, b"\x36\x48\x2c") + 50000
    best = decode.guess(waves.capture([mosi, quiet, clk, cs], t))
    assert best[0]["decoder"] == "spi" and best[0]["lines"] == {"clk": 2, "mosi": 0, "miso": None, "cs": 3}
    dq = Wire("DQ")
    t = waves.onewire(dq, 1e5, [0xCC, 0xBE] + waves.scratchpad(-10.125))
    assert decode.guess(waves.capture([dq], t))[0]["decoder"] == "onewire"
    fan = Wire("fan", 0)
    t = waves.pwm(fan, 1e5, 1000, 30, 40)
    assert decode.guess(waves.capture([fan], t))[0]["decoder"] == "pwm"
    assert decode.guess(waves.capture([Wire("still")], 1e6)) == []


def test_measure_counts_whole_periods_only():
    w = Wire("x", 0)
    t = waves.pwm(w, 12345, 2500, 20, 11)
    m = capture.measure(0, w.ch.edges, round(t))
    assert m["hz"] == pytest.approx(2500, rel=1e-3) and m["duty"] == pytest.approx(20, abs=0.1)
    assert m["high_ns"] == pytest.approx(80000, abs=2) and m["low_ns"] == pytest.approx(320000, abs=2) and m["steady"]
    late = w.ch.edges[1:]   # starts in the middle of a high
    m = capture.measure(1, late, round(t))
    assert m["hz"] == pytest.approx(2500, rel=1e-3) and m["duty"] == pytest.approx(20, abs=0.1)
    one = capture.measure(0, w.ch.edges[:2], round(t))
    assert one["hz"] is None and one["high_ns"] == pytest.approx(80000, abs=2)
    assert capture.measure(1, [], 1000)["level"] == 1


def test_events_a_missed_edge_is_counted_and_time_before_the_start_only_sets_the_level():
    events = [(100, 1, 4, 1), (900, 2, 4, 2), (1500, 1, 4, 3), (1700, 1, 4, 4), (2000, 2, 4, 6), (99999, 1, 4, 7)]
    cap = capture.from_events(events, [4, 5], {4: 1, 5: 1}, 500, 3000)
    a, b = cap.channels
    assert (a.first, a.edges) == (1, [400, 1000, 1500])
    assert (b.first, b.edges) == (1, [])
    assert cap.missed == 2   # the same way twice, and one the kernel's count says was dropped


def test_samples_there_and_back():
    cap = waves.example()
    data = capture.to_samples(cap, 1_000_000)
    again = capture.from_samples(data, 1_000_000, [c.name for c in cap.channels])
    for a, b in zip(cap.channels, again.channels):
        assert a.first == b.first and len(a.edges) == len(b.edges)
        assert all(abs(x - y) <= 1000 for x, y in zip(a.edges, b.edges))


def test_files():
    w = Wire("Fan 1", 0)
    waves.pwm(w, 1000, 1e6, 50, 2)
    cap = waves.capture([w], 5000)
    text = capture.vcd(cap)
    assert "$timescale 1 ns $end" in text and "$var wire 1 ! Fan_1 $end" in text
    assert text.split("$end\n#1000\n")[1].startswith("1!\n#1500\n0!\n#2000\n1!")
    rows = capture.csv(cap).splitlines()
    assert rows[0] == 'time_s,"Fan 1"' and rows[2] == "0.000001000,1" and len(rows) == 6
    again = capture.Capture.load(cap.dump(), "x")
    assert again.channels[0].edges == w.ch.edges and again.ns == 5000
