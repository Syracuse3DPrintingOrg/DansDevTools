"""The 40-pin header: what each pin is, what its functions are called in words, and what goes where.

Nothing here touches hardware. hardware.py reads the pins, demo.py pretends to.
"""

from __future__ import annotations

import re

# By place on the header, 1 to 40: a supply, or the GPIO (Broadcom) number.
HEADER = ["3V3", "5V", 2, "5V", 3, "GND", 4, 14, "GND", 15, 17, 18, 27, "GND", 22, 23, "3V3", 24, 10, "GND",
          9, 25, 11, 8, "GND", 7, 0, 1, 5, "GND", 6, 12, 13, "GND", 19, 16, 26, 20, "GND", 21]
PLACE = {what: place for place, what in enumerate(HEADER, 1) if isinstance(what, int)}
GPIOS = sorted(PLACE)
SUPPLY = {
    "3V3": ("3.3 V", "Power for sensors and logic, 3.3 V. Keep what you take from both 3.3 V pins together under about "
                     "500 mA."),
    "5V": ("5 V", "Straight from the board's power input, with no fuse of its own. Never join it to a GPIO pin: they "
                  "stand 3.3 V at most."),
    "GND": ("Ground", "The common return. Every part you connect needs one of these, and all of them are joined."),
}
# What a pin is usually used for, short enough for the drawing.
JOB = {0: "ID", 1: "ID", 2: "SDA", 3: "SCL", 4: "1-Wire", 14: "TXD", 15: "RXD", 7: "CE1", 8: "CE0", 9: "MISO",
       10: "MOSI", 11: "SCLK", 12: "PWM0", 13: "PWM1", 18: "PWM0", 19: "PWM1"}
KIND = {0: "id", 1: "id", 2: "i2c", 3: "i2c", 14: "uart", 15: "uart", 7: "spi", 8: "spi", 9: "spi", 10: "spi",
        11: "spi"}

# What the kernel's pinctrl calls a function, in words. The first match wins.
WORDS = [(re.compile(p + "$"), text) for p, text in (
    (r"(?:SDA|I2C)(\d)(?:_SDA)?", "I2C {0} data (SDA)"), (r"SCL(\d)|I2C(\d)_SCL", "I2C {0} clock (SCL)"),
    (r"TXD(\d)", "Serial {0} transmit (TXD)"), (r"RXD(\d)", "Serial {0} receive (RXD)"),
    (r"CTS(\d)", "Serial {0} clear to send (CTS)"), (r"RTS(\d)", "Serial {0} request to send (RTS)"),
    (r"SPI(\d)_MOSI", "SPI {0} data out (MOSI)"), (r"SPI(\d)_MISO", "SPI {0} data in (MISO)"),
    (r"SPI(\d)_SCLK", "SPI {0} clock (SCLK)"), (r"SPI(\d)_CE(\d)(?:_N)?", "SPI {0} chip select {1}"),
    (r"PWM(\d)_(?:CHAN)?(\d)", "Hardware PWM {0}, channel {1}"), (r"PWM(\d)", "Hardware PWM, channel {0}"),
    (r"GPCLK(\d)", "Clock output {0}"),
    (r"(?:PCM_CLK|I2S\d_SCLK)", "Digital audio bit clock (I2S)"), (r"(?:PCM_FS|I2S\d_WS)", "Digital audio frame (I2S)"),
    (r"(?:PCM_DIN|I2S\d_SDI\d)", "Digital audio in (I2S)"), (r"(?:PCM_DOUT|I2S\d_SDO\d)", "Digital audio out (I2S)"),
    (r"I2CSL_.*", "I2C or SPI answering to another master"),
    (r"SD(\d)_(?:CLK|CMD|DAT\d)", "SD card bus {0}"), (r"ARM_.*", "Processor debugging (JTAG)"),
    (r"DPI_.*|PCLK|DE|LCD_.*", "Parallel display"), (r"SA\d+|SD\d+|SOE_.*|SWE_.*", "Parallel memory bus"),
    (r"PIO\d?", "Programmable I/O (PIO)"), (r"PROC_RIO\d*|SYS_RIO\d*", "Processor I/O"),
    (r"TX(\d)", "Serial {0} transmit (TXD)"), (r"RX(\d)", "Serial {0} receive (RXD)"),
)]
# The ones hardly anybody looks for go to the end of a pin's list.
RARE = ("Parallel", "Processor", "SD card", "I2C or SPI answering")


def words(function: str) -> str:
    """'SPI0_MOSI' as 'SPI 0 data out (MOSI)'. A name nobody has put into words is given as it is."""
    for pattern, text in WORDS:
        if m := pattern.match(function):
            return text.format(*[g for g in m.groups() if g is not None])
    return function


def in_words(functions: list[str]) -> list[str]:
    out = list(dict.fromkeys(words(f) for f in functions if f and f != "-"))
    return sorted(out, key=lambda t: t.startswith(RARE))


