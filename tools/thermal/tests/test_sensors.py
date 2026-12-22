"""The sensors on a pretend bus: the bytes, the timing, and what happens when something goes wrong."""

import struct

import numpy as np
import pytest

from thermal_camera import fake, i2c, sensors, usbcam
from thermal_camera import mlx90640 as m
from thermal_camera.radiometry import Calm, coverage, reemit


def scene(t=None):
    y, x = np.mgrid[0:24, 0:32]
    return 22 + 0.2 * x + 0.1 * y + 60 * np.exp(-((x - 21) ** 2 + (y - 8) ** 2) / 6), np.full((24, 32), 0.93)


def never():
    return False


def mlx(clock, bus_hz=400_000, speed="normal", **more):
    chip = fake.FakeMlx90640(more.pop("scene", lambda t: scene()), clock=clock, sleep=clock.sleep, bus_hz=bus_hz, **more)
    s = sensors.Mlx90640(chip, clock_hz=int(bus_hz), sleep=clock.sleep, clock=clock, wall=clock)
    s.speed = speed
    s.open()
    return chip, s


def picture(s, n=6, e=0.93):
    got = None
    for _ in range(n):
        got = s.read(e, 24.0, never) or got
    return got


def test_the_whole_way_from_a_scene_to_a_picture(clock):
    """Bytes on the bus, both subpages, the emissivity, and column 1 on the right."""
    chip, s = mlx(clock, eeprom=fake.example_eeprom(tgc=0))
    got = picture(s)
    assert got.picture.shape == (24, 32) and got.ambient == pytest.approx(33.0, abs=0.05)
    assert np.abs(got.picture - scene()[0]).max() < 0.4
    assert np.unravel_index(got.picture.argmax(), (24, 32)) == (8, 21)


def test_the_gradient_compensation_changes_nothing_that_is_there(clock):
    chip, s = mlx(clock, eeprom=fake.example_eeprom(tgc=32))
    assert np.abs(picture(s, 40).picture - scene()[0]).max() < 0.5


@pytest.mark.parametrize("bus_hz, fast, updates", [(100_000, 4, 4), (400_000, 16, 16), (1_000_000, 32, 16)])
def test_the_rate_fits_the_clock_of_the_bus(clock, bus_hz, fast, updates):
    chip, s = mlx(clock, bus_hz, "fast")
    assert s.fastest() == fast and s.rate == updates and s.limit == ("bus" if fast < 16 else "")
    start, n = clock.t, 0
    while clock.t < start + 10:
        n += s.read(0.95, None, never) is not None
    assert n >= updates * 10 * 0.95 and s.torn == 0


def test_a_picture_that_was_written_over_while_it_was_read_is_dropped(clock):
    """At 100 kHz a picture takes 0.15 s to read. Asked for 16 a second, every one lands on the last."""
    temps = [np.full((24, 32), 20.0), np.full((24, 32), 90.0)]
    chip, s = mlx(clock, 100_000, scene=lambda t: (temps[int(t * 16) % 2], np.full((24, 32), 0.95)))
    s.set_rate(16)
    got = [s.read(0.95, 24.0, never) for _ in range(6)]
    assert s.torn >= 4 and not any(got)
    assert s.rate < 16                           # and it slows down by itself until they come through whole
    for _ in range(12):
        s.read(0.95, 24.0, never)
    assert s.good > 0 and s.rate <= 4 and s.limit == "bus"


def test_reads_are_short_enough_for_a_bus_with_a_short_timeout(clock):
    """Another tool may have set the bus to give up after 0.1 s. At 100 kHz that is 1100 bytes."""
    chip, s = mlx(clock, 100_000)
    longest, plain = [0], chip.transfer
    chip.transfer = lambda a, w=b"", r=0: (longest.__setitem__(0, max(longest[0], r)), plain(a, w, r))[1]
    picture(s)
    assert 0 < longest[0] <= 256


def test_nothing_is_ever_written_to_the_sensors_memory(clock):
    chip, s = mlx(clock)
    writes, plain = set(), chip.transfer
    chip.transfer = lambda a, w=b"", r=0: (writes.add(int.from_bytes(w[:2], "big")) if len(w) > 2 else None, plain(a, w, r))[1]
    s.set_speed("fast")
    picture(s, 20)
    assert writes == {m.STATUS, m.CONTROL}


