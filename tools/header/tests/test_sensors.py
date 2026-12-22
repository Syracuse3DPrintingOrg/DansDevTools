"""The arithmetic of the sensors against the makers' worked examples, and telling parts apart that share an address."""

import pytest

from header_io import parts, sensors, spi
from header_io.demo import BME, DemoBus, DemoSpi, Memory, Pins8, RegPart
from header_io.hardware import BoardError


def read(driver, part, options=None):
    bus = DemoBus(1, {0x40: part})
    got = sensors.Session(bus, 0x40, driver, options or {})
    got.dev.sleep = lambda s: None
    return {v["id"]: v.get("value", v.get("text")) for v in got.read()["values"]}, got


def words(at, values):
    return {at + i: b for i, b in enumerate(b"".join(v.to_bytes(2, "big") for v in values))}


def test_bmp280_as_in_its_datasheet():
    raw = {0xF7: 415148 >> 12, 0xF8: 415148 >> 4 & 255, 0xF9: (415148 & 15) << 4,
           0xFA: 519888 >> 12, 0xFB: 519888 >> 4 & 255, 0xFC: (519888 & 15) << 4, 0xD0: 0x58}
    got, _ = read("bmp280", RegPart(BME | raw))
    assert got["t"] == pytest.approx(25.08, abs=0.005) and got["p"] == pytest.approx(1006.53, abs=0.02)


def test_bme280_humidity():
    got, _ = read("bme280", RegPart(BME | {0xF7: 415148 >> 12, 0xF8: 415148 >> 4 & 255, 0xFA: 519888 >> 12, 0xFB: 519888 >> 4 & 255,
                                           0xFD: 27000 >> 8, 0xFE: 27000 & 255}))
    assert 30 < got["rh"] < 60 and got["t"] == pytest.approx(25.08, abs=0.01)


def test_bmp180_as_in_its_datasheet():
    cal = words(0xAA, [408, 65536 - 72, 65536 - 14383, 32741, 32757, 23153, 6190, 4, 32768, 65536 - 8711, 2868])

    class Bmp180(RegPart):
        def transfer(self, write, count):
            if len(write) == 2:
                self.regs |= words(0xF6, [27898 if write[1] == 0x2E else 23843])
                return b""
            return super().transfer(write, count)
    got, _ = read("bmp180", Bmp180(cal))
    assert got == {"t": 15.0, "p": 699.64}


class Sensirion:
    """Answers any command with these words, each with its check byte."""

    def __init__(self, *values, break_it=False):
        self.data = b"".join((b := v.to_bytes(2, "big")) + bytes([parts.crc8(b)]) for v in values)
        self.data = self.data[:-1] + b"\x00" if break_it else self.data

    def transfer(self, write, count):
        return self.data[:count]


def test_sensirion():
    assert parts.crc8(b"\xbe\xef") == 0x92    # from their datasheets
    got, _ = read("sht4x", Sensirion(0x6666, 0x8000))
    assert got["t"] == pytest.approx(25.0, abs=0.01) and got["rh"] == pytest.approx(56.5, abs=0.01)
    with pytest.raises(BoardError, match="wrong check byte"):
        read("sht3x", Sensirion(0x6666, 0x8000, break_it=True))


def test_temperatures_below_zero():
    assert read("mcp9808", RegPart({5: 0x1E70}, 2))[0]["t"] == -25.0
    assert read("tmp117", RegPart({0: 0xF380}, 2))[0]["t"] == -25.0
    assert read("tmp102", RegPart({0: 0xE700}, 2))[0]["t"] == -25.0
    assert read("lm75", RegPart({0: 0xE700}, 2))[0]["t"] == -25.0


def test_power_monitors_and_their_shunt():
    ina219 = RegPart({0: 0x399F, 1: 2000, 2: 3000 << 3}, 2)
    assert read("ina219", ina219)[0] == pytest.approx({"v": 12.0, "a": 0.2, "w": 2.4})
    assert read("ina219", ina219, {"shunt": 10})[0]["a"] == pytest.approx(2.0)
    back = read("ina226", RegPart({1: 65536 - 4000, 2: 9600}, 2))[0]
    assert back["v"] == pytest.approx(12.0) and back["a"] == pytest.approx(-0.1)
    assert read("ina238", RegPart({0: 0, 4: 3000, 5: 3840, 6: 0x0C80}, 2))[0] == pytest.approx({"v": 12.0, "a": 1.0, "w": 12.0, "t": 25.0})


