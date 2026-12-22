"""A decoded item in words: the line a person reads in the live list, and the readings in it.

The decoders name things the way their standards do (`engine_speed`, `SA 00`,
`unit 5: Illegal data address`). This turns an item from the log into "Unit 5:
voltage 230.1 V", and picks out the readings (a voltage, a position, a state)
from what is only bookkeeping (the unit id, a checksum). It works on items as
they are stored, so frames logged by an older version read well too.
"""

from __future__ import annotations

import math
import re

LABELS = {
    "lat": "Latitude", "lon": "Longitude", "altitude_m": "Altitude", "geoid_m": "Geoid height",
    "speed_kn": "Speed", "speed_kmh": "Speed over ground", "course_deg": "Course", "course_true": "Course, true",
    "course_mag": "Course, magnetic", "magvar_deg": "Magnetic variation", "hdop": "Accuracy (HDOP)", "time_utc": "Time, UTC",
    "date": "Date", "fix": "Fix", "in_view": "Satellites in view", "satellites": "Satellites used", "mode": "Mode",
    "status": "Status", "sa": "Source address", "da": "Destination address", "pgn": "Parameter group", "id": "Identifier",
    "cob_id": "Identifier", "mil": "Check engine lamp", "dtc_count": "Stored codes", "vin": "Vehicle number (VIN)",
    "maf": "Air flow", "soc": "State of charge", "ac_out_voltage": "AC output voltage",
    "pv_voltage": "Panel voltage", "pv_power": "Panel power", "power_factor": "Power factor", "nrc": "Refusal code",
    "crc": "CRC", "slots": "Channels sent", "start_name": "Packet", "dlc": "Length", "rdm_length": "RDM length",
    "controlling_sa": "Controlled by address", "lamp_mil": "Check engine lamp", "lamp_red_stop": "Red stop lamp", "lamp_amber_warning": "Amber warning lamp",
    "lamp_protect": "Protect lamp", "reg": "Register", "temperature": "Temperature", "oc": "Times seen",
}
# Units a decoder keeps in the field's name instead of beside it.
UNITS = {"altitude_m": "m", "geoid_m": "m", "speed_kn": "kn", "speed_kmh": "km/h", "course_deg": "°",
         "course_true": "°", "course_mag": "°", "magvar_deg": "°", "lat": "°", "lon": "°"}
TABLE_WORDS = {"holding": "holding register", "input": "input register", "coil": "coil", "discrete": "discrete input"}
FC_TABLE = {1: "coil", 2: "discrete", 3: "holding", 4: "input", 5: "coil", 6: "holding", 15: "coil", 16: "holding"}
RAW_REG = re.compile(r"^(holding|input|coil|discrete)_(\d{1,5})$")
REG_BYTE = re.compile(r"^reg_([0-9A-F]{2})$")
# "Temp: 23.4 C" or "rpm=1200" in a line of text, as small boards print them.
TEXT_VALUE = re.compile(r"([A-Za-z][A-Za-z0-9_ ./-]{0,30}?)\s*[:=]\s*([+-]?\d{1,12}(?:\.\d{1,9})?)\s*([%°A-Za-z/]{0,6})")

# Fields that say what a frame is, not what it measured.
BOOKKEEPING = {
    "unit", "function", "role", "address", "count", "value", "write", "transaction", "values", "checksum", "talker",
    "sentence", "id", "priority", "pgn", "sa", "da", "pgn_name", "transport", "codes", "dlc", "fd", "rtr", "mode",
    "pids", "module", "refused_mode", "nrc", "nrc_text", "info", "cob_id", "function", "node", "target", "peer",
    "error_register", "register_bits", "manufacturer", "index", "subindex", "abort", "abort_text", "command", "name",
    "sdi12_version", "crc", "start_code", "start_name", "channels", "rdm_length", "destination", "source", "pid",
    "command_class", "topic", "retained", "device", "family", "found", "new", "table", "messages", "message", "line",
    "text", "controlling_sa", "data", "action", "result", "product-id", "firmware", "serial", "seconds",
}

