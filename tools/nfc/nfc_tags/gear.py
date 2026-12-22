"""What to buy. One place for prices, with the month they were looked up."""

LOOKED_UP = "December 2026"
GEAR = {
    "looked_up": LOOKED_UP,
    "reader": {"title": "PN532 NFC module, V3 or V4", "price": "$8 to $24",
               "text": "A square board with a printed coil, usually red, with two small switches or solder pads that choose how it talks. "
                       "Boards sold as copies of the Elechouse V3 use the same chip and work the same."},
    "adapter": {"title": "USB serial adapter, 3.3 V", "price": "$3 to $15",
                "text": "Only when you would rather not use the header. A CP2102 or FTDI one is remembered, because it has a serial number. A CH340 is asked for each time."},
    "tags": {"title": "NTAG213 or NTAG215 stickers", "price": "about $0.20 to $0.50 each",
             "text": "An NTAG213 has room for an address or a Wi-Fi network, an NTAG215 for a whole contact. Every phone with NFC reads them."},
    "not": ["RC522 (the blue board): another chip, which this tool does not speak to.",
            "PN5180 and PN7160 boards: newer chips with another language.",
            "ACR122U and other USB readers: they work with a computer's own driver, not with this tool."]}
