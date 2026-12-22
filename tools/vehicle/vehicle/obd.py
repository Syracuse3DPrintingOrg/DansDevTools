"""What a car says about itself in the standard way: SAE J1979 services 01, 02, 03, 06, 07, 09 and 0A.

Names, lengths and scaling are SAE J1979 (APR2002, public as part of 40 CFR
86.1806-05: law.resource.org/pub/us/cfr/ibr/005/sae.j1979.2002.pdf), appendices B,
D and G, and for what came later en.wikipedia.org/wiki/OBD-II_PIDs. The misfire
tests are standardized test IDs 0B and 0C (J1979, 6.6.3.3), counted one for one.
What is normal is this tool's own: general, for a warm engine, and said as such.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Pid:
    id: int
    name: str
    unit: str
    size: int
    read: Callable[[bytes], float | str | None]
    digits: int = 0
    group: str = "engine"       # engine, fuel, air, temps, electric, sensors, driving, exhaust, about
    slow: bool = False          # changes over minutes: asked now and then, not every time
    about: str = ""
    sub: str = ""               # several readings behind one PID: 14v and 14t


def u16(d: bytes, i: int = 0) -> int:
    return d[i] << 8 | d[i + 1]


def s16(d: bytes, i: int = 0) -> int:
    v = u16(d, i)
    return v - 65536 if v & 0x8000 else v


def pct(d: bytes) -> float:
    return d[0] * 100 / 255


def trim(i: int = 0):
    return lambda d: d[i] * 100 / 128 - 100


def temp(d: bytes) -> float:
    return d[0] - 40


FUEL_SYSTEM = {0: "Off", 1: "Open loop, engine still cold", 2: "Closed loop", 4: "Open loop, load or coasting", 8: "Open loop, because of a fault", 16: "Closed loop, with a sensor fault"}
FUEL_TYPE = {1: "Gasoline", 2: "Methanol", 3: "Ethanol", 4: "Diesel", 5: "Propane (LPG)", 6: "Natural gas", 7: "Propane", 8: "Electric", 17: "Hybrid, gasoline", 18: "Hybrid, ethanol",
             19: "Hybrid, diesel", 20: "Hybrid, electric", 21: "Hybrid", 22: "Hybrid, regenerative"}
STANDARD = {1: "OBD-II (California)", 2: "OBD (federal EPA)", 3: "OBD and OBD-II", 4: "OBD-I", 5: "Not an OBD car", 6: "EOBD (Europe)", 7: "EOBD and OBD-II", 8: "EOBD and OBD", 9: "EOBD, OBD and OBD-II",
            10: "JOBD (Japan)", 11: "JOBD and OBD-II", 12: "JOBD and EOBD", 13: "JOBD, EOBD and OBD-II"}


def fuel_system(d: bytes) -> str | None:
    return FUEL_SYSTEM.get(d[0])


def _table() -> dict[str, Pid]:
    rows = [
        Pid(0x03, "Fuel Control", "", 2, fuel_system, 0, "fuel", False, "Closed loop means the engine is adjusting its fuel by what the oxygen sensors say. It should get there within a minute or two of driving."),
        Pid(0x04, "Engine Load", "%", 1, pct, 0, "engine", False, "How hard the engine works, of what it could do at this speed. Around 20 % to 35 % at a warm idle."),
        Pid(0x05, "Coolant Temperature", "°C", 1, temp, 0, "temps", True, "The engine's coolant. It should climb steadily to about 90 °C and then stay there."),
        Pid(0x06, "Short Fuel Trim 1", "%", 1, trim(), 1, "fuel", False, "What the engine adds or takes away right now to keep the mixture right, on bank 1. It moves all the time."),
        Pid(0x07, "Long Fuel Trim 1", "%", 1, trim(), 1, "fuel", False, "What the engine has learned to add or take away on bank 1. Above zero it is adding, because it runs lean."),
        Pid(0x08, "Short Fuel Trim 2", "%", 1, trim(), 1, "fuel", False, "What the engine adds or takes away right now, on bank 2."),
        Pid(0x09, "Long Fuel Trim 2", "%", 1, trim(), 1, "fuel", False, "What the engine has learned to add or take away on bank 2."),
        Pid(0x0A, "Fuel Pressure", "kPa", 1, lambda d: d[0] * 3, 0, "fuel"),
        Pid(0x0B, "Manifold Pressure", "kPa", 1, lambda d: d[0], 0, "air", False, "Air pressure in the intake. Low at idle (25 to 45 kPa), near the outside pressure with the throttle open, above it with a turbo."),
        Pid(0x0C, "Engine Speed", "rpm", 2, lambda d: u16(d) / 4, 0, "engine", False, "Steady between about 600 and 900 rpm at a warm idle."),
        Pid(0x0D, "Speed", "km/h", 1, lambda d: d[0], 0, "driving"),
        Pid(0x0E, "Ignition Timing", "°", 1, lambda d: d[0] / 2 - 64, 1, "engine", False, "How far before the top of its stroke the first cylinder is fired."),
        Pid(0x0F, "Intake Air Temperature", "°C", 1, temp, 0, "temps", True, "The air going in. After a night outside it reads the same as the coolant."),
        Pid(0x10, "Air Flow", "g/s", 2, lambda d: u16(d) / 100, 2, "air", False, "Air the engine breathes. At a warm idle, about one gram a second for each liter of engine."),
        Pid(0x11, "Throttle", "%", 1, pct, 0, "engine", False, "How far the throttle is open. Closed usually reads 10 % to 20 %, not zero."),
        Pid(0x1C, "Made to Standard", "", 1, lambda d: STANDARD.get(d[0]), 0, "about", True),
        Pid(0x1F, "Time Since Start", "s", 2, u16, 0, "driving", True),
        Pid(0x21, "Distance with Light On", "km", 2, u16, 0, "about", True, "How far the car was driven with the check engine light on."),
        Pid(0x22, "Fuel Rail Pressure", "kPa", 2, lambda d: u16(d) * 0.079, 0, "fuel"),
        Pid(0x23, "Fuel Rail Pressure", "kPa", 2, lambda d: u16(d) * 10, 0, "fuel", False, "Fuel pressure at the injectors of a diesel or a direct injection engine."),
        Pid(0x2C, "EGR Commanded", "%", 1, pct, 0, "exhaust", False, "How far the engine asks for exhaust to be fed back in. Zero at idle."),
        Pid(0x2D, "EGR Error", "%", 1, trim(), 1, "exhaust"),
        Pid(0x2E, "Vapor Purge", "%", 1, pct, 0, "fuel", False, "How far the valve is open that lets fuel vapor from the tank into the engine."),
        Pid(0x2F, "Fuel Level", "%", 1, pct, 0, "driving", True),
        Pid(0x30, "Warm-Ups Since Cleared", "", 1, lambda d: d[0], 0, "about", True),
        Pid(0x31, "Distance Since Cleared", "km", 2, u16, 0, "about", True),
        Pid(0x32, "Tank Vapor Pressure", "Pa", 2, lambda d: s16(d) / 4, 0, "fuel"),
        Pid(0x33, "Outside Pressure", "kPa", 1, lambda d: d[0], 0, "air", True, "About 100 kPa at sea level, and 10 less for each kilometer up."),
        Pid(0x42, "Module Voltage", "V", 2, lambda d: u16(d) / 1000, 2, "electric", False, "What the engine computer gets. About 12.4 to 12.7 V with the engine off, 13.5 to 14.8 V with it running."),
        Pid(0x43, "Absolute Load", "%", 2, lambda d: u16(d) * 100 / 255, 0, "engine"),
        Pid(0x44, "Commanded Mixture", "λ", 2, lambda d: u16(d) / 32768, 3, "fuel", False, "The mixture the engine asks for. 1.000 is just enough air for the fuel, below it is rich."),
        Pid(0x45, "Relative Throttle", "%", 1, pct, 0, "engine"),
        Pid(0x46, "Outside Temperature", "°C", 1, temp, 0, "temps", True),
        Pid(0x47, "Throttle B", "%", 1, pct, 0, "engine"),
        Pid(0x48, "Throttle C", "%", 1, pct, 0, "engine"),
        Pid(0x49, "Pedal D", "%", 1, pct, 0, "driving"),
        Pid(0x4A, "Pedal E", "%", 1, pct, 0, "driving"),
        Pid(0x4B, "Pedal F", "%", 1, pct, 0, "driving"),
        Pid(0x4C, "Commanded Throttle", "%", 1, pct, 0, "engine"),
        Pid(0x4D, "Time with Light On", "min", 2, u16, 0, "about", True),
        Pid(0x4E, "Time Since Cleared", "min", 2, u16, 0, "about", True),
        Pid(0x51, "Fuel", "", 1, lambda d: FUEL_TYPE.get(d[0]), 0, "about", True),
        Pid(0x52, "Ethanol in Fuel", "%", 1, pct, 0, "fuel", True),
        Pid(0x59, "Fuel Rail Pressure (Absolute)", "kPa", 2, lambda d: u16(d) * 10, 0, "fuel"),
        Pid(0x5A, "Pedal", "%", 1, pct, 0, "driving"),
        Pid(0x5B, "Hybrid Battery Left", "%", 1, pct, 0, "electric", True, "How much of its life the high voltage battery says it has left, or its charge: makers differ."),
        Pid(0x5C, "Oil Temperature", "°C", 1, temp, 0, "temps", True),
        Pid(0x5D, "Injection Timing", "°", 2, lambda d: u16(d) / 128 - 210, 2, "fuel"),
        Pid(0x5E, "Fuel Use", "L/h", 2, lambda d: u16(d) / 20, 2, "fuel"),
        Pid(0x61, "Torque Asked For", "%", 1, lambda d: d[0] - 125, 0, "engine"),
        Pid(0x62, "Torque Delivered", "%", 1, lambda d: d[0] - 125, 0, "engine"),
        Pid(0x63, "Torque Reference", "N·m", 2, u16, 0, "engine", True),
        Pid(0x67, "Coolant Temperature 1", "°C", 3, lambda d: d[1] - 40 if d[0] & 1 else None, 0, "temps", True, "", "a"),
        Pid(0x67, "Coolant Temperature 2", "°C", 3, lambda d: d[2] - 40 if d[0] & 2 else None, 0, "temps", True, "", "b"),
        Pid(0x68, "Intake Air Temperature 1", "°C", 3, lambda d: d[1] - 40 if d[0] & 1 else None, 0, "temps", True, "", "a"),
        Pid(0x68, "Intake Air Temperature 2", "°C", 3, lambda d: d[2] - 40 if d[0] & 2 else None, 0, "temps", True, "", "b"),
        Pid(0x84, "Manifold Surface Temperature", "°C", 1, temp, 0, "temps", True),
        Pid(0x8E, "Engine Friction Torque", "%", 1, lambda d: d[0] - 125, 0, "engine"),
        # From J1979-3, for electric cars of model year 2026 on (Softing Automotive, "ZEVonUDS enters series production", 2026).
        Pid(0xB2, "Battery Health", "%", 1, pct, 1, "electric", True, "How much of its first capacity the high voltage battery still has."),
        Pid(0xA6, "Odometer", "km", 4, lambda d: int.from_bytes(d[:4], "big") / 10, 0, "driving", True),
    ]
    for i, (bank, sensor) in enumerate((b, s) for b in (1, 2) for s in (1, 2, 3, 4)):
        where = f"{bank}-{sensor}"
        kind = "before" if sensor == 1 else "after"
        front = "It swings between about 0.1 and 0.9 V several times in ten seconds." if sensor == 1 else "It stays fairly steady around 0.6 to 0.8 V when the catalytic converter is good."
        rows += [
            Pid(0x14 + i, f"Oxygen Sensor {where}", "V", 2, lambda d: d[0] / 200, 3, "sensors", False, f"The sensor {kind} the catalytic converter on bank {bank}. {front}", "v"),
            Pid(0x14 + i, f"Oxygen Sensor {where} Trim", "%", 2, lambda d: None if d[1] == 0xFF else d[1] * 100 / 128 - 100, 1, "sensors", False, "", "t"),
            Pid(0x24 + i, f"Mixture {where}", "λ", 4, lambda d: u16(d) / 32768, 3, "sensors", False, f"What the wide range sensor {where} measures. Close to 1.000 while cruising.", "l"),
            Pid(0x24 + i, f"Mixture Sensor {where}", "V", 4, lambda d: u16(d, 2) / 8192, 3, "sensors", False, "", "v"),
            Pid(0x34 + i, f"Mixture {where}", "λ", 4, lambda d: u16(d) / 32768, 3, "sensors", False, f"What the wide range sensor {where} measures. Close to 1.000 while cruising.", "l"),
            Pid(0x34 + i, f"Mixture Sensor {where}", "mA", 4, lambda d: u16(d, 2) / 256 - 128, 2, "sensors", False, "", "i"),
        ]
    for i, where in enumerate(("1-1", "2-1", "1-2", "2-2")):
        rows.append(Pid(0x3C + i, f"Catalyst Temperature {where}", "°C", 2, lambda d: u16(d) / 10 - 40, 0, "temps", False, "The catalytic converter works from about 300 °C and is damaged above about 950 °C."))
    for i, (long, bank) in enumerate(((False, 1), (True, 1), (False, 2), (True, 2))):
        rows.append(Pid(0x55 + i, f"{'Long' if long else 'Short'} Rear Trim {bank}", "%", 2, trim(), 1, "fuel"))
    for i, bank in ((0x78, 1), (0x79, 2)):
        for k in range(4):
            rows.append(Pid(i, f"Exhaust Temperature {bank}-{k + 1}", "°C", 9, (lambda n: lambda d: u16(d, 1 + 2 * n) / 10 - 40 if d[0] >> n & 1 else None)(k), 0, "temps", False, "", "abcd"[k]))
    return {f"{r.id:02X}{r.sub}": r for r in rows}


PIDS = _table()
SIZES = {p.id: p.size for p in PIDS.values()} | {0x01: 4, 0x02: 2, 0x12: 1, 0x13: 1, 0x1D: 1, 0x1E: 1, 0x41: 4, 0x4F: 4, 0x50: 4, 0x53: 2, 0x54: 2, 0x5F: 1, 0x64: 5, 0x65: 2, 0x66: 5} | {n: 4 for n in range(0, 0xE0, 0x20)}
GROUPS = {"engine": "Engine", "fuel": "Fuel", "air": "Air", "sensors": "Oxygen Sensors", "temps": "Temperatures", "electric": "Electrical", "exhaust": "Exhaust", "driving": "Driving", "about": "About This Car"}
US = {"°C": ("°F", lambda v: v * 9 / 5 + 32, 0), "km/h": ("mph", lambda v: v * 0.621371, 0), "km": ("mi", lambda v: v * 0.621371, 0), "kPa": ("psi", lambda v: v * 0.145038, 1),
      "L/h": ("gal/h", lambda v: v * 0.264172, 2), "N·m": ("lb·ft", lambda v: v * 0.737562, 0), "Pa": ("inH₂O", lambda v: v * 0.00401463, 2)}


def keys_of(pid: int) -> list[str]:
    return [k for k, p in PIDS.items() if p.id == pid]


def supported(base: int, bits: bytes) -> set[int]:
    """The numbers behind a "which of the next 32 do you have" answer (J1979 appendix A)."""
    return {base + 1 + n for n in range(32) if len(bits) >= 4 and bits[n // 8] >> (7 - n % 8) & 1}


def split(data: bytes, asked: list[int], step: int = 1) -> dict[int, bytes] | None:
    """One answer to several PIDs at once, taken apart. step 2: a freeze frame, whose PIDs carry a frame number.
    None when a length is not known or the answer does not add up: then they are asked one by one."""
    out, i = {}, 1
    while i < len(data):
        pid = data[i]
        size = SIZES.get(pid)
        if size is None or pid not in asked or i + step + size > len(data):
            # Zeros after the last one are filling that some units count into the length.
            return out if out and not any(data[i:]) else None
        out[pid] = data[i + step:i + step + size]
        i += step + size
    return out


def value(key: str, data: bytes):
    p = PIDS[key]
    if len(data) < p.size:
        return None
    try:
        v = p.read(data)
    except (IndexError, ValueError):
        return None
    return round(v, 4) if isinstance(v, float) else v


def unit(key: str, us: bool) -> tuple[str, int]:
    p = PIDS[key]
    return (US[p.unit][0], US[p.unit][2]) if us and p.unit in US else (p.unit, p.digits)


def convert(key: str, v, us: bool):
    p = PIDS[key]
    return US[p.unit][1](v) if us and p.unit in US and isinstance(v, (int, float)) else v


def show(key: str, v, us: bool) -> str:
    """'195 °F', the way a person writes it."""
    if v is None:
        return "--"
    if isinstance(v, str):
        return v
    name, digits = unit(key, us)
    text = f"{convert(key, v, us):,.{digits}f}"
    return f"{text} {name}".strip() if name else text


# Trouble codes in two bytes (J1979 6.3, J2012) --------------------------------------------------

def dtc(a: int, b: int) -> str:
    return f"{'PCBU'[a >> 6]}{a >> 4 & 3}{a & 0xF:X}{b:02X}"


def codes(data: bytes) -> list[str]:
    """The codes in an answer to 03, 07 or 0A: a count, then two bytes each. A few units leave the count out."""
    body = data[1:]
    if len(body) % 2:
        body = body[1:]
    return list(dict.fromkeys(dtc(body[i], body[i + 1]) for i in range(0, len(body) - 1, 2) if body[i] or body[i + 1]))


# Readiness: the tests the car runs on itself (PID 01 and 41) -------------------------------------

ALWAYS = (("misfire", 0), ("fuel", 1), ("parts", 2))
SPARK = (("catalyst", 0), ("heated", 1), ("evap", 2), ("air", 3), ("gpf", 4), ("o2", 5), ("heater", 6), ("egr", 7))
DIESEL = (("nmhc", 0), ("nox", 1), ("boost", 3), ("gas", 5), ("dpf", 6), ("egr", 7))


def monitors(d: bytes) -> dict:
    """{"light", "count", "diesel", "tests": {id: ready}} of PID 01, for the tests this car has."""
    if len(d) < 4:
        return {"light": False, "count": 0, "diesel": False, "tests": {}}
    a, b, c, e = d[:4]
    diesel = bool(b & 8)
    tests = {name: not b >> (bit + 4) & 1 for name, bit in ALWAYS if b >> bit & 1}
    tests |= {name: not e >> bit & 1 for name, bit in (DIESEL if diesel else SPARK) if c >> bit & 1}
    return {"light": bool(a & 0x80), "count": a & 0x7F, "diesel": diesel, "tests": tests}


# Service 06: how close each of those tests came -------------------------------------------------

def mid_name(mid: int) -> str:
    if 0x01 <= mid <= 0x10:
        return f"Oxygen Sensor {(mid - 1) // 4 + 1}-{(mid - 1) % 4 + 1}"
    if 0x21 <= mid <= 0x24:
        return f"Catalytic Converter {mid - 0x20}"
    if 0x31 <= mid <= 0x34:
        return f"EGR {mid - 0x30}"
    if 0x35 <= mid <= 0x38:
        return f"Variable Valve Timing {mid - 0x34}"
    if 0x39 <= mid <= 0x3D:
        return f"Vapor System{ {0x39: ', Cap Off', 0x3A: ', 0.090 Inch Leak', 0x3B: ', 0.040 Inch Leak', 0x3C: ', 0.020 Inch Leak', 0x3D: ', Purge Flow'}[mid]}"
    if 0x41 <= mid <= 0x50:
        return f"Oxygen Sensor Heater {(mid - 0x41) // 4 + 1}-{(mid - 0x41) % 4 + 1}"
    if 0x61 <= mid <= 0x64:
        return f"Heated Catalyst {mid - 0x60}"
    if 0x71 <= mid <= 0x74:
        return f"Secondary Air {mid - 0x70}"
    if 0x81 <= mid <= 0x84:
        return f"Fuel System {mid - 0x80}"
    if mid == 0xA1:
        return "Misfires, All Cylinders"
    if 0xA2 <= mid <= 0xAD:
        return f"Misfires, Cylinder {mid - 0xA1}"
    return "A Test of the Maker's Own"


def results(data: bytes) -> list[dict]:
    """46, then nine bytes for each test: monitor, test, scaling, value, least, most (J1979 table 156)."""
    out = []
    for i in range(1, len(data) - 8, 9):
        mid, tid, scale = data[i], data[i + 1], data[i + 2]
        read = s16 if scale & 0x80 else u16
        v, lo, hi = read(data, i + 3), read(data, i + 5), read(data, i + 7)
        # All zeros: not run since the codes were cleared.
        ran = bool(v or lo or hi)
        out.append({"mid": mid, "tid": tid, "scale": scale, "value": v, "min": lo, "max": hi, "ran": ran, "pass": lo <= v <= hi})
    return out


def misfires(rows: list[dict]) -> dict[int, dict]:
    """{cylinder: {"now": this drive or the last, "lately": the average of ten}}; cylinder 0 is all of them."""
    out: dict[int, dict] = {}
    for r in rows:
        if 0xA1 <= r["mid"] <= 0xAD and r["tid"] in (0x0B, 0x0C):
            out.setdefault(r["mid"] - 0xA1, {})["lately" if r["tid"] == 0x0B else "now"] = r["value"]
    return out


def text(data: bytes) -> str:
    """Letters out of an identification, whatever it was filled up with."""
    return "".join(chr(b) for b in data if 32 <= b < 127).strip()
