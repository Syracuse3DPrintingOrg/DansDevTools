"""The FLIR camera: its frames, its descriptors, and the stream put together again. Nothing here needs one."""

import ctypes
import struct

import numpy as np
import pytest

from thermal_camera import fff, flir, sensors
from thermal_camera.find import Finder, Flirs

CAL = fff.Info(15000.0, 0.02, 1420.0, 1.0, -2500, -20.0, 150.0, 20.0, 53.6, "FLIR Test")
never = lambda: False  # noqa: E731
info = lambda data: fff.camera(fff.records(data).get(fff.CAMERA))  # noqa: E731


def tail(cal=CAL, kind=0x20, at=128):
    """The twelve rows after the picture: an FFF header, an index of two records, and CameraInfo."""
    rows = bytearray(12 * 160 * 2)
    rows[:8] = b"FFF\0UVC\0"
    struct.pack_into("<III", rows, 20, 100, 64, 2)
    struct.pack_into("<HHIIII", rows, 64, 1, 2, 0, 2, 0, 38400)
    struct.pack_into("<HHIIII", rows, 96, kind, 0, 116, 1, at, 2476)
    for offset, value in ((0x20, 0.95), (0x28, cal.around + 273.15), (0x58, cal.r1), (0x5C, cal.b), (0x60, cal.f), (0x90, cal.high + 273.15), (0x94, cal.low + 273.15), (0x1B4, cal.view), (0x30C, cal.r2)):
        struct.pack_into("<f", rows, 128 + offset, value)
    struct.pack_into("<i", rows, 128 + 0x308, cal.o)
    rows[128 + 0xD4:128 + 0xD4 + len(cal.model)] = cal.model.encode()
    return bytes(rows)


def frame(celsius, cal=CAL, emissivity=1.0, around=20.0):
    scene = np.broadcast_to(np.asarray(celsius, dtype=float), (120, 160))
    numbers = emissivity * fff.counts(cal, scene) + (1 - emissivity) * fff.counts(cal, around)
    return np.round(numbers).astype("<u2").tobytes() + tail(cal)


def test_the_calibration_is_read_from_the_frame():
    got = info(tail())
    assert (got.o, got.model) == (-2500, "FLIR Test")
    assert (got.r1, got.r2, got.b, got.f, got.low, got.high, got.around, got.view) == pytest.approx((15000, 0.02, 1420, 1, -20, 150, 20, 53.6), abs=1e-3)


@pytest.mark.parametrize("spoilt", [b"", b"FFF\0", bytes(3840), tail(kind=0x21), tail(at=3000), tail()[:900],
                                    tail(fff.Info(0.0, 0.02, 1420.0, 1.0, -2500, -20, 150, 20, 53, "x")), tail(fff.Info(float("nan"), 0.02, 1420.0, 1.0, -2500, -20, 150, 20, 53, "x")),
                                    b"FFF\0" + b"\xff" * 3836])
def test_a_calibration_that_is_not_there_is_not_made_up(spoilt):
    with pytest.raises(ValueError):
        info(spoilt)


def test_temperatures_against_numbers_worked_out_by_hand():
    """15000 / (0.02 * (8000 - 2500)) + 1 = 137.3636; 1420 / ln of that = 288.47 K."""
    assert fff.temperatures(CAL, np.array([8000]))[0] == pytest.approx(288.473 - 273.15, abs=0.01)


def test_there_and_back_over_the_whole_range():
    want = np.linspace(-20, 150, 50)
    assert np.abs(fff.temperatures(CAL, fff.counts(CAL, want)) - want).max() < 1e-6
    mixed = 0.6 * fff.counts(CAL, want) + 0.4 * fff.counts(CAL, 25.0)
    assert np.abs(fff.temperatures(CAL, mixed, 0.6, 25.0) - want).max() < 1e-6
    assert np.isfinite(fff.temperatures(CAL, np.array([0, 65535]), 0.1, 100.0)).all()


# The stream ----------------------------------------------------------------------------------------