def short(function: str) -> str:
    """A special function in the few letters the drawing has room for."""
    m = re.match(r"(?:SPI\d_|PCM_)?(MOSI|MISO|SCLK|CE\d|SDA|SCL|TXD|RXD|TX|RX|CTS|RTS|GPCLK|PWM|CLK|FS|DIN|DOUT)", function)
    return {"TX": "TXD", "RX": "RXD", "GPCLK": "CLK"}.get(m[1], m[1]) if m else "Alt"


# ---------- What goes where ----------
#
# Each wire is (the part's terminal, where it goes, a note). Where is a supply, a GPIO that this job has to
# use, or "a", "b", "c" for any free pin, given out in the order of `free` below.

FREE = [17, 27, 22, 23, 24, 25, 5, 6, 16, 26, 20, 21, 12, 13, 19, 18]

JOBS = [
    {"id": "i2c", "title": "I2C Sensor or Display", "icon": "sensor",
     "text": "Four wires. Up to about a hundred parts can share these two signal pins, each at its own address.",
     "wires": [("VIN or VCC", "3V3", "3.3 V unless the board says 5 V only"), ("GND", "GND", ""),
               ("SDA", 2, "data"), ("SCL", 3, "clock")],
     "note": "The board has pull-ups on both signal pins already.", "next": {"label": "Scan the Bus", "page": "i2c"}},
    {"id": "uart", "title": "USB Serial Adapter or Serial Device", "icon": "terminal",
     "text": "Three wires, crossed: what one side sends, the other receives.",
     "wires": [("GND", "GND", "always first"), ("RXD", 14, "the header's transmit pin"),
               ("TXD", 15, "the header's receive pin")],
     "note": "3.3 V signals only. An adapter set to 5 V, or RS-232, damages the board. Do not join the adapter's power "
             "pin.", "next": {"label": "Watch It in Logic", "page": "logic"}},
    {"id": "servo", "title": "Hobby Servo", "icon": "gauge",
     "text": "The signal comes from a pin. The power does not.",
     "wires": [("Signal (orange or white)", 18, "50 pulses a second"), ("GND (brown or black)", "GND", "joined to the "
               "servo supply's ground too"), ("Power (red)", "5V", "one small servo at most")],
     "note": "A servo that is working hard pulls the 5 V down and can restart the board. Give anything bigger than a "
             "micro servo its own 5 V supply.", "next": {"label": "Move a Servo", "page": "signals"}},
    {"id": "relay", "title": "Relay Board", "icon": "power",
     "text": "One pin for each relay, with the relay coils on 5 V.",
     "wires": [("VCC", "5V", "the coils"), ("GND", "GND", ""), ("IN1", "a", "relay 1"), ("IN2", "b", "relay 2")],
     "note": "Many boards switch on when the pin goes low, so a relay can click when the pin becomes an output. Some 5 V "
             "boards do not switch off fully from 3.3 V: look for one with an optocoupler and a JD-VCC jumper.",
     "next": {"label": "Switch It", "pin": "a"}},
    {"id": "ds18b20", "title": "DS18B20 Temperature Sensor", "icon": "temp",
     "text": "Three wires and one resistor. More sensors go on the same three wires.",
     "wires": [("VDD (red)", "3V3", ""), ("GND (black)", "GND", ""), ("DQ (yellow or white)", 4, "4.7 k\u03a9 resistor "
               "from here to 3.3 V")],
     "note": "Without the 4.7 k\u03a9 resistor nothing answers.", "next": {"label": "Read It", "page": "wire"}},
    {"id": "display", "title": "SPI Display", "icon": "tv",
     "text": "Small TFT and e-paper displays: ILI9341, ST7789, SSD1306, Waveshare.",
     "wires": [("VCC", "3V3", ""), ("GND", "GND", ""), ("SCK or CLK", 11, "clock"), ("SDA, DIN or MOSI", 10, "data"),
               ("CS", 8, "chip select 0"), ("DC or RS", "a", "data or command"), ("RST", "b", "reset"),
               ("BL or LED", "c", "backlight")],
     "note": "On a display board SDA and SCL are often SPI under an I2C name. Eight pins means SPI.",
     "next": {"label": "Check SPI", "page": "wire"}},
    {"id": "flash", "title": "SPI Flash Chip", "icon": "chip",
     "text": "An 8-pin memory chip from a router, a camera or a PC, out of its board.",
     "wires": [("8 VCC", "3V3", "3.3 V parts only, not 1.8 V"), ("4 GND", "GND", ""), ("6 CLK", 11, ""),
               ("5 DI", 10, "MOSI"), ("2 DO", 9, "MISO"), ("1 CS", 8, ""), ("3 WP and 7 HOLD", "3V3", "both held high")],
     "note": "Read it on its own. In its board, the board's own processor often wakes up on the same wires.",
     "next": {"label": "Identify It", "page": "wire"}},
    {"id": "button", "title": "Button or Switch", "icon": "target",
     "text": "Two wires. The pin's own pull-up does the rest.",
     "wires": [("One side", "a", "set as an input with pull-up"), ("The other side", "GND", "")],
     "note": "The pin reads high until the button is pressed, then low.", "next": {"label": "Watch It", "pin": "a"}},
    {"id": "led", "title": "LED", "icon": "sun",
     "text": "An LED always needs a resistor, 330 \u03a9 to 1 k\u03a9.",
     "wires": [("Long leg (+)", "a", "through the resistor"), ("Short leg (-)", "GND", "")],
     "note": "One pin gives up to 16 mA, and all of them together about 50 mA. For more light, switch it with a "
             "transistor.", "next": {"label": "Light It", "pin": "a"}},
    {"id": "encoder", "title": "Rotary Encoder", "icon": "refresh",
     "text": "Two signals a quarter turn apart, and the push switch.",
     "wires": [("+ or VCC", "3V3", "not 5 V: its pull-ups would put 5 V on the pins"), ("GND", "GND", ""),
               ("CLK or A", "a", "pull-up"), ("DT or B", "b", "pull-up"), ("SW", "c", "pull-up")],
     "note": "Capture A and B in Logic to see which way it turns.", "next": {"label": "Capture It", "page": "logic"}},
    {"id": "stepper", "title": "Stepper Driver", "icon": "axis",
     "text": "A4988, DRV8825, TMC2209 and industrial drivers with STEP and DIR inputs.",
     "wires": [("VDD or VIO", "3V3", "the logic side"), ("GND", "GND", "both grounds"), ("STEP", "a", ""),
               ("DIR", "b", ""), ("EN", "GND", "low means on")],
     "note": "Never plug or unplug the motor while its supply is on: it destroys the driver.",
     "next": {"label": "Jog It", "page": "signals"}},
    {"id": "watch", "title": "Another Board's Signals", "icon": "scope",
     "text": "Listen to a bus or a signal between other parts, without joining in.",
     "wires": [("GND of the other board", "GND", "always first"), ("Signal 1", "a", ""), ("Signal 2", "b", "")],
     "note": "3.3 V signals only. From a 5 V board put 10 k\u03a9 in each signal wire and 20 k\u03a9 from the pin to ground.",
     "next": {"label": "Capture It", "page": "logic"}},
]