def test_a_clock_that_stopped_says_so():
    regs = {0: 0x30, 1: 0x59, 2: 0x23, 3: 2, 4: 0x31, 5: 0x12, 6: 0x26, 0x0F: 0x80, 0x11: 25, 0x12: 0x40}
    bus = DemoBus(1, {0x68: RegPart(regs)})
    values = sensors.Session(bus, 0x68, "ds3231", {}).read()["values"]
    assert values[0]["text"] == "2026-12-31 23:59:30" and "not to be trusted" in values[0]["note"]
    assert values[-1]["value"] == 25.25


def test_a_part_that_was_woken_is_put_back_to_sleep():
    part = RegPart({0x6B: 0x40, 0x75: 0x68, 0x3F: 0x40})
    got, session = read("mpu6050", part)
    assert got["az"] == 1.0 and part.regs[0x6B] == 0x01
    session.close()
    assert part.regs[0x6B] == 0x40


@pytest.mark.parametrize("name", sorted(sensors.DRIVERS))
def test_every_driver_copes_with_a_dead_quiet_part(name):
    """All zeros and all ones are what a broken part or a bad wire reads as: a sentence or figures, never a crash."""
    for fill in (0x00, 0xFF):
        class Dull:
            def transfer(self, write, count):
                return bytes([fill]) * count
        try:
            values = read(name, Dull())[1].read()["values"]
        except BoardError as err:
            assert str(err).endswith(".")
            continue
        for v in values:
            assert v["label"] and ("value" in v or "text" in v or "bits" in v)


# ---------- Which part is it ----------

class Paired:
    """A TCA9555: reading on goes back and forth between the two registers of a pair."""

    def __init__(self):
        self.regs, self.at = [0x35, 0x35, 0xFF, 0xFF, 0, 0, 0xF0, 0xFF], 0

    def transfer(self, write, count):
        self.at = write[0] if write else self.at
        return bytes(self.regs[(self.at & 6) + (self.at + i) % 2] for i in range(count))


def who(address, part):
    return parts.identify(DemoBus(1, {address: part}), address, lambda s: None)


def test_parts_that_share_an_address_are_told_apart():
    assert who(0x76, RegPart({0xD0: 0x60}))["name"] == "BME280"
    assert who(0x76, RegPart({0xD0: 0x58}))["name"] == "BMP280"
    assert who(0x77, RegPart({0xD0: 0x55}))["driver"] == "bmp180"
    assert who(0x68, RegPart({0x75: 0x68}))["name"] == "MPU-6050"
    assert who(0x40, RegPart({0: 0x4127, 0xFE: 0x5449, 0xFF: 0x2260}, 2))["name"] == "INA226"
    assert who(0x40, RegPart({0: 0x399F}, 2))["name"] == "INA219"
    assert who(0x48, RegPart({0x0F: 0x0117}, 2))["name"] == "TMP117"
    assert who(0x48, RegPart({1: 0x8583}, 2))["driver"] == "ads1115"
    assert who(0x29, RegPart({0xC0: 0xEE}))["name"] == "VL53L0X"
    assert who(0x20, RegPart({0: 0xFF, 1: 0xFF}))["name"] == "MCP23017"
    chip = Pins8()
    chip.value = 0xA5
    assert who(0x20, chip)["name"] == "PCF8574" and chip.value == 0xA5     # and its pins are as they were
    assert who(0x20, Paired())["driver"] == "tca9555"
    assert who(0x20, RegPart({}))["name"] == ""      # an expander with every register at zero looks like nothing known
    assert who(0x5A, RegPart({0x07: 0x3A}))["name"] == ""