def packets(body, turn, end=True, size=1022):
    parts = [body[i:i + size] for i in range(0, len(body), size)]
    return [bytes([2, 0x80 | turn | (2 if end and i == len(parts) - 1 else 0)]) + p for i, p in enumerate(parts)]


def test_frames_are_put_together_and_spoilt_ones_left_out():
    size, body = 42240, frame(25.0)
    join = flir.Joiner(size)
    run = lambda some: [f for f in map(join.add, some) if f]  # noqa: E731
    assert run(packets(body, 0)[20:]) == []                      # joined halfway
    assert run(packets(body, 1)) == [body]
    assert run(packets(body, 0)[:-1]) == []                      # its last packet was lost
    assert run(packets(body, 1)) == [body]
    assert run(packets(body, 0, end=False)) == []                # no end marked: the next one's turn ends it
    assert run(packets(body, 1)[:1]) == [body]
    assert run(packets(body, 1)[1:]) == [body]
    some = packets(body, 0)
    some[4] = bytes([2, 0xC0]) + some[4][2:]                     # the camera says that something went wrong
    assert run(some) == []
    some = packets(body, 1)
    run(some[:5])
    join.lost()
    assert run(some[5:]) == []
    assert run([b"", b"\x0c", b"\x00\x00", b"\xff\x80ab"]) == []
    assert run(packets(body, 0)) == [body]                       # rubbish before it does it no harm


def interface(n, setting, kind, sub):
    return bytes([9, 4, n, setting, 0, kind, sub, 0, 0])


def offered(raw=b"F7M0"):
    """The descriptors of a FLIR C5, those that matter."""
    form = lambda sub, n, name, size: bytes([size, 0x24, sub, n, 1]) + name + bytes(size - 9)  # noqa: E731
    pic = lambda sub, w, h, size=38: bytes([size, 0x24, sub, 1, 0]) + struct.pack("<HH", w, h) + bytes(size - 9)  # noqa: E731
    return (bytes([18, 1]) + bytes(16) + interface(0, 0, 14, 1) + bytes([7, 5, 0x81, 3, 16, 0, 8]) + interface(1, 0, 14, 2) + form(4, 1, b"YUY2", 27) + pic(5, 640, 480) +
            form(16, 2, raw, 28) + pic(17, 160, 132) + interface(1, 1, 14, 2) + bytes([7, 5, 0x87, 5, 0, 4, 1]) + interface(2, 0, 6, 1) + bytes([7, 5, 0x82, 2, 0, 2, 0]))


def test_the_measurement_is_found_in_the_descriptors():
    assert flir.layout(offered()) == flir.Layout(control=0, video=1, setting=1, endpoint=0x87, packet=1024, raw=2, plain=1, width=160, height=132)
    assert flir.layout(offered(b"MJPG")) is None and flir.layout(b"") is None and flir.layout(offered()[:60]) is None and flir.layout(b"\0" * 40) is None


def test_usb_calls_are_numbered_as_the_kernel_does():
    if ctypes.sizeof(ctypes.c_void_p) == 8:
        assert (flir.CONTROL, flir.SUBMITURB, flir.REAPURBNDELAY, flir.IOCTL) == (0xC0185500, 0x8038550A, 0x4008550D, 0xC0105512)
        assert flir._IsoUrb.each.offset == 56
    assert (flir.SETINTERFACE, flir.CLAIM, flir.DISCONNECT, flir.CONNECT) == (0x80085504, 0x8004550F, 0x5516, 0x5517)


# The sensor ----------------------------------------------------------------------------------------

def camera(clock, frames, after=None):
    class Stream:
        closed = False

        def __init__(self, port):
            self.frames = list(frames)

        def frame(self, timeout):
            clock.sleep(0.115 if self.frames or after else timeout)
            return self.frames.pop(0) if self.frames else after

        def close(self):
            Stream.closed = True
    s = flir.Flir("1-1", Stream, clock, clock)
    s.open()
    return s, Stream