def test_a_sensor_that_is_unplugged_and_one_that_stops(clock):
    chip, s = mlx(clock)
    picture(s)
    chip.frozen = True
    with pytest.raises(sensors.Silent, match="stopped measuring"):
        picture(s)
    chip.frozen, chip.gone = False, True
    with pytest.raises(i2c.NoAnswer):
        picture(s)


def test_a_bus_too_fast_for_the_calibration(clock):
    """The calibration memory is good for 400 kHz. At 1 MHz it is read twice, and a difference is said."""
    chip = fake.FakeMlx90640(lambda t: scene(), clock=clock, sleep=clock.sleep, bus_hz=1_000_000)
    plain, n = chip._word, [0]

    def word(address):
        n[0] += 1
        return plain(address) ^ (1 if address == 0x2500 and n[0] > 832 else 0)
    chip._word = word
    s = sensors.Mlx90640(chip, clock_hz=1_000_000, sleep=clock.sleep, clock=clock)
    with pytest.raises(sensors.SensorError, match="too fast"):
        s.open()


def test_a_dead_pixel_does_not_show(clock):
    chip, s = mlx(clock, eeprom=fake.example_eeprom(broken=(200,), outliers=(411,)))
    assert np.abs(picture(s).picture - scene()[0]).max() < 6


def test_which_melexis_part_it_is(clock):
    chip = fake.FakeMlx90640(lambda t: scene(), clock=clock, sleep=clock.sleep)
    assert sensors.melexis_kind(chip) == "mlx90640"
    chip.eeprom[0x0A] = 0x0040
    assert sensors.melexis_kind(chip) == "mlx90641"
    chip.eeprom[0x0F] = 0
    assert sensors.melexis_kind(chip) == ""      # something else that lives at 0x33