SOURCE_ADDRESS = {0: "Engine", 1: "Engine 2", 3: "Transmission", 11: "Brakes", 15: "Engine retarder",
                  16: "Driveline retarder", 17: "Cruise control", 19: "Steering", 23: "Instrument cluster",
                  33: "Body controller", 37: "Fleet unit", 39: "Management computer", 40: "Cab controller",
                  47: "Suspension", 49: "Cab controller", 61: "Exhaust controller", 71: "Headway controller",
                  85: "Diesel particulate filter", 167: "Instrument panel", 249: "Service tool", 250: "Service tool 2",
                  254: "No address", 255: "Everyone"}
OBD_MODULE = {"0": "Engine module", "1": "Transmission module", "10": "Engine module", "18": "Transmission module"}
# What usually sits at an I2C address. Several parts share most of them, so it is a hint and is worded as one.
I2C_PARTS = {
    0x0B: "smart battery", 0x0D: "QMC5883L compass", 0x18: "LIS3DH motion or MCP9808 temperature sensor", 0x19: "LIS3DH motion sensor",
    0x1E: "HMC5883L compass", 0x20: "MCP23017 or PCF8574 port expander", 0x23: "BH1750 light sensor",
    0x27: "PCF8574 port expander, as on small text displays", 0x29: "VL53L0X distance or TSL2591 light sensor",
    0x36: "MAX17048 battery gauge or AS5600 angle sensor", 0x38: "AHT20 humidity sensor or PCF8574A port expander",
    0x39: "APDS9960 or TSL2561 light sensor", 0x3C: "SSD1306 small display", 0x3D: "SSD1306 small display",
    0x40: "INA219 current sensor, PCA9685 PWM driver or SHT2x humidity sensor", 0x44: "SHT3x humidity sensor", 0x45: "SHT3x humidity sensor",
    0x48: "ADS1115 converter or TMP102 or LM75 temperature sensor", 0x49: "ADS1115 converter or TMP102 temperature sensor",
    0x50: "memory chip (24C EEPROM)", 0x53: "ADXL345 motion sensor", 0x57: "MAX30102 pulse sensor or memory chip",
    0x5A: "MLX90614 infrared thermometer or MPR121 touch sensor", 0x5C: "AM2320 humidity or BH1750 light sensor",
    0x60: "MCP4725 converter or Si5351 clock", 0x61: "SCD30 CO2 sensor", 0x62: "SCD4x CO2 sensor",
    0x68: "DS3231 clock or MPU-6050 motion sensor", 0x69: "MPU-6050 motion sensor", 0x70: "TCA9548A switch or HT16K33 display",
    0x76: "BME280 or BMP280 weather sensor", 0x77: "BME280, BMP280 or BMP180 weather sensor"}
EXCEPTION_WORDS = {
    1: "it does not know that request", 2: "that register does not exist", 3: "that value or count is not allowed",
    4: "it failed inside", 5: "it needs more time", 6: "it is busy", 8: "its memory has an error",
    10: "the gateway has no path to it", 11: "nothing answered behind the gateway"}


def label(name: str) -> str:
    """engine_speed or pv-voltage as Engine speed, Panel voltage."""
    key = str(name).replace("-", "_")
    if key in LABELS:
        return LABELS[key]
    m = RAW_REG.match(key)
    if m:
        return f"{TABLE_WORDS[m[1]].capitalize()} {m[2]}"
    m = REG_BYTE.match(key)
    if m:
        return f"Register 0x{m[1]}"
    text = re.sub(r"_set$", "_setpoint", key).replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def lower(text: str) -> str:
    """The label inside a sentence: Voltage as voltage, but SOC and PV stay."""
    return text if len(text) > 1 and text[1].isupper() else text[:1].lower() + text[1:]


def digits(value: float) -> int:
    """Decimals worth showing for a number of this size, at most."""
    a = abs(value)
    return 0 if a >= 10000 else 1 if a >= 100 else 2 if a >= 10 else 3


def number(value, places: int | None = None) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return "not a number"
        if places is not None:
            return f"{value:.{places}f}"
        if value and abs(value) < 0.001:
            return f"{value:.3g}"
        text = f"{value:.{digits(value)}f}"
        return text.rstrip("0").rstrip(".") if "." in text else text
    return str(value)


def unit_of(name: str, units: dict) -> str:
    unit = units.get(name) or UNITS.get(name, "")
    return "°C" if unit == "C" else unit


