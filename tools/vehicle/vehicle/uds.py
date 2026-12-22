"""Control units asked the way a shop's tool asks them: ISO 14229 (UDS), reading only.

Service 19 02 (codes with their status) and 22 (identification F1xx). Nothing here
opens a session, unlocks, writes, codes, runs a routine or resets anything.

Identifiers, refusals and the status byte: ISO 14229-1, as published in the udsoncan
library (MIT) and en.wikipedia.org/wiki/Unified_Diagnostic_Services. The failure
type byte is the table of SAE J2012-DA, checked against three independent lists.
Addresses of units by make are from comma.ai's opendbc (MIT), which reads them on
real cars.
"""

from __future__ import annotations

# 19 02 with these bits: failing now, pending, confirmed, light asked for. With FF many units list every code they
# know, because "not tested yet" is a status bit too, and a healthy car seems to have two hundred faults.
MASK = 0x8D
STATUS = ((0x01, "failing now"), (0x02, "failed this drive"), (0x04, "seen once, not confirmed"), (0x08, "confirmed"), (0x10, "not tested since the codes were cleared"),
          (0x20, "failed since the codes were cleared"), (0x40, "not tested this drive"), (0x80, "asks for a warning light"))

FAILURE = {
    0x01: "electrical fault", 0x02: "signal fault", 0x03: "pulse signal fault", 0x04: "fault inside the module", 0x05: "programming fault", 0x06: "calculation fault", 0x07: "mechanical fault",
    0x08: "bus message fault", 0x09: "part failure",
    0x11: "short to ground", 0x12: "short to battery", 0x13: "open circuit", 0x14: "short to ground or open", 0x15: "short to battery or open", 0x16: "voltage too low", 0x17: "voltage too high",
    0x18: "current too low", 0x19: "current too high", 0x1A: "resistance too low", 0x1B: "resistance too high", 0x1C: "voltage out of range", 0x1D: "current out of range", 0x1E: "resistance out of range", 0x1F: "comes and goes",
    0x21: "signal too weak", 0x22: "signal too strong", 0x23: "signal stuck low", 0x24: "signal stuck high", 0x25: "wrong signal shape", 0x26: "signal changes too slowly", 0x27: "signal changes too fast",
    0x28: "signal offset out of range", 0x29: "signal invalid", 0x2A: "signal stuck in range", 0x2B: "signals mixed up", 0x2F: "signal erratic",
    0x31: "no signal", 0x32: "low time too short", 0x33: "low time too long", 0x34: "high time too short", 0x35: "high time too long", 0x36: "frequency too low", 0x37: "frequency too high", 0x38: "wrong frequency",
    0x39: "too few pulses", 0x3A: "too many pulses",
    0x41: "checksum fault", 0x42: "memory fault", 0x43: "special memory fault", 0x44: "data memory fault", 0x45: "program memory fault", 0x46: "calibration memory fault", 0x47: "watchdog fault",
    0x48: "supervision software fault", 0x49: "electronic fault inside the module", 0x4A: "wrong part installed", 0x4B: "too hot",
    0x51: "not programmed", 0x52: "not activated", 0x53: "switched off", 0x54: "not calibrated", 0x55: "not configured", 0x56: "wrong configuration", 0x57: "wrong software",
    0x61: "calculation failed", 0x62: "two signals do not agree", 0x63: "protection timed out", 0x64: "value not plausible", 0x65: "too few changes", 0x66: "too many changes", 0x67: "wrong after an event", 0x68: "event noted",
    0x71: "actuator stuck", 0x72: "stuck open", 0x73: "stuck closed", 0x74: "slipping", 0x75: "cannot reach its safe position", 0x76: "mounted wrong", 0x77: "cannot reach the position asked for", 0x78: "needs alignment",
    0x79: "linkage fault", 0x7A: "leak", 0x7B: "fluid too low",
    0x81: "invalid data received", 0x82: "message counter wrong", 0x83: "message checksum wrong", 0x84: "value below range", 0x85: "value above range", 0x86: "invalid value received", 0x87: "message missing", 0x88: "bus off", 0x8F: "erratic",
    0x91: "out of specification", 0x92: "works badly", 0x93: "does not work", 0x94: "works when it should not", 0x95: "assembled wrong", 0x96: "part failed inside", 0x97: "blocked", 0x98: "too hot",
}

REFUSAL = {0x10: "It refuses, and does not say why.", 0x11: "It does not know this question.", 0x12: "It does not know this part of the question.", 0x13: "It does not accept the form of the question.", 0x14: "The answer would be too long.",
           0x21: "It is busy.", 0x22: "Not now: the ignition may have to be on, or the engine off.", 0x31: "It does not have that.", 0x33: "It only tells that to the maker's own tool.", 0x34: "It only tells that to the maker's own tool.",
           0x78: "It is still working on it.", 0x7E: "It only tells that to the maker's own tool.", 0x7F: "It only tells that to the maker's own tool."}