class Fake41:
    """The MLX90641 as the driver sees it: rows of both subpages side by side in its RAM (datasheet figure 13)."""

    def __init__(self, clock, picture):
        from thermal_camera import mlx90641 as n
        self.n, self.clock, self.sub, self.status, self.control = n, clock, 1, 0, 0x0901
        self.eeprom = fake.example_eeprom_41(broken=(40,))
        self.cal, self.ram, self.picture, self.next = n.Calibration(self.eeprom), {}, picture, clock() + 0.1

    def transfer(self, address, write=b"", read=0):
        at = int.from_bytes(write[:2], "big")
        if len(write) == 4:
            value = int.from_bytes(write[2:], "big")
            if at == m.STATUS:
                self.status &= ~8 | value
            else:
                self.control = value
            return b""
        while self.clock() >= self.next:
            self.sub, self.next = self.sub ^ 1, self.next + 1 / m.RATES[self.control >> 7 & 7]
            words = fake.signal_41(self.cal, np.fliplr(self.picture).reshape(-1), 0.95, 24, 33, 3.3, 9734, self.sub)
            words = np.round(words).astype(int) & 0xFFFF
            for i in range(192):
                self.ram[0x400 + i // 32 * 0x40 + self.sub * 0x20 + i % 32] = int(words[i])
            self.ram.update({0x580 + i: int(w) for i, w in enumerate(words[192:])})
            self.status = 8 | self.sub
        self.clock.sleep((read + 4) * 9 / 400_000)
        read_one = lambda a: self.eeprom[a - 0x2400] if a >= 0x2400 and a < 0x8000 else {m.STATUS: self.status, m.CONTROL: self.control}.get(a, self.ram.get(a, 0))  # noqa: E731
        return b"".join(read_one(at + i).to_bytes(2, "big") for i in range(read // 2))


def test_the_mlx90641_through_its_driver(clock):
    y, x = np.mgrid[0:12, 0:16]
    picture = 21 + 0.3 * x + 40 * np.exp(-((x - 4) ** 2 + (y - 3) ** 2) / 3)
    s = sensors.Mlx90641(Fake41(clock, picture), clock_hz=400_000, sleep=clock.sleep, clock=clock, wall=clock)
    s.open()
    got = [s.read(0.95, 24.0, never) for _ in range(5)][-1]
    off = np.sort(np.abs(got.picture - picture).reshape(-1))
    assert off[-2] < 0.1 and off[-1] < 3                    # the last one is the dead pixel, on the flank of a hot spot


class Registers:
    """A part with 8-bit registers."""

    def __init__(self, values):
        self.values = values

    def transfer(self, address, write=b"", read=0):
        assert len(write) == 1, "nothing may be written to a part that is not known"
        return bytes(self.values(write[0] + i) for i in range(read))


def grid_eye(picture, ambient=24.0):
    raw = np.round(np.asarray(picture)[::-1, ::-1].reshape(-1) * 4).astype(int) & 0xFFF
    t = round(abs(ambient) * 16) | (0x800 if ambient < 0 else 0)
    data = {0x0E: t & 0xFF, 0x0F: t >> 8, **{0x80 + i: (raw[i // 2] >> (8 * (i % 2))) & 0xFF for i in range(128)}}
    return Registers(lambda r: data.get(r & 0xFF, 0))


def test_the_grid_eye(clock):
    """Panasonic's tables: -0.25 C is 0xFFF in a pixel and 0x804 in the thermistor. Pixel 64 is at the top left."""
    assert sensors.thermistor(b"\x04\x08") == -0.25 and sensors.thermistor(b"\x90\x01") == 25 and sensors.thermistor(b"\x40\x09") == -20
    cells = sensors.grid(b"\xff\x0f" + b"\x64\x00" * 62 + b"\x9c\x0f")
    assert cells[7, 7] == -0.25 and cells[0, 0] == -25 and cells[3, 3] == 25
    y, x = np.mgrid[0:8, 0:8]
    want = 22 + x + 0.25 * y
    s = sensors.Amg8833(grid_eye(want), sleep=clock.sleep, clock=clock, wall=clock)
    s.open()
    assert np.allclose(s.read(1.0, None, never).picture, want)


def test_other_parts_at_the_grid_eyes_address_are_left_alone():
    assert sensors.is_grid_eye(grid_eye(np.random.default_rng(1).normal(25, 1, (8, 8))), 0x69)
    clock_chip = Registers(lambda r: [0x12, 0x34, 0x09, 0x02, 0x22, 0x12, 0x26, 0, 0, 0, 0, 0, 0, 0, 0x1C, 0x88, 0, 0x19, 0x40][r % 19])      # a DS3231
    motion = Registers(lambda r: (r * 37 + 11) & 0xFF if r < 0x80 else 0)                                                                    # an MPU-6050
    assert not sensors.is_grid_eye(clock_chip, 0x68) and not sensors.is_grid_eye(motion, 0x68) and not sensors.is_grid_eye(Registers(lambda r: 0), 0x68)


class Thermometer:
    def __init__(self, words, spoil=False):
        self.words, self.spoil = words, spoil

    def transfer(self, address, write=b"", read=0):
        w = self.words.get(write[0], 0)
        raw = bytes([w & 0xFF, w >> 8])
        return raw + bytes([sensors.crc8(bytes([address << 1, write[0], address << 1 | 1]) + raw) ^ self.spoil])


def test_the_single_point_thermometer(clock):
    """Datasheet 3901090614, figure 6: 0x5A answers 0x3AD2 to 0x07 with the check byte 0x30. 0x3AF7 is 28.75 C."""
    assert sensors.crc8(bytes([0xB4, 0x07, 0xB5, 0xD2, 0x3A])) == 0x30
    s = sensors.Mlx90614(Thermometer({0x06: 0x39E2, 0x07: 0x3AF7, 0x24: 0xFFFF}), sleep=clock.sleep, clock=clock, wall=clock)
    s.open()
    assert s.read(1.0, None, never).picture[0, 0] == pytest.approx(28.75, abs=0.001)
    assert s.read(0.5, None, never).picture[0, 0] > 30
    s.line.words[0x07] = 0x8000 | 0x3AF7
    assert s.read(1.0, None, never) is None                       # its error bit
    assert sensors.is_mlx90614(s.line) and not sensors.is_mlx90614(Thermometer({0x06: 1, 0x07: 1}, spoil=True))
    with pytest.raises(i2c.NoAnswer, match="check byte"):
        sensors.smbus_word(Thermometer({}, spoil=True), 0x5A, 7)


# USB cameras -----------------------------------------------------------------------------------

def usb_frame(temps):
    lower = np.round((np.asarray(temps, dtype=float) + 273.15) * 64).astype("<u2")
    return b"\x80" * (256 * 192 * 2) + lower.tobytes()


def test_the_lower_half_of_a_usb_frame_is_temperatures():
    temps = np.full((192, 256), 25.0)
    temps[10, 200] = 119.5
    got = usbcam.temperatures(usb_frame(temps))
    assert got.shape == (192, 256) and got[10, 200] == pytest.approx(119.5, abs=0.01) and got[0, 0] == pytest.approx(25, abs=0.01)
    with pytest.raises(ValueError):
        usbcam.temperatures(b"\0" * 1000)


def test_a_usb_camera_through_its_shutter_and_its_end(clock):
    class Stream:
        def __init__(self, node):
            self.frames, self.closed = [b"\0" * usbcam.SIZE, None, usb_frame(np.full((192, 256), 40.0))], False

        def frame(self, timeout):
            clock.sleep(0.05 if self.frames else timeout)
            return self.frames.pop(0) if self.frames else None

        def close(self):
            self.closed = True
    s = usbcam.UsbCamera("/dev/video9", Stream, clock, clock)
    s.open()
    s.next = 0
    s.rate = 1e9
    assert s.read(1.0, None, never).picture[5, 5] == pytest.approx(40, abs=0.01)      # past one without temperatures and a pause
    with pytest.raises(sensors.Silent):
        s.read(1.0, None, never)
    stream = s.stream
    s.close()
    assert stream.closed and s.stream is None


def test_video_calls_are_numbered_as_the_kernel_does():
    """The size of each structure is in its number: _IOC(dir, 'V', nr, size)."""
    size = lambda number: number >> 16 & 0x3FFF  # noqa: E731
    assert (size(usbcam.S_FMT), size(usbcam.QUERYBUF), size(usbcam.QBUF), size(usbcam.DQBUF)) == (208, 88, 88, 88)
    assert size(usbcam.ENUM_FRAMESIZES) == 44 and size(usbcam.REQBUFS) == 20 and usbcam.YUYV == int.from_bytes(b"YUYV", "little")
    buf = usbcam.Stream.buffer(3)
    assert len(buf) == 88 and struct.unpack_from("<II", buf) == (3, 1) and struct.unpack_from("<I", buf, 60) == (1,)


# Radiometry --------------------------------------------------------------------------------------

def test_emissivity_by_hand():
    """Black at 80 C seen through an emissivity of 0.5 in a room of 20 C, there and back."""
    seen = reemit(np.array([80.0]), 0.5, 20, 1.0, 20)
    assert 50 < seen[0] < 56 and reemit(seen, 1.0, 20, 0.5, 20)[0] == pytest.approx(80, abs=1e-6)
    assert reemit(np.array([20.0]), 1.0, 20, 0.3, 20)[0] == pytest.approx(20)       # what is as warm as the room reads right


def test_a_new_emissivity_matches_the_sensors_own_arithmetic(clock):
    chip, s = mlx(clock, eeprom=fake.example_eeprom(tgc=0))
    one, other = picture(s, e=1.0).picture, picture(s, e=0.8).picture
    assert np.abs(reemit(one, 1.0, 24, 0.8, 24) - other).max() < 0.5


def test_what_a_point_covers():
    c = coverage((55, 35), 32, 24, 100)
    assert c["point"] == pytest.approx(3.0, abs=0.01) and c["across"] == pytest.approx(104.1, abs=0.1) and c["part"] == pytest.approx(9, abs=0.05)


def test_calm_takes_out_flicker_and_lets_a_change_through():
    rng, calm = np.random.default_rng(1), Calm("normal")
    out = [np.array(calm(25 + rng.normal(0, 0.4, (24, 32)), 0.4)) for _ in range(60)]
    assert np.std(out[-1]) < 0.25
    assert abs(calm(np.full((24, 32), 40.0), 0.4)[0, 0] - 40) < 0.01
