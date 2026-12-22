"""Protocols: published examples, and every one of them there and back through a receiver's faults."""

import random

import pytest

from ir_remote import codes


def sig(p, a, c):
    return {"protocol": p, "address": a, "command": c}


def msb(s):
    return int("".join(map(str, codes.bits_of(s))), 2)


@pytest.mark.parametrize("signal,bits", [
    # The bits as they go out, as other programs print them: Samsung's and Sony's power keys, and the Toshiba key in
    # Tasmota's own page (Data 0x02FD807F, DataLSB 0x40BF01FE).
    (sig("Samsung32", 0x07, 0x02), 0xE0E040BF), (sig("SIRC", 0x01, 0x15), 0xA90), (sig("NECext", 0xBF40, 0xFE01), 0x02FD807F),
    (sig("NEC", 0x04, 0x08), 0x20DF10EF)])
def test_codes_everybody_knows(signal, bits):
    assert msb(signal) == bits


def test_panasonics_first_sixteen_bits():
    """0x4004 is what every list gives for Panasonic, whose vendor number is 2002."""
    assert f"{msb(sig('Kaseikyo', 0x200280, 0x3D)):012X}"[:4] == "4004"


def test_the_times_in_arduino_irremotes_notes():
    """The Denon frame quoted in ir_Denon.hpp: address 11, command 76, raw data ED1."""
    f = [200, 1800, 300, 750, 300, 800, 200, 800, 250, 1800, 250, 800, 250, 1800, 300, 1750, 300, 750, 300, 1800, 250, 1800, 250, 1850, 250, 750, 300, 800, 250, 800, 250]
    m = codes.decode(f)
    assert m.signal == sig("Denon", 0x11, 0x76) and not m.repeat


def bent(signal, rng, excess, clock, jitter=20, toggle=0):
    """A short press as a receiver module gives it."""
    out, t = [], codes.once(signal)
    for i, x in enumerate(t):
        out.append(max(100, round(x * clock + (excess if i % 2 == 0 else -excess) + rng.gauss(0, jitter))))
    return out


@pytest.mark.parametrize("p", list(codes.PROTOCOLS))
def test_every_protocol_through_a_bad_receiver(p):
    rng, (_, top_a, top_c) = random.Random(p), codes.PROTOCOLS[p]
    # Marks come up to five periods of the carrier longer or shorter (TSOP382), and a remote's clock is some percent off.
    # Denon's marks are only ten periods long, too short to lose five.
    spread = (-60, 0, 60, 100) if p in ("Denon", "Sharp") else (-130, -60, 0, 60, 130)
    for i in range(120):
        s = sig(p, rng.randint(0, top_a), rng.randint(0, top_c))
        got = codes.understand(bent(s, rng, rng.choice(spread), rng.uniform(0.96, 1.04)))
        if p in ("NECext", "NEC42ext") and got["signal"]["protocol"] == p[:-3]:
            continue        # one that happens to carry its own check is the plain kind
        assert got["signal"] == s and got["quality"] in ("good", "fair"), (s, got)


@pytest.mark.parametrize("p", ["RC5", "RC5X", "RC6"])
def test_the_toggle_bit_is_not_part_of_the_key(p):
    s = sig(p, 5, 0x35)
    a, b = codes.frame_of(s, 0), codes.frame_of(s, 1)
    assert a != b and codes.decode(a).signal == codes.decode(b).signal == s and (codes.decode(a).toggle, codes.decode(b).toggle) == (0, 1)


def test_a_held_key_is_one_press():
    for p in ("NEC", "Samsung32", "JVC", "SIRC", "RC5", "Denon"):
        s, times, n = sig(p, 1, 2), [], 0
        for f, gap, _ in codes.press(s):
            times += f
            n += 1
            if n == 6:
                break
            times.append(gap)
        got = codes.understand(times)
        assert got["signal"] == s and got["repeats"] == 5 and got["whole"], p


def test_what_is_no_protocol_is_kept_as_it_is_and_only_once():
    frame = [3300, 1600] + [420, 420, 420, 1230] * 30 + [420]
    one = codes.understand(frame)["signal"]
    assert one["protocol"] == "raw" and one["data"] == frame
    held = codes.understand(frame + [30_000] + frame + [30_000] + frame)
    assert held["signal"]["data"] == frame and held["repeats"] == 2
    # An air conditioner's code in two different parts is one code.
    other = [3300, 1600] + [420, 1230, 420, 420] * 20 + [420]
    two = codes.understand(frame + [29_000] + other)["signal"]["data"]
    assert two == frame + [29_000] + other


def test_a_lamp_is_not_a_remote():
    for longer in (0, 60, 90):
        got = codes.understand([x + (longer if i % 2 == 0 else -longer) for i, x in enumerate([40, 300, 35, 900, 50, 420, 45, 1200, 38, 260, 44])])
        assert got["signal"] is None and got["quality"] == "none" and "lamp" in got["says"]


def test_flickers_in_a_good_signal():
    f = codes.frame_of(sig("NEC", 4, 8))
    i = 11
    f[i:i + 1] = [f[i] // 2, 45, f[i] - f[i] // 2 - 45]
    got = codes.understand(f)
    assert got["signal"] == sig("NEC", 4, 8) and got["spikes"] == 1 and got["quality"] == "fair"


def test_noise_never_breaks_it():
    rng = random.Random(1)
    for _ in range(3000):
        got = codes.understand([rng.choice((30, 200, 560, 900, 1700, 4500, 9000, 30_000)) + rng.randrange(200) for _ in range(rng.randrange(1, 90))])
        if got["signal"]:
            codes.check(got["signal"])


@pytest.mark.parametrize("bad", [None, {}, {"protocol": "NEC"}, sig("NEC", 256, 1), sig("NEC", -1, 1), sig("NEC", True, 1), sig("What", 1, 1), {"protocol": "raw", "data": []},
                                 {"protocol": "raw", "data": [0]}, {"protocol": "raw", "data": [100] * 1025}, {"protocol": "raw", "data": [400_000] * 5}, {"protocol": "raw", "data": [100], "frequency": 455000}])
def test_signals_that_cannot_be(bad):
    with pytest.raises(codes.CodeError) as err:
        codes.check(bad)
    assert str(err.value).endswith(".")