# The buses a job needs, by what a pin that has it says. Its pins being in use by that bus is how it should be.
NEEDS = {"i2c": ("I2C", "I2C"), "display": ("SPI", "SPI"), "flash": ("SPI", "SPI"), "ds18b20": ("1-Wire", "1-Wire"),
         "uart": ("Serial", "The serial port")}


def job(ident: str, pins: list[dict]) -> dict | None:
    """One job with its wires placed on this header as it is now: pins that are taken are passed over."""
    found = next((j for j in JOBS if j["id"] == ident), None)
    if found is None:
        return None
    by_gpio = {p["gpio"]: p for p in pins if p.get("gpio") is not None}
    fixed = {w[1] for w in found["wires"] if isinstance(w[1], int)}
    free = [g for g in FREE if g not in fixed and by_gpio.get(g, {}).get("state") == "free"]
    slots, grounds, wires, problems = {}, {}, [], []
    for terminal, where, note in found["wires"]:
        if where in ("a", "b", "c"):
            if where not in slots:
                if not free:
                    problems.append("There is no free pin left for " + terminal + ".")
                    continue
                slots[where] = free.pop(0)
            where = slots[where]
        if isinstance(where, int):
            place, name = PLACE[where], f"GPIO {where}"
            pin = by_gpio.get(where, {})
            if where in fixed and pin:
                bus, called = NEEDS.get(ident, ("", ""))
                says = f"{pin.get('by', '')} {pin.get('says', '')}"
                if pin["state"] in ("taken", "special") and not (bus and bus in says):
                    problems.append(f"GPIO {where} is in use by {pin['by'] or says.strip()}.")
                elif pin["state"] == "free" and bus:
                    problems.append(f"{called} is off in this device's settings, so nothing answers on these pins yet.")
                elif pin["by"] == "the serial console":
                    problems.append("These two pins also carry this device's own serial console: what is connected sees its "
                                    "messages, and can type to it.")
        else:
            # The nth wire to a supply gets the nth such pin, nearest the start of the header.
            n = grounds[where] = grounds.get(where, 0) + 1
            places = [i for i, w in enumerate(HEADER, 1) if w == where]
            place, name = places[min(n, len(places)) - 1], SUPPLY[where][0]
        wires.append({"terminal": terminal, "place": place, "name": name, "note": note,
                      "gpio": where if isinstance(where, int) else None})
    after = dict(found["next"])
    if "pin" in after:
        after["pin"] = slots.get(after["pin"])
    return {k: found[k] for k in ("id", "title", "icon", "text", "note")} | {
        "wires": wires, "problems": list(dict.fromkeys(problems)), "next": after}