def shown(name: str, value, units: dict) -> str:
    if name in ("lat", "lon") and isinstance(value, float):
        return f"{abs(value):.5f}° " + ("NS" if name == "lat" else "EW")[value < 0]
    if isinstance(value, (list, tuple)):
        return ", ".join(number(v) if not isinstance(v, dict) else "..." for v in value[:8]) + (
            " and more" if len(value) > 8 else "")
    unit = unit_of(name, units)
    text = number(value)
    return text + ("" if not unit or not isinstance(value, (int, float)) else unit if unit == "°" else f" {unit}")


def readings(item: dict) -> list[dict]:
    """The measured things in an item: [{"group", "name", "label", "value", "unit"}].

    group is who said it (Unit 5, Engine, a topic), so the same name from two
    devices stays two readings.
    """
    fields, units = item.get("fields") or {}, item.get("units") or {}
    decoder = item.get("decoder", "")
    if not item.get("ok", True) or fields.get("role") in ("request", "command"):
        return []
    group = speaker(item)
    out = []

    def add(name: str, value, unit: str = "", named: str = "") -> None:
        if value is None or isinstance(value, (dict, list, tuple)):
            return
        if isinstance(value, float) and not math.isfinite(value):
            return
        out.append({"group": group, "name": name, "label": named or label(name),
                    "value": value if isinstance(value, (int, float, bool)) else str(value)[:120], "unit": unit})

    if decoder == "can-raw":
        add("data", item.get("bytes", "").upper() or "no data", named="Data")
        return out
    if decoder == "lines":
        for m in list(TEXT_VALUE.finditer(str(fields.get("text", ""))))[:20]:
            name = m[1].strip()
            add(re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "value",
                float(m[2]) if "." in m[2] else int(m[2]), m[3], named=name[:1].upper() + name[1:])
        return out
    if decoder == "dmx":
        for ch, value in list((fields.get("channels") or {}).items())[:512]:
            add(f"channel_{ch}", value, named=f"Channel {ch}")
        return out
    if decoder == "sdi12":
        for i, value in enumerate(fields.get("values") or [], 1):
            add(f"value_{i}", value, named=f"Value {i}")
        return out
    if decoder == "mqtt":
        text = fields.get("text")
        if text is not None:
            try:
                value = float(text)
                add("value", int(value) if value.is_integer() and "." not in text else value, named="Value")
            except (ValueError, OverflowError):
                add("text", text, named="Text")
        for name, value in fields.items():
            if name not in ("topic", "retained", "text"):
                add(name, value)
        return out
    if decoder == "canopen":
        if "state" in fields:
            add("state", fields["state"])
        if "value" in fields:
            add(f"{fields.get('index')}sub{fields.get('subindex')}", fields["value"],
                named=f"Object {fields.get('index')} sub {fields.get('subindex')}")
        if "data" in fields:
            add(str(fields.get("function")), fields["data"].upper(), named=f"{fields.get('function')} data")
        return out
    if decoder == "nmea" and fields.get("sentence") == "GSV":
        add("in_view", fields.get("in_view"))
        return out
    if decoder in ("scan", "i2c-scan"):
        return out
    if decoder == "obd2" and "mode" in fields:
        for name in ("mil", "dtc_count", "vin"):
            if name in fields:
                add(name, fields[name])
    for name, value in fields.items():
        if name in BOOKKEEPING and not (decoder == "nmea" and name == "mode") and not (
                decoder == "vedirect" and name in ("mode", "text")):
            continue
        if decoder == "obd2" and name in ("mil", "dtc_count", "vin", "count") or name.startswith("supported_"):
            continue
        add(name, value, unit_of(name, units))
    return out


def speaker(item: dict) -> str:
    """Who sent it: Unit 5, Engine, Node 3, a topic. Empty when there is only one it can be."""
    fields, decoder = item.get("fields") or {}, item.get("decoder", "")
    if "unit" in fields:
        return f"Unit {fields['unit']}"
    if decoder == "can-raw":
        return f"ID {fields.get('id', '?')}"
    if decoder == "j1939" and "sa" in fields:
        return SOURCE_ADDRESS.get(fields["sa"], f"Address {fields['sa']}")
    if decoder == "obd2" and "module" in fields:
        return OBD_MODULE.get(str(fields["module"]), f"Module {fields['module']}")
    if decoder == "canopen" and fields.get("node"):
        return f"Node {fields['node']}"
    if decoder == "sdi12":
        return f"Sensor {fields.get('address', '?')}"
    if decoder == "mqtt":
        return str(fields.get("topic", ""))[:120]
    if decoder == "w1":
        return str(fields.get("device", ""))
    if decoder == "i2c" or (decoder == "raw" and "address" in fields):
        return f"Device {fields.get('address', '')}"
    return ""