def test_a_picture_in_celsius_with_the_emissivity_asked_for(clock):
    scene = np.full((120, 160), 25.0)
    scene[10, 150] = 88.0
    s, _ = camera(clock, [frame(scene, emissivity=0.9, around=20.0)] * 2)
    got = s.read(0.9, None, never)
    assert got.picture.shape == (120, 160) and got.picture.dtype == np.float32 and got.reflected == pytest.approx(20, abs=1e-3)
    assert got.picture[10, 150] == pytest.approx(88, abs=0.05) and got.picture[0, 0] == pytest.approx(25, abs=0.05)
    facts = s.facts()
    assert (facts["title"], facts["low"], facts["high"], facts["lenses"]) == ("FLIR Test", -20, 150, ["54"])
    assert s.lenses["54"] == pytest.approx((53.6, 41.5), abs=0.1)
    assert s.read(1.0, 60.0, never).reflected == 60


def test_the_range_is_followed_when_it_is_changed_on_the_camera(clock):
    other = fff.Info(9000.0, 0.05, 1400.0, 1.0, -3000, 0.0, 400.0, 20.0, 53.6, "FLIR Test")
    s, _ = camera(clock, [frame(30.0), frame(300.0, other)])
    assert s.read(1.0, None, never).picture[5, 5] == pytest.approx(30, abs=0.05)
    assert s.read(1.0, None, never).picture[5, 5] == pytest.approx(300, abs=0.2) and s.high == 400


def test_no_temperatures_without_a_calibration(clock):
    s, _ = camera(clock, [], after=frame(25.0)[:38400] + bytes(3840))
    with pytest.raises(sensors.SensorError, match="without its calibration"):
        s.read(1.0, None, never)


def test_a_silent_camera_and_its_end(clock):
    s, stream = camera(clock, [frame(25.0)])
    assert s.read(1.0, None, never) is not None
    with pytest.raises(sensors.Silent):
        s.read(1.0, None, never)
    s.close()
    assert stream.closed and s.stream is None and s.read(1.0, None, lambda: True) is None


# Finding it ----------------------------------------------------------------------------------------

def plug(root, port, usb, driver=True):
    here = root / "bus/usb/devices" / port
    (here / f"{port}:1.0").mkdir(parents=True)
    (here / "idVendor").write_text(usb[:4] + "\n")
    (here / "idProduct").write_text(usb[5:] + "\n")
    if driver:
        (here / f"{port}:1.0/driver").mkdir()
    return here


def test_it_is_found_with_or_without_a_driver(tmp_path, monkeypatch):
    mended = []
    monkeypatch.setattr(flir, "give_back", mended.append)
    plug(tmp_path, "1-1.1", "046d:0825")
    flirs = Flirs(str(tmp_path))
    f = Finder(lambda: None, None, lambda: [], flirs)
    assert f.look() == []
    here = plug(tmp_path, "1-1.2", "09cb:100b", driver=False)
    for _ in range(3):
        assert [(x["id"], x["port"]) for x in f.look()] == [("flir", "1-1.2")]
    assert mended == ["1-1.2"] and f.there(f.look()[0])          # given back once, not every few seconds
    assert isinstance(f.make({"kind": "flir", "port": "1-1.2"}), flir.Flir)
    assert Flirs(str(tmp_path / "none"))() == []
    here.rename(tmp_path / "gone")
    assert not f.there({"kind": "flir", "port": "1-1.2"}) and f.look() == []


def test_what_is_wrong_is_said(tmp_path):
    with pytest.raises(sensors.SensorError, match="unplugged"):
        flir.Stream("1-9", str(tmp_path), str(tmp_path))
    here = plug(tmp_path, "1-1", "09cb:100b")
    (here / "busnum").write_text("1\n")
    (here / "devnum").write_text("7\n")
    (here / "descriptors").write_bytes(offered(b"MJPG"))
    with pytest.raises(sensors.SensorError, match="does not send"):
        flir.Stream("1-1", str(tmp_path), str(tmp_path))
    (here / "descriptors").write_bytes(offered())
    with pytest.raises(sensors.SensorError, match="unplugged"):
        flir.Stream("1-1", str(tmp_path), str(tmp_path))
