"""What usually answers at each I2C address, and how to tell parts apart that share one.

TABLE is one part a line: addresses, name, what it is, and the driver in sensors.py that reads it (or -). The
addresses are the makers' and Adafruit's published ones. IDS holds the registers that name a part for certain.
"""

from __future__ import annotations

from .hardware import BoardError

TABLE = """
76-77 | BME280 | Temperature, humidity and pressure | bme280
76-77 | BMP280 | Temperature and pressure | bmp280
76-77 | BME680 or BME688 | Temperature, humidity, pressure and gas | -
76-77 | BMP388 | Pressure and temperature | bmp388
76-77 | BMP390 | Pressure and temperature | bmp390
76-77 | DPS310 | Pressure and temperature | -
76-77 | MS5611 | Pressure and temperature, for altitude | -
76 | MS5637 or MS8607 | Pressure and temperature | -
77 | BMP180 or BMP085 | Pressure and temperature | bmp180
46-47 | BMP580 or BMP581 | Pressure and temperature | -
5C-5D | LPS22HB, LPS22HH or LPS25HB | Pressure and temperature | lps22
60 | MPL3115A2 | Pressure, altitude and temperature | mpl3115
60 | MPL115A2 | Pressure and temperature | -
28 | HSC or SSC pressure sensor (Honeywell) | Pressure | -
44-45 | SHT30, SHT31 or SHT35 | Temperature and humidity | sht3x
44-46 | SHT40, SHT41 or SHT45 | Temperature and humidity | sht4x
70 | SHTC1 or SHTC3 | Temperature and humidity | shtc3
38 | AHT10, AHT20 or AHT21 | Temperature and humidity | aht20
38 | DHT20 or AM2301B | Temperature and humidity | aht20
40 | HTU21D or SHT21 | Temperature and humidity | htu21
40 | Si7021, Si7013 or Si7020 | Temperature and humidity | htu21
40 | HDC1080 or HDC1000 | Temperature and humidity | hdc1080
40-41 | HDC2080 or HDC2010 | Temperature and humidity | -
44-47 | HDC3020 | Temperature and humidity | -
27 | HIH6130 or HIH8120 | Temperature and humidity | -
5C | AM2320 or AM2315 | Temperature and humidity | -
5F | HTS221 | Temperature and humidity | -
18-1F | MCP9808 | Temperature, to a quarter of a degree | mcp9808
60-67 | MCP9600 or MCP9601 | Thermocouple temperature | mcp9600
48-4B | TMP117 | Temperature, to a tenth of a degree | tmp117
48-4B | TMP102 or TMP112 | Temperature | tmp102
48-4F | LM75, LM75A or TMP75 | Temperature | lm75
48-4F | PCT2075 | Temperature | lm75
48-4B | ADT7410 or ADT7420 | Temperature | adt7410
49-4B | AS6212 | Temperature, to 0.2 of a degree | -
5A | MLX90614 | Temperature of what it points at (infrared) | mlx90614
33 | MLX90640 or MLX90641 | Thermal camera | -
68-69 | AMG8833 | Thermal camera, 8 by 8 | amg8833
3C,3E-3F | STTS22H | Temperature | -
62 | SCD40, SCD41 or SCD43 | Carbon dioxide, temperature and humidity | scd4x
61 | SCD30 | Carbon dioxide, temperature and humidity | scd30
29 | STC31 | Carbon dioxide in air, high levels | -
69 | SEN54 or SEN55 | Particles, VOC and climate | -
6B | SEN63C or SEN66 | Particles, CO2, VOC and climate | -
69 | SPS30 | Particles | -
12 | PMSA003I | Particles | pmsa003
59 | SGP40 or SGP41 | Air quality (VOC and NOx) | -
58 | SGP30 | Air quality (VOC and estimated CO2) | sgp30
5A-5B | CCS811 | Air quality (VOC and estimated CO2) | ccs811
52-53 | ENS160 or ENS161 | Air quality (VOC and estimated CO2) | ens160
23,5C | BH1750 | Light, in lux | bh1750
10 | VEML7700 or VEML6030 | Light, in lux | veml7700
10 | VEML6040 | Colour light sensor | -
38 | VEML6070 | Ultraviolet | -
10 | VEML6075 | Ultraviolet | -
29 | TSL2591 | Light, very dim to full sun | tsl2591
29,39,49 | TSL2561 | Light | tsl2561
29 | TCS34725 | Colour light sensor | tcs34725
29 | LTR-303 or LTR-329 | Light | -
53 | LTR-390 | Ultraviolet and light | ltr390
23 | LTR-559 | Light and nearness | -
39 | APDS-9960 | Gesture, nearness and colour | apds9960
39 | AS7341 | Light spectrum | -
52 | APDS-9999 | Colour and nearness | -
49 | AS7262, AS7263 or AS7265x | Light spectrum | -
44-47 | OPT3001 | Light | opt3001
4A-4B | MAX44009 | Light | max44009
60 | VCNL4040 | Nearness and light | -
51 | VCNL4200 | Nearness and light | -
60 | Si1145 | Ultraviolet index and light | -
29 | VL53L0X | Distance by laser, up to 2 m | vl53l0x
29 | VL53L1X or VL53L4CX | Distance by laser, up to 4 m or more | -
29 | VL53L5CX | Distance by laser, 8 by 8 zones | -
29 | VL6180X | Distance by laser, up to 20 cm, and light | vl6180
62 | LIDAR-Lite v3 | Distance by laser, up to 40 m | -
10 | TF-Luna or TFmini (I2C) | Distance by laser | -
57 | RCWL-9620 ultrasonic ranger | Distance by sound | -
70 | MaxBotix I2CXL | Distance by sound | -
40-4F | INA219 | Current, voltage and power, up to 26 V | ina219
40-4F | INA226 | Current, voltage and power, up to 36 V | ina226
40-4F | INA260 | Current, voltage and power, shunt built in | ina260
40-4F | INA237 or INA238 | Current, voltage and power, up to 85 V | ina238
40-4F | INA228 | Current, voltage and power, up to 85 V, 20 bit | ina228
40-43 | INA3221 | Three currents and voltages | ina3221
4C-4F | INA700, INA745 or INA780 | Current and voltage, shunt built in | -
10-1F | PAC1934 or PAC1954 | Four currents and voltages | -
67-6F | LTC2945 or LTC2946 | Current, voltage and power | -
48-4B | ADS1115 or ADS1113 | Four voltages, 16 bit | ads1115
48-4B | ADS1015 | Four voltages, 12 bit | ads1115
48-4B | ADS7830 | Eight voltages, 8 bit | ads7830
48-4F | PCF8591 | Four voltages in, one out, 8 bit | pcf8591
2A | NAU7802 | Load cell amplifier for a scale | -
68-6F | MCP3421, MCP3422 or MCP3424 | Voltages, 18 bit | mcp3421
14-17,24-27 | LTC2497 | Sixteen voltages, 16 bit | -
33-36 | MAX11612 to MAX11617 | Voltages, 12 bit | -
60-67 | MCP4725 | One voltage out, 12 bit | mcp4725
60-67 | MCP4728 | Four voltages out, 12 bit | -
48-4F | DAC5578 or AD5693 | Voltages out | -
2C-2F | AD5245 or MCP4531 | Digital potentiometer | -
28-2B | DS3502 | Digital potentiometer | -
68 | DS3231 or DS3232 | Clock with its own battery, very steady | ds3231
68 | DS1307 or DS1337 | Clock with its own battery | ds1307
68 | PCF8523 | Clock with its own battery | pcf8523
51 | PCF8563 or BM8563 | Clock with its own battery | pcf8563
52 | RV-3028 | Clock with its own battery | -
51 | RV-8263 or PCF85063 | Clock with its own battery | -
32 | RV-8803 or RX8900 | Clock with its own battery | -
6F | MCP7940N | Clock with its own battery | -
68-69 | MPU-6050 | Acceleration and rotation | mpu6050
68-69 | MPU-6500, MPU-9250 or ICM-20689 | Acceleration and rotation | mpu6050
68-69 | ICM-20948 | Acceleration, rotation and compass | icm20948
68-69 | ICM-42688-P | Acceleration and rotation | -
68-69 | BMI160, BMI270 or BMI323 | Acceleration and rotation | -
6A-6B | LSM6DS3, LSM6DSO or LSM6DSOX | Acceleration and rotation | lsm6ds
6A-6B | ISM330DHCX or LSM6DSV | Acceleration and rotation | lsm6ds
18-19 | LIS3DH, LIS2DH12 or LSM303 | Acceleration | lis3dh
1D,53 | ADXL343, ADXL345 or ADXL375 | Acceleration | adxl345
1C-1D | MMA8451, MMA8452 or MMA8653 | Acceleration | mma8451
4C-4D | MMA7660 | Acceleration | -
15 | MXC4005 or MXC6655 | Acceleration | -
26,62 | MSA301 or MSA311 | Acceleration | -
28-29 | BNO055 | Which way up and heading, worked out | bno055
4A-4B | BNO080, BNO085 or BNO086 | Which way up and heading, worked out | -
1E | HMC5883L | Compass | -
0D | QMC5883L | Compass | qmc5883
2C | QMC5883P | Compass | -
1C,1E | LIS3MDL | Compass | lis3mdl
1E | LIS2MDL or LSM303 compass | Compass | -
30 | MMC5603 or MMC5983 | Compass | -
0C-0F | MLX90393 | Magnetic field on three axes | -
36 | AS5600 | Angle of a magnet | as5600
22,35 | TMAG5273 | Magnetic field on three axes | -
5E | TLV493D | Magnetic field on three axes | -
36 | MAX17048 or MAX17043 | Battery gauge, one lithium cell | max17048
0B | LC709203F or a smart battery | Battery gauge | -
55 | BQ27441 or BQ27220 | Battery gauge | -
64 | LTC2941 or LTC2942 | Battery gauge | -
6B | BQ24295, BQ25895 or BQ25896 | Battery charger | -
6A | BQ25628 | Battery charger | -
75 | IP5306 | Battery charger of a power bank | -
34 | AXP192, AXP202 or AXP2101 | Power management | -
08 | HUSB238 or a Grove part | USB power delivery | -
22-23 | FUSB302 | USB-C power delivery | -
28 | STUSB4500 | USB-C power delivery | -
2D | Waveshare UPS HAT (E) | Battery supply for a Pi | -
57 | PiSugar 3 | Battery supply for a Pi | -
20-27 | PCF8574 | Eight pins more | pcf8574
38-3F | PCF8574A | Eight pins more | pcf8574
27,3F | Character display with a PCF8574 back | Text display, 16 by 2 or 20 by 4 | pcf8574
20-27 | MCP23017 | Sixteen pins more | mcp23017
20-27 | MCP23008 | Eight pins more | mcp23008
20-27 | TCA9535, TCA9555 or PCA9555 | Sixteen pins more | tca9555
20-21 | TCA6408 or PCA9554 | Eight pins more | -
22-23 | TCA6424 | Twenty-four pins more | -
58-5B | AW9523 | Sixteen pins more, with dimming | -
3E-3F,70-71 | SX1509 | Sixteen pins more, with dimming | -
34 | TCA8418 | Keypad reader | -
40-7F | PCA9685 | Sixteen PWM or servo outputs | pca9685
60 | Motor HAT (PCA9685) | Motor driver | pca9685
0F | Grove motor driver | Motor driver | -
4A | DA7280 | Vibration motor driver | -
5A | DRV2605L | Vibration motor driver | -
60-61 | DRV8830 | Motor driver | -
70-77 | TCA9548A or PCA9548A | Multiplexer: eight buses behind this address | tca9548
70-73 | PCA9546 or TCA9546A | Multiplexer: four buses behind this address | tca9548
3C-3D | SSD1306 or SSD1309 | OLED display, 128 by 64 or 128 by 32 | ssd1306
3C-3D | SH1106 or SH1107 | OLED display, 128 by 64 | ssd1306
3C-3F | ST7567 or UC1609 | LCD display | -
70-77 | HT16K33 | LED matrix or digits | ht16k33
74-77 | IS31FL3731 | LED matrix, 144 lights | -
30-33 | IS31FL3741 | LED matrix | -
50-5F | IS31FL3737 | LED matrix | -
32-35 | LP5521 or LP5523 | LED driver | -
3E | AQM0802 or ST7032 | Text display | -
62 | PCA9633 or a colour text display | LED driver | -
4C-4F | PCM5122 | Audio converter | -
1A-1B | WM8960 or WM8731 | Audio codec | -
18 | ES8311 or TLV320AIC3104 | Audio codec | -
0A | SGTL5000 | Audio codec | -
10-11 | ES8388 | Audio codec | -
4B | MAX9744 | Amplifier with a volume that cannot be read | -
58 | TPA2016 | Amplifier | -
63 | Si4713 | FM transmitter | -
11 | Si4732 or Si4735 | Radio receiver | -
10 | RDA5807M or Si4703 | FM radio | -
60 | TEA5767 | FM radio | -
60-61 | Si5351A | Clock generator, 8 kHz to 160 MHz | si5351
55 | Si570 | Clock generator | -
50-57 | AT24C01 to AT24C16 | EEPROM memory, up to 2 kB | at24
50-57 | AT24C32 to AT24C512 | EEPROM memory, 4 to 64 kB | at24
57 | AT24C32 on a DS3231 clock board | EEPROM memory, 4 kB | at24
50 | HAT identity EEPROM or a monitor's | EEPROM memory | at24
50-57 | MB85RC256V or similar | FRAM memory | at24
53,57 | ST25DV | NFC tag memory | -
60 | ATECC608A, ATECC508A or ATSHA204A (64) | Security chip | -
48 | SE050 | Security chip | -
24 | PN532 | NFC and RFID reader | -
28 | MFRC522 or WS1850S (I2C) | RFID reader | -
5A-5D | MPR121 | Twelve touch pads | mpr121
28-2D | CAP1188 or CAP1203 | Touch pads | -
14,5D | GT911 or GT9271 | Touch screen controller | -
38 | FT6206, FT6236 or FT5x06 | Touch screen controller | -
15 | CST816 | Touch screen controller | -
41,44 | STMPE610 | Touch screen controller | -
48 | TSC2007 or NS2009 | Touch screen controller | -
57 | MAX30100, MAX30102 or MAX30105 | Pulse and blood oxygen | -
08-0F | ATtiny or Arduino board | A small computer with its own program | -
36-3D | Seesaw rotary encoder (Adafruit) | Knob with a push and a light | seesaw
30-33 | Seesaw NeoKey (Adafruit) | Four keys with lights | seesaw
49 | Seesaw board (Adafruit) | A small helper chip with pins, knobs or keys | seesaw
50 | Seesaw gamepad (Adafruit) | Joystick and buttons | seesaw
36 | Stemma soil sensor (Adafruit) | Soil moisture | seesaw
52 | Wii Nunchuck or Classic controller | Joystick and buttons | -
1F | Grove or BBQ10 keyboard | Keyboard | -
5F | CardKB keyboard | Keyboard | -
65 | CDCE913 | Clock generator | -
64 | Atlas Scientific conductivity probe | Conductivity in water | -
61,63,66 | Atlas Scientific probe | Oxygen, pH or temperature in water | -
13 | VCNL4000, VCNL4010 or VCNL3020 | Nearness and light | -
42 | u-blox GPS (I2C) | Position | -
10 | PA1010D GPS | Position | -
3A | MLX90632 | Temperature of what it points at (infrared) | -
"""