def and_list(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1] if parts else ""


def registers_asked(table: str, address: int, count: int, m: dict | None) -> str:
    """What a read asks for: the map's names when there is a map, else the register numbers."""
    if m:
        names = [lower(label(r["name"])) for r in sorted(m["registers"].values(), key=lambda r: r["address"])
                 if r["table"] == table and address <= r["address"] and r["address"] + r["words"] <= address + count]
        if names:
            return and_list(names[:4]) if len(names) <= 4 else ", ".join(names[:4]) + f" and {len(names) - 4} more"
    word = TABLE_WORDS.get(table, "register")
    return f"{word} {address}" if count == 1 else f"{word}s {address} to {address + count - 1}"


def _map_of(cfg: dict | None, maps: dict, unit) -> dict | None:
    if not cfg:
        return None
    if cfg.get("map"):
        return maps.get(cfg["map"])
    return maps.get((cfg.get("unit_maps") or {}).get(str(unit), ""))


def _modbus(item: dict, cfg: dict | None, maps: dict) -> str:
    f = item["fields"]
    unit, fc = f.get("unit"), f.get("function")
    who = "every device" if unit == 0 else f"unit {unit}"
    data = item.get("bytes", "").split()
    exception = next((x for x in item.get("faults", []) if x.startswith(f"unit {unit}: ")), "")
    if exception and "role" not in f and len(data) >= 5:
        # The code is the byte after the function: unit, function | 80, code (after the header on TCP).
        code = int(data[-3 if item.get("decoder") == "modbus-rtu" else -1], 16)
        why, asked = EXCEPTION_WORDS.get(code, f"exception {code}"), item.get("asked")
        if not asked:
            return f"Unit {unit} refused: {why}"
        return f"Unit {unit} refused {registers_asked(asked['table'], asked['address'], asked['count'], None)}: {why}"
    table = FC_TABLE.get(fc, "")
    if f.get("role") == "request" and not f.get("write"):
        return f"Asked {who} for {registers_asked(table, f['address'], f['count'], _map_of(cfg, maps, unit))}"
    if f.get("role") == "request":
        return f"Told {who} to set {registers_asked(table, f['address'], f['count'], None)}"
    if f.get("write") and "value" in f:
        value = {0xFF00: "on", 0: "off"}.get(f["value"], f["value"]) if fc == 5 else f["value"]
        return f"{who.capitalize()}: {registers_asked(table, f['address'], 1, None)} set to {value}"
    if f.get("write"):
        return f"{who.capitalize()} confirms: {registers_asked(table, f['address'], f.get('count', 1), None)} set"
    return ""


def _values_line(item: dict, limit: int = 4) -> str:
    units = item.get("units") or {}
    got = [r for r in readings(item)]
    if len(got) > 1 and all(RAW_REG.match(r["name"]) for r in got):
        # Registers without names: the first says which kind they are, the rest are only numbers.
        table = RAW_REG.match(got[0]["name"])[1]
        pairs = ", ".join(f"{RAW_REG.match(r['name'])[2]} is {number(r['value'])}" for r in got[:6])
        return f"{TABLE_WORDS[table]} {pairs}" + (f" and {len(got) - 6} more" if len(got) > 6 else "")
    parts = [f"{lower(r['label'])} {shown(r['name'], r['value'], {**units, r['name']: r['unit']})}" for r in got[:limit]]
    return ", ".join(parts) + (f" and {len(got) - limit} more" if len(got) > limit else "")


