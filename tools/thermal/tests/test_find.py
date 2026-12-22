import os

import pytest

from thermal_camera import fake, i2c
from thermal_camera.find import Cameras, Finder, plugged


def tree(tmp_path, clock=None):
    """The I2C part of a Raspberry Pi 4's /sys: the header's bus, the display's behind its multiplexer, and HDMI's."""
    sys, dev = tmp_path / "sys", tmp_path / "dev"
    dev.mkdir()
    (sys / "bus/i2c/devices").mkdir(parents=True)
    soc = sys / "devices/platform/soc"
    places = {1: (soc / "fe804000.i2c/i2c-1", "bcm2835 (i2c@7e804000)"), 22: (soc / "fe205000.i2c/i2c-22", "bcm2835 (i2c@7e205000)"),
              10: (soc / "fe205000.i2c/i2c-22/i2c-10", "i2c-22-mux (chan_id 1)"), 20: (soc / "fef04500.i2c/i2c-20", "fef04500.i2c")}
    for n, (path, name) in places.items():
        path.mkdir(parents=True, exist_ok=True)
        (path / "name").write_text(name + "\n")
        (path / "of_node").mkdir()
        if clock and n == 1:
            (path / "of_node/clock-frequency").write_bytes(clock.to_bytes(4, "big"))
        os.symlink(path, sys / f"bus/i2c/devices/i2c-{n}")
        (dev / f"i2c-{n}").touch()
    return str(sys), str(dev)


def test_only_the_headers_bus_is_used(tmp_path):
    got = i2c.header_bus(*tree(tmp_path, 400_000))
    assert got == {"n": 1, "open": True, "clock": 400_000, "taken": {}}


def test_a_bus_that_says_no_clock_runs_at_the_usual_one(tmp_path):
    assert i2c.header_bus(*tree(tmp_path))["clock"] == 100_000


def test_no_bus(tmp_path):
    assert i2c.header_bus(str(tmp_path), str(tmp_path)) is None


def test_usb_cameras_by_their_number(tmp_path):
    def camera(n, usb):
        dev = tmp_path / f"devices/usb/1-{n}"
        (dev / "1-1:1.0/video4linux" / f"video{n}").mkdir(parents=True)
        (dev / "idVendor").write_text(usb[:4] + "\n")
        (dev / "idProduct").write_text(usb[5:] + "\n")
        node = dev / "1-1:1.0/video4linux" / f"video{n}"
        (node / "name").write_text("USB Camera\n")
        os.symlink(dev / "1-1:1.0", node / "device")
        (tmp_path / "class/video4linux").mkdir(parents=True, exist_ok=True)
        os.symlink(node, tmp_path / "class/video4linux" / f"video{n}")
    camera(0, "046d:0825")
    camera(2, "0bda:5830")
    cameras = Cameras(str(tmp_path), "/dev")
    assert plugged(str(tmp_path), "/dev") == cameras() == [{"node": "/dev/video2", "usb": "0bda:5830", "name": "USB Camera"}]
    os.unlink(tmp_path / "class/video4linux/video2")
    assert cameras() == []
    camera(4, "0bda:5830")
    assert [c["node"] for c in cameras()] == ["/dev/video4"]


class Line:
    """A bus with whatever parts are given."""

    def __init__(self, parts):
        self.parts, self.asked = parts, []

    def answers(self, address):
        return address in self.parts

    def transfer(self, address, write=b"", read=0):
        self.asked.append(address)
        return self.parts[address].transfer(address, write, read)

    def close(self):
        pass


class Stranger:
    def transfer(self, address, write=b"", read=0):
        return bytes(read)


def finder(line, clock_hz=100_000, taken=None, cameras=lambda: []):
    return Finder(lambda: {"n": 1, "open": True, "clock": clock_hz, "taken": taken or {}}, lambda n: line, cameras, lambda: [])


def test_an_array_is_found_and_said(clock):
    line = Line({0x33: fake.FakeMlx90640(lambda t: None, clock=clock, sleep=clock.sleep)})
    f = finder(line)
    found = f.look()
    assert [x["title"] for x in found] == ["MLX90640"] and f.there(found[0])
    assert f.make(found[0]).clock_hz == 100_000
    del line.parts[0x33]
    assert not f.there(found[0]) and f.look() == []


def test_a_stranger_is_asked_once(clock):
    line = Line({0x33: Stranger(), 0x68: Stranger(), 0x5A: Stranger()})
    f = finder(line)
    assert f.look() == []
    n = len(line.asked)
    for _ in range(5):
        assert f.look() == []
    assert len(line.asked) == n
    line.parts[0x33] = fake.FakeMlx90640(lambda t: None, clock=clock, sleep=clock.sleep)
    assert f.look() == []                        # it never went away, so it is still the stranger
    del line.parts[0x33]
    f.look()
    line.parts[0x33] = fake.FakeMlx90640(lambda t: None, clock=clock, sleep=clock.sleep)
    assert len(f.look()) == 1


def test_an_address_a_kernel_driver_holds_is_left_alone(clock):
    line = Line({0x33: fake.FakeMlx90640(lambda t: None, clock=clock, sleep=clock.sleep)})
    assert finder(line, taken={0x33: "video-i2c"}).look() == [] and line.asked == []


def test_what_is_missing_is_said():
    assert "I2C is off" in Finder(lambda: None, None, lambda: [], lambda: []).off()["title"]
    closed = Finder(lambda: {"n": 1, "open": False, "clock": 100_000, "taken": {}}, None, lambda: [], lambda: [])
    assert closed.look() == [] and closed.off()["steps"] == [["/etc/modules-load.d/i2c.conf", "i2c-dev"]]


def test_a_held_up_bus_is_told_in_words():
    class Stuck(Line):
        def answers(self, address):
            raise i2c.trouble(TimeoutError(110, "x"))
    f = finder(Stuck({}))
    assert f.look() == [] and "held up" in f.problem


@pytest.mark.parametrize("number, words", [(121, "does not answer"), (110, "held up"), (13, "i2c group"), (5, "does not answer")])
def test_no_error_shows_its_number(number, words):
    text = str(i2c.trouble(OSError(number, "x")))
    assert words in text and "Errno" not in text
