"""What to buy, for somebody who has no oscilloscope yet, and the limits that are said before the first use.

Prices are for one, in US dollars, as shops and marketplaces showed them in the month below, the bench scopes' from a
comparison of July 2026 (atomic14.com). This is the only place they are written down."""

PRICES_FROM = "December 2026"

GEAR = [
    {"id": "6022be", "name": "Hantek 6022BE", "price": "$55 to $85", "points": "2 channels, 20 MHz", "best": True,
     "for": "The one to get. For audio, supplies, serial and I2C, PWM, servos and clocks up to about 15 MHz. It comes with two probes that switch between x1 and x10.",
     "which": "It has to say 6022BE. The Hantek 6052, 6074 and 6254 are other scopes and do not work here."},
    {"id": "6022bl", "name": "Hantek 6022BL", "price": "$65 to $130", "points": "2 channels, 20 MHz, and a logic analyzer",
     "for": "The same scope, with a button that turns it into a 16-channel logic analyzer, which Pins and Buses can use.",
     "which": "Press its button marked H/P in before plugging it in. Otherwise it comes up as the logic analyzer."},
    {"id": "dds120", "name": "SainSmart or Buudai DDS120", "price": "Was about $70, now only used", "points": "2 channels, 20 MHz, with AC coupling",
     "for": "No longer made. The only one here that can switch to AC coupling, which is good for ripple.", "which": "The DDS140 is another scope and does not work here."},
    {"id": "dso2020", "name": "Voltcraft DSO-2020", "price": "Only used, if at all", "points": "2 channels, 20 MHz", "for": "A 6022BE under another name.", "which": ""},
]

BENCH = [
    {"id": "ds1000z", "name": "Rigol DS1054Z and its family", "price": "$280 to $360", "points": "4 channels, 50 to 100 MHz", "port": 5555},
    {"id": "dho800", "name": "Rigol DHO802, DHO804, DHO814", "price": "$230 to $460", "points": "2 or 4 channels, 12 bits", "port": 5555},
    {"id": "sds1000x-e", "name": "Siglent SDS1202X-E, SDS1104X-E", "price": "$340 to $500", "points": "2 or 4 channels, 100 to 200 MHz", "port": 5025},
]

# Said before the first use, and in the help. The numbers are from the Hantek 6022BE manual, appendix A.
LIMITS = [
    {"icon": "alert", "tone": "bad", "title": "The clip is ground",
     "text": "The probe's black clip is joined to this device's ground through the USB plug. It goes on the circuit's ground and nowhere else. On anything that is not at ground, it makes a short circuit."},
    {"icon": "bolt", "tone": "bad", "title": "Never the mains",
     "text": "Nothing that is connected to a wall socket without a transformer: no lamp, no motor drive, no open mains supply. The clip there puts the mains on this device, and on you."},
    {"icon": "gauge", "tone": "warn", "title": "5 volts at x1",
     "text": "The scope reads up to 5 V either way. From 5 V up, set the switch on the probe to x10, and here too: then it reads up to 50 V. More than 35 V at the scope itself destroys it."},
]
