"""TI INA2xx power monitors and the ADS1115 ADC (for current clamps), over I2C with smbus2.

Every register is read and written as a block, high byte first, so there is
no byte swapping to get wrong (SMBus word reads are low byte first).

Register values below are from TI's datasheets: INA219 (SBOS448), INA226
(SBOS547), INA228 (SBOSA20), INA237 (SBOSA92) and INA238 (SBOSA95), and the
ADS1115 (SBAS444). Checked against the fake chip in the tests, which models
the INA238's arithmetic, not on a breakout yet.

INA238 (and INA237, which has the same registers):

| Register | Address | LSB |
|---|---|---|
| CONFIG | 0x00 | bit 4 ADCRANGE: 0 is +/-163.84 mV, 1 is +/-40.96 mV |
| ADC_CONFIG | 0x01 | mode, conversion times, averaging |
| SHUNT_CAL | 0x02 | 819.2e6 x CURRENT_LSB x R_SHUNT, times 4 when ADCRANGE is 1 (15 bits) |
| VSHUNT | 0x04 | 5 uV (ADCRANGE 0) or 1.25 uV (ADCRANGE 1), signed |
| VBUS | 0x05 | 3.125 mV |
| DIETEMP | 0x06 | 125 m degrees C in bits 15 to 4, signed |
| CURRENT | 0x07 | CURRENT_LSB = maximum current / 2^15, signed |
| POWER | 0x08 | 0.2 x CURRENT_LSB, 24 bits |
| DIAG_ALRT | 0x0B | alert and diagnostic flags |
| MANUFACTURER_ID | 0x3E | 0x5449 ("TI") |
| DEVICE_ID | 0x3F | die id in bits 15 to 4: 0x238 for the INA238 |

Not certain: the INA237's die id (assumed 0x237 by pattern; only reported,
never enforced), and which DIAG_ALRT bits latch on the INA228 when ALATCH is 0.
"""

from __future__ import annotations

import threading
import time

from ..units import Reading

MFG_TI = 0x5449


class I2CBus:
    """One /dev/i2c-N, shared by every channel on it. One transfer at a time."""

    def __init__(self, number: int, factory=None) -> None:
        self.number = number
        self.factory = factory
        self.lock = threading.Lock()
        self._dev = None

    def _open(self):
        if self._dev is None:
            if self.factory is not None:
                self._dev = self.factory(self.number)
            else:
                from smbus2 import SMBus  # imported here so a PC without it can still run the rest
                self._dev = SMBus(self.number)
        return self._dev

    def _drop(self) -> None:
        try:
            if self._dev is not None and hasattr(self._dev, "close"):
                self._dev.close()
        except OSError:
            pass
        self._dev = None

    def read(self, addr: int, reg: int, length: int) -> bytes:
        try:
            return bytes(self._open().read_i2c_block_data(addr, reg, length))
        except OSError:
            self._drop()
            raise

    def write(self, addr: int, reg: int, data: bytes) -> None:
        try:
            self._open().write_i2c_block_data(addr, reg, list(data))
        except OSError:
            self._drop()
            raise

    def close(self) -> None:
        with self.lock:
            self._drop()


def _u(data: bytes) -> int:
    return int.from_bytes(data, "big")


def _s(data: bytes) -> int:
    return int.from_bytes(data, "big", signed=True)


def _signed(value: int, bits: int) -> int:
    return value - (1 << bits) if value & (1 << (bits - 1)) else value


class I2CError(RuntimeError):
    pass


# INA2xx -------------------------------------------------------------------

ADC_CONFIG_23X = 0xFB6A    # continuous bus, shunt and temperature; 1052 us each; 16 averages
CONFIG_226 = 0x4527        # 16 averages, 1.1 ms conversions, shunt and bus continuous
CONFIG_219 = 0x399F        # 32 V range, /8 gain (+/-320 mV), 12-bit, continuous

DIAG_23X = {9: "Math overflow (current or power out of range)", 7: "Temperature over its limit",
            6: "Shunt voltage over its limit", 5: "Shunt voltage under its limit", 4: "Bus voltage over its limit",
            3: "Bus voltage under its limit", 2: "Power over its limit"}
DIAG_228 = {**DIAG_23X, 11: "Energy counter overflow", 10: "Charge counter overflow"}
DIE_ID = {"ina238": 0x238, "ina237": 0x237, "ina228": 0x228, "ina226": 0x226}