# 22 F1xx: what is worth showing, in the order it is asked. F18C (serial number) and F190 (VIN) say who the car is, and are left out.
IDENTITY = ((0xF197, "Name"), (0xF187, "Part Number"), (0xF191, "Hardware Number"), (0xF188, "Software Number"), (0xF194, "Supplier's Software"), (0xF195, "Software Version"), (0xF189, "Software Version"), (0xF18A, "Supplier"))

# 010 and 018 are how a car from before CAN names them (ELM327 data sheet, page 44).
GENERIC = {"010": "Engine", "018": "Transmission", "7E0": "Engine", "7E1": "Transmission", "18DA10F1": "Engine", "18DA18F1": "Transmission", "18DA28F1": "Brakes (ABS)", "18DA30F1": "Power Steering", "18DA60F1": "Instrument Cluster"}
# Where makers put their other units on 11 bits (opendbc, car/*/fingerprints.py and values.py).
BY_MAKE = {
    "ford": {"760": "Brakes (ABS)", "730": "Power Steering", "706": "Front Camera", "764": "Front Radar"},
    "mazda": {"760": "Brakes (ABS)", "730": "Power Steering", "706": "Front Camera", "764": "Front Radar"},
    "toyota": {"7B0": "Brakes (ABS)", "7A1": "Power Steering", "700": "Engine", "750": "Driver Assistance", "791": "Driver Assistance"},
    "hyundai": {"7D1": "Brakes (ABS)", "7D4": "Power Steering", "7C4": "Front Camera", "7D0": "Front Radar"},
    "volkswagen": {"712": "Power Steering", "715": "Airbags", "757": "Front Radar"},
    "subaru": {"7B0": "Brakes (ABS)", "746": "Power Steering", "787": "Front Camera"},
    "nissan": {"740": "Brakes (ABS)", "743": "Instrument Cluster", "742": "Power Steering", "707": "Front Camera", "18DAD0F1": "Gateway"},
    "chrysler": {"747": "Brakes (ABS)", "742": "Instrument Cluster", "75A": "Power Steering", "761": "Power Steering", "753": "Front Radar", "744": "Airbags", "7E2": "Hybrid System", "18DAC0F1": "Airbags"},
    "honda": {"18DA53F1": "Airbags", "18DA2BF1": "Brake Booster", "18DA1EF1": "Transmission", "18DAEFF1": "Gateway", "18DAB0F1": "Front Radar", "18DAB5F1": "Front Camera", "18DA0BF1": "Gear Selector", "18DA61F1": "Head-Up Display"},
}
SAME = {"lexus": "toyota", "scion": "toyota", "lincoln": "ford", "mercury": "ford", "acura": "honda", "genesis": "hyundai", "kia": "hyundai", "audi": "volkswagen", "infiniti": "nissan", "jeep": "chrysler", "dodge": "chrysler", "ram": "chrysler", "fiat": "chrysler"}


def failure(ftb: int) -> str:
    """The third byte of a code in words. F0 and up belong to the maker."""
    return FAILURE.get(ftb, "a kind of failure the maker defines" if ftb >= 0xF0 else "")


def unit_name(key: str, make: str = "", said: str = "") -> str:
    """What a unit is: by its address when that is known for the make, else what it calls itself."""
    make = make.lower()
    known = BY_MAKE.get(SAME.get(make, make), {}).get(key) or GENERIC.get(key)
    return known or (said[:40] if said else f"Module {key.lstrip('0')}")


def codes(data: bytes) -> list[dict]:
    """59 02, the bits this unit keeps, then four bytes each: code, failure type, status."""
    out = []
    for i in range(3, len(data) - 3, 4):
        a, b, kind, status = data[i:i + 4]
        if not (a or b) or not status & MASK:
            continue
        code = f"{'PCBU'[a >> 6]}{a >> 4 & 3}{a & 0xF:X}{b:02X}"
        out.append({"code": code, "ftb": kind, "status": status, "state": state(status), "words": words(status)})
    return out


def state(status: int) -> str:
    return "now" if status & 0x01 else "stored" if status & 0x08 else "pending" if status & 0x04 else "history"


def words(status: int) -> str:
    """The bits worth telling. Pending says nothing new about a code that is confirmed already."""
    skip = 0x10 | 0x40 | 0x20 | 0x02 | (0x04 if status & 0x08 else 0)
    return ", ".join(text for bit, text in STATUS if status & bit & ~skip)


def readable(data: bytes) -> str:
    """An identification as a person reads it: letters where they are letters, else the bytes."""
    data = data.strip(b"\0\xff\xaa\x55 ")
    if data and all(32 <= b < 127 for b in data):
        return data.decode().strip()
    letters = bytes(b for b in data if 32 <= b < 127)
    return letters.decode().strip() if len(letters) >= 5 and len(letters) >= len(data) * 0.8 else data.hex(" ").upper()
