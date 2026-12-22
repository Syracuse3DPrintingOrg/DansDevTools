"""What people have antennas for, with the frequency that matters for each.

Frequencies are for the United States (FCC parts 15, 22, 24, 27, 87, 90, 95 and 97), with Europe's where a device is
sold with either. f is the one frequency the answer is about, lo and hi the band the antenna has to cover.
"""

from __future__ import annotations

M = 1_000_000
BANDS = [
    # LoRa, sensors and short range
    {"id": "lora915", "group": "LoRa and Sensors", "name": "LoRa and Meshtastic, 915 MHz", "f": 915 * M, "lo": 902 * M, "hi": 928 * M, "note": "United States. Meshtastic's LongFast is at 906.875 MHz"},
    {"id": "lora868", "group": "LoRa and Sensors", "name": "LoRa and Meshtastic, 868 MHz", "f": 868 * M, "lo": 863 * M, "hi": 870 * M, "note": "Europe. Many antennas sold as 915 are these"},
    {"id": "ism433", "group": "LoRa and Sensors", "name": "433 MHz sensors and remotes", "f": 433.92 * M, "lo": 433.05 * M, "hi": 434.79 * M, "note": "Weather stations, doorbells, tire sensors in Europe"},
    {"id": "ism315", "group": "LoRa and Sensors", "name": "315 MHz remotes", "f": 315 * M, "lo": 314 * M, "hi": 316 * M, "note": "Car keys, garage doors and tire sensors in the United States"},
    {"id": "zwave", "group": "LoRa and Sensors", "name": "Z-Wave", "f": 908.4 * M, "lo": 908 * M, "hi": 921 * M, "note": "908.4 and 916 MHz, Long Range to 920"},
    {"id": "wifi24", "group": "Wi-Fi, Zigbee and Bluetooth", "name": "Wi-Fi, Zigbee and Bluetooth, 2.4 GHz", "f": 2440 * M, "lo": 2400 * M, "hi": 2484 * M, "note": "Thread and Matter too"},
    {"id": "wifi5", "group": "Wi-Fi, Zigbee and Bluetooth", "name": "Wi-Fi, 5 GHz", "f": 5500 * M, "lo": 5150 * M, "hi": 5895 * M, "note": ""},
    {"id": "wifi6e", "group": "Wi-Fi, Zigbee and Bluetooth", "name": "Wi-Fi, 6 GHz", "f": 6500 * M, "lo": 5925 * M, "hi": 7125 * M, "note": ""},
    # Listening
    {"id": "adsb", "group": "Receiving", "name": "ADS-B aircraft, 1090 MHz", "f": 1090 * M, "lo": 1088 * M, "hi": 1092 * M, "note": "Aircraft positions"},
    {"id": "uat", "group": "Receiving", "name": "ADS-B aircraft, 978 MHz", "f": 978 * M, "lo": 976 * M, "hi": 980 * M, "note": "Small aircraft in the United States"},
    {"id": "fm", "group": "Receiving", "name": "FM radio", "f": 98 * M, "lo": 88 * M, "hi": 108 * M, "note": ""},
    {"id": "noaa", "group": "Receiving", "name": "NOAA weather radio", "f": 162.475 * M, "lo": 162.4 * M, "hi": 162.55 * M, "note": ""},
    {"id": "air", "group": "Receiving", "name": "Aircraft voice", "f": 125 * M, "lo": 118 * M, "hi": 137 * M, "note": "AM"},
    {"id": "ais", "group": "Receiving", "name": "AIS and marine VHF", "f": 160 * M, "lo": 156 * M, "hi": 162.025 * M, "note": "Ships. AIS is at 161.975 and 162.025 MHz"},
    {"id": "noaasat", "group": "Receiving", "name": "Weather satellites, 137 MHz", "f": 137.5 * M, "lo": 137 * M, "hi": 138 * M, "note": ""},
    {"id": "gps", "group": "Receiving", "name": "GPS", "f": 1575.42 * M, "lo": 1563 * M, "hi": 1587 * M, "note": "Passive antennas only: one with an amplifier inside cannot be measured here"},
    # Two-way radio
    {"id": "gmrs", "group": "Two-Way Radio", "name": "GMRS and FRS", "f": 464.65 * M, "lo": 462.55 * M, "hi": 467.725 * M, "note": ""},
    {"id": "murs", "group": "Two-Way Radio", "name": "MURS", "f": 153 * M, "lo": 151.82 * M, "hi": 154.6 * M, "note": ""},
    {"id": "cb", "group": "Two-Way Radio", "name": "CB", "f": 27.185 * M, "lo": 26.965 * M, "hi": 27.405 * M, "note": "Channel 19 is 27.185 MHz"},
    {"id": "business-uhf", "group": "Two-Way Radio", "name": "Business radio, UHF", "f": 460 * M, "lo": 450 * M, "hi": 470 * M, "note": ""},
    # Amateur radio
    {"id": "ham70cm", "group": "Amateur Radio", "name": "70 cm", "f": 440 * M, "lo": 420 * M, "hi": 450 * M, "note": ""},
    {"id": "ham2m", "group": "Amateur Radio", "name": "2 m", "f": 146 * M, "lo": 144 * M, "hi": 148 * M, "note": ""},
    {"id": "ham125", "group": "Amateur Radio", "name": "1.25 m", "f": 223.5 * M, "lo": 222 * M, "hi": 225 * M, "note": ""},
    {"id": "ham33", "group": "Amateur Radio", "name": "33 cm", "f": 915 * M, "lo": 902 * M, "hi": 928 * M, "note": ""},
    {"id": "ham23", "group": "Amateur Radio", "name": "23 cm", "f": 1270 * M, "lo": 1240 * M, "hi": 1300 * M, "note": ""},
    {"id": "ham6m", "group": "Amateur Radio", "name": "6 m", "f": 50.5 * M, "lo": 50 * M, "hi": 54 * M, "note": ""},
    {"id": "ham10", "group": "Amateur Radio", "name": "10 m", "f": 28.5 * M, "lo": 28 * M, "hi": 29.7 * M, "note": ""},
    {"id": "ham12", "group": "Amateur Radio", "name": "12 m", "f": 24.94 * M, "lo": 24.89 * M, "hi": 24.99 * M, "note": ""},
    {"id": "ham15", "group": "Amateur Radio", "name": "15 m", "f": 21.225 * M, "lo": 21 * M, "hi": 21.45 * M, "note": ""},
    {"id": "ham17", "group": "Amateur Radio", "name": "17 m", "f": 18.118 * M, "lo": 18.068 * M, "hi": 18.168 * M, "note": ""},
    {"id": "ham20", "group": "Amateur Radio", "name": "20 m", "f": 14.175 * M, "lo": 14 * M, "hi": 14.35 * M, "note": ""},
    {"id": "ham30", "group": "Amateur Radio", "name": "30 m", "f": 10.125 * M, "lo": 10.1 * M, "hi": 10.15 * M, "note": ""},
    {"id": "ham40", "group": "Amateur Radio", "name": "40 m", "f": 7.15 * M, "lo": 7 * M, "hi": 7.3 * M, "note": ""},
    {"id": "ham60", "group": "Amateur Radio", "name": "60 m", "f": 5.36 * M, "lo": 5.33 * M, "hi": 5.41 * M, "note": ""},
    {"id": "ham80", "group": "Amateur Radio", "name": "80 m", "f": 3.75 * M, "lo": 3.5 * M, "hi": 4 * M, "note": ""},
    {"id": "ham160", "group": "Amateur Radio", "name": "160 m", "f": 1.9 * M, "lo": 1.8 * M, "hi": 2 * M, "note": ""},
    # Cellular
    {"id": "lte71", "group": "Cellular", "name": "Band 71, 600 MHz", "f": 650 * M, "lo": 617 * M, "hi": 698 * M, "note": "T-Mobile"},
    {"id": "lte12", "group": "Cellular", "name": "Bands 12 to 17, 700 MHz", "f": 740 * M, "lo": 698 * M, "hi": 798 * M, "note": "AT&T, Verizon, T-Mobile, FirstNet"},
    {"id": "lte5", "group": "Cellular", "name": "Band 5, 850 MHz", "f": 859 * M, "lo": 824 * M, "hi": 894 * M, "note": ""},
    {"id": "lte4", "group": "Cellular", "name": "Bands 4 and 66, AWS", "f": 1950 * M, "lo": 1710 * M, "hi": 2200 * M, "note": "Sends at 1710 to 1780, receives at 2110 to 2200"},
    {"id": "lte2", "group": "Cellular", "name": "Band 2, PCS", "f": 1920 * M, "lo": 1850 * M, "hi": 1990 * M, "note": ""},
    {"id": "lte41", "group": "Cellular", "name": "Band 41, 2.5 GHz", "f": 2593 * M, "lo": 2496 * M, "hi": 2690 * M, "note": ""},
    {"id": "n77", "group": "Cellular", "name": "Band 77, 3.7 GHz", "f": 3840 * M, "lo": 3700 * M, "hi": 3980 * M, "note": ""},
]
for _b in BANDS:
    for _k in ("f", "lo", "hi"):
        _b[_k] = round(_b[_k])