def line(item: dict, kind: str = "frame", cfg: dict | None = None, maps: dict | None = None) -> str:
    """One line in words for the live list."""
    fields, decoder = item.get("fields") or {}, item.get("decoder", "")
    maps = maps or {}
    summary = str(item.get("summary", ""))
    n = len(item.get("bytes", "").replace("...", "").split())
    if kind == "write":
        return f"Sent: {summary}"
    if kind == "status":
        return _status(summary)
    if kind == "error":
        from .plain import error  # plain needs this module's number()

        return error(cfg, summary)["title"] if cfg else summary
    if not item.get("ok", True):
        broken = _broken(item, decoder, n)
        if broken:
            return broken
    who = speaker(item)
    text = ""
    if decoder in ("modbus-rtu", "mbap"):
        text = _modbus(item, cfg, maps)
        if not text and fields.get("values"):
            text = f"{who}: {shown('values', fields['values'], {})}"
    elif decoder.startswith("poll:"):
        refused = [f for f in item.get("faults", []) if "Illegal" in f or "device" in f.lower()]
        text = "" if readings(item) else f"{who}: {_refusal(refused[0])}" if refused else ""
    elif decoder == "nmea":
        text = _nmea(fields, item)
    elif decoder == "j1939":
        text = _j1939(item, fields, who)
    elif decoder == "obd2":
        text = _obd(item, fields, who)
    elif decoder == "canopen":
        text = _canopen(item, fields, who)
    elif decoder == "can-raw":
        text = f"{who}: {item.get('bytes', '').upper() or ('asks for data' if fields.get('rtr') else 'no data')}"
    elif decoder == "sdi12":
        text = _sdi12(item, fields, who)
    elif decoder == "dmx":
        lit = fields.get("channels") or {}
        text = (f"{len(lit)} of {fields.get('slots', 0)} channels lit"
                + (": " + ", ".join(f"{c} at {round(v / 2.55)} %" for c, v in list(lit.items())[:6]) if lit else ""))
    elif decoder == "mqtt":
        got = readings(item)
        text = f"{who}: " + (str(got[0]["value"])[:160] if len(got) == 1 and got[0]["name"] in ("text", "value")
                             else _values_line(item) or summary.partition(": ")[2] or f"{n} bytes")
        return text
    elif decoder == "i2c-scan":
        found = fields.get("found") or []
        text = f"{len(found)} device{'' if len(found) == 1 else 's'} answer{'s' if len(found) == 1 else ''}: {and_list(found)}" if found \
            else "Nothing answers on this bus"
        gone = [f for f in item.get("faults", []) if "no longer" in f]
        if gone:
            text += ". " + "; ".join(g[:1].upper() + g[1:] for g in gone)
    elif decoder == "scan":
        found = [str(x.get("unit")) for x in fields.get("found") or []]
        text = f"Search found unit{'' if len(found) == 1 else 's'} {and_list(found)}" if found else "Search found no device"
    elif decoder == "raw" and not fields:
        printable = summary.partition("  ")[2]
        dots = printable.count(".")
        text = f"{n} bytes" + (f": {printable}" if printable and dots < len(printable) / 3 else
                               f": {item.get('bytes', '')[:48].upper()}")
    elif decoder == "lines":
        text = summary
    if text:
        return text[:300]
    values = _values_line(item)
    if values:
        return f"{who}: {values}"[:300] if who else (values[:1].upper() + values[1:])[:300]
    return summary[:1].upper() + summary[1:]


PARITIES = {"N": "no parity", "E": "even parity", "O": "odd parity", "M": "mark parity", "S": "space parity"}
STATUS = [(re.compile(r"^opened /dev/tty\S+ at (\d+) \d([NEOMS])\S+$"), lambda m: f"Started listening at {m[1]} baud, {PARITIES[m[2]]}"),
          (re.compile(r"^opened /dev/serial/\S+ at (\d+) \d([NEOMS])\S+$"), lambda m: f"Started listening at {m[1]} baud, {PARITIES[m[2]]}"),
          (re.compile(r"^opened /dev/(\S+)(.*)$"), lambda m: f"Started reading {m[1]}{m[2]}"),
          (re.compile(r"^polling unit (\d+) on .*$"), lambda m: f"Unit {m[1]} answers"),
          (re.compile(r"^connected to (\S+):(\d+)(.*)$"), lambda m: f"Connected to {m[1]}, port {m[2]}{m[3]}"),
          (re.compile(r"^listening on \S+:(\d+)(.*)$"), lambda m: f"Listening on port {m[1]}{m[2]}"),
          (re.compile(r"^reading /sys/bus/w1/devices$"), lambda m: "Started reading the 1-Wire bus")]


