import pytest

from power_monitor.drivers.i2c import Ads1115Clamp, I2CBus, I2CError, Ina2xx
from conftest import FakeAds1115, FakeIna238, FakeSMBus

INA = {"chip": "ina238", "bus": 1, "address": 0x40, "shunt_ohms": 0.015, "max_current": 10.0, "adc_range": 0}


def bus_with(devices):
    made = []

    def factory(n):
        b = FakeSMBus(devices)
        made.append(b)
        return b
    return I2CBus(1, factory), made


def test_ina238_calibration_and_reading():
    chip = FakeIna238(shunt_v=0.075, bus_v=12.0, temp_c=31.5)  # 5 A through 15 mOhm
    bus, _ = bus_with({0x40: chip})
    ina = Ina2xx(INA, bus)
    assert ina.calibration() == 3750          # 819.2e6 x (10 / 32768) x 0.015
    rd = ina.read()
    assert (0x02, 3750) in chip.writes and (0x00, 0) in chip.writes and (0x01, 0xFB6A) in chip.writes
    v = {k: x["value"] for k, x in rd.values.items()}
    assert v["voltage"] == pytest.approx(12.0, abs=0.004)
    assert v["current"] == pytest.approx(5.0, abs=0.001)
    assert v["power"] == pytest.approx(60.0, abs=0.01)
    assert v["temperature"] == 31.5
    assert v["shunt-voltage"] == pytest.approx(0.075, abs=5e-6)
    assert rd.faults == []
    assert rd.info["device_id"] == "0x2381"


def test_ina238_low_range_multiplies_calibration_by_four():
    chip = FakeIna238(shunt_v=0.030, bus_v=5.0)
    bus, _ = bus_with({0x40: chip})
    ina = Ina2xx({**INA, "adc_range": 1, "max_current": 2.0}, bus)
    assert ina.calibration() == int(819.2e6 * 2.0 / 32768 * 0.015 * 4)
    rd = ina.read()
    assert rd.values["current"]["value"] == pytest.approx(2.0, abs=0.001)
    assert chip.regs[0x00] == 0x10


def test_ina238_flags_become_faults_and_range_warning():
    chip = FakeIna238()
    chip.regs[0x0B] = (1 << 9) | (1 << 6)        # MATHOF, SHNTOL; MEMSTAT 0
    bus, _ = bus_with({0x40: chip})
    rd = Ina2xx({**INA, "max_current": 20.0}, bus).read()
    assert "Math overflow (current or power out of range)" in rd.faults
    assert "Shunt voltage over its limit" in rd.faults
    assert any("MEMSTAT" in f for f in rd.faults)
    assert any("above the chip's 163.84 mV range" in f for f in rd.faults)


def test_wrong_chip_and_missing_chip():
    chip = FakeIna238()
    chip.regs[0x3E] = 0x1234
    bus, _ = bus_with({0x40: chip})
    with pytest.raises(I2CError):
        Ina2xx(INA, bus).read()
    bus, made = bus_with({})
    with pytest.raises(OSError):
        Ina2xx(INA, bus).read()
    assert made[0].closed  # the bus is reopened on the next read


def test_calibrations_for_other_chips():
    assert Ina2xx({**INA, "chip": "ina228"}, None).calibration() == 3750   # 13107.2e6 x 10/2^19 x 0.015
    assert Ina2xx({**INA, "chip": "ina226", "shunt_ohms": 0.1, "max_current": 0.8}, None).calibration() == 2097
    assert Ina2xx({**INA, "chip": "ina219", "shunt_ohms": 0.1, "max_current": 3.2}, None).calibration() == 4194  # 0.04096 / (3.2/2^15 x 0.1)
    with pytest.raises(I2CError):
        Ina2xx({**INA, "chip": "ina226", "shunt_ohms": 10.0, "max_current": 0.0001}, None).calibration()


ADS = {"address": 0x48, "input": "a0", "gain": 2.048, "amps_per_volt": 30.0, "samples": 860,
       "mains_voltage": 120.0, "power_factor": 0.9}


def test_ads1115_clamp_rms():
    adc = FakeAds1115(vrms=0.5, bias=0.4)
    bus, _ = bus_with({0x48: adc})
    clock = [0.0]
    clamp = Ads1115Clamp(ADS, bus, clock=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s))
    rd = clamp.read()
    assert adc.config == 0x4000 | (2 << 9) | (7 << 5) | 3
    assert rd.values["current"]["value"] == pytest.approx(15.0, rel=0.01)     # 0.5 V RMS x 30 A/V
    assert rd.values["bias-voltage"]["value"] == pytest.approx(0.4, abs=0.002)
    assert rd.values["power"]["value"] == pytest.approx(15.0 * 120 * 0.9, rel=0.01)
    assert "Estimate" in rd.info["power"]
    assert rd.faults == []


def test_ads1115_clipping_is_reported():
    adc = FakeAds1115(vrms=2.0)
    bus, _ = bus_with({0x48: adc})
    rd = Ads1115Clamp({**ADS, "mains_voltage": 0}, bus, clock=lambda: 0.0, sleep=lambda s: None).read()
    assert any("full scale" in f for f in rd.faults)
    assert "power" not in rd.values