def _addresses(text: str) -> set[int]:
    out = set()
    for piece in text.split(","):
        low, _, high = piece.strip().partition("-")
        out |= set(range(int(low, 16), int(high or low, 16) + 1))
    return out


def _load() -> list[dict]:
    out = []
    for i, line in enumerate(l for l in TABLE.strip().splitlines() if l.strip()):
        where, name, what, driver = (p.strip() for p in line.split("|"))
        out.append({"id": i, "at": _addresses(where), "name": name, "what": what, "driver": "" if driver == "-" else driver})
    return out


PARTS = _load()
# Seen far more often than the rest at an address: these are named first.
COMMON = ("SSD1306", "BME280", "BMP280", "DS3231", "MPU-6050", "ADS1115", "INA219", "SHT30", "SHT40", "AHT10", "PCF8574",
          "MCP23017", "VL53L0X", "BH1750", "AT24C32 to", "TCA9548A", "PCA9685", "SCD40", "MCP9808", "MLX90614", "TSL2591",
          "LIS3DH", "LSM6DS3", "ADXL343", "MAX17048", "APDS-9960", "CCS811", "PN532", "MCP4725", "BNO055", "HTU21D")


def likely(address: int) -> list[dict]:
    """The parts that can be at an address, the common ones first."""
    found = [p for p in PARTS if address in p["at"]]
    found.sort(key=lambda p: (not p["name"].startswith(COMMON), not p["driver"], len(p["at"])))
    return [{k: p[k] for k in ("id", "name", "what", "driver")} for p in found]


