import time

import pytest

from nfc_tags import pretend as P
from nfc_tags.bench import Bench
from nfc_tags.pn532 import I2cLink, Pn532


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch, request):
    """The pauses the real chip needs are kept where they are what is tested."""
    if "test_wire" not in request.node.nodeid:
        monkeypatch.setattr(I2cLink, "GAP", 0.0)
        monkeypatch.setattr(P.PretendBus, "WAIT", 0.0)


class Shelf:
    """A finder with a pretend chip on the pins."""

    def __init__(self, chip, expander=False, serial=None):
        self.chip, self.bus, self.serial = chip, P.PretendBus(chip, expander), serial

    def pins(self):
        return {"on": True, "there": self.bus.there and self.serial is None, "says": ""}

    def adapters(self):
        return []

    def open(self, ident):
        return I2cLink(self.bus)


@pytest.fixture
def chip():
    return P.PretendChip()


@pytest.fixture
def reader(chip):
    r = Pn532(I2cLink(P.PretendBus(chip)))
    r.begin()
    return r


@pytest.fixture
def make_bench(tmp_path, chip):
    made = []

    def run(expander=False, known=True, demo=True):
        b = Bench(tmp_path / f"s{len(made)}", Shelf(chip, expander), demo=demo, start=False)
        if known:
            b.book.set("i2c", True)
        b.thread.start()
        made.append(b)
        return b
    yield run
    for b in made:
        b.close()


def until(bench, true, seconds=6.0):
    """Look at the state as the page does until something is so."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        s = bench.state()
        if true(s):
            return s
        time.sleep(0.03)
    raise AssertionError(f"it never happened: {s}")
