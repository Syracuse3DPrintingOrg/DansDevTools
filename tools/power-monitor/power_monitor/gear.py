"""What to buy, for somebody who has no tester, meter or load yet.

Prices are for one, in US dollars, as shops and marketplaces had them in the
month below. This is the only place they are written down, apart from the notes
in tool.toml.
"""

PRICES_FROM = "December 2026"

GEAR = {
    "usb": [
        {"name": "FNIRSI FNB58", "price": "$40 to $60", "best": True, "for": "100 readings a second, up to 28 V and 7 A. Has its own screen, and works without this device too.",
         "which": "Any seller. The Bluetooth kind works the same here. Connect its small USB port marked PC or HID to this device."},
        {"name": "FNIRSI FNB48P or FNB48S", "price": "$30 to $50", "for": "The same readings in a smaller case.", "which": "The older FNB48 and the C1 work as well. The FNB38 has no port for this."},
        {"name": "ChargerLAB POWER-Z KM003C", "price": "$80 to $110", "for": "USB-C only, up to 50 V, so it reaches 240 W chargers. Also tells what a USB-C charger offers.",
         "which": "The KM003C. The KM002C and the KT002 are not read here."},
    ],
    "meter": [
        {"name": "OWON XDM1041", "price": "$100 to $140", "best": True, "for": "A bench meter with 55,000 counts. It can be set from this screen.",
         "which": "The XDM1241 is the same with a battery inside, for $20 to $50 more. Its USB port goes to this device."},
        {"name": "UNI-T UT61E+", "price": "$70 to $105", "for": "A hand-held meter with 22,000 counts and mains safety ratings.",
         "which": "With the USB cable, UT-D09, in the box. The UT61B+, UT61D+ and the UT161 models work too. The older UT61E without the plus does not."},
        {"name": "A SCPI bench meter you have", "price": "", "for": "Siglent, Rigol, Keysight, Keithley and others, on the network or a serial port.", "which": "One that answers *IDN? and READ?."},
    ],
    "load": [
        {"name": "Atorch DL24P", "price": "$40 to $90", "best": True, "for": "Tests batteries and power banks up to 150 W. Four wires, so its leads do not spoil the reading.",
         "which": "Both kinds work: the older with a serial port and the newer without one. The shop seldom says which. The DL24 is the same with a smaller cooler."},
    ],
}