# ---------- Telling parts apart ----------
#
# (driver or "", name, what, addresses, the bytes to write first, how many to read, mask, the values that say so).
# One byte is a register's number and changes nothing. Two bytes would set a register in a part that has one-byte
# numbers, so those questions come last at an address and are never asked where a clock or an EEPROM can be.

IDS = [
    ("bme280", "BME280", "Temperature, humidity and pressure", (0x76, 0x77), b"\xd0", 1, 0xFF, (0x60,)),
    ("bmp280", "BMP280", "Temperature and pressure", (0x76, 0x77), b"\xd0", 1, 0xFF, (0x56, 0x57, 0x58)),
    ("", "BME680 or BME688", "Temperature, humidity, pressure and gas", (0x76, 0x77), b"\xd0", 1, 0xFF, (0x61,)),
    ("bmp180", "BMP180", "Pressure and temperature", (0x77,), b"\xd0", 1, 0xFF, (0x55,)),
    ("bmp388", "BMP388", "Pressure and temperature", (0x76, 0x77), b"\x00", 1, 0xFF, (0x50,)),
    ("bmp390", "BMP390", "Pressure and temperature", (0x76, 0x77), b"\x00", 1, 0xFF, (0x60,)),
    ("", "DPS310", "Pressure and temperature", (0x76, 0x77), b"\x0d", 1, 0xFF, (0x10,)),
    ("", "BMP580 or BMP581", "Pressure and temperature", (0x46, 0x47), b"\x01", 1, 0xFF, (0x50, 0x51)),
    ("lps22", "LPS22HB", "Pressure and temperature", (0x5C, 0x5D), b"\x0f", 1, 0xFF, (0xB1,)),
    ("lps22", "LPS22HH", "Pressure and temperature", (0x5C, 0x5D), b"\x0f", 1, 0xFF, (0xB3,)),
    ("", "LPS25HB", "Pressure and temperature", (0x5C, 0x5D), b"\x0f", 1, 0xFF, (0xBD,)),
    ("mpl3115", "MPL3115A2", "Pressure, altitude and temperature", (0x60,), b"\x0c", 1, 0xFF, (0xC4,)),
    ("", "HTS221", "Temperature and humidity", (0x5F,), b"\x0f", 1, 0xFF, (0xBC,)),
    ("mpu6050", "MPU-6050", "Acceleration and rotation", (0x68, 0x69), b"\x75", 1, 0xFF, (0x68,)),
    ("mpu6050", "MPU-6500", "Acceleration and rotation", (0x68, 0x69), b"\x75", 1, 0xFF, (0x70,)),
    ("mpu6050", "MPU-9250", "Acceleration, rotation and compass", (0x68, 0x69), b"\x75", 1, 0xFF, (0x71,)),
    ("mpu6050", "MPU-9255", "Acceleration, rotation and compass", (0x68, 0x69), b"\x75", 1, 0xFF, (0x73,)),
    ("mpu6050", "ICM-20689 or ICM-20602", "Acceleration and rotation", (0x68, 0x69), b"\x75", 1, 0xFF, (0x98, 0x12, 0xAF)),
    ("", "ICM-42688-P", "Acceleration and rotation", (0x68, 0x69), b"\x75", 1, 0xFF, (0x47,)),
    ("icm20948", "ICM-20948", "Acceleration, rotation and compass", (0x68, 0x69), b"\x00", 1, 0xFF, (0xEA,)),
    ("", "BMI160", "Acceleration and rotation", (0x68, 0x69), b"\x00", 1, 0xFF, (0xD1,)),
    ("", "BMI270", "Acceleration and rotation", (0x68, 0x69), b"\x00", 1, 0xFF, (0x24,)),
    ("lsm6ds", "LSM6DS3", "Acceleration and rotation", (0x6A, 0x6B), b"\x0f", 1, 0xFF, (0x69, 0x6A)),
    ("lsm6ds", "LSM6DSO or LSM6DSOX", "Acceleration and rotation", (0x6A, 0x6B), b"\x0f", 1, 0xFF, (0x6C,)),
    ("lsm6ds", "ISM330DHCX", "Acceleration and rotation", (0x6A, 0x6B), b"\x0f", 1, 0xFF, (0x6B,)),
    ("lis3dh", "LIS3DH or LIS2DH12", "Acceleration", (0x18, 0x19), b"\x0f", 1, 0xFF, (0x33,)),
    ("adxl345", "ADXL345 or ADXL343", "Acceleration", (0x1D, 0x53), b"\x00", 1, 0xFF, (0xE5,)),
    ("mma8451", "MMA8451", "Acceleration", (0x1C, 0x1D), b"\x0d", 1, 0xFF, (0x1A,)),
    ("mma8451", "MMA8452 or MMA8453", "Acceleration", (0x1C, 0x1D), b"\x0d", 1, 0xFF, (0x2A, 0x3A)),
    ("bno055", "BNO055", "Which way up and heading, worked out", (0x28, 0x29), b"\x00", 1, 0xFF, (0xA0,)),
    ("lis3mdl", "LIS3MDL", "Compass", (0x1C, 0x1E), b"\x0f", 1, 0xFF, (0x3D,)),
    ("", "LIS2MDL", "Compass", (0x1E,), b"\x4f", 1, 0xFF, (0x40,)),
    ("", "HMC5883L", "Compass", (0x1E,), b"\x0a", 3, 0xFFFFFF, (0x483433,)),
    ("qmc5883", "QMC5883L", "Compass", (0x0D,), b"\x0d", 1, 0xFF, (0xFF,)),
    ("ina226", "INA226", "Current, voltage and power, up to 36 V", range(0x40, 0x50), b"\xff", 2, 0xFFF0, (0x2260,)),
    ("ina260", "INA260", "Current, voltage and power, shunt built in", range(0x40, 0x50), b"\xff", 2, 0xFFF0, (0x2270,)),
    ("ina3221", "INA3221", "Three currents and voltages", range(0x40, 0x44), b"\xff", 2, 0xFFFF, (0x3220,)),
    ("ina238", "INA238", "Current, voltage and power, up to 85 V", range(0x40, 0x50), b"\x3f", 2, 0xFFF0, (0x2380,)),
    ("ina238", "INA237", "Current, voltage and power, up to 85 V", range(0x40, 0x50), b"\x3f", 2, 0xFFF0, (0x2370,)),
    ("ina228", "INA228", "Current, voltage and power, up to 85 V", range(0x40, 0x50), b"\x3f", 2, 0xFFF0, (0x2280,)),
    ("hdc1080", "HDC1080", "Temperature and humidity", (0x40,), b"\xff", 2, 0xFFFF, (0x1050, 0x1000)),
    ("", "HDC2080 or HDC2010", "Temperature and humidity", (0x40, 0x41), b"\xfe", 2, 0xFFFF, (0xD007,)),
    ("tmp117", "TMP117", "Temperature, to a tenth of a degree", range(0x48, 0x4C), b"\x0f", 2, 0x0FFF, (0x117,)),
    ("adt7410", "ADT7410 or ADT7420", "Temperature", range(0x48, 0x4C), b"\x0b", 1, 0xF8, (0xC8,)),
    ("mcp9808", "MCP9808", "Temperature, to a quarter of a degree", range(0x18, 0x20), b"\x06", 2, 0xFFFF, (0x0054,)),
    ("mcp9600", "MCP9600 or MCP9601", "Thermocouple temperature", range(0x60, 0x68), b"\x20", 1, 0xFE, (0x40,)),
    ("opt3001", "OPT3001", "Light", range(0x44, 0x48), b"\x7e", 2, 0xFFFF, (0x5449,)),
    ("tsl2591", "TSL2591", "Light, very dim to full sun", (0x29,), b"\xb2", 1, 0xFF, (0x50,)),
    ("tcs34725", "TCS34725", "Colour light sensor", (0x29,), b"\x92", 1, 0xFF, (0x44, 0x4D)),
    ("vl53l0x", "VL53L0X", "Distance by laser, up to 2 m", (0x29,), b"\xc0", 1, 0xFF, (0xEE,)),
    ("", "VL53L1X", "Distance by laser, up to 4 m", (0x29,), b"\x01\x0f", 2, 0xFFFF, (0xEACC, 0xEBAA)),
    ("vl6180", "VL6180X", "Distance by laser, up to 20 cm, and light", (0x29,), b"\x00\x00", 1, 0xFF, (0xB4,)),
    ("apds9960", "APDS-9960", "Gesture, nearness and colour", (0x39,), b"\x92", 1, 0xFF, (0xAB, 0x9C, 0xA8)),
    ("ltr390", "LTR-390", "Ultraviolet and light", (0x53,), b"\x06", 1, 0xF0, (0xB0,)),
    ("ens160", "ENS160", "Air quality (VOC and estimated CO2)", (0x52, 0x53), b"\x00", 2, 0xFFFF, (0x6001, 0x6101)),
    ("ccs811", "CCS811", "Air quality (VOC and estimated CO2)", (0x5A, 0x5B), b"\x20", 1, 0xFF, (0x81,)),
    ("", "MAX30102 or MAX30105", "Pulse and blood oxygen", (0x57,), b"\xff", 1, 0xFF, (0x15,)),
    ("", "CAP1188", "Touch pads", range(0x28, 0x2E), b"\xfd", 1, 0xFF, (0x50, 0x6D)),
    ("", "FT6206 or FT6236", "Touch screen controller", (0x38,), b"\xa8", 1, 0xFF, (0x11, 0x17, 0xCD)),
    ("seesaw", "Seesaw board (Adafruit)", "A small helper chip with pins, knobs or keys", (0x30, 0x31, 0x32, 0x33, 0x36, 0x37, 0x38, 0x39, 0x3A,
     0x3B, 0x49), b"\x00\x01", 1, 0xFF, (0x55, 0x84, 0x85, 0x86, 0x87)),
]
SENSIRION = [   # (driver, name, what, addresses, command, bytes back): known by the check byte in the answer
    ("sht4x", "SHT40, SHT41 or SHT45", "Temperature and humidity", (0x44, 0x45, 0x46), b"\x89", 6),
    ("sht3x", "SHT30, SHT31 or SHT35", "Temperature and humidity", (0x44, 0x45), b"\xf3\x2d", 3),
    ("shtc3", "SHTC3", "Temperature and humidity", (0x70,), b"\xef\xc8", 3),
    ("scd4x", "SCD40 or SCD41", "Carbon dioxide, temperature and humidity", (0x62,), b"\x36\x82", 9),
    ("scd30", "SCD30", "Carbon dioxide, temperature and humidity", (0x61,), b"\xd1\x00", 3),
    ("sgp30", "SGP30", "Air quality (VOC and estimated CO2)", (0x58,), b"\x36\x82", 9),
    ("", "SGP40 or SGP41", "Air quality (VOC and NOx)", (0x59,), b"\x36\x82", 9),
]
# Asking for an ID writes a register's address. These take any byte written to them as data.
BLIND = [
    (range(0x20, 0x28), "a PCF8574 sets its eight pins to whatever is written to it"),
    (range(0x38, 0x40), "a PCF8574A sets its eight pins, and an OLED display draws, whatever is written to it"),
    (range(0x60, 0x68), "an MCP4725 changes its output voltage when it is written to"),
    (range(0x70, 0x78), "a TCA9548A multiplexer changes which of its buses are joined"),
    (range(0x4B, 0x4C), "a MAX9744 amplifier takes the byte as its volume"),
]