class Ina2xx:
    """One INA chip. Configured on the first read and again after any I2C error."""

    def __init__(self, cfg: dict, bus: I2CBus) -> None:
        self.cfg = cfg
        self.bus = bus
        self.chip = cfg["chip"]
        self.addr = cfg["address"]
        self.r = cfg["shunt_ohms"]
        self.max_i = cfg["max_current"]
        self.adc_range = cfg.get("adc_range", 0) if self.chip in ("ina228", "ina237", "ina238") else 0
        self.ready = False
        self.info: dict[str, str] = {}
        self.warnings: list[str] = []
        bits = 19 if self.chip == "ina228" else 15
        self.current_lsb = self.max_i / (1 << bits)
        self.shunt_full = {"ina219": 0.32, "ina226": 0.08192}.get(
            self.chip, 0.04096 if self.adc_range else 0.16384)
        if self.r * self.max_i > self.shunt_full * 1.0001:
            self.warnings.append(f"At {self.max_i:g} A the shunt voltage would be {self.r * self.max_i * 1000:.1f} mV, "
                                 f"above the chip's {self.shunt_full * 1000:.2f} mV range: the reading clips first")

    def calibration(self) -> int:
        """The calibration register value for this shunt and maximum current."""
        if self.chip in ("ina238", "ina237"):
            cal = 819.2e6 * self.current_lsb * self.r * (4 if self.adc_range else 1)
        elif self.chip == "ina228":
            cal = 13107.2e6 * self.current_lsb * self.r * (4 if self.adc_range else 1)
        elif self.chip == "ina226":
            cal = 0.00512 / (self.current_lsb * self.r)
        else:
            cal = 0.04096 / (self.current_lsb * self.r)
        cal = int(cal)
        if self.chip == "ina219":
            cal &= 0xFFFE  # bit 0 is not used
        if not 1 <= cal <= 0x7FFF:
            raise I2CError(f"The calibration for {self.r:g} ohm and {self.max_i:g} A comes to {cal}, outside 1 to 32767. "
                           "Check the shunt value and the maximum current.")
        return cal

    def _w16(self, reg: int, value: int) -> None:
        self.bus.write(self.addr, reg, value.to_bytes(2, "big"))

    def configure(self) -> None:
        cal = self.calibration()
        if self.chip in ("ina238", "ina237", "ina228"):
            mfg = _u(self.bus.read(self.addr, 0x3E, 2))
            dev = _u(self.bus.read(self.addr, 0x3F, 2))
            if mfg != MFG_TI:
                raise I2CError(f"No TI chip answers at 0x{self.addr:02x} (manufacturer id 0x{mfg:04x})")
            self.info = {"device_id": f"0x{dev:04x}"}
            if dev >> 4 != DIE_ID[self.chip]:
                self.info["note"] = f"The chip reports die id 0x{dev >> 4:03x}; a {self.chip.upper()} is 0x{DIE_ID[self.chip]:03x}"
            self._w16(0x00, (self.adc_range & 1) << 4)
            self._w16(0x01, ADC_CONFIG_23X)
            self._w16(0x02, cal)
        elif self.chip == "ina226":
            mfg = _u(self.bus.read(self.addr, 0xFE, 2))
            die = _u(self.bus.read(self.addr, 0xFF, 2))
            if mfg != MFG_TI:
                raise I2CError(f"No TI chip answers at 0x{self.addr:02x} (manufacturer id 0x{mfg:04x})")
            self.info = {"device_id": f"0x{die:04x}"}
            self._w16(0x00, CONFIG_226)
            self._w16(0x05, cal)
        else:
            self._w16(0x00, CONFIG_219)
            self._w16(0x05, cal)
            self.info = {}
        self.info["calibration"] = str(cal)
        self.ready = True

    def read(self) -> Reading:
        with self.bus.lock:
            try:
                if not self.ready:
                    self.configure()
                return self._read()
            except OSError:
                self.ready = False
                raise

    def _read(self) -> Reading:
        rd = Reading()
        b, lsb = self.bus, self.current_lsb
        a = self.addr
        if self.chip in ("ina238", "ina237"):
            vshunt = _s(b.read(a, 0x04, 2)) * (1.25e-6 if self.adc_range else 5e-6)
            vbus = _u(b.read(a, 0x05, 2)) * 3.125e-3
            temp = (_s(b.read(a, 0x06, 2)) >> 4) * 0.125
            current = _s(b.read(a, 0x07, 2)) * lsb
            power = _u(b.read(a, 0x08, 3)) * 0.2 * lsb
            diag = _u(b.read(a, 0x0B, 2))
            self._diag(rd, diag, DIAG_23X)
            rd.add("temperature", temp, "C")
        elif self.chip == "ina228":
            vshunt = _signed(_u(b.read(a, 0x04, 3)) >> 4, 20) * (78.125e-9 if self.adc_range else 312.5e-9)
            vbus = (_u(b.read(a, 0x05, 3)) >> 4) * 195.3125e-6
            temp = _s(b.read(a, 0x06, 2)) * 7.8125e-3
            current = _signed(_u(b.read(a, 0x07, 3)) >> 4, 20) * lsb
            power = _u(b.read(a, 0x08, 3)) * 3.2 * lsb
            energy_j = _u(b.read(a, 0x09, 5)) * 16 * 3.2 * lsb
            diag = _u(b.read(a, 0x0B, 2))
            self._diag(rd, diag, DIAG_228)
            rd.add("temperature", temp, "C")
            rd.add("energy", energy_j / 3600, "Wh")
        elif self.chip == "ina226":
            vshunt = _s(b.read(a, 0x01, 2)) * 2.5e-6
            vbus = _u(b.read(a, 0x02, 2)) * 1.25e-3
            power = _u(b.read(a, 0x03, 2)) * 25 * lsb
            current = _s(b.read(a, 0x04, 2)) * lsb
            mask = _u(b.read(a, 0x06, 2))
            if mask & 0x0004:
                rd.fault("Math overflow (current or power out of range)")
        else:
            vshunt = _s(b.read(a, 0x01, 2)) * 10e-6
            raw_bus = _u(b.read(a, 0x02, 2))
            vbus = (raw_bus >> 3) * 4e-3
            if raw_bus & 1:
                rd.fault("Math overflow (current or power out of range)")
            power = _u(b.read(a, 0x03, 2)) * 20 * lsb
            current = _s(b.read(a, 0x04, 2)) * lsb
        rd.add("voltage", round(vbus, 6), "V")
        rd.add("current", round(current, 6), "A")
        rd.add("power", round(power, 6), "W")
        rd.add("shunt-voltage", round(vshunt, 9), "V", measure="other")
        if abs(vshunt) >= self.shunt_full * 0.999:
            rd.fault("Shunt voltage at the end of the chip's range: the current is above what it can read")
        for w in self.warnings:
            rd.fault(w)
        rd.info.update(self.info)
        return rd

    # Inrush ------------------------------------------------------------------------

    def _fast(self) -> None:
        """Shunt voltage only, no averaging: 150 us a reading (140 on the INA226, 148 on the INA219)."""
        if self.chip in ("ina238", "ina237", "ina228"):
            self._w16(0x00, (self.adc_range & 1) << 4)
            self._w16(0x01, 0xA490)
        elif self.chip == "ina226":
            self._w16(0x00, 0x4005)
        else:
            self._w16(0x00, 0x398D)

    def _shunt_amps(self) -> float:
        if self.chip in ("ina238", "ina237"):
            volts = _s(self.bus.read(self.addr, 0x04, 2)) * (1.25e-6 if self.adc_range else 5e-6)
        elif self.chip == "ina228":
            volts = _signed(_u(self.bus.read(self.addr, 0x04, 3)) >> 4, 20) * (78.125e-9 if self.adc_range else 312.5e-9)
        else:
            volts = _s(self.bus.read(self.addr, 0x01, 2)) * (2.5e-6 if self.chip == "ina226" else 10e-6)
        return volts / self.r

    def burst(self, seconds: float, stop, wait: float, on_wait=None, clock=time.monotonic, sleep=time.sleep) -> dict:
        """Wait for the current to step up, then read it as fast as the bus goes: {"rows": [[ms, amps]], "quiet"}.

        The bus is given back between readings, so others on it go on. The chip is
        set up again on the next ordinary reading.
        """
        with self.bus.lock:
            if not self.ready:
                self.configure()
            self._fast()
        self.ready = False

        def read() -> float:
            with self.bus.lock:
                return self._shunt_amps()

        quiet = [read() for _ in range(60)]
        level = sum(quiet) / len(quiet)
        spread = (sum((q - level) ** 2 for q in quiet) / len(quiet)) ** 0.5
        step = max(8 * spread, self.max_i * 0.002, 0.02)
        before: list[tuple[float, float]] = []
        end = clock() + wait
        if on_wait:
            on_wait(level)
        while True:
            now, amps = clock(), read()
            if stop.is_set() or now > end:
                return {"rows": [], "quiet": level}
            if abs(amps) > abs(level) + step:
                break
            before = [*before[-59:], (now, amps)]
            level += (amps - level) * 0.002          # follow a slow drift, never a step
        rows = [*before, (now, amps)]
        while (t := clock()) < now + seconds and not stop.is_set() and len(rows) < 20_000:
            rows.append((t, read()))
        return {"rows": [[round((t - now) * 1000, 2), round(a, 5)] for t, a in rows], "quiet": level}

    @staticmethod
    def _diag(rd: Reading, diag: int, table: dict[int, str]) -> None:
        for bit, text in table.items():
            if diag >> bit & 1:
                rd.fault(text)
        if not diag & 1:
            rd.fault("The chip reports a memory checksum error (MEMSTAT)")


