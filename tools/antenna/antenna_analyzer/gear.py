"""What to buy for this tool, honestly. The one place prices live.

Looked up in December 2026: NanoVNA-H4 on eBay and Newegg (US sellers, 61 to 145 dollars; brand kits ask up to 190),
LiteVNA64 at 160 on eBay and 159 at R&L Electronics, V2 Plus4 at 169 to 269 (hgeek.com, Tindie), tinySA at 49 to 58 and
tinySA Ultra ZS-405 at 139 (CNX Software, December 2025), ZS-407 at 160 euro (Eleshop) to 320 dollars.
Which copies work: tinysa.org "Buying the tinySA", the NanoVNA V2 user manual, and rtl-sdr.com on copies without shielding.
"""

PRICED = "December 2026"
GEAR = [
    {"id": "h4", "name": "NanoVNA-H4", "price": "$60 to $145", "pick": True, "reach": "10 kHz to 1.5 GHz", "for": "The one to start with. LoRa, ADS-B, GMRS, amateur bands and cables, with 401 points and a 4 inch screen of its own.",
     "buy": "Ask for hardware 4.3 or later with 'H4' on the back. Copies run the same firmware and mostly work; the bad ones leave out the metal shields inside, and read noise above 900 MHz.", "with": "It comes with an open, a short, a load, a through and two short cables, which is all calibration needs. SMA plugs."},
    {"id": "h", "name": "NanoVNA-H", "price": "$50 to $80", "reach": "10 kHz to 1.5 GHz", "for": "The same measurements on a small screen, 101 points at a time. This tool joins several sweeps, so it only takes longer.",
     "buy": "Look for 'NanoVNA-H' with shields. The cheapest white boards without a case or shields are poor above 300 MHz.", "with": "The same calibration set as the H4."},
    {"id": "lite", "name": "LiteVNA64", "price": "$130 to $200", "reach": "50 kHz to 6.3 GHz", "for": "For Wi-Fi, Zigbee and GPS antennas, which the NanoVNA-H4 does not reach. Fast.",
     "buy": "Works here with the V2's own protocol. The designer of the V2 calls it a copy that overstates its range: expect good numbers to about 3 GHz and rough ones above.", "with": "Calibration set and cables."},
    {"id": "plus4", "name": "NanoVNA V2 Plus4", "price": "$170 to $270", "reach": "50 kHz to 4.4 GHz", "for": "The same reach for 2.4 GHz with a wider range between strong and weak: the better one for filters.",
     "buy": "Sold by its makers as HCXQS or NanoRFE. The small red 'V2' or 'SAA-2' boards work here too, up to 3 GHz.", "with": "Calibration set and cables."},
    {"id": "sa", "name": "tinySA", "price": "$50 to $70", "spectrum": True, "reach": "100 kHz to 960 MHz", "for": "The Spectrum page: what is on the air or on a wire, and how strong. It does not measure antennas.",
     "buy": "Buy from a seller that tinysa.org lists. Copies are common, look the same and read wrong.", "with": "SMA plugs, a short cable and a telescopic antenna. Do not use that antenna outdoors: static breaks the input."},
    {"id": "ultra", "name": "tinySA Ultra", "price": "$140 to $320", "spectrum": True, "reach": "100 kHz to 6 GHz, or 7.3 GHz for the ZS-407", "for": "The Spectrum page with Wi-Fi, Bluetooth and cellular too, a 4 inch screen and a quieter input.",
     "buy": "ZS-405, ZS-406 and ZS-407 all work. Buy from a seller that tinysa.org lists.", "with": "SMA plugs, a short cable and a telescopic antenna."},
]

# From tinysa.org, "Safe Operation". The table there is for the tinySA; a NanoVNA's ports stand about as much.
SAFE = [("5 V DC or more on the line", "A DC block, then 3 dB"), ("1 W transmitter", "40 dB"), ("10 W transmitter", "50 dB"), ("100 W transmitter", "60 dB")]