BY_ID = {b["id"]: b for b in BANDS}

# Who usually lives where in the United States, for the peaks a spectrum analyzer finds. From the FCC's table of
# frequency allocations (47 CFR 2.106). Narrow entries come first: the first that holds the frequency is used.
NEIGHBOURS = [
    (0.53, 1.71, "AM broadcast", "stations"), (3.5, 4.0, "Amateur, 80 m", ""), (5.9, 6.2, "Shortwave broadcast", ""), (7.0, 7.3, "Amateur, 40 m", ""),
    (9.4, 9.9, "Shortwave broadcast", ""), (13.553, 13.567, "NFC and RFID", ""), (14.0, 14.35, "Amateur, 20 m", ""), (21.0, 21.45, "Amateur, 15 m", ""),
    (26.965, 27.405, "CB radio", ""), (28.0, 29.7, "Amateur, 10 m", ""), (49.6, 50.0, "Old cordless phones and baby monitors", ""), (50.0, 54.0, "Amateur, 6 m", ""),
    (54.0, 88.0, "TV channels 2 to 6", "stations"), (88.0, 108.0, "FM broadcast", "stations"), (108.0, 118.0, "Aircraft navigation", ""), (118.0, 137.0, "Aircraft voice", ""),
    (137.0, 138.0, "Weather satellites", ""), (144.0, 148.0, "Amateur, 2 m", ""), (151.8, 154.6, "Business radio and MURS", ""), (156.0, 161.9, "Marine VHF", ""),
    (161.95, 162.05, "AIS, ships", ""), (162.39, 162.56, "NOAA weather radio", "stations"), (174.0, 216.0, "TV channels 7 to 13", "stations"), (222.0, 225.0, "Amateur, 1.25 m", ""),
    (225.0, 400.0, "Military aircraft", ""), (314.0, 316.0, "Car keys and garage doors, 315 MHz", ""), (390.0, 390.1, "Garage doors, 390 MHz", ""), (401.0, 406.1, "Weather balloons and satellites", ""),
    (433.0, 434.8, "433 MHz sensors and remotes", "sdr"), (420.0, 450.0, "Amateur, 70 cm", ""), (462.5, 467.75, "GMRS and FRS", ""), (450.0, 470.0, "Business radio", ""),
    (470.0, 608.0, "TV channels 14 to 36", "stations"), (614.0, 698.0, "Cellular, band 71", "sdr"), (698.0, 806.0, "Cellular, 700 MHz", "sdr"), (806.0, 824.0, "Public safety radio", ""),
    (824.0, 894.0, "Cellular, 850 MHz", "sdr"), (902.0, 928.0, "LoRa, Z-Wave, utility meters, 915 MHz", "sdr"), (928.0, 960.0, "Pagers and links", ""), (960.0, 1164.0, "Aircraft transponders and ADS-B", "sdr"),
    (1240.0, 1300.0, "Amateur, 23 cm", ""), (1525.0, 1559.0, "Inmarsat", ""), (1559.0, 1610.0, "GPS and other navigation satellites", ""), (1616.0, 1626.5, "Iridium", ""),
    (1695.0, 1780.0, "Cellular phones sending, AWS", "sdr"), (1850.0, 1995.0, "Cellular, PCS", "sdr"), (2110.0, 2200.0, "Cellular towers, AWS", "sdr"), (2320.0, 2345.0, "SiriusXM radio", ""),
    (2400.0, 2484.0, "Wi-Fi, Bluetooth, Zigbee and microwave ovens", "sdr"), (2496.0, 2690.0, "Cellular, band 41", "sdr"), (3450.0, 3980.0, "5G, 3.5 to 3.9 GHz", ""), (5150.0, 5895.0, "Wi-Fi, 5 GHz", "sdr"), (5925.0, 7125.0, "Wi-Fi, 6 GHz", ""),
]


def neighbour(f: float) -> dict:
    """{"name", "see"}: who a signal at this frequency probably is, and which list knows more."""
    mhz = f / 1e6
    for lo, hi, name, see in NEIGHBOURS:
        if lo <= mhz <= hi:
            return {"name": name, "see": see}
    return {"name": "Nobody in particular", "see": ""}