# ADS1115 with a current clamp ------------------------------------------------

ADS_MUX = {"a0-a1": 0, "a0-a3": 1, "a1-a3": 2, "a2-a3": 3, "a0": 4, "a1": 5, "a2": 6, "a3": 7}
ADS_PGA = {6.144: 0, 4.096: 1, 2.048: 2, 1.024: 3, 0.512: 4, 0.256: 5}
ADS_RATE = 860


class Ads1115Clamp:
    """Burst-samples a clamp's output at 860 samples a second and works out the RMS current.

    The SCT-013 voltage models put out 1 V RMS at their rating (30A/1V: 30 amps
    per volt). Biased to mid-rail on a single-ended input, or read
    differentially against the bias, the mean is taken off before the RMS, so
    either way works. 860 SPS samples a 50 or 60 Hz wave about 15 times a
    cycle: a usable RMS for a sine, not a power analyser for a distorted load.
    Power is an estimate from a fixed mains voltage and power factor, never a
    measurement.
    """

    def __init__(self, cfg: dict, bus: I2CBus, clock=time.monotonic, sleep=time.sleep) -> None:
        self.cfg = cfg
        self.bus = bus
        self.addr = cfg["address"]
        self.fs = cfg["gain"]
        self.clock = clock
        self.sleep = sleep

    def config_word(self) -> int:
        # OS 0, MUX, PGA, MODE 0 (continuous), DR 111 (860 SPS), comparator off (11).
        return (ADS_MUX[self.cfg["input"]] << 12) | (ADS_PGA[self.fs] << 9) | (0b111 << 5) | 0b00011

    def read(self) -> Reading:
        n = self.cfg["samples"]
        values = []
        with self.bus.lock:
            self.bus.write(self.addr, 0x01, self.config_word().to_bytes(2, "big"))
            self.sleep(3 / ADS_RATE)
            start = self.clock()
            for i in range(n):
                values.append(_s(self.bus.read(self.addr, 0x00, 2)))
                wait = start + (i + 1) / ADS_RATE - self.clock()
                if wait > 0:
                    self.sleep(wait)
        rd = Reading()
        volts = [v * self.fs / 32768 for v in values]
        mean = sum(volts) / len(volts)
        rms = (sum((v - mean) ** 2 for v in volts) / len(volts)) ** 0.5
        amps = rms * self.cfg["amps_per_volt"]
        rd.add("current", round(amps, 4), "A")
        rd.add("clamp-voltage", round(rms, 6), "V", measure="other")
        rd.add("bias-voltage", round(mean, 6), "V", measure="other")
        if any(abs(v) >= 32767 for v in values):
            rd.fault("The input reached full scale: choose a larger range (gain) or check the bias")
        if self.cfg["mains_voltage"] > 0:
            rd.add("power", round(amps * self.cfg["mains_voltage"] * self.cfg["power_factor"], 2), "W")
            rd.info["power"] = (f"Estimate: {self.cfg['mains_voltage']:g} V x {self.cfg['power_factor']:g} power factor, "
                                "not measured")
        rd.info["samples"] = str(n)
        return rd