def _status(text: str) -> str:
    for pattern, fill in STATUS:
        m = pattern.match(text)
        if m:
            return fill(m)
    return text[:1].upper() + text[1:]


def _refusal(fault: str) -> str:
    for code, start in ((2, "Illegal data address"), (1, "Illegal function"), (3, "Illegal data value"),
                        (4, "Server device failure"), (6, "Server device busy"), (10, "Gateway path"),
                        (11, "Gateway target")):
        if start in fault:
            return f"refused, {EXCEPTION_WORDS[code]}"
    return fault


def damaged_shape(data: bytes) -> str:
    """Whether bytes that failed their CRC are as long as a Modbus frame that starts like them: request, response, or ""."""
    if len(data) < 5 or not 1 <= data[0] <= 247:
        return ""
    fc, n = data[1], len(data)
    if fc & 0x80:
        return "response" if n == 5 and fc & 0x7F in FC_TABLE else ""
    if fc in (1, 2, 3, 4):
        return "response" if n == 5 + data[2] and data[2] else "request" if n == 8 else ""
    if fc in (5, 6) and n == 8:
        return "response"
    if fc in (15, 16):
        return "response" if n == 8 else "request" if n > 9 and n == 9 + data[6] else ""
    return ""


def _broken(item: dict, decoder: str, n: int) -> str:
    fields = item.get("fields") or {}
    fault = (item.get("faults") or [""])[0]
    if decoder == "modbus-rtu":
        data = bytes.fromhex("".join(item.get("bytes", "").replace("...", "").split()))
        shape = damaged_shape(data)
        if shape:
            return f"Damaged {'question to' if shape == 'request' else 'answer from'} unit {data[0]}: wrong CRC"
        return f"{n} damaged bytes that make no Modbus frame"
    if decoder == "mbap":
        return f"{n} bytes that are not Modbus TCP"
    if decoder == "nmea":
        kind = fields.get("sentence")
        return f"Damaged {kind} sentence: wrong checksum" if kind else f"Not a GPS sentence: {fields.get('text', '')}"[:200]
    if decoder == "vedirect":
        return "Damaged VE.Direct block: wrong checksum"
    if decoder == "sdi12":
        return f"Sensor {fields.get('address', '?')}: damaged reply, wrong CRC"
    if decoder.startswith("custom:"):
        if "outside a frame" in fault:
            return f"{n} bytes outside any frame"
        if "length" in fault:
            return "Damaged frame: its length makes no sense"
        return "Damaged frame: wrong checksum" if " says " in fault else "Damaged frame"
    if decoder == "can":
        return "CAN error: " + fault.partition(": ")[2]
    if decoder == "i2c":
        return f"Device {fields.get('address', '')} does not answer"
    return ""


def _nmea(f: dict, item: dict) -> str:
    kind = f.get("sentence", "")
    u = {}
    where = f"{shown('lat', f.get('lat'), u)}, {shown('lon', f.get('lon'), u)}" if f.get("lat") is not None else ""
    if kind == "GGA":
        if f.get("fix") == "No fix":
            return "GPS has no position yet" + (f", {f['satellites']} satellites" if f.get("satellites") else "")
        return ", ".join(x for x in (str(f.get("fix")), f"{f.get('satellites')} satellites", where) if x)
    if kind == "RMC":
        if f.get("status") != "Valid":
            return "GPS has no valid position"
        rest = [where]
        if f.get("speed_kn") is not None:
            rest.append(f"{number(f['speed_kn'])} knots")
        if f.get("course_deg") is not None:
            rest.append(f"heading {number(f['course_deg'])}°")
        return "Position " + ", ".join(x for x in rest if x)
    if kind == "GLL":
        return f"Position {where}" if where else "GPS has no position yet"
    if kind == "VTG":
        speed = f.get("speed_kmh")
        course = f.get("course_true")
        return ("Moving at " + number(speed) + " km/h" if speed is not None else "Speed not known") + (
            f", heading {number(course)}°" if course is not None else "")
    if kind == "GSV":
        return f"{f.get('in_view')} satellites in view (part {f.get('message')} of {f.get('messages')})"
    return f"{kind} sentence: {', '.join(str(v) for v in f.get('values', []) if v != '')[:160]}" if kind else ""


