"""From volts to bytes: the decoders on drawn, noisy signals. The decoders themselves are tested in tools/header."""

import numpy as np
import pytest
from conftest import codes

from oscilloscope import decode, signals


def wire(v, rate, noise=0.03):
    x = np.clip(np.rint((np.asarray(v) + np.random.default_rng(4).normal(0, noise, len(v))) / 5 * 128 + 128), 0, 255).astype(np.uint8)
    return decode.digital(x, rate, "x")[0]


@pytest.mark.parametrize("baud,rate", [(9600, 1e6), (115200, 1e6), (460800, 4e6), (1000000, 8e6)])
@pytest.mark.parametrize("turned", [False, True])
def test_serial_at_many_speeds_and_upside_down(baud, rate, turned):
    text = b"Hello, bench! 12345\r\n"
    t = np.arange(int((len(text) * 10 + 60) / baud * rate)) / rate
    v = signals.levels(t, signals.uart_bits(text, baud, 25 / baud), 0.05 / baud)
    w = wire(3.3 - v if turned else v, rate)
    got = decode.guess([w, None], int(t[-1] * 1e9))
    assert got["kind"] == "uart" and got["result"]["baud"] == baud and got["result"]["inverted"] == turned
    assert "Hello, bench! 12345" in got["result"]["text"] and got["result"]["good"] == 1


def test_i2c_either_way_round():
    clock, data = (decode.digital(codes("i2c", 4e6, ch=ch)[:40_000], 4e6, "")[0] for ch in (0, 1))
    for wires, swap in (([clock, data], False), ([data, clock], True)):
        got = decode.guess([decode.Channel(w.name, w.first, list(w.edges)) for w in wires], 10_000_000)
        assert got["kind"] == "i2c" and got["options"]["swap"] is swap and "0x3C write 00 AF 21" in got["result"]["text"]


def test_spi_without_its_select_line():
    rate, clk, mosi, bit = 8e6, [(0.0, 0.0)], [(0.0, 0.0)], 1e-6
    at = 20e-6
    for group in (b"\x9f\x01\x02", b"\x03\xa5"):
        for byte in group:
            for k in range(7, -1, -1):
                mosi.append((at, 3.3 * (byte >> k & 1)))
                clk += [(at + bit / 2, 3.3), (at + bit, 0.0)]
                at += bit
        at += 30e-6
    t = np.arange(int(at * rate)) / rate
    got = decode.guess([wire(signals.levels(t, clk, 3e-8), rate), wire(signals.levels(t, mosi, 3e-8), rate)], int(at * 1e9))
    assert got["kind"] == "spi" and "9F 01 02 03 A5" in got["result"]["text"]


def test_a_square_wave_and_noise_are_not_data():
    square = decode.digital(codes("square", 4e6), 4e6, "")[0]
    assert decode.steady(square) and decode.guess([square, None], int(6e7)) is None
    ripple = decode.digital(codes("ripple", 24e6, 0.5, 1), 24e6, "")[0]
    assert ripple is None or not ripple.rests
    assert decode.digital(codes("flat", 1e6), 1e6, "")[0] is None


def test_a_character_cut_in_half_is_left_out():
    w = wire(signals.table("uart", 4e6)[0][5000:60_000], 4e6)
    decode.after_a_pause(w)
    assert decode.uart(w, int(55_000 / 4e6 * 1e9))["good"] == 1


def test_wires_are_cut_to_the_same_length():
    a, b = decode.Channel("a", 1, list(range(100, 10_000, 100))), decode.Channel("b", 1, list(range(100, 100_000, 1000)))
    ns = decode.shorten([a, b, None], 200_000, 50)
    assert ns == 5000 and a.edges[-1] == 5000 and b.edges[-1] == 4100