def crc8(data: bytes) -> int:
    """Sensirion's check byte."""
    crc = 0xFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc << 1 ^ 0x31 if crc & 0x80 else crc << 1) & 0xFF
    return crc


def words_ok(data: bytes) -> bool:
    return len(data) >= 3 and all(crc8(data[i:i + 2]) == data[i + 2] for i in range(0, len(data) - 2, 3))


def can_ask(address: int) -> bool:
    return any(address in at for _, _, _, at, *_ in IDS) or any(address in s[3] for s in SENSIRION) \
        or address in range(0x20, 0x28) or address in range(0x50, 0x58)


def warning(address: int) -> str:
    return next((f"To ask, a register's number is written to it, and {why}." for at, why in BLIND if address in at), "")


def identify(bus, address: int, sleep) -> dict:
    """Asks a part who it is: {"driver", "name", "what", "why"} or {"driver": "", "name": "", "why"}."""
    from .i2c import BusStuck
    for driver, name, what, at, command, count in SENSIRION:
        if address in at:
            try:
                # A write, a stop and then the read: these parts do not take a repeated start.
                bus.transfer(address, command)
                sleep(0.012)
                if words_ok(bus.transfer(address, b"", count)):
                    return {"driver": driver, "name": name, "what": what,
                            "why": "It answered this maker's question with a right check byte."}
            except BusStuck:
                raise
            except BoardError:
                pass
    clock = None
    for driver, name, what, at, register, count, mask, values in IDS:
        if address not in at:
            continue
        if address == 0x68 and register == b"\x00" and clock is None:
            # A clock's first register is its seconds, which pass through some of the IDs that come next.
            clock = _clock(bus)
            if clock:
                return clock
        try:
            if register == b"\x00\x01":   # seesaw needs a moment between the question and the answer
                bus.transfer(address, register)
                sleep(0.001)
                data = bus.transfer(address, b"", count)
            else:
                data = bus.transfer(address, register, count)
        except BusStuck:
            raise
        except BoardError:
            continue
        got = int.from_bytes(data, "big")
        if got & mask in values:
            return {"driver": driver, "name": name, "what": what,
                    "why": f"Its ID register 0x{register.hex().upper()} reads 0x{got:0{count * 2}X}."}
    return _by_habit(bus, address) or {"driver": "", "name": "", "what": "",
                                       "why": "It did not answer any ID question this tool knows. Pick the part yourself."}