def _j1939(item: dict, f: dict, who: str) -> str:
    from .faulthelp import FMI_SHORT

    if "codes" in f:
        n = len(f["codes"])
        old = "earlier " if f.get("pgn") == 65227 else ""
        if not n:
            return f"{who}: no {old}trouble codes"
        first = f["codes"][0]
        what, how = lower(first["spn_name"]), FMI_SHORT.get(first["fmi"], "fault")
        return f"{who}: {n} {old}trouble code{'' if n == 1 else 's'}, {what} {how}"
    values = _values_line(item)
    name = str(f.get("pgn_name", "")).partition(" ")[2] or str(f.get("pgn_name", ""))
    if values:
        return f"{who}: {values}"
    return f"{who}: {lower(name)}" if name and not name.isdigit() else f"{who}: parameter group {f.get('pgn')}" if "pgn" in f else ""


def _obd(item: dict, f: dict, who: str) -> str:
    from .decoders.obd import MODES, PIDS

    if "module" not in f and "mode" in f:
        pids = [PIDS.get(int(p, 16), (f"item {p}",))[0] for p in f.get("pids", [])]
        what = and_list([lower(label(p)) for p in pids]) or lower(MODES.get(f["mode"], f"service {f['mode']}"))
        return f"Scan tool asks for {what}"
    if "refused_mode" in f:
        return f"{who} {'needs more time' if f.get('nrc') == 0x78 else 'refused: ' + lower(str(f.get('nrc_text')))}"
    if "codes" in f:
        which = {3: "stored", 7: "pending", 10: "permanent"}.get(f.get("mode"), "")
        return f"{who}: " + (f"{which} trouble codes {', '.join(f['codes'])}" if f["codes"] else f"no {which} trouble codes")
    if any(k.startswith("supported_") for k in f):
        return f"{who} lists the readings it has"
    values = _values_line(item)
    return f"{who}: {values}" if values else ""


def _canopen(item: dict, f: dict, who: str) -> str:
    func = f.get("function", "")
    if func == "Heartbeat":
        return f"{who} is {lower(str(f.get('state')))}"
    if func == "EMCY":
        return f"{who} reports: {lower(str(f.get('error_text')))}" if f.get("error_code") != "0000" else f"{who} cleared its error"
    if func == "NMT" and "command" in f:
        return f"Master tells {'every node' if not f.get('target') else 'node ' + str(f['target'])}: {lower(f['command'])}"
    if func == "SYNC":
        return "Sync"
    if func.startswith("SDO") and "index" in f:
        obj = f"object {f['index']} sub {f['subindex']}"
        if "abort" in f:
            return f"{who} refused {obj}: {lower(f['abort_text'])}"
        if func == "SDO request":
            return f"Asked {who.lower()} for {obj}" if "value" not in f else f"Told {who.lower()} to set {obj} to {f['value']}"
        return f"{who}: {obj} is {f['value']}" if "value" in f else f"{who} confirms {obj}"
    if "data" in f:
        return f"{who} {func}: {f['data'].upper()}"
    return ""


def _sdi12(item: dict, f: dict, who: str) -> str:
    if f.get("role") == "command" and f.get("address") == "?":
        return "Asked any sensor for its address"
    if f.get("role") == "command":
        return f"Asked {who.lower()} to {lower(str(f.get('name')))}"
    if f.get("vendor") is not None:
        return f"{who} is a {f['vendor']} {f.get('model', '')}, version {f.get('firmware', '')}"
    if "seconds" in f:
        return f"{who} will have {f.get('values')} values in {f['seconds']} s"
    if f.get("values"):
        return f"{who}: " + ", ".join(number(v) for v in f["values"])
    return f"{who} acknowledged"


def asked_map(cfg: dict | None, maps: dict, unit) -> dict | None:
    """The register map a source uses for a unit, or None."""
    return _map_of(cfg, maps, unit)


def register_words(m: dict, raw_table: str, start: int, count: int) -> list[dict]:
    """The map's registers inside a block, with where each sits in it: [{"name", "at", "words", "reg"}]."""
    out = []
    for reg in sorted(m["registers"].values(), key=lambda r: r["address"]):
        if reg["table"] == raw_table and reg["address"] >= start and reg["address"] + reg["words"] <= start + count:
            out.append({"name": reg["name"], "at": reg["address"] - start, "words": reg["words"], "reg": reg})
    return out

