"""The bits on SPI, and what becomes of the changes on a pin."""

import pytest

from ir_remote import codes
from ir_remote.pretend import PretendSpi, seen
from ir_remote.wire import SPI_LEAST, SPI_MOST, SpiSender, WireError, draw, pieces, times_of


def sender(spi=None):
    waits = []
    s = SpiSender(port=spi or PretendSpi(), sleep=waits.append)
    s.waits = waits
    return s


@pytest.mark.parametrize("p", list(codes.PROTOCOLS))
def test_the_carrier_and_the_code_are_in_the_bits(p):
    s = {"protocol": p, "address": 3, "command": 9}
    out = sender()
    out.send(codes.frame_of(s), codes.carrier(s))
    data, _, real = out.port.sent[-1]
    times, hz = seen(data, real)
    assert codes.decode(times).signal == s
    assert abs(hz / codes.carrier(s) - 1) < 0.001
    assert SPI_LEAST <= len(data) <= SPI_MOST and data[-1] == 0
    assert abs(sum(times) / sum(codes.frame_of(s)) - 1) < 0.0015          # rounding does not add up


def test_a_third_of_the_time_on():
    data, rate = draw([10_000], 38000)
    assert rate == 114_000 and "".join(f"{b:08b}" for b in data).startswith("100" * 380 + "0")


def test_nothing_shorter_than_dma_takes_is_sent():
    """Under 96 bytes the controller rests after every byte, and the carrier comes out broken."""
    spi = PretendSpi()
    sender(spi).send([560], 38000)
    assert len(spi.sent[0][0]) == 96


def test_a_long_signal_is_cut_in_its_silences():
    long = ([3500, 1700] + [430, 1290] * 140 + [430]) + [30_000] + ([3500, 1700] + [430, 430] * 100 + [430])
    parts = pieces(long, 38000)
    assert len(parts) == 2 and parts[0][1] == 30_000 and sum(sum(p) + a for p, a in parts) == sum(long)
    endless = [430, 1290] * 400 + [430]
    assert all(len(draw(p, 38000)[0]) <= SPI_MOST for p, _ in pieces(endless, 38000)) and len(pieces(endless, 38000)) > 1
    with pytest.raises(WireError):
        pieces([400_000], 38000)


def test_an_idle_devices_slow_clock_is_woken():
    spi = PretendSpi()
    spi.clock = 200e6
    out = sender(spi)
    out.send(codes.frame_of({"protocol": "NEC", "address": 4, "command": 8}), 38000)
    assert not out.slow and abs(seen(*[spi.sent[0][i] for i in (0, 2)])[1] - 38000) < 40


def test_a_clock_that_stays_slow_is_allowed_for():
    spi = PretendSpi()
    spi.clock, spi.wakes = 200e6, False
    out = sender(spi)
    s = {"protocol": "NEC", "address": 4, "command": 8}
    out.send(codes.frame_of(s), 38000)
    times, hz = seen(spi.sent[0][0], spi.sent[0][2])
    assert out.slow and abs(hz - 38000) < 400 and codes.decode(times).signal == s


def test_a_clock_that_drops_in_the_middle_is_noticed():
    class Drops(PretendSpi):
        def __call__(self, data, rate):
            if any(data) and not self.sent:
                self.clock = 200e6
            return super().__call__(data, rate)
    spi = Drops()
    sender(spi).send(codes.frame_of({"protocol": "NEC", "address": 4, "command": 8}), 38000)
    assert len(spi.sent) == 2 and abs(spi.sent[1][2] - 114_000) < 400


def test_changes_on_a_pin_become_times():
    assert times_of([(100, 0), (1000, 1), (10_000, 0), (14_500, 1), (15_060, 0)]) == [9000, 4500, 560]
    # A mark too short to follow: two starts in a row, and it is as if nothing had been there.
    assert times_of([(0, 1), (500, 0), (900, 0), (2000, 1), (2500, 0)]) == [500, 1500, 500]
    assert times_of([(0, 1), (500, 0), (2000, 1)]) == [500]       # it ends inside a mark
    assert times_of([]) == [] and times_of([(5, 0)]) == []