def _clock(bus) -> dict:
    try:
        now = bus.transfer(0x68, b"\x00", 7)
        tidy = all((b & 0x0F) <= 9 for b in now) and 1 <= now[3] <= 7 and now[4] & 0x3F and now[5] & 0x1F
        if not tidy or now[0] & 0x70 > 0x50 or now[1] & 0x70 > 0x50:
            return {}
        rest = bus.transfer(0x68, b"\x0e", 5)
    except BoardError:
        return {}
    if rest[4] & 0x3F == 0 and rest[1] & 0x70 == 0 and -40 <= (rest[3] ^ 0x80) - 0x80 <= 85:
        return {"driver": "ds3231", "name": "DS3231", "what": "Clock with its own battery, very steady",
                "why": "It counts time and has the temperature register only a DS3231 has."}
    return {"driver": "ds1307", "name": "DS1307 or similar", "what": "Clock with its own battery",
            "why": "Its first registers hold a time and date."}


def _by_habit(bus, address: int) -> dict | None:
    """Parts without an ID that still give themselves away by what their registers hold."""
    def read(register: int, count: int) -> bytes:
        return bus.transfer(address, bytes([register]), count)
    try:
        if 0x20 <= address <= 0x27:
            was = bus.transfer(address, b"", 1)
            a = read(0x00, 22)
            # A TCA9555 goes back and forth between the two ports of a pair, and its polarity registers hold zero.
            if len(set(a[0::2])) == len(set(a[1::2])) == 1 and read(0x04, 2) == b"\x00\x00" and any(a):
                return {"driver": "tca9555", "name": "TCA9555, TCA9535 or PCA9555", "what": "Sixteen pins more",
                        "why": "Its registers come in pairs, as a TCA9555's do."}
            x, y = read(0x15, 2), read(0x0A, 2)
            if x[0] == x[1] and y[0] == y[1] and not x[0] & ~0x15 and not y[0] & ~0x0A and (x[0] or y[0]):
                bus.transfer(address, was)     # its pins took each number written: back to what they were
                return {"driver": "pcf8574", "name": "PCF8574", "what": "Eight pins more",
                        "why": "It has no registers: every byte read is its eight pins."}
            if len(set(a)) == 1:
                return None
            if a[0x0B:] == a[:0x0B]:
                return {"driver": "mcp23008", "name": "MCP23008", "what": "Eight pins more",
                        "why": "It has eleven registers, as an MCP23008 does."}
            if a[0x0A] == a[0x0B] and not a[0x0A] & 1:
                return {"driver": "mcp23017", "name": "MCP23017", "what": "Sixteen pins more",
                        "why": "Its settings read the same at two addresses, as an MCP23017's do."}
        if 0x40 <= address <= 0x4F and read(0x00, 2) == b"\x39\x9f":
            return {"driver": "ina219", "name": "INA219", "what": "Current, voltage and power, up to 26 V",
                    "why": "Its settings read 0x399F, an INA219's after power-up."}
        if 0x48 <= address <= 0x4B and read(0x01, 2) in (b"\x85\x83", b"\x05\x83"):
            return {"driver": "ads1115", "name": "ADS1115 or ADS1015", "what": "Four voltages",
                    "why": "Its settings read 0x8583, an ADS1115's after power-up."}
        if 0x50 <= address <= 0x57:
            return {"driver": "at24", "name": "EEPROM memory", "what": "Holds data without power",
                    "why": "Memory chips have no ID, but little else sits at this address."}
    except BoardError:
        return None
    return None