def test_a_clock_is_a_clock_at_every_second():
    # Its first register counts the seconds, which pass through other parts' ID values (0x24 is a BMI270's).
    for second in range(60):
        regs = {0: second // 10 << 4 | second % 10, 1: 0x30, 2: 0x12, 3: 3, 4: 0x22, 5: 0x12, 6: 0x26, 0x0E: 0x1C, 0x0F: 0, 0x11: 21, 0x12: 0}
        assert who(0x68, RegPart(regs))["driver"] == "ds3231", second


def test_asking_never_stores_anything_in_a_memory_or_a_clock():
    memory, clock = Memory(bytes(range(256)) * 16), RegPart({0x68: 0})
    before = bytes(memory.data)
    who(0x57, memory)
    who(0x68, clock)
    assert bytes(memory.data) == before and clock.written == []


def test_the_table():
    assert len(parts.PARTS) >= 150
    for p in parts.PARTS:
        assert p["name"] and p["what"] and p["at"] and min(p["at"]) >= 0x08 and max(p["at"]) <= 0x7F, p
        assert not p["driver"] or p["driver"] in sensors.DRIVERS, p
    for driver, name, _, at, *_ in parts.IDS:
        assert all(parts.likely(a) for a in at), name
    assert parts.likely(0x76)[0]["name"] == "BME280" and "PCF8574" in parts.warning(0x20)


# ---------- Doing something with one ----------

def test_an_expander_pin_changes_alone():
    part = RegPart({0x00: 0xFF, 0x14: 0x05})
    session = sensors.Session(DemoBus(1, {0x20: part}), 0x20, "mcp23017", {})
    sensors.set_pin(session, 3, 1)
    assert part.regs[0x14] == 0x0D and part.regs[0x00] == 0xF7
    assert [w[0] for w in part.written] == [0x14, 0x00]     # its level before it becomes an output
    with pytest.raises(BoardError):
        sensors.set_pin(session, 16, 1)


def test_a_multiplexer_is_put_back_and_front_parts_are_not_counted_behind_it():
    class Mux:
        joined = 0x04

        def transfer(self, write, count):
            if write:
                Mux.joined = write[-1]
            return bytes([Mux.joined]) * count

    class Bus(DemoBus):
        def answers(self, address):
            return address in (0x70, 0x20) or (address == 0x44 and Mux.joined & 0x02)
    from header_io import i2c
    got = sensors.behind(Bus(1, {0x70: Mux()}), 0x70, i2c.scan, {})
    assert [c["found"] for c in got] == [[], [0x44], [], [], [], [], [], []] and got[1]["front"] == [0x20]
    assert Mux.joined == 0x04


# ---------- SPI flash ----------

def test_flash_chip_is_named_and_sized():
    got = spi.identify(DemoSpi())
    assert got["found"] and got["maker"] == "Winbond" and got["part"] == "W25Q80" and got["size"] == 1048576


def test_nothing_on_spi_is_not_a_chip():
    class Dead:
        def __init__(self, fill):
            self.fill = fill

        def transfer(self, data, hz=0, mode=0):
            return bytes([self.fill]) * len(data)
    for fill in (0x00, 0xFF):
        got = spi.identify(Dead(fill))
        assert not got["found"] and got["says"] == "Nothing answered."


def test_a_copy_is_read_twice_and_a_bad_wire_shows(tmp_path):
    import hashlib
    import time

    class Loose(DemoSpi):
        reads = 0

        def transfer(self, data, hz=1000000, mode=0):
            out = bytearray(super().transfer(data, hz, mode))
            if data[0] == 0x03:
                Loose.reads += 1
                if Loose.reads == 400:
                    out[50] ^= 1
            return bytes(out)
    for port, same in ((DemoSpi(), True), (Loose(), False)):
        copy = spi.Copy(tmp_path)
        copy.start(port, 1048576, 1_000_000, "x")
        while copy.state["state"] == "running":
            time.sleep(0.02)
        assert copy.state["state"] == "done" and copy.state["same"] is same
        assert hashlib.sha256(copy.path().read_bytes()).hexdigest() == copy.state["sha256"]
